"""Centralised user-facing and error messages.

Every message the API returns, logs or persists as a row-level error message
must live here. Nothing else should hard-code a string that reaches a client,
so wording can be changed in one place and reused across features.

Layout::

    UploadMessages    -> CSV import feature
    CustomerMessages  -> customer creation / validation
    LeadMessages      -> lead creation
    BatchMessages     -> calling batch
    BankMessages      -> bank management
"""

from __future__ import annotations


class UploadMessages:
    """Messages for the CSV upload / calling-batch import flow."""

    # API level
    FILE_REQUIRED = "A CSV file must be supplied in the 'file' field"
    FILE_EMPTY = "Uploaded file is empty"
    ONLY_CSV_ALLOWED = "Only CSV or Excel files are accepted"
    CSV_PARSE_FAILED = "Uploaded file could not be parsed as CSV"
    CSV_NO_ROWS = "CSV file does not contain any data rows"
    CSV_MISSING_COLUMNS = "CSV file is missing required columns: {columns}"
    CSV_INVALID_ENCODING = "CSV file could not be decoded, please use UTF-8 encoding"
    INVALID_FILENAME = "Upload filename contains characters that cannot be used in storage."
    DUPLICATE_FILE_FOR_PROJECT = "File '{file_name}' has already been uploaded for the selected property project."
    UPLOAD_PROCESSING_FAILED = "CSV upload failed for '{file_name}'"
    UPLOAD_SUCCESS = "CSV upload processed successfully"

    # Row level - persisted on customer_details_error.error_message
    FIRST_NAME_REQUIRED = "Invalid first name"
    PRIMARY_PHONE_REQUIRED = "Primary phone is required"
    INVALID_PHONE = "Invalid Primary phone number. Expected format: 91 followed by 10 digits (e.g., 919876543210)"
    INVALID_SECONDARY_PHONE = "Invalid Secondary phone number"
    DUPLICATE_PHONE = "Primary phone '{phone}' already exists"
    INVALID_EMAIL = "Email '{email}' is not a valid email address"
    INVALID_DATE_OF_BIRTH = "Date of birth '{value}' is not a valid date"
    INVALID_GENDER = "Gender '{value}' is not a valid gender"
    UNKNOWN_LOOKUP_VALUE = "Row could not be processed: {reason}"
    ROW_TOO_MANY_FIELDS = "Row has more columns than the header"
    ROW_MISSING_FIELDS = "Row has fewer columns than the header"


class UserMessages:
    """Messages for the user management feature."""

    # API level
    USER_CREATED = "User created"
    USER_UPDATED = "User updated"
    USER_DELETED = "User deleted"
    USER_FETCHED = "User fetched"
    USERS_LISTED = "Users listed"
    USER_NAME_CHECKED = "Username checked"

    # Row level - raised by the service
    USER_NOT_FOUND = "User not found"
    USER_NAME_REQUIRED = "User name required"
    EMAIL_REQUIRED = "Email required"
    EMAIL_ALREADY_EXISTS = "Email '{email}' already exists"
    PASSWORD_REQUIRED = "Password required"
    PASSWORD_TOO_SHORT = "Password too short, minimum {min_length} characters"
    INVALID_ROLE = "Invalid role id {role_id}"

    # Username existence check
    USER_NAME_EXISTS = "Username '{user_name}' taken"
    USER_NAME_AVAILABLE = "Username '{user_name}' available"


class CustomerMessages:
    """Messages for customer creation and validation."""

    CUSTOMER_NOT_FOUND = "Customer record not found for the given id"
    FIRST_NAME_REQUIRED = "Invalid first name"
    PRIMARY_PHONE_REQUIRED = "Primary phone is required"
    INVALID_PHONE = "Invalid Primary phone number. Expected format: 91 followed by 10 digits (e.g., 919876543210)"
    INVALID_SECONDARY_PHONE = "Invalid Secondary phone number"
    INVALID_EMAIL = "Email '{email}' is not a valid email address"
    INVALID_GENDER = "Gender '{value}' is not a valid gender"
    DUPLICATE_PHONE = "Primary phone '{phone}' already exists"
    CUSTOMER_CHANGED_DURING_IMPORT = "Customer changed while this row was being imported. Try reprocessing the row."
    CUSTOMER_CREATE_FAILED = "Failed to create customer for phone '{phone}'"
    CUSTOMER_CREATED = "Customer created successfully"
    CUSTOMERS_LISTED = "Customers listed successfully"


