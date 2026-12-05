"""``memory`` 模块描述符（注册器自动发现 ``app.modules.memory.module``）。

启动时注册只读契约 ``MemoryService``（实现
:class:`~app.modules.memory.service.SqlMemoryService`）。``depends_on=()``：
``attempt_events`` 只用独立 MetaData 的 Core 镜像只读查询，不 import
``attempts`` 内部实现，也不参与它的启动顺序。
"""

from __future__ import annotations

from fastapi import APIRouter

from app.kernel.context import ModuleContext
from app.modules.memory import models as _models  # noqa: F401 - 注册 user_memory_facts
from app.modules.memory.api import router as api_router
from app.modules.memory.contracts import MemoryService
from app.modules.memory.service import SqlMemoryService


class MemoryModule:
    name = "memory"
    version = "0.1.0"
    depends_on: tuple[str, ...] = ()
    router: APIRouter | None = api_router

    def __init__(self) -> None:
        self._service: SqlMemoryService | None = None

    async def startup(self, ctx: ModuleContext) -> None:
        service = SqlMemoryService(ctx.db)
        ctx.register_service(MemoryService, service)
        self._service = service

    async def shutdown(self) -> None:
        self._service = None


module = MemoryModule()