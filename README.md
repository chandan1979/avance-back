# Customer Calling Application - Backend

FastAPI backend for Hyderabad property marketing. Operators upload customer batches, schedule Exotel calls, track lead interest, and queue interested leads for the client's CRM.

## Tech Stack

- **API:** FastAPI with async routes
- **Database:** PostgreSQL
- **Async driver and ORM:** asyncpg with SQLAlchemy 2.0
- **Migrations:** Alembic
- **Validation:** Pydantic v2
- **Authentication:** JWT access and refresh token issuance with bearer authentication
- **Password security:** Passlib with PBKDF2-SHA256 and bcrypt support
- **File handling:** multipart uploads with configurable type, size, and storage limits
- **Logging:** Rotating file logging with console output and audit records
- **Testing:** pytest, pytest-asyncio, and httpx

## Project Structure

```text
app/
  configurations/   # Settings, database, security, and logging configuration
  dbmodels/         # SQLAlchemy models
  dependencies/     # Database and authentication dependencies
  middleware/       # Encryption, security, request context, and error handling
  routers/          # FastAPI route handlers
  schemas/          # Pydantic request and response models
  services/         # Business logic
  utils/            # Password, OTP, token, logging, and upload helpers
alembic/
  versions/         # Database migration revisions
alembic.ini
requirements.txt
.env                # Local environment configuration; never commit this file
```

## Features

### Authentication and Authorization

- Public admin registration for first-time setup
- Admin-only user registration and user administration
- Login with access and refresh tokens
- Bearer-token authentication for protected routes
- Role-based authorization through `USER_ROLE` lookup values
- Password reset OTP flow
- Authenticated password change with current-password verification
- In-memory token blacklist support and database-backed token revocation utilities
- Audit records for successful and failed security actions

### User and File Operations

- Create, update, deactivate, retrieve, and list users
- Change the authenticated user's password
- Upload files with extension, MIME-type, size, checksum, and signature validation
- Configurable upload directory and public URL prefix
- CSV customer upload with validation, error handling, and batch creation

### Lookup and Audit Operations

- Fetch active lookup values by lookup type
- List all distinct active lookup types
- List audit logs with admin-only access
- Audit logging for authentication, user, lookup, upload, health, and exception flows

### Lead Management

- Search leads with optional filters (paginated, newest first)
- List all leads (paginated, newest first)
- Filters include customer details, batch, lead status, and the Hyderabad property project assigned to the batch.
- Soft-deleted leads excluded
- Enriched response with lookup codes and human-readable names

### Calling Batch Management

- Create, update, delete calling batches
- Get batch by ID or name
- List batches with pagination and search
- List batch names (id + name)
- Assign a Hyderabad property project during upload or while the batch is in Draft.
- Get batch records by name with pagination
- Reprocess error records
- Batch status workflow: DRAFT → READY → RUNNING → COMPLETED/STOPPED

### Call Management

- List call logs grouped by customer
- Call outcomes and statuses tracked via lookup values

### Dashboard

- Lead coverage statistics
- Call attempts tiles
- Call outcomes tiles
- Configurable date range (default rolling 7 days)

### Database Foundation

The [initial schema revision](alembic/versions/001_create_initial_schema.py) creates all tables and database objects, including:

- `lookup_values` and `users`
- `password_reset_tokens`
- `customer_details`, `calling_batches`, `leads`, and `calls`
- `property_projects`, the Hyderabad project catalog
- `loan_applications` and `loan_documents`
- `banks` and `bank_submissions`
- `audit_logs`
- `customer_details_error` (for invalid CSV rows)
- `outbound_caller_ids` and `user_leads`
- `crm_handoffs`, which stores one pending CRM handoff per interested lead

The [seed revision](alembic/versions/002_seed_default_values.py) contains all default lookup values and descriptions, plus inactive project examples for Kokapet and Tellapur. Admins can add the client's actual projects through the Property Projects API. Historical loan applications still use the separate `LOAN_TYPE` lookup.

## Prerequisites

- Python 3.12 or compatible Python 3.x
- PostgreSQL
- PowerShell on Windows, or an equivalent shell on another operating system

## Installation

Run these commands from the repository root:

```powershell
# Create and activate the local virtual environment
py -3.12 -m venv devenv
.\devenv\Scripts\Activate.ps1

# Install dependencies
python -m pip install --upgrade pip
pip install -r requirements.txt
```

