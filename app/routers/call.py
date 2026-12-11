from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException, Request, Security, status
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials

from app.configurations.database import async_session_factory
from app.configurations.settings import get_settings
from app.dependencies.auth import _decode_token, get_current_user, security
from app.dependencies.services import get_call_service
from app.schemas.call import ListCallsRequest, ListCallsResponse
from app.services.call_service import CallService
from app.utils.api_response import success_response
from app.utils.logger import get_logger
from app.utils.token_blacklist import is_token_blacklisted

logger = get_logger(__name__)
router = APIRouter(prefix="/calls", tags=["Calls"])


@router.get("/events", response_class=StreamingResponse, summary="Stream live call status changes")
async def call_events(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Security(security),
) -> StreamingResponse:
    """Refresh the list on ready. Merge call-status events by call_id and status_version."""
    async with async_session_factory() as db:
        user = await get_current_user(db, credentials)
        user_id = user.user_id
    assert credentials is not None  # get_current_user requires a bearer token
    token = credentials.credentials
    claims = _decode_token(token, get_settings().jwt_secret_key, "access")
    expires_at = claims.get("exp")
    if not isinstance(expires_at, (int, float)):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Access token has no expiration")

    updates = request.app.state.call_events
    if not updates.ready:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Call updates are unavailable")

    async def stream() -> AsyncIterator[str]:
        with updates.subscribe(user_id) as queue:
            yield "event: ready\ndata: {}\n\n"
            while not is_token_blacklisted(token):
                remaining = expires_at - time.time()
                if remaining <= 0:
                    return
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=min(15, remaining))
                except TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                if event is None or is_token_blacklisted(token) or time.time() >= expires_at:
                    return
                yield event

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


@router.post("/calls-list", response_model=dict, summary="List all call logs grouped by customer")
async def list_calls(
    payload: ListCallsRequest,
    service: CallService = Depends(get_call_service),
    current_user=Depends(get_current_user),
) -> JSONResponse:
    is_admin = getattr(current_user, "role", None) is not None and current_user.role.code == "ADMIN"
    is_admin = getattr(current_user, "role", None) is not None and current_user.role.code == "ADMIN"
    logger.info("API list-calls called actor_user_id=%s limit=%d offset=%d search=%s status_id=%s", current_user.user_id, payload.limit, payload.offset, payload.search, payload.status_id)
    try:
        groups, counts = await service.list_call_logs(payload, actor_user_id=current_user.user_id, is_admin=is_admin)
        logger.info("API list-calls succeeded actor_user_id=%s groups=%d", current_user.user_id, len(groups))
        return success_response(
            message="Call logs fetched successfully",
            data={"counts": counts, "calls": [group.model_dump() for group in groups]},
            status_code=status.HTTP_200_OK,
        )
    except Exception as exc:
        logger.exception("API list-calls failed actor_user_id=%s error=%s", current_user.user_id, exc)
        raise
