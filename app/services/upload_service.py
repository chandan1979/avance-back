"""CSV customer upload.

Accepts a CSV file, creates one calling batch for the import, then walks the
rows. Every valid row links a customer to a lead with status NEW; every
invalid row is stored verbatim in ``customer_details_error`` and returned to
the caller paginated.

Business rules are delegated to the reusable :class:`CustomerService` and
:class:`LeadService`; this module only owns CSV parsing, orchestration and the
single transaction that covers the whole import.
"""

from __future__ import annotations

import csv
import io
import zlib
from io import BytesIO
from openpyxl import load_workbook
from datetime import UTC, datetime, date
from typing import Any, Optional
from pathlib import Path, PureWindowsPath
from fastapi import HTTPException, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.configurations.settings import Settings
from app.dbmodels.calling_batches import CallingBatch
from app.dbmodels.leads import Lead
from app.schemas.customer import CustomerCreate
from app.schemas.lead import LeadCreate
from app.schemas.upload import UploadResponse, UploadSummary
from app.services.calling_batch_service import (
    CallingBatchService,
    build_batch_name,
    next_batch_id,
)
from app.services.customer_service import (
    CustomerService,
    clean_str,
    normalize_email,
    parse_date,
)
from app.services.lead_service import LeadService
from app.services.property_project_service import resolve_active_property_project_id
from app.utils.constants import CsvConstants, LookupConstants, UploadConstants
from app.utils.audit_logger import create_audit_log, log_audit
from app.utils.crud import resolve_lookup_id
from app.utils.file_utils import build_source_file, extract_file_name
from app.utils.logger import get_logger
from app.utils.messages import UploadMessages
from app.utils.pagination import PaginatedResult

logger = get_logger(__name__)

# Column headers the CSV may supply. Extra columns are ignored, and every
# field beyond these is optional except first_name and primary_phone.
FIRST_NAME_COLUMNS = CsvConstants.FIRST_NAME_HEADERS
PRIMARY_PHONE_COLUMNS = CsvConstants.PRIMARY_PHONE_HEADERS
OPTIONAL_COLUMN_ALIASES: dict[str, tuple[str, ...]] = CsvConstants.OPTIONAL_HEADERS


def _normalize_header(header: str) -> str:
    return str(header or "").strip().lower().replace("-", "_").replace(" ", "_")


def _resolve_column_map(header: list[str]) -> dict[str, Optional[str]]:
    """Map canonical field names to the actual header text used in the file.

    Returns ``None`` for a field the CSV does not provide. ``first_name`` and
    ``primary_phone`` are mandatory, so a missing one aborts the import.
    """
    normalized = {_normalize_header(h): h for h in header if _normalize_header(h)}
    mapping: dict[str, Optional[str]] = {}

    def find(aliases: tuple[str, ...]) -> Optional[str]:
        for alias in aliases:
            if alias in normalized:
                return normalized[alias]
        return None

    first_name_column = find(FIRST_NAME_COLUMNS)
    primary_phone_column = find(PRIMARY_PHONE_COLUMNS)

    missing = [
        label
        for label, column in (
            (CsvConstants.FIRST_NAME, first_name_column),
            (CsvConstants.PRIMARY_PHONE, primary_phone_column),
        )
        if column is None
    ]
    if missing:
        raise ValueError(
            UploadMessages.CSV_MISSING_COLUMNS.format(columns=", ".join(missing))
        )

    mapping[CsvConstants.FIRST_NAME] = first_name_column
    mapping[CsvConstants.PRIMARY_PHONE] = primary_phone_column
    for field, aliases in OPTIONAL_COLUMN_ALIASES.items():
        mapping[field] = find(aliases)
    return mapping


