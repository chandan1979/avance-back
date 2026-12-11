from __future__ import annotations

from datetime import UTC, datetime
from typing import Optional

from sqlalchemy import select, func, distinct, or_
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import datetime, timedelta
from sqlalchemy.orm import joinedload
from app.dbmodels.users import User
from app.dbmodels.audit_logs import AuditLog
from app.schemas.audit import AuditLogResponse
from app.utils.logger import get_logger
from app.utils.pagination import PaginatedResult

logger = get_logger(__name__)


class AuditService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def _create_audit_log(self, actor_user_id: Optional[int], action: str, target_type: Optional[str] = None, target_id: Optional[int] = None, details: Optional[str] = None, is_success: bool = True) -> None:
        audit = AuditLog(
            actor_user_id=actor_user_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            details=details,
            is_success=is_success,
        )
        self.db.add(audit)

    async def list_target_types(self) -> list[str]:
        """Return distinct target_type values present in audit_logs."""
        logger.info("Listing distinct audit target types")
        try:
            query = select(distinct(AuditLog.target_type)).where(AuditLog.target_type.isnot(None))
            result = await self.db.execute(query)
            types = [row[0] for row in result.all() if row[0]]
            await self.db.commit()
            return types
        except Exception as exc:
            logger.exception("list_target_types failed error=%s", exc)
            await self._create_audit_log(
                actor_user_id=None,
                action="list_target_types",
                target_type="audit_log",
                details=f"Failed to list target types error={str(exc)}",
                is_success=False,
            )
            await self.db.commit()
            raise

    async def list_actions(self, target_type: Optional[str] = None) -> list[str]:
        """Return distinct action values, optionally filtered by target_type."""
        logger.info("Listing distinct audit actions target_type=%s", target_type)
        try:
            query = select(distinct(AuditLog.action))
            if target_type:
                query = query.where(AuditLog.target_type == target_type)
            result = await self.db.execute(query)
            actions = [row[0] for row in result.all() if row[0]]
            await self.db.commit()
            return actions
        except Exception as exc:
            logger.exception("list_actions failed error=%s", exc)
            await self._create_audit_log(
                actor_user_id=None,
                action="list_actions",
                target_type="audit_log",
                details=f"Failed to list actions error={str(exc)}",
                is_success=False,
            )
            await self.db.commit()
            raise

    async def get_filter_options(self) -> dict:
        """Return target_types and actions grouped by target_type in a single call."""
        logger.info("Getting audit filter options")
        try:
            target_types = await self.list_target_types()
            actions_by_target_type: dict[str, list[str]] = {}
            for tt in target_types:
                actions_by_target_type[tt] = await self.list_actions(target_type=tt)
            
            return {
                "target_types": target_types,
                "actions_by_target_type": actions_by_target_type,
            }
        except Exception as exc:
            logger.exception("get_filter_options failed error=%s", exc)
            await self._create_audit_log(
                actor_user_id=None,
                action="get_filter_options",
                target_type="audit_log",
                details=f"Failed to get filter options error={str(exc)}",
                is_success=False,
            )
            await self.db.commit()
            raise

    async def list_audit_logs(
        self,
        limit: int = 50,
        offset: int = 0,
        actor_user_id: Optional[int] = None,
        search: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        target_type: Optional[str] = None,
        action: Optional[str] = None,
    ) -> list[dict]:
        logger.info("Listing audit logs limit=%d offset=%d", limit, offset)
        try:
            base_query = (
                select(AuditLog)
                .order_by(AuditLog.timestamp.desc())
            )

            # Join User table for search filtering
            base_query = base_query.join(User, AuditLog.actor_user_id == User.user_id, isouter=True)

            if search:
                base_query = base_query.where(
                    or_(
                        User.user_name.ilike(f"%{search}%"),
                        User.email.ilike(f"%{search}%")
                        )
                )

            if start_date:
                try:
                    start_dt = datetime.strptime(start_date, "%Y-%m-%d")
                    base_query = base_query.where(AuditLog.timestamp >= start_dt)
                except ValueError:
                    logger.warning("Invalid start_date format: %s", start_date)

            if end_date:
                try:
                    end_dt = datetime.strptime(end_date, "%Y-%m-%d")
                    end_dt = end_dt + timedelta(days=1)
                    base_query = base_query.where(AuditLog.timestamp < end_dt)
                except ValueError:
                    logger.warning("Invalid end_date format: %s", end_date)

            if target_type:
                base_query = base_query.where(AuditLog.target_type == target_type)

            if action:
                base_query = base_query.where(AuditLog.action == action)

            total_count = await PaginatedResult.get_total_count(self.db, base_query)
            paginated_query = PaginatedResult.apply_pagination(base_query, (offset // limit) + 1 if limit > 0 else 1, limit)
            result = await self.db.execute(paginated_query)
            logs = result.unique().scalars().all()

            items = []
            for log in logs:
                # Fetch user details for actor
                actor_user_name = None
                actor_user_email = None
                if log.actor_user_id:
                    from app.dbmodels.users import User as UserModel
                    user_result = await self.db.execute(
                        select(UserModel).where(UserModel.user_id == log.actor_user_id)
                    )
                    user = user_result.scalars().first()
                    if user:
                        actor_user_name = user.user_name
                        actor_user_email = user.email
                items.append({
                    "audit_log_id": log.audit_log_id,
                    "actor_user_id": log.actor_user_id,
                    "actor_user_name": actor_user_name,
                    "actor_user_email": actor_user_email,
                    "action": log.action,
                    "target_type": log.target_type,
                    "target_id": log.target_id,
                    "timestamp": str(log.timestamp) if log.timestamp else None,
                    "details": log.details,
                })

            return items, total_count
        except Exception as exc:
            logger.exception("list_audit_logs failed error=%s", exc)
            await self._create_audit_log(
                actor_user_id=actor_user_id,
                action="list_audit_logs",
                target_type="audit_log",
                target_id=None,
                details=f"Failed to list audit logs error={str(exc)}",
                is_success=False,
            )
            await self.db.commit()
            raise
