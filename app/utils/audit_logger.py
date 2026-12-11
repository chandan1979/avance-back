from __future__ import annotations

from datetime import UTC, datetime
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.configurations.database import async_session_factory
from app.dbmodels.audit_logs import AuditLog
from app.utils.logger import get_logger

logger = get_logger(__name__)


async def create_audit_log(
    db: AsyncSession,
    *,
    action: str,
    actor_user_id: Optional[int] = None,
    target_type: Optional[str] = None,
    target_id: Optional[int] = None,
    details: Optional[str] = None,
    is_success: bool = True,
) -> AuditLog:
    """Add an audit row to the caller's session and flush it.

    Shares the caller's session, so the audit row commits or rolls back with
    the operation it describes. Use this for auditing a write; :func:`log_audit`
    opens its own session and is only for events raised outside a transaction.
    """
    audit = AuditLog(
        actor_user_id=actor_user_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        details=details,
        is_success=is_success,
    )
    db.add(audit)
    await db.flush()
    return audit


async def log_audit(
    action: str,
    actor_user_id: Optional[int] = None,
    target_type: Optional[str] = None,
    target_id: Optional[int] = None,
    details: Optional[str] = None,
    is_success: bool = True,
) -> None:
    session_factory: async_sessionmaker = async_session_factory
    async with session_factory() as session:
        try:
            audit = AuditLog(
                actor_user_id=actor_user_id,
                action=action,
                target_type=target_type,
                target_id=target_id,
                details=details,
                is_success=is_success,
            )
            session.add(audit)
            await session.commit()
        except Exception as exc:
            logger.exception("audit_log failed action=%s error=%s", action, exc)
            await session.rollback()
