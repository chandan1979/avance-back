from __future__ import annotations

from datetime import date
from typing import Optional, TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    Date,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    func,
    text as sql_text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.dbmodels.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.dbmodels.lookup_values import LookupValue
    from app.dbmodels.calling_batches import CallingBatch


class CustomerDetail(Base, TimestampMixin):
    __tablename__ = "customer_details"

    customer_detail_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True, index=True)

    customer_id: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        server_default=sql_text("gen_customer_id()"),
    )

    batch_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("calling_batches.batch_id"), nullable=False, index=True
    )

    first_name: Mapped[str] = mapped_column(String(100), nullable=False)
    middle_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    last_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    date_of_birth: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    gender_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, ForeignKey("lookup_values.lookup_id"), nullable=True
    )
    pan_number: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    aadhaar_last4: Mapped[Optional[str]] = mapped_column(String(4), nullable=True)
    primary_phone: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    secondary_phone: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    primary_address: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    secondary_address: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    occupation: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)

    gender: Mapped[Optional["LookupValue"]] = relationship(
        foreign_keys=[gender_id], lazy="selectin"
    )
    batch: Mapped[Optional["CallingBatch"]] = relationship(
        foreign_keys=[batch_id], lazy="selectin"
    )

    __table_args__ = (
        Index("ix_customer_details_customer_id", "customer_id"),
        Index("ix_customer_details_batch_id", "batch_id"),
        UniqueConstraint("customer_id", name="uq_customer_details_customer_id"),
    )
