"""Review scheduling contract (project book 6.2 / 7.5).

V1 production scheduling is fixed-interval + prerequisite gap + a daily
capacity ledger. FSRS is a separate offline PoC and must not coexist in the V1
production path. Concrete intervals and thresholds come from ConfigRegistry,
never from hard-coded stage branches in business code.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date, datetime
from uuid import UUID

from app.kernel.contracts.context import RequestContext


@dataclass(frozen=True, slots=True)
class ReviewCandidate:
    user_id: UUID
    knowledge_point_id: UUID
    due_at: datetime | None = None
    priority: float = 0.0
    stage_tag: str | None = None
    question_ids: tuple[UUID, ...] = ()
    metadata: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ReviewSchedule:
    user_id: UUID
    knowledge_point_id: UUID
    next_review_at: datetime
    step: int
    reason: str
    algorithm: str = "fixed_interval"
    version: str = "v1"
    metadata: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class DailyCapacity:
    daily_new_max: int
    daily_review_max: int
    daily_other_max: int = 0
    ability_min_per_week: int = 0
    exam_prep_max_ratio: float = 0.4


@dataclass(frozen=True, slots=True)
class CapacityLedgerEntry:
    user_id: UUID
    day: date
    allocated_new: int = 0
    allocated_review: int = 0
    allocated_other: int = 0

    @property
    def total(self) -> int:
        return self.allocated_new + self.allocated_review + self.allocated_other


class ReviewScheduler(ABC):
    """Contract for computing and exposing the next due time."""

    @abstractmethod
    async def schedule(
        self,
        ctx: RequestContext,
        *,
        user_id: UUID,
        knowledge_point_id: UUID,
        now: datetime | None = None,
    ) -> ReviewSchedule:
        """Compute and persist a deterministic next review time."""

    @abstractmethod
    async def next_due(
        self,
        ctx: RequestContext,
        *,
        user_id: UUID,
        knowledge_point_id: UUID,
        now: datetime | None = None,
    ) -> datetime | None:
        """Return the already scheduled due time, without mutating it."""


class SchedulerKernel(ABC):
    """V1 scheduling kernel: fixed intervals, prereq gap, capacity ledger."""

    @abstractmethod
    async def fixed_interval_due(
        self,
        ctx: RequestContext,
        *,
        step: int,
        base: datetime | None = None,
    ) -> datetime:
        """Read ``scheduler.intervals_days`` / ``interval_scale`` from config."""

    @abstractmethod
    async def prereq_gap(
        self,
        ctx: RequestContext,
        *,
        user_id: UUID,
        knowledge_point_id: UUID,
    ) -> float | None:
        """Return the prerequisite mastery gap; callers must not re-implement it."""

    @abstractmethod
    async def allocate_daily_batch(
        self,
        ctx: RequestContext,
        candidates: list[ReviewCandidate],
        *,
        capacity: DailyCapacity,
        ledger: CapacityLedgerEntry | None = None,
    ) -> list[ReviewCandidate]:
        """Allocate a deterministically ordered batch within the capacity ledger."""