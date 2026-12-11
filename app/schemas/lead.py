from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.utils.constants import LeadConstants
from app.utils.pagination import BasicPaginationParams


class LeadCreate(BaseModel):
    """Request model used to create a lead during CSV import."""

    customer_id: str = Field(..., max_length=50)
    calling_batch_id: Optional[int] = None
    requested_amount: Optional[Decimal] = None
    assigned_agent_id: Optional[int] = None
    notes: Optional[str] = None


class SearchLeadsRequest(BaseModel):
    """Payload for ``POST /leads/search-leads``.

    Every filter is optional. An empty body returns the first page with no
    filters applied. Filters supplied together are combined with ``AND``; the
    ``first_name`` / ``last_name`` / ``phone_number`` filters are matched against
    the related ``customer_details`` row (joined in automatically).

    Soft-deleted leads are never returned and the newest lead
    (``created_at`` desc, then ``lead_id`` desc) is on top.
    """

    page: int = Field(default=1, ge=1)
    limit: int = Field(
        default=LeadConstants.LIST_PAGE_SIZE,
        ge=1,
        le=LeadConstants.LIST_PAGE_SIZE_MAX,
    )
    search: Optional[str] = Field(
        default=None,
        max_length=255,
        description="Partial, case-insensitive match against lead notes and customer id.",
    )
    customer_id: Optional[str] = Field(
        default=None, min_length=1, max_length=50, description="Optional exact customer id filter."
    )
    first_name: Optional[str] = Field(
        default=None,
        max_length=100,
        description="Optional partial, case-insensitive customer first name filter.",
    )
    last_name: Optional[str] = Field(
        default=None,
        max_length=100,
        description="Optional partial, case-insensitive customer last name filter.",
    )
    phone_number: Optional[str] = Field(
        default=None,
        max_length=20,
        description="Optional partial customer phone filter (matched against stored, normalized digits).",
    )
    calling_batch_id: Optional[int] = Field(
        default=None, gt=0, description="Optional calling batch id filter."
    )
    status_id: Optional[int] = Field(
        default=None, gt=0, description="Optional LEAD_STATUS lookup id filter."
    )
    property_project_id: Optional[int] = Field(
        default=None, gt=0, description="Optional property project filter on the calling batch."
    )


class ListAllLeadsRequest(BasicPaginationParams):
    """Payload for ``POST /leads/list-all-leads``.

    Paged "get every lead" endpoint. Unlike the base version it accepts optional
    filters (search, status_id) that are combined with AND;
    an empty body returns the first page of every non soft-deleted lead,
    newest first. Page through the result set with ``page`` / ``limit``.
    """

    search: Optional[str] = Field(
        default=None,
        max_length=255,
        description="Partial, case-insensitive match against customer_name, primary_phone and notes.",
    )
    status_id: Optional[int] = Field(
        default=None, gt=0, description="Optional LEAD_STATUS lookup id filter."
    )


class LeadResponse(BaseModel):
    """A lead record plus the resolved lookup codes and human names.

    Property project fields are derived from the calling batch. Lookup codes
    and display names come from the related lookup and entity rows.
    """

    lead_id: int
    customer_id: str
    calling_batch_id: Optional[int] = None
    property_project_id: Optional[int] = None
    property_project_code: Optional[str] = None
    property_project_name: Optional[str] = None
    requested_amount: Optional[Decimal] = None
    status_id: int
    assigned_agent_id: Optional[int] = None
    notes: Optional[str] = None

    status_code: Optional[str] = Field(
        default=None, description="Resolved LEAD_STATUS lookup code (e.g. NEW)"
    )
    crm_handoff_status: Literal["Pending", "Delivered", "Failed"] | None = Field(
        default=None, description="CRM handoff display status, if a handoff exists."
    )
    batch_name: Optional[str] = Field(
        default=None, description="Calling batch name derived from calling_batches"
    )
    customer_name: Optional[str] = Field(
        default=None, description="Customer full name derived from customer_details"
    )
    primary_phone: Optional[str] = Field(
        default=None, description="Primary phone derived from customer_details"
    )
    assigned_agent_name: Optional[str] = Field(
        default=None, description="Owning agent's user_name from users"
    )

    created_by: Optional[int] = None
    updated_by: Optional[int] = None
    deleted_by: Optional[int] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    deleted_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


from typing import List

class AssignLeadsRequest(BaseModel):
    user_id: int
    lead_ids: List[int]


class UnassignLeadsRequest(BaseModel):
    lead_ids: List[int]
    """Counts for lead status categories returned by /leads/list-all-leads/"""

class LeadCountsResponse(BaseModel):
    """Counts for lead status categories returned by /leads/list-all-leads/"""
    all_leads: int = Field(
        default=0, description="Total number of non soft-deleted leads."
    )
    not_yet_called: int = Field(
        default=0,
        description="Leads with status NEW (not yet called).",
    )
    interested: int = Field(
        default=0,
        description="Leads with status INTERESTED.",
    )
    follow_ups: int = Field(
        default=0,
        description="Leads with status AGENT_FOLLOWUP.",
    )
