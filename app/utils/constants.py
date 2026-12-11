"""Centralised domain constants.

Every literal that encodes a business rule - lookup type names, lookup codes,
CSV column names and accepted header spellings, default file names - lives
here. Services import from this module instead of defining their own copies,
so a value is changed in exactly one place.

Messages live separately in :mod:`app.utils.messages`.
"""

from __future__ import annotations

import zlib
from typing import Final


class LookupConstants:
    """``lookup_values.lookup_type`` names and the codes used in code."""

    BATCH_STATUS: Final[str] = "BATCH_STATUS"
    BATCH_STATUS_DRAFT: Final[str] = "DRAFT"
    LEAD_STATUS: Final[str] = "LEAD_STATUS"
    LEAD_STATUS_NEW: Final[str] = "NEW"
    LEAD_STATUS_CALLING: Final[str] = "CALLING"
    LEAD_STATUS_INTERESTED: Final[str] = "INTERESTED"
    LEAD_STATUS_NOT_INTERESTED: Final[str] = "NOT_INTERESTED"
    LEAD_STATUS_NO_RESPONSE: Final[str] = "NO_RESPONSE"
    LEAD_STATUS_AGENT_FOLLOWUP: Final[str] = "AGENT_FOLLOWUP"
    LEAD_STATUS_APPLICATION_CREATED: Final[str] = "APPLICATION_CREATED"
    LEAD_STATUS_CLOSED: Final[str] = "CLOSED"
    LOAN_STATUS: Final[str] = "LOAN_STATUS"
    LOAN_TYPE: Final[str] = "LOAN_TYPE"
    DOCUMENT_TYPE: Final[str] = "DOCUMENT_TYPE"
    DOCUMENT_STATUS: Final[str] = "DOCUMENT_STATUS"
    CALL_TYPE: Final[str] = "CALL_TYPE"
    CALL_STATUS: Final[str] = "CALL_STATUS"
    CALL_OUTCOME: Final[str] = "CALL_OUTCOME"
    GENDER: Final[str] = "GENDER"


class LeadConstants:
    """Rules for the lead management feature."""

    # Default page size for the list endpoints.
    LIST_PAGE_SIZE: Final[int] = 20
    LIST_PAGE_SIZE_MAX: Final[int] = 100


class CsvConstants:
    """Canonical CSV column names and the header spellings we accept.

    Headers are matched after normalisation (lowercased, spaces and hyphens
    turned into underscores), so ``First Name``, ``first-name`` and
    ``FIRST_NAME`` all resolve to :attr:`FIRST_NAME`.
    """

    FIRST_NAME: Final[str] = "first_name"
    MIDDLE_NAME: Final[str] = "middle_name"
    LAST_NAME: Final[str] = "last_name"
    DATE_OF_BIRTH: Final[str] = "date_of_birth"
    GENDER: Final[str] = "gender"
    PAN_NUMBER: Final[str] = "pan_number"
    AADHAAR_LAST4: Final[str] = "aadhaar_last4"
    PRIMARY_PHONE: Final[str] = "primary_phone"
    SECONDARY_PHONE: Final[str] = "secondary_phone"
    EMAIL: Final[str] = "email"
    PRIMARY_ADDRESS: Final[str] = "primary_address"
    SECONDARY_ADDRESS: Final[str] = "secondary_address"
    OCCUPATION: Final[str] = "occupation"

    # Mandatory columns: a CSV missing either is rejected before any row runs.
    FIRST_NAME_HEADERS: Final[tuple[str, ...]] = (
        FIRST_NAME,
        "firstname",
        "first name",
    )
    PRIMARY_PHONE_HEADERS: Final[tuple[str, ...]] = (
        PRIMARY_PHONE,
        "primaryphone",
        "primary phone",
        "phone",
        "mobile",
    )

    # Optional columns: canonical name -> accepted header spellings.
    OPTIONAL_HEADERS: Final[dict[str, tuple[str, ...]]] = {
        MIDDLE_NAME: (MIDDLE_NAME, "middlename", "middle name"),
        LAST_NAME: (LAST_NAME, "lastname", "last name"),
        DATE_OF_BIRTH: (DATE_OF_BIRTH, "dateofbirth", "date of birth", "dob"),
        GENDER: (GENDER, "sex"),
        PAN_NUMBER: (PAN_NUMBER, "pannumber", "pan number", "pan"),
        AADHAAR_LAST4: (
            AADHAAR_LAST4,
            "aadhaar_last_4",
            "aadhaar_lastfour",
            "aadhaar",
        ),
        SECONDARY_PHONE: (
            SECONDARY_PHONE,
            "secondaryphone",
            "secondary phone",
        ),
        EMAIL: (
            EMAIL,
            "e_mail",
            "email_id",
            "email_address",
            "mail",
            "mail_id",
        ),
        PRIMARY_ADDRESS: (
            PRIMARY_ADDRESS,
            "primaryaddress",
            "primary address",
            "address",
        ),
        SECONDARY_ADDRESS: (
            SECONDARY_ADDRESS,
            "secondaryaddress",
            "secondary address",
        ),
        OCCUPATION: (OCCUPATION, "profession"),
    }


