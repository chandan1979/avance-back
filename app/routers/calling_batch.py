from __future__ import annotations

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse

from app.dependencies.auth import get_current_admin_user
from app.dependencies.services import get_calling_batch_service
from app.schemas.calling_batch import (
    CallingBatchNameResponse,
    CallingBatchResponse,
    DeleteCallingBatchRequest,
    GetBatchRecordsByNameRequest,
    GetCallingBatchByIdRequest,
    GetCallingBatchByNameRequest,
    ListBatchErrorRecordsRequest,
    ListBatchesRequest,
    ReprocessErrorRecordRequest,
    ReprocessErrorResponse,
    UpdateCallingBatchRequest,
)
from app.services.calling_batch_service import CallingBatchService
from app.utils.api_response import success_response
from app.utils.logger import get_logger
from app.utils.messages import BatchMessages
from app.utils.pagination import PaginatedResult

logger = get_logger(__name__)
router = APIRouter(prefix="/calling-batches", tags=["Calling Batches"])


@router.post(
    "/update-calling-batch",
    response_model=dict,
    status_code=status.HTTP_200_OK,
    operation_id="update-calling-batch",
    summary="Update a calling batch",
)
async def update_calling_batch(
    payload: UpdateCallingBatchRequest,
    service: CallingBatchService = Depends(get_calling_batch_service),
    current_user=Depends(get_current_admin_user),
) -> JSONResponse:
    logger.info(
        "API update-calling-batch batch_id=%s actor_user_id=%s",
        payload.batch_id,
        current_user.user_id,
    )
    batch = await service.update_batch(payload, actor_user_id=current_user.user_id)
    await service.db.commit()
    logger.info("API update-calling-batch done batch_id=%s", batch.batch_id)
    return success_response(
        message=BatchMessages.BATCH_UPDATED,
        data=batch.model_dump(mode="json"),
        status_code=status.HTTP_200_OK,
    )


@router.post(
    "/delete-calling-batch",
    response_model=dict,
    status_code=status.HTTP_200_OK,
    operation_id="delete-calling-batch",
    summary="Delete a Draft calling batch and its exclusively owned records",
)
async def delete_calling_batch(
    payload: DeleteCallingBatchRequest,
    service: CallingBatchService = Depends(get_calling_batch_service),
    current_user=Depends(get_current_admin_user),
) -> JSONResponse:
    logger.info(
        "API delete-calling-batch batch_id=%s actor_user_id=%s",
        payload.batch_id,
        current_user.user_id,
    )
    result = await service.delete_batch(payload, actor_user_id=current_user.user_id)
    await service.db.commit()
    logger.info("API delete-calling-batch done batch_id=%s", result["batch_id"])
    return success_response(
        message=BatchMessages.BATCH_DELETED,
        data=result,
        status_code=status.HTTP_200_OK,
    )


@router.post(
    "/get-calling-batch-by-name",
    response_model=dict,
    status_code=status.HTTP_200_OK,
    operation_id="get-calling-batch-by-name",
    summary="Get a calling batch by name",
)
async def get_calling_batch_by_name(
    payload: GetCallingBatchByNameRequest,
    service: CallingBatchService = Depends(get_calling_batch_service),
    current_user=Depends(get_current_admin_user),
) -> JSONResponse:
    logger.info(
        "API get-calling-batch-by-name batch_name=%s actor_user_id=%s",
        payload.batch_name,
        current_user.user_id,
    )
    batch = await service.get_batch_by_name(payload)
    logger.info("API get-calling-batch-by-name done batch_id=%s", batch.batch_id)
    return success_response(
        message=BatchMessages.BATCH_FETCHED,
        data=batch.model_dump(mode="json"),
        status_code=status.HTTP_200_OK,
    )


@router.post(
    "/get-calling-batch-by-id",
    response_model=dict,
    status_code=status.HTTP_200_OK,
    operation_id="get-calling-batch-by-id",
    summary="Get a calling batch by id",
)
async def get_calling_batch_by_id(
    payload: GetCallingBatchByIdRequest,
    service: CallingBatchService = Depends(get_calling_batch_service),
    current_user=Depends(get_current_admin_user),
) -> JSONResponse:
    logger.info(
        "API get-calling-batch-by-id batch_id=%s actor_user_id=%s",
        payload.batch_id,
        current_user.user_id,
    )
    batch = await service.get_batch_by_id(payload)
    logger.info("API get-calling-batch-by-id done batch_id=%s", batch.batch_id)
    return success_response(
        message=BatchMessages.BATCH_FETCHED,
        data=batch.model_dump(mode="json"),
        status_code=status.HTTP_200_OK,
    )


