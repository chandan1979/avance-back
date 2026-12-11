"""Public callback endpoints used by Exotel voice services."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.configurations.database import get_db
from app.exotel.schemas import ExotelDtmfEvent, ExotelStatusEvent
from app.exotel.security import validate_exotel_webhook
from app.exotel.service import ExotelCallingService
from app.utils.logger import get_logger


logger = get_logger(__name__)
router = APIRouter(prefix="/webhooks/exotel", tags=["Exotel"])


async def _callback_payload(request: Request) -> dict[str, Any]:
    payload: dict[str, Any] = dict(request.query_params)
    payload.pop("token", None)
    content_type = request.headers.get("content-type", "").lower()
    if "application/json" in content_type:
        json_payload = await request.json()
        if isinstance(json_payload, dict):
            payload.update(json_payload)
        return payload

    form = await request.form()
    payload.update(dict(form))
    return payload


@router.get("/health", include_in_schema=False)
async def exotel_webhook_health() -> dict[str, str]:
    """Unauthenticated tunnel reachability check; contains no account data."""
    return {"status": "ok"}


@router.post("/events", response_class=Response, status_code=status.HTTP_200_OK)
async def exotel_event_webhook(
    request: Request,
    token: str = Query(..., min_length=32),
) -> Response:
    """Acknowledge ExoML leg and action events for the upcoming call flow."""
    validate_exotel_webhook(request, token)
    payload = await _callback_payload(request)
    event_type = str(
        payload.get("event_type")
        or payload.get("EventType")
        or payload.get("event_name")
        or "unknown"
    )
    call_id = str(
        payload.get("call_sid")
        or payload.get("CallSid")
        or payload.get("leg_sid")
        or ""
    )
    logger.info(
        "Exotel event webhook received event_type=%s provider_id=%s",
        event_type,
        call_id,
    )
    return Response(status_code=status.HTTP_200_OK)


@router.post("/status", response_class=Response, status_code=status.HTTP_200_OK)
async def exotel_status_webhook(
    request: Request,
    token: str = Query(..., min_length=32),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Acknowledge Exotel answered/terminal status callbacks."""
    validate_exotel_webhook(request, token)
    payload = await _callback_payload(request)
    try:
        event = ExotelStatusEvent.from_payload(payload)
    except ValueError as exc:
        logger.warning("Ignoring malformed Exotel status callback: %s", exc)
        return Response(status_code=status.HTTP_200_OK)
    service = ExotelCallingService(db)
    updated = await service.handle_status(event)
    await db.commit()
    logger.info(
        "Exotel status webhook received call_sid=%s status=%s updated=%s",
        event.provider_call_id,
        event.status,
        updated,
    )
    return Response(status_code=status.HTTP_200_OK)


@router.api_route(
    "/dtmf",
    methods=["GET", "POST"],
    response_class=Response,
    status_code=status.HTTP_200_OK,
    include_in_schema=False,
)
async def exotel_dtmf_webhook(
    request: Request,
    token: str = Query(..., min_length=32),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Receive digits from the Gather -> Passthru step of the Exotel flow."""
    validate_exotel_webhook(request, token)
    payload = await _callback_payload(request)
    try:
        event = ExotelDtmfEvent.from_payload(payload)
    except ValueError as exc:
        logger.warning("Ignoring malformed Exotel DTMF callback: %s", exc)
        return Response(status_code=status.HTTP_200_OK)
    service = ExotelCallingService(db)
    updated = await service.handle_dtmf(event)
    await db.commit()
    logger.info(
        "Exotel DTMF webhook received call_sid=%s digit=%s updated=%s",
        event.provider_call_id,
        event.digit,
        updated,
    )
    return Response(status_code=status.HTTP_200_OK)
