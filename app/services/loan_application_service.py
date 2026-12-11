"""Loan application management: create, update, delete, get, list.

Hand-written service (no ``BaseCrudService``) mirroring the bank / calling-batch
service pattern: module-level reusable duplicate / existence checks, a service
class with ``_clean``, ``_get_active_*``, ``_audit``, ``_to_response`` and
create / update / delete / get / list methods.
"""

from __future__ import annotations

import re
import mimetypes
from io import BytesIO
from PIL import Image
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Optional
from uuid import uuid4

from fastapi import UploadFile
from sqlalchemy import func, inspect as sa_inspect, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.configurations.settings import get_settings
from app.dbmodels.customer_details import CustomerDetail
from app.dbmodels.leads import Lead
from app.dbmodels.loan_applications import LoanApplication
from app.dbmodels.loan_documents import LoanDocument
from app.dbmodels.users import User
from app.dbmodels.user_leads import UserLead
from app.schemas.loan_application import (
    CreateLoanApplicationRequest,
    CreateMultipleLoanApplicationsRequest,
    DeleteLoanApplicationRequest,
    DeleteLoanDocumentRequest,
    GetLoanApplicationByIdRequest,
    ListLoanApplicationsRequest,
    LoanDocumentResponse,
    LoanApplicationResponse,
    UpdateLoanApplicationRequest,
    CustomerDetailResponse,
)
from app.utils.audit_logger import create_audit_log
from app.utils.constants import (
    LoanApplicationConstants,
    LoanDocumentConstants,
    LookupConstants,
)
from app.utils.crud import resolve_lookup_id, resolve_lookup_id_by_id
from app.utils.duplicates import duplicate_exists
from app.utils.file_utils import extract_file_name
from app.utils.logger import get_logger
from app.utils.messages import LoanApplicationMessages, LoanDocumentMessages
from app.utils.pagination import PaginatedResult
from app.utils.document_encryption import decrypt_document_bytes, encrypt_document_bytes

logger = get_logger(__name__)

LOAN_STATUS_LOOKUP_TYPE = LoanApplicationConstants.LOAN_STATUS_LOOKUP_TYPE
LOAN_STATUS_DRAFT_CODE = LoanApplicationConstants.LOAN_STATUS_DRAFT_CODE
LEAD_STATUS_LOOKUP_TYPE = LookupConstants.LEAD_STATUS
LEAD_STATUS_NEW_CODE = LookupConstants.LEAD_STATUS_NEW
LOAN_TYPE_LOOKUP_TYPE = LoanApplicationConstants.LOAN_TYPE_LOOKUP_TYPE
DOCUMENT_TYPE_LOOKUP_TYPE = LoanDocumentConstants.DOCUMENT_TYPE_LOOKUP_TYPE
DOCUMENT_STATUS_LOOKUP_TYPE = LoanDocumentConstants.DOCUMENT_STATUS_LOOKUP_TYPE

_LOAN_APP_RELATIONSHIP_OPTIONS = (
    selectinload(LoanApplication.status),
    selectinload(LoanApplication.loan_type),
    selectinload(LoanApplication.customer),
    selectinload(LoanApplication.agent),
)

_LOAN_DOC_RELATIONSHIP_OPTIONS = (
    selectinload(LoanDocument.document_type),
    selectinload(LoanDocument.status),
    selectinload(LoanDocument.uploaded_by_user),
)


# ---------------------------------------------------------------------------
# Module-level duplicate / existence checks (reusable)
# ---------------------------------------------------------------------------
async def is_application_number_duplicate(
    db: AsyncSession,
    application_number: str,
    *,
    exclude_loan_application_id: Optional[int] = None,
) -> bool:
    """Return ``True`` when an active loan application already uses this number.

    Soft-deleted rows are ignored, so a recycled number becomes reusable after
    a soft delete. Pass ``exclude_loan_application_id`` when checking during an
    update so the row being edited does not report itself as a duplicate.
    """
    return await duplicate_exists(
        db,
        LoanApplication.application_number,
        application_number,
        deleted_at_column=LoanApplication.deleted_at,
        exclude_column=LoanApplication.loan_application_id,
        exclude_value=exclude_loan_application_id,
    )


