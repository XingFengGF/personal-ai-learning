"""Module descriptor auto-discovered as ``app.modules.ingestion.module``."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app.kernel.context import ModuleContext
from app.kernel.contracts.document import DocumentParser
from app.kernel.contracts.retrieval import RetrievalService
from app.modules.ingestion import models as _models  # noqa: F401 - register tables
from app.modules.ingestion.api import router as api_router
from app.modules.ingestion.factory import build_pipeline, build_retrieval


class IngestionModule:
    """Document pipeline + hybrid retrieval owner."""

    name = "ingestion"
    version = "0.1.0"
    depends_on: tuple[str, ...] = ("identity", "questions", "platform")
    router: APIRouter | None = api_router

    def __init__(self) -> None:
        self._pipeline: Any | None = None
        self._retrieval: Any | None = None

    async def startup(self, ctx: ModuleContext) -> None:
        self._pipeline = build_pipeline(ctx.db, ctx.config, services=ctx.services)
        self._retrieval = build_retrieval(ctx.db, ctx.config, services=ctx.services)
        ctx.register_service(DocumentParser, self._pipeline)
        ctx.register_service(RetrievalService, self._retrieval)
        # Config hot updates may change routing/cache-relevant policy; drop the
        # retrieval LRU so stale prompt_version/route weights cannot survive.
        ctx.config.register_listener(self._retrieval.invalidate_cache)

    async def shutdown(self) -> None:
        if self._pipeline is not None:
            self._pipeline.provider_registry().close()
        self._pipeline = None
        self._retrieval = None


module = IngestionModule()