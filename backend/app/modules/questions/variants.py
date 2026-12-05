"""变式题（P2-3 / C-11）与相似题（P1-20 question side）服务。

职责边界（DOMAIN_MAP §2.1 / 项目书 8.3）：

* 本文件**只**负责题目之间的「相似 / 变式」关系与排序，不写题目内容；
* 可见性一律复用 :class:`SqlQuestionBankService` 的 ``visible_clause`` /
  ``is_visible``，本文件不另写一套跨 space 规则；
* 不判分、不写作答证据。E3 复测需要「最近已作答」时，只**只读**镜像
  ``attempt_events`` 的四列（与 ``platform`` 只读镜像 ``pii_scrub_logs`` 同一
  先例），绝不 INSERT/UPDATE/DELETE ``attempt_events``——它的唯一写入口仍然是
  ``EvidenceEventStore``；
* 没有变式题时返回 ``degraded=True`` + ``None``，绝不造假题（项目书 4.4 的
  兜底口径）。

排序（相似题，完全确定性）::

    (-共享知识点个数, |难度差|, 质量等级 A<B<C, question_id 字符串升序)

难度差窗口默认 ``0.15``（P1-20 验收口径）；``difficulty`` 为空的原题不做难度
过滤，候选侧缺少 ``difficulty`` 时在该题有难度值的情况下无法满足窗口。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Iterable
from uuid import UUID, uuid4

from sqlalchemy import (
    Column,
    DateTime,
    MetaData,
    Table,
    Uuid,
    select,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.kernel.contracts.context import RequestContext
from app.kernel.db.database import Database
from app.kernel.errors import (
    Conflict,
    Forbidden,
    ValidationFailed,
)
from app.modules.questions.models import VARIANT_TYPES, Question, QuestionVariant
from app.modules.questions.service import QuestionRecord, SqlQuestionBankService

#: 相似题难度窗口（P1-20：|Δdifficulty| ≤ 0.15）。
DEFAULT_DIFFICULTY_TOLERANCE = 0.15
#: 相似题「已作答冷却」窗口：默认 24h 内作答过的题不再出现在相似题里。
DEFAULT_COOLDOWN_HOURS = 24
#: 单次扫描上限（与 ``service`` 的 ``_SCAN_CAP`` 对齐，过滤后分页）。
_SCAN_CAP = 1000
#: 题干预览长度（相似题只回预览，不回答案）。
_STEM_PREVIEW_CHARS = 80
_QUALITY_RANK = {"A": 0, "B": 1, "C": 2}

#: 只读镜像：``attempts`` 拥有 ``attempt_events`` 的唯一写入口，这里声明四列
#: 仅用于「最近已作答」冷却判定（SELECT only）。跨模块只能 import contracts，
#: 因此不 import ``app.modules.attempts.models``（与 ``platform`` 只读镜像
#: ``pii_scrub_logs`` 同一先例）。
ATTEMPT_EVENTS = Table(
    "attempt_events",
    MetaData(),
    Column("question_id", Uuid(as_uuid=True), primary_key=True),
    Column("space_id", Uuid(as_uuid=True), nullable=False),
    Column("user_id", Uuid(as_uuid=True), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)


@dataclass(frozen=True, slots=True)
class VariantLink:
    """One directed (source → variant) link plus the variant's projection."""

    variant_id: UUID
    source_question_id: UUID
    variant_question_id: UUID
    variant_type: str
    created_by: UUID | None
    created_at: datetime
    question: QuestionRecord


@dataclass(frozen=True, slots=True)
class SimilarMatch:
    """A deterministically ranked similar question (never carries the answer)."""

    question_id: UUID
    question_type: str
    difficulty: float | None
    difficulty_delta: float | None
    shared_knowledge_point_ids: tuple[UUID, ...]
    quality_grade: str
    scope: str
    stem_preview: str

    @property
    def shared_count(self) -> int:
        return len(self.shared_knowledge_point_ids)


@dataclass(frozen=True, slots=True)
class RetestChoice:
    """E3 复测选题结果；``degraded`` 时 ``link`` 必为 ``None``。"""

    source_question_id: UUID
    link: VariantLink | None
    degraded: bool
    reason: str


