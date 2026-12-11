from typing import Annotated

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse

from app.dbmodels.users import User
from app.dependencies.auth import get_current_admin_user, get_current_user
from app.dependencies.services import get_property_project_service
from app.schemas.property_project import (
    CreatePropertyProjectRequest,
    ListPropertyProjectsRequest,
    PropertyProjectIdRequest,
    PropertyProjectResponse,
    UpdatePropertyProjectRequest,
)
from app.services.property_project_service import PropertyProjectService
from app.utils.api_response import success_response
from app.utils.messages import PropertyProjectMessages
from app.utils.pagination import PaginatedResult

router = APIRouter(prefix="/property-projects", tags=["Property Projects"])

ProjectService = Annotated[PropertyProjectService, Depends(get_property_project_service)]
AdminUser = Annotated[User, Depends(get_current_admin_user)]
AuthenticatedUser = Annotated[User, Depends(get_current_user)]


@router.post("/create-property-project", status_code=status.HTTP_201_CREATED, operation_id="create-property-project")
async def create_property_project(
    payload: CreatePropertyProjectRequest, service: ProjectService, current_user: AdminUser
) -> JSONResponse:
    project = await service.create_property_project(payload, current_user.user_id)
    await service.db.commit()
    return success_response(
        message=PropertyProjectMessages.PROJECT_CREATED,
        data=PropertyProjectResponse.model_validate(project).model_dump(),
        status_code=status.HTTP_201_CREATED,
    )


@router.post("/update-property-project", operation_id="update-property-project")
async def update_property_project(
    payload: UpdatePropertyProjectRequest, service: ProjectService, current_user: AdminUser
) -> JSONResponse:
    project = await service.update_property_project(payload, current_user.user_id)
    await service.db.commit()
    return success_response(
        message=PropertyProjectMessages.PROJECT_UPDATED,
        data=PropertyProjectResponse.model_validate(project).model_dump(),
    )


@router.post("/delete-property-project", operation_id="delete-property-project")
async def delete_property_project(
    payload: PropertyProjectIdRequest, service: ProjectService, current_user: AdminUser
) -> JSONResponse:
    project = await service.delete_property_project(payload.property_project_id, current_user.user_id)
    await service.db.commit()
    return success_response(
        message=PropertyProjectMessages.PROJECT_DELETED,
        data=PropertyProjectResponse.model_validate(project).model_dump(),
    )


@router.post("/get-property-project-by-id", operation_id="get-property-project-by-id")
async def get_property_project_by_id(
    payload: PropertyProjectIdRequest, service: ProjectService, current_user: AdminUser
) -> JSONResponse:
    project = await service.get_property_project(payload.property_project_id)
    return success_response(
        message=PropertyProjectMessages.PROJECT_FETCHED,
        data=PropertyProjectResponse.model_validate(project).model_dump(),
    )


@router.post("/list-property-projects", operation_id="list-property-projects")
async def list_property_projects(
    service: ProjectService, current_user: AuthenticatedUser, payload: ListPropertyProjectsRequest | None = None
) -> JSONResponse:
    params = payload or ListPropertyProjectsRequest()
    if params.include_inactive:
        await get_current_admin_user(current_user)
    projects, total_count = await service.list_property_projects(params)
    return success_response(
        message=PropertyProjectMessages.PROJECTS_LISTED,
        data=PaginatedResult.paginate_response(
            items=[PropertyProjectResponse.model_validate(project).model_dump() for project in projects],
            total_count=total_count,
            page=params.page,
            limit=params.limit,
        ),
    )
