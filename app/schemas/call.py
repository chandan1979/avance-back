from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class CallResponse(BaseModel):
    """A single call record, enriched with resolved human-readable fields."""

    call_id: int
    customer_id: str
    customer_name: Optional[str] = None
    primary_phone: Optional[str] = None
    lead_id: int
    calling_batch_id: Optional[int] = None
    batch_name: Optional[str] = None
    call_type_id: int
    call_type: Optional[str] = None
    attempt_number: int
    agent_user_id: Optional[int] = None
    agent_name: Optional[str] = None
    provider_call_id: Optional[str] = None
    call_cost: Optional[float] = None
    started_at: Optional[datetime] = None
    ended_at: Optional[datetime] = None
    duration_seconds: Optional[int] = None
    call_status_id: int
    status_version: int = 0
    call_status: Optional[str] = None
    call_outcome_id: Optional[int] = None
    call_outcome: Optional[str] = None
    ai_intent: Optional[str] = None
    ai_confidence: Optional[Decimal] = None
    ai_summary: Optional[str] = None
    recording_url: Optional[str] = None
    transcript: Optional[str] = None
    notes: Optional[str] = None
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class ListCallsRequest(BaseModel):
    """Payload for ``POST /calls/list``.

    Every filter is optional. An empty body returns the first page with no
    filters applied. Filters supplied together are combined with ``AND``;
    the ``search`` filter matches against ``first_name``, ``last_name``,
    ``middle_name``, ``primary_phone`` and ``customer_id`` (case-insensitive,
    partial match).

    The ``status_id`` filter matches against ``CALL_STATUS`` lookup id.
    """

    limit: int = 50
    offset: int = 0
    search: Optional[str] = Field(
        default=None,
        max_length=255,
        description="Partial, case-insensitive match against first_name, last_name, middle_name, primary_phone and customer_id.",
    )
    status_id: Optional[int] = Field(
        default=None, gt=0, description="Optional CALL_STATUS lookup id filter."
    )


class CallLogGroup(BaseModel):
    """A customer group: latest call on top, remaining calls nested below."""

    customer_id: str
    customer_name: Optional[str] = None
    primary_phone: Optional[str] = None
    total_calls: int
    recent_call: Optional[CallResponse] = None
    calls: list[CallResponse] = []


class ListCallsResponse(BaseModel):
    data: list[CallLogGroup]
