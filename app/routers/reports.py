from __future__ import annotations

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse

from app.dependencies.auth import get_current_user
from app.dependencies.services import get_dashboard_service
from app.schemas.dashboard import CallPerformanceAPIResponse, CallPerformanceRequest
from app.services.dashboard_service import DashboardService
from app.utils.api_response import success_response
from app.utils.logger import get_logger
from app.utils.messages import DashboardMessages

logger = get_logger(__name__)
router = APIRouter(prefix="/reports", tags=["Reports"])


@router.post(
    "/call-performance",
    response_model=CallPerformanceAPIResponse,
    status_code=status.HTTP_200_OK,
    operation_id="call-performance-report",
    summary="Call performance by batch or agent",
    description=(
        "Returns paginated call counts for an inclusive date range in the "
        "application timezone. Uses the same call status, outcome, and "
        "authenticated-user access scope as the dashboard summary. Calls "
        "without an assigned agent are grouped as Unassigned."
    ),
)
async def call_performance_report(
    payload: CallPerformanceRequest,
    service: DashboardService = Depends(get_dashboard_service),
    current_user=Depends(get_current_user),
) -> JSONResponse:
    logger.info(
        "API call-performance group_by=%s start_date=%s end_date=%s "
        "actor_user_id=%s page=%d page_size=%d",
        payload.group_by,
        payload.start_date,
        payload.end_date,
        current_user.user_id,
        payload.page,
        payload.page_size,
    )
    report = await service.get_call_performance(payload)
    return success_response(
        message=DashboardMessages.CALL_PERFORMANCE_FETCHED,
        data=report.model_dump(),
        status_code=status.HTTP_200_OK,
    )
