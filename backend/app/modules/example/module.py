"""Module descriptor auto-discovered as ``app.modules.example.module``."""

from __future__ import annotations

from fastapi import APIRouter

from app.kernel.context import ModuleContext
from app.modules.example import models as _models  # noqa: F401 - register tables
from app.modules.example.api import router as api_router
from app.modules.example.contracts import ExampleService
from app.modules.example.service import DefaultExampleService


class ExampleModule:
    name = "example"
    version = "0.1.0"
    depends_on: tuple[str, ...] = ()
    router: APIRouter | None = api_router

    async def startup(self, ctx: ModuleContext) -> None:
        ctx.register_service(ExampleService, DefaultExampleService())

    async def shutdown(self) -> None:
        return None


module = ExampleModule()