class UserConstants:
    """Rules for the user management feature."""

    # ``lookup_values.lookup_type`` holding user roles.
    ROLE_LOOKUP_TYPE: Final[str] = "USER_ROLE"
    # Minimum accepted length for a new or supplied password.
    PASSWORD_MIN_LENGTH: Final[int] = 8
    # Field lengths mirroring the users table.
    USER_NAME_MAX_LENGTH: Final[int] = 150
    EMAIL_MAX_LENGTH: Final[int] = 255
    PHONE_MAX_LENGTH: Final[int] = 20
    # Default page size for the list endpoint.
    LIST_PAGE_SIZE: Final[int] = 20
    LIST_PAGE_SIZE_MAX: Final[int] = 100

    # Audit log values for this feature.
    AUDIT_TARGET_TYPE: Final[str] = "user"
    AUDIT_ACTION_CREATE: Final[str] = "user_create"
    AUDIT_ACTION_UPDATE: Final[str] = "user_update"
    AUDIT_ACTION_DELETE: Final[str] = "user_delete"


class BatchConstants:
    """Naming convention for ``calling_batches.batch_name``.

    Format: ``Batch-<YYYY-MM-DD>-<zero padded batch_id>``, e.g.
    ``Batch-2026-09-28-056``. The trailing number is the batch primary key, so
    the name is only known once the id has been allocated.
    """

    NAME_PREFIX: Final[str] = "Batch"
    NAME_DATE_FORMAT: Final[str] = "%Y-%m-%d"
    NAME_ID_PADDING: Final[int] = 3

    # Default page size for the calling-batch list endpoint.
    LIST_PAGE_SIZE: Final[int] = 20
    LIST_PAGE_SIZE_MAX: Final[int] = 100

    # Audit log values for the calling-batch feature.
    AUDIT_TARGET_TYPE: Final[str] = "calling_batch"
    AUDIT_ACTION_UPDATE: Final[str] = "calling_batch_update"
    AUDIT_ACTION_DELETE: Final[str] = "calling_batch_delete"
    AUDIT_ACTION_LIST: Final[str] = "calling_batch_list"
    AUDIT_ACTION_GET: Final[str] = "calling_batch_get"
    AUDIT_ACTION_GET_BY_NAME: Final[str] = "calling_batch_get_by_name"
    AUDIT_ACTION_LIST_NAMES: Final[str] = "calling_batch_list_names"
    AUDIT_ACTION_LIST_RECORDS: Final[str] = "calling_batch_list_records"


class UploadConstants:
    """File handling defaults for the upload API."""

    # Used only when the client sends a file with no filename at all.
    DEFAULT_FILE_NAME: Final[str] = "upload.csv"
    CSV_EXTENSION: Final[str] = ".csv"
    # Separator used when building ``calling_batches.source_file``. Windows
    # paths are backslash separated; extraction accepts both separators.
    SOURCE_FILE_SEPARATOR: Final[str] = "\\"
    # Date folder format placed in front of the file name in ``source_file``.
    SOURCE_FILE_DATE_FORMAT: Final[str] = "%Y-%m-%d"

    # Audit log values for the upload feature.
    AUDIT_TARGET_TYPE: Final[str] = "calling_batch"
    AUDIT_ACTION_IMPORT: Final[str] = "customer_upload"


