from __future__ import annotations

from datetime import datetime
from typing import Optional, TYPE_CHECKING

import sqlalchemy as sa
from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, String, Text, Index, func
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.dbmodels.base import Base, TimestampMixin

# if TYPE_CHECKING:
#     from app.dbmodels.users import User


class AuditLog(Base, TimestampMixin):
    __tablename__ = "audit_logs"

    audit_log_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, index=True)
    actor_user_id: Mapped[Optional[int]] = mapped_column(BigInteger, ForeignKey("users.user_id"), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    target_type: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    target_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    is_success: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=sa.true())
    details: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # actor_user: Mapped[Optional["User"]] = relationship(back_populates="audit_logs", foreign_keys="AuditLog.actor_user_id")

    __table_args__ = (
        Index("idx_audit_logs_id", "audit_log_id", unique=False),
        Index("idx_audit_action_ts", "action", "timestamp"),
    )
