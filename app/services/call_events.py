"""Fan out committed PostgreSQL call updates to local SSE subscribers."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from contextlib import contextmanager

import asyncpg
from fastapi.encoders import jsonable_encoder
from sqlalchemy import or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import aliased

from app.configurations.database import async_session_factory
from app.configurations.settings import get_settings
from app.dbmodels.calls import Call
from app.dbmodels.lookup_values import LookupValue
from app.dbmodels.user_leads import UserLead
from app.dbmodels.users import User
from app.utils.logger import get_logger

logger = get_logger(__name__)
_CHANNEL = "homeapp_call_updates"
_MAX_PENDING_CALLS = 1024
_CALLS_PER_READ = 100


async def _authorized_updates(call_ids: set[int], user_ids: set[int]) -> list[dict]:
    call_status = aliased(LookupValue)
    outcome = aliased(LookupValue)
    role = aliased(LookupValue)
    assigned = select(UserLead.lead_id).where(
        UserLead.user_id == User.user_id, UserLead.lead_id == Call.lead_id
    ).exists()
    statement = (
        select(
            User.user_id, Call.call_id, Call.lead_id, Call.calling_batch_id,
            Call.attempt_number, Call.started_at, Call.ended_at, Call.duration_seconds,
            Call.call_status_id, Call.call_outcome_id, Call.status_version,
            call_status.code.label("call_status_code"),
            call_status.lookup_name.label("call_status"),
            outcome.lookup_name.label("call_outcome"),
        )
        .select_from(Call)
        .join(User, User.user_id.in_(user_ids))
        .join(role, role.lookup_id == User.role_id)
        .join(call_status, call_status.lookup_id == Call.call_status_id)
        .outerjoin(outcome, outcome.lookup_id == Call.call_outcome_id)
        .where(
            Call.call_id.in_(call_ids), Call.deleted_at.is_(None), User.is_active.is_(True),
            or_(role.code == "ADMIN", assigned),
        )
    )
    async with async_session_factory() as db:
        return [dict(row) for row in (await db.execute(statement)).mappings()]


class CallEvents:
    def __init__(self) -> None:
        self.ready = False
        self._subscribers: dict[asyncio.Queue[str | None], int] = {}
        self._pending: set[int] = set()
        self._wake = asyncio.Event()

    @contextmanager
    def subscribe(self, user_id: int) -> Iterator[asyncio.Queue[str | None]]:
        queue: asyncio.Queue[str | None] = asyncio.Queue(maxsize=128)
        if self.ready:
            self._subscribers[queue] = user_id
        else:
            queue.put_nowait(None)
        try:
            yield queue
        finally:
            self._subscribers.pop(queue, None)

    def _disconnect(self, queue: asyncio.Queue[str | None]) -> None:
        self._subscribers.pop(queue, None)
        while not queue.empty():
            queue.get_nowait()
        queue.put_nowait(None)

    def _notify(self, _connection: asyncpg.Connection, _pid: int, _channel: str, payload: str) -> None:
        if not self._subscribers:
            return
        try:
            call_id = int(payload)
        except ValueError:
            return
        self._pending.add(call_id)
        if len(self._pending) > _MAX_PENDING_CALLS:
            for queue in tuple(self._subscribers):
                self._disconnect(queue)
            self._pending.clear()
        self._wake.set()

    async def _broadcast(self, call_ids: set[int]) -> None:
        subscribers: dict[int, list[asyncio.Queue[str | None]]] = {}
        for queue, user_id in self._subscribers.items():
            subscribers.setdefault(user_id, []).append(queue)
        if not subscribers:
            return
        frames: dict[int, str] = {}
        for row in await _authorized_updates(call_ids, set(subscribers)):
            user_id = row.pop("user_id")
            call_id = row["call_id"]
            if call_id not in frames:
                frames[call_id] = f"event: call-status\ndata: {json.dumps(jsonable_encoder(row))}\n\n"
            for queue in subscribers[user_id]:
                if queue not in self._subscribers:
                    continue
                if queue.full():
                    self._disconnect(queue)
                else:
                    queue.put_nowait(frames[call_id])

    async def listen(self) -> None:
        settings = get_settings()
        while True:
            connection = None
            disconnected = asyncio.Event()
            try:
                connection = await asyncpg.connect(
                    host=settings.db_host,
                    port=settings.db_port,
                    user=settings.db_user,
                    password=settings.db_password,
                    database=settings.db_name,
                    timeout=5,
                    command_timeout=5,
                )
                def on_disconnect(_: asyncpg.Connection) -> None:
                    disconnected.set()
                    self._wake.set()

                connection.add_termination_listener(on_disconnect)
                await connection.add_listener(_CHANNEL, self._notify)
                self.ready = not connection.is_closed()
                while self.ready and not disconnected.is_set():
                    await self._wake.wait()
                    self._wake.clear()
                    while self._pending and not disconnected.is_set():
                        call_ids = {self._pending.pop() for _ in range(min(_CALLS_PER_READ, len(self._pending)))}
                        await self._broadcast(call_ids)
                logger.warning("Call update listener disconnected")
            except (asyncpg.PostgresError, SQLAlchemyError, OSError, TimeoutError):
                logger.warning("Call update listener unavailable")
            finally:
                self.ready = False
                self._pending.clear()
                for queue in tuple(self._subscribers):
                    self._disconnect(queue)
                if connection is not None and not connection.is_closed():
                    connection.terminate()
            await asyncio.sleep(2)
