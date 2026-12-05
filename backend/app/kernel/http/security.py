"""Space/user boundary guards used both by middleware and as FastAPI dependencies."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from app.kernel.contracts.context import RequestContext, get_optional_context
from app.kernel.errors import Unauthorized


class SpaceGuard:
    """Require a non-null ``space_id`` in the request context."""

    async def __call__(self, request: Request) -> RequestContext:
        ctx = get_optional_context()
        if ctx is None:
            raise Unauthorized("missing_context", "请求上下文缺失")
        if ctx.space_id is None:
            raise Unauthorized(
                "space_required",
                "访问该接口需要 space_id：请使用含 space_id 的 Bearer 令牌或开发头",
            )
        request.state.request_context = ctx
        return ctx


space_guard = SpaceGuard()
RequireSpace = Annotated[RequestContext, Depends(space_guard)]


class UserGuard:
    """Require a non-null ``space_id`` *and* ``user_id`` in the request context.

    ``space_guard`` runs first, so the error ladder stays unambiguous:

    * no context at all → ``401 missing_context``
    * space missing → ``401 space_required``
    * space present, user missing → ``401 user_required``

    Write endpoints use this instead of ``space_guard`` alone: a space-only
    caller must never create anonymous rows (``user_id=NULL`` documents/parse
    tasks) or mutate another account's planning state.
    """

    async def __call__(self, request: Request) -> RequestContext:
        ctx = await space_guard(request)
        if ctx.user_id is None:
            raise Unauthorized(
                "user_required",
                "访问该接口需要 user_id：请使用含 user_id 的 Bearer 令牌或开发头",
            )
        return ctx


require_user = UserGuard()
RequireUser = Annotated[RequestContext, Depends(require_user)]


async def assert_space() -> RequestContext:
    """Functional alias so modules can use ``Depends(assert_space)``."""

    ctx = get_optional_context()
    if ctx is None or ctx.space_id is None:
        raise Unauthorized("space_required", "访问该接口需要 space_id")
    return ctx


async def require_space() -> RequestContext:
    """Conventional name for modules that prefer ``Depends(require_space)``."""

    return await assert_space()