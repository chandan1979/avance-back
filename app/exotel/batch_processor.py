"""Automatic batch processing for Exotel calls."""

from __future__ import annotations

import asyncio
import zlib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.configurations.database import advisory_lock, async_session_factory
from app.configurations.logging import now_in_app_timezone
from app.dbmodels.calling_batches import CallingBatch
from app.dbmodels.calls import Call
from app.dbmodels.leads import Lead
from app.exotel.client import (
    ExotelAPIError,
    ExotelCallRejected,
    ExotelClient,
    ExotelConfigurationError,
    ExotelConnectivityError,
)
from app.exotel.reconciliation import reconcile_exotel_calls
from app.exotel.service import (
    RATE_LIMITED_CALL_NOTE,
    ExotelCallingService,
    exotel_call_filter,
    get_call_attempt_state,
)
from app.exotel.settings import get_exotel_settings
from app.exotel.status_mapping import RETRYABLE_LEAD_STATUSES
from app.utils.constants import CallConstants, LookupConstants
from app.utils.crud import resolve_lookup_id
from app.utils.logger import get_logger


logger = get_logger(__name__)
_BATCH_LOCK_KEY = zlib.crc32(b"exotel_batch_processor")


@dataclass(frozen=True)
class BatchTickResult:
    action: str
    batch_id: Optional[int] = None
    lead_id: Optional[int] = None
    calls_started: int = 0


def _inside_calling_window(batch: CallingBatch) -> bool:
    if batch.calling_start_time is None or batch.calling_end_time is None:
        return True
    current = now_in_app_timezone().time().replace(tzinfo=None)
    start = batch.calling_start_time
    end = batch.calling_end_time
    if start <= end:
        return start <= current <= end
    return current >= start or current <= end


async def _queued_batches(db: AsyncSession) -> list[CallingBatch]:
    status_ids = [
        await resolve_lookup_id(db, LookupConstants.BATCH_STATUS, code)
        for code in ("READY", "RUNNING")
    ]
    result = await db.execute(
        select(CallingBatch)
        .where(
            CallingBatch.status_id.in_(status_ids),
            CallingBatch.deleted_at.is_(None),
        )
        .options(selectinload(CallingBatch.status))
        .order_by(CallingBatch.batch_id.asc())
    )
    return list(result.scalars().unique().all())


async def _active_call_count(db: AsyncSession) -> int:
    """Count provider calls still occupying a global concurrency slot."""
    ai_id = await resolve_lookup_id(db, LookupConstants.CALL_TYPE, CallConstants.CALL_TYPE_AI)
    result = await db.execute(
        select(func.count(Call.call_id)).where(
            Call.call_type_id == ai_id,
            Call.ended_at.is_(None),
            Call.deleted_at.is_(None),
            exotel_call_filter(),
        )
    )
    return int(result.scalar_one() or 0)


async def _call_start_budget(db: AsyncSession, limit: int) -> int:
    """Enforce a shared rolling minute budget and a cooldown after HTTP 429."""
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=1)
    rate_limited = await db.scalar(
        select(Call.call_id)
        .where(Call.notes == RATE_LIMITED_CALL_NOTE, Call.ended_at > cutoff)
        .limit(1)
    )
    if rate_limited is not None:
        return 0

    ai_id = await resolve_lookup_id(db, LookupConstants.CALL_TYPE, CallConstants.CALL_TYPE_AI)
    recent_starts = await db.scalar(
        select(func.count(Call.call_id)).where(
            Call.call_type_id == ai_id,
            Call.started_at > cutoff,
            exotel_call_filter(),
        )
    )
    return max(0, limit - int(recent_starts or 0))


async def _batch_call_state(db: AsyncSession, batch_id: int) -> tuple[bool, datetime | None]:
    """Read active calls and the most recent end time in one database snapshot."""
    ai_id = await resolve_lookup_id(db, LookupConstants.CALL_TYPE, CallConstants.CALL_TYPE_AI)
    result = await db.execute(
        select(
            func.count(Call.call_id).filter(Call.ended_at.is_(None)),
            func.max(Call.ended_at),
        ).where(
            Call.calling_batch_id == batch_id,
            Call.call_type_id == ai_id,
            Call.deleted_at.is_(None),
            exotel_call_filter(),
        )
    )
    active_count, last_ended_at = result.one()
    return bool(active_count), last_ended_at


