from __future__ import annotations

from datetime import datetime, date
from decimal import Decimal
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.utils.pagination import BasicPaginationParams


class CustomerDetailResponse(BaseModel):
    """Customer details returned with loan application (excludes audit fields)."""

    customer_detail_id: int
    customer_id: str
    batch_id: int
    first_name: str
    middle_name: Optional[str] = None
    last_name: Optional[str] = None
    date_of_birth: Optional[date] = None
    gender_id: Optional[int] = None
    pan_number: Optional[str] = None
    aadhaar_last4: Optional[str] = None
    primary_phone: str
    secondary_phone: Optional[str] = None
    email: Optional[str] = None
    primary_address: Optional[str] = None
    secondary_address: Optional[str] = None
    occupation: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class CreateLoanApplicationRequest(BaseModel):
    """Payload for ``POST /loan-applications/create-loan-application``.

    ``application_number`` is optional: when omitted the service derives a
    unique ``LA-000123`` style number from the table sequence. ``agent_user_id``
    defaults to the authenticated user. Status defaults to ``NEW`` from the
    ``LEAD_STATUS`` lookup.
    """

    application_number: Optional[str] = Field(
        default=None,
        min_length=1,
        max_length=50,
        description="Human facing reference. Generated from the id sequence when omitted.",
    )
    lead_id: Optional[int] = Field(
        default=None, gt=0, description="Lead this application was raised from"
    )
    customer_id: Optional[str] = Field(
        default=None, min_length=1, max_length=50
    )
    agent_user_id: Optional[int] = Field(
        default=None, gt=0, description="Owning agent. Defaults to the authenticated user."
    )
    loan_type_id: Optional[int] = Field(
        default=None, gt=0, description="Optional Home Loan lookup ID"
    )
    requested_amount: Optional[Decimal] = Field(
        default=None, gt=0, max_digits=15, decimal_places=2, description="Requested amount, must be > 0"
    )
    notes: Optional[str] = Field(default=None, max_length=2000)
    status_id: Optional[int] = Field(
        default=31, gt=0, description="LOAN_STATUS lookup id. Defaults to Draft"
    )


class CreateMultipleLoanApplicationsRequest(BaseModel):
    """Payload for ``POST /loan-applications/create-multiple``.

    Compatibility endpoint that creates one Home Loan application for a lead/customer.
    ``agent_user_id`` is required. Status defaults to ``NEW`` from the
    ``LEAD_STATUS`` lookup.
    """

    lead_id: int = Field(..., gt=0, description="Lead these applications are for")
    customer_id: str = Field(..., min_length=1, max_length=50, description="Customer these applications are for")
    agent_user_id: int = Field(..., gt=0, description="Owning agent. Must be provided.")
    loan_type_ids: Optional[List[int]] = Field(
        default=None, min_length=1, max_length=1,
        description="Optional list containing only the Home Loan lookup ID",
    )


class CreateMultipleLoanApplicationsResponse(BaseModel):
    """Response for ``POST /loan-applications/create-multiple``."""

    items: List[LoanApplicationResponse]
    total_created: int


class UpdateLoanApplicationRequest(BaseModel):
    """Payload for ``POST /loan-applications/update-loan-application``.

    Only supplied, non-null fields are updated; ``None`` means "leave
    unchanged". ``lead_id`` and ``customer_id`` are immutable once the
    application exists (they are what the loan documents and bank submissions
    hang off) - resending a different value is rejected.
    """

    loan_application_id: int = Field(..., gt=0)
    application_number: Optional[str] = Field(default=None, min_length=1, max_length=50)
    lead_id: Optional[int] = Field(default=None, gt=0)
    customer_id: Optional[str] = Field(default=None, min_length=1, max_length=50)
    agent_user_id: Optional[int] = Field(default=None, gt=0)
    loan_type_id: Optional[int] = Field(default=None, gt=0, description="LOAN_TYPE lookup id")
    requested_amount: Optional[Decimal] = Field(
        default=None, gt=0, max_digits=15, decimal_places=2
    )
    status_id: Optional[int] = Field(default=None, gt=0, description="LOAN_STATUS lookup id")
    notes: Optional[str] = Field(default=None, max_length=2000)
    document_status_id: Optional[int] = Field(default=None, gt=0, description="DOCUMENT_STATUS lookup id for any uploaded documents")
    
    # Customer detail fields (optional updates)
    customer_first_name: Optional[str] = Field(default=None, max_length=100)
    customer_middle_name: Optional[str] = Field(default=None, max_length=100)
    customer_last_name: Optional[str] = Field(default=None, max_length=100)
    customer_date_of_birth: Optional[date] = None
    customer_gender_id: Optional[int] = Field(default=None, gt=0)
    customer_pan_number: Optional[str] = Field(default=None, max_length=20)
    customer_aadhaar_last4: Optional[str] = Field(default=None, max_length=4)
    customer_primary_phone: Optional[str] = Field(default=None, max_length=20)
    customer_secondary_phone: Optional[str] = Field(default=None, max_length=20)
    customer_email: Optional[str] = Field(default=None, max_length=255)
    customer_primary_address: Optional[str] = Field(default=None, max_length=500)
    customer_secondary_address: Optional[str] = Field(default=None, max_length=500)
    customer_occupation: Optional[str] = Field(default=None, max_length=100)


