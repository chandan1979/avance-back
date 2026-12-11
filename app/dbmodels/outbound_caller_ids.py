"""Approved Exotel caller IDs available for calling batches."""

from sqlalchemy import BigInteger, Boolean, String, true
from sqlalchemy.orm import Mapped, mapped_column

from app.dbmodels.base import Base


class OutboundCallerId(Base):
    __tablename__ = "outbound_caller_ids"

    outbound_caller_id_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    phone_number: Mapped[str] = mapped_column(String(16), nullable=False, unique=True)
    label: Mapped[str | None] = mapped_column(String(100))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=true())
