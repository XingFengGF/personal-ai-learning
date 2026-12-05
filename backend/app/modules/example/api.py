"""Example HTTP routes. The router is mounted at ``/api/v1/example``."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app.kernel.contracts.context import RequestContext
from app.kernel.errors import ServiceNotFound
from app.kernel.http.security import space_guard
from app.modules.example.contracts import ExampleService
from app.modules.example.schemas import (
    ContextInfo,
    ModuleInfo,
    PingResponse,
)
from app.modules.example.service import DefaultExampleService

router = APIRouter()


@router.get("/ping", response_model=PingResponse)
async def ping(
    request: Request,
    ctx: RequestContext = Depends(space_guard),
) -> PingResponse:
    """Return request context, module metadata and a DI-resolved service value."""

    module_ctx = request.app.state.ctx.with_module("example")
    try:
        service = module_ctx.get_service(ExampleService)
    except ServiceNotFound:
        # Demo-only fallback so a plain TestClient(app) without lifespan still
        # exercises the route; production startup always registers the service.
        service = DefaultExampleService()
    registry = request.app.state.registry
    spec = registry.get("example")
    row = next(
        (item for item in registry.summary() if item["name"] == "example"),
        None,
    )
    return PingResponse(
        pong=True,
        module=ModuleInfo(
            name=spec.name,
            version=spec.version,
            prefix=(row or {}).get("prefix"),
        ),
        context=ContextInfo(
            user_id=ctx.user_id,
            space_id=ctx.space_id,
            role=ctx.role,
            request_id=ctx.request_id,
            trace_id=ctx.trace_id,
        ),
        service_message=service.greeting().message,
    )