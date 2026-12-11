from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.configurations.settings import get_settings

settings = get_settings()
database_url = settings.database_url_async

engine = create_async_engine(
    database_url,
    pool_size=settings.db_pool_size,
    max_overflow=settings.db_max_overflow,
    pool_timeout=settings.db_pool_timeout,
    pool_recycle=settings.db_pool_recycle,
    future=True,
)

async_session_factory = async_sessionmaker(
    bind=engine,
    expire_on_commit=False,
    class_=AsyncSession,
)


@asynccontextmanager
async def advisory_lock(key: int) -> AsyncIterator[bool]:
    """Hold a PostgreSQL session-level advisory lock on a dedicated connection.

    Non-blocking: yields ``True`` when the lock was acquired and ``False``
    when another session already holds it (the caller should skip or reject,
    never wait).

    The lock lives on its own pooled connection, deliberately *not* on the
    session doing the work: session-level advisory locks are tied to the
    connection, so Postgres releases them automatically when that connection
    goes away. That gives crash recovery for free -- a runner that dies
    mid-batch frees the lock instantly and the next scheduler tick can
    reclaim its ``RUNNING`` batch. No lease timestamps, no heartbeat.

    Must always be used as ``async with advisory_lock(key) as acquired:``;
    the lock is released (and the connection returned to the pool) on exit.
    """
    async with engine.connect() as conn:
        acquired = bool(
            (
                await conn.execute(
                    text("SELECT pg_try_advisory_lock(:key)"), {"key": key}
                )
            ).scalar()
        )
        try:
            yield acquired
        finally:
            if acquired:
                await conn.execute(
                    text("SELECT pg_advisory_unlock(:key)"), {"key": key}
                )
                await conn.commit()

settings = get_settings()
database_url = settings.database_url_async

engine = create_async_engine(
    database_url,
    pool_size=settings.db_pool_size,
    max_overflow=settings.db_max_overflow,
    pool_timeout=settings.db_pool_timeout,
    pool_recycle=settings.db_pool_recycle,
    future=True,
)

async_session_factory = async_sessionmaker(
    bind=engine,
    expire_on_commit=False,
    class_=AsyncSession,
)


async def get_db() -> AsyncIterator[AsyncSession]:
    async with async_session_factory() as session:
        yield session
