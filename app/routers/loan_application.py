from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import List, Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import JSONResponse, Response

from app.dependencies.auth import get_current_admin_user, get_current_user
from app.dependencies.services import get_loan_application_service
from app.schemas.loan_application import (
    ApproveLoanDocumentRequest,
    CreateLoanApplicationRequest,
    CreateMultipleLoanApplicationsRequest,
    CreateMultipleLoanApplicationsResponse,
    DeleteLoanApplicationRequest,
    DeleteLoanDocumentRequest,
    GetLoanApplicationByIdRequest,
    ListLoanApplicationsRequest,
    RejectLoanDocumentRequest,
    LoanDocumentResponse,
    UpdateLoanApplicationRequest,
)
from app.services.loan_application_service import LoanApplicationService
from app.utils.api_response import success_response
from app.utils.logger import get_logger
from app.utils.messages import LoanApplicationMessages, LoanDocumentMessages
from app.utils.pagination import PaginatedResult

logger = get_logger(__name__)
router = APIRouter(prefix="/loan-applications", tags=["Loan Applications"])


@router.post(
    "/create-loan-application",
    response_model=dict,
    status_code=status.HTTP_201_CREATED,
    operation_id="create-loan-application",
    summary="Create a Home Loan application",
)
async def create_loan_application(
    payload: CreateLoanApplicationRequest,
    service: LoanApplicationService = Depends(get_loan_application_service),
    current_user=Depends(get_current_admin_user),
) -> JSONResponse:
    logger.info(
        "API create-loan-application called lead_id=%s customer_id=%s loan_type_id=%s actor_user_id=%s",
        payload.lead_id,
        payload.customer_id,
        payload.loan_type_id,
        current_user.user_id,
    )
    application = await service.create_loan_application(
        payload, actor_user_id=current_user.user_id
    )
    await service.db.commit()
    logger.info(
        "API create-loan-application succeeded loan_application_id=%s",
        application.loan_application_id,
    )
    return success_response(
        message=LoanApplicationMessages.LOAN_APP_CREATED,
        data=application.model_dump(),
        status_code=status.HTTP_201_CREATED,
    )


@router.post(
    "/create-multiple",
    response_model=dict,
    status_code=status.HTTP_201_CREATED,
    operation_id="create-multiple-loan-applications",
    summary="Create a Home Loan application (legacy bulk response)",
)
async def create_multiple_loan_applications(
    payload: CreateMultipleLoanApplicationsRequest,
    service: LoanApplicationService = Depends(get_loan_application_service),
    current_user=Depends(get_current_admin_user),
) -> JSONResponse:
    logger.info(
        "API create-multiple called lead_id=%s customer_id=%s loan_type_ids=%s actor_user_id=%s",
        payload.lead_id,
        payload.customer_id,
        payload.loan_type_ids,
        current_user.user_id,
    )
    applications = await service.create_multiple_loan_applications(
        payload, actor_user_id=current_user.user_id
    )
    await service.db.commit()
    logger.info(
        "API create-multiple succeeded count=%d lead_id=%s",
        len(applications),
        payload.lead_id,
    )
    response_data = CreateMultipleLoanApplicationsResponse(
        items=applications,
        total_created=len(applications),
    )
    return success_response(
        message=f"Created {len(applications)} loan application(s)",
        data=response_data.model_dump(),
        status_code=status.HTTP_201_CREATED,
    )


