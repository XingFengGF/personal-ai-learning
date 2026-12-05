"""``memory`` 模块服务实现（唯一写入口，强制证据校验）。

写入三连（任一失败即 422 ``evidence_required``）：

1. ``source_event_ids`` 归一化后非空；
2. 每个 id 都能在同库 ``attempt_events``（只读 Core 镜像）里查到；
3. 这些事件必须属于**当前账号**（账号级记忆不得引用别人的证据）。

通过后事实落 ``user_memory_facts``；``space_id`` 只记录来源。创建是**幂等**的：
同一账号 + 同 ``fact_type`` + 同 ``content`` + 同证据集合的 active 事实已存在
时直接返回旧行（API 回 200），不产生重复断言。归档同样幂等。
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.kernel.contracts.context import RequestContext
from app.kernel.db.database import Database
from app.kernel.errors import NotFound, Unauthorized, ValidationFailed
from app.modules.memory.contracts import MemoryFactView, MemoryService
from app.modules.memory.models import (
    ATTEMPT_EVENTS_READ,
    MEMORY_FACT_STATUSES,
    UserMemoryFact,
)

#: 证据缺失/伪造/越权时的统一错误码（任务书固定 422）。
EVIDENCE_REQUIRED = "evidence_required"


def _normalize_ids(values: Iterable[UUID | str] | None) -> list[UUID]:
    """去重 + 保序 + 剔除非法值（非法值由调用方按「缺失」处理）。"""

    seen: set[UUID] = set()
    result: list[UUID] = []
    for value in values or ():
        try:
            parsed = value if isinstance(value, UUID) else UUID(str(value))
        except (ValueError, TypeError, AttributeError):
            continue
        if parsed in seen:
            continue
        seen.add(parsed)
        result.append(parsed)
    return result


@dataclass(frozen=True, slots=True)
class SourceEventView:
    """``attempt_events`` 只读投影（回查用；``user_id`` 仅内部校验，不对外）。"""

    attempt_id: UUID
    user_id: UUID
    space_id: UUID
    question_id: UUID
    knowledge_point_id: UUID | None
    evidence_type: str
    is_correct: bool
    created_at: datetime


class SqlMemoryService(MemoryService):
    """SQLAlchemy 实现；进程内单例，由 ``module.startup`` 注册。"""

    def __init__(self, db: Database) -> None:
        self._db = db

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _require_user(ctx: RequestContext) -> UUID:
        if ctx.user_id is None:
            raise Unauthorized("user_required", "该接口需要用户身份")
        return ctx.user_id

    @staticmethod
    def _to_view(fact: UserMemoryFact) -> MemoryFactView:
        return MemoryFactView(
            fact_id=fact.id,
            user_id=fact.user_id,
            space_id=fact.space_id,
            fact_type=fact.fact_type,
            content=fact.content,
            confidence=float(fact.confidence),
            source_event_ids=tuple(
                UUID(value) for value in (fact.source_event_ids or ())
            ),
            created_at=fact.created_at,
        )

    async def _load_events(
        self,
        session: AsyncSession,
        event_ids: Sequence[UUID],
    ) -> dict[UUID, SourceEventView]:
        if not event_ids:
            return {}
        table = ATTEMPT_EVENTS_READ
        rows = (
            await session.execute(
                select(
                    table.c.attempt_id,
                    table.c.space_id,
                    table.c.user_id,
                    table.c.question_id,
                    table.c.knowledge_point_id,
                    table.c.evidence_type,
                    table.c.is_correct,
                    table.c.created_at,
                ).where(table.c.attempt_id.in_(list(event_ids)))
            )
        ).all()
        events: dict[UUID, SourceEventView] = {}
        for row in rows:
            events[row.attempt_id] = SourceEventView(
                attempt_id=row.attempt_id,
                user_id=row.user_id,
                space_id=row.space_id,
                question_id=row.question_id,
                knowledge_point_id=row.knowledge_point_id,
                evidence_type=row.evidence_type,
                is_correct=bool(row.is_correct),
                created_at=row.created_at,
            )
        return events

    async def _validate_sources(
        self,
        session: AsyncSession,
        user_id: UUID,
        event_ids: Sequence[UUID],
    ) -> dict[UUID, SourceEventView]:
        """证据校验：非空 + 存在 + 归属本账号；任一失败抛 422。"""

        normalized = list(event_ids)
        if not normalized:
            raise ValidationFailed(
                EVIDENCE_REQUIRED,
                "记忆断言必须引用至少一条证据事件（source_event_ids 不能为空）",
                details={"reason": "empty_source_event_ids"},
            )
        events = await self._load_events(session, normalized)
        missing = [str(item) for item in normalized if item not in events]
        foreign = [
            str(item)
            for item in normalized
            if item in events and events[item].user_id != user_id
        ]
        if missing or foreign:
            reason = "unknown_source_event_ids" if missing else "foreign_source_event_ids"
            raise ValidationFailed(
                EVIDENCE_REQUIRED,
                "source_event_ids 必须全部是当前账号在 attempt_events 中可查的证据",
                details={
                    "reason": reason,
                    "missing": missing,
                    "foreign": foreign,
                },
            )
        return events

    async def _load_owned(
        self,
        session: AsyncSession,
        ctx: RequestContext,
        fact_id: UUID,
    ) -> UserMemoryFact:
        user_id = self._require_user(ctx)
        fact = await session.get(UserMemoryFact, fact_id)
        if fact is None or fact.user_id != user_id:
            raise NotFound("memory_fact_not_found", "记忆断言不存在")
        return fact

    # ------------------------------------------------------------------- write
    async def create_fact(
        self,
        ctx: RequestContext,
        *,
        fact_type: str,
        content: str,
        confidence: float,
        source_event_ids: Sequence[UUID] | None,
    ) -> tuple[UserMemoryFact, bool]:
        """返回 ``(fact, created)``；重复提交同一条断言时 ``created=False``。"""

        user_id = self._require_user(ctx)
        normalized = _normalize_ids(source_event_ids)
        async with self._db.session() as session:
            await self._validate_sources(session, user_id, normalized)
            existing = (
                (
                    await session.execute(
                        select(UserMemoryFact)
                        .where(
                            UserMemoryFact.user_id == user_id,
                            UserMemoryFact.fact_type == fact_type,
                            UserMemoryFact.content == content,
                            UserMemoryFact.status == "active",
                        )
                        .order_by(UserMemoryFact.created_at.desc())
                    )
                )
                .scalars()
                .all()
            )
            wanted = {str(item) for item in normalized}
            for candidate in existing:
                if set(candidate.source_event_ids or ()) == wanted:
                    return candidate, False

            fact = UserMemoryFact(
                user_id=user_id,
                space_id=ctx.space_id,
                fact_type=fact_type,
                content=content,
                source_event_ids=[str(item) for item in normalized],
                confidence=float(confidence),
                status="active",
            )
            session.add(fact)
            await session.flush()
            await session.refresh(fact)
        return fact, True

    async def archive_fact(
        self,
        ctx: RequestContext,
        fact_id: UUID,
    ) -> UserMemoryFact:
        async with self._db.session() as session:
            fact = await self._load_owned(session, ctx, fact_id)
            if fact.status != "archived":
                fact.status = "archived"
                await session.flush()
                await session.refresh(fact)
        return fact

    # -------------------------------------------------------------------- read
    async def list_facts(
        self,
        ctx: RequestContext,
        *,
        fact_type: str | None = None,
        status: str = "active",
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[UserMemoryFact], int]:
        user_id = self._require_user(ctx)
        if status not in MEMORY_FACT_STATUSES:
            raise ValidationFailed(
                "invalid_status",
                f"status 必须是 {MEMORY_FACT_STATUSES} 之一",
                details={"allowed": list(MEMORY_FACT_STATUSES)},
            )
        conditions = [
            UserMemoryFact.user_id == user_id,
            UserMemoryFact.status == status,
        ]
        if fact_type is not None:
            conditions.append(UserMemoryFact.fact_type == fact_type)
        async with self._db.session() as session:
            total = (
                await session.execute(
                    select(func.count())
                    .select_from(UserMemoryFact)
                    .where(*conditions)
                )
            ).scalar_one()
            rows = (
                (
                    await session.execute(
                        select(UserMemoryFact)
                        .where(*conditions)
                        .order_by(
                            UserMemoryFact.created_at.desc(),
                            UserMemoryFact.id.desc(),
                        )
                        .limit(max(1, min(int(limit), 200)))
                        .offset(max(0, int(offset)))
                    )
                )
                .scalars()
                .all()
            )
        return list(rows), int(total)

    async def list_fact_views(
        self,
        ctx: RequestContext,
        *,
        fact_type: str | None = None,
        status: str = "active",
    ) -> list[MemoryFactView]:
        """契约实现：账号级只读列表（不分页，V2 调用方自行截断）。"""

        rows, _ = await self.list_facts(
            ctx,
            fact_type=fact_type,
            status=status,
            limit=200,
            offset=0,
        )
        return [self._to_view(row) for row in rows]

    async def get_sources(
        self,
        ctx: RequestContext,
        fact_id: UUID,
    ) -> tuple[UserMemoryFact, list[SourceEventView]]:
        """回查证据事件；按 ``created_at`` 升序返回（承诺过的证据链顺序）。"""

        async with self._db.session() as session:
            fact = await self._load_owned(session, ctx, fact_id)
            event_ids = _normalize_ids(fact.source_event_ids)
            events = await self._load_events(session, event_ids)
        ordered = [events[item] for item in event_ids if item in events]
        ordered.sort(key=lambda event: (event.created_at, event.attempt_id))
        return fact, ordered


__all__ = [
    "EVIDENCE_REQUIRED",
    "SourceEventView",
    "SqlMemoryService",
]