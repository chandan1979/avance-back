"""Customer creation, validation and duplicate checks.

Every function here is deliberately generic and free of CSV knowledge so it can
be reused by any future feature that needs to create a customer or verify a
phone number. The upload service is only one caller.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Optional

from sqlalchemy import select, or_, func, literal_column
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.dbmodels.calling_batches import CallingBatch
from app.dbmodels.leads import Lead
from app.dbmodels.user_leads import UserLead
from app.dbmodels.lookup_values import LookupValue
from app.configurations.settings import get_settings
from app.dbmodels.customer_details import CustomerDetail
from app.dbmodels.customer_details_error import CustomerDetailError
from app.schemas.customer import (
    CustomerCreate,
    CustomerErrorResponse,
    CustomerResolutionResult,
    CustomerResponse,
)
from app.utils.duplicates import duplicate_exists
from app.utils.constants import LookupConstants
from app.utils.crud import resolve_lookup_id_by_id
from app.utils.logger import get_logger
from app.utils.messages import CustomerMessages
from app.utils.pagination import PaginatedResult

logger = get_logger(__name__)

# A national (country-code-stripped) subscriber number: 10 digits starting
# with 6-9, the range Indian mobile operators actually allocate. Without the
# leading-digit restriction "5876543210" would be accepted as a valid Indian
# mobile number.
_PHONE_RE = re.compile(r"[6-9]\d{9}")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PRIMARY_PHONE_DIGITS = literal_column("regexp_replace(primary_phone, '[^0-9]', '', 'g')")

DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%Y/%m/%d", "%d-%m-%Y", "%Y/%m/%d")


# ---------------------------------------------------------------------------
# Value normalisation helpers (reusable, side-effect free)
# ---------------------------------------------------------------------------
def normalize_phone(value: Optional[str]) -> Optional[str]:
    """Normalize a phone number to E.164: country code first, then the number.

    India is assumed (``DEFAULT_COUNTRY_CODE``, default ``91``), so a valid
    result looks like ``+919876543210``. Returns ``None`` when the value is
    not a valid number for the configured country.

    The number **must** already carry the country code. A bare 10 digit value
    is rejected rather than silently assumed to be Indian, because
    ``+9876543210`` is not a reachable Indian number: it omits the ``91``.
    """
    if value is None:
        return None
    digits = re.sub(r"\D", "", str(value))
    if not digits:
        return None

    cc = re.sub(r"\D", "", get_settings().default_country_code)
    national = _PHONE_RE.pattern
    if not digits.startswith(cc):
        return None
    local = digits[len(cc):]
    if not re.fullmatch(national, local):
        return None
    return f"+{digits}"


def clean_str(value: Optional[str]) -> Optional[str]:
    """Trim a string, returning ``None`` for blank values."""
    if value is None:
        return None
    cleaned = str(value).strip()
    return cleaned or None


def normalize_email(value: Optional[str]) -> Optional[str]:
    """Trim and validate an email address, returning ``None`` when invalid."""
    cleaned = clean_str(value)
    if cleaned is None:
        return None
    return cleaned if _EMAIL_RE.match(cleaned) else None


def parse_date(value: object) -> Optional[date]:
    """Parse a date from a date object, a datetime or a string in known formats."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raw = str(value).strip()
    if not raw:
        return None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


# ---------------------------------------------------------------------------
# Duplicate check (reusable, point 10)
# ---------------------------------------------------------------------------
async def is_duplicate_phone(
    db: AsyncSession,
    phone: str,
    *,
    exclude_customer_id: Optional[str] = None,
) -> bool:
    """Return ``True`` when ``phone`` already exists in ``customer_details``.

    Checks both ``primary_phone`` and ``secondary_phone`` so a number cannot be
    registered twice in either role. Soft-deleted rows are ignored.

    The matching itself is delegated to
    :func:`~app.utils.duplicates.duplicate_exists`, shared with the other
    feature-level duplicate checks; this function only names the columns and
    the customer-specific arguments.

    Args:
        phone: An already-normalized 10 digit number.
        exclude_customer_id: Ignore this customer, so an update that keeps the
            same number is not treated as a duplicate.
    """
    return await duplicate_exists(
        db,
        [CustomerDetail.primary_phone, CustomerDetail.secondary_phone],
        phone,
        deleted_at_column=CustomerDetail.deleted_at,
        exclude_column=CustomerDetail.customer_id,
        exclude_value=exclude_customer_id,
        # Digits only after ``normalize_phone``, so no case folding is needed.
        case_insensitive=False,
        trim=False,
    )


