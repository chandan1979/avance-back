from __future__ import annotations

from datetime import UTC, datetime
from typing import Optional, Any

from sqlalchemy import func, select, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.dbmodels.audit_logs import AuditLog
from app.dbmodels.calling_batches import CallingBatch
from app.dbmodels.calls import Call
from app.dbmodels.customer_details import CustomerDetail
from app.dbmodels.lookup_values import LookupValue
from app.dbmodels.users import User
from app.dbmodels.user_leads import UserLead
from app.schemas.call import CallLogGroup, CallResponse, ListCallsRequest
from app.utils.logger import get_logger

logger = get_logger(__name__)


class CallService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def _create_audit_log(
        self,
        actor_user_id: Optional[int],
        action: str,
        target_type: Optional[str] = None,
        target_id: Optional[int] = None,
        details: Optional[str] = None,
        is_success: bool = True,
    ) -> None:
        audit = AuditLog(
            actor_user_id=actor_user_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            details=details,
            is_success=is_success,
        )
        self.db.add(audit)

    async def list_call_logs(
        self, payload: ListCallsRequest, actor_user_id: Optional[int] = None, is_admin: bool = True
    ) -> list[CallLogGroup]:
        """Fetch every call, grouped by customer.

        Each customer group has its latest call exposed as ``recent_call`` (top
        of the group) and the remaining calls nested in ``calls`` (newest
        first), so there is no duplication between the two.
        """
        logger.info("Listing call logs limit=%d offset=%d", payload.limit, payload.offset)
        try:
            # Aliased lookups so the three lookup_values FKs can be joined
            # independently in a single statement (no .options() needed).
            CallType = aliased(LookupValue)
            CallStatus = aliased(LookupValue)
            CallOutcome = aliased(LookupValue)

            # Build WHERE conditions based on payload filters
            conditions: list[Any] = []

            if payload.search and str(payload.search).strip():
                pattern = "%" + str(payload.search).strip().lower() + "%"
                conditions.append(
                    or_(
                        func.lower(CustomerDetail.first_name).like(pattern),
                        func.lower(CustomerDetail.last_name).like(pattern),
                        func.lower(CustomerDetail.middle_name).like(pattern)
                        if CustomerDetail.middle_name
                        else False,
                        func.lower(CustomerDetail.primary_phone).like(pattern),
                        func.lower(CustomerDetail.customer_id).like(pattern),
                    )
                )

            if payload.status_id is not None:
                conditions.append(Call.call_status_id == payload.status_id)

            if not is_admin and actor_user_id is not None:
                conditions.append(
                    Call.lead_id.in_(
                        select(UserLead.lead_id).where(UserLead.user_id == int(actor_user_id))
                    )
                )

            # Build the main query with conditions
            stmt = (
                select(
                    Call,
                    CustomerDetail.first_name.label("cust_first_name"),
                    CustomerDetail.last_name.label("cust_last_name"),
                    CustomerDetail.middle_name.label("cust_middle_name"),
                    CustomerDetail.primary_phone.label("cust_primary_phone"),
                    CallingBatch.batch_name.label("batch_name"),
                    User.user_name.label("agent_name"),
                    CallType.code.label("call_type_code"),
                    CallStatus.lookup_name.label("call_status_code"),
                    CallOutcome.lookup_name.label("call_outcome_code"),
                )
                .join(CustomerDetail, CustomerDetail.customer_id == Call.customer_id)
                .outerjoin(CallingBatch, CallingBatch.batch_id == Call.calling_batch_id)
                .outerjoin(User, User.user_id == Call.agent_user_id)
                .outerjoin(CallType, CallType.lookup_id == Call.call_type_id)
                .outerjoin(CallStatus, CallStatus.lookup_id == Call.call_status_id)
                .outerjoin(CallOutcome, CallOutcome.lookup_id == Call.call_outcome_id)
                .where(*conditions)
                .order_by(Call.started_at.desc())
                .limit(payload.limit)
                .offset(payload.offset)
            )
            rows = (await self.db.execute(stmt)).all()
        except Exception as exc:
            logger.exception("list_call_logs failed error=%s", exc)
            await self._create_audit_log(
                actor_user_id=actor_user_id,
                action="list_call_logs",
                target_type="calls",
                target_id=None,
                details=f"Failed to list call logs error={str(exc)} at {datetime.now(UTC).isoformat()}",
                is_success=False,
            )
            await self.db.commit()
            raise

        groups: dict[str, CallLogGroup] = {}
        for row in rows:
            call: Call = row[0]
            group = groups.get(call.customer_id)
            if group is None:
                group = CallLogGroup(
                    customer_id=call.customer_id,
                    customer_name=self._customer_name(
                        row.cust_first_name, row.cust_last_name
                    ),
                    primary_phone=row.cust_primary_phone,
                    total_calls=0,
                    recent_call=None,
                    calls=[],
                )
                groups[call.customer_id] = group
            group.total_calls += 1
            response = self._to_response(call, row)
            if group.recent_call is None:
                group.recent_call = response
            else:
                group.calls.append(response)

        ordered_groups = list(groups.values())
        logger.info("Fetched %d call logs across %d customers", len(rows), len(ordered_groups))

        # Resolve lookup ids for count categories
        completed_status_id = None
        interested_outcome_id = None
        callback_outcome_id = None
        try:
            sr = await self.db.execute(select(LookupValue.lookup_id).where(LookupValue.lookup_type == "CALL_STATUS", LookupValue.code == "COMPLETED"))
            completed_status_id = sr.scalars().first()
            ir = await self.db.execute(select(LookupValue.lookup_id).where(LookupValue.lookup_type == "CALL_OUTCOME", LookupValue.code == "INTERESTED"))
            interested_outcome_id = ir.scalars().first()
            cr = await self.db.execute(select(LookupValue.lookup_id).where(LookupValue.lookup_type == "CALL_OUTCOME", LookupValue.code == "CALLBACK"))
            callback_outcome_id = cr.scalars().first()
        except Exception:
            pass

        all_calls_result = await self.db.execute(select(Call).where(*conditions))
        all_calls = all_calls_result.scalars().all()
        latest_by_lead: dict[Any, Call] = {}
        for c in all_calls:
            prev = latest_by_lead.get(c.lead_id)
            if prev is None:
                latest_by_lead[c.lead_id] = c
            else:
                # prefer started_at, then call_id
                prev_key = (prev.started_at or prev.created_at, prev.call_id)
                curr_key = (c.started_at or c.created_at, c.call_id)
                if curr_key > prev_key:
                    latest_by_lead[c.lead_id] = c

        total_calls_count = len(all_calls)
        completed_calls_count = sum(1 for c in latest_by_lead.values() if completed_status_id is not None and c.call_status_id == completed_status_id)
        interested_calls = sum(1 for c in latest_by_lead.values() if interested_outcome_id is not None and c.call_outcome_id == interested_outcome_id)
        call_back_count = sum(1 for c in latest_by_lead.values() if callback_outcome_id is not None and c.call_outcome_id == callback_outcome_id)

        counts = {
            "total_calls_count": total_calls_count,
            "completed_calls_count": completed_calls_count,
            "interested_calls": interested_calls,
            "call_back_count": call_back_count,
        }

        await self._create_audit_log(
            actor_user_id=actor_user_id,
            action="list_call_logs",
            target_type="calls",
            target_id=None,
            details=f"Listed {len(rows)} call logs across {len(ordered_groups)} customers at {datetime.now(UTC).isoformat()}",
            is_success=True,
        )
        await self.db.commit()
        return ordered_groups, counts

    @staticmethod
    def _customer_name(first: Optional[str], last: Optional[str]) -> Optional[str]:
        parts = [first, last]
        joined = " ".join(p for p in parts if p)
        return joined or None

    def _to_response(self, call: Call, row) -> CallResponse:
        return CallResponse(
            call_id=call.call_id,
            customer_id=call.customer_id,
            customer_name=self._customer_name(row.cust_first_name, row.cust_last_name),
            primary_phone=row.cust_primary_phone,
            lead_id=call.lead_id,
            calling_batch_id=call.calling_batch_id,
            batch_name=row.batch_name,
            call_type_id=call.call_type_id,
            call_type=row.call_type_code,
            attempt_number=call.attempt_number,
            agent_user_id=call.agent_user_id,
            agent_name=row.agent_name,
            provider_call_id=call.provider_call_id,
            call_cost=call.call_cost,
            started_at=call.started_at,
            ended_at=call.ended_at,
            duration_seconds=call.duration_seconds,
            call_status_id=call.call_status_id,
            status_version=call.status_version,
            call_status=row.call_status_code,
            call_outcome_id=call.call_outcome_id,
            call_outcome=row.call_outcome_code,
            ai_intent=call.ai_intent,
            ai_confidence=call.ai_confidence,
            ai_summary=call.ai_summary,
            recording_url=call.recording_url,
            transcript=call.transcript,
            notes=call.notes,
            created_at=call.created_at,
        )