class LeadMessages:
    """Messages for lead creation and lookup."""

    LEAD_NOT_FOUND = "Lead record not found for the given id"
    LEAD_CREATE_FAILED = "Failed to create lead for customer '{customer_id}'"
    LEAD_CREATED = "Lead created successfully"
    LEAD_STATUS_NOT_FOUND = "Lead status lookup value '{code}' not found"
    LEADS_SEARCHED = "Leads searched successfully"
    LEADS_FETCHED = "Leads fetched successfully"


class BatchMessages:
    """Messages for calling batches."""

    BATCH_NOT_FOUND = "Calling batch record not found for the given id"
    BATCH_NOT_FOUND_BY_NAME = "Calling batch record not found for the given name"
    BATCH_NAME_REQUIRED = "Batch name must not be blank"
    BATCH_SOURCE_FILE_REQUIRED = "Source file must not be blank"
    BATCH_CUSTOMER_DUPLICATE = "Customer already has a lead in this batch."
    BATCH_PROJECT_LOCKED = "The property project can only be changed on a Draft batch that has not reached Ready."
    BATCH_STATUS_NOT_FOUND = "Batch status lookup value '{code}' not found"
    BATCH_TIME_WINDOW_INVALID = (
        "Calling start time {start} must be before calling end time {end}"
    )
    BATCH_UPDATE_FAILED = "Failed to update calling batch '{batch_name}'"
    BATCH_UPDATED = "Calling batch updated successfully"
    BATCH_DELETE_DRAFT_ONLY = "Only a Draft batch can be deleted."
    BATCH_DELETE_FAILED = "Failed to delete calling batch id={batch_id}"
    BATCH_DELETED = "Calling batch deleted successfully"
    BATCH_FETCHED = "Calling batch fetched successfully"
    BATCHES_LISTED = "Calling batches listed successfully"
    BATCH_NAMES_LISTED = "Calling batch names listed successfully"
    BATCH_RECORDS_FETCHED = "Calling batch records fetched successfully"
    BATCH_ERROR_RECORDS_FETCHED = "Batch error records fetched successfully"
    BATCH_NAME_EXISTS = "Calling batch name '{batch_name}' already exists"
    BATCH_NAME_AVAILABLE = "Calling batch name '{batch_name}' is available"
    BATCH_ERROR_REPROCESS_STARTED = "Error records reprocess started for batch {batch_id}"
    BATCH_ERROR_REPROCESS_COMPLETED = "Error records reprocess completed for batch {batch_id}: imported={imported}, errors={errors}"
    BATCH_ERROR_RECORD_NOT_FOUND = "Error record not found for the given id"
    BATCH_ERROR_REPROCESS_FAILED = "Failed to reprocess error record id={error_id}"


class PropertyProjectMessages:
    PROJECT_NOT_FOUND = "Property project not found for the given id."
    PROJECT_NOT_ACTIVE = "Select an active property project."
    PROJECT_CODE_EXISTS = "This property project code is already in use."
    PROJECT_CREATED = "Property project created successfully."
    PROJECT_UPDATED = "Property project updated successfully."
    PROJECT_DELETED = "Property project deactivated successfully."
    PROJECT_FETCHED = "Property project fetched successfully."
    PROJECTS_LISTED = "Property projects listed successfully."


