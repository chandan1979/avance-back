from __future__ import annotations

import logging
import time

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.utils.audit_logger import log_audit

logger = logging.getLogger("app.request")


class RequestLoggingMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        start = time.perf_counter()
        method = scope.get("method", "UNKNOWN")
        path = scope.get("path", "/")
        status_code = [200]

        async def send_with_logging(message: Message) -> None:
            if message["type"] == "http.response.start":
                status_code[0] = int(message.get("status", 200))
            if message["type"] == "http.response.body":
                if not message.get("more_body", False):
                    duration = (time.perf_counter() - start) * 1000
                    logger.info(
                        "method=%s path=%s status=%s duration_ms=%.2f",
                        method,
                        path,
                        status_code[0],
                        round(duration, 2),
                    )
                    if status_code[0] >= 400:
                        await log_audit(
                            action="request_error",
                            target_type="http",
                            details=f"method={method} path={path} status={status_code[0]} duration_ms={round(duration, 2)}",
                            is_success=False,
                        )
            await send(message)

        await self.app(scope, receive, send_with_logging)