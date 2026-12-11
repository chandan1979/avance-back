from __future__ import annotations

from base64 import urlsafe_b64encode
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from cryptography.fernet import Fernet

from app.configurations.settings import get_settings

settings = get_settings()


def build_fernet(secret: str | None = None) -> Fernet:
    key_source = (secret or settings.aes_secret_key).encode("utf-8")[:32].ljust(32, b"0")
    return Fernet(urlsafe_b64encode(key_source))


def encrypt_text(value: str, secret: str | None = None) -> str:
    return build_fernet(secret).encrypt(value.encode("utf-8")).decode("utf-8")


def decrypt_text(value: str, secret: str | None = None) -> str:
    return build_fernet(secret).decrypt(value.encode("utf-8")).decode("utf-8")


def create_token(subject: str, secret: str, expires_delta: timedelta, token_type: str, email: str | None = None) -> str:
    payload: dict[str, Any] = {
        "sub": subject,
        "user_id": subject,
        "type": token_type,
        "iat": datetime.now(UTC),
        "exp": datetime.now(UTC) + expires_delta,
    }
    if email is not None:
        payload["email"] = email
    return jwt.encode(payload, secret, algorithm="HS256")


def create_access_token(subject: str, email: str | None = None) -> str:
    return create_token(
        subject=subject,
        secret=settings.jwt_secret_key,
        expires_delta=timedelta(days=settings.jwt_access_token_expire_days),
        token_type="access",
        email=email,
    )


def create_refresh_token(subject: str, email: str | None = None) -> str:
    return create_token(
        subject=subject,
        secret=settings.jwt_refresh_secret_key,
        expires_delta=timedelta(days=settings.jwt_refresh_token_expire_days),
        token_type="refresh",
        email=email,
    )
