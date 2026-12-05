"""Module descriptor. Must export an object named ``module``."""

from __future__ import annotations

from fastapi import APIRouter

from app.kernel.context import ModuleContext
from app.modules.__MODULE_NAME__.api import router as api_router


class TemplateModule:
    name = "__MODULE_NAME__"
    version = "0.1.0"
    depends_on: tuple[str, ...] = ()
    router: APIRouter | None = api_router

    async def startup(self, ctx: ModuleContext) -> None:
        """Register services/listeners here (called in dependency order)."""

    async def shutdown(self) -> None:
        """Release resources here (called in reverse dependency order)."""


module = TemplateModule()