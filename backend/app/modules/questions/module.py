"""Module descriptor auto-discovered as ``app.modules.questions.module``."""

from __future__ import annotations

import logging
from collections.abc import Callable

from fastapi import APIRouter

from app.kernel.context import ModuleContext
from app.kernel.events import Events
from app.modules.questions import models as _models  # noqa: F401 - register tables
from app.modules.questions.api import router as api_router
from app.modules.questions.contracts import QuestionBankService
from app.modules.questions.service import SqlQuestionBankService
from app.modules.questions.wrongbook import WrongBookService

logger = logging.getLogger(__name__)


class QuestionsModule:
    """题库 / 个人题集 / 贡献审核 / 错题本；只依赖 identity 与 knowledge 的公共契约。"""

    name = "questions"
    version = "0.1.0"
    depends_on: tuple[str, ...] = ("identity", "knowledge")
    router: APIRouter | None = api_router

    def __init__(self) -> None:
        # startup 在测试/嵌入式装配里可能被重复调用：订阅与实例都保持幂等。
        self._wrongbook: WrongBookService | None = None
        self._unsubscribe: list[Callable[[], None]] = []

    async def startup(self, ctx: ModuleContext) -> None:
        service = SqlQuestionBankService(ctx.db)
        service.bind(config=ctx.config, services=ctx.services)
        ctx.register_service(QuestionBankService, service)
        self._wire_events(ctx)

    def _wire_events(self, ctx: ModuleContext) -> None:
        """订阅 ``attempt.recorded``：答错自动收录，E4/E5 通过销号。"""

        self._release_subscriptions()
        wrongbook = WrongBookService(ctx.db)
        wrongbook.bind(events=ctx.events)
        self._wrongbook = wrongbook
        self._unsubscribe = [
            ctx.events.subscribe(Events.ATTEMPT_RECORDED, wrongbook.on_attempt_recorded)
        ]
        # 只给「读统计」用的契约注册一次；重复 startup 时沿用已注册实例。
        if not ctx.services.has(WrongBookService):
            ctx.register_service(WrongBookService, wrongbook)
        logger.info(
            "questions 已订阅事件：%s（错题本收录 / E4·E5 销号）",
            Events.ATTEMPT_RECORDED,
        )

    def _release_subscriptions(self) -> None:
        for unsubscribe in self._unsubscribe:
            unsubscribe()
        self._unsubscribe.clear()
        self._wrongbook = None

    async def shutdown(self) -> None:
        self._release_subscriptions()


module = QuestionsModule()