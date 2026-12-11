"""Reconcile recordings and billing after Exotel finishes a call."""

from __future__ import annotations

import zlib
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import and_, func, or_, select, update

from app.configurations.database import advisory_lock, async_session_factory
from app.dbmodels.calls import Call
from app.exotel.client import ExotelAPIError, ExotelClient, ExotelConnectivityError
from app.exotel.settings import get_exotel_settings
from app.utils.constants import CallConstants, LookupConstants
from app.utils.crud import resolve_lookup_id
from app.utils.logger import get_logger

logger = get_logger(__name__)
_LOCK_KEY = zlib.crc32(b"exotel_call_details")
_INITIAL_DELAY = timedelta(minutes=2)
_RETRY_DELAY = timedelta(minutes=10)
_LOOKBACK = timedelta(hours=24)
_BATCH_SIZE = 20


async def reconcile_call_details() -> None:
    """Fetch missing metadata for recently ended calls, independently of dialing."""
    settings = get_exotel_settings()
    async with advisory_lock(_LOCK_KEY) as acquired:
        if not acquired:
            return

        now = datetime.now(timezone.utc)
        async with async_session_factory() as db:
            needs_details = Call.call_cost.is_(None)
            if settings.record_calls:
                completed_id = await resolve_lookup_id(
                    db, LookupConstants.CALL_STATUS, CallConstants.CALL_STATUS_COMPLETED
                )
                needs_details = or_(
                    needs_details,
                    and_(
                        Call.call_status_id == completed_id,
                        Call.recording_url.is_(None),
                    ),
                )
            result = await db.execute(
                select(Call.call_id, Call.provider_call_id)
                .where(
                    Call.deleted_at.is_(None),
                    Call.provider_call_id.is_not(None),
                    Call.ended_at.between(now - _LOOKBACK, now - _INITIAL_DELAY),
                    or_(
                        Call.exotel_details_retry_at.is_(None),
                        Call.exotel_details_retry_at <= now,
                    ),
                    needs_details,
                )
                .order_by(
                    func.coalesce(Call.exotel_details_retry_at, Call.ended_at),
                    Call.call_id,
                )
                .limit(_BATCH_SIZE)
            )
            candidates = result.all()
            await db.commit()

        if not candidates:
            return

        async with httpx.AsyncClient(timeout=15.0) as http:
            client = ExotelClient(settings, http_client=http)
            for call_id, call_sid in candidates:
                if not call_sid:
                    continue
                details = None
                try:
                    details = await client.get_call_details(call_sid)
                except (ExotelAPIError, ExotelConnectivityError) as exc:
                    logger.warning("Exotel call details unavailable call_id=%s: %s", call_id, exc)

                statement = (
                    update(Call)
                    .where(
                        Call.call_id == call_id,
                        Call.provider_call_id == call_sid,
                        Call.deleted_at.is_(None),
                    )
                    .values(exotel_details_retry_at=datetime.now(timezone.utc) + _RETRY_DELAY)
                )
                if details is not None and details.price is not None:
                    statement = statement.values(call_cost=func.coalesce(Call.call_cost, details.price))
                if details is not None and details.recording_url:
                    statement = statement.values(
                        recording_url=func.coalesce(Call.recording_url, details.recording_url)
                    )
                async with async_session_factory() as db:
                    await db.execute(statement)
                    await db.commit()
