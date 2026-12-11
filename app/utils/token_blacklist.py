from __future__ import annotations

import hashlib
import time
from datetime import UTC, datetime
from threading import Lock
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.dbmodels.auth_token import AuthToken


LOGOUT_ACTION = "logout"


def _utc_now() -> datetime:
    return datetime.now(UTC)


BLACKLIST_ALGORITHM = "sha256"


def _hash_token(token: str, algorithm: str = BLACKLIST_ALGORITHM) -> str:
    if algorithm == "sha256":
        return hashlib.sha256(token.encode("utf-8")).hexdigest()
    return hashlib.sha1(token.encode("utf-8")).hexdigest()


def _store_token_hash(token: str) -> str:
    return _hash_token(token)


def blacklist_token(token: str, ttl_seconds: int = 900) -> None:
    expiry = time.time() + ttl_seconds
    with _blacklist_lock:
        _token_blacklist[_store_token_hash(token)] = expiry
        _cleanup_expired()


def is_token_blacklisted(token: str) -> bool:
    with _blacklist_lock:
        _cleanup_expired()
        return _store_token_hash(token) in _token_blacklist


def _cleanup_expired() -> None:
    now = time.time()
    expired = [token for token, expiry in _token_blacklist.items() if expiry <= now]
    for t in expired:
        try:
            del _token_blacklist[t]
        except KeyError:
            pass


async def revoke_token_in_db(
    db: AsyncSession,
    token: str,
    token_type: str,
    user_id: int,
    *,
    revoked_at: Optional[datetime] = None,
) -> Optional[AuthToken]:
    """Revoke the most recent valid token of the given type for the user.

    This is DB-backed revocation (the access/refresh token itself becomes
    unusable). A short in-memory blacklist is also maintained so that tokens
    already handed to clients can be rejected before their DB row is reached
    during the logout path.
    """
    if revoked_at is None:
        revoked_at = _utc_now()

    latest = await db.scalar(
        select(AuthToken).where(
            AuthToken.user_id == user_id,
            AuthToken.token_type == token_type,
            AuthToken.is_revoked.is_(False),
        ).order_by(AuthToken.id.desc()).limit(1)
    )

    if latest is None:
        return None

    latest.is_revoked = True
    latest.revoked_at = revoked_at
    await db.flush()

    return latest


async def lookup_token_by_hash(
    db: AsyncSession,
    token: str,
    token_type: str,
) -> Optional[AuthToken]:
    token_hash = _hash_token(token)
    row = await db.scalar(
        select(AuthToken).where(
            AuthToken.token_type == token_type,
            ((AuthToken.access_token_hash == token_hash) | (AuthToken.refresh_token_hash == token_hash)),
            AuthToken.is_revoked.is_(False),
        )
    )
    return row


# ---------------------------------------------------------------------------
# In-memory blacklist (short-lived, for tokens that have already been issued
# to clients and must be rejected during the logout path even if their DB row
# has not yet been refreshed).
# ---------------------------------------------------------------------------
_blacklist_lock = Lock()
_token_blacklist: dict[str, float] = {}
