from __future__ import annotations

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse

from app.dependencies.auth import get_current_user
from app.dependencies.services import get_dashboard_service
from app.schemas.dashboard import (
    DashboardSummaryAPIResponse,
    DashboardSummaryRequest,
)
from app.services.dashboard_service import DashboardService
from app.utils.api_response import success_response
from app.utils.logger import get_logger
from app.utils.messages import DashboardMessages

logger = get_logger(__name__)
router = APIRouter(prefix="/dashboard", tags=["Dashboard"])


@router.post(
    "/get-dashboard-summary",
    response_model=DashboardSummaryAPIResponse,
    status_code=status.HTTP_200_OK,
    operation_id="dashboard-summary",
    summary="Dashboard summary: lead coverage, call attempts and call outcomes",
)
async def dashboard_summary(
    payload: DashboardSummaryRequest | None = None,
    service: DashboardService = Depends(get_dashboard_service),
    current_user=Depends(get_current_user),
) -> JSONResponse:
    """Single endpoint behind the dashboard.

    Returns the three widgets in one payload: all-time lead coverage, the
    call-attempts tiles, and the call-outcomes tiles. An empty body selects
    the default rolling seven-day window; send ``start_date`` / ``end_date``
    to move it.
    """
    payload = payload or DashboardSummaryRequest()

    logger.info(
        "API dashboard-summary start_date=%s end_date=%s actor_user_id=%s",
        payload.start_date,
        payload.end_date,
        current_user.user_id,
    )
    summary = await service.get_dashboard_summary(payload.start_date, payload.end_date)
    return success_response(
        message=DashboardMessages.DASHBOARD_SUMMARY_FETCHED,
        data=summary.model_dump(),
        status_code=status.HTTP_200_OK,
    )
