"""Request-scoped identity and tracing context.

The HTTP middleware populates this contextvar for every request. Business code
must read identity from here instead of accepting user/space ids from clients.
"""

from __future__ import annotations

from contextvars import ContextVar, Token
from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True, slots=True)
class RequestContext:
    """Identity + trace information for the current request."""

    user_id: UUID | None
    space_id: UUID | None
    role: str
    request_id: str
    trace_id: str


current_context: ContextVar[RequestContext | None] = ContextVar(
    "current_request_context",
    default=None,
)


def set_context(ctx: RequestContext) -> Token:
    """Bind ``ctx`` to the current async context and return the reset token."""

    return current_context.set(ctx)


def reset_context(token: Token) -> None:
    """Restore the previous request context."""

    current_context.reset(token)


def get_optional_context() -> RequestContext | None:
    """Return the current request context, or ``None`` outside a request."""

    return current_context.get()


def get_context() -> RequestContext:
    """Return the current request context.

    Raises:
        RuntimeError: when called outside a request or test that bound a context.
    """

    ctx = current_context.get()
    if ctx is None:
        raise RuntimeError("RequestContext 未绑定：请在中间件或测试中调用 set_context()")
    return ctx