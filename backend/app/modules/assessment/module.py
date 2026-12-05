"""``assessment`` 模块描述符（注册器自动发现 ``app.modules.assessment.module``）。

* ``depends_on = ("identity", "questions", "knowledge", "attempts")`` ——
  identity 提供成员/学段，questions 提供选题与题目投影，knowledge 提供可选
  「学科 → 知识点」映射，attempts 提供 kernel ``EvidenceEventStore``。
  本模块反过来不被它们依赖，DAG 无环。
* ``startup`` 只注册一个跨模块服务 :class:`AssessmentService`；实现无状态，
  依赖在请求时从 ``ModuleContext`` 惰性解析。
* 三张表由 ``models`` 的 import 注册到 ``Base.metadata``；Alembic revision 由
  后续统一生成（005），本模块不建迁移。
"""

from __future__ import annotations

from fastapi import APIRouter

from app.kernel.context import ModuleContext
from app.modules.assessment import models as _models  # noqa: F401 - 注册三张表
from app.modules.assessment.api import router as api_router
from app.modules.assessment.contracts import AssessmentService
from app.modules.assessment.service import SqlAssessmentService


class AssessmentModule:
    name = "assessment"
    version = "0.1.0"
    depends_on: tuple[str, ...] = (
        "identity",
        "questions",
        "knowledge",
        "attempts",
    )
    router: APIRouter | None = api_router

    async def startup(self, ctx: ModuleContext) -> None:
        service = SqlAssessmentService(
            ctx.db,
            config=ctx.config,
            module_ctx=ctx,
        )
        ctx.register_service(AssessmentService, service)

    async def shutdown(self) -> None:
        """无长连接/订阅，无需释放。"""


module = AssessmentModule()