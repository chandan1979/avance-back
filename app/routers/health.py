from __future__ import annotations

from datetime import UTC, datetime
from typing import Optional

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.configurations.database import get_db
from app.dbmodels.audit_logs import AuditLog
from app.utils.api_response import success_response
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter(prefix="/health", tags=["Health"])


@router.post("/check", summary="Health check")
async def health_check():
    return success_response(message="OK", data={"status": "customer calling application is healthy"}, status_code=status.HTTP_200_OK)