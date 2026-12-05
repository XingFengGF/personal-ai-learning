"""V1 scheduling kernel: fixed intervals + prerequisite gap + capacity ledger.

This is the module that *owns* the production scheduler. ``attempts`` owns
``user_knowledge_states``; planning never imports or writes its models. The
computed next review time is broadcast as ``review.scheduled`` so the attempts
module can persist ``next_review_at`` / ``sched_step`` itself.

Since 6.2.3 the daily quota is a **time ledger** (minutes → items) rather than
the raw sum of the category caps; since 6.2.1 it is clipped by an exam date.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Iterable, Mapping
from uuid import UUID, uuid4

from sqlalchemy import (
    Column,
    DateTime,
    Integer,
    MetaData,
    String,
    Table,
    Uuid,
    and_,
    func,
    or_,
    select,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.kernel.contracts.context import RequestContext
from app.kernel.contracts.scheduler import (
    CapacityLedgerEntry,
    DailyCapacity,
    ReviewCandidate,
    ReviewSchedule,
    ReviewScheduler,
    SchedulerKernel,
)
from app.kernel.db.types import JSONB
from app.kernel.errors import NotFound, ValidationFailed
from app.kernel.events import Events
from app.modules.planning.capacity import (
    DEFAULT_COMPLETION_FACTOR,
    DEFAULT_EMA_ALPHA,
    DEFAULT_EXAM_BOOST_DAYS,
    DEFAULT_EXAM_WINDOW_DAYS,
    DEFAULT_ITEM_SECONDS,
    AllocationOutcome,
    avg_sec_by_kind,
    compute_completion_factor,
    compute_raw_capacity,
    default_item_seconds_map,
    plan_allocation,
    update_duration_ema,
    weighted_average_seconds,
)
from app.modules.planning.domain import (
    CATEGORY_ITEM_KIND,
    ITEM_KINDS,
    OPEN_TASK_STATUSES,
    TASK_TYPE_ITEM_KIND,
    ensure_utc,
    today_utc,
    utcnow,
)
from app.modules.planning.intervals import (
    effective_interval_days,
    fixed_interval_due,
    normalize_intervals,
    normalize_scale,
    step_after_event,
)
from app.modules.planning.models import CapacityLedger, ExamDate, Task
from app.modules.planning.state_sync import load_scheduled_states

DEFAULT_PREREQ_FLOOR = 0.35
DEFAULT_REVIEW_LIMIT_WINDOW = 200
DEFAULT_DAILY_MINUTES = 60

logger = logging.getLogger(__name__)

#: 6.2.2 prerequisite walk depth (three generations of prerequisites).
PREREQ_MAX_DEPTH = 3
PREREQUISITE_RELATION = "prerequisite"
OVERRIDE_ADD = "add"
OVERRIDE_REMOVE = "remove"
_CUSTOM_PREREQS_KEY = "custom_prereqs"
#: Bind-parameter ceiling for the batched id lookups. PostgreSQL allows 65535
#: parameters and SQLite at least 32766, so 800 never trips either engine.
_NODE_ID_CHUNK = 800

# ---------------------------------------------------------------------------
# Read-only Core mirrors of the knowledge-graph tables ``prereq_gap`` walks.
#
# ``knowledge`` owns ``knowledge_nodes`` / ``knowledge_edges`` /
# ``space_graph_overrides``; planning only *reads* them, never writes and never
# imports the module's internals (only ``knowledge.contracts`` is importable
# across modules). This is the same pattern as ``selector.ATTEMPT_EVENTS_READ``
# for ``attempt_events``: a ``SELECT``-only mirror that lets one selection
# resolve the prerequisite closure of every candidate with a handful of ``IN``
# queries instead of one five-query graph walk per knowledge point.
# ---------------------------------------------------------------------------
KNOWLEDGE_NODES_READ = Table(
    "knowledge_nodes",
    MetaData(),
    Column("id", Uuid(as_uuid=True), primary_key=True),
    Column("stage_tag", String(32), nullable=False),
    Column("subject", String(64), nullable=False),
    Column("code", String(160), nullable=False),
    Column("graph_version", String(64), nullable=True),
    Column("ordinal", Integer, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)

KNOWLEDGE_EDGES_READ = Table(
    "knowledge_edges",
    MetaData(),
    Column("id", Uuid(as_uuid=True), primary_key=True),
    Column("from_node_id", Uuid(as_uuid=True), nullable=False),
    Column("to_node_id", Uuid(as_uuid=True), nullable=False),
    Column("relation_type", String(32), nullable=False),
    Column("graph_version", String(64), nullable=True),
)

SPACE_GRAPH_OVERRIDES_READ = Table(
    "space_graph_overrides",
    MetaData(),
    Column("id", Uuid(as_uuid=True), primary_key=True),
    Column("space_id", Uuid(as_uuid=True), nullable=False),
    Column("node_id", Uuid(as_uuid=True), nullable=False),
    Column("override_type", String(16), nullable=False),
    Column("payload", JSONB, nullable=False),
)


def _version_equals(column: Any, version: str | None) -> Any:
    """NULL-safe ``graph_version`` predicate (NULL means "unversioned")."""

    return column.is_(None) if version is None else column == version


def _as_uuid(value: Any) -> UUID | None:
    """Parse a payload UUID (``str`` / ``UUID``); anything else is ignored."""

    if isinstance(value, UUID):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return UUID(value.strip())
        except ValueError:
            return None
    return None


@dataclass(frozen=True, slots=True)
class _NodeSnapshot:
    """Columns of one ``knowledge_nodes`` row that the walk needs."""

    stage_tag: str
    subject: str
    code: str
    graph_version: str | None
    ordinal: int


@dataclass(frozen=True, slots=True)
class _OverrideSnapshot:
    """Space trim of one node (8.4): removal, re-add and custom prerequisites."""

    removed: bool = False
    added: bool = False
    custom_prereqs: tuple[UUID, ...] = ()


@dataclass(frozen=True, slots=True)
class _PrereqSnapshot:
    """Everything one batched prerequisite evaluation needs (5-7 queries)."""

    #: requested node id -> its row (existence + version resolution input)
    nodes: Mapping[UUID, _NodeSnapshot]
    #: requested node id -> graph version the walk runs on
    versions: Mapping[UUID, str | None]
    #: requested node id -> walk start (itself unless remapped by code)
    starts: Mapping[UUID, UUID]
    #: node id -> space trim (absent node = visible)
    overrides: Mapping[UUID, _OverrideSnapshot]
    #: graph version -> {to_node: (from_node, ...)} for prerequisite edges
    adjacency: Mapping[str | None, Mapping[UUID, tuple[UUID, ...]]]
    #: node id -> (ordinal, code); membership = the node exists at all
    meta: Mapping[UUID, tuple[int, str]]


def _is_hidden(
    overrides: Mapping[UUID, _OverrideSnapshot],
    node_id: UUID,
) -> bool:
    """``remove`` without a matching ``add`` hides the node in this space."""

    override = overrides.get(node_id)
    return override is not None and override.removed and not override.added


@dataclass(frozen=True, slots=True)
class TimeLedger:
    """6.2.3 时间账本的一次投影（纯数据，便于测试手算对比）。"""

    daily_minutes: int
    weighted_avg_sec: float
    completion_factor: float
    raw_capacity: int
    quota: int
    cap_sum: int
    avg_minutes_by_type: dict[str, float] = field(default_factory=dict)
    shares: dict[str, float] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "daily_minutes": self.daily_minutes,
            "weighted_avg_sec": self.weighted_avg_sec,
            "completion_factor": self.completion_factor,
            "raw_capacity": self.raw_capacity,
            "quota": self.quota,
            "cap_sum": self.cap_sum,
            "avg_minutes_by_type": dict(self.avg_minutes_by_type or {}),
            "shares": dict(self.shares or {}),
        }


@dataclass(frozen=True, slots=True)
class CapacityReport:
    """Capacity allocation result plus the persisted ledger snapshot."""

    entry: CapacityLedgerEntry
    outcome: AllocationOutcome
    weekly_ability_count: int
    day: Any
    used_minutes: int = 0
    time_ledger: TimeLedger | None = None
    exam_date: date | None = None
    days_to_exam: int | None = None
    replayed: bool = False


@dataclass(frozen=True, slots=True)
class CapacitySnapshot:
    """Read-only view of today's ledger for ``GET /capacity/today``."""

    day: Any
    entry: CapacityLedgerEntry
    used_minutes: int
    quota: int
    remaining: int
    time_ledger: TimeLedger | None = None
    exam_date: date | None = None
    days_to_exam: int | None = None