class AuthMessages:
    """Messages for authentication and account handling."""

    LOGIN_FAILED = "Invalid email or password"
    ACCOUNT_INACTIVE = "Account is not active"
    ACCESS_TOKEN_INVALID = "Access token is invalid or has expired"
    REFRESH_TOKEN_INVALID = "Refresh token is invalid or has expired"
    UNAUTHORIZED = "Authentication is required to access this resource"
    FORBIDDEN = "You do not have permission to perform this action"
    VALIDATION_ERROR = "Request validation failed"


class GeneralMessages:
    """Messages shared across features."""

    INTERNAL_SERVER_ERROR = "Internal Server Error"
    NOT_FOUND = "The requested resource was not found"
    BAD_REQUEST = "Bad request"
    CONFLICT = "The request conflicts with the current state"
    OPERATION_FAILED = "Operation failed: {reason}"


class LoanApplicationMessages:
    """Messages for the loan-application feature."""

    LOAN_APP_CREATED = "Loan application created successfully"
    LOAN_APP_UPDATED = "Loan application updated successfully"
    LOAN_APP_DELETED = "Loan application deleted successfully"
    LOAN_APP_FETCHED = "Loan application fetched successfully"
    LOAN_APPS_LISTED = "Loan applications listed successfully"

    LOAN_APP_NOT_FOUND = "Loan application not found for the given id"
    HOME_LOAN_ONLY = "Only Home Loan applications can be created"
    LOAN_APP_NUMBER_EXISTS = "application_number '{application_number}' already exists"
    LOAN_APP_DUPLICATE_LOAN_TYPE = (
        "An active loan application already exists for lead_id={lead_id} "
        "and loan_type_id={loan_type_id}"
    )
    LEAD_NOT_FOUND = "Invalid lead_id: no active lead exists with id={lead_id}"
    CUSTOMER_NOT_FOUND = "Invalid customer_id: no active customer exists with id={customer_id}"
    AGENT_NOT_FOUND = "Invalid agent_user_id: no active user exists with id={agent_user_id}"
    APP_NUMBER_GENERATION_FAILED = "Unable to generate an application_number"
    AMOUNT_INVALID = "requested_amount must be greater than 0"
    FIELD_IMMUTABLE = "{field} cannot be changed after creation"


class LoanDocumentMessages:
    """Messages for the loan-document upload feature."""

    LOAN_DOC_UPLOADED = "Loan document(s) uploaded successfully"
    LOAN_DOC_DELETED = "Loan document deleted successfully"
    LOAN_APP_NOT_FOUND = "Loan application not found for the given id"
    LOAN_DOC_NOT_FOUND = "Loan document not found for the given id"
    DOCUMENT_TYPE_INVALID = "Invalid document_type_id: {document_type_id}"
    DOCUMENT_STATUS_INVALID = "Invalid status_id: {status_id}"
    DOC_UPLOAD_FAILED = "Failed to process uploaded loan document"
    NO_FILES_PROVIDED = "No files provided"
    FILE_TOO_LARGE = "Uploaded loan document exceeds the maximum allowed size"


class BankMessages:
    """Messages for the bank management feature."""

    # API level
    BANK_CREATED = "Bank created"
    BANK_UPDATED = "Bank updated"
    BANK_DELETED = "Bank deleted"
    BANK_FETCHED = "Bank fetched"
    BANKS_LISTED = "Banks listed"

    # Row level - raised by the service
    BANK_NOT_FOUND = "Bank not found"
    BANK_NAME_REQUIRED = "Bank name required"
    BANK_CODE_REQUIRED = "Bank code required"
    BANK_BRANCH_REQUIRED = "Branch required"
    BANK_NAME_EXISTS = "Bank name '{bank_name}' already exists"
    BANK_CODE_EXISTS = "Bank code '{bank_code}' already exists"


class DashboardMessages:
    """Messages for dashboard and call-report endpoints."""

    DASHBOARD_SUMMARY_FETCHED = "Dashboard summary fetched successfully"
    CALL_PERFORMANCE_FETCHED = "Call performance report fetched successfully"
    DATE_RANGE_INVALID = "start date must be on or before end date"
