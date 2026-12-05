"""Request identity, tracing and space-guard middleware."""

from __future__ import annotations

import re
import uuid
from uuid import UUID

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp

from app.kernel.config.settings import Settings
from app.kernel.contracts.auth import TokenDecoder
from app.kernel.contracts.context import (
    RequestContext,
    reset_context,
    set_context,
)
from app.kernel.errors import AppError, Unauthorized
from app.kernel.http.errors import error_response

REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
PROTECTED_PREFIX = "/api/v1"
EXEMPT_PREFIXES = (
    "/api/v1/health",
    "/api/v1/_meta",
    "/api/v1/auth",
    # identity 模块自行用 ``IdentityService.ensure_member`` / 角色依赖校验成员
    # 与权限；登录、注册、refresh、me、空间创建、邀请接受，以及平台 admin 接口
    # 在“尚无 space”时必须可用。此处是刻意放行，不是遗漏。
    "/api/v1/identity",
)


def is_space_required(path: str) -> bool:
    """Return whether ``path`` requires a space context.

    ``health``, ``_meta``, ``auth`` and ``identity`` are the only API surfaces
    exempt from the space guard. ``identity`` is exempt on purpose: it resolves
    members and permissions itself via ``IdentityService.ensure_member`` and
    role dependencies, and its pre-space endpoints (login, register, refresh,
    me, space creation, invitation acceptance, platform admin) must stay usable
    before any space exists. Every other business route still requires a space.
    """

    if path != PROTECTED_PREFIX and not path.startswith(f"{PROTECTED_PREFIX}/"):
        return False
    for exempt in EXEMPT_PREFIXES:
        if path == exempt or path.startswith(f"{exempt}/"):
            return False
    return True


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Populate :class:`RequestContext` and enforce the space boundary."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        settings: Settings,
        token_decoder: TokenDecoder,
    ) -> None:
        super().__init__(app)
        self.settings = settings
        self.token_decoder = token_decoder

    async def dispatch(self, request: Request, call_next) -> Response:
        request_id = self._request_id(request)
        trace_id = self._trace_id(request, request_id)
        request.state.request_id = request_id
        request.state.trace_id = trace_id

        try:
            ctx = self._build_context(request, request_id, trace_id)
        except AppError as exc:
            return self._with_request_id(
                error_response(
                    code=exc.code,
                    message=exc.message,
                    status_code=exc.status_code,
                    request_id=request_id,
                    details=exc.details,
                ),
                request_id,
            )

        request.state.request_context = ctx
        token = set_context(ctx)
        try:
            if (
                request.method != "OPTIONS"
                and is_space_required(request.url.path)
                and ctx.space_id is None
            ):
                response: Response = error_response(
                    code="space_required",
                    message=(
                        "访问该接口需要 space_id：请使用含 space_id 的 Bearer "
                        "令牌或开发头"
                    ),
                    status_code=401,
                    request_id=request_id,
                )
            else:
                response = await call_next(request)
        finally:
            reset_context(token)
        return self._with_request_id(response, request_id)

    def _build_context(
        self,
        request: Request,
        request_id: str,
        trace_id: str,
    ) -> RequestContext:
        authorization = request.headers.get("authorization", "")
        if authorization.lower().startswith("bearer "):
            token = authorization[7:].strip()
            claims = self.token_decoder.decode(token)
            return RequestContext(
                user_id=claims.user_id,
                space_id=claims.space_id,
                role=claims.role,
                request_id=request_id,
                trace_id=trace_id,
            )

        raw_user = request.headers.get("x-user-id")
        raw_space = request.headers.get("x-space-id")
        raw_role = request.headers.get("x-role")
        dev_headers_present = bool(raw_user or raw_space or raw_role)

        if dev_headers_present and self.settings.env == "prod":
            # 生产只接受 Bearer：即使 ``APP_DEV_AUTH_ENABLED`` 被漏配成 true，
            # 也绝不采信客户端自报的身份（审计 backend-core §5.4）。
            raise Unauthorized(
                "dev_auth_forbidden",
                "生产环境不接受开发认证头（X-User-Id / X-Space-Id / X-Role），"
                "请使用 Bearer 令牌",
                details={"headers": self._dev_header_names(request)},
            )

        if self.settings.dev_auth_enabled and dev_headers_present:
            user_id = self._parse_uuid(raw_user, "X-User-Id")
            space_id = self._parse_uuid(raw_space, "X-Space-Id")
            role = (raw_role or "member").strip() or "member"
            return RequestContext(
                user_id=user_id,
                space_id=space_id,
                role=role,
                request_id=request_id,
                trace_id=trace_id,
            )

        return RequestContext(
            user_id=None,
            space_id=None,
            role="anonymous",
            request_id=request_id,
            trace_id=trace_id,
        )

    @staticmethod
    def _dev_header_names(request: Request) -> list[str]:
        """Names (never values) of the development headers present on ``request``."""

        return [
            header
            for header in ("X-User-Id", "X-Space-Id", "X-Role")
            if request.headers.get(header.lower())
        ]

    @staticmethod
    def _parse_uuid(value: str | None, header: str) -> UUID | None:
        if value is None or not value.strip():
            return None
        try:
            return UUID(value.strip())
        except (ValueError, TypeError, AttributeError) as exc:
            raise Unauthorized(
                "invalid_dev_header",
                f"{header} 必须是合法 UUID",
            ) from exc

    @staticmethod
    def _request_id(request: Request) -> str:
        incoming = request.headers.get("x-request-id", "").strip()
        if incoming and REQUEST_ID_RE.match(incoming):
            return incoming
        return uuid.uuid4().hex

    @classmethod
    def _trace_id(cls, request: Request, request_id: str) -> str:
        traceparent = request.headers.get("traceparent", "").strip()
        if traceparent:
            parts = traceparent.split("-")
            if len(parts) >= 3 and re.fullmatch(r"[0-9a-fA-F]{32}", parts[1]):
                return parts[1].lower()
        return request_id

    @staticmethod
    def _with_request_id(response: Response, request_id: str) -> Response:
        response.headers["X-Request-Id"] = request_id
        return response