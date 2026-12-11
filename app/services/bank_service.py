"""Bank management: create, update, soft delete, fetch and list.

Deliberately free of HTTP concerns so the rules can be reused. The two
duplicate/availability checks are module level functions so other features can
call them directly:

* :func:`is_bank_name_duplicate` - blocks create and update, and is the one place
  the "same name is allowed when the bank did not change it" rule lives.
* :func:`is_bank_code_duplicate` - blocks create and update, and is the one place
  the "same code is allowed when the bank did not change it" rule lives.
"""

from __future__ import annotations

from typing import Any, Optional

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.dbmodels.banks import Bank
from app.schemas.bank import (
    BankResponse,
    CreateBankRequest,
    ListBanksRequest,
    UpdateBankRequest,
)
from app.utils.audit_logger import create_audit_log
from app.utils.constants import BankConstants
from app.utils.duplicates import duplicate_exists
from app.utils.logger import get_logger
from app.utils.messages import BankMessages
from app.utils.pagination import PaginatedResult

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# Duplicate / existence checks (reusable)
# ---------------------------------------------------------------------------
async def is_bank_name_duplicate(
    db: AsyncSession,
    bank_name: str,
    *,
    exclude_bank_id: Optional[int] = None,
) -> bool:
    """Return ``True`` when another active bank already uses this name.

    Shared by create and update. On update the caller passes the bank being
    edited as ``exclude_bank_id``, so re-submitting the same name does not
    stop the update. Soft-deleted rows are ignored.
    """
    return await duplicate_exists(
        db,
        Bank.bank_name,
        bank_name,
        deleted_at_column=Bank.deleted_at,
        exclude_column=Bank.bank_id,
        exclude_value=exclude_bank_id,
    )