async def has_lead_application_for_loan_type(
    db: AsyncSession,
    lead_id: int,
    loan_type_id: int,
    *,
    exclude_loan_application_id: Optional[int] = None,
) -> bool:
    """Return ``True`` when an active application already exists for this lead+loan_type.

    Enforces the "one application per distinct selected loan type" rule: a lead
    cannot have two active applications for the same loan type, but different
    loan types are allowed.
    """
    conditions: list[Any] = [
        LoanApplication.lead_id == int(lead_id),
        LoanApplication.loan_type_id == int(loan_type_id),
        LoanApplication.deleted_at.is_(None),
    ]
    if exclude_loan_application_id is not None:
        conditions.append(
            LoanApplication.loan_application_id != int(exclude_loan_application_id)
        )
    result = await db.execute(select(1).where(*conditions).limit(1))
    return result.scalar_one_or_none() is not None


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------
class LoanApplicationService:
    """Business rules for the loan-application endpoints."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _clean(value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = str(value).strip()
        return cleaned or None

    async def _get_active_application(self, loan_application_id: int) -> LoanApplication:
        """Fetch a loan application that is not soft deleted."""
        result = await self.db.execute(
            select(LoanApplication)
            .where(
                LoanApplication.loan_application_id == int(loan_application_id),
                LoanApplication.deleted_at.is_(None),
            )
            .options(*_LOAN_APP_RELATIONSHIP_OPTIONS)
        )
        application = result.scalars().unique().first()
        if application is None:
            raise ValueError(LoanApplicationMessages.LOAN_APP_NOT_FOUND)
        return application

    async def _fetch_with_relations(self, loan_application_id: int) -> Optional[LoanApplication]:
        """Reload a single application together with all response relationships."""
        result = await self.db.execute(
            select(LoanApplication)
            .where(
                LoanApplication.loan_application_id == int(loan_application_id),
            )
            .options(*_LOAN_APP_RELATIONSHIP_OPTIONS)
        )
        return result.scalars().unique().first()

    async def _user_can_access_application(
        self, loan_application_id: int, actor_user_id: int, is_admin: bool
    ) -> bool:
        statement = (
            select(LoanApplication.loan_application_id)
            .outerjoin(Lead, Lead.lead_id == LoanApplication.lead_id)
            .where(
                LoanApplication.loan_application_id == int(loan_application_id),
                LoanApplication.deleted_at.is_(None),
            )
        )
        if not is_admin:
            statement = statement.where(
                or_(
                    LoanApplication.agent_user_id == int(actor_user_id),
                    Lead.assigned_agent_id == int(actor_user_id),
                    LoanApplication.lead_id.in_(
                        select(UserLead.lead_id).where(
                            UserLead.user_id == int(actor_user_id)
                        )
                    ),
                )
            )
        result = await self.db.execute(statement)
        return result.scalar_one_or_none() is not None

    async def _require_document_access(
        self,
        document: LoanDocument,
        actor_user_id: Optional[int],
        is_admin: bool,
    ) -> None:
        if not is_admin and (
            actor_user_id is None
            or not await self._user_can_access_application(
                document.loan_application_id, actor_user_id, is_admin=False
            )
        ):
            raise ValueError(LoanDocumentMessages.LOAN_DOC_NOT_FOUND)

    @staticmethod
    def _is_loaded(record: Any, attribute: str) -> bool:
        """True when an ORM relationship is already loaded (no lazy IO needed)."""
        try:
            return attribute not in sa_inspect(record).unloaded
        except Exception:
            return False

    @staticmethod
    def _loaded_attr(record: Any, relationship_name: str, attribute: str) -> Optional[str]:
        """Read ``relationship.attribute`` only when the relationship is loaded."""
        if not LoanApplicationService._is_loaded(record, relationship_name):
            return None
        rel = getattr(record, relationship_name, None)
        return getattr(rel, attribute, None) if rel is not None else None

    async def _resolve_lookup_code(
        self, db: AsyncSession, lookup_type: str, lookup_id: int
    ) -> Optional[str]:
        """Resolve a lookup id to its code."""
        from app.utils.crud import resolve_lookup_id_by_id
        lookup_id_resolved = await resolve_lookup_id_by_id(db, lookup_type, int(lookup_id))
        if lookup_id_resolved is None:
            return None
        from app.dbmodels.lookup_values import LookupValue
        result = await db.execute(
            select(LookupValue).where(LookupValue.lookup_id == lookup_id_resolved)
        )
        lookup = result.scalars().first()
        return lookup.code if lookup else None

    @staticmethod
    def _customer_name(record: LoanApplication) -> Optional[str]:
        """Build ``"first middle last"`` from the loaded customer, when available."""
        if not LoanApplicationService._is_loaded(record, "customer"):
            return None
        customer = getattr(record, "customer", None)
        if customer is None:
            return None
        parts = [
            str(part).strip()
            for part in (
                getattr(customer, "first_name", None),
                getattr(customer, "middle_name", None),
                getattr(customer, "last_name", None),
            )
            if part and str(part).strip()
        ]
        return " ".join(parts) or None

    def _to_response(self, application: LoanApplication) -> LoanApplicationResponse:
        """Map a LoanApplication model to the response schema with enriched fields."""
        response = LoanApplicationResponse.model_validate(application)
        response.status_code = self._loaded_attr(application, "status", "lookup_name")
        response.loan_type_code = self._loaded_attr(application, "loan_type", "code")
        response.customer_name = self._customer_name(application)
        response.agent_name = self._loaded_attr(application, "agent", "user_name")
        # Include full customer details if loaded
        customer = getattr(application, "customer", None)
        if customer is not None:
            response.customer = CustomerDetailResponse.model_validate(customer)
        return response

    async def _audit(
        self,
        action: str,
        target_id: Optional[int],
        actor_user_id: Optional[int],
        details: str,
    ) -> None:
        """Record an audit row in this session, so it commits with the write."""
        await create_audit_log(
            self.db,
            action=action,
            actor_user_id=actor_user_id,
            target_type=LoanApplicationConstants.AUDIT_TARGET_TYPE,
            target_id=target_id,
            details=details,
        )

    @staticmethod
    def _normalize_amount(value: Any) -> Decimal:
        """Coerce ``requested_amount`` to a 2-dp ``Decimal`` above zero."""
        try:
            amount = Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ValueError("requested_amount must be a valid number") from exc
        if not amount.is_finite() or amount <= 0:
            raise ValueError(LoanApplicationMessages.AMOUNT_INVALID)
        return amount.quantize(Decimal("0.01"))

    async def _resolve_application_number(
        self, value: Optional[str], *, exclude_id: Optional[int] = None
    ) -> str:
        """Validate a supplied ``application_number`` or generate one from the id sequence.

        The number is derived from the next value of the table's primary key
        sequence, so it stays stable, sortable and collision free.
        """
        if value is not None and str(value).strip():
            application_number = str(value).strip()
        else:
            result = await self.db.execute(
                select(func.nextval("loan_applications_loan_application_id_seq"))
            )
            next_id = result.scalar_one()
            if next_id is None:
                raise ValueError(LoanApplicationMessages.APP_NUMBER_GENERATION_FAILED)
            application_number = (
                f"{LoanApplicationConstants.APP_NUMBER_PREFIX}-"
                f"{int(next_id):0{LoanApplicationConstants.APP_NUMBER_PADDING}d}"
            )

        if await is_application_number_duplicate(
            self.db, application_number, exclude_loan_application_id=exclude_id
        ):
            raise ValueError(
                LoanApplicationMessages.LOAN_APP_NUMBER_EXISTS.format(
                    application_number=application_number
                )
            )
        return application_number

    async def _validate_references(
        self,
        *,
        lead_id: Optional[int],
        customer_id: Optional[str],
        agent_user_id: Optional[int],
        status_id: Optional[int],
    ) -> None:
        """Fail with a clear message when a referenced row is missing or inactive."""
        if lead_id is not None:
            # Serialize creates for this lead until the duplicate check and insert commit.
            result = await self.db.execute(
                select(Lead.lead_id).where(
                    Lead.lead_id == int(lead_id),
                    Lead.deleted_at.is_(None),
                ).with_for_update()
            )
            if result.scalar_one_or_none() is None:
                raise ValueError(
                    LoanApplicationMessages.LEAD_NOT_FOUND.format(lead_id=int(lead_id))
                )

        # customer_id is optional - only validate if provided
        if customer_id is not None:
            normalized_customer_id = str(customer_id).strip()
            if normalized_customer_id:
                result = await self.db.execute(
                    select(func.count()).where(
                        CustomerDetail.customer_id == normalized_customer_id,
                        CustomerDetail.deleted_at.is_(None),
                    )
                )
                if (result.scalar() or 0) == 0:
                    raise ValueError(
                        LoanApplicationMessages.CUSTOMER_NOT_FOUND.format(
                            customer_id=normalized_customer_id
                        )
                    )

        if agent_user_id is not None:
            result = await self.db.execute(
                select(func.count()).where(
                    User.user_id == int(agent_user_id),
                    User.is_active.is_(True),
                )
            )
            if (result.scalar() or 0) == 0:
                raise ValueError(
                    LoanApplicationMessages.AGENT_NOT_FOUND.format(
                        agent_user_id=int(agent_user_id)
                    )
                )

        if status_id is not None:
            await resolve_lookup_id_by_id(
                self.db, LOAN_STATUS_LOOKUP_TYPE, int(status_id)
            )

    async def _transition_lead_to_application_created(
        self, lead_id: int, actor_user_id: Optional[int]
    ) -> None:
        """Transition the lead's status to ``APPLICATION_CREATED`` after a create."""
        status_id = await resolve_lookup_id(
            self.db,
            LookupConstants.LEAD_STATUS,
            LoanApplicationConstants.LEAD_STATUS_APPLICATION_CREATED,
        )
        await self.db.execute(
            update(Lead)
            .where(Lead.lead_id == int(lead_id))
            .values(status_id=status_id, updated_by=actor_user_id)
        )

    # ------------------------------------------------------------------
    # Loan document helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _sanitize_folder_name(value: Optional[str]) -> str:
        """Make a string safe for use as a folder name component."""
        if not value:
            return "unknown"
        return re.sub(r"[^a-z0-9]+", "_", str(value).strip().lower()).strip("_") or "unknown"

    def _build_document_folder(
        self, application: LoanApplication, document_type_code: Optional[str] = None
    ) -> Path:
        """Build the on-disk folder for a loan application's documents.

        Layout: ``<storage_dir>/documents/<CUSTOMERID_FIRSTNAME (Caps)>/
        <LoanType>/<DocumentType>/`` — the user requested that the folder
        carry both the customer id and first name in uppercase, with the
        loan type name and document type as subfolders.
        """
        settings = get_settings()
        customer_id = str(application.customer_id).strip().upper()
        first_name = ""
        if self._is_loaded(application, "customer") and application.customer:
            first_name = self._clean(application.customer.first_name) or ""
        first_name_upper = first_name.upper()

        loan_type_name = ""
        if self._is_loaded(application, "loan_type") and application.loan_type:
            loan_type_name = self._clean(application.loan_type.lookup_name) or "UNKNOWN"
        loan_type_name = loan_type_name.upper()

        doc_type = (document_type_code or "UNKNOWN").upper()

        folder = (
            Path(str(settings.storage_dir))
            / LoanDocumentConstants.DOCUMENT_STORAGE_SUBDIR
            / f"{customer_id}_{first_name_upper}"
            / loan_type_name
            / doc_type
        )
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    async def _fetch_document_with_relations(
        self, document_id: int
    ) -> Optional[LoanDocument]:
        """Reload a single LoanDocument with its lookup relationships."""
        result = await self.db.execute(
            select(LoanDocument)
            .where(LoanDocument.document_id == int(document_id))
            .options(*_LOAN_DOC_RELATIONSHIP_OPTIONS)
        )
        return result.scalars().unique().first()

    async def get_document_content(
        self,
        loan_application_id: int,
        document_id: int,
        *,
        actor_user_id: int,
        is_admin: bool,
    ) -> Optional[tuple[bytes, str, str]]:
        """Return decrypted document bytes only after checking application access."""
        if not await self._user_can_access_application(
            loan_application_id, actor_user_id, is_admin
        ):
            return None

        result = await self.db.execute(
            select(LoanDocument).where(
                LoanDocument.document_id == int(document_id),
                LoanDocument.loan_application_id == int(loan_application_id),
            )
        )
        document = result.scalars().first()
        if document is None:
            return None

        settings = get_settings()
        storage_root = Path(settings.storage_dir).resolve()
        document_root = (storage_root / LoanDocumentConstants.DOCUMENT_STORAGE_SUBDIR).resolve()
        file_path = Path(document.file_url).resolve()
        try:
            file_path.relative_to(document_root)
        except ValueError:
            logger.error(
                "Loan document path is outside private document storage document_id=%s",
                document.document_id,
            )
            raise RuntimeError("Loan document storage path is invalid")

        encrypted = file_path.read_bytes()
        content = decrypt_document_bytes(encrypted, document.file_name, settings)
        media_type = mimetypes.guess_type(document.file_name)[0] or "application/octet-stream"
        await self._audit(
            LoanDocumentConstants.AUDIT_ACTION_CONTENT_READ,
            loan_application_id,
            actor_user_id,
            f"Loan document content accessed document_id={document_id}",
        )
        return content, document.file_name, media_type

    async def _find_existing_document(
        self, loan_application_id: int, document_type_id: Optional[int]
    ) -> Optional[LoanDocument]:
        """Find the live document for this application + document type.

        The business rule is "one row per (loan application, document type)":
        re-uploading a document for the same application and document type must
        update the existing row instead of inserting a duplicate. ``LoanDocument``
        has no soft-delete column, so every row that reaches this point is live.
        """
        conditions: list[Any] = [
            LoanDocument.loan_application_id == int(loan_application_id),
        ]
        if document_type_id is not None:
            conditions.append(LoanDocument.document_type_id == int(document_type_id))
        else:
            conditions.append(LoanDocument.document_type_id.is_(None))
        result = await self.db.execute(
            select(LoanDocument)
            .where(*conditions)
            .options(*_LOAN_DOC_RELATIONSHIP_OPTIONS)
        )
        return result.scalars().unique().first()

    def _to_document_response(self, document: LoanDocument) -> LoanDocumentResponse:
        """Map a LoanDocument model to the response schema with enriched fields."""
        response = LoanDocumentResponse.model_validate(document)
        response.content_url = (
            f"/api/v1/loan-applications/{document.loan_application_id}"
            f"/documents/{document.document_id}/content"
        )
        response.file_url = response.content_url
        response.document_type_code = self._loaded_attr(
            document, "document_type", "code"
        )
        response.status_code = self._loaded_attr(document, "status", "code")
        response.uploaded_by_user_name = self._loaded_attr(
            document, "uploaded_by_user", "user_name"
        )
        return response

    async def save_loan_documents(
        self,
        loan_application_id: int,
        *,
        files: Optional[list[UploadFile]] = None,
        document_type_id: Optional[int] = None,
        notes: Optional[str] = None,
        actor_user_id: Optional[int] = None,
        is_admin: bool = True,
    ) -> list[LoanDocumentResponse]:
        """Save (or update) documents for a loan application.

        Creates a folder under
        ``<storage_dir>/documents/<customer_id>_<first_name>/<loan_type_name>/``,
        writes each file to disk (with a deterministic name based on document
        type, customer id and first name), and upserts a ``loan_documents``
        row per file.

        One row per (loan application, document type): if a document already
        exists for this application + document type, the new encrypted file is
        written before the previous file is removed. Re-uploading the same
        logical document is idempotent — no duplicate rows are created. This lets
        ``update-loan-application`` and ``upload-loan-documents`` be called
        repeatedly for the same logical document without accumulating rows or
        orphaned files.

        No field is mandatory: when ``files`` is empty / ``None`` an empty
        list is returned without touching the database or filesystem.
        ``document_type_id`` defaults to ``None`` (no type); ``status_id``
        defaults to the ``DOCUMENT_STATUS`` ``PENDING`` lookup.
        """
        if not files:
            logger.info(
                "save_loan_documents called with no files loan_application_id=%s",
                loan_application_id,
            )
            return []

        logger.info(
            "Saving loan documents loan_application_id=%s count=%s document_type_id=%s actor_user_id=%s",
            loan_application_id,
            len(files),
            document_type_id,
            actor_user_id,
        )

        # Load the application + customer + loan_type so we can build the folder
        application = await self._fetch_with_relations(loan_application_id)
        if application is None or application.deleted_at is not None:
            raise ValueError(LoanDocumentMessages.LOAN_APP_NOT_FOUND)
        if not is_admin and (
            actor_user_id is None
            or not await self._user_can_access_application(
                loan_application_id, actor_user_id, is_admin=False
            )
        ):
            raise ValueError(LoanDocumentMessages.LOAN_APP_NOT_FOUND)

        # Resolve the default PENDING status for every document
        pending_status_id = await resolve_lookup_id(
            self.db,
            DOCUMENT_STATUS_LOOKUP_TYPE,
            LoanDocumentConstants.DOCUMENT_STATUS_PENDING_CODE,
        )

        # Validate document_type_id when supplied
        doc_type_id: Optional[int] = None
        doc_type_code: Optional[str] = None
        if document_type_id is not None:
            doc_type_id = await resolve_lookup_id_by_id(
                self.db, DOCUMENT_TYPE_LOOKUP_TYPE, int(document_type_id)
            )
            if doc_type_id is not None:
                # Resolve the document type code for folder/file naming
                doc_type_code = await self._resolve_lookup_code(
                    self.db, DOCUMENT_TYPE_LOOKUP_TYPE, int(document_type_id)
                )

        cleaned_notes = self._clean(notes)
        folder = self._build_document_folder(application, doc_type_code)

        upserted_docs: list[LoanDocument] = []
        for upload in files:
            if not upload.filename:
                await upload.close()
                continue

            # Build the new file name: {DocumentType}_{CUSTOMERID}_{FIRSTNAME (Caps)}
            customer_id_upper = str(application.customer_id).strip().upper()
            first_name_upper = ""
            if self._is_loaded(application, "customer") and application.customer:
                first_name_upper = (self._clean(application.customer.first_name) or "").upper()
            doc_type_prefix = (doc_type_code or "UNKNOWN").upper()
            new_file_name = f"{doc_type_prefix}_{customer_id_upper}_{first_name_upper}"

            original_name = extract_file_name(upload.filename) or "document"
            # Keep the original extension
            ext = Path(original_name).suffix.lower()
            # Convert image files to .webp
            image_extensions = {
                ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".tiff", ".tif", ".webp"
            }
            is_image = ext in image_extensions
            if is_image:
                ext = ".webp"
            # For OTHERS type, add a unique suffix to avoid overwriting
            is_others = doc_type_code and doc_type_code.upper() == "OTHERS"
            if is_others:
                unique_suffix = f"_{uuid4().hex[:8]}"
                file_name = f"{new_file_name}{unique_suffix}{ext}"
            else:
                file_name = f"{new_file_name}{ext}"
            file_path = folder / file_name
            file_url = str(file_path)

            # One row per (loan application, document type). Re-uploading the
            # same logical document updates that row without accumulating duplicates.
            existing = await self._find_existing_document(
                int(loan_application_id), doc_type_id
            )
            old_file_url = existing.file_url if existing is not None else None

            # For 'OTHERS' document type, always create new rows (no upsert)
            is_others = doc_type_code and doc_type_code.upper() == "OTHERS"

            max_size = get_settings().loan_document_max_file_size_mb * 1024 * 1024
            content = await upload.read(max_size + 1)
            if len(content) > max_size:
                await upload.close()
                raise ValueError(
                    "Uploaded loan document exceeds the configured size limit"
                )

            try:
                if is_image:
                    img = Image.open(BytesIO(content))
                    img.load()
                    # Convert to RGB if necessary (for PNG with transparency)
                    if img.mode in ("RGBA", "P", "LA"):
                        img = img.convert("RGB")
                    # Save to bytes first as webp
                    buf = BytesIO()
                    img.save(buf, "WEBP", quality=85)
                    content = buf.getvalue()

                encrypted_bytes = encrypt_document_bytes(content)
                file_path.write_bytes(encrypted_bytes)
            except RuntimeError as exc:
                raise RuntimeError(
                    "Loan document encryption is not configured on the server"
                ) from exc
            except (OSError, ValueError, Image.DecompressionBombError) as exc:
                raise ValueError("Failed to process uploaded loan document") from exc
            finally:
                await upload.close()

            if old_file_url and not is_others:
                old_path = Path(old_file_url)
                if old_path.exists() and old_path.resolve() != file_path.resolve():
                    try:
                        old_path.unlink()
                    except OSError as exc:
                        logger.warning(
                            "Failed to remove previous document file "
                            "loan_application_id=%s error_type=%s",
                            loan_application_id,
                            type(exc).__name__,
                        )

            if existing is not None and not is_others:
                existing.document_type_id = doc_type_id
                existing.file_name = file_name
                existing.file_url = file_url
                existing.status_id = pending_status_id
                existing.uploaded_by = actor_user_id
                existing.uploaded_at = datetime.now(UTC)
                existing.notes = cleaned_notes
                await self.db.flush()
                await self.db.refresh(existing)
                upserted_docs.append(existing)
            else:
                document = LoanDocument(
                    loan_application_id=int(loan_application_id),
                    document_type_id=doc_type_id,
                    file_name=file_name,
                    file_url=file_url,
                    status_id=pending_status_id,
                    uploaded_by=actor_user_id,
                    notes=cleaned_notes,
                )
                self.db.add(document)
                await self.db.flush()
                await self.db.refresh(document)
                upserted_docs.append(document)

        await self._audit(
            LoanDocumentConstants.AUDIT_ACTION_UPLOAD,
            loan_application_id,
            actor_user_id,
            f"Uploaded {len(upserted_docs)} document(s) for loan application {loan_application_id}",
        )

        logger.info(
            "Loan documents saved loan_application_id=%s count=%d",
            loan_application_id,
            len(upserted_docs),
        )

        # Reload created documents with lookup relationships for the response
        if upserted_docs:
            doc_ids = [d.document_id for d in upserted_docs]
            result = await self.db.execute(
                select(LoanDocument)
                .where(LoanDocument.document_id.in_(doc_ids))
                .options(*_LOAN_DOC_RELATIONSHIP_OPTIONS)
            )
            reloaded = {d.document_id: d for d in result.scalars().unique().all()}
            response_docs: list[LoanDocumentResponse] = []
            for d in upserted_docs:
                doc = reloaded.get(d.document_id)
                if doc is not None:
                    response_docs.append(self._to_document_response(doc))
            return response_docs
        return []

    # ------------------------------------------------------------------
    # Get documents for an application (separate helper)
    # ------------------------------------------------------------------
    async def get_loan_documents_for_application(
        self, loan_application_id: int
    ) -> list[LoanDocumentResponse]:
        """Return all documents attached to a loan application.

        Kept as a separate helper (not folded into ``get_loan_application_by_id``)
        so callers can fetch documents on their own, and so the application
        fetch stays cheap when documents are not needed. Each row is reloaded
        with its lookup relationships (document_type / status) before mapping
        to the response schema.
        """
        logger.info(
            "Fetching loan documents loan_application_id=%s",
            loan_application_id,
        )
        result = await self.db.execute(
            select(LoanDocument)
            .where(
                LoanDocument.loan_application_id == int(loan_application_id),
            )
            .options(*_LOAN_DOC_RELATIONSHIP_OPTIONS)
            .order_by(LoanDocument.document_id.asc())
        )
        documents = result.scalars().unique().all()
        logger.info(
            "Loan documents fetched loan_application_id=%s count=%d",
            loan_application_id,
            len(documents),
        )
        return [self._to_document_response(document) for document in documents]

    # ------------------------------------------------------------------
    # Delete document
    # ------------------------------------------------------------------
    async def delete_loan_document(
        self,
        payload: DeleteLoanDocumentRequest,
        *,
        actor_user_id: Optional[int] = None,
        is_admin: bool = False,
    ) -> dict:
        """Delete a loan document and remove its file from disk.

        ``document_id`` is the only required input: it is the primary key of
        ``loan_documents`` and already carries its own ``loan_application_id``
        and ``document_type_id``, so the other two are redundant.

        ``loan_documents`` has no soft-delete column, so the row is hard-deleted
        and the persisted file is removed from the storage folder. A missing
        file must not abort the delete, but an unexpected error is surfaced so
        callers know storage and the database are out of sync.
        """
        document = await self._fetch_document_with_relations(int(payload.document_id))
        if document is None:
            raise ValueError(LoanDocumentMessages.LOAN_DOC_NOT_FOUND)
        await self._require_document_access(document, actor_user_id, is_admin)

        loan_application_id = document.loan_application_id
        file_url = document.file_url
        document_id = document.document_id

        await self.db.delete(document)
        await self.db.flush()

        # Remove the file from disk. Best-effort: a missing file must not abort
        # the delete, but an unexpected error is surfaced so callers know the
        # storage and the database are out of sync.
        if file_url:
            try:
                path = Path(file_url)
                if path.exists():
                    path.unlink()
            except OSError as exc:
                logger.warning(
                    "Failed to remove document file document_id=%s",
                    document_id,
                )

        await self._audit(
            LoanDocumentConstants.AUDIT_ACTION_DELETE,
            loan_application_id,
            actor_user_id,
            f"Loan document {document_id} deleted for loan application "
            f"{loan_application_id}",
        )

        logger.info(
            "Loan document deleted document_id=%s loan_application_id=%s",
            document_id,
            loan_application_id,
        )
        return {
            "document_id": document_id,
            "loan_application_id": loan_application_id,
        }

    async def approve_loan_document(
        self,
        document_id: int,
        actor_user_id: Optional[int] = None,
        is_admin: bool = False,
    ) -> LoanDocumentResponse:
        document = await self._fetch_document_with_relations(int(document_id))
        if document is None:
            raise ValueError(LoanDocumentMessages.LOAN_DOC_NOT_FOUND)
        await self._require_document_access(document, actor_user_id, is_admin)
        verified_status_id = await resolve_lookup_id(self.db, DOCUMENT_STATUS_LOOKUP_TYPE, "VERIFIED")
        document.status_id = verified_status_id
        await self.db.flush()
        await self.db.refresh(document)
        doc = await self._fetch_document_with_relations(int(document_id))
        if doc is None:
            raise ValueError(LoanDocumentMessages.LOAN_DOC_NOT_FOUND)
        return self._to_document_response(doc)

    async def reject_loan_document(
        self,
        document_id: int,
        reject_notes: Optional[str] = None,
        actor_user_id: Optional[int] = None,
        is_admin: bool = False,
    ) -> LoanDocumentResponse:
        document = await self._fetch_document_with_relations(int(document_id))
        if document is None:
            raise ValueError(LoanDocumentMessages.LOAN_DOC_NOT_FOUND)
        await self._require_document_access(document, actor_user_id, is_admin)
        rejected_status_id = await resolve_lookup_id(self.db, DOCUMENT_STATUS_LOOKUP_TYPE, "REJECTED")
        document.status_id = rejected_status_id
        if reject_notes is not None and str(reject_notes).strip():
            document.notes = str(reject_notes).strip()
        await self.db.flush()
        await self.db.refresh(document)
        doc = await self._fetch_document_with_relations(int(document_id))
        if doc is None:
            raise ValueError(LoanDocumentMessages.LOAN_DOC_NOT_FOUND)
        return self._to_document_response(doc)

    # ------------------------------------------------------------------
    # Create
    # ------------------------------------------------------------------
    async def create_loan_application(
        self,
        payload: CreateLoanApplicationRequest,
        *,
        actor_user_id: Optional[int] = None,
    ) -> LoanApplicationResponse:
        """Create a Home Loan application.

        - Status defaults to ``NEW`` from the ``LEAD_STATUS`` lookup.
        - ``agent_user_id`` defaults to the authenticated user.
        - ``application_number`` is generated when omitted.
        - Only one active Home Loan application is allowed per lead.
        - After creation the lead's status transitions to ``APPLICATION_CREATED`` (if lead_id provided).
        """
        logger.info(
            "Creating loan application lead_id=%s customer_id=%s loan_type_id=%s actor_user_id=%s",
            payload.lead_id,
            payload.customer_id,
            payload.loan_type_id,
            actor_user_id,
        )

        loan_type_id = await resolve_lookup_id(
            self.db, LOAN_TYPE_LOOKUP_TYPE, LoanApplicationConstants.LOAN_TYPE_HOME_CODE
        )
        if payload.loan_type_id is not None and payload.loan_type_id != loan_type_id:
            raise ValueError(LoanApplicationMessages.HOME_LOAN_ONLY)

        agent_user_id = payload.agent_user_id or actor_user_id
        await self._validate_references(
            lead_id=payload.lead_id,
            customer_id=payload.customer_id,
            agent_user_id=agent_user_id,
            status_id=payload.status_id,
        )

        if payload.lead_id is not None and await has_lead_application_for_loan_type(
            self.db, payload.lead_id, loan_type_id
        ):
            raise ValueError(
                LoanApplicationMessages.LOAN_APP_DUPLICATE_LOAN_TYPE.format(
                    lead_id=payload.lead_id, loan_type_id=loan_type_id
                )
            )

        # Resolve status: NEW from LEAD_STATUS (always)
        status_id = await resolve_lookup_id(
            self.db, LEAD_STATUS_LOOKUP_TYPE, LEAD_STATUS_NEW_CODE
        )

        application_number = await self._resolve_application_number(payload.application_number)
        requested_amount = self._normalize_amount(payload.requested_amount) if payload.requested_amount is not None else None
        notes = self._clean(payload.notes)

        application = LoanApplication(
            application_number=application_number,
            lead_id=int(payload.lead_id) if payload.lead_id is not None else None,
            customer_id=str(payload.customer_id).strip() if payload.customer_id is not None else None,
            agent_user_id=int(agent_user_id) if agent_user_id else None,
            loan_type_id=loan_type_id,
            requested_amount=requested_amount,
            status_id=status_id,
            notes=notes,
            created_by=actor_user_id,
        )
        self.db.add(application)
        await self.db.flush()
        await self.db.refresh(application)

        # Transition the lead to APPLICATION_CREATED (only if lead_id provided)
        if payload.lead_id is not None:
            await self._transition_lead_to_application_created(
                payload.lead_id, actor_user_id
            )

        await self._audit(
            LoanApplicationConstants.AUDIT_ACTION_CREATE,
            application.loan_application_id,
            actor_user_id,
            f"Loan application {application.loan_application_id} created, "
            f"application_number={application_number}",
        )

        # Reload with relationships for the enriched response
        application = await self._fetch_with_relations(application.loan_application_id)
        if application is None:
            raise ValueError(LoanApplicationMessages.LOAN_APP_NOT_FOUND)
        logger.info(
            "Loan application created loan_application_id=%s application_number=%s",
            application.loan_application_id,
            application_number,
        )
        return self._to_response(application)

    # ------------------------------------------------------------------
    # Create Multiple
    # ------------------------------------------------------------------
    async def create_multiple_loan_applications(
        self,
        payload: CreateMultipleLoanApplicationsRequest,
        *,
        actor_user_id: Optional[int] = None,
    ) -> list[LoanApplicationResponse]:
        """Create one Home Loan while preserving the legacy bulk response."""
        application = await self.create_loan_application(
            CreateLoanApplicationRequest(
                lead_id=payload.lead_id,
                customer_id=payload.customer_id,
                agent_user_id=payload.agent_user_id,
                loan_type_id=payload.loan_type_ids[0] if payload.loan_type_ids else None,
                status_id=None,
            ),
            actor_user_id=actor_user_id,
        )
        return [application]

    # ------------------------------------------------------------------
    # Update
    # ------------------------------------------------------------------
    async def update_loan_application(
        self,
        payload: UpdateLoanApplicationRequest,
        *,
        actor_user_id: Optional[int] = None,
        files: Optional[list[UploadFile]] = None,
        document_type_id: Optional[int] = None,
        document_notes: Optional[str] = None,
    ) -> LoanApplicationResponse:
        """Update a loan application. Only supplied, non-null fields change.

        ``lead_id`` and ``customer_id`` are immutable - resending a different
        value is rejected. ``lead_id`` / ``customer_id`` / ``loan_type_id`` /
        ``status_id`` foreign keys are re-validated when changed.

        When ``files`` are supplied they are persisted *after* all field
        updates are flushed but *before* the audit log and commit, keeping the
        whole operation — field changes + document uploads — inside one
        transaction. No document field is mandatory; an empty / ``None``
        ``files`` list is simply skipped.
        """
        application = await self._get_active_application(payload.loan_application_id)
        supplied = payload.model_fields_set
        changed_fields: list[str] = []

        # Immutable fields: lead_id and customer_id cannot be re-pointed
        for immutable_field in ("lead_id", "customer_id"):
            if immutable_field in supplied:
                new_value = getattr(payload, immutable_field)
                current_value = getattr(application, immutable_field)
                if new_value is not None and new_value != current_value:
                    raise ValueError(
                        LoanApplicationMessages.FIELD_IMMUTABLE.format(field=immutable_field)
                    )

        if "application_number" in supplied and payload.application_number is not None:
            new_number = self._clean(payload.application_number)
            if not new_number:
                raise ValueError(LoanApplicationMessages.LOAN_APP_NOT_FOUND)
            if new_number != application.application_number:
                if await is_application_number_duplicate(
                    self.db,
                    new_number,
                    exclude_loan_application_id=application.loan_application_id,
                ):
                    raise ValueError(
                        LoanApplicationMessages.LOAN_APP_NUMBER_EXISTS.format(
                            application_number=new_number
                        )
                    )
                application.application_number = new_number
                changed_fields.append("application_number")

        if "agent_user_id" in supplied and payload.agent_user_id is not None:
            await self._validate_references(
                lead_id=None,
                customer_id=application.customer_id,
                agent_user_id=payload.agent_user_id,
                status_id=None,
            )
            application.agent_user_id = int(payload.agent_user_id)
            changed_fields.append("agent_user_id")

        if "loan_type_id" in supplied and payload.loan_type_id is not None:
            loan_type_id = await resolve_lookup_id_by_id(
                self.db, LOAN_TYPE_LOOKUP_TYPE, int(payload.loan_type_id)
            )
            if loan_type_id is None:
                raise ValueError(LoanApplicationMessages.LOAN_APP_NOT_FOUND)
            application.loan_type_id = loan_type_id
            changed_fields.append("loan_type_id")

        if "requested_amount" in supplied and payload.requested_amount is not None:
            application.requested_amount = self._normalize_amount(payload.requested_amount)
            changed_fields.append("requested_amount")

        if "status_id" in supplied and payload.status_id is not None:
            status_id = await resolve_lookup_id_by_id(
                self.db, LOAN_STATUS_LOOKUP_TYPE, int(payload.status_id)
            )
            if status_id is None:
                raise ValueError(LoanApplicationMessages.LOAN_APP_NOT_FOUND)
            application.status_id = status_id
            changed_fields.append("status_id")

        if "notes" in supplied and payload.notes is not None:
            application.notes = self._clean(payload.notes)
            changed_fields.append("notes")

        if "document_status_id" in supplied and payload.document_status_id is not None:
            document_status_id = await resolve_lookup_id_by_id(
                self.db, DOCUMENT_STATUS_LOOKUP_TYPE, int(payload.document_status_id)
            )
            if document_status_id is None:
                raise ValueError(LoanApplicationMessages.LOAN_APP_NOT_FOUND)
            # Update status_id in all loan_documents for this application
            await self.db.execute(
                update(LoanDocument)
                .where(LoanDocument.loan_application_id == int(payload.loan_application_id))
                .values(status_id=document_status_id)
            )
            changed_fields.append("document_status_id")

        # Update customer details if any customer_* fields were supplied
        customer_fields_supplied = any(
            field in supplied for field in [
                "customer_first_name", "customer_middle_name", "customer_last_name",
                "customer_date_of_birth", "customer_gender_id", "customer_pan_number",
                "customer_aadhaar_last4", "customer_primary_phone",
                "customer_secondary_phone", "customer_email",
                "customer_primary_address", "customer_secondary_address",
                "customer_occupation"
            ]
        )
        if customer_fields_supplied:
            await self._update_customer_details(application, payload, actor_user_id)
            changed_fields.append("customer_details")

        application.updated_by = actor_user_id
        await self.db.flush()

        # Persist documents (if any) — after all field updates, before audit/commit,
        # within the same transaction.
        if files:
            await self.save_loan_documents(
                int(payload.loan_application_id),
                files=files,
                document_type_id=document_type_id,
                notes=document_notes,
                actor_user_id=actor_user_id,
            )

        changed = ",".join(sorted(changed_fields)) or "none"
        await self._audit(
            LoanApplicationConstants.AUDIT_ACTION_UPDATE,
            application.loan_application_id,
            actor_user_id,
            f"Loan application {application.loan_application_id} updated, changed={changed}",
        )

        application = await self._fetch_with_relations(application.loan_application_id)
        if application is None:
            raise ValueError(LoanApplicationMessages.LOAN_APP_NOT_FOUND)
        logger.info(
            "Loan application updated loan_application_id=%s", application.loan_application_id
        )
        return self._to_response(application)

    # ------------------------------------------------------------------
    # Customer details update helper
    # ------------------------------------------------------------------
    async def _update_customer_details(
        self,
        application: LoanApplication,
        payload: UpdateLoanApplicationRequest,
        actor_user_id: Optional[int],
    ) -> None:
        """Update customer_details fields when supplied in the update payload."""
        customer = await self._get_customer(application.customer_id)
        if customer is None:
            raise ValueError(
                f"Customer not found for customer_id={application.customer_id}"
            )

        supplied = payload.model_fields_set
        customer_changed = False

        if "customer_first_name" in supplied and payload.customer_first_name is not None:
            customer.first_name = payload.customer_first_name.strip()
            customer_changed = True
        if "customer_middle_name" in supplied:
            customer.middle_name = payload.customer_middle_name.strip() if payload.customer_middle_name else None
            customer_changed = True
        if "customer_last_name" in supplied:
            customer.last_name = payload.customer_last_name.strip() if payload.customer_last_name else None
            customer_changed = True
        if "customer_date_of_birth" in supplied:
            customer.date_of_birth = payload.customer_date_of_birth
            customer_changed = True
        if "customer_gender_id" in supplied:
            customer.gender_id = payload.customer_gender_id
            customer_changed = True
        if "customer_pan_number" in supplied:
            customer.pan_number = payload.customer_pan_number.strip() if payload.customer_pan_number else None
            customer_changed = True
        if "customer_aadhaar_last4" in supplied:
            customer.aadhaar_last4 = payload.customer_aadhaar_last4.strip() if payload.customer_aadhaar_last4 else None
            customer_changed = True
        if "customer_primary_phone" in supplied and payload.customer_primary_phone is not None:
            customer.primary_phone = payload.customer_primary_phone.strip()
            customer_changed = True
        if "customer_secondary_phone" in supplied:
            customer.secondary_phone = payload.customer_secondary_phone.strip() if payload.customer_secondary_phone else None
            customer_changed = True
        if "customer_email" in supplied:
            customer.email = payload.customer_email.strip() if payload.customer_email else None
            customer_changed = True
        if "customer_primary_address" in supplied:
            customer.primary_address = payload.customer_primary_address.strip() if payload.customer_primary_address else None
            customer_changed = True
        if "customer_secondary_address" in supplied:
            customer.secondary_address = payload.customer_secondary_address.strip() if payload.customer_secondary_address else None
            customer_changed = True
        if "customer_occupation" in supplied:
            customer.occupation = payload.customer_occupation.strip() if payload.customer_occupation else None
            customer_changed = True

        if customer_changed:
            customer.updated_at = datetime.now(UTC)
            customer.updated_by = actor_user_id
            await self.db.flush()

    async def _get_customer(self, customer_id: Optional[str]) -> Optional[CustomerDetail]:
        """Fetch a customer by customer_id."""
        if customer_id is None:
            return None
        result = await self.db.execute(
            select(CustomerDetail).where(CustomerDetail.customer_id == customer_id)
        )
        return result.scalars().first()

    # ------------------------------------------------------------------
    # Delete (soft)
    # ------------------------------------------------------------------
    async def delete_loan_application(
        self,
        payload: DeleteLoanApplicationRequest,
        *,
        actor_user_id: Optional[int] = None,
    ) -> dict:
        """Soft delete a loan application and remove its documents from storage.

        The application row is soft-deleted (``deleted_at`` / ``deleted_by``
        stamped, so the delete is reversible and audit-friendly). Every
        document row attached to this application is hard-deleted and its file
        is removed from the storage folder, so deleting an application also
        clears its document files.
        """
        application = await self._get_active_application(payload.loan_application_id)

        # Remove document files + rows for this application before soft-deleting
        # the application itself.
        docs_result = await self.db.execute(
            select(LoanDocument).where(
                LoanDocument.loan_application_id == int(payload.loan_application_id)
            )
        )
        documents = docs_result.scalars().unique().all()
        for document in documents:
            file_url = document.file_url
            await self.db.delete(document)
            if file_url:
                try:
                    path = Path(file_url)
                    if path.exists():
                        path.unlink()
                except OSError as exc:
                    logger.warning(
                        "Failed to remove document file document_id=%s path=%s: %s",
                        document.document_id,
                        file_url,
                        exc,
                    )
        await self.db.flush()

        application.deleted_at = datetime.now(UTC)
        application.deleted_by = actor_user_id
        application.updated_by = actor_user_id

        await self.db.flush()

        await self._audit(
            LoanApplicationConstants.AUDIT_ACTION_DELETE,
            application.loan_application_id,
            actor_user_id,
            f"Loan application {application.loan_application_id} "
            f"(application_number={application.application_number}) soft deleted",
        )

        logger.info(
            "Loan application soft deleted loan_application_id=%s documents_removed=%d",
            application.loan_application_id,
            len(documents),
        )
        return {"loan_application_id": application.loan_application_id}

    # ------------------------------------------------------------------
    # Get by id
    # ------------------------------------------------------------------
    async def get_loan_application_by_id(
        self,
        payload: GetLoanApplicationByIdRequest,
        *,
        actor_user_id: Optional[int] = None,
        is_admin: bool = False,
    ) -> LoanApplicationResponse:
        """Fetch a single loan application by primary key."""
        logger.info(
            "Fetching loan application loan_application_id=%s actor_user_id=%s",
            payload.loan_application_id,
            actor_user_id,
        )

        query = select(LoanApplication).where(
            LoanApplication.loan_application_id == int(payload.loan_application_id)
        )
        if not payload.include_deleted:
            query = query.where(LoanApplication.deleted_at.is_(None))
        query = query.options(*_LOAN_APP_RELATIONSHIP_OPTIONS)

        result = await self.db.execute(query)
        application = result.scalars().unique().first()
        if application is None:
            raise ValueError(LoanApplicationMessages.LOAN_APP_NOT_FOUND)
        if not is_admin and (
            actor_user_id is None
            or not await self._user_can_access_application(
                int(payload.loan_application_id), actor_user_id, is_admin=False
            )
        ):
            raise ValueError(LoanApplicationMessages.LOAN_APP_NOT_FOUND)

        response = self._to_response(application)
        # Documents are fetched via the separate helper so the application fetch
        # stays reusable and documents can be queried on their own.
        response.documents = await self.get_loan_documents_for_application(
            int(payload.loan_application_id)
        )
        logger.info(
            "Loan application fetched loan_application_id=%s documents=%d",
            application.loan_application_id,
            len(response.documents),
        )
        return response

    # ------------------------------------------------------------------
    # List (paginated, newest first)
    # ------------------------------------------------------------------
    async def list_loan_applications(
        self,
        payload: ListLoanApplicationsRequest,
        *,
        actor_user_id: Optional[int] = None,
        is_admin: bool = True,
    ) -> tuple[list[LoanApplicationResponse], int]:
        """Return one page of loan applications plus the total count.

        Soft-deleted rows are always excluded. Every filter is optional and
        combined with ``AND``; newest first (``created_at`` desc, then id desc).
        Uses the shared ``PaginatedResult`` helpers.
        """
        logger.info(
            "Listing loan applications actor_user_id=%s page=%s limit=%s "
            "status_id=%s loan_type_id=%s lead_id=%s agent_user_id=%s search=%s",
            actor_user_id,
            payload.page,
            payload.limit,
            payload.status_id,
            payload.loan_type_id,
            payload.lead_id,
            payload.agent_user_id,
            payload.search,
        )

        conditions: list[Any] = [LoanApplication.deleted_at.is_(None)]

        if payload.status_id is not None:
            conditions.append(LoanApplication.status_id == int(payload.status_id))
        if payload.loan_type_id is not None:
            conditions.append(LoanApplication.loan_type_id == int(payload.loan_type_id))
        if payload.lead_id is not None:
            conditions.append(LoanApplication.lead_id == int(payload.lead_id))
        if payload.search and str(payload.search).strip():
            search_term = str(payload.search).strip()
            conditions.append(
                or_(
                    LoanApplication.application_number.contains(search_term),
                    LoanApplication.customer_id.contains(search_term),
                    LoanApplication.customer.has(
                        or_(
                            CustomerDetail.first_name.ilike(f"%{search_term}%"),
                            CustomerDetail.middle_name.ilike(f"%{search_term}%"),
                            CustomerDetail.last_name.ilike(f"%{search_term}%"),
                            CustomerDetail.primary_phone.ilike(f"%{search_term}%"),
                        )
                    ),
                )
            )
        if payload.agent_user_id is not None:
            conditions.append(
                LoanApplication.agent_user_id == int(payload.agent_user_id)
            )

        if not is_admin and actor_user_id is not None:
            conditions.append(
                or_(
                    LoanApplication.agent_user_id == int(actor_user_id),
                    LoanApplication.lead_id.in_(
                        select(Lead.lead_id).where(
                            Lead.assigned_agent_id == int(actor_user_id)
                        )
                    ),
                    LoanApplication.lead_id.in_(
                        select(UserLead.lead_id).where(UserLead.user_id == int(actor_user_id))
                    ),
                )
            )

        base_query = (
            select(LoanApplication)
            .where(*conditions)
            .options(*_LOAN_APP_RELATIONSHIP_OPTIONS)
        )
        total_count = await PaginatedResult.get_total_count(self.db, base_query)

        result = await self.db.execute(
            PaginatedResult.apply_pagination(
                base_query.order_by(
                    LoanApplication.created_at.desc().nullslast(),
                    LoanApplication.loan_application_id.desc(),
                ),
                payload.page,
                payload.limit,
            )
        )
        applications = result.scalars().unique().all()
        return (
            [self._to_response(app) for app in applications],
            total_count,
        )
