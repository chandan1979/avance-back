from __future__ import annotations

from datetime import datetime
from typing import Optional, TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.dbmodels.base import Base

if TYPE_CHECKING:
    from app.dbmodels.lookup_values import LookupValue
    from app.dbmodels.loan_applications import LoanApplication
    from app.dbmodels.users import User


class LoanDocument(Base):
    """A document uploaded against a loan application.

    Files live on disk under ``storage/documents/<customer_id>_<first_name>/
    <loan_type_name>/``; only the resulting path is persisted in ``file_url``.

    ``document_type_id`` maps to the ``DOCUMENT_TYPE`` lookup (``PAN``,
    ``AADHAAR``, ``BANK_STATEMENT``, ``SALARY_SLIP``); ``status_id`` maps to
    ``DOCUMENT_STATUS`` and defaults to ``PENDING`` when omitted. No field
    beyond the primary key / loan-application FK and the file metadata is
    mandatory — ``document_type_id``, ``status_id``, ``uploaded_by``,
    ``uploaded_at`` and ``notes`` are all nullable so callers can store a
    bare file even when metadata is unknown.
    """

    __tablename__ = "loan_documents"

    document_id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, autoincrement=True, index=True
    )

    loan_application_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey(
            "loan_applications.loan_application_id",
            name="fk_loan_documents_loan_application_id_loan_applications",
            ondelete="CASCADE",
        ),
        nullable=False,
        index=True,
    )

    document_type_id: Mapped[Optional[int]] = mapped_column(
        BigInteger,
        ForeignKey(
            "lookup_values.lookup_id",
            name="fk_loan_documents_document_type_id_lookup_values",
        ),
        nullable=True,
        index=True,
    )

    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_url: Mapped[str] = mapped_column(Text, nullable=False)

    status_id: Mapped[Optional[int]] = mapped_column(
        BigInteger,
        ForeignKey(
            "lookup_values.lookup_id",
            name="fk_loan_documents_status_id_lookup_values",
        ),
        nullable=True,
        index=True,
    )

    uploaded_by: Mapped[Optional[int]] = mapped_column(
        BigInteger,
        ForeignKey("users.user_id", name="fk_loan_documents_uploaded_by_users", ondelete="SET NULL"),
        nullable=True,
    )

    uploaded_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=True
    )

    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    loan_application: Mapped[Optional["LoanApplication"]] = relationship(
        foreign_keys=[loan_application_id], lazy="selectin"
    )
    document_type: Mapped[Optional["LookupValue"]] = relationship(
        foreign_keys=[document_type_id], lazy="selectin"
    )
    status: Mapped[Optional["LookupValue"]] = relationship(
        foreign_keys=[status_id], lazy="selectin"
    )
    uploaded_by_user: Mapped[Optional["User"]] = relationship(
        foreign_keys=[uploaded_by], lazy="selectin"
    )

    __table_args__ = (
        Index("ix_loan_documents_loan_application_id", "loan_application_id"),
        Index("ix_loan_documents_document_type_id", "document_type_id"),
        Index("ix_loan_documents_status_id", "status_id"),
    )