class QuestionVariantService:
    """Variants / similar questions / retest selection (stateless per request)."""

    def __init__(
        self,
        db: Database,
        questions: SqlQuestionBankService,
    ) -> None:
        self._db = db
        self._questions = questions

    # ------------------------------------------------------------------ variants
    async def create_variant(
        self,
        ctx: RequestContext,
        source_question_id: UUID,
        *,
        variant_question_id: UUID,
        variant_type: str = "same_concept",
    ) -> VariantLink:
        """Link ``variant_question_id`` as a variant of ``source_question_id``."""

        if variant_type not in VARIANT_TYPES:
            raise ValidationFailed(
                code="invalid_variant_type",
                message=f"不支持的变式类型：{variant_type}",
                details={"allowed": list(VARIANT_TYPES)},
            )
        if source_question_id == variant_question_id:
            raise ValidationFailed(
                code="variant_self_link",
                message="题目不能作为自身的变式题",
            )
        await self._require_curator(ctx)
        # 两侧都必须对调用者可见：跨 space 的题不可能被「关联」进来。
        await self._questions.get_question_record(ctx, source_question_id)
        variant = await self._questions.get_question_record(ctx, variant_question_id)

        async with self._db.session() as session:
            existing = await self._existing_link(
                session, source_question_id, variant_question_id
            )
            if existing is not None:
                raise Conflict(
                    code="variant_already_linked",
                    message="该变式关系已存在",
                    details={
                        "source_question_id": str(source_question_id),
                        "variant_question_id": str(variant_question_id),
                    },
                )
            row = QuestionVariant(
                id=uuid4(),
                source_question_id=source_question_id,
                variant_question_id=variant_question_id,
                variant_type=variant_type,
                created_by=ctx.user_id,
            )
            session.add(row)
            try:
                await session.flush()
            except IntegrityError as exc:  # concurrent insert won the race
                raise Conflict(
                    code="variant_already_linked",
                    message="该变式关系已存在",
                ) from exc
            await session.refresh(row)
        return VariantLink(
            variant_id=row.id,
            source_question_id=row.source_question_id,
            variant_question_id=row.variant_question_id,
            variant_type=row.variant_type,
            created_by=row.created_by,
            created_at=row.created_at,
            question=variant,
        )

    async def list_variants(
        self,
        ctx: RequestContext,
        source_question_id: UUID,
    ) -> list[VariantLink]:
        """Visible variants of one question, oldest first (deterministic)."""

        await self._questions.get_question_record(ctx, source_question_id)
        clause = await self._questions.visible_clause(ctx)
        stmt = (
            select(QuestionVariant, Question)
            .join(Question, Question.id == QuestionVariant.variant_question_id)
            .where(
                QuestionVariant.source_question_id == source_question_id,
                clause,
            )
            .order_by(
                QuestionVariant.created_at.asc(),
                QuestionVariant.id.asc(),
            )
            .limit(_SCAN_CAP)
        )
        async with self._db.session() as session:
            rows = (await session.execute(stmt)).all()
        return [
            VariantLink(
                variant_id=link.id,
                source_question_id=link.source_question_id,
                variant_question_id=link.variant_question_id,
                variant_type=link.variant_type,
                created_by=link.created_by,
                created_at=link.created_at,
                question=self._questions.to_record(question),
            )
            for link, question in rows
        ]

    async def variant_for_retest(
        self,
        ctx: RequestContext,
        source_question_id: UUID,
        *,
        cooldown_hours: int = DEFAULT_COOLDOWN_HOURS,
    ) -> RetestChoice:
        """Pick one usable variant for E3 retest, else explicit degradation."""

        links = await self.list_variants(ctx, source_question_id)
        if not links:
            return RetestChoice(
                source_question_id=source_question_id,
                link=None,
                degraded=True,
                reason="no_variant_available",
            )
        cooled = await self._recently_answered_ids(ctx, hours=cooldown_hours)
        usable = [link for link in links if link.variant_question_id not in cooled]
        if not usable:
            return RetestChoice(
                source_question_id=source_question_id,
                link=None,
                degraded=True,
                reason="variants_cooling_down",
            )
        return RetestChoice(
            source_question_id=source_question_id,
            link=usable[0],
            degraded=False,
            reason="variant_selected",
        )

    # ------------------------------------------------------------------ similar
    async def find_similar(
        self,
        ctx: RequestContext,
        question_id: UUID,
        *,
        limit: int = 5,
        difficulty_tolerance: float = DEFAULT_DIFFICULTY_TOLERANCE,
        cooldown_hours: int = DEFAULT_COOLDOWN_HOURS,
        exclude_question_ids: Iterable[UUID] = (),
    ) -> list[SimilarMatch]:
        """Same knowledge point + same type + |Δdifficulty| ≤ tolerance."""

        bounded = max(1, min(int(limit), 50))
        source = await self._questions.get_question_record(ctx, question_id)
        wanted = {str(node_id) for node_id in source.knowledge_point_ids}
        if not wanted:
            return []
        tolerance = max(0.0, float(difficulty_tolerance))
        excluded = {question_id}
        for item in exclude_question_ids:
            try:
                excluded.add(item if isinstance(item, UUID) else UUID(str(item)))
            except (ValueError, TypeError):
                continue
        if cooldown_hours > 0:
            excluded |= await self._recently_answered_ids(
                ctx, hours=cooldown_hours
            )

        clause = await self._questions.visible_clause(ctx)
        stmt = select(Question).where(
            clause,
            Question.id != question_id,
            Question.question_type == source.question_type,
        )
        epsilon = 1e-9
        if source.difficulty is not None:
            stmt = stmt.where(
                Question.difficulty.is_not(None),
                Question.difficulty
                >= max(0.0, source.difficulty - tolerance - epsilon),
                Question.difficulty
                <= min(1.0, source.difficulty + tolerance + epsilon),
            )
        stmt = stmt.order_by(Question.created_at.desc(), Question.id).limit(
            _SCAN_CAP
        )
        async with self._db.session() as session:
            rows = (await session.execute(stmt)).scalars().all()

        matched: list[SimilarMatch] = []
        for row in rows:
            if row.id in excluded:
                continue
            shared = tuple(
                node_id
                for node_id in row.knowledge_point_ids or ()
                if str(node_id) in wanted
            )
            if not shared:
                continue
            delta: float | None = None
            if source.difficulty is not None:
                if row.difficulty is None:
                    continue
                delta = round(abs(float(row.difficulty) - source.difficulty), 6)
                if delta > tolerance + epsilon:
                    continue
            matched.append(
                SimilarMatch(
                    question_id=row.id,
                    question_type=row.question_type,
                    difficulty=row.difficulty,
                    difficulty_delta=delta,
                    shared_knowledge_point_ids=tuple(
                        _as_uuid(node_id) for node_id in shared
                    ),
                    quality_grade=row.quality_grade,
                    scope=row.scope,
                    stem_preview=_stem_preview(row.stem),
                )
            )
        matched.sort(
            key=lambda item: (
                -item.shared_count,
                item.difficulty_delta if item.difficulty_delta is not None else 2.0,
                _QUALITY_RANK.get(item.quality_grade, 9),
                str(item.question_id),
            )
        )
        return matched[:bounded]

    # ------------------------------------------------------------------ helpers
    async def _require_curator(self, ctx: RequestContext) -> None:
        if await self._questions.can_curate_questions(ctx):
            return
        raise Forbidden(
            code="variant_requires_curator",
            message="只有平台管理员或本 space 的 owner/teacher 可以维护变式题",
        )

    async def _existing_link(
        self,
        session: AsyncSession,
        source_question_id: UUID,
        variant_question_id: UUID,
    ) -> QuestionVariant | None:
        return (
            await session.execute(
                select(QuestionVariant).where(
                    QuestionVariant.source_question_id == source_question_id,
                    QuestionVariant.variant_question_id == variant_question_id,
                )
            )
        ).scalar_one_or_none()

    async def _recently_answered_ids(
        self,
        ctx: RequestContext,
        *,
        hours: int,
    ) -> set[UUID]:
        """Read-only cooldown lookup; never writes ``attempt_events``."""

        if hours <= 0 or ctx.user_id is None or ctx.space_id is None:
            return set()
        cutoff = datetime.now(UTC) - timedelta(hours=int(hours))
        stmt = (
            select(ATTEMPT_EVENTS.c.question_id)
            .where(
                ATTEMPT_EVENTS.c.space_id == ctx.space_id,
                ATTEMPT_EVENTS.c.user_id == ctx.user_id,
                ATTEMPT_EVENTS.c.created_at >= cutoff,
            )
            .distinct()
        )
        try:
            async with self._db.session() as session:
                rows = (await session.execute(stmt)).scalars().all()
        except Exception:  # noqa: BLE001 - cooldown is best-effort, never fatal
            return set()
        return {row for row in rows if row is not None}


def _as_uuid(value: Any) -> UUID:
    return value if isinstance(value, UUID) else UUID(str(value))


def _stem_preview(value: Any) -> str:
    text = value.strip() if isinstance(value, str) else ""
    if len(text) <= _STEM_PREVIEW_CHARS:
        return text
    return f"{text[:_STEM_PREVIEW_CHARS]}…"


__all__ = [
    "ATTEMPT_EVENTS",
    "DEFAULT_COOLDOWN_HOURS",
    "DEFAULT_DIFFICULTY_TOLERANCE",
    "QuestionVariantService",
    "RetestChoice",
    "SimilarMatch",
    "VariantLink",
]