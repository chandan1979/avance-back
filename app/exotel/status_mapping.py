"""Translate Exotel transport states into application lookup codes."""

from __future__ import annotations

from typing import Final, Optional

from app.utils.constants import CallConstants, LookupConstants


RETRYABLE_LEAD_STATUSES: Final[tuple[str, ...]] = (
    LookupConstants.LEAD_STATUS_NEW,
    LookupConstants.LEAD_STATUS_CALLING,
)


TERMINAL_STATUSES: Final[frozenset[str]] = frozenset(
    {"completed", "busy", "no-answer", "failed", "canceled"}
)

CALL_STATUS_BY_EXOTEL_STATUS: Final[dict[str, str]] = {
    "queued": CallConstants.CALL_STATUS_IN_PROGRESS,
    "ringing": CallConstants.CALL_STATUS_RINGING,
    "in-progress": CallConstants.CALL_STATUS_IN_PROGRESS,
    "completed": CallConstants.CALL_STATUS_COMPLETED,
    "busy": CallConstants.CALL_STATUS_BUSY,
    "no-answer": CallConstants.CALL_STATUS_NO_ANSWER,
    "failed": CallConstants.CALL_STATUS_FAILED,
    "canceled": CallConstants.CALL_STATUS_CANCELED,
}

DTMF_OUTCOME_AND_LEAD_STATUS: Final[dict[str, tuple[str, str]]] = {
    digit: (outcome, lead_status)
    for digit, outcome, lead_status, _spoken in CallConstants.DTMF_MENU
}


def call_status_code(provider_status: str) -> Optional[str]:
    return CALL_STATUS_BY_EXOTEL_STATUS.get(provider_status.strip().lower())


def terminal_default_outcome(provider_status: str) -> Optional[str]:
    if provider_status.strip().lower() in TERMINAL_STATUSES:
        return CallConstants.CALL_OUTCOME_UNCLEAR
    return None


def terminal_default_lead_status(provider_status: str) -> Optional[str]:
    if provider_status.strip().lower() in TERMINAL_STATUSES:
        return LookupConstants.LEAD_STATUS_CALLING
    return None


def dtmf_mapping(digit: str) -> Optional[tuple[str, str]]:
    return DTMF_OUTCOME_AND_LEAD_STATUS.get(digit.strip()[:1])
