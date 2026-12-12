"""Calling batch management: update, delete, list, and lookups.

Reusable service layer for the calling-batch management APIs.
"""

from __future__ import annotations

from datetime import UTC, datetime, time
from typing import Any, Optional

from fastapi import HTTPException, status
from sqlalchemy import exists, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.dbmodels.calling_batches import CallingBatch
from app.dbmodels.customer_details import CustomerDetail
from app.dbmodels.customer_details_error import CustomerDetailError
from app.dbmodels.leads import Lead
from app.schemas.calling_batch import (
    BatchErrorRecordResponse,
    CallingBatchNameResponse,
    CallingBatchResponse,
    DeleteCallingBatchRequest,
    GetBatchRecordsByNameRequest,
    GetCallingBatchByIdRequest,
    GetCallingBatchByNameRequest,
    ListBatchErrorRecordsRequest,
    ListBatchesRequest,
    ReprocessErrorRecordRequest,
    ReprocessErrorResponse,
    UpdateCallingBatchRequest,
)
from app.schemas.customer import CustomerCreate, CustomerErrorResponse, CustomerResponse
from app.schemas.lead import LeadCreate
from app.services.property_project_service import resolve_active_property_project_id
from app.utils.audit_logger import create_audit_log
from app.utils.constants import BatchConstants, LookupConstants
from app.utils.crud import resolve_lookup_id, resolve_lookup_id_by_id
from app.utils.logger import get_logger
from app.utils.messages import BatchMessages
from app.utils.pagination import PaginatedResult

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# Module-level helpers (used by upload service)
# ---------------------------------------------------------------------------
async def next_batch_id(db: AsyncSession) -> int:
    """Return the next ``batch_id`` value from the sequence.

    The upload service calls this to reserve an id before the batch row is
    inserted, so the generated ``batch_name`` can include the id.
    """
    result = await db.execute(
        select(func.nextval("calling_batches_batch_id_seq"))
    )
    return int(result.scalar_one())


