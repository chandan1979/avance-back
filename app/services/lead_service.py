"""Lead creation and lookup.

Generic and CSV-agnostic so any future feature that needs to raise a lead can
reuse :meth:`LeadService.create_lead`. The CSV upload flow is one caller, and the
listing/foreign-key fetches are reused by the leads router.
"""

from __future__ import annotations

from typing import Any, Optional

from sqlalchemy import delete, func, inspect as sa_inspect, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.dbmodels.calling_batches import CallingBatch
from app.dbmodels.crm_handoffs import CrmHandoff
from app.dbmodels.leads import Lead
from app.dbmodels.user_leads import UserLead
from app.dbmodels.users import User
from app.dbmodels.customer_details import CustomerDetail
from app.schemas.lead import LeadCreate, LeadResponse, LeadCountsResponse
from app.dbmodels.loan_applications import LoanApplication
from app.utils.constants import LookupConstants
from app.utils.crud import resolve_lookup_id
from app.utils.logger import get_logger
from app.utils.messages import BatchMessages, LeadMessages
from app.utils.pagination import PaginatedResult

logger = get_logger(__name__)

# Use LookupConstants directly — they're Final[str] literals

# Relationships that the listing/fetches load together so the enriched
# LeadResponse never triggers lazy loads (one round trip per relationship).
_LEAD_RELATIONSHIP_OPTIONS = (
    selectinload(Lead.status),
    selectinload(Lead.calling_batch).selectinload(CallingBatch.property_project),
    selectinload(Lead.customer),
    selectinload(Lead.assigned_agent),
)


