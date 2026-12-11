from __future__ import annotations

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from app.dependencies.auth import get_current_admin_user, get_current_user
from app.dependencies.services import get_user_service
from app.schemas.user import (
    CheckUserNameRequest,
    CreateUserRequest,
    ListUsersRequest,
    UpdateUserRequest,
    UserIdRequest,
    UserNameCheckResponse,
    UserResponse,
)
from app.services.user_service import UserService
from app.utils.api_response import success_response
from app.utils.logger import get_logger
from app.utils.messages import UserMessages
from app.utils.pagination import PaginatedResult

logger = get_logger(__name__)
router = APIRouter(prefix="/users", tags=["Users"])


@router.post("/create-user", response_model=dict, status_code=status.HTTP_201_CREATED, operation_id="create-user", summary="Create user")
async def create_user(
    payload: CreateUserRequest,
    service: UserService = Depends(get_user_service),
    current_user=Depends(get_current_admin_user),
) -> JSONResponse:
    logger.info("API create-user email=%s actor_user_id=%s", payload.email, current_user.user_id)
    user = await service.create_user(payload, actor_user_id=current_user.user_id)
    await service.db.commit()
    logger.info("API create-user done user_id=%s", user.user_id)
    return success_response(
        message=UserMessages.USER_CREATED,
        data=user.model_dump(),
        status_code=status.HTTP_201_CREATED,
    )


@router.post("/update-user", response_model=dict, status_code=status.HTTP_200_OK, operation_id="update-user", summary="Update user")
async def update_user(
    payload: UpdateUserRequest,
    service: UserService = Depends(get_user_service),
    current_user=Depends(get_current_user),
) -> JSONResponse:
    logger.info("API update-user user_id=%s actor_user_id=%s", payload.user_id, current_user.user_id)
    user = await service.update_user(payload.user_id, payload, actor_user_id=current_user.user_id)
    await service.db.commit()
    logger.info("API update-user done user_id=%s", user.user_id)
    return success_response(
        message=UserMessages.USER_UPDATED,
        data=user.model_dump(),
        status_code=status.HTTP_200_OK,
    )


@router.post("/delete-user", response_model=dict, status_code=status.HTTP_200_OK, operation_id="delete-user", summary="Delete user")
async def delete_user(
    payload: UserIdRequest,
    service: UserService = Depends(get_user_service),
    current_user=Depends(get_current_admin_user),
) -> JSONResponse:
    logger.info("API delete-user user_id=%s actor_user_id=%s", payload.user_id, current_user.user_id)
    user = await service.delete_user(payload.user_id, actor_user_id=current_user.user_id)
    await service.db.commit()
    return success_response(
        message=UserMessages.USER_DELETED,
        data={"user_id": user.user_id},
        status_code=status.HTTP_200_OK,
    )


@router.post("/list-users", response_model=dict, status_code=status.HTTP_200_OK, operation_id="list-users", summary="List users")
async def list_users(
    payload: ListUsersRequest | None = None,
    service: UserService = Depends(get_user_service),
    current_user=Depends(get_current_admin_user),
) -> JSONResponse:
    # Every field is optional, so an empty request body is valid and simply
    # returns the first page with no filters applied.
    params = payload or ListUsersRequest()

    logger.info(
        "API list-users page=%s limit=%s actor_user_id=%s",
        params.page, params.limit, current_user.user_id,
    )
    users, total_count = await service.list_users(
        page=params.page,
        limit=params.limit,
        search=params.search,
        is_active=params.is_active,
        role_id=params.role_id,
    )
    paginated = PaginatedResult.paginate_response(
        items=[user.model_dump() for user in users],
        total_count=total_count,
        page=params.page,
        limit=params.limit,
    )
    return success_response(
        message=UserMessages.USERS_LISTED,
        data=paginated,
        status_code=status.HTTP_200_OK,
    )


@router.post("/list-active-agents", response_model=dict, status_code=status.HTTP_200_OK, operation_id="list-active-agents", summary="List active agent users")
async def list_active_agents(
    service: UserService = Depends(get_user_service),
    current_user=Depends(get_current_admin_user),
) -> JSONResponse:
    logger.info("API list-active-agents actor_user_id=%s", current_user.user_id)
    users = await service.list_active_agents()
    return success_response(
        message=UserMessages.USERS_LISTED,
        data=[user.model_dump() for user in users],
        status_code=status.HTTP_200_OK,
    )
@router.post("/get-user-by-id", response_model=dict, status_code=status.HTTP_200_OK, operation_id="get-user-by-id", summary="Get user by id")
async def get_user_by_id(
    payload: UserIdRequest,
    service: UserService = Depends(get_user_service),
    current_user=Depends(get_current_user),
) -> JSONResponse:
    logger.info("API get-user-by-id user_id=%s actor_user_id=%s", payload.user_id, current_user.user_id)
    user = await service.get_user_by_id(payload.user_id)
    return success_response(
        message=UserMessages.USER_FETCHED,
        data=user.model_dump(),
        status_code=status.HTTP_200_OK,
    )


@router.post("/check-user-name", response_model=dict, status_code=status.HTTP_200_OK, operation_id="check-user-name", summary="Check if username exists")
async def check_user_name(
    payload: CheckUserNameRequest,
    service: UserService = Depends(get_user_service),
    current_user=Depends(get_current_admin_user),
) -> JSONResponse:
    logger.info("API check-user-name user_name=%s", payload.user_name)
    result = await service.check_user_name(payload.user_name)
    return success_response(
        message=UserMessages.USER_NAME_CHECKED,
        data=result.model_dump(),
        status_code=status.HTTP_200_OK,
    )
