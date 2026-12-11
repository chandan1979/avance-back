"""Recover call status and metadata when Exotel callbacks are incomplete."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import noload

from app.dbmodels.calls import Call
from app.exotel.client import ExotelAPIError, ExotelClient, ExotelConnectivityError
from app.exotel.schemas import ExotelStatusEvent
from app.exotel.service import ExotelCallingService, exotel_call_filter
from app.utils.constants import CallConstants, LookupConstants
from app.utils.crud import resolve_lookup_id
from app.utils.logger import get_logger


logger = get_logger(__name__)
_ACTIVE_POLL_DELAY = timedelta(seconds=15)
_BACKFILL_POLL_DELAY = timedelta(minutes=3)
_BACKFILL_WINDOW = timedelta(days=1)
_MAX_UNCONFIRMED_AGE = timedelta(hours=4, minutes=5)
_CALLS_PER_TICK = 5


async def reconcile_exotel_calls(db: AsyncSession, client: ExotelClient) -> None:
    """Poll before dispatch so a missed callback can release its call slot."""
    service = ExotelCallingService(db, client=client)
    now = datetime.now(timezone.utc)
    started_at = func.coalesce(Call.started_at, Call.created_at)
    last_updated = func.coalesce(Call.updated_at, Call.created_at)
    ai_id = await resolve_lookup_id(db, LookupConstants.CALL_TYPE, CallConstants.CALL_TYPE_AI)
    missing_fields = [Call.duration_seconds.is_(None), Call.call_cost.is_(None)]
    if client.settings.record_calls:
        answered_status_ids = [
            await resolve_lookup_id(db, LookupConstants.CALL_STATUS, code)
            for code in (CallConstants.CALL_STATUS_ANSWERED, CallConstants.CALL_STATUS_COMPLETED)
        ]
        missing_fields.append(
            and_(Call.call_status_id.in_(answered_status_ids), Call.recording_url.is_(None))
        )
    candidates = await db.execute(
        select(Call.call_id, Call.provider_call_id)
        .where(
            Call.call_type_id == ai_id,
            Call.deleted_at.is_(None),
            exotel_call_filter(),
            or_(
                and_(
                    Call.provider_call_id.is_not(None),
                    or_(
                        and_(Call.ended_at.is_(None), last_updated <= now - _ACTIVE_POLL_DELAY),
                        and_(
                            Call.ended_at >= now - _BACKFILL_WINDOW,
                            last_updated <= now - _BACKFILL_POLL_DELAY,
                            or_(*missing_fields),
                        ),
                    ),
                ),
                and_(
                    Call.provider_call_id.is_(None),
                    Call.ended_at.is_(None),
                    started_at <= (
                        now - _MAX_UNCONFIRMED_AGE
                        - timedelta(seconds=client.settings.agent_ring_timeout_seconds)
                    ),
                ),
            ),
        )
        .order_by(Call.ended_at.is_not(None), last_updated, Call.call_id)
        .limit(_CALLS_PER_TICK)
    )
    rows = candidates.all()
    await db.commit()

    for call_id, sid in rows:
        event = None
        if sid:
            try:
                event = await client.get_call_details(sid)
            except (ExotelAPIError, ExotelConnectivityError) as exc:
                logger.warning("Could not reconcile Exotel call_id=%s: %s", call_id, exc)

        # The webhook may have updated the call while the HTTP lookup was running.
        call = await db.scalar(
            select(Call)
            .options(noload("*"))
            .where(Call.call_id == call_id, Call.deleted_at.is_(None))
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if call is not None and call.provider_call_id == sid:
            if sid is None and call.ended_at is None:
                logger.warning("Closing unconfirmed Exotel submission call_id=%s", call_id)
                event = ExotelStatusEvent("", "failed", "terminal", None, None, None, None)
            if event is not None:
                await service.apply_status(call, event)
            call.updated_at = datetime.now(timezone.utc)
        await db.commit()
