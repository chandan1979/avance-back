from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class ListAuditLogsRequest(BaseModel):
    limit: int = 50
    offset: int = 0
    search: Optional[str] = Field(default=None, description="Filter by actor user name (partial match)")
    start_date: Optional[str] = Field(default=None, description="Filter logs on/after this date (YYYY-MM-DD)")
    end_date: Optional[str] = Field(default=None, description="Filter logs on/before this date (YYYY-MM-DD)")
    target_type: Optional[str] = Field(default=None, description="Filter by target type")
    action: Optional[str] = Field(default=None, description="Filter by action")


class AuditLogResponse(BaseModel):
    audit_log_id: int
    actor_user_id: Optional[int] = None
    actor_user_name: Optional[str] = None
    actor_user_email: Optional[str] = None
    action: str
    target_type: Optional[str] = None
    target_id: Optional[int] = None
    timestamp: Optional[datetime] = None
    details: Optional[str] = None
    is_success: bool = True

    class Config:
        from_attributes = True
