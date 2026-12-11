from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

from app.utils.constants import BankConstants


class CreateBankRequest(BaseModel):
    """Create a bank."""

    bank_name: str = Field(
        ..., min_length=1, max_length=BankConstants.BANK_NAME_MAX_LENGTH
    )
    bank_code: str = Field(
        ..., min_length=1, max_length=BankConstants.BANK_CODE_MAX_LENGTH
    )
    branch: str = Field(
        ..., min_length=1, max_length=BankConstants.BRANCH_MAX_LENGTH
    )
    is_active: bool = Field(default=True)


class UpdateBankRequest(BaseModel):
    """Update a bank. Only the fields supplied are changed.

    Sending back the current name/code is allowed - the duplicate check excludes
    the bank being edited.
    """

    bank_id: int = Field(..., gt=0)
    bank_name: Optional[str] = Field(
        default=None, min_length=1, max_length=BankConstants.BANK_NAME_MAX_LENGTH
    )
    bank_code: Optional[str] = Field(
        default=None, min_length=1, max_length=BankConstants.BANK_CODE_MAX_LENGTH
    )
    branch: Optional[str] = Field(
        default=None, min_length=1, max_length=BankConstants.BRANCH_MAX_LENGTH
    )
    is_active: Optional[bool] = None


class BankIdRequest(BaseModel):
    """Identifies a single bank by id."""

    bank_id: int = Field(..., gt=0)


class ListBanksRequest(BaseModel):
    """Page of banks. Every field is optional.

    An empty body returns the first page with no filters applied.
    Only active banks are returned.
    """

    page: int = Field(default=1, ge=1)
    limit: int = Field(
        default=BankConstants.LIST_PAGE_SIZE,
        ge=1,
        le=BankConstants.LIST_PAGE_SIZE_MAX,
    )
    search: Optional[str] = None


class BankResponse(BaseModel):
    """A bank record."""

    bank_id: int
    bank_name: str
    bank_code: str
    branch: str
    is_active: bool
    created_by: Optional[int] = None
    updated_by: Optional[int] = None
    deleted_by: Optional[int] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    deleted_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)