@router.post(
    "/update-loan-application",
    response_model=dict,
    status_code=status.HTTP_200_OK,
    operation_id="update-loan-application",
    summary="Update a loan application by id (multipart: metadata + optional documents)",
)
async def update_loan_application(
    loan_application_id: int = Form(..., gt=0),
    application_number: Optional[str] = Form(None),
    lead_id: Optional[int] = Form(None),
    customer_id: Optional[str] = Form(None),
    agent_user_id: Optional[int] = Form(None),
    loan_type_id: Optional[int] = Form(None),
    requested_amount: Optional[str] = Form(None),
    status_id: Optional[int] = Form(None),
    notes: Optional[str] = Form(None),
    document_type_id: Optional[int] = Form(None),
    document_status_id: Optional[int] = Form(None),
    document_notes: Optional[str] = Form(None),
    files: Optional[List[UploadFile]] = File(
        None, description="Optional document files to upload alongside the update"
    ),
    # Customer detail fields (optional)
    customer_first_name: Optional[str] = Form(None),
    customer_middle_name: Optional[str] = Form(None),
    customer_last_name: Optional[str] = Form(None),
    customer_date_of_birth: Optional[str] = Form(None),
    customer_gender_id: Optional[int] = Form(None),
    customer_pan_number: Optional[str] = Form(None),
    customer_aadhaar_last4: Optional[str] = Form(None),
    customer_primary_phone: Optional[str] = Form(None),
    customer_secondary_phone: Optional[str] = Form(None),
    customer_email: Optional[str] = Form(None),
    customer_primary_address: Optional[str] = Form(None),
    customer_secondary_address: Optional[str] = Form(None),
    customer_occupation: Optional[str] = Form(None),
    service: LoanApplicationService = Depends(get_loan_application_service),
    current_user=Depends(get_current_admin_user),
) -> JSONResponse:
    logger.info(
        "API update-loan-application called loan_application_id=%s actor_user_id=%s files=%s",
        loan_application_id,
        current_user.user_id,
        len(files) if files else 0,
    )

    # Build the payload — only include fields that were actually supplied so the
    # service's "non-null means change" logic stays correct.
    update_kwargs: dict = {"loan_application_id": loan_application_id}
    if application_number is not None:
        update_kwargs["application_number"] = application_number
    if lead_id is not None:
        update_kwargs["lead_id"] = lead_id
    if customer_id is not None:
        update_kwargs["customer_id"] = customer_id
    if agent_user_id is not None:
        update_kwargs["agent_user_id"] = agent_user_id
    if loan_type_id is not None:
        update_kwargs["loan_type_id"] = loan_type_id
    if requested_amount is not None:
        update_kwargs["requested_amount"] = Decimal(requested_amount)
    if status_id is not None:
        update_kwargs["status_id"] = status_id
    if notes is not None:
        update_kwargs["notes"] = notes
    if document_status_id is not None:
        update_kwargs["document_status_id"] = document_status_id

    # Customer detail fields
    if customer_first_name is not None:
        update_kwargs["customer_first_name"] = customer_first_name
    if customer_middle_name is not None:
        update_kwargs["customer_middle_name"] = customer_middle_name
    if customer_last_name is not None:
        update_kwargs["customer_last_name"] = customer_last_name
    if customer_date_of_birth is not None:
        update_kwargs["customer_date_of_birth"] = date.fromisoformat(customer_date_of_birth)
    if customer_gender_id is not None:
        update_kwargs["customer_gender_id"] = customer_gender_id
    if customer_pan_number is not None:
        update_kwargs["customer_pan_number"] = customer_pan_number
    if customer_aadhaar_last4 is not None:
        update_kwargs["customer_aadhaar_last4"] = customer_aadhaar_last4
    if customer_primary_phone is not None:
        update_kwargs["customer_primary_phone"] = customer_primary_phone
    if customer_secondary_phone is not None:
        update_kwargs["customer_secondary_phone"] = customer_secondary_phone
    if customer_email is not None:
        update_kwargs["customer_email"] = customer_email
    if customer_primary_address is not None:
        update_kwargs["customer_primary_address"] = customer_primary_address
    if customer_secondary_address is not None:
        update_kwargs["customer_secondary_address"] = customer_secondary_address
    if customer_occupation is not None:
        update_kwargs["customer_occupation"] = customer_occupation

    payload = UpdateLoanApplicationRequest(**update_kwargs)

    application = await service.update_loan_application(
        payload,
        actor_user_id=current_user.user_id,
        files=files,
        document_type_id=document_type_id,
        document_notes=document_notes,
    )
    await service.db.commit()
    logger.info(
        "API update-loan-application succeeded loan_application_id=%s",
        application.loan_application_id,
    )
    return success_response(
        message=LoanApplicationMessages.LOAN_APP_UPDATED,
        data=application.model_dump(),
        status_code=status.HTTP_200_OK,
    )


