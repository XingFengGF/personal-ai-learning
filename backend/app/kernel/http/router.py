"""Kernel routes: health and module metadata."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Request

from app.kernel.contracts.context import get_optional_context

router = APIRouter(tags=["kernel"])


@router.get("/health")
async def health(request: Request) -> dict[str, Any]:
    """Liveness + DB readiness; a broken DB yields ``degraded``, not 500."""

    settings = request.app.state.settings
    db = request.app.state.db
    try:
        db_ok = await asyncio.wait_for(db.ping(), timeout=2.0)
    except TimeoutError:
        db_ok = False
    except Exception:  # noqa: BLE001 - health must stay a 200 probe
        db_ok = False
    ctx = get_optional_context()
    return {
        "status": "ok" if db_ok else "degraded",
        "app": settings.app_name,
        "env": settings.env,
        "db": "ok" if db_ok else "unavailable",
        "request_id": ctx.request_id if ctx else getattr(request.state, "request_id", "-"),
    }


@router.get("/_meta/modules")
async def list_modules(request: Request) -> list[dict[str, Any]]:
    """Return name/version/depends_on/prefix/loaded (+started/error) per module."""

    return request.app.state.registry.summary()