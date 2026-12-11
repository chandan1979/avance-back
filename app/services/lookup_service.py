from __future__ import annotations

from datetime import UTC, datetime
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.dbmodels.audit_logs import AuditLog
from app.dbmodels.lookup_values import LookupValue
from app.utils.logger import get_logger

logger = get_logger(__name__)


class LookupService:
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

    async def get_lookup_values_by_type(self, lookup_type: str, actor_user_id: Optional[int] = None) -> list[LookupValue]:
        logger.info("Fetching lookup values for type=%s", lookup_type)
        try:
            result = await self.db.execute(
                select(LookupValue)
                .where(LookupValue.lookup_type == lookup_type, LookupValue.is_active.is_(True))
                .order_by(LookupValue.display_order.asc(), LookupValue.lookup_name.asc())
            )
            values = list(result.scalars().unique().all())
            logger.info("Fetched %d lookup values for type=%s", len(values), lookup_type)
            await self._create_audit_log(
                actor_user_id=actor_user_id,
                action="get_lookup_values",
                target_type="lookup_values",
                target_id=None,
                details=f"Fetched {len(values)} lookup values for type={lookup_type} at {datetime.now(UTC).isoformat()}",
                is_success=True,
            )
            await self.db.commit()
            return values
        except Exception as exc:
            logger.exception("get_lookup_values_by_type failed type=%s error=%s", lookup_type, exc)
            await self._create_audit_log(
                actor_user_id=actor_user_id,
                action="get_lookup_values",
                target_type="lookup_values",
                target_id=None,
                details=f"Failed to fetch lookup values for type={lookup_type} error={str(exc)} at {datetime.now(UTC).isoformat()}",
                is_success=False,
            )
            await self.db.commit()
            raise

    async def get_distinct_lookup_types(self, actor_user_id: Optional[int] = None) -> list[str]:
        logger.info("Fetching distinct lookup types")
        try:
            result = await self.db.execute(
                select(LookupValue.lookup_type)
                .where(LookupValue.is_active.is_(True))
                .distinct()
                .order_by(LookupValue.lookup_type.asc())
            )
            types = list(result.scalars().all())
            logger.info("Fetched %d distinct lookup types", len(types))
            await self._create_audit_log(
                actor_user_id=actor_user_id,
                action="get_distinct_lookup_types",
                target_type="lookup_values",
                target_id=None,
                details=f"Fetched {len(types)} distinct lookup types at {datetime.now(UTC).isoformat()}",
                is_success=True,
            )
            await self.db.commit()
            return types
        except Exception as exc:
            logger.exception("get_distinct_lookup_types failed error=%s", exc)
            await self._create_audit_log(
                actor_user_id=actor_user_id,
                action="get_distinct_lookup_types",
                target_type="lookup_values",
                target_id=None,
                details=f"Failed to fetch distinct lookup types error={str(exc)} at {datetime.now(UTC).isoformat()}",
                is_success=False,
            )
            await self.db.commit()
            raise