async def _callable_lead_ids(db: AsyncSession, batch_id: int, status_ids: list[int]) -> list[int]:
    attempts = (
        select(Call.lead_id, func.count(Call.call_id).label("attempt_count"))
        .where(
            Call.calling_batch_id == batch_id,
            Call.deleted_at.is_(None),
            Call.notes.is_distinct_from(RATE_LIMITED_CALL_NOTE),
        )
        .group_by(Call.lead_id)
        .subquery()
    )
    result = await db.scalars(
        select(Lead.lead_id)
        .outerjoin(attempts, attempts.c.lead_id == Lead.lead_id)
        .where(
            Lead.calling_batch_id == batch_id,
            Lead.status_id.in_(status_ids),
            Lead.deleted_at.is_(None),
        )
        .order_by(func.coalesce(attempts.c.attempt_count, 0), Lead.lead_id)
    )
    return list(result.all())


async def _eligible_leads(
    db: AsyncSession, batch: CallingBatch, limit: int,
) -> tuple[list[int], bool]:
    status_ids = [
        await resolve_lookup_id(db, LookupConstants.LEAD_STATUS, code)
        for code in RETRYABLE_LEAD_STATUSES
    ]
    lead_ids = await _callable_lead_ids(db, batch.batch_id, status_ids)
    eligible_ids: list[int] = []
    has_open_attempt = False
    no_response_id = await resolve_lookup_id(
        db, LookupConstants.LEAD_STATUS, LookupConstants.LEAD_STATUS_NO_RESPONSE
    )
    for lead_id in lead_ids:
        attempt_state = await get_call_attempt_state(
            db, lead_id, batch.batch_id
        )
        if attempt_state.has_open_attempt:
            has_open_attempt = True
            continue
        if (
            batch.max_attempts is not None
            and attempt_state.counted_attempts >= batch.max_attempts
        ):
            await db.execute(
                update(Lead)
                .where(
                    Lead.lead_id == lead_id,
                    Lead.deleted_at.is_(None),
                    Lead.status_id.in_(status_ids),
                )
                .values(status_id=no_response_id)
            )
            continue

        eligible_ids.append(lead_id)
        if len(eligible_ids) == limit:
            break

    return eligible_ids, has_open_attempt


async def _set_batch_status(
    db: AsyncSession,
    batch_id: int,
    code: str,
    *,
    completed: bool = False,
) -> None:
    status_id = await resolve_lookup_id(db, LookupConstants.BATCH_STATUS, code)
    # SQLAlchemy accepts both scalar values and SQL expressions in an UPDATE.
    values: dict[str, Any] = {"status_id": status_id}
    if code == "RUNNING":
        values["started_at"] = func.coalesce(
            CallingBatch.started_at, datetime.now(timezone.utc)
        )
    if completed:
        values["completed_at"] = datetime.now(timezone.utc)
    await db.execute(
        update(CallingBatch)
        .where(CallingBatch.batch_id == batch_id)
        .values(**values)
    )


