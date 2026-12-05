"""HTTP 路由，自动挂载于 ``/api/v1/memory``。

记忆是**账号级**资源，所有接口都用 ``require_user``（space + user 都必须存在），
但过滤键只有 ``user_id``：同一账号在不同 space 看到的是同一份记忆。

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | ``/memory/facts`` | 创建断言（证据校验；重复提交幂等 → 200） |
| GET | ``/memory/facts`` | 列表（默认 active；``status=archived`` 可查归档） |
| POST | ``/memory/facts/{id}/archive`` | 归档（幂等） |
| GET | ``/memory/facts/{id}/sources`` | 回查证据事件 |
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status

from app.kernel.contracts.context import RequestContext
from app.kernel.errors import ServiceNotFound
from app.kernel.http.security import require_user
from app.modules.memory.contracts import MemoryService
from app.modules.memory.models import UserMemoryFact
from app.modules.memory.schemas import (
    MemoryFactCreateIn,
    MemoryFactListOut,
    MemoryFactOut,
    MemoryFactSourcesOut,
    MemorySourceEventOut,
)
from app.modules.memory.service import SourceEventView, SqlMemoryService

router = APIRouter()


def _service(request: Request) -> SqlMemoryService:
    module_ctx = request.app.state.ctx.with_module("memory")
    service = module_ctx.get_service(MemoryService)
    if not isinstance(service, SqlMemoryService):
        raise ServiceNotFound(
            "memory_service_unavailable", "SqlMemoryService 实现未注册"
        )
    return service


def _fact_out(fact: UserMemoryFact) -> MemoryFactOut:
    return MemoryFactOut(
        id=fact.id,
        user_id=fact.user_id,
        space_id=fact.space_id,
        fact_type=fact.fact_type,
        content=fact.content,
        source_event_ids=[UUID(value) for value in (fact.source_event_ids or ())],
        confidence=float(fact.confidence),
        status=fact.status,
        created_at=fact.created_at,
        updated_at=fact.updated_at,
    )


def _source_out(event: SourceEventView) -> MemorySourceEventOut:
    return MemorySourceEventOut(
        attempt_id=event.attempt_id,
        space_id=event.space_id,
        question_id=event.question_id,
        knowledge_point_id=event.knowledge_point_id,
        evidence_type=event.evidence_type,
        is_correct=event.is_correct,
        created_at=event.created_at,
    )


@router.post(
    "/facts",
    response_model=MemoryFactOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_fact(
    payload: MemoryFactCreateIn,
    request: Request,
    response: Response,
    ctx: RequestContext = Depends(require_user),
) -> MemoryFactOut:
    """创建记忆断言；无证据 / 伪造 id / 引用他人证据一律 422 ``evidence_required``。"""

    fact, created = await _service(request).create_fact(
        ctx,
        fact_type=payload.fact_type,
        content=payload.content,
        confidence=payload.confidence,
        source_event_ids=payload.source_event_ids,
    )
    if not created:
        # 幂等重放：同一断言不产生第二行。
        response.status_code = status.HTTP_200_OK
    return _fact_out(fact)


@router.get("/facts", response_model=MemoryFactListOut)
async def list_facts(
    request: Request,
    ctx: RequestContext = Depends(require_user),
    status_filter: str = Query(default="active", alias="status"),
    fact_type: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> MemoryFactListOut:
    rows, total = await _service(request).list_facts(
        ctx,
        fact_type=fact_type,
        status=status_filter,
        limit=limit,
        offset=offset,
    )
    return MemoryFactListOut(
        items=[_fact_out(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("/facts/{fact_id}/archive", response_model=MemoryFactOut)
async def archive_fact(
    fact_id: UUID,
    request: Request,
    ctx: RequestContext = Depends(require_user),
) -> MemoryFactOut:
    fact = await _service(request).archive_fact(ctx, fact_id)
    return _fact_out(fact)


@router.get("/facts/{fact_id}/sources", response_model=MemoryFactSourcesOut)
async def fact_sources(
    fact_id: UUID,
    request: Request,
    ctx: RequestContext = Depends(require_user),
) -> MemoryFactSourcesOut:
    """回查证据事件（按事件时间升序），证明该断言不是凭空生成的。"""

    fact, events = await _service(request).get_sources(ctx, fact_id)
    return MemoryFactSourcesOut(
        fact_id=fact.id,
        source_event_ids=[UUID(value) for value in (fact.source_event_ids or ())],
        events=[_source_out(event) for event in events],
    )