@router.post(
    "/list-calling-batch",
    response_model=dict,
    status_code=status.HTTP_200_OK,
    operation_id="list-calling-batch",
    summary="List calling batches",
)
async def list_calling_batches(
    payload: ListBatchesRequest | None = None,
    service: CallingBatchService = Depends(get_calling_batch_service),
    current_user=Depends(get_current_admin_user),
) -> JSONResponse:
    params = payload or ListBatchesRequest()
    logger.info(
        "API list-calling-batch page=%s limit=%s search=%s actor_user_id=%s",
        params.page,
        params.limit,
        params.search,
        current_user.user_id,
    )
    batches, total_count = await service.list_batches(params)
    paginated = PaginatedResult.paginate_response(
        items=[batch.model_dump(mode="json") for batch in batches],
        total_count=total_count,
        page=params.page,
        limit=params.limit,
    )
    logger.info("API list-calling-batch done count=%d total=%d", len(batches), total_count)
    return success_response(
        message=BatchMessages.BATCHES_LISTED,
        data=paginated,
        status_code=status.HTTP_200_OK,
    )


@router.post(
    "/list-calling-batch-names",
    response_model=dict,
    status_code=status.HTTP_200_OK,
    operation_id="list-calling-batch-names",
    summary="List calling batch names (id + name)",
)
async def list_calling_batch_names(
    service: CallingBatchService = Depends(get_calling_batch_service),
    current_user=Depends(get_current_admin_user),
) -> JSONResponse:
    logger.info(
        "API list-calling-batch-names actor_user_id=%s",
        current_user.user_id,
    )
    batches = await service.list_batch_names()
    logger.info("API list-calling-batch-names done count=%d", len(batches))
    return success_response(
        message=BatchMessages.BATCH_NAMES_LISTED,
        data=[batch.model_dump() for batch in batches],
        status_code=status.HTTP_200_OK,
    )


@router.post(
    "/get-batch-records-by-name",
    response_model=dict,
    status_code=status.HTTP_200_OK,
    operation_id="get-batch-records-by-name",
    summary="Get batch records by batch name",
)
async def get_batch_records_by_name(
    payload: GetBatchRecordsByNameRequest,
    service: CallingBatchService = Depends(get_calling_batch_service),
    current_user=Depends(get_current_admin_user),
) -> JSONResponse:
    logger.info(
        "API get-batch-records-by-name batch_name=%s page=%s limit=%s actor_user_id=%s",
        payload.batch_name,
        payload.page,
        payload.limit,
        current_user.user_id,
    )
    result, total_count = await service.get_batch_records_by_name(payload)
    return success_response(
        message=BatchMessages.BATCH_RECORDS_FETCHED,
        data=result,
        status_code=status.HTTP_200_OK,
    )


@router.post(
    "/list-error-records",
    response_model=dict,
    status_code=status.HTTP_200_OK,
    operation_id="list-error-records",
    summary="List unresolved error records for a calling batch",
)
async def list_error_records(
    payload: ListBatchErrorRecordsRequest,
    service: CallingBatchService = Depends(get_calling_batch_service),
    current_user=Depends(get_current_admin_user),
) -> JSONResponse:
    logger.info(
        "API list-error-records batch_id=%s page=%s limit=%s actor_user_id=%s",
        payload.batch_id,
        payload.page,
        payload.limit,
        current_user.user_id,
    )
    items, total_count = await service.list_error_records(payload)
    data = PaginatedResult.paginate_response(
        items=[item.model_dump(mode="json") for item in items],
        total_count=total_count,
        page=payload.page,
        limit=payload.limit,
    )
    logger.info(
        "API list-error-records done batch_id=%s count=%d total=%d",
        payload.batch_id,
        len(items),
        total_count,
    )
    return success_response(
        message=BatchMessages.BATCH_ERROR_RECORDS_FETCHED,
        data=data,
        status_code=status.HTTP_200_OK,
    )


@router.post(
    "/reprocess-error-record",
    response_model=dict,
    status_code=status.HTTP_200_OK,
    operation_id="reprocess-error-record",
    summary="Reprocess a single error record",
)
async def reprocess_error_record(
    payload: ReprocessErrorRecordRequest,
    service: CallingBatchService = Depends(get_calling_batch_service),
    current_user=Depends(get_current_admin_user),
) -> JSONResponse:
    logger.info(
        "API reprocess-error-record error_id=%s batch_id=%s actor_user_id=%s",
        payload.error_id,
        payload.batch_id,
        current_user.user_id,
    )
    result = await service.reprocess_error_record(payload, actor_user_id=current_user.user_id)
    logger.info(
        "API reprocess-error-record done error_id=%s status=%s",
        payload.error_id,
        result.status,
    )
    return success_response(
        message=BatchMessages.BATCH_ERROR_REPROCESS_COMPLETED.format(
            batch_id=payload.batch_id, imported=1 if result.status == "success" else 0, errors=1 if result.status == "failed" else 0
        ),
        data=result.model_dump(),
        status_code=status.HTTP_200_OK,
    )
