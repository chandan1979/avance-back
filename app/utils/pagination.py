from __future__ import annotations

import math
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession


class BasicPaginationParams(BaseModel):
    """Minimal pagination payload (``page`` / ``limit`` only).

    Use this for list endpoints that must not expose sorting, searching or
    soft-delete flags; the generic CRUD service then falls back to its entity
    defaults (newest first) and only ever returns active rows.
    """

    page: int = Field(default=1, ge=1)
    limit: int = Field(default=20, ge=1, le=100)


class PaginationParams(BaseModel):
    page: int = Field(default=1, ge=1)
    limit: int = Field(default=20, ge=1, le=100)
    sort_by: str | None = None
    sort_order: str = Field(default="desc", pattern="^(asc|desc)$")
    search: str | None = None


class PaginatedResult:
    """Helper to build paginated responses from SQLAlchemy queries."""

    @staticmethod
    def paginate_response(
        items: list[dict],
        total_count: int,
        page: int,
        limit: int,
    ) -> dict:
        """Build a standard paginated response dict."""
        total_pages = max(1, math.ceil(total_count / limit)) if limit > 0 else 1
        return {
            "items": items,
            "pagination": {
                "page": page,
                "limit": limit,
                "total_count": total_count,
                "total_pages": total_pages,
                "has_next": page < total_pages,
                "has_prev": page > 1,
            },
        }

    @staticmethod
    async def get_total_count(db: AsyncSession, query: Select) -> int:
        """Get total count for a query efficiently using a subquery."""
        count_query = select(func.count()).select_from(query.subquery())
        result = await db.execute(count_query)
        return result.scalar() or 0

    @staticmethod
    def apply_pagination(query: Select, page: int, limit: int) -> Select:
        """Apply offset and limit to a query."""
        offset = (page - 1) * limit
        return query.offset(offset).limit(limit)