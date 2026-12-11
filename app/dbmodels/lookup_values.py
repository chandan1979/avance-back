from __future__ import annotations

from typing import Optional

from sqlalchemy import BigInteger, Boolean, DateTime, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.dbmodels.base import Base, TimestampMixin


class LookupValue(Base, TimestampMixin):
    __tablename__ = "lookup_values"

    lookup_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True, index=True)
    lookup_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(50), nullable=False)
    lookup_name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    display_order: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