def build_batch_name(batch_id: int) -> str:
    """Build the standard batch name ``Batch-<date>-<id>``.

    The padded id is zero-padded to three digits, e.g. ``Batch-2026-09-28-056``.
    """
    from app.utils.constants import BatchConstants

    date_part = datetime.now(UTC).strftime(BatchConstants.NAME_DATE_FORMAT)
    id_part = str(batch_id).zfill(BatchConstants.NAME_ID_PADDING)
    return f"{BatchConstants.NAME_PREFIX}-{date_part}-{id_part}"


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------
class CallingBatchService:
    """Business rules for the calling-batch management endpoints."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _clean(value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = str(value).strip()
        return cleaned or None

    async def _resolve_status_id(self, status_id: Optional[int]) -> int:
        """Validate a BATCH_STATUS lookup id supplied by the UI."""
        if status_id is None:
            raise ValueError(BatchMessages.BATCH_STATUS_NOT_FOUND.format(code="None"))
        try:
            return await resolve_lookup_id_by_id(
                self.db, LookupConstants.BATCH_STATUS, int(status_id)
            )
        except ValueError as exc:
            raise ValueError(
                BatchMessages.BATCH_STATUS_NOT_FOUND.format(code=str(status_id))
            ) from exc

    async def _resolve_draft_status_id(self) -> int:
        """Resolve DRAFT status id from BATCH_STATUS lookup."""
        return await resolve_lookup_id(
            self.db, LookupConstants.BATCH_STATUS, "DRAFT"
        )

    async def _get_active_batch(self, batch_id: int, *, for_update: bool = False) -> CallingBatch:
        """Fetch a batch that is not soft deleted."""
        query = (
            select(CallingBatch)
            .where(
                CallingBatch.batch_id == int(batch_id),
                CallingBatch.deleted_at.is_(None),
            )
            .options(selectinload(CallingBatch.status))
        )
        if for_update:
            query = query.with_for_update()
        result = await self.db.execute(query)
        batch = result.scalars().first()
        if batch is None:
            raise ValueError(BatchMessages.BATCH_NOT_FOUND)
        return batch

    async def _get_batch_by_name(
        self, batch_name: str
    ) -> CallingBatch:
        """Fetch the most recent batch with this name (trimmed, case-insensitive)."""
        result = await self.db.execute(
            select(CallingBatch)
            .where(
                func.lower(CallingBatch.batch_name) == batch_name.strip().lower(),
                CallingBatch.deleted_at.is_(None),
            )
            .order_by(
                CallingBatch.created_at.desc().nullslast(),
                CallingBatch.batch_id.desc(),
            )
            .options(selectinload(CallingBatch.status))
            .limit(1)
        )
        batch = result.scalars().first()
        if batch is None:
            raise ValueError(BatchMessages.BATCH_NOT_FOUND_BY_NAME)
        return batch

    @staticmethod
    def to_response(batch: CallingBatch) -> CallingBatchResponse:
        """Convert a CallingBatch model to the response schema."""
        response = CallingBatchResponse.model_validate(batch)
        if batch.status:
            response.status_code = batch.status.code
        if batch.property_project:
            response.property_project_code = batch.property_project.project_code
            response.property_project_name = batch.property_project.project_name
        return response

    async def _audit(
        self,
        action: str,
        target_id: Optional[int],
        actor_user_id: Optional[int],
        details: str,
    ) -> None:
        """Record an audit row in this session, so it commits with the write."""
        await create_audit_log(
            self.db,
            action=action,
            actor_user_id=actor_user_id,
            target_type=BatchConstants.AUDIT_TARGET_TYPE,
            target_id=target_id,
            details=details,
        )

    # ------------------------------------------------------------------
    # Update
    # ------------------------------------------------------------------
    async def update_batch(
        self,
        payload: UpdateCallingBatchRequest,
        actor_user_id: Optional[int] = None,
    ) -> CallingBatchResponse:
        """Update a calling batch. Only supplied, non-null fields change."""
        batch = await self._get_active_batch(payload.batch_id, for_update=True)
        supplied = payload.model_fields_set

        project_id = batch.property_project_id
        if payload.property_project_id is not None and payload.property_project_id != project_id:
            if batch.property_project_locked or batch.status is None or batch.status.code != "DRAFT":
                raise ValueError(BatchMessages.BATCH_PROJECT_LOCKED)
            project_id = await resolve_active_property_project_id(self.db, payload.property_project_id)

        if "batch_name" in supplied:
            name = self._clean(payload.batch_name)
            if not name:
                raise ValueError(BatchMessages.BATCH_NAME_REQUIRED)
            # Check for duplicate name (excluding this batch)
            dup = await self.db.execute(
                select(CallingBatch.batch_id).where(
                    CallingBatch.batch_id != payload.batch_id,
                    func.lower(CallingBatch.batch_name) == name.lower(),
                    CallingBatch.deleted_at.is_(None),
                )
            )
            if dup.scalars().first():
                raise ValueError(BatchMessages.BATCH_NAME_EXISTS.format(batch_name=name))
            batch.batch_name = name

        if "max_attempts" in supplied and payload.max_attempts is not None:
            batch.max_attempts = payload.max_attempts

        if "retry_after_minutes" in supplied and payload.retry_after_minutes is not None:
            batch.retry_after_minutes = payload.retry_after_minutes

        if "calling_start_time" in supplied:
            batch.calling_start_time = payload.calling_start_time

        if "calling_end_time" in supplied:
            batch.calling_end_time = payload.calling_end_time

        if "status_id" in supplied and payload.status_id is not None:
            batch.status_id = await self._resolve_status_id(payload.status_id)
        # Apply the project and status in the same flush so a Draft can be
        # assigned and made Ready in a single request.
        batch.property_project_id = project_id

        # Validate time window if both are present after update
        if batch.calling_start_time and batch.calling_end_time:
            if batch.calling_start_time >= batch.calling_end_time:
                raise ValueError(
                    BatchMessages.BATCH_TIME_WINDOW_INVALID.format(
                        start=batch.calling_start_time, end=batch.calling_end_time
                    )
                )

        batch.updated_by = actor_user_id
        await self.db.flush()
        await self.db.refresh(batch)

        changed = ",".join(sorted(supplied - {"batch_id"})) or "none"
        await self._audit(
            BatchConstants.AUDIT_ACTION_UPDATE,
            batch.batch_id,
            actor_user_id,
            f"Calling batch {batch.batch_id} updated, changed={changed}",
        )

        logger.info("Calling batch updated batch_id=%s", batch.batch_id)
        return self.to_response(batch)

    # ------------------------------------------------------------------
    # Delete (soft)
    # ------------------------------------------------------------------
    async def delete_batch(
        self,
        payload: DeleteCallingBatchRequest,
        actor_user_id: Optional[int] = None,
    ) -> dict:
        """Soft delete a Draft batch and records owned only by that batch."""
        batch = await self._get_active_batch(payload.batch_id, for_update=True)
        if batch.status is None or batch.status.code != "DRAFT":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=BatchMessages.BATCH_DELETE_DRAFT_ONLY,
            )

        deleted_at = datetime.now(UTC)

        # Customer rows are global and may be reused by later batches. Only a
        # customer created by this batch with no active lead outside this batch
        # is owned exclusively by the batch and can be soft deleted with it.
        customer_id_result = await self.db.execute(
            select(Lead.customer_id)
            .join(CustomerDetail, CustomerDetail.customer_id == Lead.customer_id)
            .where(
                Lead.calling_batch_id == batch.batch_id,
                Lead.deleted_at.is_(None),
                CustomerDetail.deleted_at.is_(None),
            )
            .distinct()
        )
        batch_customer_ids = set(customer_id_result.scalars().all())

        deletable_customer_ids: list[str] = []
        if batch_customer_ids:
            external_active_lead = exists(
                select(Lead.lead_id).where(
                    Lead.customer_id == CustomerDetail.customer_id,
                    Lead.deleted_at.is_(None),
                    or_(
                        Lead.calling_batch_id != batch.batch_id,
                        Lead.calling_batch_id.is_(None),
                    ),
                )
            )
            deletable_result = await self.db.execute(
                select(CustomerDetail.customer_id)
                .where(
                    CustomerDetail.customer_id.in_(batch_customer_ids),
                    CustomerDetail.batch_id == batch.batch_id,
                    CustomerDetail.deleted_at.is_(None),
                    ~external_active_lead,
                )
                .with_for_update()
            )
            deletable_customer_ids = list(deletable_result.scalars().all())

        lead_result = await self.db.execute(
            update(Lead)
            .where(
                Lead.calling_batch_id == batch.batch_id,
                Lead.deleted_at.is_(None),
            )
            .values(
                deleted_at=deleted_at,
                deleted_by=actor_user_id,
                updated_by=actor_user_id,
                updated_at=deleted_at,
            )
        )
        error_result = await self.db.execute(
            update(CustomerDetailError)
            .where(
                CustomerDetailError.batch_id == batch.batch_id,
                CustomerDetailError.deleted_at.is_(None),
            )
            .values(
                deleted_at=deleted_at,
                deleted_by=actor_user_id,
                updated_by=actor_user_id,
                updated_at=deleted_at,
            )
        )

        deleted_customers = 0
        if deletable_customer_ids:
            customer_result = await self.db.execute(
                update(CustomerDetail)
                .where(
                    CustomerDetail.customer_id.in_(deletable_customer_ids),
                    CustomerDetail.deleted_at.is_(None),
                )
                .values(
                    deleted_at=deleted_at,
                    deleted_by=actor_user_id,
                    updated_by=actor_user_id,
                    updated_at=deleted_at,
                )
            )
            deleted_customers = customer_result.rowcount or 0

        batch.deleted_at = deleted_at
        batch.deleted_by = actor_user_id
        batch.updated_by = actor_user_id
        batch.updated_at = deleted_at

        await self.db.flush()

        deleted_leads = lead_result.rowcount or 0
        deleted_errors = error_result.rowcount or 0
        preserved_shared_customers = len(batch_customer_ids) - len(
            deletable_customer_ids
        )

        await self._audit(
            BatchConstants.AUDIT_ACTION_DELETE,
            batch.batch_id,
            actor_user_id,
            f"Calling batch {batch.batch_name} (id={batch.batch_id}) soft deleted: "
            f"leads={deleted_leads}, customers={deleted_customers}, "
            f"shared_customers_preserved={preserved_shared_customers}, "
            f"errors={deleted_errors}",
        )

        logger.info(
            "Calling batch soft deleted batch_id=%s leads=%s customers=%s "
            "shared_customers=%s errors=%s",
            batch.batch_id,
            deleted_leads,
            deleted_customers,
            preserved_shared_customers,
            deleted_errors,
        )
        return {
            "batch_id": batch.batch_id,
            "previous_status": "DRAFT",
            "deleted_leads": deleted_leads,
            "deleted_customers": deleted_customers,
            "preserved_shared_customers": preserved_shared_customers,
            "deleted_error_records": deleted_errors,
        }

    # ------------------------------------------------------------------
    # Get by name
    # ------------------------------------------------------------------
    async def get_batch_by_name(
        self, payload: GetCallingBatchByNameRequest
    ) -> CallingBatchResponse:
        """Get a calling batch by name (most recent if duplicates)."""
        batch = await self._get_batch_by_name(payload.batch_name)
        logger.info("Calling batch fetched by name batch_id=%s", batch.batch_id)
        return self.to_response(batch)

    # ------------------------------------------------------------------
    # Get by id
    # ------------------------------------------------------------------
    async def get_batch_by_id(
        self, payload: GetCallingBatchByIdRequest
    ) -> CallingBatchResponse:
        """Get a calling batch by id (active, not soft deleted)."""
        batch = await self._get_active_batch(payload.batch_id)
        logger.info("Calling batch fetched by id batch_id=%s", batch.batch_id)
        return self.to_response(batch)

    # ------------------------------------------------------------------
    # List batches (paginated, ordered by created_at desc)
    # ------------------------------------------------------------------
    async def list_batches(
        self, payload: ListBatchesRequest
    ) -> tuple[list[CallingBatchResponse], int]:
        """List calling batches with optional search, ordered newest first."""
        conditions: list[Any] = [CallingBatch.deleted_at.is_(None)]

        if payload.property_project_id is not None:
            conditions.append(CallingBatch.property_project_id == payload.property_project_id)

        if payload.search and str(payload.search).strip():
            pattern = f"%{str(payload.search).strip().lower()}%"
            conditions.append(
                or_(
                    func.lower(CallingBatch.batch_name).like(pattern),
                    func.lower(CallingBatch.source_file).like(pattern),
                )
            )

        base_query = select(CallingBatch).where(*conditions)
        total_count = await PaginatedResult.get_total_count(self.db, base_query)

        result = await self.db.execute(
            PaginatedResult.apply_pagination(
                base_query.order_by(
                    CallingBatch.created_at.desc().nullslast(),
                    CallingBatch.batch_id.desc(),
                ).options(selectinload(CallingBatch.status)),
                payload.page,
                payload.limit,
            )
        )
        batches = result.scalars().all()
        return [self.to_response(batch) for batch in batches], total_count

    # ------------------------------------------------------------------
    # List batch names (id + name only, unpaginated, newest first)
    # ------------------------------------------------------------------
    async def list_batch_names(
        self,
    ) -> list[CallingBatchNameResponse]:
        """Return id + name of every active calling batch, newest first."""
        result = await self.db.execute(
            select(CallingBatch)
            .where(CallingBatch.deleted_at.is_(None))
            .order_by(
                CallingBatch.created_at.desc().nullslast(),
                CallingBatch.batch_id.desc(),
            )
        )
        batches = result.scalars().all()
        return [
            CallingBatchNameResponse(batch_id=b.batch_id, batch_name=b.batch_name)
            for b in batches
        ]

    # ------------------------------------------------------------------
    # Get batch records by batch name (paginated)
    # ------------------------------------------------------------------
    async def get_batch_records_by_name(
        self, payload: GetBatchRecordsByNameRequest
    ) -> tuple[list[dict], int]:
        """Get customers linked by this batch's leads and its active errors."""
        batch = await self._get_batch_by_name(payload.batch_name)

        customer_query = (
            select(CustomerDetail)
            .join(Lead, Lead.customer_id == CustomerDetail.customer_id)
            .where(
                Lead.calling_batch_id == batch.batch_id,
                Lead.deleted_at.is_(None),
                CustomerDetail.deleted_at.is_(None),
            )
        )
        customer_count = await PaginatedResult.get_total_count(self.db, customer_query)

        customer_result = await self.db.execute(
            PaginatedResult.apply_pagination(
                customer_query.order_by(Lead.lead_id.asc()),
                payload.page,
                payload.limit,
            )
        )
        customers = customer_result.scalars().all()
        customer_items = [
            CustomerResponse.model_validate(customer).model_dump() | {"batch_id": batch.batch_id}
            for customer in customers
        ]

        # Get error records
        error_query = select(CustomerDetailError).where(
            CustomerDetailError.batch_id == batch.batch_id,
            CustomerDetailError.deleted_at.is_(None),
        )
        error_count = await PaginatedResult.get_total_count(self.db, error_query)

        error_result = await self.db.execute(
            PaginatedResult.apply_pagination(
                error_query.order_by(CustomerDetailError.customer_error_detail_id.asc()),
                payload.page,
                payload.limit,
            )
        )
        errors = error_result.scalars().all()
        error_items = [CustomerErrorResponse.model_validate(e).model_dump() for e in errors]

        total_count = customer_count + error_count
        return {"customers": customer_items, "errors": error_items, "total_customers": customer_count, "total_errors": error_count}, total_count

    # ------------------------------------------------------------------
    # List unresolved error records for a batch (paginated)
    # ------------------------------------------------------------------
    async def list_error_records(
        self, payload: ListBatchErrorRecordsRequest
    ) -> tuple[list[BatchErrorRecordResponse], int]:
        """List active CSV error rows in their original row/error order."""
        try:
            await self._get_active_batch(payload.batch_id)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=BatchMessages.BATCH_NOT_FOUND,
            ) from exc

        query = select(CustomerDetailError).where(
            CustomerDetailError.batch_id == payload.batch_id,
            CustomerDetailError.deleted_at.is_(None),
        )
        total_count = await PaginatedResult.get_total_count(self.db, query)
        result = await self.db.execute(
            PaginatedResult.apply_pagination(
                query.order_by(
                    CustomerDetailError.row_number.asc().nullslast(),
                    CustomerDetailError.customer_error_detail_id.asc(),
                ),
                payload.page,
                payload.limit,
            )
        )
        items = [
            BatchErrorRecordResponse.model_validate(row)
            for row in result.scalars().all()
        ]
        return items, total_count

    # ------------------------------------------------------------------
    # Reprocess error record (single)
    # ------------------------------------------------------------------
    async def reprocess_error_record(
        self,
        payload: ReprocessErrorRecordRequest,
        actor_user_id: Optional[int] = None,
    ) -> ReprocessErrorResponse:
        """Reprocess a single error record.

        Reuses or creates the customer, then adds a lead using the same rules
        as the CSV upload.
        """
        from app.services.customer_service import CustomerService
        from app.services.lead_service import LeadService

        customer_service = CustomerService(self.db)
        lead_service = LeadService(self.db)

        # Serialize repairs in a batch so duplicate checks and counters stay in sync.
        batch = await self._get_active_batch(payload.batch_id, for_update=True)
        original_batch_status = batch.status.code if batch.status else None
        original_total_records = int(batch.total_records or 0)
        original_valid_records = int(batch.valid_records or 0)
        original_error_records = int(batch.error_records or 0)
        original_skipped_records = int(batch.skipped_records or 0)

        # Verify error record exists and belongs to batch
        error_query = (
            select(CustomerDetailError)
            .where(
                CustomerDetailError.customer_error_detail_id == payload.error_id,
                CustomerDetailError.batch_id == payload.batch_id,
                CustomerDetailError.deleted_at.is_(None),
            )
            .with_for_update()
        )
        error_result = await self.db.execute(error_query)
        error_record = error_result.scalars().first()

        if not error_record:
            raise ValueError(BatchMessages.BATCH_ERROR_RECORD_NOT_FOUND)

        try:
            # Build customer payload from request (allows overrides)
            customer_payload = CustomerCreate(
                batch_id=payload.batch_id,
                first_name=payload.first_name,
                middle_name=payload.middle_name,
                last_name=payload.last_name,
                date_of_birth=payload.date_of_birth,
                gender_id=payload.gender_id,
                pan_number=payload.pan_number,
                aadhaar_last4=payload.aadhaar_last4,
                primary_phone=payload.primary_phone,
                secondary_phone=payload.secondary_phone,
                email=payload.email,
                primary_address=payload.primary_address,
                secondary_address=payload.secondary_address,
                occupation=payload.occupation,
            )

            customer_result = await customer_service.get_or_create_customer(
                customer_payload, actor_user_id=actor_user_id
            )
            customer = customer_result.customer

            # Create lead with NEW status
            lead = await lead_service.create_lead(
                LeadCreate(
                    customer_id=customer.customer_id,
                    calling_batch_id=payload.batch_id,
                ),
                actor_user_id=actor_user_id,
            )

            # Soft delete the error record since it's now reprocessed
            resolved_at = datetime.now(UTC)
            error_record.deleted_at = resolved_at
            error_record.deleted_by = actor_user_id
            error_record.updated_at = resolved_at
            error_record.updated_by = actor_user_id

            # Keep the batch counters in sync: one error row became valid,
            # total is unchanged.
            valid_before = original_valid_records
            batch.valid_records = valid_before + 1
            batch.error_records = max(original_error_records - 1, 0)
            batch.updated_at = resolved_at
            batch.updated_by = actor_user_id
            batch_status = original_batch_status
            if valid_before == 0 and original_batch_status == "STOPPED":
                batch.status_id = await self._resolve_draft_status_id()
                batch_status = "DRAFT"

            await self._audit(
                BatchConstants.AUDIT_ACTION_LIST_RECORDS,
                payload.batch_id,
                actor_user_id,
                f"Reprocessed error record {payload.error_id} for batch {payload.batch_id}",
            )
            await self.db.commit()

            logger.info(
                "Error record reprocessed error_id=%s batch_id=%s customer_id=%s lead_id=%s",
                payload.error_id,
                payload.batch_id,
                customer.customer_id,
                lead.lead_id,
            )

            return ReprocessErrorResponse(
                error_id=payload.error_id,
                batch_id=payload.batch_id,
                status="success",
                customer_id=customer.customer_id,
                customer_action=customer_result.action,
                duplicate_customer=customer_result.action == "REUSED",
                lead_id=lead.lead_id,
                batch_status=batch_status,
                total_records=original_total_records,
                valid_records=int(batch.valid_records or 0),
                error_records=int(batch.error_records or 0),
                skipped_records=original_skipped_records,
                error_message=None,
            )

        except ValueError as exc:
            await self.db.rollback()
            logger.warning(
                "Error record reprocess failed error_id=%s batch_id=%s error=%s",
                payload.error_id,
                payload.batch_id,
                str(exc),
            )
            return ReprocessErrorResponse(
                error_id=payload.error_id,
                batch_id=payload.batch_id,
                status="failed",
                customer_id=None,
                customer_action=None,
                duplicate_customer=False,
                lead_id=None,
                batch_status=original_batch_status,
                total_records=original_total_records,
                valid_records=original_valid_records,
                error_records=original_error_records,
                skipped_records=original_skipped_records,
                error_message=str(exc),
            )