class LoanApplicationConstants:
    """Rules for the loan-application feature."""

    LOAN_STATUS_LOOKUP_TYPE: Final[str] = "LOAN_STATUS"
    LOAN_STATUS_DRAFT_CODE: Final[str] = "DRAFT"
    LOAN_TYPE_LOOKUP_TYPE: Final[str] = "LOAN_TYPE"
    LOAN_TYPE_HOME_CODE: Final[str] = "HOME"
    LEAD_STATUS_APPLICATION_CREATED: Final[str] = "APPLICATION_CREATED"

    APP_NUMBER_PREFIX: Final[str] = "LA"
    APP_NUMBER_PADDING: Final[int] = 6

    LIST_PAGE_SIZE: Final[int] = 20
    LIST_PAGE_SIZE_MAX: Final[int] = 100

    AUDIT_TARGET_TYPE: Final[str] = "loan_application"
    AUDIT_ACTION_CREATE: Final[str] = "loan_application_create"
    AUDIT_ACTION_UPDATE: Final[str] = "loan_application_update"
    AUDIT_ACTION_DELETE: Final[str] = "loan_application_delete"
    AUDIT_ACTION_GET: Final[str] = "loan_application_get"
    AUDIT_ACTION_LIST: Final[str] = "loan_application_list"


class BankConstants:
    """Rules for the bank management feature."""

    # Field lengths mirroring the banks table.
    BANK_NAME_MAX_LENGTH: Final[int] = 100
    BANK_CODE_MAX_LENGTH: Final[int] = 20
    BRANCH_MAX_LENGTH: Final[int] = 50
    # Default page size for the list endpoint.
    LIST_PAGE_SIZE: Final[int] = 20
    LIST_PAGE_SIZE_MAX: Final[int] = 100

    # Audit log values for this feature.
    AUDIT_TARGET_TYPE: Final[str] = "bank"
    AUDIT_ACTION_CREATE: Final[str] = "bank_create"
    AUDIT_ACTION_UPDATE: Final[str] = "bank_update"
    AUDIT_ACTION_DELETE: Final[str] = "bank_delete"
    AUDIT_ACTION_LIST: Final[str] = "bank_list"


class LoanDocumentConstants:
    """Rules for the loan-document upload feature."""

    DOCUMENT_TYPE_LOOKUP_TYPE: Final[str] = "DOCUMENT_TYPE"
    DOCUMENT_STATUS_LOOKUP_TYPE: Final[str] = "DOCUMENT_STATUS"
    DOCUMENT_STATUS_PENDING_CODE: Final[str] = "PENDING"

    # Folder under storage_dir where document files are persisted.
    DOCUMENT_STORAGE_SUBDIR: Final[str] = "documents"

    AUDIT_TARGET_TYPE: Final[str] = "loan_document"
    AUDIT_ACTION_UPLOAD: Final[str] = "loan_document_upload"
    AUDIT_ACTION_DELETE: Final[str] = "loan_document_delete"
    AUDIT_ACTION_CONTENT_READ: Final[str] = "loan_document_content_read"


