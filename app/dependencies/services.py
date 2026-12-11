from __future__ import annotations

from fastapi import Depends

from app.configurations.database import get_db
from app.configurations.settings import get_settings
from app.services.lookup_service import LookupService
from app.services.audit_service import AuditService
from app.services.email_service import EmailService
from app.services.user_service import UserService
from app.services.customer_service import CustomerService
from app.services.lead_service import LeadService
from app.services.bank_service import BankService
from app.services.call_service import CallService
from app.services.dashboard_service import DashboardService
from app.services.upload_service import UploadService
from app.services.calling_batch_service import CallingBatchService
from app.services.loan_application_service import LoanApplicationService
from app.services.property_project_service import PropertyProjectService
from sqlalchemy.ext.asyncio import AsyncSession


def get_lookup_service(db: AsyncSession = Depends(get_db)) -> LookupService:
    return LookupService(db)


def get_audit_service(db: AsyncSession = Depends(get_db)) -> AuditService:
    return AuditService(db)


def get_email_service() -> EmailService:
    return EmailService()


def get_user_service(db: AsyncSession = Depends(get_db)) -> UserService:
    return UserService(db)


def get_customer_service(db: AsyncSession = Depends(get_db)) -> CustomerService:
    return CustomerService(db)


def get_lead_service(db: AsyncSession = Depends(get_db)) -> LeadService:
    return LeadService(db)


def get_bank_service(db: AsyncSession = Depends(get_db)) -> BankService:
    return BankService(db)


def get_call_service(db: AsyncSession = Depends(get_db)) -> CallService:
    return CallService(db)


def get_dashboard_service(db: AsyncSession = Depends(get_db)) -> DashboardService:
    return DashboardService(db)


def get_upload_service(db: AsyncSession = Depends(get_db)) -> UploadService:
    return UploadService(db, get_settings())


def get_calling_batch_service(db: AsyncSession = Depends(get_db)) -> CallingBatchService:
    return CallingBatchService(db)


def get_loan_application_service(db: AsyncSession = Depends(get_db)) -> LoanApplicationService:
    return LoanApplicationService(db)


def get_property_project_service(db: AsyncSession = Depends(get_db)) -> PropertyProjectService:
    return PropertyProjectService(db)
