"""The module protocol every ``app/modules/<name>/module.py`` must satisfy."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from fastapi import APIRouter

from app.kernel.context import ModuleContext


@runtime_checkable
class ModuleSpec(Protocol):
    """Self-contained business module contract.

    ``name`` must equal the folder name. ``module.py`` must export an object
    named ``module`` implementing this protocol.
    """

    name: str
    version: str
    depends_on: tuple[str, ...]
    router: APIRouter | None

    async def startup(self, ctx: ModuleContext) -> None:
        """Register services / listeners; called in dependency order."""

    async def shutdown(self) -> None:
        """Release resources; called in reverse dependency order."""