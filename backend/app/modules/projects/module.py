"""``projects`` 模块描述符（注册器自动发现 ``app.modules.projects.module``）。

启动时只注册一个跨模块只读契约 ``ProjectsService``（实现
:class:`~app.modules.projects.service.SqlProjectsService`）。``depends_on=()``
是刻意的：identity 只在请求期按契约软解析（``ensure_member`` / ``is_admin``），
不把项目表拖进启动依赖链——V1 只建表预留，V2 上线时也不会阻塞其他模块。
"""

from __future__ import annotations

from fastapi import APIRouter

from app.kernel.context import ModuleContext
from app.modules.projects import models as _models  # noqa: F401 - 注册两张表
from app.modules.projects.api import router as api_router
from app.modules.projects.contracts import ProjectsService
from app.modules.projects.service import SqlProjectsService


class ProjectsModule:
    name = "projects"
    version = "0.1.0"
    depends_on: tuple[str, ...] = ()
    router: APIRouter | None = api_router

    def __init__(self) -> None:
        self._service: SqlProjectsService | None = None

    async def startup(self, ctx: ModuleContext) -> None:
        service = SqlProjectsService(ctx.db)
        service.bind(services=ctx.services)
        ctx.register_service(ProjectsService, service)
        self._service = service

    async def shutdown(self) -> None:
        self._service = None


module = ProjectsModule()