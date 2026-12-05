"""Kernel-wide application errors and their HTTP mapping."""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    """Base class for errors that are safe to return to API clients."""

    code: str = "app_error"
    status_code: int = 400

    def __init__(
        self,
        code: str | None = None,
        message: str = "应用错误",
        status_code: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        self.code = code or type(self).code
        self.message = message
        self.status_code = status_code or type(self).status_code
        self.details = details
        super().__init__(message)


class NotFound(AppError):
    code = "not_found"
    status_code = 404


class Forbidden(AppError):
    code = "forbidden"
    status_code = 403


class Unauthorized(AppError):
    code = "unauthorized"
    status_code = 401


class Conflict(AppError):
    code = "conflict"
    status_code = 409


class ValidationFailed(AppError):
    code = "validation_failed"
    status_code = 422


class TooManyRequests(AppError):
    """Rate limited / locked out. ``details["retry_after"]`` carries seconds."""

    code = "too_many_requests"
    status_code = 429

    def __init__(
        self,
        code: str | None = None,
        message: str = "请求过于频繁，请稍后再试",
        *,
        retry_after: int = 60,
        details: dict[str, Any] | None = None,
    ) -> None:
        payload = dict(details or {})
        payload.setdefault("retry_after", max(1, int(retry_after)))
        super().__init__(
            code=code,
            message=message,
            status_code=type(self).status_code,
            details=payload,
        )

    @property
    def retry_after(self) -> int:
        return int((self.details or {}).get("retry_after", 60))


class ModuleLoadError(AppError):
    """A module could not be imported, validated, ordered or started."""

    code = "module_load_failed"
    status_code = 500

    def __init__(
        self,
        message: str,
        *,
        module: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        self.module = module
        payload = dict(details or {})
        if module:
            payload.setdefault("module", module)
        super().__init__(
            code=type(self).code,
            message=f"[module={module or '?'}] {message}" if module else message,
            status_code=type(self).status_code,
            details=payload or None,
        )


class ServiceNotFound(AppError):
    """A module asked for a service that no module registered."""

    code = "service_not_found"
    status_code = 500


class ServiceAlreadyRegistered(AppError):
    code = "service_already_registered"
    status_code = 500