class DeleteLoanApplicationRequest(BaseModel):
    """Payload for ``POST /loan-applications/delete-loan-application``."""

    loan_application_id: int = Field(..., gt=0)


class DeleteLoanDocumentRequest(BaseModel):
    """Payload for ``POST /loan-applications/delete-loan-document``."""

    document_id: int = Field(..., gt=0, description="Primary key of the loan document to delete")


class ApproveLoanDocumentRequest(BaseModel):
    document_id: int = Field(..., gt=0)


class RejectLoanDocumentRequest(BaseModel):
    document_id: int = Field(..., gt=0)
    reject_notes: Optional[str] = None


class GetLoanApplicationByIdRequest(BaseModel):
    """Payload for ``POST /loan-applications/get-loan-application-by-id``."""

    loan_application_id: int = Field(..., gt=0)
    include_deleted: bool = Field(
        default=False, description="Allow returning a soft-deleted loan application"
    )


class ListLoanApplicationsRequest(BasicPaginationParams):
    """Payload for ``POST /loan-applications/list-loan-application``.

    Every filter is optional; soft-deleted applications are never returned and
    the newest application (``created_at`` desc, then id desc) is on top.
    The ``search`` filter matches against application_number, customer_id,
    customer_name, agent_name and primary_phone (case-insensitive, partial match).

    ``lead_id`` and ``agent_user_id`` are separate filters that remain
    independent of the search.
    """

    status_id: Optional[int] = Field(default=None, gt=0, description="LOAN_STATUS lookup id")
    loan_type_id: Optional[int] = Field(default=None, gt=0, description="LOAN_TYPE lookup id")
    lead_id: Optional[int] = Field(default=None, gt=0)
    search: Optional[str] = Field(
        default=None,
        max_length=255,
        description="Partial, case-insensitive match against application_number, customer_id, customer_name, agent_name and primary_phone.",
    )
    agent_user_id: Optional[int] = Field(default=None, gt=0)


class LoanApplicationResponse(BaseModel):
    """Canonical loan-application representation (table columns + derived fields)."""

    loan_application_id: int
    application_number: str
    lead_id: int
    customer_id: str
    agent_user_id: int
    loan_type_id: int
    requested_amount: Optional[Decimal] = None
    status_id: int
    notes: Optional[str] = None

    status_code: Optional[str] = Field(
        default=None, description="Resolved LOAN_STATUS lookup code (e.g. DRAFT)"
    )
    loan_type_code: Optional[str] = Field(
        default=None, description="Resolved LOAN_TYPE lookup code (e.g. PERSONAL)"
    )
    customer_name: Optional[str] = Field(
        default=None, description="Customer full name derived from customer_details"
    )
    agent_name: Optional[str] = Field(
        default=None, description="Owning agent's user_name from users"
    )
    customer: Optional[CustomerDetailResponse] = Field(
        default=None, description="Full customer details from customer_details"
    )
    documents: List[LoanDocumentResponse] = Field(
        default_factory=list,
        description="Documents attached to this loan application (resolved via the separate get_loan_documents_for_application helper)",
    )

    model_config = ConfigDict(from_attributes=True)


class LoanDocumentResponse(BaseModel):
    """A document stored against a loan application."""

    document_id: int
    loan_application_id: int
    document_type_id: Optional[int] = None
    document_type_code: Optional[str] = Field(
        default=None, description="Resolved DOCUMENT_TYPE lookup code (e.g. PAN)"
    )
    file_name: str
    file_url: str
    content_url: Optional[str] = Field(
        default=None,
        description="Authenticated URL for downloading or previewing this document",
    )
    status_id: Optional[int] = None
    status_code: Optional[str] = Field(
        default=None, description="Resolved DOCUMENT_STATUS lookup code (e.g. PENDING)"
    )
    uploaded_by: Optional[int] = None
    uploaded_by_user_name: Optional[str] = Field(
        default=None, description="User name of the person who uploaded the document"
    )
    uploaded_at: Optional[datetime] = None
    notes: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


LoanDocumentResponse.model_rebuild()
LoanApplicationResponse.model_rebuild()
CreateMultipleLoanApplicationsResponse.model_rebuild()
