"""模块描述符（注册器自动发现 ``app.modules.evaluation.module``）。

启动时只注册一个服务：``EvaluationRunner``（离线编排）。**不注册**任何
在线链路会解析的东西，也不订阅事件——评估永远是显式调用的离线动作。
"""

from __future__ import annotations

from fastapi import APIRouter

from app.kernel.context import ModuleContext
from app.modules.evaluation.api import router as api_router
from app.modules.evaluation.contracts import EvaluationRunner
from app.modules.evaluation.runner import OfflineEvaluationRunner


class EvaluationModule:
    name = "evaluation"
    version = "0.1.0"
    #: 刻意不依赖任何模块：只读 attempt_events（自己的只读镜像表），
    #: 不解析别人的服务，避免把离线评估拖进启动依赖链。
    depends_on: tuple[str, ...] = ()
    router: APIRouter | None = api_router

    def __init__(self) -> None:
        self._runner: OfflineEvaluationRunner | None = None

    async def startup(self, ctx: ModuleContext) -> None:
        runner = OfflineEvaluationRunner(ctx.db)
        ctx.register_service(EvaluationRunner, runner)
        self._runner = runner

    async def shutdown(self) -> None:
        self._runner = None


module = EvaluationModule()