class CallConstants:
    """Rules for call tracking and outcome workflows."""

    # Cross-process mutex for outbound batch processing. Callers must hold
    # this Postgres advisory-lock key for the whole duration of a
    # ``process_batch`` run / scheduler tick (see
    # ``app.configurations.database.advisory_lock``).
    #
    # Why a lock instead of the status CAS alone: the claim deliberately
    # admits RUNNING batches so crashed runs can be reclaimed, which also
    # lets a *second live runner* claim the same batch and double-dial every
    # outstanding lead. The advisory lock closes that hole -- only one runner
    # at a time -- while crash recovery keeps working, because Postgres
    # releases session-level advisory locks the moment their connection
    # dies.
    #
    # crc32 keeps the key stable across processes without hardcoding a magic
    # number; any int64 would do as long as every process agrees.
    BATCH_PROCESSING_LOCK_KEY: Final[int] = zlib.crc32(b"calling_batch_processor")

    CALL_TYPE_LOOKUP_TYPE: Final[str] = "CALL_TYPE"
    CALL_TYPE_AI: Final[str] = "AI"
    CALL_TYPE_AGENT: Final[str] = "AGENT"

    CALL_STATUS_LOOKUP_TYPE: Final[str] = "CALL_STATUS"
    CALL_STATUS_IN_PROGRESS: Final[str] = "IN_PROGRESS"
    CALL_STATUS_RINGING: Final[str] = "RINGING"
    CALL_STATUS_COMPLETED: Final[str] = "COMPLETED"
    CALL_STATUS_BUSY: Final[str] = "BUSY"
    CALL_STATUS_NO_ANSWER: Final[str] = "NO_ANSWER"
    CALL_STATUS_FAILED: Final[str] = "FAILED"
    CALL_STATUS_ANSWERED: Final[str] = "ANSWERED"
    CALL_STATUS_CANCELED: Final[str] = "CANCELED"

    # CALL_OUTCOME records the *business* result of a call and is limited to
    # the five codes below. How the call physically went (busy / no-answer /
    # failed) is already captured by CALL_STATUS, so it is deliberately NOT
    # duplicated here.
    CALL_OUTCOME_LOOKUP_TYPE: Final[str] = "CALL_OUTCOME"
    CALL_OUTCOME_INTERESTED: Final[str] = "INTERESTED"
    CALL_OUTCOME_NOT_INTERESTED: Final[str] = "NOT_INTERESTED"
    CALL_OUTCOME_CALLBACK: Final[str] = "CALLBACK"
    CALL_OUTCOME_WRONG_NUMBER: Final[str] = "WRONG_NUMBER"
    CALL_OUTCOME_UNCLEAR: Final[str] = "UNCLEAR"

    # ------------------------------------------------------------------
    # The Exotel flow plays a two-option menu. Both choices end auto-dialing.
    # ------------------------------------------------------------------
    DTMF_DIGIT_INTERESTED: Final[str] = "1"
    DTMF_DIGIT_NOT_INTERESTED: Final[str] = "2"

    DTMF_MENU: Final[tuple[tuple[str, str, str, str], ...]] = (
        (
            DTMF_DIGIT_INTERESTED,
            CALL_OUTCOME_INTERESTED,
            LookupConstants.LEAD_STATUS_INTERESTED,
            "if you are interested in the property",
        ),
        (
            DTMF_DIGIT_NOT_INTERESTED,
            CALL_OUTCOME_NOT_INTERESTED,
            LookupConstants.LEAD_STATUS_NOT_INTERESTED,
            "if you are not interested",
        ),
    )

    # How many call / lead records to buffer before a bulk DB flush. Below
    # the threshold they are flushed at batch end (and best-effort if the
    # batch fails) regardless, so no record is ever dropped at a run boundary.
    BULK_FLUSH_THRESHOLD: Final[int] = 50

    AUDIT_TARGET_TYPE: Final[str] = "call"
    AUDIT_ACTION_INITIATE: Final[str] = "call_initiate"
    AUDIT_ACTION_UPDATE: Final[str] = "call_update"
    AUDIT_ACTION_END: Final[str] = "call_end"
    AUDIT_ACTION_GATHER: Final[str] = "call_gather"


class DashboardConstants:
    """Rules for the dashboard summary endpoint.

    Grouping rules live here rather than inline in the service because they
    encode business decisions: which physical call statuses the dashboard
    merges into a single tile, and how the default date window is sized.
    """

    # Window used when the request omits start_date / end_date: the seven-day
    # period ending today, matching the dashboard's date picker.
    DEFAULT_WINDOW_DAYS: Final[int] = 7

    # Both values represent answered calls in the dashboard.
    ANSWERED_STATUS_CODES: Final[tuple[str, ...]] = (
        CallConstants.CALL_STATUS_ANSWERED,
        CallConstants.CALL_STATUS_COMPLETED,
    )

    # CALL_STATUS codes the "Busy / Failed" tile counts. CANCELED joins them so
    # every attempt lands in exactly one bucket and the buckets always sum to
    # total_call_attempts_count.
    BUSY_FAILED_STATUS_CODES: Final[tuple[str, ...]] = (
        CallConstants.CALL_STATUS_BUSY,
        CallConstants.CALL_STATUS_FAILED,
        CallConstants.CALL_STATUS_CANCELED,
    )