async def is_bank_code_duplicate(
    db: AsyncSession,
    bank_code: str,
    *,
    exclude_bank_id: Optional[int] = None,
) -> bool:
    """Return ``True`` when another active bank already uses this code.

    Shared by create and update. On update the caller passes the bank being
    edited as ``exclude_bank_id``, so re-submitting the same code does not
    stop the update. Soft-deleted rows are ignored.
    """
    return await duplicate_exists(
        db,
        Bank.bank_code,
        bank_code,
        deleted_at_column=Bank.deleted_at,
        exclude_column=Bank.bank_id,
        exclude_value=exclude_bank_id,
    )


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------
class BankService:
    """Business rules for the bank management endpoints."""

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

    async def _get_active_bank(self, bank_id: int) -> Bank:
        """Fetch a bank that is not soft deleted."""
        result = await self.db.execute(
            select(Bank).where(
                Bank.bank_id == int(bank_id),
                Bank.deleted_at.is_(None),
            )
        )
        bank = result.scalars().first()
        if bank is None:
            raise ValueError(BankMessages.BANK_NOT_FOUND)
        return bank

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
            target_type=BankConstants.AUDIT_TARGET_TYPE,
            target_id=target_id,
            details=details,
        )

    # ------------------------------------------------------------------
    # Create
    # ------------------------------------------------------------------
    async def create_bank(
        self, payload: CreateBankRequest, actor_user_id: Optional[int] = None
    ) -> BankResponse:
        """Create a bank.

        Bank name and code must be unique among active banks.
        """
        bank_name = self._clean(payload.bank_name)
        if not bank_name:
            raise ValueError(BankMessages.BANK_NAME_REQUIRED)

        bank_code = self._clean(payload.bank_code)
        if not bank_code:
            raise ValueError(BankMessages.BANK_CODE_REQUIRED)

        branch = self._clean(payload.branch)
        if not branch:
            raise ValueError(BankMessages.BANK_BRANCH_REQUIRED)

        if await is_bank_name_duplicate(self.db, bank_name):
            raise ValueError(BankMessages.BANK_NAME_EXISTS.format(bank_name=bank_name))

        if await is_bank_code_duplicate(self.db, bank_code):
            raise ValueError(BankMessages.BANK_CODE_EXISTS.format(bank_code=bank_code))

        bank = Bank(
            bank_name=bank_name,
            bank_code=bank_code,
            branch=branch,
            is_active=bool(payload.is_active),
            created_by=actor_user_id,
        )
        self.db.add(bank)
        await self.db.flush()
        await self.db.refresh(bank)

        await self._audit(
            BankConstants.AUDIT_ACTION_CREATE,
            bank.bank_id,
            actor_user_id,
            f"Bank {bank.bank_name} ({bank.bank_code}, {bank.branch}) created",
        )

        logger.info("Bank created bank_id=%s bank_name=%s", bank.bank_id, bank.bank_name)
        return BankResponse.model_validate(bank)

    # ------------------------------------------------------------------
    # Update
    # ------------------------------------------------------------------
    async def update_bank(
        self,
        bank_id: int,
        payload: UpdateBankRequest,
        actor_user_id: Optional[int] = None,
    ) -> BankResponse:
        """Update a bank. Only the fields supplied in the payload change.

        The duplicate checks exclude this bank, so sending back the same
        name/code does not stop the update. If either name or code is changed,
        we check for duplicates.
        """
        bank = await self._get_active_bank(bank_id)
        supplied = payload.model_fields_set

        # Track if name or code is being changed
        name_changed = False
        code_changed = False

        if "bank_name" in supplied:
            name = self._clean(payload.bank_name)
            if not name:
                raise ValueError(BankMessages.BANK_NAME_REQUIRED)
            if name != bank.bank_name:
                name_changed = True
                if await is_bank_name_duplicate(self.db, name, exclude_bank_id=bank.bank_id):
                    raise ValueError(BankMessages.BANK_NAME_EXISTS.format(bank_name=name))
                bank.bank_name = name

        if "bank_code" in supplied:
            code = self._clean(payload.bank_code)
            if not code:
                raise ValueError(BankMessages.BANK_CODE_REQUIRED)
            if code != bank.bank_code:
                code_changed = True
                if await is_bank_code_duplicate(self.db, code, exclude_bank_id=bank.bank_id):
                    raise ValueError(BankMessages.BANK_CODE_EXISTS.format(bank_code=code))
                bank.bank_code = code

        if "branch" in supplied:
            branch = self._clean(payload.branch)
            if not branch:
                raise ValueError(BankMessages.BANK_BRANCH_REQUIRED)
            bank.branch = branch

        if "is_active" in supplied and payload.is_active is not None:
            bank.is_active = bool(payload.is_active)

        bank.updated_by = actor_user_id
        await self.db.flush()
        await self.db.refresh(bank)

        changed = ",".join(sorted(supplied - {"bank_id"})) or "none"
        await self._audit(
            BankConstants.AUDIT_ACTION_UPDATE,
            bank.bank_id,
            actor_user_id,
            f"Bank {bank.bank_id} updated, changed={changed}",
        )

        logger.info("Bank updated bank_id=%s", bank.bank_id)
        return BankResponse.model_validate(bank)

    # ------------------------------------------------------------------
    # Soft delete
    # ------------------------------------------------------------------
    async def delete_bank(
        self, bank_id: int, actor_user_id: Optional[int] = None
    ) -> BankResponse:
        """Soft delete a bank.

        Sets ``deleted_at``/``deleted_by`` and deactivates the account.
        """
        from datetime import UTC, datetime

        bank = await self._get_active_bank(bank_id)

        bank.deleted_at = datetime.now(UTC)
        bank.deleted_by = actor_user_id
        bank.updated_by = actor_user_id
        bank.is_active = False

        await self.db.flush()
        await self.db.refresh(bank)

        await self._audit(
            BankConstants.AUDIT_ACTION_DELETE,
            bank.bank_id,
            actor_user_id,
            f"Bank {bank.bank_name} ({bank.bank_code}) soft deleted",
        )

        logger.info("Bank soft deleted bank_id=%s actor_user_id=%s", bank_id, actor_user_id)
        return BankResponse.model_validate(bank)

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------
    async def get_bank_by_id(self, bank_id: int) -> BankResponse:
        """Return one bank, excluding soft-deleted rows."""
        bank = await self._get_active_bank(bank_id)
        return BankResponse.model_validate(bank)

    async def list_banks(
        self,
        *,
        page: int = 1,
        limit: int = BankConstants.LIST_PAGE_SIZE,
        search: Optional[str] = None,
    ) -> tuple[list[BankResponse], int]:
        """Return one page of banks plus the total count.

        Only active (non-soft-deleted, is_active=true) banks are returned.
        ``search`` matches the bank name or code. Uses the shared
        :class:`~app.utils.pagination.PaginatedResult` helpers so the shape
        matches every other list endpoint.
        """
        conditions: list[Any] = [
            Bank.deleted_at.is_(None),
            Bank.is_active.is_(True),
        ]

        if search and str(search).strip():
            pattern = f"%{str(search).strip().lower()}%"
            conditions.append(
                or_(
                    func.lower(Bank.bank_name).like(pattern),
                    func.lower(Bank.bank_code).like(pattern),
                    func.lower(Bank.branch).like(pattern),
                )
            )

        base_query = select(Bank).where(*conditions)
        total_count = await PaginatedResult.get_total_count(self.db, base_query)

        result = await self.db.execute(
            PaginatedResult.apply_pagination(
                base_query.order_by(Bank.bank_id.asc()), page, limit
            )
        )
        banks = result.scalars().all()
        return [BankResponse.model_validate(bank) for bank in banks], total_count