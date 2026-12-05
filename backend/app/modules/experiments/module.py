"""``experiments`` 模块描述符（注册器自动发现 ``app.modules.experiments.module``）。

启动时注册只读契约 ``ExperimentService``（实现
:class:`~app.modules.experiments.service.SqlExperimentService`）。
``depends_on=()`` 是刻意的：identity 只在请求期按契约软解析（平台管理员 /
space owner 判定），分臂读写只依赖本模块两张表，不把实验排进别人的启动链。
"""

from __future__ import annotations

from fastapi import APIRouter

from app.kernel.context import ModuleContext
from app.modules.experiments import models as _models  # noqa: F401 - 注册两张表
from app.modules.experiments.api import router as api_router
from app.modules.experiments.contracts import ExperimentService
from app.modules.experiments.service import SqlExperimentService


class ExperimentsModule:
    name = "experiments"
    version = "0.1.0"
    depends_on: tuple[str, ...] = ()
    router: APIRouter | None = api_router

    def __init__(self) -> None:
        self._service: SqlExperimentService | None = None

    async def startup(self, ctx: ModuleContext) -> None:
        service = SqlExperimentService(ctx.db)
        service.bind(services=ctx.services)
        ctx.register_service(ExperimentService, service)
        self._service = service

    async def shutdown(self) -> None:
        self._service = None


module = ExperimentsModule()