"""Database-aware orchestration for Exotel calls and callbacks."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.dbmodels.calls import Call
from app.dbmodels.leads import Lead
from app.dbmodels.lookup_values import LookupValue
from app.exotel.client import ExotelCallRejected, ExotelClient
from app.exotel.schemas import ExotelCallResult, ExotelDtmfEvent, ExotelStatusEvent
from app.exotel.status_mapping import (
    RETRYABLE_LEAD_STATUSES,
    TERMINAL_STATUSES,
    call_status_code,
    dtmf_mapping,
    terminal_default_lead_status,
    terminal_default_outcome,
)
from app.services.crm_handoff_service import queue_crm_handoff
from app.utils.audit_logger import create_audit_log
from app.utils.constants import CallConstants, LookupConstants
from app.utils.crud import resolve_lookup_id
from app.utils.logger import get_logger


logger = get_logger(__name__)
_NON_DIGIT_RE = re.compile(r"[^0-9]")
RATE_LIMITED_CALL_NOTE = "Exotel rejected this call start with HTTP 429"


def exotel_call_filter():
    """Exclude historic Twilio call SIDs from Exotel processing."""
    return Call.provider_call_id.is_(None) | ~Call.provider_call_id.regexp_match(
        r"^CA[0-9a-fA-F]{32}$"
    )


@dataclass(frozen=True)
class CallAttemptState:
    counted_attempts: int
    last_ended_at: datetime | None
    next_attempt_number: int
    has_open_attempt: bool


async def get_call_attempt_state(
    db: AsyncSession, lead_id: int, batch_id: int | None
) -> CallAttemptState:
    """Track the dial budget separately from the submission history."""
    result = await db.execute(
        select(
            func.count(Call.call_id).filter(Call.notes.is_distinct_from(RATE_LIMITED_CALL_NOTE)),
            func.max(Call.ended_at),
            func.max(Call.attempt_number),
            func.count(Call.call_id).filter(Call.ended_at.is_(None), exotel_call_filter()),
        ).where(
            Call.lead_id == lead_id,
            Call.calling_batch_id == batch_id,
            Call.deleted_at.is_(None),
        )
    )
    attempts, last_ended_at, latest_number, open_attempts = result.one()
    return CallAttemptState(attempts, last_ended_at, (latest_number or 0) + 1, bool(open_attempts))


def normalize_phone(phone: str) -> str:
    """Return an E.164-like number containing `+` followed by digits."""
    digits = _NON_DIGIT_RE.sub("", str(phone).strip())
    if not 10 <= len(digits) <= 15:
        raise ValueError("Customer phone number must contain 10 to 15 digits")
    return f"+{digits}"


class ExotelCallingService:
    """Own application call records while delegating transport to Exotel."""

    def __init__(
        self,
        db: AsyncSession,
        *,
        client: ExotelClient | None = None,
    ) -> None:
        self.db = db
        self.client = client or ExotelClient()

    async def _lead_for_call(self, lead_id: int) -> Lead | None:
        result = await self.db.execute(
            select(Lead)
            .where(
                Lead.lead_id == int(lead_id),
                Lead.deleted_at.is_(None),
                Lead.status.has(LookupValue.code.in_(RETRYABLE_LEAD_STATUSES)),
            )
            .with_for_update()
            .options(selectinload(Lead.customer), selectinload(Lead.calling_batch))
        )
        return result.scalars().unique().first()

    async def _attempt_number(self, lead: Lead) -> int:
        attempts = await get_call_attempt_state(
            self.db, lead.lead_id, lead.calling_batch_id
        )
        if attempts.has_open_attempt:
            raise ValueError(f"Lead {lead.lead_id} already has an open call attempt")
        batch = lead.calling_batch
        if (
            batch
            and batch.max_attempts is not None
            and attempts.counted_attempts >= batch.max_attempts
        ):
            raise ValueError(
                f"Lead {lead.lead_id} has reached its maximum of "
                f"{batch.max_attempts} call attempts"
            )
        return attempts.next_attempt_number

    async def initiate_lead_call(
        self,
        lead_id: int,
        *,
        actor_user_id: Optional[int] = None,
    ) -> ExotelCallResult | None:
        """Create a call attempt if the lead is still eligible when locked."""
        lead = await self._lead_for_call(lead_id)
        if lead is None:
            return None
        self.client.validate_flow_configuration()
        if not lead.customer or not lead.customer.primary_phone:
            raise ValueError(f"Lead {lead_id} has no customer phone number")

        attempt_number = await self._attempt_number(lead)
        phone = normalize_phone(lead.customer.primary_phone)
        call_type_id = await resolve_lookup_id(
            self.db, LookupConstants.CALL_TYPE, CallConstants.CALL_TYPE_AI
        )
        in_progress_id = await resolve_lookup_id(
            self.db,
            LookupConstants.CALL_STATUS,
            CallConstants.CALL_STATUS_IN_PROGRESS,
        )

        call = Call(
            customer_id=lead.customer_id,
            lead_id=lead.lead_id,
            calling_batch_id=lead.calling_batch_id,
            call_type_id=call_type_id,
            attempt_number=attempt_number,
            agent_user_id=lead.assigned_agent_id,
            call_status_id=in_progress_id,
            started_at=datetime.now(timezone.utc),
            created_by=actor_user_id,
            updated_by=actor_user_id,
        )
        self.db.add(call)
        await self.db.flush()
        # Make the correlation row visible before Exotel can send a callback.
        await self.db.commit()

        # Leave the correlation row open if submission is unconfirmed, so a
        # later provider callback can still confirm and settle the attempt.
        try:
            provider_call = await self.client.initiate_flow_call(
                phone,
                custom_field=str(call.call_id),
            )
        except ExotelCallRejected as exc:
            failed_id = await resolve_lookup_id(
                self.db,
                LookupConstants.CALL_STATUS,
                CallConstants.CALL_STATUS_FAILED,
            )
            await self.db.execute(
                update(Call)
                .where(
                    Call.call_id == call.call_id,
                    Call.provider_call_id.is_(None),
                    Call.ended_at.is_(None),
                )
                .values(
                    call_status_id=failed_id,
                    ended_at=datetime.now(timezone.utc),
                    updated_by=actor_user_id,
                    notes=RATE_LIMITED_CALL_NOTE if exc.status_code == 429 else None,
                )
            )
            await self.db.commit()
            raise

        await self.db.execute(
            update(Call)
            .where(Call.call_id == call.call_id)
            .values(
                provider_call_id=provider_call.provider_call_id,
                updated_by=actor_user_id,
            )
        )
        await create_audit_log(
            self.db,
            action=CallConstants.AUDIT_ACTION_INITIATE,
            actor_user_id=actor_user_id,
            target_type=CallConstants.AUDIT_TARGET_TYPE,
            target_id=call.call_id,
            details=(
                f"Exotel call initiated provider_call_id="
                f"{provider_call.provider_call_id} lead_id={lead.lead_id}"
            ),
        )
        await self.db.commit()
        return provider_call

    async def _call_for_callback(
        self,
        provider_call_id: str,
        custom_field: Optional[str] = None,
    ) -> Optional[Call]:
        result = await self.db.execute(
            select(Call)
            .where(Call.provider_call_id == provider_call_id, Call.deleted_at.is_(None))
            .with_for_update()
        )
        call = result.scalars().first()
        if call is not None:
            return call

        if custom_field and custom_field.isdigit():
            result = await self.db.execute(
                select(Call)
                .where(Call.call_id == int(custom_field), Call.deleted_at.is_(None))
                .with_for_update()
            )
            call = result.scalars().first()
            if call is not None and call.provider_call_id is None:
                call.provider_call_id = provider_call_id
            elif call is not None and call.provider_call_id != provider_call_id:
                return None
        return call

    async def handle_status(self, event: ExotelStatusEvent) -> bool:
        """Apply an answered/terminal Exotel status callback idempotently."""
        call = await self._call_for_callback(
            event.provider_call_id, event.custom_field
        )
        if call is None:
            logger.warning(
                "Exotel status for unknown call provider_call_id=%s",
                event.provider_call_id,
            )
            return False

        await self.apply_status(call, event)
        return True

    async def apply_status(self, call: Call, event: ExotelStatusEvent) -> None:
        """Apply provider status to a call already locked by the caller."""
        already_ended = call.ended_at is not None
        answered_event = event.event_type == "answered"
        terminal = not answered_event and event.status in TERMINAL_STATUSES
        status_code = None
        if not already_ended:
            if answered_event:
                status_code = CallConstants.CALL_STATUS_IN_PROGRESS
            else:
                status_code = call_status_code(event.status)
                if (
                    status_code == CallConstants.CALL_STATUS_COMPLETED
                    and call.call_outcome_id is None
                ):
                    status_code = CallConstants.CALL_STATUS_ANSWERED
        if status_code:
            call.call_status_id = await resolve_lookup_id(
                self.db, LookupConstants.CALL_STATUS, status_code
            )
        if event.duration_seconds is not None and (
            not already_ended or (terminal and call.duration_seconds is None)
        ):
            call.duration_seconds = event.duration_seconds
        if event.recording_url and (not already_ended or (terminal and not call.recording_url)):
            call.recording_url = event.recording_url
        if event.price is not None and (not already_ended or (terminal and call.call_cost is None)):
            call.call_cost = event.price

        if terminal and not already_ended:
            call.ended_at = datetime.now(timezone.utc)
            if call.call_outcome_id is None:
                outcome_code = terminal_default_outcome(event.status)
                if outcome_code:
                    call.call_outcome_id = await resolve_lookup_id(
                        self.db,
                        LookupConstants.CALL_OUTCOME,
                        outcome_code,
                        required=False,
                    )
                lead_status_code = terminal_default_lead_status(event.status)
                if lead_status_code:
                    lead_status_id = await resolve_lookup_id(
                        self.db, LookupConstants.LEAD_STATUS, lead_status_code
                    )
                    await self.db.execute(
                        update(Lead)
                        .where(
                            Lead.lead_id == call.lead_id,
                            Lead.deleted_at.is_(None),
                            Lead.status_id.in_(
                                select(LookupValue.lookup_id).where(
                                    LookupValue.lookup_type == LookupConstants.LEAD_STATUS,
                                    LookupValue.code.in_(
                                        RETRYABLE_LEAD_STATUSES
                                    ),
                                )
                            ),
                        )
                        .values(status_id=lead_status_id)
                    )
        await self.db.flush()

    async def handle_dtmf(self, event: ExotelDtmfEvent) -> bool:
        """Store the customer's menu choice and advance the lead workflow."""
        mapping = dtmf_mapping(event.digit)
        if mapping is None:
            logger.info(
                "Ignoring invalid Exotel DTMF digit=%r provider_call_id=%s",
                event.digit,
                event.provider_call_id,
            )
            return False

        call = await self._call_for_callback(event.provider_call_id, event.custom_field)
        if call is None:
            logger.warning(
                "Exotel DTMF for unknown call provider_call_id=%s",
                event.provider_call_id,
            )
            return False

        outcome_code, lead_status_code = mapping
        if call.call_outcome_id is not None:
            unclear_id = await resolve_lookup_id(
                self.db, LookupConstants.CALL_OUTCOME, CallConstants.CALL_OUTCOME_UNCLEAR,
                required=False,
            )
            if call.call_outcome_id != unclear_id:
                return True
        call.call_outcome_id = await resolve_lookup_id(
            self.db, LookupConstants.CALL_OUTCOME, outcome_code
        )
        if call.ended_at is not None:
            answered_id = await resolve_lookup_id(
                self.db, LookupConstants.CALL_STATUS, CallConstants.CALL_STATUS_ANSWERED
            )
            if call.call_status_id == answered_id:
                call.call_status_id = await resolve_lookup_id(
                    self.db, LookupConstants.CALL_STATUS, CallConstants.CALL_STATUS_COMPLETED
                )
        lead_status_id = await resolve_lookup_id(
            self.db, LookupConstants.LEAD_STATUS, lead_status_code
        )
        # A late valid choice can resolve NO_RESPONSE. Once a choice has
        # resolved the lead, callbacks for other attempts only update that call.
        updated_lead_id = await self.db.scalar(
            update(Lead)
            .where(
                Lead.lead_id == call.lead_id,
                Lead.deleted_at.is_(None),
                Lead.status.has(
                    LookupValue.code.in_(
                        (*RETRYABLE_LEAD_STATUSES, LookupConstants.LEAD_STATUS_NO_RESPONSE)
                    )
                ),
            )
            .values(status_id=lead_status_id)
            .returning(Lead.lead_id)
        )
        if updated_lead_id is not None and outcome_code == CallConstants.CALL_OUTCOME_INTERESTED:
            if call.customer is None:
                raise RuntimeError(f"Customer for Exotel call {call.call_id} was not found")
            await queue_crm_handoff(
                self.db, lead_id=updated_lead_id, customer=call.customer
            )
        await create_audit_log(
            self.db,
            action=CallConstants.AUDIT_ACTION_GATHER,
            target_type=CallConstants.AUDIT_TARGET_TYPE,
            target_id=call.call_id,
            details=(
                f"Exotel DTMF digit={event.digit} outcome={outcome_code} "
                f"lead_status={lead_status_code if updated_lead_id is not None else 'unchanged'}"
            ),
        )
        await self.db.flush()
        return True
