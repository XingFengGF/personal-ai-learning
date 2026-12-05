"""FastAPI 依赖：请求身份只从 ``RequestContext`` 取，绝不从 query/body 取。

* ``current_identity``：要求已认证用户（不要求 space，供 /auth/me、/spaces 等
  pre-space 接口使用）；顺带拒绝把 refresh token 当 access token 用。
* ``require_space_role(...)``：把成员/角色判定收敛到一处，失败 403 并带
  ``not_a_member`` / ``role_forbidden`` 语义的 code。
* ``require_platform_admin``：平台级接口（/admin/**），失败 403
  ``admin_required``。
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from uuid import UUID

from fastapi import Depends, Request

from app.kernel.contracts.context import RequestContext, get_optional_context
from app.kernel.errors import Forbidden, ServiceNotFound, Unauthorized
from app.modules.identity.contracts import IdentityService, MembershipInfo
from app.modules.identity.security import TOKEN_TYPE_REFRESH
from app.modules.identity.service import ADMIN_ROLE

logger = logging.getLogger(__name__)


def get_identity_service(request: Request) -> IdentityService:
    """从内核服务表解析 IdentityService（缺注册时抛 ``ServiceNotFound``）。"""

    try:
        return request.app.state.ctx.with_module("identity").get_service(
            IdentityService
        )
    except ServiceNotFound:
        logger.error("IdentityService 未注册：应用未走 lifespan 启动？")
        raise


def _reject_refresh_token(request: Request) -> None:
    """内核 decoder 不区分 token type；identity 自己封住 refresh 当 access 的口子。"""

    authorization = request.headers.get("authorization", "")
    if not authorization.lower().startswith("bearer "):
        return
    token = authorization[7:].strip()
    if not token:
        return
    decoder = getattr(request.app.state, "token_decoder", None)
    if decoder is None:  # 自定义部署没挂 decoder 时交给中间件语义
        return
    claims = decoder.decode(token)  # 无效/过期已由中间件先返回 401
    payload = getattr(claims, "payload", None) or {}
    if payload.get("type") == TOKEN_TYPE_REFRESH:
        raise Unauthorized(
            "invalid_token_type", "refresh 令牌不能用于访问业务接口"
        )


async def current_identity(request: Request) -> RequestContext:
    """要求已认证用户；``space_id`` 可以为空。"""

    ctx = get_optional_context()
    if ctx is None:
        raise Unauthorized("missing_context", "请求上下文缺失")
    if ctx.user_id is None:
        raise Unauthorized("missing_token", "缺少用户身份，请先登录")
    _reject_refresh_token(request)
    request.state.request_context = ctx
    return ctx


def require_space_role(
    *roles: str,
) -> Callable[..., Awaitable[MembershipInfo]]:
    """生成依赖：要求 path 上的 ``space_id`` 里存在 active 成员且角色匹配。"""

    async def dependency(
        space_id: UUID,
        request: Request,
        ctx: RequestContext = Depends(current_identity),
    ) -> MembershipInfo:
        service = get_identity_service(request)
        membership = await service.ensure_member(ctx, space_id, roles=roles)
        request.state.membership = membership
        return membership

    return dependency


async def require_platform_admin(request: Request) -> RequestContext:
    """平台管理员专属接口；用契约方法 ``get_user`` 判定，不依赖实现细节。"""

    ctx = await current_identity(request)
    service = get_identity_service(request)
    if ctx.user_id is None:  # 防御式；current_identity 已保证
        raise Unauthorized("missing_token", "缺少用户身份")
    user = await service.get_user(ctx, ctx.user_id)
    if user.platform_role != ADMIN_ROLE:
        raise Forbidden("admin_required", "仅平台管理员可访问")
    return ctx


__all__ = [
    "current_identity",
    "get_identity_service",
    "require_platform_admin",
    "require_space_role",
]