If script execution is disabled in PowerShell, run the executable directly instead:

```powershell
.\devenv\Scripts\python.exe -m pip install -r requirements.txt
```

## Configuration

Create a `.env` file in the repository root. It is ignored by Git and must contain environment-specific values.

### Application and Database

| Variable | Purpose |
|---|---|
| `APP_NAME`, `APP_VERSION`, `APP_DEBUG` | Application metadata and debug mode |
| `ROOT_PATH` | Optional reverse-proxy path prefix. Use `/avance` for this deployment. |
| `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | PostgreSQL connection used by the application and alembic migrations |
| `DB_POOL_PRE_PING`, `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `DB_POOL_TIMEOUT`, `DB_POOL_RECYCLE` | SQLAlchemy connection-pool settings |

Alembic derives its database URL from the same `DB_*` variables using the same URL-encoding logic as `settings.py`, so you only need to set them once. For example:

```dotenv
DB_HOST=localhost
DB_PORT=5432
DB_NAME=customercalling
DB_USER=postgres
DB_PASSWORD=replace-with-a-strong-password
```

### Authentication and Roles

| Variable | Purpose |
|---|---|
| `JWT_SECRET_KEY` | Access-token signing secret |
| `JWT_REFRESH_SECRET_KEY` | Refresh-token signing secret |
| `JWT_ACCESS_TOKEN_EXPIRE_DAYS` | Access-token lifetime in days |
| `JWT_REFRESH_TOKEN_EXPIRE_DAYS` | Refresh-token lifetime in days |
| `DEFAULT_USER_ROLE_CODE`, `DEFAULT_ADMIN_ROLE_CODE`, `ADMIN_ROLE_CODE` | Role lookup codes used during registration |

Use long, random, deployment-specific secrets. Do not use the example values in production.

### AES, Uploads, Email, and OTP

| Variable group | Examples |
|---|---|
| API payload AES | `AES_ENCRYPTION_ENABLED`, `DEFAULT_AES_ENCRYPTION_KEY`, `DEFAULT_AES_ENCRYPTION_IV`, `AES_SECRET_KEY` |
| Uploads | `UPLOAD_DIR`, `UPLOAD_BASE_URL_PATH`, `UPLOAD_SUBFOLDER`, `MAX_UPLOAD_SIZE_MB`, `ALLOWED_UPLOAD_EXTENSIONS`, `ALLOWED_UPLOAD_CONTENT_TYPES`, `UPLOAD_SIGNING_KEY` |
| Email | `MAIL_HOST`, `MAIL_PORT`, `MAIL_USERNAME`, `MAIL_PASSWORD`, `MAIL_FROM`, `MAIL_FROM_NAME`, `SMTP_USE_TLS`, `EMAIL_TEMPLATE_DIR` |
| OTP | `OTP_LENGTH`, `OTP_EXPIRY_MINUTES`, `OTP_HASH_SECRET`, `DUMMY_OTP`, `REQUIRE_EMAIL_VERIFIED_FOR_LOGIN` |
| Logging | `LOG_DIR`, `LOG_FILENAME`, `LOG_LEVEL`, `LOG_TO_CONSOLE`, `LOG_MAX_BYTES`, `LOG_BACKUP_COUNT` |

### CSV Upload / Calling Batch Defaults

| Variable | Purpose |
|---|---|
| `UPLOAD_MAX_ATTEMPTS` | Maximum call attempts per customer in a batch (default 5) |
| `UPLOAD_RETRY_AFTER_MINUTES` | Minutes before retrying a call attempt (default 1440) |
| `UPLOAD_CALLING_START_TIME` | Daily calling window start (default 09:00) |
| `UPLOAD_CALLING_END_TIME` | Daily calling window end (default 17:00) |
| `UPLOAD_SOURCE_BASE_DIR` | Base directory for source files |
| `UPLOAD_MAX_FILE_SIZE_MB` | Maximum CSV file size in MB (default 10) |
| `UPLOAD_ERROR_PAGE_SIZE` | Error records per page (default 10) |

### Application Timezone

| Variable | Purpose |
|---|---|
| `APP_TIMEZONE` | Timezone used for application date and time handling (default Asia/Kolkata) |

## Database Migrations

For a new database, start PostgreSQL, then apply the two-revision baseline:

```powershell
.\devenv\Scripts\alembic.exe upgrade head
```

