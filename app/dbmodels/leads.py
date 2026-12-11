from __future__ import annotations

from decimal import Decimal
from typing import Optional, TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.dbmodels.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.dbmodels.lookup_values import LookupValue
    from app.dbmodels.calling_batches import CallingBatch
    from app.dbmodels.customer_details import CustomerDetail
    from app.dbmodels.users import User


class Lead(Base, TimestampMixin):
    """A sales lead created from a calling-batch customer.

    The property project comes from the calling batch. ``requested_amount``
    is optional for CSV imports; the DB check constraint
    ``ck_leads_requested_amount_positive`` only enforces a positive amount
    when a value is supplied.
    """

    __tablename__ = "leads"

    lead_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True, index=True)

    customer_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("customer_details.customer_id", name="fk_leads_customer_id_customers"),
        nullable=False,
        index=True,
    )
    calling_batch_id: Mapped[Optional[int]] = mapped_column(
        BigInteger,
        ForeignKey("calling_batches.batch_id", name="fk_leads_calling_batch_id_calling_batches", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    requested_amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 2), nullable=True)
    status_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("lookup_values.lookup_id", name="fk_leads_status_id_lookup_values"),
        nullable=False,
        index=True,
    )
    assigned_agent_id: Mapped[Optional[int]] = mapped_column(
        BigInteger,
        ForeignKey("users.user_id", name="fk_leads_assigned_agent_id_users", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    customer: Mapped[Optional["CustomerDetail"]] = relationship(
        foreign_keys=[customer_id], lazy="selectin"
    )
    calling_batch: Mapped[Optional["CallingBatch"]] = relationship(
        foreign_keys=[calling_batch_id], lazy="selectin"
    )
    status: Mapped[Optional["LookupValue"]] = relationship(
        foreign_keys=[status_id], lazy="selectin"
    )
    assigned_agent: Mapped[Optional["User"]] = relationship(
        foreign_keys=[assigned_agent_id], lazy="selectin"
    )

    __table_args__ = (
        Index("ix_leads_customer_id", "customer_id"),
        Index("ix_leads_calling_batch_id", "calling_batch_id"),
        Index("ix_leads_status_id", "status_id"),
        CheckConstraint("requested_amount > 0", name="ck_leads_requested_amount_positive"),
    )