class LeadService:
    """Reusable lead creation and fetch helpers."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # ------------------------------------------------------------------
    # Read helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _is_loaded(record: Any, attribute: str) -> bool:
        """True when an ORM relationship is already loaded (no lazy IO needed)."""
        try:
            return attribute not in sa_inspect(record).unloaded
        except Exception:
            return False

    @staticmethod
    def _loaded_attr(
        record: Any, relationship_name: str, attribute: str
    ) -> Optional[str]:
        """Read ``relationship.attribute`` only when the relationship is loaded."""
        if not LeadService._is_loaded(record, relationship_name):
            return None
        rel = getattr(record, relationship_name, None)
        return getattr(rel, attribute, None) if rel is not None else None

    @staticmethod
    def _customer_name(lead: Lead) -> Optional[str]:
        """Build ``"first middle last"`` from the loaded customer, when available."""
        if not LeadService._is_loaded(lead, "customer"):
            return None
        customer = getattr(lead, "customer", None)
        if customer is None:
            return None
        parts = [
            str(part).strip()
            for part in (
                getattr(customer, "first_name", None),
                getattr(customer, "middle_name", None),
                getattr(customer, "last_name", None),
            )
            if part and str(part).strip()
        ]
        return " ".join(parts) or None

    def _to_response(self, lead: Lead) -> LeadResponse:
        """Map a ``Lead`` row to ``LeadResponse``, enriching resolved fields."""
        response = LeadResponse.model_validate(lead)
        response.status_code = self._loaded_attr(lead, "status", "lookup_name")
        response.batch_name = self._loaded_attr(lead, "calling_batch", "batch_name")
        if self._is_loaded(lead, "calling_batch") and lead.calling_batch is not None:
            batch = lead.calling_batch
            response.property_project_id = batch.property_project_id
            response.property_project_code = self._loaded_attr(batch, "property_project", "project_code")
            response.property_project_name = self._loaded_attr(batch, "property_project", "project_name")
        response.primary_phone = self._loaded_attr(lead, "customer", "primary_phone")
        response.customer_name = self._customer_name(lead)
        response.assigned_agent_name = self._loaded_attr(
            lead, "assigned_agent", "user_name"
        )
        return response

    async def _fetch_with_relations(self, lead_id: int) -> Optional[Lead]:
        """Reload a single lead together with all the relationships its response needs."""
        result = await self.db.execute(
            select(Lead)
            .where(Lead.lead_id == int(lead_id))
            .options(*_LEAD_RELATIONSHIP_OPTIONS)
        )
        return result.scalars().unique().first()

    async def get_status_id(self, code: str = LookupConstants.LEAD_STATUS_NEW) -> int:
        """Resolve a ``LEAD_STATUS`` lookup id for ``code``.

        Reads from ``lookup_values`` so status codes are data, not code.
        """
        lookup_id = await resolve_lookup_id(
            self.db, LookupConstants.LEAD_STATUS, code, required=True
        )
        assert lookup_id is not None
        return lookup_id

    # ------------------------------------------------------------------
    # Create
    # ------------------------------------------------------------------
    async def create_lead(
        self,
        payload: LeadCreate,
        actor_user_id: Optional[int] = None,
        *,
        status_code: str = LookupConstants.LEAD_STATUS_NEW,
    ) -> LeadResponse:
        """Create one lead without committing, rejecting repeats within a batch.

        The caller owns the transaction boundary. ``status_code`` defaults to
        ``NEW`` and is resolved from ``lookup_values``.
        """
        logger.info(
            "Creating lead customer_id=%s batch_id=%s status=%s",
            payload.customer_id,
            payload.calling_batch_id,
            status_code,
        )

        status_id = await self.get_status_id(status_code)

        statement = insert(Lead).values(
            customer_id=payload.customer_id,
            calling_batch_id=payload.calling_batch_id,
            requested_amount=payload.requested_amount,
            status_id=status_id,
            assigned_agent_id=payload.assigned_agent_id,
            notes=payload.notes,
            created_by=actor_user_id,
        ).on_conflict_do_nothing(
            index_elements=[Lead.calling_batch_id, Lead.customer_id],
            index_where=Lead.calling_batch_id.is_not(None) & Lead.deleted_at.is_(None),
        ).returning(Lead.lead_id)
        lead_id = await self.db.scalar(statement)
        if lead_id is None:
            raise ValueError(BatchMessages.BATCH_CUSTOMER_DUPLICATE)

        # Reload with relationships so the response is fully enriched.
        lead = await self._fetch_with_relations(lead_id)
        assert lead is not None

        logger.info("Lead created lead_id=%s customer_id=%s", lead.lead_id, lead.customer_id)
        return self._to_response(lead)

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------
    def _lead_list_conditions(
        self,
        *,
        search: Optional[str] = None,
        customer_id: Optional[str] = None,
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
        phone_number: Optional[str] = None,
        calling_batch_id: Optional[int] = None,
        status_id: Optional[int] = None,
        property_project_id: Optional[int] = None,
    ) -> tuple[list[Any], bool]:
        """Build the WHERE conditions shared by every lead listing.

        Returns the conditions and a flag telling the caller whether the
        ``customer_details`` row has to be joined in (the name / phone filters
        reference columns on that table).
        """
        conditions: list[Any] = [Lead.deleted_at.is_(None)]
        needs_customer_join = False

        if search and str(search).strip():
            pattern = f"%{str(search).strip().lower()}%"
            conditions.append(
                or_(
                    func.lower(Lead.notes).like(pattern),
                    func.lower(Lead.customer_id).like(pattern),
                    func.lower(CustomerDetail.first_name).like(pattern),
                    func.lower(CustomerDetail.middle_name).like(pattern),
                    func.lower(CustomerDetail.last_name).like(pattern),
                    func.lower(CustomerDetail.primary_phone).like(pattern),
                )
            )
            needs_customer_join = True

        if customer_id and str(customer_id).strip():
            conditions.append(Lead.customer_id == str(customer_id).strip())

        if first_name and str(first_name).strip():
            needs_customer_join = True
            pattern = f"%{str(first_name).strip().lower()}%"
            conditions.append(func.lower(CustomerDetail.first_name).like(pattern))

        if last_name and str(last_name).strip():
            needs_customer_join = True
            pattern = f"%{str(last_name).strip().lower()}%"
            conditions.append(func.lower(CustomerDetail.last_name).like(pattern))

        if phone_number and str(phone_number).strip():
            needs_customer_join = True
            pattern = f"%{str(phone_number).strip().lower()}%"
            conditions.append(func.lower(CustomerDetail.primary_phone).like(pattern))

        if calling_batch_id is not None:
            conditions.append(Lead.calling_batch_id == int(calling_batch_id))

        if status_id is not None:
            conditions.append(Lead.status_id == int(status_id))

        if property_project_id is not None:
            conditions.append(
                Lead.calling_batch.has(CallingBatch.property_project_id == property_project_id)
            )

        return conditions, needs_customer_join

    async def search_leads(
        self,
        *,
        page: int = 1,
        limit: int = 20,
        search: Optional[str] = None,
        customer_id: Optional[str] = None,
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
        phone_number: Optional[str] = None,
        calling_batch_id: Optional[int] = None,
        status_id: Optional[int] = None,
        property_project_id: Optional[int] = None,
        current_user_id: Optional[int] = None,
        is_admin: bool = True,
    ) -> tuple[list[LeadResponse], int]:
        """Return one page of leads plus the total count.

        Soft-deleted rows are always excluded. Every filter is optional and
        combined with ``AND``; the name / phone filters are matched against the
        related ``customer_details`` row, which is joined in only when needed so
        the count stays accurate. Uses the shared
        :class:`~app.utils.pagination.PaginatedResult` helpers so the shape
        matches every other list endpoint.
        """
        conditions, needs_customer_join = self._lead_list_conditions(
            search=search,
            customer_id=customer_id,
            first_name=first_name,
            last_name=last_name,
            phone_number=phone_number,
            calling_batch_id=calling_batch_id,
            status_id=status_id,
            property_project_id=property_project_id,
        )

        if not is_admin and current_user_id is not None:
            conditions.append(
                Lead.lead_id.in_(
                    select(UserLead.lead_id).where(UserLead.user_id == int(current_user_id))
                )
            )

        base_query = select(Lead).where(*conditions)
        if needs_customer_join:
            base_query = base_query.join(Lead.customer)

        total_count = await PaginatedResult.get_total_count(self.db, base_query)

        # One handoff per lead. Select only its status, keeping the payload private.
        page_query = base_query.add_columns(CrmHandoff.status).outerjoin(
            CrmHandoff, CrmHandoff.lead_id == Lead.lead_id
        )
        result = await self.db.execute(
            PaginatedResult.apply_pagination(
                page_query.order_by(Lead.lead_id.desc()).options(
                    *_LEAD_RELATIONSHIP_OPTIONS
                ),
                page,
                limit,
            )
        )
        responses = []
        for lead, handoff_status in result.unique().all():
            response = self._to_response(lead)
            response.crm_handoff_status = handoff_status.title() if handoff_status else None
            responses.append(response)
        lead_ids = [response.lead_id for response in responses]

        # Keep the amount from the latest legacy application in the response.
        if lead_ids:
            amounts = await self.db.execute(
                select(LoanApplication.lead_id, LoanApplication.requested_amount)
                .where(
                    LoanApplication.lead_id.in_(lead_ids),
                    LoanApplication.deleted_at.is_(None),
                )
                .distinct(LoanApplication.lead_id)
                .order_by(
                    LoanApplication.lead_id,
                    LoanApplication.created_at.desc().nulls_last(),
                    LoanApplication.loan_application_id.desc(),
                )
            )
            amounts_by_lead = {lead_id: amount for lead_id, amount in amounts if amount is not None}
            for response in responses:
                if response.lead_id in amounts_by_lead:
                    response.requested_amount = amounts_by_lead[response.lead_id]

        # Resolve assigned agent from user_leads (not leads.assigned_agent_id)
        ul_map: dict[int, Optional[int]] = {}
        if lead_ids:
            ul_result = await self.db.execute(
                select(UserLead).where(UserLead.lead_id.in_(lead_ids))
            )
            for ul in ul_result.scalars().all():
                ul_map[ul.lead_id] = ul.user_id
        user_names: dict[int, Optional[str]] = {}
        for uid in {v for v in ul_map.values() if v is not None}:
            u = await self.db.get(User, int(uid))
            user_names[int(uid)] = u.user_name if u is not None else None
        for response in responses:
            uid = ul_map.get(response.lead_id)
            response.assigned_agent_id = uid
            response.assigned_agent_name = user_names.get(uid) if uid is not None else None

        return responses, total_count

    async def list_all_leads(
        self,
        *,
        page: int = 1,
        limit: int = 20,
        search: Optional[str] = None,
        phone_number: Optional[str] = None,
        status_id: Optional[int] = None,
        current_user_id: Optional[int] = None,
        is_admin: bool = True,
    ) -> tuple[list[LeadResponse], int, LeadCountsResponse]:
        """
        Return every lead page by page (newest first).

        This is the unfiltered counterpart to :meth:`search_leads`: soft-deleted
        rows are excluded and the caller pages through the complete set with
        ``page`` / ``limit``. It delegates to :meth:`search_leads` so the count,
        ordering and enrichment stay in one place.

        Additionally returns ``LeadCountsResponse`` with counts for:
        - ``all_leads``: total non soft-deleted leads (uses search_leads total_count)
        - ``not_yet_called``: leads with status ``NEW`` (not yet called)
        - ``interested``: leads with status ``INTERESTED``
        - ``follow_ups``: leads with status ``AGENT_FOLLOWUP``
        """
        logger.info(
                "Fetching all leads page=%s limit=%s search=%s phone_number=%s status_id=%s",
                page,
                limit,
                search,
                phone_number,
                status_id,
        )

        # Delegate to search_leads which already correctly computes total_count
        # for non soft-deleted leads with the given filters
        leads, total_count = await self.search_leads(
                page=page,
                limit=limit,
                search=search,
                phone_number=phone_number,
                status_id=status_id,
                current_user_id=current_user_id,
                is_admin=is_admin,
        )

        # Resolve status IDs for count categories using the full lead table
        # (search_leads already excludes soft-deleted, so we can count safely)
        new_status_id = await self.get_status_id(LookupConstants.LEAD_STATUS_NEW)
        interested_status_id = await self.get_status_id(LookupConstants.LEAD_STATUS_INTERESTED)
        agent_followup_status_id = await self.get_status_id(
                LookupConstants.LEAD_STATUS_AGENT_FOLLOWUP
        )

        # Build base conditions mirroring _lead_list_conditions (soft-deleted excluded)
        from sqlalchemy import select, func, or_ as sqlalchemy_or

        base_conditions = [Lead.deleted_at.is_(None)]

        if not is_admin and current_user_id is not None:
            base_conditions.append(
                Lead.lead_id.in_(
                    select(UserLead.lead_id).where(UserLead.user_id == int(current_user_id))
                )
            )

        if search and str(search).strip():
                pattern = "%" + str(search).strip().lower() + "%"
                base_conditions.append(
                    sqlalchemy_or(
                        func.lower(Lead.notes).like(pattern),
                        func.lower(Lead.customer_id).like(pattern),
                    )
                )

        # Count not_yet_called (status = NEW), respecting any active filters
        not_yet_called_count = await self.db.scalar(
                select(func.count(Lead.lead_id)).where(
                    *base_conditions,
                    Lead.status_id == new_status_id
                )
        ) or 0

        # Count interested (status = INTERESTED)
        interested_count = await self.db.scalar(
                select(func.count(Lead.lead_id)).where(
                    *base_conditions,
                    Lead.status_id == interested_status_id
                )
        ) or 0

        # Count follow-ups (status = AGENT_FOLLOWUP)
        follow_ups_count = await self.db.scalar(
                select(func.count(Lead.lead_id)).where(
                    *base_conditions,
                    Lead.status_id == agent_followup_status_id
                )
        ) or 0

        logger.info(
                "Lead counts computed: all=%s not_yet_called=%s interested=%s follow_ups=%s",
                total_count,
                not_yet_called_count,
                interested_count,
                follow_ups_count,
        )
        counts = LeadCountsResponse(
                all_leads=total_count,
                not_yet_called=not_yet_called_count,
                interested=interested_count,
                follow_ups=follow_ups_count,
        )

        return leads, total_count, counts

    async def assign_leads(self, user_id: int, lead_ids: list[int]) -> int:
        """Assign (or reassign) leads to a user. Replaces any existing assignment."""
        # Remove existing mappings for these leads
        await self.db.execute(delete(UserLead).where(UserLead.lead_id.in_(lead_ids)))
        for lid in lead_ids:
            self.db.add(UserLead(user_id=user_id, lead_id=lid))
        await self.db.flush()
        return len(lead_ids)

    async def unassign_leads(self, lead_ids: list[int]) -> int:
        result = await self.db.execute(delete(UserLead).where(UserLead.lead_id.in_(lead_ids)))
        await self.db.flush()
        return result.rowcount or 0
