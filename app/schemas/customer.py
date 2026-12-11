from __future__ import annotations

from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.utils.pagination import BasicPaginationParams


class CustomerCreate(BaseModel):
    """Reusable input for creating a customer.

    Shared by the CSV upload flow and any future feature that needs to create a
    customer, so the validation rules live in one place.
    """

    batch_id: int = Field(..., gt=0)
    first_name: str = Field(..., max_length=100)
    middle_name: Optional[str] = Field(default=None, max_length=100)
    last_name: Optional[str] = Field(default=None, max_length=100)
    date_of_birth: Optional[date] = None
    gender_id: Optional[int] = Field(default=None, gt=0)
    pan_number: Optional[str] = Field(default=None, max_length=20)
    aadhaar_last4: Optional[str] = Field(default=None, max_length=4)
    primary_phone: str = Field(..., max_length=20)
    secondary_phone: Optional[str] = Field(default=None, max_length=20)
    email: Optional[EmailStr] = None
    primary_address: Optional[str] = Field(default=None, max_length=500)
    secondary_address: Optional[str] = Field(default=None, max_length=500)
    occupation: Optional[str] = Field(default=None, max_length=100)


class CustomerResponse(BaseModel):
    """Customer record returned to the client."""

    customer_detail_id: int
    customer_id: str
    batch_id: int
    first_name: str
    middle_name: Optional[str] = None
    last_name: Optional[str] = None
    date_of_birth: Optional[date] = None
    gender_id: Optional[int] = None
    gender_name: Optional[str] = Field(
        default=None,
        description="Resolved gender lookup name from lookup_values",
    )
    pan_number: Optional[str] = None
    aadhaar_last4: Optional[str] = None
    primary_phone: str
    secondary_phone: Optional[str] = None
    email: Optional[str] = None
    primary_address: Optional[str] = None
    secondary_address: Optional[str] = None
    occupation: Optional[str] = None
    created_by: Optional[int] = None
    created_at: Optional[datetime] = None
    full_name: Optional[str] = Field(
        default=None,
        description="Combined first_name middle_name last_name",
    )

    model_config = ConfigDict(from_attributes=True)


class CustomerResolutionResult(BaseModel):
    """Customer returned by create-or-reuse processing and how it was resolved."""

    customer: CustomerResponse
    action: Literal["CREATED", "REUSED"]


class ListAllCustomersRequest(BasicPaginationParams):
    """Payload for ``POST /customers/list-all-customers``.

    Paged "get every customer" endpoint. An empty body returns the first page of
    every non soft-deleted customer, newest first. Page through the result set
    with ``page`` / ``limit``.
    """
    search: Optional[str] = Field(
            default=None,
            max_length=255,
            description="search for customer_name(first_name, last_name and middle_name) and primary_phone",
        )
    customers_added_this_month: bool = Field(
        default=False,
        description="Include customers_added_this_month in counts",
    )
    followup_count: bool = Field(
        default=False,
        description="Include followup_count in counts",
    )


class CustomerErrorResponse(BaseModel):
    """A row that failed validation and was stored in customer_details_error."""

    customer_error_detail_id: int
    batch_id: int
    customer_id: Optional[str] = None
    first_name: Optional[str] = None
    middle_name: Optional[str] = None
    last_name: Optional[str] = None
    date_of_birth: Optional[date] = None
    gender_id: Optional[int] = None
    pan_number: Optional[str] = None
    aadhaar_last4: Optional[str] = None
    primary_phone: Optional[str] = None
    secondary_phone: Optional[str] = None
    email: Optional[str] = None
    primary_address: Optional[str] = None
    secondary_address: Optional[str] = None
    occupation: Optional[str] = None
    row_number: Optional[int] = None
    error_message: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)
