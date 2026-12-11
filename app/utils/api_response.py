from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def success_response(*, message: str, data: Any = None, status_code: int = 200) -> JSONResponse:
    payload = {
        "status_code": status_code,
        "success": True,
        "message": message,
        "datetime": _now_str(),
        "data": data,
    }
    return JSONResponse(status_code=status_code, content=jsonable_encoder(payload))


def error_response(*, message: str, status_code: int, error_type: str | None = None, data: Any = None) -> JSONResponse:
    payload = {
        "status_code": status_code,
        "success": False,
        "message": message,
        "type": error_type or "error",
        "datetime": _now_str(),
        "data": data,
    }
    return JSONResponse(status_code=status_code, content=jsonable_encoder(payload))