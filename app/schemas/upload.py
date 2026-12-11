from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.calling_batch import CallingBatchResponse
from app.schemas.customer import CustomerErrorResponse


class UploadCustomersRequest(BaseModel):
    """Request body for the CSV customer upload endpoint."""

    page: int = Field(default=1, ge=1, description="Page of error records to return")
    limit: int = Field(
        default=10, ge=1, le=100, description="Error records per page"
    )


class UploadSummary(BaseModel):
    """Counts describing what the import did."""

    total_rows: int = 0
    imported: int = 0
    leads_created: int = 0
    skipped_duplicates: int = 0
    errors: int = 0


class UploadResponse(BaseModel):
    """Response returned by the CSV customer upload endpoint.

    ``error_records`` holds every row that failed validation and was saved to
    ``customer_details_error`` for this batch - not only the first page - so
    the caller sees the complete list. ``error_pagination`` still reports the
    totals for the same set.
    """

    batch: CallingBatchResponse
    summary: UploadSummary
    error_records: list[CustomerErrorResponse] = Field(default_factory=list)
    error_pagination: dict[str, Any] = Field(default_factory=dict)

    model_config = ConfigDict(from_attributes=True)