class PlanningScheduler(SchedulerKernel):
    """The single production implementation of ``SchedulerKernel``."""

    algorithm = "fixed_interval"
    version = "v1"

    def __init__(
        self,
        *,
        config: Any,
        db: Any,
        events: Any | None = None,
        knowledge_graph: Any | None = None,
        knowledge_states: Any | None = None,
    ) -> None:
        self._config = config
        self._db = db
        self._events = events
        self._knowledge_graph = knowledge_graph
        self._knowledge_states = knowledge_states

    # ------------------------------------------------------------------ config
    def scheduler_config(self, ctx: RequestContext) -> dict[str, Any]:
        """Return the effective ``scheduler`` section (never mutated)."""

        section = self._config.get(ctx.space_id, "scheduler")
        return section if isinstance(section, dict) else {}

    def poc_enabled(self, ctx: RequestContext) -> bool:
        """FSRS is a separate offline PoC; it must stay disabled in V1."""

        section = self._config.get(ctx.space_id, "scheduler_poc")
        if isinstance(section, dict):
            return bool(section.get("enabled", False))
        return bool(section) if isinstance(section, bool) else False

    def _intervals(self, ctx: RequestContext) -> tuple[tuple[int, ...], float]:
        section = self.scheduler_config(ctx)
        intervals = normalize_intervals(section.get("intervals_days"))
        scale = normalize_scale(section.get("interval_scale", 1.0))
        return intervals, scale

    def effective_interval_days(self, ctx: RequestContext, step: int) -> int:
        """``eff(s)`` for the current space (6.2.1 table / overdue detection)."""

        intervals, scale = self._intervals(ctx)
        return effective_interval_days(step, intervals, scale)

    def expected_item_seconds(self, ctx: RequestContext, category: str = "review") -> float:
        """Expected seconds for ``pass`` vs ``pass_slow`` (2× threshold)."""

        section = self._config.get(ctx.space_id, "capacity")
        section = section if isinstance(section, dict) else {}
        defaults = default_item_seconds_map(section)
        kind = CATEGORY_ITEM_KIND.get(category, "review")
        return float(defaults.get(kind, DEFAULT_ITEM_SECONDS))

    # -------------------------------------------------------------- contract 1
    async def fixed_interval_due(
        self,
        ctx: RequestContext,
        *,
        step: int,
        base: datetime | None = None,
        exam_date: date | None = None,
    ) -> datetime:
        """``base + eff(step)`` days, UTC; out-of-range steps use the last entry.

        With ``exam_date`` (6.2.1 考试倒计时) the interval is additionally capped
        at ``max(1, floor(days_to_exam / 2))`` and the result is never later
        than the exam date itself.

        FSRS is an offline PoC only: if someone flips ``scheduler_poc.enabled``
        on, V1 refuses to compute a production due date instead of silently
        running two schedulers.
        """

        if self.poc_enabled(ctx):
            raise ValidationFailed(
                "scheduler_poc_enabled",
                "scheduler_poc.enabled 必须为 false：FSRS 不得进入 V1 生产调度",
            )
        intervals, scale = self._intervals(ctx)
        start = ensure_utc(base or utcnow())
        days = effective_interval_days(step, intervals, scale)
        if exam_date is not None and exam_date >= start.date():
            days_to_exam = (exam_date - start.date()).days
            # 6.2.1 考试倒计时：eff(s) ← min(eff(s), max(1, floor(days/2)))
            days = min(days, max(1, days_to_exam // 2))
            due = start + timedelta(days=days)
            if due.date() > exam_date:
                # 裁剪到考试日当天（保留时刻），due 永不超过 exam_date。
                due = datetime.combine(exam_date, start.timetz())
                if due < start:
                    due = start
            return due
        return fixed_interval_due(step, base=start, intervals=intervals, scale=scale)

    # -------------------------------------------------------------- contract 2
    async def prereq_gap(
        self,
        ctx: RequestContext,
        *,
        user_id: UUID,
        knowledge_point_id: UUID,
    ) -> float | None:
        """Return the prerequisite mastery gap, or ``None`` when not collapsed.

        ``gap = prereq_floor - mastery_estimate`` for the worst prerequisite
        that has at least two independent samples. ``n_ind < 2`` is *never*
        treated as collapsed (uniform prior / one-off slips must not suppress).

        This is the single-node entry of the same rule :meth:`prereq_gaps`
        applies to a whole candidate set; a selection calls the batch method so
        the graph is walked once per set instead of once per candidate.
        """

        graph = self._knowledge_graph
        states = self._knowledge_states
        if graph is None or states is None:
            return None
        prerequisites = await graph.prerequisite_ids(
            ctx, knowledge_point_id, max_depth=PREREQ_MAX_DEPTH
        )
        if not prerequisites:
            return None
        floor = self._prereq_floor(ctx)
        # Same state reads as before: one ``get_state`` per prerequisite, the
        # collapsed/insufficient-evidence rule stays in one helper.
        by_point: dict[UUID, Any] = {}
        for prerequisite_id in prerequisites:
            if prerequisite_id == knowledge_point_id:
                continue
            by_point[prerequisite_id] = await states.get_state(
                ctx, user_id, prerequisite_id
            )
        return self._worst_prereq_gap(
            prerequisites, by_point, floor, exclude=knowledge_point_id
        )

    async def prereq_gaps(
        self,
        ctx: RequestContext,
        *,
        user_id: UUID,
        knowledge_point_ids: Iterable[UUID],
    ) -> dict[UUID, float | None]:
        """Batch form of :meth:`prereq_gap` for one whole candidate set.

        Returns ``{knowledge_point_id: gap_or_None}`` with exactly the values
        :meth:`prereq_gap` would return per point, but resolves the whole set
        with a constant number of queries: one space-override read, one node
        read, one latest-version read, (at most) one version remap read, one
        prerequisite-edge read and the ordinal/code read for the reachable
        nodes — then one ``list_states`` call for the union of the ancestors.
        Repeated selections and larger candidate sets therefore stay flat
        instead of costing one five-query graph walk per knowledge point.

        The batch path reads the knowledge tables through the read-only
        mirrors above, so it is only taken when the injected graph facade is
        backed by this scheduler's own database; every other implementation
        (unit-test fakes, an alternative kernel) keeps the per-node
        ``prerequisite_ids`` contract path, and so does a mirror read miss.
        """

        requested = tuple(dict.fromkeys(knowledge_point_ids))
        if not requested:
            return {}
        if self._knowledge_graph is None or self._knowledge_states is None:
            return dict.fromkeys(requested)
        if not self._shares_knowledge_tables():
            return await self._prereq_gaps_per_node(ctx, user_id, requested)
        try:
            snapshot = await self._load_prereq_snapshot(ctx, requested)
        except Exception:  # noqa: BLE001 - a mirrored read miss degrades, never breaks
            logger.warning(
                "知识图谱批量预取失败，退回逐点 prereq_gap（space=%s）",
                ctx.space_id,
                exc_info=True,
            )
            return await self._prereq_gaps_per_node(ctx, user_id, requested)

        # NotFound for a missing/hidden node stays exactly as loud as before.
        closures = self._prerequisite_closures(snapshot, requested, ctx.space_id)
        floor = self._prereq_floor(ctx)
        ancestors = tuple(
            dict.fromkeys(
                point_id for closure in closures.values() for point_id in closure
            )
        )
        by_point: dict[UUID, Any] = {}
        if ancestors:
            for state in await self._knowledge_states.list_states(
                ctx, user_id, knowledge_point_ids=ancestors
            ):
                point_id = getattr(state, "knowledge_point_id", None)
                if point_id is not None:
                    by_point[point_id] = state
        return {
            point_id: self._worst_prereq_gap(
                closures.get(point_id, ()), by_point, floor, exclude=point_id
            )
            for point_id in requested
        }

    async def _prereq_gaps_per_node(
        self,
        ctx: RequestContext,
        user_id: UUID,
        requested: tuple[UUID, ...],
    ) -> dict[UUID, float | None]:
        """Contract fallback: one :meth:`prereq_gap` call per knowledge point."""

        return {
            point_id: await self.prereq_gap(
                ctx, user_id=user_id, knowledge_point_id=point_id
            )
            for point_id in requested
        }

    def _prereq_floor(self, ctx: RequestContext) -> float:
        return float(
            self.scheduler_config(ctx).get("prereq_floor", DEFAULT_PREREQ_FLOOR)
        )

    @staticmethod
    def _worst_prereq_gap(
        prerequisites: Iterable[UUID],
        states_by_point: Mapping[UUID, Any],
        floor: float,
        *,
        exclude: UUID,
    ) -> float | None:
        """Worst collapsed prerequisite (``prereq_floor - mastery``) or ``None``."""

        worst: float | None = None
        for prerequisite_id in prerequisites:
            if prerequisite_id == exclude:
                continue
            state = states_by_point.get(prerequisite_id)
            if state is None:
                continue
            independent = int(getattr(state, "independent_sample_count", 0) or 0)
            if independent < 2:
                # Evidence is insufficient: never declare a prerequisite gap.
                continue
            mastery = float(getattr(state, "mastery_prob", 0.0) or 0.0)
            if mastery >= floor:
                continue
            gap = floor - mastery
            worst = gap if worst is None else max(worst, gap)
        return worst

    # ------------------------------------------------- prerequisite batch I/O
    def _shares_knowledge_tables(self) -> bool:
        """True when the injected graph facade reads this scheduler's database.

        The batch path mirrors ``knowledge``'s tables, so it may only be used
        when both collaborators point at the same database; a fake or an
        alternative implementation must keep the contract path.
        """

        graph_db = getattr(self._knowledge_graph, "_db", None)
        if graph_db is None:
            return False
        if graph_db is self._db:
            return True
        url = getattr(self._db, "url", None)
        return url is not None and getattr(graph_db, "url", None) == url

    async def _load_prereq_snapshot(
        self,
        ctx: RequestContext,
        requested: tuple[UUID, ...],
    ) -> _PrereqSnapshot:
        """Read everything one batched prerequisite evaluation needs."""

        async with self._db.session() as session:
            overrides = await self._load_graph_overrides(session, ctx.space_id)
            nodes = await self._load_snapshot_nodes(session, requested)
            versions = await self._resolve_graph_versions(session, nodes)
            starts = await self._resolve_walk_starts(session, nodes, versions)
            adjacency = await self._load_prerequisite_edges(
                session, set(versions.values())
            )
            meta = await self._load_node_meta(
                session, nodes, adjacency, overrides, starts
            )
        return _PrereqSnapshot(
            nodes=nodes,
            versions=versions,
            starts=starts,
            overrides=overrides,
            adjacency=adjacency,
            meta=meta,
        )

    @staticmethod
    async def _load_graph_overrides(
        session: AsyncSession,
        space_id: UUID | None,
    ) -> dict[UUID, _OverrideSnapshot]:
        """All space trims of one space (small, indexed by ``space_id``)."""

        if space_id is None:
            return {}
        rows = (
            await session.execute(
                select(
                    SPACE_GRAPH_OVERRIDES_READ.c.node_id,
                    SPACE_GRAPH_OVERRIDES_READ.c.override_type,
                    SPACE_GRAPH_OVERRIDES_READ.c.payload,
                ).where(SPACE_GRAPH_OVERRIDES_READ.c.space_id == space_id)
            )
        ).all()
        removed: set[UUID] = set()
        added: set[UUID] = set()
        custom: dict[UUID, list[UUID]] = {}
        for node_id, override_type, payload in rows:
            if node_id is None:
                continue
            if override_type == OVERRIDE_REMOVE:
                removed.add(node_id)
            elif override_type == OVERRIDE_ADD:
                added.add(node_id)
                values = (payload or {}).get(_CUSTOM_PREREQS_KEY) or ()
                bucket = custom.setdefault(node_id, [])
                for value in values:
                    parsed = _as_uuid(value)
                    if parsed is not None and parsed not in bucket:
                        bucket.append(parsed)
        return {
            node_id: _OverrideSnapshot(
                removed=node_id in removed,
                added=node_id in added,
                custom_prereqs=tuple(custom.get(node_id, ())),
            )
            for node_id in sorted(removed | added | set(custom), key=str)
        }

    @staticmethod
    async def _load_snapshot_nodes(
        session: AsyncSession,
        requested: tuple[UUID, ...],
    ) -> dict[UUID, _NodeSnapshot]:
        """Rows of the requested knowledge points (``IN``, one query)."""

        if not requested:
            return {}
        rows = (
            await session.execute(
                select(
                    KNOWLEDGE_NODES_READ.c.id,
                    KNOWLEDGE_NODES_READ.c.stage_tag,
                    KNOWLEDGE_NODES_READ.c.subject,
                    KNOWLEDGE_NODES_READ.c.code,
                    KNOWLEDGE_NODES_READ.c.graph_version,
                    KNOWLEDGE_NODES_READ.c.ordinal,
                ).where(KNOWLEDGE_NODES_READ.c.id.in_(requested))
            )
        ).all()
        return {
            row[0]: _NodeSnapshot(
                stage_tag=str(row[1] or ""),
                subject=str(row[2] or ""),
                code=str(row[3] or ""),
                graph_version=row[4],
                ordinal=int(row[5] or 0),
            )
            for row in rows
        }

    @staticmethod
    async def _resolve_graph_versions(
        session: AsyncSession,
        nodes: Mapping[UUID, _NodeSnapshot],
    ) -> dict[UUID, str | None]:
        """Newest graph version per ``(stage_tag, subject)``, in one query.

        Mirrors ``KnowledgeGraphService.prerequisite_ids``: an omitted version
        means the newest imported generation of the node's stage/subject (a
        node already carrying it keeps its own version).
        """

        groups = {(node.stage_tag, node.subject) for node in nodes.values()}
        latest: dict[tuple[str, str], str] = {}
        if groups:
            conditions = []
            for stage_tag, subject in sorted(groups):
                clause = KNOWLEDGE_NODES_READ.c.stage_tag == stage_tag
                if subject:
                    # An empty subject is "any subject of this stage", exactly
                    # like the contract's ``if subject:`` filter.
                    clause = and_(
                        clause, KNOWLEDGE_NODES_READ.c.subject == subject
                    )
                conditions.append(clause)
            rows = (
                await session.execute(
                    select(
                        KNOWLEDGE_NODES_READ.c.stage_tag,
                        KNOWLEDGE_NODES_READ.c.subject,
                        KNOWLEDGE_NODES_READ.c.graph_version,
                    )
                    .where(
                        or_(*conditions),
                        KNOWLEDGE_NODES_READ.c.graph_version.is_not(None),
                    )
                    .order_by(
                        KNOWLEDGE_NODES_READ.c.updated_at.desc(),
                        KNOWLEDGE_NODES_READ.c.graph_version.desc(),
                    )
                )
            ).all()
            for key in sorted(groups):
                stage_tag, subject = key
                for row_stage, row_subject, row_version in rows:
                    if row_stage != stage_tag:
                        continue
                    if subject and row_subject != subject:
                        continue
                    if row_version is not None:
                        latest[key] = row_version
                        break
        versions: dict[UUID, str | None] = {}
        for point_id, node in nodes.items():
            newest = latest.get((node.stage_tag, node.subject))
            versions[point_id] = (
                newest
                if newest is not None and newest != node.graph_version
                else node.graph_version
            )
        return versions

    @staticmethod
    async def _resolve_walk_starts(
        session: AsyncSession,
        nodes: Mapping[UUID, _NodeSnapshot],
        versions: dict[UUID, str | None],
    ) -> dict[UUID, UUID]:
        """Map each point to the walk start id of its resolved version.

        When the resolved version differs from the node's own, the same
        ``(stage_tag, code)`` row of that version is the start. A code the
        (implicit) newest version does not carry degrades to the node's own
        graph instead of failing, like the single-node contract.
        """

        remap = {
            point_id: node
            for point_id, node in nodes.items()
            if versions.get(point_id) != node.graph_version
        }
        found: dict[tuple[str, str, str | None], UUID] = {}
        if remap:
            conditions = [
                and_(
                    KNOWLEDGE_NODES_READ.c.stage_tag == node.stage_tag,
                    KNOWLEDGE_NODES_READ.c.code == node.code,
                    _version_equals(
                        KNOWLEDGE_NODES_READ.c.graph_version, versions[point_id]
                    ),
                )
                for point_id, node in remap.items()
            ]
            rows = (
                await session.execute(
                    select(
                        KNOWLEDGE_NODES_READ.c.id,
                        KNOWLEDGE_NODES_READ.c.stage_tag,
                        KNOWLEDGE_NODES_READ.c.code,
                        KNOWLEDGE_NODES_READ.c.graph_version,
                    ).where(or_(*conditions))
                )
            ).all()
            for row_id, stage_tag, code, version in rows:
                found[(stage_tag, code, version)] = row_id
        starts: dict[UUID, UUID] = {}
        for point_id, node in nodes.items():
            if point_id not in remap:
                starts[point_id] = point_id
                continue
            version = versions.get(point_id)
            match = found.get((node.stage_tag, node.code, version))
            if match is None:
                versions[point_id] = node.graph_version
                starts[point_id] = point_id
            else:
                starts[point_id] = match
        return starts

    @staticmethod
    async def _load_prerequisite_edges(
        session: AsyncSession,
        versions: set[str | None],
    ) -> dict[str | None, dict[UUID, tuple[UUID, ...]]]:
        """All prerequisite edges of the resolved versions, one query.

        Loading the generation's edges once (instead of one query per BFS
        level per candidate) is what makes the walk O(1) in the candidate
        count; the in-memory walk below then honours ``max_depth`` exactly.
        """

        if not versions:
            return {}
        named = sorted(version for version in versions if version is not None)
        conditions = []
        if named:
            conditions.append(KNOWLEDGE_EDGES_READ.c.graph_version.in_(named))
        if any(version is None for version in versions):
            conditions.append(KNOWLEDGE_EDGES_READ.c.graph_version.is_(None))
        rows = (
            await session.execute(
                select(
                    KNOWLEDGE_EDGES_READ.c.to_node_id,
                    KNOWLEDGE_EDGES_READ.c.from_node_id,
                    KNOWLEDGE_EDGES_READ.c.graph_version,
                ).where(
                    KNOWLEDGE_EDGES_READ.c.relation_type == PREREQUISITE_RELATION,
                    or_(*conditions),
                )
            )
        ).all()
        adjacency: dict[str | None, dict[UUID, list[UUID]]] = {}
        for to_node, from_node, version in rows:
            if to_node is None or from_node is None:
                continue
            adjacency.setdefault(version, {}).setdefault(to_node, []).append(
                from_node
            )
        return {
            version: {
                node_id: tuple(upstream) for node_id, upstream in bucket.items()
            }
            for version, bucket in adjacency.items()
        }

    @staticmethod
    async def _load_node_meta(
        session: AsyncSession,
        nodes: Mapping[UUID, _NodeSnapshot],
        adjacency: Mapping[str | None, Mapping[UUID, tuple[UUID, ...]]],
        overrides: Mapping[UUID, _OverrideSnapshot],
        starts: Mapping[UUID, UUID],
    ) -> dict[UUID, tuple[int, str]]:
        """``(ordinal, code)`` for every node the walk can reach.

        Membership doubles as the existence check the contract performs through
        ``_visible_ids`` (a node without a row is not visible).
        """

        meta: dict[UUID, tuple[int, str]] = {
            point_id: (node.ordinal, node.code) for point_id, node in nodes.items()
        }
        needed: set[UUID] = set(starts.values())
        for bucket in adjacency.values():
            for to_node, upstream in bucket.items():
                needed.add(to_node)
                needed.update(upstream)
        for override in overrides.values():
            needed.update(override.custom_prereqs)
        missing = sorted((node_id for node_id in needed if node_id not in meta), key=str)
        for start in range(0, len(missing), _NODE_ID_CHUNK):
            chunk = tuple(missing[start : start + _NODE_ID_CHUNK])
            rows = (
                await session.execute(
                    select(
                        KNOWLEDGE_NODES_READ.c.id,
                        KNOWLEDGE_NODES_READ.c.ordinal,
                        KNOWLEDGE_NODES_READ.c.code,
                    ).where(KNOWLEDGE_NODES_READ.c.id.in_(chunk))
                )
            ).all()
            for node_id, ordinal, code in rows:
                meta[node_id] = (int(ordinal or 0), str(code or ""))
        return meta

    def _prerequisite_closures(
        self,
        snapshot: _PrereqSnapshot,
        requested: tuple[UUID, ...],
        space_id: UUID | None,
    ) -> dict[UUID, tuple[UUID, ...]]:
        """Transitive prerequisite closure per requested point (in memory)."""

        closures: dict[UUID, tuple[UUID, ...]] = {}
        for point_id in requested:
            node = snapshot.nodes.get(point_id)
            if node is None:
                raise NotFound(
                    code="knowledge_node_not_found",
                    message=f"知识点不存在：{point_id}",
                    details={"node_id": str(point_id)},
                )
            if _is_hidden(snapshot.overrides, point_id):
                raise NotFound(
                    code="knowledge_node_hidden",
                    message=f"知识点在当前空间不可见：{point_id}",
                    details={"node_id": str(point_id), "space_id": str(space_id)},
                )
            start = snapshot.starts.get(point_id, point_id)
            if start != point_id and _is_hidden(snapshot.overrides, start):
                raise NotFound(
                    code="knowledge_node_hidden",
                    message=f"知识点在当前空间不可见：{start}",
                    details={"node_id": str(start)},
                )
            closures[point_id] = self._walk_prerequisites(
                snapshot, start, snapshot.versions.get(point_id)
            )
        return closures

    @staticmethod
    def _walk_prerequisites(
        snapshot: _PrereqSnapshot,
        start: UUID,
        version: str | None,
    ) -> tuple[UUID, ...]:
        """Breadth-first prerequisite walk, ``max_depth`` levels, cycle-safe.

        Ordered by distance from ``start`` and then ``ordinal`` / ``code`` /
        id, which is the ordering the contract documents. ``prereq_gap`` only
        looks at the set (worst shortfall), the order keeps the output
        deterministic.
        """

        adjacency = snapshot.adjacency.get(version) or {}
        ordered: list[UUID] = []
        visited: set[UUID] = {start}
        frontier: tuple[UUID, ...] = (start,)
        for _ in range(PREREQ_MAX_DEPTH):
            if not frontier:
                break
            upstream: set[UUID] = set()
            for node_id in frontier:
                upstream.update(adjacency.get(node_id, ()))
                override = snapshot.overrides.get(node_id)
                if override is not None:
                    # Space overrides may add custom prerequisites (8.4).
                    upstream.update(override.custom_prereqs)
            upstream.difference_update(visited)
            if not upstream:
                break
            visible = [
                node_id
                for node_id in upstream
                if node_id in snapshot.meta
                and not _is_hidden(snapshot.overrides, node_id)
            ]
            if not visible:
                break
            level = sorted(
                visible,
                key=lambda node_id: (*snapshot.meta[node_id], str(node_id)),
            )
            ordered.extend(level)
            visited.update(level)
            frontier = tuple(level)
        return tuple(ordered)

    # -------------------------------------------------------------- contract 3
    async def allocate_daily_batch(
        self,
        ctx: RequestContext,
        candidates: list[ReviewCandidate],
        *,
        capacity: DailyCapacity,
        ledger: CapacityLedgerEntry | None = None,
    ) -> list[ReviewCandidate]:
        """Allocate a deterministic batch; overflow is deferred, never an error."""

        report = await self.allocate_with_report(
            ctx, candidates, capacity=capacity, ledger=ledger
        )
        return list(report.outcome.allocated)

    async def allocate_with_report(
        self,
        ctx: RequestContext,
        candidates: list[ReviewCandidate],
        *,
        capacity: DailyCapacity,
        ledger: CapacityLedgerEntry | None = None,
        now: datetime | None = None,
        daily_minutes: int | None = None,
        exam_date: date | None = None,
        exam_prep_boost_days: int | None = None,
    ) -> CapacityReport:
        """Transactional allocation driven by the 6.2.3 time ledger.

        The same request (same day + same candidates + same caps) is idempotent:
        the stored batch is replayed instead of returning an empty batch.
        """

        user_id = ctx.user_id
        if user_id is None:
            raise ValidationFailed("identity_required", "分配容量需要有效的用户身份")
        if ledger is not None and ledger.user_id != user_id:
            raise ValidationFailed(
                "ledger_owner_mismatch",
                "容量账本属于其他用户，拒绝写入",
            )
        current = ensure_utc(now or utcnow())
        day = ledger.day if ledger is not None else today_utc(current)
        config = self.capacity_config(ctx)

        resolved_exam = exam_date
        if resolved_exam is None:
            resolved_exam = await self.nearest_exam_date(
                ctx, user_id, now=current
            )
        days_to_exam = (
            (resolved_exam - current.date()).days if resolved_exam is not None else None
        )
        if days_to_exam is not None and days_to_exam < 0:
            days_to_exam = None

        request_key = self.request_key(
            day=day,
            candidates=candidates,
            capacity=capacity,
            daily_minutes=daily_minutes,
            exam_date=resolved_exam,
        )

        async with self._db.session() as session:
            row = await self._load_ledger_row(session, user_id=user_id, day=day)
            stored = dict(row.last_batch or {}) if row is not None else {}
            if row is not None and stored and row.last_request_key == request_key:
                # 幂等回放：同输入必须同输出（不能返回全 0）。
                outcome = self._replay(candidates, stored)
                entry = CapacityLedgerEntry(
                    user_id=user_id,
                    day=day,
                    allocated_new=int(row.allocated_new),
                    allocated_review=int(row.allocated_review),
                    allocated_other=int(row.allocated_other),
                )
                projection = await self._project_time_ledger(
                    session,
                    ctx=ctx,
                    user_id=user_id,
                    day=day,
                    now=current,
                    daily_minutes=daily_minutes,
                    row=row,
                    cap_sum=(
                        int(capacity.daily_new_max)
                        + int(capacity.daily_review_max)
                        + int(capacity.daily_other_max)
                    ),
                )
                return CapacityReport(
                    entry=entry,
                    outcome=_with_quota(outcome, projection.quota),
                    weekly_ability_count=int(
                        stored.get("weekly_ability_count") or 0
                    ),
                    day=day,
                    used_minutes=int(row.used_minutes or 0),
                    time_ledger=projection,
                    exam_date=resolved_exam,
                    days_to_exam=days_to_exam,
                    replayed=True,
                )

            weekly = await self._weekly_ability_count(
                session, user_id=user_id, now=current
            )
            projection = await self._project_time_ledger(
                session,
                ctx=ctx,
                user_id=user_id,
                day=day,
                now=current,
                daily_minutes=daily_minutes,
                row=row,
                cap_sum=(
                    int(capacity.daily_new_max)
                    + int(capacity.daily_review_max)
                    + int(capacity.daily_other_max)
                ),
            )
            if ledger is not None:
                base_new = int(ledger.allocated_new)
                base_review = int(ledger.allocated_review)
                base_other = int(ledger.allocated_other)
            else:
                base_new = int(row.allocated_new) if row is not None else 0
                base_review = int(row.allocated_review) if row is not None else 0
                base_other = int(row.allocated_other) if row is not None else 0
            used = {
                "new": base_new,
                "review": base_review,
                "other": base_other,
                "total": base_new + base_review + base_other,
            }
            used_minutes = int(row.used_minutes or 0) if row is not None else 0
            boost_days = (
                int(exam_prep_boost_days)
                if exam_prep_boost_days is not None
                else int(config["exam_prep_boost_days"])
            )
            outcome = plan_allocation(
                candidates,
                capacity=capacity,
                weekly_ability_count=weekly,
                quota=projection.quota,
                used=used,
                now=current,
                days_to_exam=days_to_exam,
                exam_prep_boost_days=boost_days,
                exam_prep_window_days=int(config["exam_prep_window_days"]),
            )
            groups = outcome.group_counts
            totals = {
                "allocated_new": base_new + groups["new"],
                "allocated_review": base_review + groups["review"],
                "allocated_other": base_other + groups["other"],
            }
            await self._upsert_ledger_totals(
                session,
                user_id=user_id,
                day=day,
                totals=totals,
                used_minutes=used_minutes,
                projection=projection,
                request_key=request_key,
                last_batch={
                    "allocated": [self.candidate_key(item) for item in outcome.allocated],
                    "counts": dict(outcome.counts),
                    "quota": projection.quota,
                    "ability_reserve": outcome.ability_reserve,
                    "weekly_ability_count": weekly,
                },
                row=row,
            )
            entry = CapacityLedgerEntry(
                user_id=user_id,
                day=day,
                allocated_new=totals["allocated_new"],
                allocated_review=totals["allocated_review"],
                allocated_other=totals["allocated_other"],
            )
        return CapacityReport(
            entry=entry,
            outcome=outcome,
            weekly_ability_count=weekly,
            day=day,
            used_minutes=used_minutes,
            time_ledger=projection,
            exam_date=resolved_exam,
            days_to_exam=days_to_exam,
            replayed=False,
        )

    async def capacity_snapshot(
        self,
        ctx: RequestContext,
        *,
        now: datetime | None = None,
    ) -> CapacitySnapshot:
        """Read today's account-level ledger without mutating it."""

        user_id = ctx.user_id
        if user_id is None:
            raise ValidationFailed("identity_required", "查询容量需要有效的用户身份")
        current = ensure_utc(now or utcnow())
        day = today_utc(current)
        async with self._db.session() as session:
            row = await self._load_ledger_row(session, user_id=user_id, day=day)
            projection = await self._project_time_ledger(
                session,
                ctx=ctx,
                user_id=user_id,
                day=day,
                now=current,
                daily_minutes=None,
                row=row,
            )
        exam = await self.nearest_exam_date(ctx, user_id, now=current)
        entry = CapacityLedgerEntry(
            user_id=user_id,
            day=day,
            allocated_new=row.allocated_new if row is not None else 0,
            allocated_review=row.allocated_review if row is not None else 0,
            allocated_other=row.allocated_other if row is not None else 0,
        )
        return CapacitySnapshot(
            day=day,
            entry=entry,
            used_minutes=row.used_minutes if row is not None else 0,
            quota=projection.quota,
            remaining=max(0, projection.quota - entry.total),
            time_ledger=projection,
            exam_date=exam,
            days_to_exam=(
                (exam - current.date()).days if exam is not None else None
            ),
        )

    def capacity_config(self, ctx: RequestContext) -> dict[str, Any]:
        """Return the effective ``capacity`` section with spec defaults."""

        section = self._config.get(ctx.space_id, "capacity")
        section = section if isinstance(section, dict) else {}
        return {
            "daily_new_max": int(section.get("daily_new_max", 15)),
            "daily_review_max": int(section.get("daily_review_max", 40)),
            "daily_other_max": int(section.get("daily_other_max", 10)),
            "ability_min_per_week": int(section.get("ability_min_per_week", 2)),
            "exam_prep_max_ratio": float(section.get("exam_prep_max_ratio", 0.4)),
            # 6.2.3 时间账本
            "daily_minutes": int(section.get("daily_minutes", DEFAULT_DAILY_MINUTES)),
            "default_item_seconds": default_item_seconds_map(section),
            "ema_alpha": float(section.get("ema_alpha", DEFAULT_EMA_ALPHA)),
            "completion_factor_default": float(
                section.get("completion_factor_default", DEFAULT_COMPLETION_FACTOR)
            ),
            "exam_prep_boost_days": int(
                section.get("exam_prep_boost_days", DEFAULT_EXAM_BOOST_DAYS)
            ),
            "exam_prep_window_days": int(
                section.get("exam_prep_window_days", DEFAULT_EXAM_WINDOW_DAYS)
            ),
        }

    # ------------------------------------------------------------------- exams
    async def nearest_exam_date(
        self,
        ctx: RequestContext,
        user_id: UUID,
        *,
        now: datetime | None = None,
        subject: str | None = None,
    ) -> date | None:
        """Closest upcoming ``exam_dates`` row for the user (6.2.1/6.2.3)."""

        if self._db is None:
            return None
        current = ensure_utc(now or utcnow()).date()
        async with self._db.session() as session:
            return await self._nearest_exam_in_session(
                session,
                user_id=user_id,
                day=current,
                subject=subject,
                space_id=ctx.space_id,
            )

    @staticmethod
    async def _nearest_exam_in_session(
        session: AsyncSession,
        *,
        user_id: UUID,
        day: date,
        subject: str | None = None,
        space_id: UUID | None = None,
    ) -> date | None:
        stmt = select(ExamDate).where(
            ExamDate.user_id == user_id, ExamDate.exam_date >= day
        )
        if space_id is not None:
            stmt = stmt.where(ExamDate.space_id == space_id)
        if subject:
            stmt = stmt.where(ExamDate.subject == subject)
        stmt = stmt.order_by(ExamDate.exam_date.asc()).limit(1)
        row = await session.scalar(stmt)
        return row.exam_date if row is not None else None

    # --------------------------------------------------------------- internals
    @staticmethod
    def candidate_key(candidate: ReviewCandidate) -> str:
        """Stable identity of one candidate for the idempotency snapshot."""

        metadata = candidate.metadata if isinstance(candidate.metadata, dict) else {}
        task_id = metadata.get("task_id")
        if task_id:
            return f"task:{task_id}"
        return f"kp:{candidate.knowledge_point_id}"

    def request_key(
        self,
        *,
        day: date,
        candidates: Iterable[ReviewCandidate],
        capacity: DailyCapacity,
        daily_minutes: int | None = None,
        exam_date: date | None = None,
    ) -> str:
        """Fingerprint of one allocation request (same input → same output)."""

        payload = {
            "day": day.isoformat(),
            "daily_minutes": daily_minutes,
            "exam_date": exam_date.isoformat() if exam_date else None,
            "caps": [
                int(capacity.daily_new_max),
                int(capacity.daily_review_max),
                int(capacity.daily_other_max),
                int(capacity.ability_min_per_week),
                float(capacity.exam_prep_max_ratio),
            ],
            "candidates": sorted(
                self.candidate_key(item) for item in candidates
            ),
        }
        raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()[:64]

    def _replay(
        self,
        candidates: list[ReviewCandidate],
        stored: Mapping[str, Any],
    ) -> AllocationOutcome:
        """Rebuild the exact previous batch from the ledger snapshot."""

        by_key: dict[str, ReviewCandidate] = {}
        for candidate in candidates:
            by_key.setdefault(self.candidate_key(candidate), candidate)
        allocated_keys = [
            str(item) for item in (stored.get("allocated") or ()) if item
        ]
        allocated = [
            by_key[key] for key in allocated_keys if key in by_key
        ]
        taken = {id(item) for item in allocated}
        deferred = [item for item in candidates if id(item) not in taken]
        counts = {
            str(key): int(value)
            for key, value in (stored.get("counts") or {}).items()
            if isinstance(key, str)
        }
        return AllocationOutcome(
            allocated=allocated,
            deferred=deferred,
            counts=counts,
            quota=int(stored.get("quota") or 0),
            ability_reserve=int(stored.get("ability_reserve") or 0),
        )

    async def _load_ledger_row(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        day: Any,
    ) -> CapacityLedger | None:
        stmt = (
            select(CapacityLedger)
            .where(CapacityLedger.user_id == user_id, CapacityLedger.day == day)
            .with_for_update()
        )
        return await session.scalar(stmt)

    async def _latest_ledger_row(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        before: Any,
    ) -> CapacityLedger | None:
        stmt = (
            select(CapacityLedger)
            .where(CapacityLedger.user_id == user_id, CapacityLedger.day <= before)
            .order_by(CapacityLedger.day.desc())
            .limit(1)
        )
        return await session.scalar(stmt)

    async def _weekly_ability_count(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        now: datetime,
    ) -> int:
        current = ensure_utc(now)
        threshold = current - timedelta(days=7)
        stmt = select(func.count(Task.id)).where(
            Task.user_id == user_id,
            Task.task_type == "ability",
            Task.status != "cancelled",
            Task.created_at >= threshold,
            Task.created_at <= current,
        )
        return int(await session.scalar(stmt) or 0)

    async def _seven_day_stats(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        now: datetime,
    ) -> tuple[dict[str, float], int, int]:
        """Return ``(kind_shares, completed, created)`` for the last 7 days."""

        current = ensure_utc(now)
        threshold = current - timedelta(days=7)
        stmt = select(Task.task_type, Task.status).where(
            Task.user_id == user_id,
            Task.created_at >= threshold,
            Task.created_at <= current,
            Task.status != "cancelled",
        )
        rows = list((await session.execute(stmt)).all())
        kind_counts: dict[str, int] = {kind: 0 for kind in ITEM_KINDS}
        completed = 0
        for task_type, status in rows:
            kind = TASK_TYPE_ITEM_KIND.get(str(task_type), "review")
            kind_counts[kind] = kind_counts.get(kind, 0) + 1
            if str(status) == "done":
                completed += 1
        created = len(rows)
        total = sum(kind_counts.values())
        shares = (
            {kind: count / total for kind, count in kind_counts.items()}
            if total
            else {}
        )
        return shares, completed, created

    async def _project_time_ledger(
        self,
        session: AsyncSession,
        *,
        ctx: RequestContext,
        user_id: UUID,
        day: Any,
        now: datetime,
        daily_minutes: int | None,
        row: CapacityLedger | None,
        cap_sum: int | None = None,
    ) -> TimeLedger:
        """Compute the 6.2.3 time ledger projection for one account-day."""

        config = self.capacity_config(ctx)
        carrier = row
        if carrier is None or not (carrier.avg_minutes_by_type or {}):
            carrier = await self._latest_ledger_row(
                session, user_id=user_id, before=day
            )
        avg_minutes = dict((carrier.avg_minutes_by_type or {}) if carrier else {})
        shares, completed, created = await self._seven_day_stats(
            session, user_id=user_id, now=now
        )
        defaults = config["default_item_seconds"]
        avg_sec = avg_sec_by_kind(avg_minutes, defaults)
        weighted = weighted_average_seconds(avg_sec, shares)
        previous_factor = (
            float(carrier.completion_factor)
            if carrier is not None and carrier.completion_factor is not None
            else None
        )
        factor = compute_completion_factor(
            completed,
            created,
            previous=previous_factor,
            alpha=float(config["ema_alpha"]),
            default=float(config["completion_factor_default"]),
        )
        minutes = (
            int(daily_minutes)
            if daily_minutes is not None and int(daily_minutes) > 0
            else (
                int(row.daily_minutes)
                if row is not None and int(row.daily_minutes or 0) > 0
                else int(config["daily_minutes"])
            )
        )
        cap_sum = (
            int(cap_sum)
            if cap_sum is not None
            else (
                int(config["daily_new_max"])
                + int(config["daily_review_max"])
                + int(config["daily_other_max"])
            )
        )
        raw_capacity = compute_raw_capacity(minutes, weighted, factor)
        quota = max(0, min(raw_capacity, cap_sum))
        return TimeLedger(
            daily_minutes=minutes,
            weighted_avg_sec=round(weighted, 3),
            completion_factor=round(factor, 6),
            raw_capacity=raw_capacity,
            quota=quota,
            cap_sum=cap_sum,
            avg_minutes_by_type={
                str(key): float(value) for key, value in avg_minutes.items()
            },
            shares={str(k): round(float(v), 6) for k, v in shares.items()},
        )

    async def record_duration(
        self,
        ctx: RequestContext,
        *,
        user_id: UUID,
        task_type: str,
        duration_sec: float,
        now: datetime | None = None,
    ) -> dict[str, float] | None:
        """EMA of per-kind task duration (minutes) for the account-day row."""

        if self._db is None:
            return None
        current = ensure_utc(now or utcnow())
        day = today_utc(current)
        config = self.capacity_config(ctx)
        kind = TASK_TYPE_ITEM_KIND.get(task_type, "review")
        async with self._db.session() as session:
            row = await self._load_ledger_row(session, user_id=user_id, day=day)
            carrier = row
            if carrier is None or not (carrier.avg_minutes_by_type or {}):
                carrier = await self._latest_ledger_row(
                    session, user_id=user_id, before=day
                )
            current_ema = dict((carrier.avg_minutes_by_type or {}) if carrier else {})
            updated = update_duration_ema(
                current_ema,
                kind=str(kind),
                minutes=float(duration_sec) / 60.0,
                alpha=float(config["ema_alpha"]),
            )
            if row is None:
                session.add(
                    CapacityLedger(
                        id=uuid4(),
                        user_id=user_id,
                        day=day,
                        daily_minutes=int(config["daily_minutes"]),
                        completion_factor=float(config["completion_factor_default"]),
                        avg_minutes_by_type=updated,
                        last_batch={},
                    )
                )
            else:
                row.avg_minutes_by_type = updated
            await session.flush()
        return updated

    async def add_used_minutes(
        self,
        ctx: RequestContext,
        *,
        user_id: UUID,
        minutes: int,
        now: datetime | None = None,
    ) -> int:
        """Accumulate today's used minutes (called by ``complete``)."""

        current = ensure_utc(now or utcnow())
        day = today_utc(current)
        delta = max(0, int(minutes))
        async with self._db.session() as session:
            row = await self._load_ledger_row(session, user_id=user_id, day=day)
            if row is None:
                config = self.capacity_config(ctx)
                row = CapacityLedger(
                    id=uuid4(),
                    user_id=user_id,
                    day=day,
                    used_minutes=delta,
                    daily_minutes=int(config["daily_minutes"]),
                    completion_factor=float(config["completion_factor_default"]),
                    avg_minutes_by_type={},
                    last_batch={},
                )
                session.add(row)
            else:
                row.used_minutes = int(row.used_minutes or 0) + delta
            await session.flush()
            return int(row.used_minutes or 0)

    async def _upsert_ledger_totals(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        day: Any,
        totals: dict[str, int],
        used_minutes: int,
        projection: TimeLedger | None = None,
        request_key: str | None = None,
        last_batch: Mapping[str, Any] | None = None,
        row: CapacityLedger | None = None,
    ) -> None:
        """Insert-or-update keyed on the ``(user_id, day)`` unique constraint."""

        projection = projection
        values: dict[str, Any] = {
            "id": row.id if row is not None else uuid4(),
            "user_id": user_id,
            "day": day,
            **totals,
            "used_minutes": used_minutes,
            "daily_minutes": (
                projection.daily_minutes if projection is not None else DEFAULT_DAILY_MINUTES
            ),
            "weighted_avg_sec": (
                projection.weighted_avg_sec if projection is not None else None
            ),
            "completion_factor": (
                projection.completion_factor if projection is not None else None
            ),
            "avg_minutes_by_type": (
                dict(projection.avg_minutes_by_type) if projection is not None else {}
            ),
            "last_request_key": request_key,
            "last_batch": dict(last_batch or {}),
            "schema_version": 1,
        }
        update_fields: dict[str, Any] = {
            **totals,
            "used_minutes": used_minutes,
            "daily_minutes": values["daily_minutes"],
            "weighted_avg_sec": values["weighted_avg_sec"],
            "completion_factor": values["completion_factor"],
            "last_request_key": request_key,
            "last_batch": values["last_batch"],
            "updated_at": func.now(),
        }
        if projection is not None:
            update_fields["avg_minutes_by_type"] = values["avg_minutes_by_type"]
        dialect = self._db.engine.dialect.name
        statement = None
        if dialect == "postgresql":
            from sqlalchemy.dialects.postgresql import insert as dialect_insert

            statement = dialect_insert(CapacityLedger).values(**values)
        elif dialect == "sqlite":
            from sqlalchemy.dialects.sqlite import insert as dialect_insert

            statement = dialect_insert(CapacityLedger).values(**values)
        if statement is None:
            # Unknown dialect: portable read-then-write fallback.
            current = row or await self._load_ledger_row(
                session, user_id=user_id, day=day
            )
            if current is None:
                session.add(CapacityLedger(**values))
            else:
                for key, value in update_fields.items():
                    if key == "updated_at":
                        continue
                    setattr(current, key, value)
            return
        statement = statement.on_conflict_do_update(
            index_elements=["user_id", "day"],
            set_=update_fields,
        )
        await session.execute(statement)


def _with_quota(outcome: AllocationOutcome, quota: int) -> AllocationOutcome:
    """Return the replayed outcome with the freshly projected quota."""

    return AllocationOutcome(
        allocated=list(outcome.allocated),
        deferred=list(outcome.deferred),
        counts=dict(outcome.counts),
        quota=int(quota),
        ability_reserve=outcome.ability_reserve,
        exam_prep_ratio=outcome.exam_prep_ratio,
    )


class FixedIntervalReviewScheduler(ReviewScheduler):
    """Deterministic fixed-interval scheduler; emits ``review.scheduled``.

    The attempts module owns ``user_knowledge_states``; planning therefore does
    not persist ``next_review_at`` itself. It publishes the event and exposes
    ``next_due`` from the authoritative state read (when the attempts service
    offers the optional ``list_scheduled_states`` read extension), falling back
    to its own review-task ledger.
    """

    algorithm = "fixed_interval"
    version = "v1"

    def __init__(
        self,
        kernel: PlanningScheduler,
        *,
        db: Any,
        events: Any | None = None,
        knowledge_states: Any | None = None,
    ) -> None:
        self._kernel = kernel
        self._db = db
        self._events = events
        self._knowledge_states = knowledge_states

    async def schedule(
        self,
        ctx: RequestContext,
        *,
        user_id: UUID,
        knowledge_point_id: UUID,
        now: datetime | None = None,
        step: int = 0,
        reason: str = "review_pass",
        event: str | None = None,
        exam_date: date | None = None,
    ) -> ReviewSchedule:
        """Compute the next due time and broadcast it; never writes attempts data.

        When ``event`` is supplied, ``step`` is treated as the *current* step and
        the 6.2.1 transition table is applied first. ``exam_date`` (resolved to
        the user's nearest exam when omitted) clips the interval.
        """

        resolved_step = (
            step_after_event(step, event) if event is not None else int(step)
        )
        current = ensure_utc(now or utcnow())
        if exam_date is None:
            exam_date = await self._kernel.nearest_exam_date(
                ctx, user_id, now=current
            )
        next_review_at = await self._kernel.fixed_interval_due(
            ctx, step=resolved_step, base=current, exam_date=exam_date
        )
        schedule = ReviewSchedule(
            user_id=user_id,
            knowledge_point_id=knowledge_point_id,
            next_review_at=next_review_at,
            step=max(0, int(resolved_step)),
            reason=reason,
            algorithm=self.algorithm,
            version=self.version,
            metadata={
                "scheduler_algorithm": self.algorithm,
                "scheduler_version": self.version,
                "space_id": str(ctx.space_id) if ctx.space_id else None,
                "exam_date": exam_date.isoformat() if exam_date else None,
            },
        )
        if self._events is not None:
            await self._events.publish(
                Events.REVIEW_SCHEDULED,
                {
                    "user_id": str(user_id),
                    "knowledge_point_id": str(knowledge_point_id),
                    "next_review_at": next_review_at.isoformat(),
                    "step": schedule.step,
                    "reason": reason,
                    "algorithm": self.algorithm,
                    "version": self.version,
                    "space_id": str(ctx.space_id) if ctx.space_id else None,
                    "exam_date": exam_date.isoformat() if exam_date else None,
                },
            )
        return schedule

    async def next_due(
        self,
        ctx: RequestContext,
        *,
        user_id: UUID,
        knowledge_point_id: UUID,
        now: datetime | None = None,
    ) -> datetime | None:
        """Return the scheduled due time: state table first, task ledger second."""

        if self._knowledge_states is not None:
            states = await load_scheduled_states(
                self._knowledge_states, ctx, user_id
            )
            state = states.get(knowledge_point_id)
            if state is not None and state.next_review_at is not None:
                return ensure_utc(state.next_review_at)
        if self._db is None:
            return None
        async with self._db.session() as session:
            rows = await session.scalars(
                select(Task)
                .where(
                    Task.user_id == user_id,
                    Task.task_type.in_(("review", "retest")),
                    Task.status.in_(OPEN_TASK_STATUSES),
                )
                .order_by(Task.due_at.asc())
                .limit(DEFAULT_REVIEW_LIMIT_WINDOW)
            )
            for row in rows:
                payload = row.payload if isinstance(row.payload, dict) else {}
                if str(payload.get("knowledge_point_id")) != str(knowledge_point_id):
                    continue
                if row.due_at is None:
                    continue
                return ensure_utc(row.due_at)
        return None


__all__ = [
    "CapacityReport",
    "CapacitySnapshot",
    "FixedIntervalReviewScheduler",
    "PlanningScheduler",
    "TimeLedger",
]