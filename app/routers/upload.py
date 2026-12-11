from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, UploadFile, status
from fastapi.responses import JSONResponse

from app.dependencies.auth import get_current_user
from app.dependencies.services import get_upload_service
from app.services.upload_service import UploadService
from app.utils.api_response import success_response
from app.utils.logger import get_logger
from app.utils.messages import UploadMessages

logger = get_logger(__name__)
router = APIRouter(prefix="/upload", tags=["Upload"])


@router.post(
    "/upload-customers",
    response_model=dict,
    status_code=status.HTTP_201_CREATED,
    operation_id="upload-customers",
    summary="Upload a CSV of customers",
    description=(
        "Accepts a CSV or Excel file. Each upload creates a batch, and valid rows "
        "link new or existing customers to leads with status NEW. Invalid rows are saved to customer_details_error, and "
        "every error row is returned in error_records. The same filename cannot "
        "be uploaded more than once for the same property project."
    ),
)
async def upload_customers(
    file: UploadFile = File(..., description="CSV or Excel file to upload (multipart/form-data)"),
    property_project_id: int | None = Form(default=None, gt=0, description="Active property project id"),
    page: int = Form(default=1, ge=1),
    limit: int | None = Form(default=None, ge=1, le=100),
    service: UploadService = Depends(get_upload_service),
    current_user=Depends(get_current_user),
) -> JSONResponse:
    logger.info(
        "API upload-customers called file=%s actor_user_id=%s page=%s",
        file.filename,
        current_user.user_id,
        page,
    )

    result = await service.upload_customers(
        file,
        property_project_id=property_project_id,
        page=page,
        limit=limit,
        actor_user_id=current_user.user_id,
    )

    logger.info(
        "API upload-customers succeeded batch_id=%s rows=%d imported=%d "
        "skipped_duplicates=%d errors=%d",
        result.batch.batch_id,
        result.summary.total_rows,
        result.summary.imported,
        result.summary.skipped_duplicates,
        result.summary.errors,
    )
    return success_response(
        message=UploadMessages.UPLOAD_SUCCESS,
        data=result.model_dump(),
        status_code=status.HTTP_201_CREATED,
    )
