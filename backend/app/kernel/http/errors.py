"""Unified API error envelope and exception handlers."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.kernel.config.settings import Settings
from app.kernel.contracts.context import get_optional_context
from app.kernel.errors import AppError

logger = logging.getLogger(__name__)


def _request_id(request: Request) -> str:
    request_id = getattr(request.state, "request_id", None)
    if request_id:
        return str(request_id)
    ctx = get_optional_context()
    return ctx.request_id if ctx else "-"


def error_response(
    *,
    code: str,
    message: str,
    status_code: int,
    request_id: str,
    details: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """Build ``{"error": {"code","message","details","request_id"}}``."""

    payload: dict[str, Any] = {
        "code": code,
        "message": message,
        "details": jsonable_encoder(details) if details is not None else None,
        "request_id": request_id,
    }
    return JSONResponse(
        status_code=status_code,
        content={"error": payload},
        headers=headers,
    )


def install_exception_handlers(app: FastAPI, settings: Settings) -> None:
    """Install AppError / HTTPException / validation / 500 handlers."""

    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError) -> JSONResponse:
        request_id = _request_id(request)
        headers = {"X-Request-Id": request_id}
        # 429 必须带 ``Retry-After``，否则客户端与反代无法按标准退避。
        retry_after = getattr(exc, "retry_after", None)
        if exc.status_code == 429 and isinstance(retry_after, int):
            headers["Retry-After"] = str(max(1, retry_after))
        return error_response(
            code=exc.code,
            message=exc.message,
            status_code=exc.status_code,
            request_id=request_id,
            details=exc.details,
            headers=headers,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(
        request: Request,
        exc: StarletteHTTPException,
    ) -> JSONResponse:
        message = exc.detail if isinstance(exc.detail, str) else "HTTP 错误"
        request_id = _request_id(request)
        headers = dict(exc.headers or {})
        headers.setdefault("X-Request-Id", request_id)
        return error_response(
            code=f"http_{exc.status_code}",
            message=message,
            status_code=exc.status_code,
            request_id=request_id,
            headers=headers,
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        details = [
            {
                "loc": list(error.get("loc", ())),
                "msg": error.get("msg", ""),
                "type": error.get("type", ""),
            }
            for error in exc.errors()
        ]
        request_id = _request_id(request)
        return error_response(
            code="validation_failed",
            message="请求参数校验失败",
            status_code=422,
            request_id=request_id,
            details={"errors": details},
            headers={"X-Request-Id": request_id},
        )

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("未捕获异常: %s %s", request.method, request.url.path)
        details: dict[str, Any] | None = None
        if settings.is_dev:
            # Development may expose the exception type/message, never a stack.
            details = {"exception": type(exc).__name__, "message": str(exc)}
        request_id = _request_id(request)
        return error_response(
            code="internal_error",
            message="服务内部错误",
            status_code=500,
            request_id=request_id,
            details=details,
            headers={"X-Request-Id": request_id},
        )