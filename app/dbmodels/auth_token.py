from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.dbmodels.base import Base


class AuthToken(Base):
    """Issued access/refresh tokens with versions and revocation support.

    Tokens are scoped to a user + device, and each login/refresh bumps the
    ``token_version`` so old versions can be distinguished from the current
    one. Logout marks the current version as ``is_revoked``, without touching
    older versions.
    """

    __tablename__ = "auth_tokens"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.user_id"), nullable=False, index=True
    )

    token_type: Mapped[str] = mapped_column(String(20), nullable=False, index=True)

    access_token_hash: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    refresh_token_hash: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    device_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)

    is_revoked: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=func.true()
    )

    access_token_version: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=1, server_default=func.nextval("auth_token_access_token_version_seq")
    )

    refresh_token_version: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=1, server_default=func.nextval("auth_token_refresh_token_version_seq")
    )

    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=True
    )

    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