async def process_next_batch_call() -> BatchTickResult:
    """Fill available call slots across batches during a scheduler tick."""
    settings = get_exotel_settings()
    if not settings.scheduler_enabled:
        return BatchTickResult(action="scheduler_disabled")

    async with advisory_lock(_BATCH_LOCK_KEY) as acquired:
        if not acquired:
            return BatchTickResult(action="lock_busy")

        async with async_session_factory() as db:
            await reconcile_exotel_calls(db, ExotelClient(settings))
            batches = await _queued_batches(db)
            if not batches:
                return BatchTickResult(action="no_batch")

            open_batches = [batch for batch in batches if _inside_calling_window(batch)]
            if not open_batches:
                return BatchTickResult(
                    action="outside_calling_window", batch_id=batches[0].batch_id
                )
            slots = settings.max_concurrent_calls - await _active_call_count(db)
            if slots <= 0:
                return BatchTickResult(
                    action="concurrency_limit_reached", batch_id=open_batches[0].batch_id
                )
            budget = await _call_start_budget(db, settings.max_call_starts_per_minute)
            capacity = min(slots, budget)
            if capacity == 0:
                return BatchTickResult(action="call_start_rate_limited")

            targets: list[tuple[CallingBatch, int]] = []
            result = None
            for batch in open_batches:
                has_active_calls, last_ended_at = await _batch_call_state(db, batch.batch_id)
                if has_active_calls:
                    if result is None:
                        result = BatchTickResult("waiting_for_call", batch.batch_id)
                    continue

                lead_ids, has_open_attempt = await _eligible_leads(
                    db, batch, capacity - len(targets)
                )
                if lead_ids:
                    # Start the cooldown once the last call in the round ends.
                    retry_delay = timedelta(minutes=batch.retry_after_minutes or 0)
                    if (
                        last_ended_at is not None
                        and datetime.now(timezone.utc) < last_ended_at + retry_delay
                    ):
                        await _set_batch_status(db, batch.batch_id, "READY")
                        await db.commit()
                        if result is None:
                            result = BatchTickResult("waiting_for_retry", batch.batch_id)
                        continue

                    # A preceding batch or a slow query may have used up the window.
                    if not _inside_calling_window(batch):
                        await db.commit()
                        continue
                    await _set_batch_status(db, batch.batch_id, "RUNNING")
                    targets.extend((batch, lead_id) for lead_id in lead_ids)
                    if len(targets) == capacity:
                        break
                    continue

                if has_open_attempt:
                    action = "waiting_for_call"
                else:
                    await _set_batch_status(
                        db, batch.batch_id, "COMPLETED", completed=True
                    )
                    action = "batch_completed"
                await db.commit()
                if result is None:
                    result = BatchTickResult(action=action, batch_id=batch.batch_id)

            if targets:
                await db.commit()
                results = await asyncio.gather(
                    *(_dispatch_call(batch, lead_id) for batch, lead_id in targets)
                )
                stopped_batches = {
                    item.batch_id for item in results
                    if item.batch_id is not None
                    and item.action in ("configuration_error", "call_failed")
                }
                for batch_id in stopped_batches:
                    await _set_batch_status(db, batch_id, "STOPPED")
                if stopped_batches:
                    await db.commit()
                started = [item for item in results if item.action == "call_started"]
                first = started[0] if started else results[0]
                return BatchTickResult(first.action, first.batch_id, first.lead_id, len(started))

            return result or BatchTickResult(
                action="outside_calling_window", batch_id=open_batches[0].batch_id
            )


async def _dispatch_call(batch: CallingBatch, lead_id: int) -> BatchTickResult:
    batch_id = batch.batch_id
    if not _inside_calling_window(batch):
        return BatchTickResult("outside_calling_window", batch_id, lead_id)

    # Each task must have its own SQLAlchemy session.
    try:
        async with async_session_factory() as db:
            call = await ExotelCallingService(db).initiate_lead_call(lead_id)
        if call is None:
            return BatchTickResult("lead_no_longer_callable", batch_id, lead_id)
    except Exception as exc:
        if isinstance(exc, ExotelConfigurationError):
            action = "configuration_error"
        elif isinstance(exc, ExotelCallRejected):
            if exc.status_code == 429:
                action = "call_start_rate_limited"
            elif exc.status_code in (401, 403):
                action = "configuration_error"
            else:
                action = "call_rejected"
        elif isinstance(exc, (ExotelAPIError, ExotelConnectivityError)):
            action = "call_submission_unconfirmed"
        else:
            action = "call_failed"
        logger.exception(
            "Exotel call dispatch failed reason=%s batch_id=%s lead_id=%s",
            action,
            batch_id,
            lead_id,
        )
        return BatchTickResult(action=action, batch_id=batch_id, lead_id=lead_id)

    return BatchTickResult(action="call_started", batch_id=batch_id, lead_id=lead_id, calls_started=1)
