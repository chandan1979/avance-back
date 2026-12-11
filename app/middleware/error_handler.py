from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.utils.api_response import error_response
from app.utils.audit_logger import log_audit


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        await log_audit(
            action="exception",
            target_type="middleware",
            details=f"Validation error: {str(exc)}",
            is_success=False,
        )
        return error_response(message="Validation Failed", status_code=422, error_type="validation_error", data=exc.errors())

    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
        error_type = "authentication_error" if exc.status_code == 401 else "authorization_error" if exc.status_code == 403 else "not_found_error" if exc.status_code == 404 else "conflict_error" if exc.status_code == 409 else "error"
        await log_audit(
            action="exception",
            target_type="middleware",
            details=f"HTTP exception status={exc.status_code} detail={exc.detail}",
            is_success=False,
        )
        return error_response(message=exc.detail, status_code=exc.status_code, error_type=error_type)

    @app.exception_handler(ValueError)
    async def value_error_handler(request: Request, exc: ValueError) -> JSONResponse:
        await log_audit(
            action="exception",
            target_type="middleware",
            details=f"ValueError: {str(exc)}",
            is_success=False,
        )
        return error_response(message=str(exc), status_code=400, error_type="bad_request")

    @app.exception_handler(Exception)
    async def generic_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        await log_audit(
            action="exception",
            target_type="middleware",
            details=f"Unhandled exception: {str(exc)}",
            is_success=False,
        )
        return error_response(message="Internal Server Error", status_code=500, error_type="internal_error", data={"detail": str(exc)})