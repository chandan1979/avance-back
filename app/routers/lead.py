from __future__ import annotations

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse

from app.dependencies.auth import get_current_user
from app.dependencies.services import get_lead_service
from app.schemas.lead import AssignLeadsRequest, ListAllLeadsRequest, SearchLeadsRequest, UnassignLeadsRequest
from app.services.lead_service import LeadService
from app.utils.api_response import success_response
from app.utils.logger import get_logger
from app.utils.messages import LeadMessages
from app.utils.pagination import PaginatedResult

logger = get_logger(__name__)
router = APIRouter(prefix="/leads", tags=["Leads"])


@router.post(
    "/search-leads",
    response_model=dict,
    status_code=status.HTTP_200_OK,
    operation_id="search-leads",
    summary="Search leads with optional filters (paginated, newest first)",
)
async def search_leads(
    payload: SearchLeadsRequest | None = None,
    service: LeadService = Depends(get_lead_service),
    current_user=Depends(get_current_user),
) -> JSONResponse:
    params = payload or SearchLeadsRequest()

    logger.info(
        "API search-leads page=%s limit=%s search=%s customer_id=%s "
        "first_name=%s last_name=%s phone_number=%s calling_batch_id=%s "
        "status_id=%s property_project_id=%s actor_user_id=%s",
        params.page,
        params.limit,
        params.search,
        params.customer_id,
        params.first_name,
        params.last_name,
        params.phone_number,
        params.calling_batch_id,
        params.status_id,
        params.property_project_id,
        current_user.user_id,
    )
    is_admin = getattr(current_user, "role", None) is not None and current_user.role.code == "ADMIN"
    leads, total_count = await service.search_leads(
        page=params.page,
        limit=params.limit,
        search=params.search,
        customer_id=params.customer_id,
        first_name=params.first_name,
        last_name=params.last_name,
        phone_number=params.phone_number,
        calling_batch_id=params.calling_batch_id,
        status_id=params.status_id,
        property_project_id=params.property_project_id,
        current_user_id=current_user.user_id,
        is_admin=is_admin,
    )
    paginated = PaginatedResult.paginate_response(
        items=[lead.model_dump() for lead in leads],
        total_count=total_count,
        page=params.page,
        limit=params.limit,
    )
    logger.info("API search-leads done count=%d total=%d", len(leads), total_count)
    return success_response(
        message=LeadMessages.LEADS_SEARCHED,
        data=paginated,
        status_code=status.HTTP_200_OK,
    )


@router.post(
    "/list-all-leads",
    response_model=dict,
    status_code=status.HTTP_200_OK,
    operation_id="list-all-leads",
    summary="Get all leads (paginated, newest first)",
)
async def list_all_leads(
    payload: ListAllLeadsRequest | None = None,
    service: LeadService = Depends(get_lead_service),
    current_user=Depends(get_current_user),
) -> JSONResponse:
    params = payload or ListAllLeadsRequest()

    logger.info(
        "API list-all-leads page=%s limit=%s search=%s status_id=%s actor_user_id=%s",
        params.page,
        params.limit,
        params.search,
        params.status_id,
        current_user.user_id,
    )
    is_admin = getattr(current_user, "role", None) is not None and current_user.role.code == "ADMIN"
    leads, total_count, counts = await service.list_all_leads(
        page=params.page,
        limit=params.limit,
        search=params.search,
        status_id=params.status_id,
        current_user_id=current_user.user_id,
        is_admin=is_admin,
    )
    paginated = PaginatedResult.paginate_response(
        items=[lead.model_dump() for lead in leads],
        total_count=total_count,
        page=params.page,
        limit=params.limit,
    )
    logger.info("API list-all-leads done count=%d total=%d", len(leads), total_count)
    return success_response(
        message=LeadMessages.LEADS_FETCHED,
        data={
            "counts": counts,
            "leads": paginated,
        },
        status_code=status.HTTP_200_OK,
    )


@router.post(
    "/assign-leads",
    response_model=dict,
    status_code=status.HTTP_200_OK,
    operation_id="assign-leads",
    summary="Assign leads to a user (replaces existing assignment)",
)
async def assign_leads(
    payload: AssignLeadsRequest,
    service: LeadService = Depends(get_lead_service),
    current_user=Depends(get_current_user),
) -> JSONResponse:
    count = await service.assign_leads(payload.user_id, payload.lead_ids)
    await service.db.commit()
    return success_response(
        message="Leads assigned",
        data={"assigned_count": count},
        status_code=status.HTTP_200_OK,
    )


@router.post(
    "/unassign-leads",
    response_model=dict,
    status_code=status.HTTP_200_OK,
    operation_id="unassign-leads",
    summary="Unassign leads",
)
async def unassign_leads(
    payload: UnassignLeadsRequest,
    service: LeadService = Depends(get_lead_service),
    current_user=Depends(get_current_user),
) -> JSONResponse:
    count = await service.unassign_leads(payload.lead_ids)
    await service.db.commit()
    return success_response(
        message="Leads unassigned",
        data={"unassigned_count": count},
        status_code=status.HTTP_200_OK,
    )
