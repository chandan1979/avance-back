from __future__ import annotations

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse

from app.dependencies.auth import get_current_admin_user, get_current_user
from app.dependencies.services import get_bank_service
from app.schemas.bank import (
    BankIdRequest,
    BankResponse,
    CreateBankRequest,
    ListBanksRequest,
    UpdateBankRequest,
)
from app.services.bank_service import BankService
from app.utils.api_response import success_response
from app.utils.logger import get_logger
from app.utils.messages import BankMessages
from app.utils.pagination import PaginatedResult

logger = get_logger(__name__)
router = APIRouter(prefix="/banks", tags=["Banks"])


@router.post("/create-bank", response_model=dict, status_code=status.HTTP_201_CREATED, operation_id="create-bank", summary="Create bank")
async def create_bank(
    payload: CreateBankRequest,
    service: BankService = Depends(get_bank_service),
    current_user=Depends(get_current_admin_user),
) -> JSONResponse:
    logger.info("API create-bank bank_name=%s bank_code=%s branch=%s actor_user_id=%s", payload.bank_name, payload.bank_code, payload.branch, current_user.user_id)
    bank = await service.create_bank(payload, actor_user_id=current_user.user_id)
    await service.db.commit()
    logger.info("API create-bank done bank_id=%s", bank.bank_id)
    return success_response(
        message=BankMessages.BANK_CREATED,
        data=bank.model_dump(),
        status_code=status.HTTP_201_CREATED,
    )


@router.post("/update-bank", response_model=dict, status_code=status.HTTP_200_OK, operation_id="update-bank", summary="Update bank")
async def update_bank(
    payload: UpdateBankRequest,
    service: BankService = Depends(get_bank_service),
    current_user=Depends(get_current_admin_user),
) -> JSONResponse:
    logger.info("API update-bank bank_id=%s actor_user_id=%s", payload.bank_id, current_user.user_id)
    bank = await service.update_bank(payload.bank_id, payload, actor_user_id=current_user.user_id)
    await service.db.commit()
    logger.info("API update-bank done bank_id=%s", bank.bank_id)
    return success_response(
        message=BankMessages.BANK_UPDATED,
        data=bank.model_dump(),
        status_code=status.HTTP_200_OK,
    )


@router.post("/delete-bank", response_model=dict, status_code=status.HTTP_200_OK, operation_id="delete-bank", summary="Delete bank")
async def delete_bank(
    payload: BankIdRequest,
    service: BankService = Depends(get_bank_service),
    current_user=Depends(get_current_admin_user),
) -> JSONResponse:
    logger.info("API delete-bank bank_id=%s actor_user_id=%s", payload.bank_id, current_user.user_id)
    bank = await service.delete_bank(payload.bank_id, actor_user_id=current_user.user_id)
    await service.db.commit()
    return success_response(
        message=BankMessages.BANK_DELETED,
        data={"bank_id": bank.bank_id},
        status_code=status.HTTP_200_OK,
    )


@router.post("/list-banks", response_model=dict, status_code=status.HTTP_200_OK, operation_id="list-banks", summary="List banks")
async def list_banks(
    payload: ListBanksRequest | None = None,
    service: BankService = Depends(get_bank_service),
    current_user=Depends(get_current_user),
) -> JSONResponse:
    params = payload or ListBanksRequest()

    logger.info(
        "API list-banks page=%s limit=%s search=%s actor_user_id=%s",
        params.page, params.limit, params.search, current_user.user_id,
    )
    banks, total_count = await service.list_banks(
        page=params.page,
        limit=params.limit,
        search=params.search,
    )
    paginated = PaginatedResult.paginate_response(
        items=[bank.model_dump() for bank in banks],
        total_count=total_count,
        page=params.page,
        limit=params.limit,
    )
    return success_response(
        message=BankMessages.BANKS_LISTED,
        data=paginated,
        status_code=status.HTTP_200_OK,
    )


@router.post("/get-bank-by-id", response_model=dict, status_code=status.HTTP_200_OK, operation_id="get-bank-by-id", summary="Get bank by id")
async def get_bank_by_id(
    payload: BankIdRequest,
    service: BankService = Depends(get_bank_service),
    current_user=Depends(get_current_admin_user),
) -> JSONResponse:
    logger.info("API get-bank-by-id bank_id=%s actor_user_id=%s", payload.bank_id, current_user.user_id)
    bank = await service.get_bank_by_id(payload.bank_id)
    return success_response(
        message=BankMessages.BANK_FETCHED,
        data=bank.model_dump(),
        status_code=status.HTTP_200_OK,
    )