# ---------------------------------------------------------------------------
# Customer service
# ---------------------------------------------------------------------------
class CustomerService:
    """Reusable customer creation and duplicate-check helpers."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def _find_by_primary_phone(self, phone: str) -> Optional[CustomerDetail]:
        return await self.db.scalar(
            select(CustomerDetail).where(
                CustomerDetail.deleted_at.is_(None),
                _PRIMARY_PHONE_DIGITS == phone.removeprefix("+"),
            )
        )

    async def get_or_create_customer(
        self, payload: CustomerCreate, actor_user_id: Optional[int] = None
    ) -> CustomerResolutionResult:
        """Resolve the active customer for this primary phone, or insert one.

        Reused customers keep their stored details. The result explicitly reports
        whether the customer was created or reused. The caller owns the transaction.
        """
        first_name = clean_str(payload.first_name)
        if not first_name:
            raise ValueError(CustomerMessages.FIRST_NAME_REQUIRED)

        raw_phone = clean_str(payload.primary_phone)
        if not raw_phone:
            raise ValueError(CustomerMessages.PRIMARY_PHONE_REQUIRED)

        phone = normalize_phone(raw_phone)
        if not phone:
            raise ValueError(
                CustomerMessages.INVALID_PHONE.format(phone=raw_phone)
            )

        secondary_phone = None
        raw_secondary_phone = clean_str(payload.secondary_phone)
        if raw_secondary_phone:
            secondary_phone = normalize_phone(raw_secondary_phone)
            if not secondary_phone:
                raise ValueError(CustomerMessages.INVALID_SECONDARY_PHONE)

        email = None
        raw_email = clean_str(payload.email)
        if raw_email:
            email = normalize_email(raw_email)
            if not email:
                raise ValueError(
                    CustomerMessages.INVALID_EMAIL.format(email=raw_email)
                )

        gender_id = payload.gender_id
        if gender_id is not None:
            try:
                gender_id = await resolve_lookup_id_by_id(
                    self.db, LookupConstants.GENDER, gender_id
                )
            except ValueError as exc:
                raise ValueError(
                    CustomerMessages.INVALID_GENDER.format(value=payload.gender_id)
                ) from exc

        customer = await self._find_by_primary_phone(phone)
        if customer is not None:
            return CustomerResolutionResult(
                customer=CustomerResponse.model_validate(customer),
                action="REUSED",
            )

        if await is_duplicate_phone(self.db, phone):
            # A matching primary phone may have been committed since the first read.
            customer = await self._find_by_primary_phone(phone)
            if customer is not None:
                return CustomerResolutionResult(
                    customer=CustomerResponse.model_validate(customer),
                    action="REUSED",
                )
            raise ValueError(CustomerMessages.DUPLICATE_PHONE.format(phone=phone))

        statement = insert(CustomerDetail).values(
            batch_id=payload.batch_id,
            first_name=first_name,
            middle_name=clean_str(payload.middle_name),
            last_name=clean_str(payload.last_name),
            date_of_birth=payload.date_of_birth,
            gender_id=gender_id,
            pan_number=clean_str(payload.pan_number),
            aadhaar_last4=clean_str(payload.aadhaar_last4),
            primary_phone=phone,
            secondary_phone=secondary_phone,
            email=email,
            primary_address=clean_str(payload.primary_address),
            secondary_address=clean_str(payload.secondary_address),
            occupation=clean_str(payload.occupation),
            created_by=actor_user_id,
        ).on_conflict_do_nothing(
            index_elements=[_PRIMARY_PHONE_DIGITS],
            index_where=CustomerDetail.deleted_at.is_(None),
        ).returning(CustomerDetail)
        customer = await self.db.scalar(statement)
        if customer is None:
            customer = await self._find_by_primary_phone(phone)
            if customer is None:
                raise ValueError(CustomerMessages.CUSTOMER_CHANGED_DURING_IMPORT)
            return CustomerResolutionResult(
                customer=CustomerResponse.model_validate(customer),
                action="REUSED",
            )

        logger.info(
            "Customer created customer_detail_id=%s customer_id=%s batch_id=%s",
            customer.customer_detail_id,
            customer.customer_id,
            customer.batch_id,
        )
        return CustomerResolutionResult(
            customer=CustomerResponse.model_validate(customer),
            action="CREATED",
        )

    async def create_customer_error(
        self,
        *,
        batch_id: int,
        row_number: int,
        error_message: str,
        actor_user_id: Optional[int] = None,
        **row_values: object,
    ) -> CustomerDetailError:
        """Persist one failed CSV row into ``customer_details_error``.

        The row is stored exactly as it was supplied so the operator can see
        and correct it later. No validation is applied here - the row is
        invalid by definition.
        """
        error_row = CustomerDetailError(
            batch_id=batch_id,
            row_number=row_number,
            error_message=error_message,
            first_name=clean_str(row_values.get("first_name")) or "UNKNOWN",
            middle_name=clean_str(row_values.get("middle_name")),
            last_name=clean_str(row_values.get("last_name")),
            date_of_birth=parse_date(row_values.get("date_of_birth")),
            gender_id=row_values.get("gender_id"),
            pan_number=clean_str(row_values.get("pan_number")),
            aadhaar_last4=clean_str(row_values.get("aadhaar_last4")),
            primary_phone=clean_str(row_values.get("primary_phone")) or "",
            secondary_phone=clean_str(row_values.get("secondary_phone")),
            email=clean_str(row_values.get("email")),
            primary_address=clean_str(row_values.get("primary_address")),
            secondary_address=clean_str(row_values.get("secondary_address")),
            occupation=clean_str(row_values.get("occupation")),
            created_by=actor_user_id,
        )
        self.db.add(error_row)
        await self.db.flush()

        logger.info(
            "Customer error recorded row_number=%s batch_id=%s error=%s",
            row_number,
            batch_id,
            error_message,
        )
        return error_row

    async def list_all_errors_for_batch(
        self, batch_id: int
    ) -> list[CustomerErrorResponse]:
        """Return every error row stored for a batch, oldest first.

        The upload API returns the full error set so the caller sees every row
        that failed, not just the first page. Ordered by the primary key so the
        order matches the CSV row order the errors were raised from.
        """
        result = await self.db.execute(
            select(CustomerDetailError)
            .where(
                CustomerDetailError.batch_id == batch_id,
                CustomerDetailError.deleted_at.is_(None),
            )
            .order_by(CustomerDetailError.customer_error_detail_id.asc())
        )
        return [CustomerErrorResponse.model_validate(row) for row in result.scalars().all()]

    @staticmethod
    def _full_name(customer: CustomerDetail) -> Optional[str]:
        """Combine first_name middle_name last_name, skipping blanks."""
        parts = [
            str(part).strip()
            for part in (
                customer.first_name,
                customer.middle_name,
                customer.last_name,
            )
            if part and str(part).strip()
        ]
        return " ".join(parts) or None

    async def get_customer_counts(self, current_user_id: Optional[int] = None, is_admin: bool = True) -> dict:
        """Return customer count statistics."""

        # Total customers count
        total_result = await self.db.execute(
            select(func.count()).select_from(CustomerDetail).where(
                CustomerDetail.deleted_at.is_(None),
                *([] if is_admin or current_user_id is None else [
                    CustomerDetail.customer_id.in_(
                        select(Lead.customer_id).where(
                            Lead.lead_id.in_(
                                select(UserLead.lead_id).where(UserLead.user_id == int(current_user_id))
                            ),
                            Lead.deleted_at.is_(None),
                        )
                    )
                ]),
            )
        )
        total_customers_count = total_result.scalar() or 0

        # Customers added this month
        now = datetime.now(timezone.utc)
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        # Get batch IDs created this month
        batch_result = await self.db.execute(
            select(CallingBatch.batch_id).where(
                CallingBatch.created_at >= month_start,
                CallingBatch.deleted_at.is_(None),
            )
        )
        batch_ids = [row[0] for row in batch_result.all()]
        customers_added_this_month = 0
        if batch_ids:
            cust_result = await self.db.execute(
                select(func.count()).select_from(CustomerDetail).where(
                    CustomerDetail.batch_id.in_(batch_ids),
                    CustomerDetail.deleted_at.is_(None),
                )
            )
            customers_added_this_month = cust_result.scalar() or 0

        # Followup count - leads with status AGENT_FOLLOWUP
        # First find the lookup_id for AGENT_FOLLOWUP in LEAD_STATUS
        lookup_result = await self.db.execute(
            select(LookupValue.lookup_id).where(
                LookupValue.lookup_type == "LEAD_STATUS",
                LookupValue.code == "AGENT_FOLLOWUP",
            )
        )
        followup_lookup_id = lookup_result.scalar()
        followup_count = 0
        if followup_lookup_id:
            followup_result = await self.db.execute(
                select(func.count()).select_from(Lead).where(
                    Lead.status_id == followup_lookup_id,
                    Lead.deleted_at.is_(None),
                    *([] if is_admin or current_user_id is None else [
                        Lead.lead_id.in_(
                            select(UserLead.lead_id).where(UserLead.user_id == int(current_user_id))
                        )
                    ]),
                )
            )
            followup_count = followup_result.scalar() or 0

        return {
            "total_customers_count": total_customers_count,
            "customers_added_this_month": customers_added_this_month,
            "followup_count": followup_count,
        }

    async def list_all_customers(
        self, *, page: int = 1, limit: int = 20, search: Optional[str] = None,
        customers_added_this_month: bool = False,
        followup_only: bool = False,
        current_user_id: Optional[int] = None,
        is_admin: bool = True,
    ) -> tuple[list[CustomerResponse], int]:
        """Return every customer page by page (newest first).

        Soft-deleted rows are excluded and the caller pages through the complete
        set with ``page`` / ``limit``.
        """
        base_query = select(CustomerDetail).where(
            CustomerDetail.deleted_at.is_(None)
        )
        if not is_admin and current_user_id is not None:
            base_query = base_query.where(
                CustomerDetail.customer_id.in_(
                    select(Lead.customer_id).where(
                        Lead.lead_id.in_(
                            select(UserLead.lead_id).where(UserLead.user_id == int(current_user_id))
                        ),
                        Lead.deleted_at.is_(None),
                    )
                )
            )
        if search:
            search_lower = search.lower()
            # Build full name concatenation for searching
            full_name_expr = func.concat(
                func.coalesce(CustomerDetail.first_name, ""),
                " ",
                func.coalesce(CustomerDetail.middle_name, ""),
                " ",
                func.coalesce(CustomerDetail.last_name, ""),
            )
            base_query = base_query.where(
                or_(
                    func.lower(CustomerDetail.first_name).contains(search_lower),
                    func.lower(CustomerDetail.middle_name).contains(search_lower),
                    func.lower(CustomerDetail.last_name).contains(search_lower),
                    func.lower(CustomerDetail.primary_phone).contains(search_lower),
                    func.lower(full_name_expr).contains(search_lower),
                )
            )

        # Filter by customers added this month
        if customers_added_this_month:
            now = datetime.now(timezone.utc)
            month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            batch_result = await self.db.execute(
                select(CallingBatch.batch_id).where(
                    CallingBatch.created_at >= month_start,
                    CallingBatch.deleted_at.is_(None),
                )
            )
            batch_ids = [row[0] for row in batch_result.all()]
            if batch_ids:
                base_query = base_query.where(
                    CustomerDetail.batch_id.in_(batch_ids)
                )
            else:
                base_query = base_query.where(False)

        # Filter by followup customers (customers with leads in AGENT_FOLLOWUP status)
        if followup_only:
            lookup_result = await self.db.execute(
                select(LookupValue.lookup_id).where(
                    LookupValue.lookup_type == "LEAD_STATUS",
                    LookupValue.code == "AGENT_FOLLOWUP",
                )
            )
            followup_lookup_id = lookup_result.scalar()
            if followup_lookup_id:
                # Get customer_ids that have followup leads
                lead_result = await self.db.execute(
                    select(Lead.customer_id).where(
                        Lead.status_id == followup_lookup_id,
                        Lead.deleted_at.is_(None),
                    ).distinct()
                )
                followup_customer_ids = [row[0] for row in lead_result.all()]
                if followup_customer_ids:
                    base_query = base_query.where(
                        CustomerDetail.customer_id.in_(followup_customer_ids)
                    )
                else:
                    base_query = base_query.where(False)
        total_count = await PaginatedResult.get_total_count(self.db, base_query)
        result = await self.db.execute(
            PaginatedResult.apply_pagination(
                base_query.order_by(CustomerDetail.customer_detail_id.desc()).options(
                    selectinload(CustomerDetail.gender)
                ),
                page,
                limit,
            )
        )
        rows = result.scalars().all()
        responses: list[CustomerResponse] = []
        for row in rows:
            response = CustomerResponse.model_validate(row)
            response.full_name = self._full_name(row)
            response.gender_name = (
                row.gender.lookup_name if row.gender is not None else None
            )
            responses.append(response)
        return responses, total_count

    async def list_errors_for_batch(
        self, batch_id: int, page: int, limit: int
    ) -> tuple[list[CustomerErrorResponse], int]:
        """Return one page of error rows for a batch plus the total count.

        Uses the shared :class:`~app.utils.pagination.PaginatedResult` helpers so
        upload responses look identical to every other list endpoint.
        """
        from app.utils.pagination import PaginatedResult

        base_query = select(CustomerDetailError).where(
            CustomerDetailError.batch_id == batch_id,
            CustomerDetailError.deleted_at.is_(None),
        )
        total_count = await PaginatedResult.get_total_count(self.db, base_query)
        result = await self.db.execute(
            PaginatedResult.apply_pagination(
                base_query.order_by(CustomerDetailError.customer_error_detail_id.asc()),
                page,
                limit,
            )
        )
        rows = result.scalars().all()
        return [CustomerErrorResponse.model_validate(row) for row in rows], total_count
