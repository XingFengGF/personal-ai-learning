"""HTTP routes; mounted automatically under ``/api/v1/__MODULE_NAME__``."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.kernel.contracts.context import RequestContext
from app.kernel.http.security import space_guard

router = APIRouter()


@router.get("/ping")
async def ping(
    ctx: RequestContext = Depends(space_guard),
) -> dict[str, str | None]:
    """Smoke route proving the module is mounted and the space guard works."""

    return {
        "module": "__MODULE_NAME__",
        "status": "ok",
        "space_id": str(ctx.space_id) if ctx.space_id else None,
    }