class UploadService:
    """CSV import into customers, leads and customer_details_error."""

    def __init__(self, db: AsyncSession, settings: Settings) -> None:
        self.db = db
        self.settings = settings
        self.customer_service = CustomerService(db)
        self.lead_service = LeadService(db)

    # ------------------------------------------------------------------
    # Validation helpers
    # ------------------------------------------------------------------
    async def _resolve_stopped_status_id(self) -> int:
        """Resolve STOPPED status id from BATCH_STATUS lookup."""
        return await resolve_lookup_id(
            self.db,
            LookupConstants.BATCH_STATUS,
            "STOPPED",
        )

    async def _ensure_filename_available_for_project(
        self, filename: str, property_project_id: Optional[int]
    ) -> None:
        """Reject an active batch with the same filename in the same project.

        The source path contains date and batch folders, so comparison uses its
        trailing filename. A transaction-scoped advisory lock serializes two
        concurrent uploads of the same project/filename until the first upload
        commits or rolls back.
        """
        if property_project_id is None:
            return

        normalized_filename = filename.strip().casefold()
        # Serialize every upload for a project. Besides protecting this filename
        # check, the same lock makes the later project/customer lead check safe
        # against concurrent files for this project.
        lock_key = zlib.crc32(f"project-upload:{property_project_id}".encode("utf-8"))
        await self.db.execute(select(func.pg_advisory_xact_lock(lock_key)))

        result = await self.db.execute(
            select(CallingBatch.source_file).where(
                CallingBatch.property_project_id == property_project_id,
                CallingBatch.deleted_at.is_(None),
            )
        )
        duplicate_found = any(
            extract_file_name(source_file).casefold() == normalized_filename
            for source_file in result.scalars()
        )
        if duplicate_found:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=UploadMessages.DUPLICATE_FILE_FOR_PROJECT.format(
                    file_name=filename
                ),
            )

    async def _customer_has_project_lead(
        self, customer_id: str, property_project_id: Optional[int]
    ) -> bool:
        """Return whether the customer already has an active lead for the project."""
        if property_project_id is None:
            return False
        existing_lead_id = await self.db.scalar(
            select(Lead.lead_id)
            .join(CallingBatch, CallingBatch.batch_id == Lead.calling_batch_id)
            .where(
                Lead.customer_id == customer_id,
                Lead.deleted_at.is_(None),
                CallingBatch.property_project_id == property_project_id,
                CallingBatch.deleted_at.is_(None),
            )
            .limit(1)
        )
        return existing_lead_id is not None

    async def _resolve_gender_id(self, raw_gender: Optional[str]) -> Optional[int]:
        """Resolve a ``GENDER`` lookup id, returning ``None`` when blank."""
        code = clean_str(raw_gender)
        if not code:
            return None
        try:
            return await resolve_lookup_id(
                self.db, LookupConstants.GENDER, code, required=True
            )
        except ValueError as exc:
            raise ValueError(
                UploadMessages.INVALID_GENDER.format(value=code)
            ) from exc

    def _row_to_customer_payload(
        self, row: dict[str, Any], batch_id: int, gender_id: Optional[int]
    ) -> CustomerCreate:
        """Map a raw CSV row onto :class:`CustomerCreate`.

        Raises ``ValueError`` when a value is present but unusable, so the
        caller can record the row as an error.
        """
        dob_raw = clean_str(row.get(CsvConstants.DATE_OF_BIRTH))
        dob = None
        if dob_raw:
            dob = parse_date(dob_raw)
            if dob is None:
                raise ValueError(
                    UploadMessages.INVALID_DATE_OF_BIRTH.format(value=dob_raw)
                )

        email_raw = clean_str(row.get(CsvConstants.EMAIL))
        email = None
        if email_raw:
            email = normalize_email(email_raw)
            if email is None:
                raise ValueError(
                    UploadMessages.INVALID_EMAIL.format(email=email_raw)
                )

        return CustomerCreate(
            batch_id=batch_id,
            first_name=clean_str(row.get(CsvConstants.FIRST_NAME)) or "",
            middle_name=clean_str(row.get(CsvConstants.MIDDLE_NAME)),
            last_name=clean_str(row.get(CsvConstants.LAST_NAME)),
            date_of_birth=dob,
            gender_id=gender_id,
            pan_number=clean_str(row.get(CsvConstants.PAN_NUMBER)),
            aadhaar_last4=clean_str(row.get(CsvConstants.AADHAAR_LAST4)),
            primary_phone=clean_str(row.get(CsvConstants.PRIMARY_PHONE)) or "",
            secondary_phone=clean_str(row.get(CsvConstants.SECONDARY_PHONE)),
            email=email,
            primary_address=clean_str(row.get(CsvConstants.PRIMARY_ADDRESS)),
            secondary_address=clean_str(row.get(CsvConstants.SECONDARY_ADDRESS)),
            occupation=clean_str(row.get(CsvConstants.OCCUPATION)),
        )

    # ------------------------------------------------------------------
    # Batch creation
    # ------------------------------------------------------------------
    async def _create_batch(
        self, filename: str, actor_user_id: Optional[int], property_project_id: Optional[int]
    ) -> CallingBatch:
        """Create the calling batch for this import using configured defaults.

        ``batch_name`` follows the project convention
        ``Batch-<date>-<batch_id>`` (e.g. ``Batch-2026-09-28-056``), so the id
        is reserved from the sequence before the insert. The source path uses
        that id to keep repeated uploads separate.

        ``max_attempts``, ``retry_after_minutes`` and the calling window all
        come from settings (``.env``) rather than being hard coded.
        """
        status_id = await resolve_lookup_id(
            self.db,
            LookupConstants.BATCH_STATUS,
            "DRAFT",
        )

        batch_id = await next_batch_id(self.db)
        batch = CallingBatch(
            batch_id=batch_id,
            batch_name=build_batch_name(batch_id),
            source_file=build_source_file(
                filename, batch_id=batch_id, base_dir=self.settings.upload_source_base_dir
            ),
            property_project_id=property_project_id,
            max_attempts=self.settings.upload_max_attempts,
            retry_after_minutes=self.settings.upload_retry_after_minutes,
            calling_start_time=self.settings.upload_calling_start_time,
            calling_end_time=self.settings.upload_calling_end_time,
            status_id=status_id,
            created_by=actor_user_id,
        )
        self.db.add(batch)
        await self.db.flush()
        await self.db.refresh(batch)
        return batch

    # ------------------------------------------------------------------
    # File validation
    # ------------------------------------------------------------------
    async def _read_csv(self, file: UploadFile) -> str:
        """Validate the upload is a non-empty CSV or Excel file within the size limit."""
        filename = clean_str(file.filename) or ""
        is_excel = filename.lower().endswith((".xlsx", ".xls"))
        is_csv = filename.lower().endswith(UploadConstants.CSV_EXTENSION)

        if not (is_csv or is_excel):
            raise ValueError(UploadMessages.ONLY_CSV_ALLOWED)

        content = await file.read()
        if not content:
            raise ValueError(UploadMessages.FILE_EMPTY)

        max_bytes = self.settings.upload_max_file_size_bytes
        if max_bytes and len(content) > max_bytes:
            raise ValueError(
                UploadMessages.UPLOAD_PROCESSING_FAILED.format(file_name=filename)
            )

        if is_excel:
            try:
                wb = load_workbook(BytesIO(content), data_only=True)
                ws = wb.active
                rows = list(ws.iter_rows(values_only=True))
                if not rows:
                    raise ValueError(UploadMessages.FILE_EMPTY)
                header = [str(cell) if cell is not None else "" for cell in rows[0]]
                # Write header
                lines = [",".join(header)]
                for row in rows[1:]:
                    # Convert cells to string, but keep date/datetime as ISO format
                    cells = []
                    for cell in row:
                        if cell is None:
                            cells.append("")
                        elif isinstance(cell, (datetime,)):
                            cells.append(cell.strftime("%d-%m-%Y"))
                        elif isinstance(cell, date):
                            cells.append(cell.strftime("%d-%m-%Y"))
                        else:
                            cells.append(str(cell))
                    lines.append(",".join(cells))
                return "\n".join(lines)
            except Exception as exc:
                raise ValueError(UploadMessages.CSV_INVALID_ENCODING) from exc

        try:
            return content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError(UploadMessages.CSV_INVALID_ENCODING) from exc

    # ------------------------------------------------------------------
    # Main entry point
    # ------------------------------------------------------------------
    async def upload_customers(
        self,
        file: UploadFile,
        *,
        property_project_id: Optional[int] = None,
        page: int = 1,
        limit: Optional[int] = None,
        actor_user_id: Optional[int] = None,
    ) -> UploadResponse:
        """Import a CSV of customers into customers, leads and the error table.

        The whole import runs in one transaction: either the batch, the valid
        customers and leads, and the error rows are all persisted, or nothing
        is. Error rows are returned paginated.
        """
        limit = limit or self.settings.upload_error_page_size
        filename = (
            extract_file_name(clean_str(file.filename))
            or UploadConstants.DEFAULT_FILE_NAME
        )
        saved_source_path = None
        committed = False

        try:
            if (
                PureWindowsPath(filename).is_reserved()
                or any(char in '<>:"|?*' or ord(char) < 32 for char in filename)
            ):
                raise ValueError(UploadMessages.INVALID_FILENAME)

            if property_project_id is not None:
                property_project_id = await resolve_active_property_project_id(self.db, property_project_id)

            await self._ensure_filename_available_for_project(
                filename, property_project_id
            )

            text = await self._read_csv(file)
            reader = csv.DictReader(io.StringIO(text))
            header = reader.fieldnames or []
            column_map = _resolve_column_map(header)

            batch = await self._create_batch(filename, actor_user_id, property_project_id)
            batch_id = batch.batch_id
            source_path = Path(batch.source_file)
            source_path.parent.mkdir(parents=True, exist_ok=True)
            with source_path.open("x", encoding="utf-8") as source:
                saved_source_path = source_path
                source.write(text)

            total_rows = 0
            imported = 0
            leads_created = 0
            skipped_duplicates = 0
            error_count = 0

            for row_number, raw_row in enumerate(reader, start=2):
                if all(value is None or str(value).strip() == "" for value in raw_row.values()):
                    continue
                total_rows += 1

                row = {
                    field: raw_row.get(column) if column else None
                    for field, column in column_map.items()
                }

                gender_id: Optional[int] = None
                try:
                    gender_id = await self._resolve_gender_id(row.get(CsvConstants.GENDER))
                    payload = self._row_to_customer_payload(row, batch_id, gender_id)

                    async with self.db.begin_nested():
                        customer_result = await self.customer_service.get_or_create_customer(
                            payload, actor_user_id=actor_user_id
                        )
                        customer = customer_result.customer
                        if await self._customer_has_project_lead(
                            customer.customer_id, property_project_id
                        ):
                            skipped_duplicates += 1
                        else:
                            await self.lead_service.create_lead(
                                LeadCreate(
                                    customer_id=customer.customer_id,
                                    calling_batch_id=batch_id,
                                ),
                                actor_user_id=actor_user_id,
                            )
                            imported += 1
                            leads_created += 1
                except ValueError as exc:
                    await self.customer_service.create_customer_error(
                        batch_id=batch_id,
                        row_number=row_number,
                        error_message=str(exc),
                        actor_user_id=actor_user_id,
                        first_name=row.get(CsvConstants.FIRST_NAME),
                        middle_name=row.get(CsvConstants.MIDDLE_NAME),
                        last_name=row.get(CsvConstants.LAST_NAME),
                        date_of_birth=row.get(CsvConstants.DATE_OF_BIRTH),
                        gender_id=gender_id,
                        pan_number=row.get(CsvConstants.PAN_NUMBER),
                        aadhaar_last4=row.get(CsvConstants.AADHAAR_LAST4),
                        primary_phone=row.get(CsvConstants.PRIMARY_PHONE),
                        secondary_phone=row.get(CsvConstants.SECONDARY_PHONE),
                        email=row.get(CsvConstants.EMAIL),
                        primary_address=row.get(CsvConstants.PRIMARY_ADDRESS),
                        secondary_address=row.get(CsvConstants.SECONDARY_ADDRESS),
                        occupation=row.get(CsvConstants.OCCUPATION),
                    )
                    error_count += 1

            # Stamp the per-file counters on the batch row itself so listing and
            # single-batch fetch return them (total = valid + error + skipped).
            batch.total_records = total_rows
            batch.valid_records = imported
            batch.error_records = error_count
            batch.skipped_records = skipped_duplicates

            # If all records are errors (no valid records), set batch status to STOPPED
            if imported == 0 and total_rows > 0:
                stopped_status_id = await self._resolve_stopped_status_id()
                batch.status_id = stopped_status_id

            # Audit row shares the import transaction, so a rollback removes it
            # too. Written before the single commit on purpose.
            await create_audit_log(
                self.db,
                action=UploadConstants.AUDIT_ACTION_IMPORT,
                actor_user_id=actor_user_id,
                target_type=UploadConstants.AUDIT_TARGET_TYPE,
                target_id=batch_id,
                details=(
                    f"CSV import {filename} into batch {batch_id}: "
                    f"total_rows={total_rows}, imported={imported}, "
                    f"leads_created={leads_created}, "
                    f"skipped_duplicates={skipped_duplicates}, errors={error_count}"
                ),
            )

            # One commit for the entire import.
            await self.db.commit()
            committed = True

            # Return every error row saved for this file, not just one page, so
            # the caller can see the complete list of rows that failed.
            error_records = await self.customer_service.list_all_errors_for_batch(
                batch_id
            )
            total_errors = len(error_records)
            paginated = PaginatedResult.paginate_response(
                items=[],
                total_count=total_errors,
                page=page,
                limit=max(limit, total_errors) if total_errors else limit,
            )

            await self.db.refresh(batch)

            batch_response = CallingBatchService.to_response(batch)

            logger.info(
                "CSV upload completed batch_id=%s total_rows=%d imported=%d "
                "leads_created=%d skipped_duplicates=%d errors=%d",
                batch_id,
                total_rows,
                imported,
                leads_created,
                skipped_duplicates,
                error_count,
            )

            return UploadResponse(
                batch=batch_response,
                summary=UploadSummary(
                    total_rows=total_rows,
                    imported=imported,
                    leads_created=leads_created,
                    skipped_duplicates=skipped_duplicates,
                    errors=error_count,
                ),
                error_records=error_records,
                error_pagination=paginated["pagination"],
            )

        except Exception as exc:
            await self.db.rollback()
            logger.exception(
                "CSV upload failed for %s at %s",
                filename,
                datetime.now(UTC).isoformat(),
            )
            # The import transaction is gone by now, so the failure row is
            # written in its own session and survives the rollback. Only the
            # exception type is stored: the raw message can embed another
            # record's value, e.g. the conflicting key from a unique violation.
            # The full traceback already goes to the application log above.
            await log_audit(
                action=UploadConstants.AUDIT_ACTION_IMPORT,
                actor_user_id=actor_user_id,
                target_type=UploadConstants.AUDIT_TARGET_TYPE,
                details=f"CSV import failed for {filename}: {type(exc).__name__}",
                is_success=False,
            )
            raise
        finally:
            if not committed and saved_source_path is not None:
                try:
                    saved_source_path.unlink(missing_ok=True)
                except OSError:
                    logger.warning("Could not remove the source file for a failed upload", exc_info=True)
