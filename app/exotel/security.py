"""Security checks for callbacks sent by Exotel."""

from __future__ import annotations

import ipaddress
import secrets

from fastapi import HTTPException, Request, status

from app.exotel.settings import ExotelSettings, get_exotel_settings


def _request_source_ip(request: Request) -> str:
    forwarded_for = request.headers.get("x-forwarded-for", "")
    if forwarded_for:
        return forwarded_for.split(",", maxsplit=1)[0].strip()
    return request.client.host if request.client else ""


def _ip_is_allowed(source_ip: str, configured_ranges: str) -> bool:
    try:
        address = ipaddress.ip_address(source_ip)
    except ValueError:
        return False

    for raw_range in configured_ranges.split(","):
        candidate = raw_range.strip()
        if not candidate:
            continue
        try:
            network = ipaddress.ip_network(candidate, strict=False)
        except ValueError:
            continue
        if address in network:
            return True
    return False


def validate_exotel_webhook(
    request: Request,
    token: str,
    settings: ExotelSettings | None = None,
) -> None:
    """Fail closed unless the callback has the configured shared secret."""
    config = settings or get_exotel_settings()
    expected_token = config.webhook_secret.get_secret_value().strip()
    if not expected_token or not secrets.compare_digest(token, expected_token):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid Exotel webhook token",
        )

    allowed_ranges = config.webhook_allowed_ips.strip()
    if allowed_ranges and not _ip_is_allowed(
        _request_source_ip(request), allowed_ranges
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Exotel webhook source is not allowed",
        )
