from __future__ import annotations

from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Security, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.dbmodels import User
from app.dependencies.database import get_db
from app.configurations.settings import get_settings
from app.utils.logger import get_logger
from app.utils.token_blacklist import is_token_blacklisted
from app.utils.audit_logger import log_audit

settings = get_settings()
logger = get_logger(__name__)
security = HTTPBearer(auto_error=False)


def _decode_token(token: str, secret: str, token_type: str) -> dict:
    try:
        payload = jwt.decode(token, secret, algorithms=["HS256"])
        if payload.get("type") != token_type:
            raise ValueError("Invalid token type")
        return payload
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has expired",
        ) from exc
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
        ) from exc


async def get_current_user(
    db: Annotated[AsyncSession, Depends(get_db)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Security(security)] = None,
) -> User:
    logger.info("Authenticating request...")

    if credentials is None or not credentials.credentials:
        logger.warning("Missing or invalid authorization header")
        await log_audit(
            action="auth",
            target_type="auth",
            details="Missing or invalid authorization header",
            is_success=False,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = credentials.credentials
    try:
        payload = _decode_token(token, settings.jwt_secret_key, "access")
        user_id = int(payload.get("sub"))
    except (ValueError, TypeError) as exc:
        logger.warning("Invalid token payload error=%s", str(exc))
        await log_audit(
            action="auth",
            target_type="auth",
            details=f"Invalid token payload error={str(exc)}",
            is_success=False,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication credentials",
        ) from exc

    if is_token_blacklisted(token):
        logger.warning("Token is blacklisted user_id=%s", user_id)
        await log_audit(
            action="auth",
            actor_user_id=user_id,
            target_type="auth",
            details="Token is blacklisted",
            is_success=False,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has been revoked",
        )

    result = await db.execute(select(User).where(User.user_id == user_id, User.is_active.is_(True)))
    user = result.unique().scalar_one_or_none()
    if user is None:
        logger.warning("User not found or inactive user_id=%s", user_id)
        await log_audit(
            action="auth",
            actor_user_id=user_id,
            target_type="auth",
            details="User not found or inactive",
            is_success=False,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive",
        )
    logger.info("Authenticated user_id=%s", user_id)
    return user


async def get_current_admin_user(
    current_user: Annotated[User, Depends(get_current_user)],
) -> User:
    if current_user.role.code != "ADMIN":
        logger.warning("Admin access denied for user_id=%s", current_user.user_id)
        await log_audit(
            action="auth",
            actor_user_id=current_user.user_id,
            target_type="auth",
            details="Admin access denied",
            is_success=False,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required",
        )
    return current_user


async def get_current_user_id(
    current_user: Annotated[User, Depends(get_current_user)],
) -> int:
    return current_user.user_id
