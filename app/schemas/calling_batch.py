from __future__ import annotations

from datetime import date, datetime, time
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field
from pydantic.functional_serializers import field_serializer

from app.utils.pagination import BasicPaginationParams


def _serialize_time(v: Optional[time]) -> Optional[str]:
    """Serialize time as HH:MM without seconds."""
    if v is None:
        return None
    return v.strftime("%H:%M")


class UpdateCallingBatchRequest(BaseModel):
    """Payload for ``POST /calling-batches/update-calling-batch``.

    Only supplied, non-null fields are updated; ``None`` means "leave
    unchanged". ``batch_name`` may not be blank when supplied.
    ``status_id`` must be an active ``BATCH_STATUS`` lookup.
    """

    batch_id: int = Field(..., gt=0)
    batch_name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    property_project_id: Optional[int] = Field(
        default=None, gt=0, description="Active property project id. Editable only before the batch leaves Draft."
    )
    max_attempts: Optional[int] = Field(default=None, gt=0)
    retry_after_minutes: Optional[int] = Field(default=None, ge=0)
    calling_start_time: Optional[time] = Field(default=None, description="HH:MM:SS")
    calling_end_time: Optional[time] = Field(default=None, description="HH:MM:SS")
    status_id: Optional[int] = Field(
        default=None, gt=0, description="BATCH_STATUS lookup id"
    )


class DeleteCallingBatchRequest(BaseModel):
    """Payload for ``POST /calling-batches/delete-calling-batch``."""

    batch_id: int = Field(..., gt=0)


class GetCallingBatchByNameRequest(BaseModel):
    """Payload for ``POST /calling-batches/get-calling-batch-by-name``.

    ``batch_name`` is matched trimmed and case-insensitively. When several
    batches share a name the most recently created one is returned.
    """

    batch_name: str = Field(..., min_length=1, max_length=200)


class GetCallingBatchByIdRequest(BaseModel):
    """Payload for ``POST /calling-batches/get-calling-batch-by-id``."""

    batch_id: int = Field(..., gt=0)


class ListBatchesRequest(BasicPaginationParams):
    """Payload for ``POST /calling-batches/list-calling-batch``.

    Optional ``search`` matches ``batch_name`` or ``source_file`` partially and
    case-insensitively. Soft-deleted batches are never returned and the newest
    batch (``created_at`` desc, then ``batch_id`` desc) is on top.
    """

    search: Optional[str] = Field(
        default=None, max_length=255, description="Partial, case-insensitive batch name or source file"
    )
    property_project_id: Optional[int] = Field(default=None, gt=0)


class GetBatchRecordsByNameRequest(BaseModel):
    """Payload for ``POST /calling-batches/get-batch-records-by-name``.

    Returns customers linked by the batch's leads in lead creation order.
    """

    batch_name: str = Field(..., min_length=1, max_length=200)
    page: int = Field(default=1, ge=1)
    limit: int = Field(default=20, ge=1, le=100)


class ListBatchErrorRecordsRequest(BasicPaginationParams):
    """Payload for listing unresolved CSV error rows for one batch."""

    batch_id: int = Field(..., gt=0)


class BatchErrorRecordResponse(BaseModel):
    """An unresolved customer row rejected during a batch CSV import."""

    customer_error_detail_id: int
    batch_id: int
    row_number: Optional[int] = None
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
    error_message: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class ReprocessErrorRecordRequest(BaseModel):
    """Payload for ``POST /calling-batches/reprocess-error-record``.

    Reprocess a single error record by linking a customer to a new batch lead.
    Uses the same validation and duplicate checks as the CSV upload flow.
    Allows overriding any field from the error record.
    """

    error_id: int = Field(..., gt=0)
    batch_id: int = Field(..., gt=0)
    first_name: str = Field(..., min_length=1, max_length=100)
    middle_name: Optional[str] = Field(default=None, max_length=100)
    last_name: Optional[str] = Field(default=None, max_length=100)
    date_of_birth: Optional[date] = None
    gender_id: Optional[int] = Field(default=None, gt=0)
    pan_number: Optional[str] = Field(default=None, max_length=20)
    aadhaar_last4: Optional[str] = Field(default=None, max_length=4)
    primary_phone: str = Field(..., min_length=10, max_length=20)
    secondary_phone: Optional[str] = Field(default=None, max_length=20)
    email: Optional[str] = Field(default=None, max_length=255)
    primary_address: Optional[str] = Field(default=None, max_length=500)
    secondary_address: Optional[str] = Field(default=None, max_length=500)
    occupation: Optional[str] = Field(default=None, max_length=100)


class ReprocessErrorResponse(BaseModel):
    """Complete result of attempting to reprocess one rejected batch row."""

    error_id: int
    batch_id: int
    status: Literal["success", "failed"]
    customer_id: Optional[str] = None
    customer_action: Optional[Literal["CREATED", "REUSED"]] = None
    duplicate_customer: bool = False
    lead_id: Optional[int] = None
    batch_status: Optional[str] = None
    total_records: int = 0
    valid_records: int = 0
    error_records: int = 0
    skipped_records: int = 0
    error_message: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class BatchErrorReprocessSummary(BaseModel):
    """Summary of batch error reprocessing."""

    batch_id: int
    total_processed: int
    success_count: int
    failed_count: int
    results: list[ReprocessErrorResponse]

    model_config = ConfigDict(from_attributes=True)


class CallingBatchNameResponse(BaseModel):
    """Lightweight batch reference (id + name) for dropdowns and lookups."""

    batch_id: int
    batch_name: str

    model_config = ConfigDict(from_attributes=True)


class CallingBatchResponse(BaseModel):
    """Canonical calling-batch representation (table columns + audit fields).

    Shared by the CSV import API and the calling-batch management APIs.
    """

    batch_id: int
    batch_name: str
    source_file: str
    property_project_id: Optional[int] = None
    property_project_code: Optional[str] = None
    property_project_name: Optional[str] = None
    property_project_locked: bool = False
    max_attempts: Optional[int] = None
    retry_after_minutes: Optional[int] = None
    calling_start_time: Optional[time] = None
    calling_end_time: Optional[time] = None
    total_records: Optional[int] = None
    valid_records: Optional[int] = None
    error_records: Optional[int] = None
    skipped_records: int = 0
    status_id: int
    status_code: Optional[str] = Field(
        default=None, description="Resolved BATCH_STATUS lookup code (e.g. DRAFT)"
    )
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    created_by: Optional[int] = None
    updated_by: Optional[int] = None
    deleted_by: Optional[int] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    deleted_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)

    _serialize_calling_start_time = field_serializer("calling_start_time", when_used="json")(_serialize_time)
    _serialize_calling_end_time = field_serializer("calling_end_time", when_used="json")(_serialize_time)
