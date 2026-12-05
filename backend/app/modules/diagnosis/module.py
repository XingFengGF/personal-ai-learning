"""``diagnosis`` 模块描述符（注册器自动发现 ``app.modules.diagnosis.module``）。

* ``depends_on = ("identity", "questions")`` —— **刻意不依赖 attempts**：先验链
  通过 ``PriorSignalService`` 契约 + ``attempts`` 侧的回调注入（依赖倒置）接上，
  避免 ``attempts ↔ diagnosis`` 形成模块环。
* ``startup`` 注册两个跨模块服务：``PriorSignalService``（第 0 层）与
  ``DiagnosisService``（第 1 层）；二者都是无状态，依赖在请求时从
  ``ModuleContext`` 惰性解析（``EvidenceEventStore`` 由 attempts 注册）。
"""

from __future__ import annotations

from fastapi import APIRouter

from app.kernel.context import ModuleContext
from app.modules.diagnosis import models as _models  # noqa: F401 - 注册四张表
from app.modules.diagnosis.api import router as api_router
from app.modules.diagnosis.contracts import DiagnosisService, PriorSignalService
from app.modules.diagnosis.service import (
    SqlDiagnosisService,
    SqlPriorSignalService,
)


class DiagnosisModule:
    name = "diagnosis"
    version = "0.1.0"
    depends_on: tuple[str, ...] = ("identity", "questions")
    router: APIRouter | None = api_router

    async def startup(self, ctx: ModuleContext) -> None:
        prior_service = SqlPriorSignalService(ctx.db)
        diagnosis_service = SqlDiagnosisService(
            ctx.db,
            config=ctx.config,
            module_ctx=ctx,
            prior_service=prior_service,
        )
        ctx.register_service(PriorSignalService, prior_service)
        ctx.register_service(DiagnosisService, diagnosis_service)

    async def shutdown(self) -> None:
        """无长连接/订阅，无需释放。"""


module = DiagnosisModule()