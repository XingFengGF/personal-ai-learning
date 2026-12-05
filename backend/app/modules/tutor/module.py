"""Module descriptor auto-discovered as ``app.modules.tutor.module``.

``tutor`` owns the single ``LLMClient`` implementation and the tutor engine:

* ``startup`` builds :class:`SqlLLMClient`, probes the gateway (a dead gateway
  only logs a warning and the app still boots) and registers both contracts;
* ``shutdown`` closes the gateway's HTTP client.
"""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter

from app.adapters.llm_gateway import GatewayConfig, LLMGatewayAdapter
from app.kernel.config.settings import Settings
from app.kernel.context import ModuleContext
from app.kernel.contracts.llm import LLMClient
from app.modules.tutor import models as _models  # noqa: F401 - register tables
from app.modules.tutor.api import router as api_router
from app.modules.tutor.contracts import TutorService
from app.modules.tutor.llm_client import SqlLLMClient
from app.modules.tutor.pii import resolve_scrubber
from app.modules.tutor.service import DefaultTutorService

logger = logging.getLogger(__name__)

#: Declared depending on these modules when they exist on disk.
DECLARED_DEPENDENCIES: tuple[str, ...] = ("identity", "questions", "attempts", "planning")


def available_dependencies() -> tuple[str, ...]:
    """Keep the declaration honest while sibling modules are still being built.

    ``ModuleRegistry.resolve_order`` treats a declared-but-missing dependency as a
    hard startup error. During the parallel build-out a sibling package may not
    exist yet, so only present packages are declared; the missing ones are
    logged loudly and the declaration grows automatically as they land. Once all
    four exist this returns exactly ``DECLARED_DEPENDENCIES``.
    """

    modules_dir = Path(__file__).resolve().parents[1]
    present: list[str] = []
    missing: list[str] = []
    for name in DECLARED_DEPENDENCIES:
        if (modules_dir / name / "__init__.py").is_file():
            present.append(name)
        else:
            missing.append(name)
    if missing:
        logger.warning(
            "tutor 依赖模块尚未落地，暂不声明依赖：%s（落地后自动纳入）", missing
        )
    return tuple(present)


def build_gateway(settings: Settings) -> LLMGatewayAdapter:
    """Factory so tests can inject ``httpx.MockTransport`` or a fake gateway."""

    return LLMGatewayAdapter(
        GatewayConfig(
            base_url=settings.gateway_base_url,
            api_key=settings.gateway_api_key,
            timeout=_gateway_timeout(settings),
            models_ttl_s=_models_ttl(settings),
        )
    )


def _gateway_timeout(settings: Settings) -> float:
    value = getattr(settings, "gateway_timeout", None)
    try:
        return float(value) if value else 60.0
    except (TypeError, ValueError):
        return 60.0


def _models_ttl(settings: Settings) -> float:
    value = getattr(settings, "gateway_models_ttl_s", 60)
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return 60.0


class TutorModule:
    name = "tutor"
    version = "0.1.0"
    depends_on: tuple[str, ...] = available_dependencies()
    router: APIRouter | None = api_router

    def __init__(self) -> None:
        self._llm_client: SqlLLMClient | None = None

    async def startup(self, ctx: ModuleContext) -> None:
        settings = ctx.settings
        timeout = _gateway_timeout(settings)
        client = SqlLLMClient(
            settings.gateway_base_url,
            timeout=timeout,
            db=ctx.db,
            config=ctx.config,
            settings=settings,
            gateway=build_gateway(settings),
            events=ctx.events,
            # Lazy: platform may register the real scrubber after this module.
            scrubber_resolver=lambda: resolve_scrubber(ctx.services),
        )
        await client.startup()
        ctx.register_service(LLMClient, client)
        self._llm_client = client
        ctx.register_service(
            TutorService,
            DefaultTutorService(
                db=ctx.db,
                config=ctx.config,
                events=ctx.events,
                settings=settings,
                services=ctx.services,
            ),
        )
        logger.info("tutor 模块已启动：LLMClient + TutorService 已注册")

    async def shutdown(self) -> None:
        if self._llm_client is not None:
            await self._llm_client.close()
            self._llm_client = None


module = TutorModule()