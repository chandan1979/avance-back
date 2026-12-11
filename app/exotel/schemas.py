"""Provider payloads normalized at the Exotel boundary."""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import Any, Optional


def _parse_price(value: Any) -> float | None:
    try:
        price = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return price if isfinite(price) else None


@dataclass(frozen=True)
class ExotelCallResult:
    provider_call_id: str
    status: str

    @classmethod
    def from_response(cls, payload: dict[str, Any]) -> "ExotelCallResult":
        call = payload.get("Call") or payload.get("call") or payload
        if not isinstance(call, dict):
            raise ValueError("Exotel call response does not contain a call object")

        provider_call_id = str(
            call.get("Sid") or call.get("sid") or call.get("CallSid") or ""
        ).strip()
        status = str(call.get("Status") or call.get("status") or "queued").strip()
        if not provider_call_id:
            raise ValueError("Exotel call response is missing its call identifier")
        return cls(provider_call_id=provider_call_id, status=status.lower())


@dataclass(frozen=True)
class ExotelStatusEvent:
    provider_call_id: str
    status: str
    event_type: str
    duration_seconds: Optional[int]
    recording_url: Optional[str]
    price: Optional[float]
    custom_field: Optional[str]

    @staticmethod
    def _integer(value: Any) -> Optional[int]:
        try:
            number = int(value)
        except (TypeError, ValueError, OverflowError):
            return None
        return number if number >= 0 else None

    @classmethod
    def from_call_details(cls, payload: Any, call_sid: str) -> "ExotelStatusEvent":
        call = payload.get("Call") if isinstance(payload, dict) else None
        if not isinstance(call, dict) or call.get("Sid") != call_sid:
            raise ValueError("Exotel call details are missing the requested call")
        details = call.get("Details")
        conversation = details.get("ConversationDuration") if isinstance(details, dict) else None
        return cls.from_payload(
            {**call, "CallSid": call_sid, "ConversationDuration": conversation}
        )

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> "ExotelStatusEvent":
        provider_call_id = str(
            payload.get("CallSid") or payload.get("call_sid") or ""
        ).strip()
        call_status = str(payload.get("Status") or payload.get("status") or "").strip()
        if not provider_call_id or not call_status:
            raise ValueError("Exotel status callback requires CallSid and Status")

        recording_url = str(
            payload.get("RecordingUrl") or payload.get("recording_url") or ""
        ).strip() or None
        custom_field = str(
            payload.get("CustomField") or payload.get("custom_field") or ""
        ).strip() or None
        return cls(
            provider_call_id=provider_call_id,
            status=call_status.lower(),
            event_type=str(
                payload.get("EventType") or payload.get("event_type") or ""
            ).strip().lower(),
            duration_seconds=cls._integer(
                payload.get("ConversationDuration")
                if payload.get("ConversationDuration") not in (None, "")
                else payload.get("Duration")
            ),
            recording_url=recording_url,
            price=_parse_price(payload.get("Price", payload.get("price"))),
            custom_field=custom_field,
        )


@dataclass(frozen=True)
class ExotelDtmfEvent:
    provider_call_id: str
    digit: str
    custom_field: str | None = None

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> "ExotelDtmfEvent":
        provider_call_id = str(
            payload.get("CallSid") or payload.get("call_sid") or ""
        ).strip()
        digit = str(
            payload.get("digits")
            or payload.get("Digits")
            or payload.get("DigitsPressed")
            or ""
        ).strip().strip('"').strip()[:1]
        if not provider_call_id or not digit:
            raise ValueError("Exotel DTMF callback requires CallSid and digits")
        custom_field = str(
            payload.get("CustomField") or payload.get("custom_field") or ""
        ).strip() or None
        return cls(provider_call_id=provider_call_id, digit=digit, custom_field=custom_field)
