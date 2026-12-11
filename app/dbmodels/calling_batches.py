from __future__ import annotations

from datetime import datetime, time
from typing import Optional, TYPE_CHECKING

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, String, Time, false
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.dbmodels.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.dbmodels.lookup_values import LookupValue
    from app.dbmodels.property_projects import PropertyProject


class CallingBatch(Base, TimestampMixin):
    __tablename__ = "calling_batches"

    batch_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True, index=True)

    batch_name: Mapped[str] = mapped_column(String(200), nullable=False)
    source_file: Mapped[str] = mapped_column(String(255), nullable=False)
    property_project_id: Mapped[Optional[int]] = mapped_column(
        BigInteger,
        ForeignKey("property_projects.property_project_id", name="fk_calling_batches_property_project_id"),
        nullable=True, index=True,
    )
    property_project_locked: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false())
    max_attempts: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    retry_after_minutes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    calling_start_time: Mapped[Optional[time]] = mapped_column(Time, nullable=True)
    calling_end_time: Mapped[Optional[time]] = mapped_column(Time, nullable=True)
    total_records: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    valid_records: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    error_records: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    skipped_records: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
    )
    status_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("lookup_values.lookup_id"), nullable=False, index=True
    )
    started_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    status: Mapped[Optional["LookupValue"]] = relationship(
        foreign_keys=[status_id], lazy="selectin"
    )
    property_project: Mapped[Optional["PropertyProject"]] = relationship(
        foreign_keys=[property_project_id], lazy="selectin"
    )
