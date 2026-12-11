"""Record CRM handoffs in the same transaction as an interested outcome."""

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.dbmodels.crm_handoffs import CrmHandoff
from app.dbmodels.customer_details import CustomerDetail


async def queue_crm_handoff(
    db: AsyncSession, *, lead_id: int, customer: CustomerDetail
) -> None:
    """Store the first customer snapshot for this lead. The caller commits it."""
    payload = {
        "FirstName": customer.first_name,
        "MiddleName": customer.middle_name,
        "LastName": customer.last_name,
        "PhoneNumber": customer.primary_phone,
    }
    await db.execute(
        insert(CrmHandoff)
        .values(lead_id=lead_id, payload=payload)
        .on_conflict_do_nothing(constraint="uq_crm_handoffs_lead_id")
    )
