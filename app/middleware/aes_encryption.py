from __future__ import annotations

import json
import logging
from typing import Any

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.configurations.settings import get_settings
from app.utils.aes import decrypt_data, encrypt_data
from app.utils.audit_logger import log_audit


logger = logging.getLogger(__name__)


def _merge_payload(existing: Any, decoded: dict[str, Any]) -> dict[str, Any]:
    base: dict[str, Any] = existing if isinstance(existing, dict) else {}
    merged = dict(base)
    merged.update(decoded)
    return merged


def _normalize_path(scope: Scope) -> str:
    settings = get_settings()
    path = str(scope.get("path") or "") or "/"
    scope_root_path = str(scope.get("root_path") or "").strip()
    for prefix in {scope_root_path, (settings.root_path or "").strip()}:
        if not prefix:
            continue
        prefix_norm = "/" + prefix.strip("/")
        if prefix_norm != "/" and path.startswith(prefix_norm + "/"):
            path = path[len(prefix_norm) :] or "/"
            if not path.startswith("/"):
                path = "/" + path
            break
    return path


class AESEncryptionMiddleware:
    """
    ASGI middleware that decrypts encrypted request bodies and encrypts JSON responses.

    Request format (when AES is enabled):
      {"data": "<base64 ciphertext>"}

    Response format (for JSON responses):
      text/plain body containing "<base64 ciphertext>" with header "x-aes-encrypted: 1".
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # Pass through non-HTTP scopes (WebSocket, etc.)
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        settings = get_settings()
        if not settings.aes_encryption_enabled:
            await self.app(scope, receive, send)
            return

        normalized_path = _normalize_path(scope)
        if normalized_path == "/api/v1/calls/events" and scope.get("method") == "GET":
            # Standard SSE frames must stream as they arrive over the authenticated connection.
            await self.app(scope, receive, send)
            return
        # Exotel sends standard form/JSON webhooks authenticated by the router.
        if not normalized_path.startswith("/api/") or normalized_path.startswith(
            "/api/v1/webhooks/exotel/"
        ):
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        method = (scope.get("method") or "").upper()
        logger.info("aes_mw request path=%s method=%s", normalized_path, method)

        key = settings.default_aes_encryption_key
        iv = settings.default_aes_encryption_iv

        content_type = (headers.get("content-type") or "").lower()
        skip_request_decrypt = "multipart/form-data" in content_type

        initial_body = b""
        more_body = True
        while more_body:
            message = await receive()
            if message["type"] != "http.request":
                continue
            initial_body += message.get("body", b"")
            more_body = bool(message.get("more_body", False))

        decrypted_body = initial_body
        if initial_body and not skip_request_decrypt:
            try:
                payload_any: Any = json.loads(initial_body.decode("utf-8"))
            except Exception as exc:
                await log_audit(
                    action="aes_error",
                    target_type="middleware",
                    details=f"Invalid JSON payload error={str(exc)}",
                    is_success=False,
                )
                payload_any = None

            if payload_any is None or not isinstance(payload_any, dict):
                await log_audit(
                    action="aes_error",
                    target_type="middleware",
                    details="Payload is not a JSON object",
                    is_success=False,
                )
                await send(
                    {
                        "type": "http.response.start",
                        "status": 400,
                        "headers": [(b"content-type", b"text/plain; charset=utf-8")],
                    }
                )
                await send({"type": "http.response.body", "body": b"Encrypted payload required"})
                return

            data_value = payload_any.get("data")
            if data_value is None or not isinstance(data_value, str):
                await log_audit(
                    action="aes_error",
                    target_type="middleware",
                    details="Missing or invalid data field in payload",
                    is_success=False,
                )
                await send(
                    {
                        "type": "http.response.start",
                        "status": 400,
                        "headers": [(b"content-type", b"text/plain; charset=utf-8")],
                    }
                )
                await send({"type": "http.response.body", "body": b"Encrypted payload required"})
                return

            decrypted = decrypt_data(data_value, key, iv)
            if not decrypted:
                await log_audit(
                    action="aes_error",
                    target_type="middleware",
                    details="Decryption failed or returned empty",
                    is_success=False,
                )
                await send(
                    {
                        "type": "http.response.start",
                        "status": 400,
                        "headers": [(b"content-type", b"text/plain; charset=utf-8")],
                    }
                )
                await send({"type": "http.response.body", "body": b"Invalid encrypted payload"})
                return

            try:
                decoded_any: Any = json.loads(decrypted)
            except Exception as exc:
                await log_audit(
                    action="aes_error",
                    target_type="middleware",
                    details=f"Decrypted payload is not valid JSON error={str(exc)}",
                    is_success=False,
                )
                decoded_any = None
            if decoded_any is None or not isinstance(decoded_any, dict):
                await log_audit(
                    action="aes_error",
                    target_type="middleware",
                    details="Decrypted payload is not a JSON object",
                    is_success=False,
                )
                await send(
                    {
                        "type": "http.response.start",
                        "status": 400,
                        "headers": [(b"content-type", b"text/plain; charset=utf-8")],
                    }
                )
                await send({"type": "http.response.body", "body": b"Invalid encrypted payload"})
                return

            merged = _merge_payload(payload_any, decoded_any)
            logger.info("aes_mw decrypted_ok path=%s keys=%s", normalized_path, ",".join(sorted(decoded_any.keys())))
            decrypted_body = json.dumps(merged).encode("utf-8")

        sent_body = False

        async def wrapped_receive() -> Message:
            nonlocal sent_body
            if sent_body:
                return {"type": "http.request", "body": b"", "more_body": False}
            sent_body = True
            return {"type": "http.request", "body": decrypted_body, "more_body": False}

        response_start: Message | None = None
        response_body = bytearray()

        async def wrapped_send(message: Message) -> None:
            nonlocal response_start, response_body
            if message["type"] == "http.response.start":
                response_start = message
                return
            if message["type"] == "http.response.body":
                response_body.extend(message.get("body", b""))
                if not message.get("more_body", False):
                    await _finalize_response()
                return
            await send(message)

        async def _finalize_response() -> None:
            assert response_start is not None
            raw_headers = list(response_start.get("headers", []))

            # Detect JSON response
            header_map = {k.lower(): v for k, v in raw_headers}
            content_type_bytes = header_map.get(b"content-type", b"")
            content_type_str = content_type_bytes.decode("latin-1").lower() if content_type_bytes else ""
            is_json = content_type_str.startswith("application/json")

            if is_json and response_body:
                encrypted = encrypt_data(response_body.decode("utf-8"), key, iv)
                if encrypted:
                    # Replace (not append) content-type/content-length so the
                    # encrypted response does not carry duplicate headers.
                    new_headers = [
                        (k, v)
                        for (k, v) in raw_headers
                        if k.lower() not in (b"content-length", b"content-type")
                    ]
                    new_headers.append((b"content-type", b"text/plain; charset=utf-8"))
                    new_headers.append((b"x-aes-encrypted", b"1"))
                    await send(
                        {
                            "type": "http.response.start",
                            "status": int(response_start["status"]),
                            "headers": new_headers,
                        }
                    )
                    await send({"type": "http.response.body", "body": encrypted.encode("utf-8"), "more_body": False})
                    return

            await send(
                {
                    "type": "http.response.start",
                    "status": int(response_start["status"]),
                    "headers": raw_headers,
                }
            )
            await send({"type": "http.response.body", "body": bytes(response_body), "more_body": False})

        await self.app(scope, wrapped_receive, wrapped_send)