@router.post(
    "/upload-loan-documents",
    response_model=dict,
    status_code=status.HTTP_201_CREATED,
    operation_id="upload-loan-documents",
    summary="Upload documents for a loan application (separate API)",
)
async def upload_loan_documents(
    loan_application_id: int = Form(..., gt=0),
    document_type_id: Optional[int] = Form(None),
    notes: Optional[str] = Form(None),
    files: Optional[List[UploadFile]] = File(
        None, description="Document files to upload. No field is mandatory."
    ),
    service: LoanApplicationService = Depends(get_loan_application_service),
    current_user=Depends(get_current_user),
) -> JSONResponse:
    is_admin = (
        getattr(current_user, "role", None) is not None
        and current_user.role.code == "ADMIN"
    )
    logger.info(
        "API upload-loan-documents called loan_application_id=%s document_type_id=%s files=%s actor_user_id=%s",
        loan_application_id,
        document_type_id,
        len(files) if files else 0,
        current_user.user_id,
    )
    documents = await service.save_loan_documents(
        loan_application_id=loan_application_id,
        files=files,
        document_type_id=document_type_id,
        notes=notes,
        actor_user_id=current_user.user_id,
        is_admin=is_admin,
    )
    await service.db.commit()
    logger.info(
        "API upload-loan-documents succeeded loan_application_id=%s count=%d",
        loan_application_id,
        len(documents),
    )
    return success_response(
        message=LoanDocumentMessages.LOAN_DOC_UPLOADED,
        data=[document.model_dump() for document in documents],
        status_code=status.HTTP_201_CREATED,
    )


@router.get(
    "/{loan_application_id}/documents/{document_id}/content",
    response_class=Response,
    status_code=status.HTTP_200_OK,
    operation_id="get-loan-document-content",
    summary="Preview or download an authorized loan document",
)
async def get_loan_document_content(
    loan_application_id: int,
    document_id: int,
    service: LoanApplicationService = Depends(get_loan_application_service),
    current_user=Depends(get_current_user),
) -> Response:
    is_admin = (
        getattr(current_user, "role", None) is not None
        and current_user.role.code == "ADMIN"
    )
    result = await service.get_document_content(
        loan_application_id,
        document_id,
        actor_user_id=current_user.user_id,
        is_admin=is_admin,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="Loan document not found")

    content, file_name, media_type = result
    await service.db.commit()
    disposition = "inline" if media_type.startswith("image/") or media_type == "application/pdf" else "attachment"
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Cache-Control": "private, no-store",
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(file_name, safe='')}",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post(
    "/delete-loan-document",
    response_model=dict,
    status_code=status.HTTP_200_OK,
    operation_id="delete-loan-document",
    summary="Delete a loan document by id (soft delete + remove from storage)",
)
async def delete_loan_document(
    payload: DeleteLoanDocumentRequest,
    service: LoanApplicationService = Depends(get_loan_application_service),
    current_user=Depends(get_current_user),
) -> JSONResponse:
    logger.info(
        "API delete-loan-document called document_id=%s actor_user_id=%s",
        payload.document_id,
        current_user.user_id,
    )
    result = await service.delete_loan_document(
        payload,
        actor_user_id=current_user.user_id,
        is_admin=(
            getattr(current_user, "role", None) is not None
            and current_user.role.code == "ADMIN"
        ),
    )
    await service.db.commit()
    logger.info(
        "API delete-loan-document succeeded document_id=%s",
        payload.document_id,
    )
    return success_response(
        message=LoanDocumentMessages.LOAN_DOC_DELETED,
        data=result,
        status_code=status.HTTP_200_OK,
    )


@router.post(
    "/delete-loan-application",
    response_model=dict,
    status_code=status.HTTP_200_OK,
    operation_id="delete-loan-application",
    summary="Delete a loan application by id (soft delete)",
)
async def delete_loan_application(
    payload: DeleteLoanApplicationRequest,
    service: LoanApplicationService = Depends(get_loan_application_service),
    current_user=Depends(get_current_user),
) -> JSONResponse:
    logger.info(
        "API delete-loan-application called loan_application_id=%s actor_user_id=%s",
        payload.loan_application_id,
        current_user.user_id,
    )
    result = await service.delete_loan_application(
        payload, actor_user_id=current_user.user_id
    )
    await service.db.commit()
    logger.info(
        "API delete-loan-application succeeded loan_application_id=%s",
        result["loan_application_id"],
    )
    return success_response(
        message=LoanApplicationMessages.LOAN_APP_DELETED,
        data=result,
        status_code=status.HTTP_200_OK,
    )


