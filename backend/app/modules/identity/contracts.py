"""identity 模块对外契约（其他模块只允许 import 本文件）。

契约内容按任务书逐字固定，**签名不得修改**：另外 7 个并行模块会直接
``from app.modules.identity.contracts import ...`` 后向内核要服务。
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.kernel.contracts.context import RequestContext


@dataclass(frozen=True, slots=True)
class UserInfo:
    user_id: UUID
    email: str
    display_name: str | None
    is_active: bool
    platform_role: str


@dataclass(frozen=True, slots=True)
class SpaceInfo:
    space_id: UUID
    name: str
    stage_tag: str
    kind: str
    owner_user_id: UUID


@dataclass(frozen=True, slots=True)
class MembershipInfo:
    space_id: UUID
    user_id: UUID
    role: str
    status: str


class IdentityService(ABC):
    @abstractmethod
    async def get_user(self, ctx: RequestContext, user_id: UUID) -> UserInfo: ...

    @abstractmethod
    async def get_space(self, ctx: RequestContext, space_id: UUID) -> SpaceInfo: ...

    @abstractmethod
    async def get_membership(
        self, ctx: RequestContext, space_id: UUID, user_id: UUID
    ) -> MembershipInfo | None: ...

    @abstractmethod
    async def ensure_member(
        self,
        ctx: RequestContext,
        space_id: UUID | None = None,
        *,
        roles: tuple[str, ...] = (),
    ) -> MembershipInfo:
        """space_id=None 取 ctx.space_id；非 active 成员抛 Forbidden；roles 非空且不匹配抛 Forbidden。"""


__all__ = [
    "IdentityService",
    "MembershipInfo",
    "SpaceInfo",
    "UserInfo",
]