from __future__ import annotations

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from app.services.audit_service import AuditService
from app.dependencies.auth import get_current_admin_user
from app.dependencies.services import get_audit_service
from app.schemas.audit import AuditLogResponse, ListAuditLogsRequest
from app.utils.pagination import PaginatedResult
from app.utils.api_response import success_response
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter(prefix="/audit-logs", tags=["Audit Logs"])


@router.post(
    "/get-audit-filter-options",
    response_model=dict,
    summary="List distinct audit target types and actions (admin only)",
)
async def get_audit_filter_options(
    current_user=Depends(get_current_admin_user),
    service: AuditService = Depends(get_audit_service),
) -> JSONResponse:
    logger.info("API get-audit-filter-options called user_id=%s", current_user.user_id)
    options = await service.get_filter_options()
    return success_response(
        message="Audit filter options listed",
        data=options,
        status_code=status.HTTP_200_OK,
    )


@router.post("/list-audit-logs", response_model=dict, summary="List audit logs (admin only)")
async def list_audit_logs(
    payload: ListAuditLogsRequest,
    current_user=Depends(get_current_admin_user),
    service: AuditService = Depends(get_audit_service),
) -> JSONResponse:
    logger.info("API list-audit-logs called user_id=%s limit=%d offset=%d", current_user.user_id, payload.limit, payload.offset)
    try:
        logs, total_count = await service.list_audit_logs(
            limit=payload.limit,
            offset=payload.offset,
            actor_user_id=current_user.user_id,
            search=payload.search,
            start_date=payload.start_date,
            end_date=payload.end_date,
            target_type=payload.target_type,
            action=payload.action,
        )
        paginated = PaginatedResult.paginate_response(
            items=logs,
            total_count=total_count,
            page=(payload.offset // payload.limit) + 1 if payload.limit > 0 else 1,
            limit=payload.limit,
        )
        logger.info("API list-audit-logs succeeded user_id=%s count=%d", current_user.user_id, len(logs))
        return success_response(message="Audit logs listed", data=paginated, status_code=status.HTTP_200_OK)
    except ValueError as exc:
        logger.warning("API list-audit-logs validation error user_id=%s error=%s", current_user.user_id, exc)
        raise
    except Exception as exc:
        logger.exception("API list-audit-logs failed user_id=%s error=%s", current_user.user_id, exc)
        raise