Alembic reads the database URL from the `DB_*` variables in `.env` (optionally overridden by `DATABASE_URL`). If the target database is missing, Alembic connects to the `postgres` maintenance database and creates it. The configured PostgreSQL user needs permission to connect to `postgres` and create databases for this step.

Databases already initialized with an earlier revision chain or the lookup-based project baseline need a separate upgrade path to retain their data. Use the two-revision baseline only for fresh databases.

To create a new revision after a model change:

```powershell
.\devenv\Scripts\alembic.exe revision --autogenerate -m "describe the change"
```

Review generated migrations before applying them to a shared database.

## Running the API

With the virtual environment activated:

```powershell
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

Or run the local executable directly:

```powershell
.\devenv\Scripts\uvicorn.exe app.main:app --host 0.0.0.0 --port 8000
```

The API is then available at `http://localhost:8000`. If `ROOT_PATH` is configured for a reverse proxy, include that prefix in the external URL.

## API Documentation

- Swagger UI: `/docs`
- ReDoc: `/redoc`
- OpenAPI JSON: `/openapi.json`

When `ROOT_PATH` is set, the proxy should expose the documentation URLs under that prefix.

With `ROOT_PATH=/avance`, the external base URL for every API route is `https://<your-host>/avance/api/v1`. Set that base URL once in the frontend API client. For example, the admin check uses `POST /avance/api/v1/auth/check-admin-user`, and Exotel status callbacks use `POST /avance/api/v1/webhooks/exotel/status`. Configure the reverse proxy to forward the same prefix and update any existing webhook URLs when deploying the change.

## API Reference

The paths below are relative to `/avance/api/v1` for this deployment.

### Health

| Method | Path | Access |
|---|---|---|
| `POST` | `/health/check` | Public |

### Authentication

| Method | Path | Access |
|---|---|---|
| `POST` | `/auth/admin-register` | Public |
| `POST` | `/auth/user-register` | Admin |
| `POST` | `/auth/login` | Public |
| `POST` | `/auth/forgot-password` | Public |
| `POST` | `/auth/reset-password` | Public (requires valid OTP) |
| `POST` | `/auth/check-admin-user` | Public |
| `POST` | `/auth/logout` | Authenticated |

Protected requests use:

```http
Authorization: Bearer <access_token>
```

### Users

| Method | Path | Access |
|---|---|---|
| `POST` | `/users/create-user` | Admin |
| `POST` | `/users/update-user` | Admin |
| `POST` | `/users/delete-user` | Admin |
| `POST` | `/users/get-user-by-id` | Admin |
| `POST` | `/users/list-users` | Admin |
| `POST` | `/users/check-user-name` | Admin |

### Lookups and Audit Logs

| Method | Path | Access |
|---|---|---|
| `POST` | `/lookups/fetch-values` | Authenticated |
| `POST` | `/lookups/fetch-types` | Authenticated |
| `POST` | `/audit-logs/` | Admin |

Lookup request:

```json
{
  "lookup_type": "USER_ROLE"
}
```

### Uploads

| Method | Path | Access |
|---|---|---|
| `POST` | `/upload/upload-customers` | Authenticated |

Accepts a CSV or Excel file as multipart form data. Send an optional `property_project_id` from the active property project list to assign it to the new batch.

- Each accepted submission creates its own batch and stores its source in a separate batch directory. The same filename, compared case-insensitively, cannot be uploaded twice for the same active property project; the same filename remains valid for a different project. A batch with valid leads starts in `DRAFT`. An upload containing only rejected rows is saved as `STOPPED` for review.
- A matching normalized primary phone reuses the existing customer record and leaves its saved details intact. A `NEW` lead is created unless the customer already has an active lead for the selected property project.
- If that customer already has an active lead in any batch for the selected property project, the row is skipped rather than saved as an error. The upload summary reports these rows as `skipped_duplicates`, and the batch stores the count in `skipped_records`.
- Each batch accepts one lead per customer. With a selected project, repeated customers are counted as skipped duplicates; without a selected project, a repeated customer within the same batch is saved to `customer_details_error`. Other invalid rows are always saved to the error table and returned in the upload response.

### Leads

| Method | Path | Access |
|---|---|---|
| `POST` | `/leads/search-leads` | Admin |
| `POST` | `/leads/list-all-leads` | Admin |

`search-leads` returns leads **paginated** (newest first) and accepts the optional filters below, combining them with `AND`; `list-all-leads` is the paged "get every lead" entry point (no filters — page through the full set with `page`/`limit`). Either accepts an empty body (`search-leads` then returns the first page with no filters applied):

