from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Optional, TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.dbmodels.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.dbmodels.lookup_values import LookupValue
    from app.dbmodels.calling_batches import CallingBatch
    from app.dbmodels.customer_details import CustomerDetail
    from app.dbmodels.leads import Lead
    from app.dbmodels.users import User


class Call(Base, TimestampMixin):
    """A single outbound/inbound call attempt against a customer/lead."""

    __tablename__ = "calls"

    call_id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, autoincrement=True, index=True
    )

    customer_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("customer_details.customer_id", name="fk_calls_customer_id_customer_details"),
        nullable=False,
        index=True,
    )

    lead_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("leads.lead_id", name="fk_calls_lead_id_leads"),
        nullable=False,
        index=True,
    )

    calling_batch_id: Mapped[Optional[int]] = mapped_column(
        BigInteger,
        ForeignKey("calling_batches.batch_id", name="fk_calls_calling_batch_id_calling_batches", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    call_type_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("lookup_values.lookup_id", name="fk_calls_call_type_id_lookup_values"),
        nullable=False,
        index=True,
    )

    attempt_number: Mapped[int] = mapped_column(BigInteger, nullable=False)

    agent_user_id: Mapped[Optional[int]] = mapped_column(
        BigInteger,
        ForeignKey("users.user_id", name="fk_calls_agent_user_id_users", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    provider_call_id: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)

    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_seconds: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    status_version: Mapped[int] = mapped_column(BigInteger, server_default="0", nullable=False)

    # The column exists in the schema (added in revision 001) and must be
    # mapped here, otherwise
    # ``update(Call).values(call_cost=...)`` fails to compile.
    call_cost: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    call_status_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("lookup_values.lookup_id", name="fk_calls_call_status_id_lookup_values"),
        nullable=False,
        index=True,
    )

    call_outcome_id: Mapped[Optional[int]] = mapped_column(
        BigInteger,
        ForeignKey("lookup_values.lookup_id", name="fk_calls_call_outcome_id_lookup_values"),
        nullable=True,
        index=True,
    )

    ai_intent: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    ai_confidence: Mapped[Optional[Decimal]] = mapped_column(Numeric(5, 4), nullable=True)
    ai_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    recording_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    transcript: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    customer: Mapped[Optional["CustomerDetail"]] = relationship(
        foreign_keys=[customer_id], lazy="selectin"
    )
    lead: Mapped[Optional["Lead"]] = relationship(
        foreign_keys=[lead_id], lazy="selectin"
    )
    calling_batch: Mapped[Optional["CallingBatch"]] = relationship(
        foreign_keys=[calling_batch_id], lazy="selectin"
    )
    call_type: Mapped[Optional["LookupValue"]] = relationship(
        foreign_keys=[call_type_id], lazy="selectin"
    )
    call_status: Mapped[Optional["LookupValue"]] = relationship(
        foreign_keys=[call_status_id], lazy="selectin"
    )
    call_outcome: Mapped[Optional["LookupValue"]] = relationship(
        foreign_keys=[call_outcome_id], lazy="selectin"
    )
    agent: Mapped[Optional["User"]] = relationship(
        foreign_keys=[agent_user_id], lazy="selectin"
    )

    __table_args__ = (
        Index("ix_calls_customer_id", "customer_id"),
        Index("ix_calls_lead_id", "lead_id"),
        Index("ix_calls_provider_call_id", "provider_call_id"),
        UniqueConstraint("provider_call_id", name="uq_calls_provider_call_id"),
        Index("ix_calls_started_at", "started_at"),
        CheckConstraint("attempt_number > 0", name="ck_calls_attempt_number_positive"),
        CheckConstraint(
            "duration_seconds IS NULL OR duration_seconds >= 0",
            name="ck_calls_duration_non_negative",
        ),
        CheckConstraint(
            "ai_confidence IS NULL OR (ai_confidence >= 0 AND ai_confidence <= 1)",
            name="ck_calls_ai_confidence_range",
        ),
    )
