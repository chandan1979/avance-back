from __future__ import annotations

from io import BytesIO

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse, StreamingResponse

from app.dependencies.auth import get_current_user
from app.dependencies.services import get_customer_service
from app.schemas.customer import CustomerResponse, ListAllCustomersRequest
from app.services.customer_service import CustomerService
from app.utils.api_response import success_response
from app.utils.logger import get_logger
from app.utils.messages import CustomerMessages
from app.utils.pagination import PaginatedResult

logger = get_logger(__name__)
router = APIRouter(prefix="/customers", tags=["Customers"])


@router.post(
    "/download-customer-template",
    summary="Download customer Excel template",
    response_class=StreamingResponse,
)
async def download_customer_template():
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.worksheet.datavalidation import DataValidation

    wb = Workbook()
    ws = wb.active
    ws.title = "Customer Template"

    headers = [
        "FirstName", "LastName", "MiddleName", "DOB", "Gender",
        "PrimaryPhone", "SecondaryPhone", "Email", "Address", "Occupation",
    ]

    header_fill = PatternFill(start_color="b49277", end_color="b49277", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF")

    for col_idx, header in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col_idx, value=header)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for col_idx, header in enumerate(headers, start=1):
        ws.column_dimensions[ws.cell(row=1, column=col_idx).column_letter].width = max(len(header) + 4, 15)

    gender_dv = DataValidation(type="list", formula1='"Male,Female"', allow_blank=True)
    ws.add_data_validation(gender_dv)
    gender_dv.add("E2:E1000")

    for row in range(2, 1001):
        ws.cell(row=row, column=4).number_format = "dd-mm-yyyy"
    for row in range(2, 1001):
        ws.cell(row=row, column=6).number_format = "@"
        ws.cell(row=row, column=7).number_format = "@"

    buffer = BytesIO()
    wb.save(buffer)
    buffer.seek(0)

    return StreamingResponse(
        buffer,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=customer_template.xlsx"},
    )


@router.post(
    "/list-all-customers",
    response_model=dict,
    status_code=status.HTTP_200_OK,
    operation_id="list-all-customers",
    summary="Get all customers (paginated, newest first)",
)
async def list_all_customers(
    payload: ListAllCustomersRequest | None = None,
    service: CustomerService = Depends(get_customer_service),
    current_user=Depends(get_current_user),
) -> JSONResponse:
    params = payload or ListAllCustomersRequest()

    logger.info(
        "API list-all-customers page=%s limit=%s search=%s actor_user_id=%s",
        params.page,
        params.limit,
        params.search,
        current_user.user_id,
    )
    is_admin = getattr(current_user, "role", None) is not None and current_user.role.code == "ADMIN"
    customers, total_count = await service.list_all_customers(
        page=params.page,
        limit=params.limit,
        search=params.search,
        customers_added_this_month=params.customers_added_this_month,
        followup_only=params.followup_count,
        current_user_id=current_user.user_id,
        is_admin=is_admin,
    )
    counts = await service.get_customer_counts(current_user_id=current_user.user_id, is_admin=is_admin)
    paginated = PaginatedResult.paginate_response(
        items=[c.model_dump() for c in customers],
        total_count=total_count,
        page=params.page,
        limit=params.limit,
    )
    paginated["items"] = {"counts": counts, "customers": paginated["items"]}
    logger.info(
        "API list-all-customers done count=%d total=%d", len(customers), total_count
    )
    return success_response(
        message=CustomerMessages.CUSTOMERS_LISTED,
        data=paginated,
        status_code=status.HTTP_200_OK,
    )