```json
{
  "search": "interested",
  "customer_id": "CUST-001",
  "first_name": "Asha",
  "last_name": "Sharma",
  "phone_number": "98765",
  "calling_batch_id": 3,
  "status_id": 10,
  "property_project_id": 42
}
```

Both endpoints accept `page` and `limit`. The `list-all-leads` endpoint also accepts `search` and `status_id`.

- `search` is a partial, case-insensitive match against lead notes and customer id.
- `first_name`, `last_name` and `phone_number` are matched against the related `customer_details` row, which is joined in only when one of them is supplied.
- `customer_id`, `calling_batch_id`, and `status_id` are exact matches against the lead row. `property_project_id` matches the lead's calling batch.

Soft-deleted leads are never returned. Each `LeadResponse` includes `status_code`, batch and customer details, and the batch's `property_project_id`, `property_project_code`, and `property_project_name` when assigned. Both endpoints return the newest lead first.

Display the lead status and CRM handoff as separate columns. On `/leads/search-leads` read each lead from `data.items`. On `/leads/list-all-leads` read each lead from `data.leads.items`. Each item includes `crm_handoff_status` with `Pending`, `Delivered`, `Failed`, or `null` when there is no handoff. For example:

```json
{
  "lead_id": 125,
  "status_code": "Interested",
  "crm_handoff_status": "Pending"
}
```

Use `status_code` as the lead's display label. For machine-readable lead status, match `status_id` to the `LEAD_STATUS` lookup. Display a dash for a null CRM handoff. The CRM payload is kept on the backend.

### Calling Batches

| Method | Path | Access |
|---|---|---|
| `POST` | `/calling-batches/update-calling-batch` | Admin |
| `POST` | `/calling-batches/delete-calling-batch` | Admin |
| `POST` | `/calling-batches/get-calling-batch-by-name` | Admin |
| `POST` | `/calling-batches/get-calling-batch-by-id` | Admin |
| `POST` | `/calling-batches/list-calling-batch` | Admin |
| `POST` | `/calling-batches/list-calling-batch-names` | Admin |
| `POST` | `/calling-batches/get-batch-records-by-name` | Admin |
| `POST` | `/calling-batches/list-error-records` | Admin |
| `POST` | `/calling-batches/reprocess-error-record` | Admin |

Batch details include the project ID, code, name, and `property_project_locked`. Edit the project only when `status_code` is `DRAFT` and `property_project_locked` is false. The update API accepts `property_project_id` and the `READY` status together in one request for a Draft batch. Once the batch reaches Ready, moving it back to Draft does not unlock the project. The batch list API accepts `property_project_id` as an exact-match filter.

Only a `DRAFT` batch can be deleted; other statuses return `409 Conflict`. Deletion soft-deletes the batch, its active leads, and its unresolved error rows in one transaction. A customer created by that batch is also soft-deleted only when it has no active lead outside the batch. Reused and otherwise shared customers are preserved.

Batch records are listed through the batch's leads, so customers reused from another batch appear in both. Reprocessing a rejected row follows the same customer and lead rules. A successful repair removes the error from the batch's active errors, updates its counters, and returns an all-error batch to `DRAFT` when it gains its first valid lead.

### Property Projects

| Method | Path | Access |
|---|---|---|
| `POST` | `/property-projects/create-property-project` | Admin |
| `POST` | `/property-projects/update-property-project` | Admin |
| `POST` | `/property-projects/delete-property-project` | Admin |
| `POST` | `/property-projects/get-property-project-by-id` | Admin |
| `POST` | `/property-projects/list-property-projects` | Authenticated |

Create with `project_code`, `project_name`, and `locality`. The code is unique, normalized to uppercase, and stays fixed after creation. Update accepts `property_project_id` and any of `project_name`, `locality`, or `is_active`. Delete and get-by-ID accept `property_project_id`. Deletion deactivates the project and preserves its references on historical batches and leads. An admin can reactivate it with `is_active: true`.

List accepts `page`, `limit`, and `search`; read projects from `data.items`. The upload dropdown uses the active-only default. Admins can send `include_inactive: true` for the management screen.

### Calls

| Method | Path | Access |
|---|---|---|
| `POST` | `/calls/calls-list` | Authenticated |

Returns call logs grouped by customer.

