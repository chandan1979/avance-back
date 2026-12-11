"""Create the initial PostgreSQL schema for the calling application.

Revision ID: 001_property_projects_schema
Revises:
Create Date: 2026-09-18
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "001_property_projects_schema"
down_revision = None
branch_labels = None
depends_on = None


def audit_columns():
    return [
        sa.Column("created_by", sa.BigInteger(), nullable=True),
        sa.Column("updated_by", sa.BigInteger(), nullable=True),
        sa.Column("deleted_by", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    ]


def upgrade() -> None:
    op.create_table(
        "lookup_values",
        sa.Column("lookup_id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("lookup_type", sa.String(50), nullable=False),
        sa.Column("code", sa.String(50), nullable=False),
        sa.Column("lookup_name", sa.String(100), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("display_order", sa.Integer(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        *audit_columns(),
        sa.UniqueConstraint("lookup_type", "code", name="uq_lookup_values_type_code"),
    )
    op.create_index("ix_lookup_values_lookup_type", "lookup_values", ["lookup_type"])

    op.create_table(
        "users",
        sa.Column("user_id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("user_name", sa.String(150), nullable=False),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("phone", sa.String(20), nullable=True),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("role_id", sa.BigInteger(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        *audit_columns(),
        sa.ForeignKeyConstraint(["role_id"], ["lookup_values.lookup_id"],
                                name="fk_users_role_id_lookup_values"),
        sa.UniqueConstraint("email", name="uq_users_email"),
    )
    op.create_index("ix_users_role_id", "users", ["role_id"])


    op.create_table(
        "password_reset_tokens",
        sa.Column("token_id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("email", sa.String(255), nullable=False, index=True),
        sa.Column("otp_hash", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("is_used", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


    op.create_table(
        "outbound_caller_ids",
        sa.Column("outbound_caller_id_id", sa.BigInteger(), primary_key=True),
        sa.Column("phone_number", sa.String(16), nullable=False, unique=True),
        sa.Column("label", sa.String(100)),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
    )

    op.create_table(
        "property_projects",
        sa.Column("property_project_id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("project_code", sa.String(50), nullable=False),
        sa.Column("project_name", sa.String(150), nullable=False),
        sa.Column("locality", sa.String(100), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        *audit_columns(),
        sa.UniqueConstraint("project_code", name="uq_property_projects_project_code"),
        sa.CheckConstraint(
            "project_code ~ '^[A-Z0-9][A-Z0-9_-]*$'", name="ck_property_projects_project_code"
        ),
    )

    op.create_table(
        "calling_batches",
        sa.Column("batch_id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("batch_name", sa.String(200), nullable=False),
        sa.Column("source_file", sa.String(255), nullable=False),
        sa.Column("property_project_id", sa.BigInteger(), nullable=True),
        sa.Column("property_project_locked", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("outbound_caller_id_id", sa.BigInteger(), nullable=True),
        sa.Column("max_attempts", sa.Integer(), nullable=True),
        sa.Column("retry_after_minutes", sa.Integer(), nullable=True),
        sa.Column("calling_start_time", sa.Time(), nullable=True),
        sa.Column("calling_end_time", sa.Time(), nullable=True),
        sa.Column("status_id", sa.BigInteger(), nullable=False),
        sa.Column("total_records", sa.Integer(), nullable=True),
        sa.Column("valid_records", sa.Integer(), nullable=True),
        sa.Column("error_records", sa.Integer(), nullable=True),
        sa.Column("skipped_records", sa.Integer(), nullable=False, server_default=sa.text("0")),
        *audit_columns(),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["status_id"], ["lookup_values.lookup_id"],
                                name="fk_calling_batches_status_id_lookup_values"),
        sa.ForeignKeyConstraint(["property_project_id"], ["property_projects.property_project_id"],
                                name="fk_calling_batches_property_project_id"),
        sa.ForeignKeyConstraint(["outbound_caller_id_id"], ["outbound_caller_ids.outbound_caller_id_id"],
                                name="fk_calling_batches_outbound_caller_id"),
    )
    op.create_index("ix_calling_batches_status_id", "calling_batches", ["status_id"])
    op.create_index("ix_calling_batches_property_project_id", "calling_batches", ["property_project_id"])
    op.create_index("ix_calling_batches_outbound_caller_id_id", "calling_batches", ["outbound_caller_id_id"])
    op.execute("""
        CREATE FUNCTION enforce_calling_batch_project_lock() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'UPDATE' THEN
                IF NEW.property_project_id IS DISTINCT FROM OLD.property_project_id
                   AND (OLD.property_project_locked OR NOT EXISTS (
                       SELECT 1 FROM lookup_values
                       WHERE lookup_id = OLD.status_id AND lookup_type = 'BATCH_STATUS'
                         AND code = 'DRAFT'
                   )) THEN
                    RAISE EXCEPTION 'The property project can only be changed before the batch leaves Draft'
                        USING ERRCODE = '23514';
                END IF;
                NEW.property_project_locked := OLD.property_project_locked;
            END IF;

            IF NOT NEW.property_project_locked AND EXISTS (
                SELECT 1 FROM lookup_values
                WHERE lookup_id = NEW.status_id AND lookup_type = 'BATCH_STATUS'
                  AND code IN ('READY', 'RUNNING', 'COMPLETED')
            ) THEN
                NEW.property_project_locked := TRUE;
            END IF;
            RETURN NEW;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER calling_batch_project_lock
        BEFORE INSERT OR UPDATE OF status_id, property_project_id, property_project_locked
        ON calling_batches
        FOR EACH ROW EXECUTE FUNCTION enforce_calling_batch_project_lock()
    """)


    op.execute("CREATE SEQUENCE customers_customer_id_seq")
    op.execute(
        """
        CREATE OR REPLACE FUNCTION gen_customer_id() RETURNS TEXT AS $$
        SELECT 'CUST-' ||
            CASE
                WHEN length(seq_val) < 3
                THEN lpad(seq_val, 3, '0')
                ELSE seq_val
            END
        FROM (
            SELECT nextval('customers_customer_id_seq')::text AS seq_val
        ) s;
        $$ LANGUAGE SQL;
        """
    )
    op.create_table(
        "customer_details",
        sa.Column("customer_detail_id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("batch_id", sa.BigInteger(), nullable=False),
        sa.Column("customer_id", sa.String(50), nullable=False, server_default=sa.func.gen_customer_id()),
        sa.Column("first_name", sa.String(100), nullable=False),
        sa.Column("middle_name", sa.String(100), nullable=True),
        sa.Column("last_name", sa.String(100), nullable=True),
        sa.Column("date_of_birth", sa.Date(), nullable=True),
        sa.Column("gender_id", sa.BigInteger(), nullable=True),
        sa.Column("pan_number", sa.String(20), nullable=True),
        sa.Column("aadhaar_last4", sa.String(4), nullable=True),
        sa.Column("primary_phone", sa.String(20), nullable=False),
        sa.Column("secondary_phone", sa.String(20), nullable=True),
        sa.Column("email", sa.String(255), nullable=True),
        sa.Column("primary_address", sa.String(500), nullable=True),
        sa.Column("secondary_address", sa.String(500), nullable=True),
        sa.Column("occupation", sa.String(100), nullable=True),
        *audit_columns(),
        sa.ForeignKeyConstraint(["gender_id"], ["lookup_values.lookup_id"],
                                name="fk_customer_details_gender_id_lookup_values"),
        sa.ForeignKeyConstraint(["batch_id"], ["calling_batches.batch_id"],
                                        name="fk_customer_details_batch_id_calling_batches"),
        sa.UniqueConstraint("customer_id", name="uq_customer_details_customer_id"),
    )
    op.create_index("ix_customer_details_primary_phone",
                    "customer_details", ["primary_phone"])
    op.create_index("ix_customer_details_batch_id",
                        "customer_details", ["batch_id"])
    op.create_index(
        "uq_customer_details_active_primary_phone",
        "customer_details",
        [sa.text("regexp_replace(primary_phone, '[^0-9]', '', 'g')")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )


    op.create_table(
        "customer_details_error",
        sa.Column("customer_error_detail_id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("batch_id", sa.BigInteger(), nullable=False),
        sa.Column("customer_id", sa.String(50), nullable=False, server_default=sa.func.gen_customer_id()),
        sa.Column("first_name", sa.String(100), nullable=False),
        sa.Column("middle_name", sa.String(100), nullable=True),
        sa.Column("last_name", sa.String(100), nullable=True),
        sa.Column("date_of_birth", sa.Date(), nullable=True),
        sa.Column("gender_id", sa.BigInteger(), nullable=True),
        sa.Column("pan_number", sa.String(20), nullable=True),
        sa.Column("aadhaar_last4", sa.String(4), nullable=True),
        sa.Column("primary_phone", sa.String(20), nullable=False),
        sa.Column("secondary_phone", sa.String(20), nullable=True),
        sa.Column("email", sa.String(255), nullable=True),
        sa.Column("primary_address", sa.String(500), nullable=True),
        sa.Column("secondary_address", sa.String(500), nullable=True),
        sa.Column("occupation", sa.String(100), nullable=True),
        sa.Column("row_number", sa.Integer(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        *audit_columns(),
        sa.ForeignKeyConstraint(["gender_id"], ["lookup_values.lookup_id"],
                                name="fk_customer_details_error_gender_id_lookup_values"),
        sa.ForeignKeyConstraint(["batch_id"], ["calling_batches.batch_id"],
                                        name="fk_customer_details_error_batch_id_calling_batches"),
        sa.UniqueConstraint("customer_id", name="uq_customer_details_error_customer_id"),
    )
    op.create_index("ix_customer_details_error_primary_phone",
                    "customer_details_error", ["primary_phone"])
    op.create_index("ix_customer_details_error_batch_id",
                        "customer_details_error", ["batch_id"])


    op.create_table(
        "leads",
        sa.Column("lead_id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("customer_id", sa.String(50), nullable=False),
        sa.Column("calling_batch_id", sa.BigInteger(), nullable=True),
        sa.Column("requested_amount", sa.Numeric(15, 2), nullable=True),
        sa.Column("status_id", sa.BigInteger(), nullable=False),
        sa.Column("assigned_agent_id", sa.BigInteger(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        *audit_columns(),
        sa.ForeignKeyConstraint(["customer_id"], ["customer_details.customer_id"],
                                name="fk_leads_customer_id_customers"),
        sa.ForeignKeyConstraint(["calling_batch_id"], ["calling_batches.batch_id"],
                                name="fk_leads_calling_batch_id_calling_batches",
                                ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["status_id"], ["lookup_values.lookup_id"],
                                name="fk_leads_status_id_lookup_values"),
        sa.ForeignKeyConstraint(["assigned_agent_id"], ["users.user_id"],
                                name="fk_leads_assigned_agent_id_users",
                                ondelete="SET NULL"),
        sa.CheckConstraint("requested_amount > 0",
                           name="ck_leads_requested_amount_positive"),
    )
    op.create_index("ix_leads_customer_id", "leads", ["customer_id"])
    op.create_index("ix_leads_calling_batch_id", "leads", ["calling_batch_id"])
    op.create_index("ix_leads_status_id", "leads", ["status_id"])
    op.create_index(
        "uq_leads_active_batch_customer",
        "leads",
        ["calling_batch_id", "customer_id"],
        unique=True,
        postgresql_where=sa.text("calling_batch_id IS NOT NULL AND deleted_at IS NULL"),
    )

    op.create_table(
        "user_leads",
        sa.Column("users_lead_id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.BigInteger(), nullable=True),
        sa.Column("lead_id", sa.BigInteger(), nullable=True),
    )

    op.create_table(
        "crm_handoffs",
        sa.Column("handoff_id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("lead_id", sa.BigInteger(), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="PENDING"),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["lead_id"], ["leads.lead_id"], name="fk_crm_handoffs_lead_id"),
        sa.UniqueConstraint("lead_id", name="uq_crm_handoffs_lead_id"),
        sa.CheckConstraint("attempt_count >= 0", name="ck_crm_handoffs_attempt_count"),
        sa.CheckConstraint(
            "status IN ('PENDING', 'DELIVERED', 'FAILED')",
            name="ck_crm_handoffs_status",
        ),
    )
    op.create_index("ix_crm_handoffs_status_next_attempt_at", "crm_handoffs", ["status", "next_attempt_at"])

    op.create_table(
        "calls",
        sa.Column("call_id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("customer_id", sa.String(50), nullable=False),
        sa.Column("lead_id", sa.BigInteger(), nullable=False),
        sa.Column("calling_batch_id", sa.BigInteger(), nullable=True),
        sa.Column("call_type_id", sa.BigInteger(), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("agent_user_id", sa.BigInteger(), nullable=True),
        sa.Column("provider_call_id", sa.String(150), nullable=True),
        sa.Column("provider_rejected", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("exotel_details_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status_version", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_seconds", sa.Integer(), nullable=True),
        sa.Column("call_cost", sa.Float(), nullable=True),
        sa.Column("call_status_id", sa.BigInteger(), nullable=False),
        sa.Column("call_outcome_id", sa.BigInteger(), nullable=True),
        sa.Column("ai_intent", sa.String(100), nullable=True),
        sa.Column("ai_confidence", sa.Numeric(5, 4), nullable=True),
        sa.Column("ai_summary", sa.Text(), nullable=True),
        sa.Column("recording_url", sa.Text(), nullable=True),
        sa.Column("transcript", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        *audit_columns(),
        sa.ForeignKeyConstraint(["customer_id"], ["customer_details.customer_id"],
                                name="fk_calls_customer_id_customer_details"),
        sa.ForeignKeyConstraint(["lead_id"], ["leads.lead_id"],
                                name="fk_calls_lead_id_leads"),
        sa.ForeignKeyConstraint(["calling_batch_id"], ["calling_batches.batch_id"],
                                name="fk_calls_calling_batch_id_calling_batches",
                                ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["call_type_id"], ["lookup_values.lookup_id"],
                                name="fk_calls_call_type_id_lookup_values"),
        sa.ForeignKeyConstraint(["agent_user_id"], ["users.user_id"],
                                name="fk_calls_agent_user_id_users",
                                ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["call_status_id"], ["lookup_values.lookup_id"],
                                name="fk_calls_call_status_id_lookup_values"),
        sa.ForeignKeyConstraint(["call_outcome_id"], ["lookup_values.lookup_id"],
                                name="fk_calls_call_outcome_id_lookup_values"),
        sa.CheckConstraint("attempt_number > 0",
                           name="ck_calls_attempt_number_positive"),
        sa.CheckConstraint(
            "duration_seconds IS NULL OR duration_seconds >= 0",
            name="ck_calls_duration_non_negative"),
        sa.CheckConstraint(
            "ai_confidence IS NULL OR (ai_confidence >= 0 AND ai_confidence <= 1)",
            name="ck_calls_ai_confidence_range"),
    )
    op.create_index("ix_calls_customer_id", "calls", ["customer_id"])
    op.create_index("ix_calls_lead_id", "calls", ["lead_id"])
    op.create_index("ix_calls_provider_call_id", "calls", ["provider_call_id"])
    op.create_index("ix_calls_started_at", "calls", ["started_at"])
    op.create_unique_constraint("uq_calls_provider_call_id", "calls", ["provider_call_id"])
    _create_call_update_triggers()

    op.create_table(
        "loan_applications",
        sa.Column("loan_application_id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("application_number", sa.String(50), nullable=False),
        sa.Column("lead_id", sa.BigInteger(), nullable=True),
        sa.Column("customer_id", sa.String(50), nullable=True),
        sa.Column("agent_user_id", sa.BigInteger(), nullable=True),
        sa.Column("loan_type_id", sa.BigInteger(), nullable=True),
        sa.Column("requested_amount", sa.Numeric(15, 2), nullable=True),
        sa.Column("status_id", sa.BigInteger(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        *audit_columns(),
        sa.ForeignKeyConstraint(["lead_id"], ["leads.lead_id"],
                                name="fk_loan_applications_lead_id_leads"),
        sa.ForeignKeyConstraint(["customer_id"], ["customer_details.customer_id"],
                                name="fk_loan_applications_customer_id_customer_details"),
        sa.ForeignKeyConstraint(["agent_user_id"], ["users.user_id"],
                                name="fk_loan_applications_agent_user_id_users"),
        sa.ForeignKeyConstraint(["loan_type_id"], ["lookup_values.lookup_id"],
                                name="fk_loan_applications_loan_type_id_lookup_values"),
        sa.ForeignKeyConstraint(["status_id"], ["lookup_values.lookup_id"],
                                name="fk_loan_applications_status_id_lookup_values"),
        sa.UniqueConstraint("application_number",
                            name="uq_loan_applications_application_number"),
        sa.CheckConstraint("requested_amount > 0",
                           name="ck_loan_applications_requested_amount_positive"),
    )
    op.create_index("ix_loan_applications_lead_id",
                    "loan_applications", ["lead_id"])
    op.create_index("ix_loan_applications_customer_id",
                    "loan_applications", ["customer_id"])
    op.create_index("ix_loan_applications_status_id",
                    "loan_applications", ["status_id"])

    op.create_table(
        "loan_documents",
        sa.Column("document_id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("loan_application_id", sa.BigInteger(), nullable=False),
        sa.Column("document_type_id", sa.BigInteger(), nullable=True),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("file_url", sa.Text(), nullable=False),
        sa.Column("status_id", sa.BigInteger(), nullable=False),
        sa.Column("uploaded_by", sa.BigInteger(), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False,
                   server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["loan_application_id"], ["loan_applications.loan_application_id"],
            name="fk_loan_documents_loan_application_id_loan_applications",
            ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["document_type_id"], ["lookup_values.lookup_id"],
            name="fk_loan_documents_document_type_id_lookup_values"),
        sa.ForeignKeyConstraint(
            ["status_id"], ["lookup_values.lookup_id"],
            name="fk_loan_documents_status_id_lookup_values"),
        sa.ForeignKeyConstraint(
            ["uploaded_by"], ["users.user_id"],
            name="fk_loan_documents_uploaded_by_users"),
    )
    op.create_index("ix_loan_documents_loan_application_id",
                    "loan_documents", ["loan_application_id"])

    op.create_table(
        "banks",
        sa.Column("bank_id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("bank_name", sa.String(150), nullable=False),
        sa.Column("branch", sa.String(50), nullable=False),
        sa.Column("bank_code", sa.String(50), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        *audit_columns(),
        sa.UniqueConstraint("bank_code", name="uq_banks_bank_code"),
    )
    op.create_index("ix_banks_is_active", "banks", ["is_active"])

    op.create_table(
        "bank_submissions",
        sa.Column("submission_id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("loan_application_id", sa.BigInteger(), nullable=False),
        sa.Column("bank_id", sa.BigInteger(), nullable=False),
        sa.Column("status_id", sa.BigInteger(), nullable=False),
        sa.Column("reference_number", sa.String(100), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("response_message", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        *audit_columns(),
        sa.ForeignKeyConstraint(
            ["loan_application_id"], ["loan_applications.loan_application_id"],
            name="fk_bank_submissions_loan_application_id_loan_applications"),
        sa.ForeignKeyConstraint(
            ["bank_id"], ["banks.bank_id"],
            name="fk_bank_submissions_bank_id_banks"),
        sa.ForeignKeyConstraint(
            ["status_id"], ["lookup_values.lookup_id"],
            name="fk_bank_submissions_status_id_lookup_values"),
    )
    op.create_index("ix_bank_submissions_loan_application_id",
                    "bank_submissions", ["loan_application_id"])
    op.create_index("ix_bank_submissions_bank_id",
                    "bank_submissions", ["bank_id"])
    op.create_index("ix_bank_submissions_status_id",
                    "bank_submissions", ["status_id"])

    op.create_table(
        "audit_logs",
        sa.Column("audit_log_id", sa.BigInteger(), nullable=False),
        sa.Column("actor_user_id", sa.BigInteger(), nullable=True),
        sa.Column("action", sa.String(length=100), nullable=False),
        sa.Column("target_type", sa.String(length=50), nullable=True),
        sa.Column("target_id", sa.BigInteger(), nullable=True),
        sa.Column("timestamp", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("is_success", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("details", sa.Text(), nullable=True),
        *audit_columns(),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.user_id"], ),
        sa.PrimaryKeyConstraint("audit_log_id"),
    )
    op.create_index("ix_audit_logs_actor_user_id", "audit_logs", ["actor_user_id"], unique=False)
    op.create_index("ix_audit_logs_timestamp", "audit_logs", ["timestamp"], unique=False)



def _create_call_update_triggers() -> None:
    op.execute("""
        CREATE FUNCTION notify_homeapp_call_update() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'UPDATE' THEN
                IF (NEW.call_status_id, NEW.call_outcome_id, NEW.started_at, NEW.ended_at,
                    NEW.duration_seconds) IS NOT DISTINCT FROM
                   (OLD.call_status_id, OLD.call_outcome_id, OLD.started_at, OLD.ended_at,
                    OLD.duration_seconds) THEN
                    RETURN NEW;
                END IF;
            END IF;
            PERFORM pg_notify('homeapp_call_updates', NEW.call_id::text);
            RETURN NEW;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER homeapp_call_update
        AFTER INSERT OR UPDATE OF call_status_id, call_outcome_id, started_at, ended_at,
            duration_seconds ON calls
        FOR EACH ROW EXECUTE FUNCTION notify_homeapp_call_update()
    """)
    op.execute("""
        CREATE FUNCTION version_homeapp_call_update() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF (NEW.call_status_id, NEW.call_outcome_id, NEW.started_at, NEW.ended_at,
                NEW.duration_seconds) IS DISTINCT FROM
               (OLD.call_status_id, OLD.call_outcome_id, OLD.started_at, OLD.ended_at,
                OLD.duration_seconds) THEN
                NEW.status_version := OLD.status_version + 1;
            END IF;
            RETURN NEW;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER homeapp_call_status_version
        BEFORE UPDATE OF call_status_id, call_outcome_id, started_at, ended_at, duration_seconds
        ON calls FOR EACH ROW EXECUTE FUNCTION version_homeapp_call_update()
    """)


def downgrade() -> None:
    op.drop_table("audit_logs")
    op.drop_table("bank_submissions")
    op.drop_table("banks")
    op.drop_table("loan_documents")
    op.drop_table("loan_applications")
    op.drop_table("calls")
    op.execute("DROP FUNCTION version_homeapp_call_update()")
    op.execute("DROP FUNCTION notify_homeapp_call_update()")
    op.drop_table("crm_handoffs")
    op.drop_table("user_leads")
    op.drop_table("leads")
    op.drop_table("customer_details_error")
    op.drop_table("customer_details")
    op.execute("DROP FUNCTION gen_customer_id()")
    op.execute("DROP SEQUENCE customers_customer_id_seq")
    op.drop_table("calling_batches")
    op.execute("DROP FUNCTION enforce_calling_batch_project_lock()")
    op.drop_table("property_projects")
    op.drop_table("outbound_caller_ids")
    op.drop_table("password_reset_tokens")
    op.drop_table("users")
    op.drop_table("lookup_values")
    
