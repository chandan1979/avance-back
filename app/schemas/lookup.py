from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class LookupValuesRequest(BaseModel):
    lookup_type: str = Field(..., min_length=1, max_length=50)


class LookupValueResponse(BaseModel):
    lookup_id: int
    lookup_type: str
    code: str
    lookup_name: str
    description: Optional[str] = None
    display_order: Optional[int] = None
    is_active: bool

    class Config:
        from_attributes = True