#### Exotel keypad outcomes

- **1 (Interested)** sets the call outcome and lead status to `INTERESTED` and saves a pending CRM handoff.
- **2 (Not interested)** sets the call outcome and lead status to `NOT_INTERESTED`.
- Both choices end automatic retries for the lead. Without a valid choice, eligible attempts continue within the batch calling window and the lead becomes `NO_RESPONSE` when it reaches its attempt limit. Provider statuses such as `BUSY` and `NO_ANSWER` remain in the call history.

The Exotel webhook saves the interested outcome and its CRM handoff in one database transaction. Repeated callbacks do not create another handoff for the same lead. A customer interested in separate batches can have a handoff for each lead.

The pending handoff stores a snapshot of `FirstName`, `MiddleName`, `LastName`, and `PhoneNumber` in a JSON payload. It stays `PENDING` until the client supplies the CRM API and delivery is implemented. The payload can carry additional fields when the contract is available.

### Historical loan, bank, and document data

The operator API no longer mounts the legacy `/loan-applications` or `/banks` routes. Those routes handled loan applications, banks, and document uploads and retrieval. Existing tables, records, and document files are retained. The public `/storage` mount still excludes `/storage/documents`. Retain document backups and historical decryption keys for authorized archival recovery.

### Dashboard

| Method | Path | Access |
|---|---|---|
| `POST` | `/dashboard/get-dashboard-summary` | Authenticated user |
| `POST` | `/reports/call-performance` | Authenticated user |

The dashboard summary accepts optional `start_date` and `end_date` timestamps
(inclusive; default rolling seven days) and returns all-time lead coverage plus
call totals for that window. The call-performance report requires both dates,
`group_by` (`batch` or `agent`), and supports optional `batch_id`,
`agent_user_id`, `page` (default `1`), and `page_size` (default `20`, maximum
`100`).

Both endpoints use the application timezone and the same call timestamp
(`started_at`, falling back to `created_at`) and status/outcome rules. Every
call row in the selected window counts toward total attempts. The attempt
status buckets are answered (`ANSWERED` or `COMPLETED`), no answer
(`NO_ANSWER`), busy/failed (`BUSY`, `FAILED`, or `CANCELED`), and other
statuses (including `IN_PROGRESS` and `RINGING`). Answered calls are then
classified as Interested, Not interested, or `answered_other_or_unclassified`
(including missing and other outcomes). Unassigned calls appear in the report
as `group_name: "Unassigned"` with a null `group_id`.
All dashboard daily series are returned newest date first.
Both retain the existing dashboard access scope: any authenticated user may
read the same database-wide totals; these endpoints do not apply workspace or
per-user data filters.

The generated OpenAPI schema is available at `/openapi.json`. Example request:

```json
{
  "start_date": "2026-09-30T00:00:00",
  "end_date": "2026-10-06T23:59:59",
  "group_by": "agent",
  "page": 1,
  "page_size": 20
}
```

The successful response uses the standard API envelope. Its `data` contains
the requested date range, timezone, pagination metadata, and `items`, each
with `group_id`, `group_name`, `latest_call_at`, `total_call_attempts_count`, `answered`,
`interested`, `not_interested`, `answered_other_or_unclassified`, `no_answer`,
`busy_failed`, and `other` counts. Items are ordered by `latest_call_at`
descending, with group name and ID ascending as stable tie-breakers.

## Testing

Run the test suite from the repository root:

```powershell
pytest -q
```

Compile-check the application with:

```powershell
python -m compileall app
```

## Security Notes

- Keep `.env`, JWT secrets, database credentials, email credentials, and upload-signing keys out of source control.
- Use TLS and strong unique secrets in every non-local environment.
- The application validates bearer tokens and active-user status on protected routes.
- Passwords are never stored or returned in API responses.
- Review audit logs regularly, especially authentication failures, password changes, user changes, and uploads.

## Changelog

- **2026-10-12:** Comprehensive README update reflecting all current features
- **2026-09-30:** Added `POST /api/v1/leads/search-leads` and `POST /api/v1/leads/list-all-leads` (admin, paginated, optional AND-combined filters)
- **2026-09-21:** Added authenticated `POST /api/v1/users/change-password` with current-password verification, password hashing, and audit logging
- **2026-09-21:** Corrected authentication imports and removed the auth-service circular import
- **2026-09-21:** Expanded setup, configuration, migration, endpoint, testing, and security documentation
