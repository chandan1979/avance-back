"""Seed default lookup values.

Revision ID: 002_property_projects_seeds
Revises: 001_property_projects_schema
Create Date: 2026-09-18
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "002_property_projects_seeds"
down_revision = "001_property_projects_schema"
branch_labels = None
depends_on = None

LOOKUPS = {
    "USER_ROLE": [("ADMIN", "Administrator"), ("AGENT", "Agent")],
    "LEAD_STATUS": [
        ("NEW", "New"), ("CALLING", "Calling"), ("INTERESTED", "Interested"),
        ("NOT_INTERESTED", "Not Interested"), ("NO_RESPONSE", "No Response"),
        ("AGENT_FOLLOWUP", "Agent Follow-up"),
        ("APPLICATION_CREATED", "Application Created"), ("CLOSED", "Closed"),
    ],
    "CALL_TYPE": [("AI", "AI Call"), ("AGENT", "Agent Call")],
    "CALL_STATUS": [
        ("ANSWERED", "Answered"), ("NO_ANSWER", "No Answer"),
        ("BUSY", "Busy"), ("FAILED", "Failed"), ("COMPLETED", "Completed"),
        ("IN_PROGRESS", "In Progress"), ("RINGING", "Ringing"),
        ("CANCELED", "Canceled"),
    ],
    # CALL_OUTCOME holds only business outcomes. Whether a call was busy, went
    # unanswered or failed to connect is recorded by CALL_STATUS instead, so
    # those transport states are intentionally not duplicated here.
    "CALL_OUTCOME": [
        ("INTERESTED", "Interested"), ("NOT_INTERESTED", "Not Interested"),
        ("CALLBACK", "Callback"), ("WRONG_NUMBER", "Wrong Number"),
        ("UNCLEAR", "Unclear"), ("TALK_TO_AGENT", "Talk to Agent"),
    ],
    "LOAN_TYPE": [("HOME", "Home Loan")],
    "LOAN_STATUS": [
        ("DRAFT", "Draft"), ("READY", "Ready"), ("SUBMITTED", "Submitted"),
        ("APPROVED", "Approved"), ("REJECTED", "Rejected"),
    ],
    "DOCUMENT_TYPE": [
        ("PAN", "PAN"), ("AADHAAR", "Aadhaar"),
        ("BANK_STATEMENT", "Bank Statement"), ("SALARY_SLIP", "Salary Slip"),
        ("OTHERS", "Others"),
    ],
    "DOCUMENT_STATUS": [
        ("PENDING", "Pending"), ("RECEIVED", "Received"),
        ("VERIFIED", "Verified"), ("REJECTED", "Rejected"),
    ],
    "BANK_SUBMISSION_STATUS": [
        ("READY", "Ready"), ("SUBMITTED", "Submitted"),
        ("PROCESSING", "Processing"), ("APPROVED", "Approved"),
        ("REJECTED", "Rejected"),
    ],
    "GENDER": [("MALE", "Male"), ("FEMALE", "Female"), ("OTHER", "Other")],
    "BATCH_STATUS": [
        ("DRAFT", "Draft"), ("READY", "Ready"), ("RUNNING", "Running"),
        ("COMPLETED", "Completed"), ("STOPPED", "Stopped"),
    ],
}

# Optional descriptions, keyed by (lookup_type, code). Only the values that
# need explaining for a non-developer reading the lookup admin screen.
DESCRIPTIONS: dict[tuple[str, str], str] = {
    ("USER_ROLE", "ADMIN"): "System administrator with full access",
    ("USER_ROLE", "AGENT"): "Call center agent with limited permissions",
    ("LEAD_STATUS", "NEW"): "Recently uploaded lead, not yet contacted",
    ("LEAD_STATUS", "CALLING"): "Currently in the calling process",
    ("LEAD_STATUS", "INTERESTED"): "Customer expressed interest in loan products",
    ("LEAD_STATUS", "NOT_INTERESTED"): "Customer declined loan products",
    ("LEAD_STATUS", "NO_RESPONSE"): "No answer after maximum call attempts",
    ("LEAD_STATUS", "AGENT_FOLLOWUP"): "Requires human agent follow-up",
    ("LEAD_STATUS", "APPLICATION_CREATED"): "Loan application has been created",
    ("LEAD_STATUS", "CLOSED"): "Lead process is complete",
    ("CALL_STATUS", "ANSWERED"): "Call was answered by customer",
    ("CALL_STATUS", "NO_ANSWER"): "Call rang but no answer",
    ("CALL_STATUS", "BUSY"): "Customer line was busy",
    ("CALL_STATUS", "FAILED"): "Call failed due to technical issues",
    ("CALL_STATUS", "COMPLETED"): "Call finished successfully",
    ("CALL_STATUS", "IN_PROGRESS"): "Call is currently in progress",
    ("CALL_STATUS", "RINGING"): "Call is ringing, waiting for answer",
    ("CALL_STATUS", "CANCELED"): "Call was canceled before connection",
    ("LOAN_TYPE", "HOME"): "Mortgage or home equity loan",
    ("DOCUMENT_TYPE", "PAN"): "Permanent Account Number card",
    ("DOCUMENT_TYPE", "AADHAAR"): "Aadhaar identification card",
    ("DOCUMENT_TYPE", "BANK_STATEMENT"): "Recent bank statement",
    ("DOCUMENT_TYPE", "SALARY_SLIP"): "Salary slip or pay stub",
    ("GENDER", "MALE"): "Male gender",
    ("GENDER", "FEMALE"): "Female gender",
    ("GENDER", "OTHER"): "Other gender identity",
    ("BATCH_STATUS", "DRAFT"): "Batch created but not yet activated",
    ("BATCH_STATUS", "READY"): "Batch ready for processing",
    ("BATCH_STATUS", "RUNNING"): "Batch currently being processed",
    ("BATCH_STATUS", "COMPLETED"): "All records in batch processed",
    ("BATCH_STATUS", "STOPPED"): "Batch processing was manually stopped",
    ("CALL_OUTCOME", "UNCLEAR"): (
        "The caller did not choose an option, so their intent could not be "
        "determined."
    ),
    ("CALL_OUTCOME", "WRONG_NUMBER"): (
        "The number dialled does not belong to the intended customer."
    ),
    ("CALL_OUTCOME", "TALK_TO_AGENT"): (
        "Customer requested an immediate connection to a human agent."
    ),
    ("DOCUMENT_TYPE", "OTHERS"): (
        "Other document type for miscellaneous documents not covered by "
        "predefined types."
    ),
}

PROJECT_EXAMPLES = (
    ("EXAMPLE_KOKAPET", "Example Project (Kokapet)", "Kokapet"),
    ("EXAMPLE_TELLAPUR", "Example Project (Tellapur)", "Tellapur"),
)

PROPERTY_PROJECTS = sa.table(
    "property_projects",
    sa.column("project_code", sa.String(50)),
    sa.column("project_name", sa.String(150)),
    sa.column("locality", sa.String(100)),
    sa.column("is_active", sa.Boolean()),
)


def upgrade() -> None:
    table = sa.table(
        "lookup_values",
        sa.column("lookup_type", sa.String(50)),
        sa.column("code", sa.String(50)),
        sa.column("lookup_name", sa.String(100)),
        sa.column("description", sa.Text()),
        sa.column("display_order", sa.Integer()),
        sa.column("is_active", sa.Boolean()),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    rows = []
    for lookup_type, values in LOOKUPS.items():
        for order, (code, name) in enumerate(values, start=1):
            rows.append({
                "lookup_type": lookup_type,
                "code": code,
                "lookup_name": name,
                "description": DESCRIPTIONS.get((lookup_type, code)),
                "display_order": order,
                "is_active": True,
            })
    stmt = postgresql.insert(table).values(rows).on_conflict_do_update(
        index_elements=["lookup_type", "code"],
        set_=dict(
            lookup_name=sa.text("excluded.lookup_name"),
            description=sa.text("excluded.description"),
            display_order=sa.text("excluded.display_order"),
            is_active=sa.text("excluded.is_active"),
            updated_at=sa.text("CURRENT_TIMESTAMP"),
        ),
    )
    op.execute(stmt)
    op.bulk_insert(PROPERTY_PROJECTS, [
        {"project_code": code, "project_name": name, "locality": locality, "is_active": False}
        for code, name, locality in PROJECT_EXAMPLES
    ])


def downgrade() -> None:
    op.execute(
        sa.delete(PROPERTY_PROJECTS).where(
            PROPERTY_PROJECTS.c.project_code.in_([code for code, _, _ in PROJECT_EXAMPLES])
        )
    )
    table = sa.table(
        "lookup_values",
        sa.column("lookup_type", sa.String(50)),
        sa.column("code", sa.String(50)),
    )
    # Delete only the codes this revision seeded. An earlier version deleted
    # every row of each type, which would also wipe values an operator added
    # through the lookup admin API.
    for lookup_type, values in LOOKUPS.items():
        codes = [code for code, _name in values]
        op.execute(
            sa.delete(table).where(
                table.c.lookup_type == lookup_type,
                table.c.code.in_(codes),
            )
        )