@router.post(
    "/reject-loan-document",
    response_model=dict,
    status_code=status.HTTP_200_OK,
    operation_id="reject-loan-document",
    summary="Reject a loan document",
)
async def reject_loan_document(
    payload: RejectLoanDocumentRequest,
    service: LoanApplicationService = Depends(get_loan_application_service),
    current_user=Depends(get_current_user),
) -> JSONResponse:
    is_admin = (
        getattr(current_user, "role", None) is not None
        and current_user.role.code == "ADMIN"
    )
    document = await service.reject_loan_document(
        payload.document_id,
        reject_notes=payload.reject_notes,
        actor_user_id=current_user.user_id,
        is_admin=is_admin,
    )
    await service.db.commit()
    return success_response(
        message="Loan document rejected",
        data=document.model_dump(),
        status_code=status.HTTP_200_OK,
    )

@router.post(
    "/approve-loan-document",
    response_model=dict,
    status_code=status.HTTP_200_OK,
    operation_id="approve-loan-document",
    summary="Approve a loan document",
)
async def approve_loan_document(
    payload: ApproveLoanDocumentRequest,
    service: LoanApplicationService = Depends(get_loan_application_service),
    current_user=Depends(get_current_user),
) -> JSONResponse:
    is_admin = (
        getattr(current_user, "role", None) is not None
        and current_user.role.code == "ADMIN"
    )
    document = await service.approve_loan_document(
        payload.document_id,
        actor_user_id=current_user.user_id,
        is_admin=is_admin,
    )
    await service.db.commit()
    return success_response(
        message="Loan document approved",
        data=document.model_dump(),
        status_code=status.HTTP_200_OK,
    )
@router.post(
    "/get-loan-application-by-id",
    response_model=dict,
    status_code=status.HTTP_200_OK,
    operation_id="get-loan-application-by-id",
    summary="Get a loan application by id",
)
async def get_loan_application_by_id(
    payload: GetLoanApplicationByIdRequest,
    service: LoanApplicationService = Depends(get_loan_application_service),
    current_user=Depends(get_current_user),
) -> JSONResponse:
    logger.info(
        "API get-loan-application-by-id called loan_application_id=%s actor_user_id=%s",
        payload.loan_application_id,
        current_user.user_id,
    )
    application = await service.get_loan_application_by_id(
        payload,
        actor_user_id=current_user.user_id,
        is_admin=(
            getattr(current_user, "role", None) is not None
            and current_user.role.code == "ADMIN"
        ),
    )
    logger.info(
        "API get-loan-application-by-id succeeded loan_application_id=%s",
        application.loan_application_id,
    )
    return success_response(
        message=LoanApplicationMessages.LOAN_APP_FETCHED,
        data=application.model_dump(),
        status_code=status.HTTP_200_OK,
    )


@router.post(
    "/list-loan-application",
    response_model=dict,
    status_code=status.HTTP_200_OK,
    operation_id="list-loan-application",
    summary="List loan applications (paginated, newest first)",
)
async def list_loan_applications(
    payload: ListLoanApplicationsRequest | None = None,
    service: LoanApplicationService = Depends(get_loan_application_service),
    current_user=Depends(get_current_user),
) -> JSONResponse:
    params = payload or ListLoanApplicationsRequest()
    logger.info(
        "API list-loan-application actor_user_id=%s page=%d limit=%d "
        "status_id=%s loan_type_id=%s lead_id=%s agent_user_id=%s search=%s",
        current_user.user_id,
        params.page,
        params.limit,
        params.status_id,
        params.loan_type_id,
        params.lead_id,
        params.agent_user_id,
        params.search,
    )
    is_admin = getattr(current_user, "role", None) is not None and current_user.role.code == "ADMIN"
    # Soft-deleted applications are always excluded and the newest is on top.
    applications, total_count = await service.list_loan_applications(
        params,
        actor_user_id=current_user.user_id,
        is_admin=is_admin,
    )
    paginated = PaginatedResult.paginate_response(
        items=[application.model_dump() for application in applications],
        total_count=total_count,
        page=params.page,
        limit=params.limit,
    )
    logger.info(
        "API list-loan-application succeeded actor_user_id=%s count=%d total=%d",
        current_user.user_id,
        len(applications),
        total_count,
    )
    return success_response(
        message=LoanApplicationMessages.LOAN_APPS_LISTED,
        data=paginated,
        status_code=status.HTTP_200_OK,
    )
