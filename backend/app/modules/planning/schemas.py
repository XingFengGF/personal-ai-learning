"""Request/response schemas for ``/api/v1/planning``."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------------- goals
class GoalCreate(_Base):
    title: str = Field(min_length=1, max_length=300)
    description: str = ""
    goal_type: str = "short"
    #: 6.3 空间用途轴：study / exam / ability / project（默认 study）。
    usage: str = "study"
    priority: int = 3
    target_date: date | None = None
    parent_goal_id: UUID | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class GoalPatch(_Base):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = None
    goal_type: str | None = None
    usage: str | None = None
    priority: int | None = None
    target_date: date | None = None
    status: str | None = None
    parent_goal_id: UUID | None = None
    metadata: dict[str, Any] | None = None


class GoalOut(_Base):
    id: UUID
    space_id: UUID
    user_id: UUID
    title: str
    description: str
    goal_type: str
    usage: str = "study"
    priority: int
    target_date: date | None
    status: str
    parent_goal_id: UUID | None
    metadata: dict[str, Any]
    schema_version: int
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------------- plans
class PlanCreate(_Base):
    title: str = Field(min_length=1, max_length=300)
    goal_id: UUID | None = None
    start_date: date | None = None
    end_date: date | None = None
    config: dict[str, Any] = Field(default_factory=dict)


class PlanPatch(_Base):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    goal_id: UUID | None = None
    start_date: date | None = None
    end_date: date | None = None
    status: str | None = None
    config: dict[str, Any] | None = None


class PlanOut(_Base):
    id: UUID
    space_id: UUID
    user_id: UUID
    goal_id: UUID | None
    title: str
    start_date: date | None
    end_date: date | None
    status: str
    config: dict[str, Any]
    schema_version: int
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------------- tasks
class TaskCreate(_Base):
    title: str = Field(min_length=1, max_length=300)
    task_type: str = "other"
    due_at: datetime | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    plan_id: UUID | None = None
    goal_id: UUID | None = None


class TaskPatch(_Base):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    due_at: datetime | None = None
    status: str | None = None
    payload: dict[str, Any] | None = None
    plan_id: UUID | None = None
    goal_id: UUID | None = None


class TaskOut(_Base):
    task_id: UUID
    user_id: UUID
    title: str
    task_type: str
    due_at: datetime | None
    status: str
    payload: dict[str, Any]


class TaskPostponeOut(_Base):
    task: TaskOut
    target_due_at: datetime | None
    postponed_count: int
    load_renegotiation_required: bool


class TaskRenegotiateIn(_Base):
    """``POST /tasks/{id}/renegotiate`` body（6.3 三个选项）。"""

    #: postpone=顺延 / reduce=目标数减半 / drop=放弃（服务层做枚举校验）。
    choice: str
    note: str = Field(default="", max_length=500)


class TaskRenegotiateOut(_Base):
    task: TaskOut
    choice: str
    note: str = ""
    event_kind: str = "deferred"
    accountability_event_id: UUID | None = None
    target_due_at: datetime | None = None
    target_count: int | None = None
    postponed_count: int = 0
    load_renegotiation_required: bool = False


class LoadDayOut(_Base):
    """One past day's completion sample used by the 6.6 load protection."""

    day: date
    completed: int
    total: int
    rate: float | None = None
    has_data: bool = True
    low: bool = False
    meets: bool = False


class LoadStatusOut(_Base):
    """``GET /planning/load/status``：连续天数 / 是否降载 / 原因。"""

    space_id: UUID | None = None
    user_id: UUID
    day: date
    next_day: date
    threshold: float
    window_days: int
    consecutive_low_days: int = 0
    consecutive_high_days: int = 0
    #: 兼容口径别名：连续低完成天数。
    consecutive_days: int = 0
    is_reduced: bool = False
    #: ``is_reduced`` 的别名，便于客户端直读。
    reduced: bool = False
    reduce_steps: int = 0
    #: 负荷保护生效后的当日可用分钟数。
    daily_minutes: int = 0
    #: 账本行里已经落库的当日分钟数（可能来自手动下调），仅作对照。
    ledger_daily_minutes: int = 0
    base_daily_minutes: int = 0
    min_daily_minutes: int = 0
    auto_reduced: bool = False
    action: str = "none"
    reason: str = ""
    days: list[LoadDayOut] = Field(default_factory=list)
    accountability_event_id: UUID | None = None


class AccountabilityEventOut(_Base):
    id: UUID
    space_id: UUID
    user_id: UUID
    kind: str
    payload: dict[str, Any]
    created_at: datetime


class TaskCompleteIn(_Base):
    """``POST /tasks/{id}/complete`` body: 真实耗时，喂给 6.2.3 时间账本。"""

    duration_sec: int = Field(default=0, ge=0, le=24 * 3600)


# ---------------------------------------------------------------------- exams
class ExamCreate(_Base):
    subject: str = Field(min_length=1, max_length=64)
    exam_date: date
    note: str = ""


class ExamOut(_Base):
    id: UUID
    space_id: UUID
    user_id: UUID
    subject: str
    exam_date: date
    note: str
    created_at: datetime


# ------------------------------------------------------------------- capacity
class CapacityCandidateIn(_Base):
    knowledge_point_id: UUID
    category: str | None = None
    due_at: datetime | None = None
    priority: float = 0.0
    question_ids: list[UUID] = Field(default_factory=list)


class CapacityAllocateIn(_Base):
    candidates: list[CapacityCandidateIn] | None = None
    quota: int | None = Field(default=None, ge=0)
    #: 当日临时下调可用时长（6.2.3 验收场景：临时下调时长）。
    daily_minutes: int | None = Field(default=None, ge=1, le=24 * 60)
    #: 缺省取用户最近一场考试（6.2.3 exam_prep 提比例）。
    exam_date: date | None = None


class CapacityCandidateOut(_Base):
    knowledge_point_id: UUID
    due_at: datetime | None
    priority: float
    category: str
    task_id: str | None = None


class CapacityOut(_Base):
    day: date
    user_id: UUID
    allocated_new: int
    allocated_review: int
    allocated_other: int
    total: int
    used_minutes: int
    quota: int
    remaining: int
    caps: dict[str, Any]
    # 6.2.3 时间账本快照（手算对比用；缺省字段保持向后兼容）。
    daily_minutes: int = 0
    weighted_avg_sec: float = 0.0
    completion_factor: float = 0.0
    raw_capacity: int = 0
    cap_sum: int = 0
    exam_date: date | None = None
    days_to_exam: int | None = None


class CapacityAllocateOut(_Base):
    ledger: CapacityOut
    allocated: list[CapacityCandidateOut]
    deferred: list[CapacityCandidateOut]
    counts: dict[str, int]
    quota: int
    weekly_ability_count: int
    exam_prep_ratio: float = 0.0
    replayed: bool = False
    time_ledger: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------- scheduling
class ReviewScheduleIn(_Base):
    knowledge_point_id: UUID
    step: int = Field(default=0, ge=0, le=5)
    base: datetime | None = None
    reason: str = "review_pass"
    event: str | None = None


class ReviewScheduleOut(_Base):
    user_id: UUID
    knowledge_point_id: UUID
    next_review_at: datetime
    step: int
    reason: str
    algorithm: str
    version: str


class DueTaskOut(_Base):
    task_id: UUID
    knowledge_point_id: str | None
    due_at: datetime | None
    task_type: str
    status: str
    source: str = "task"


class ScheduleFromStateIn(_Base):
    """``POST /planning/schedule/from-state``：把状态表的到期排期落成任务。"""

    days: int = Field(default=1, ge=0, le=60)


# ----------------------------------------------------------------- selection
class SelectionIn(_Base):
    task_type: str
    count: int = Field(default=10, ge=1, le=100)
    difficulty_range: tuple[float, float] | None = None
    knowledge_point_ids: list[UUID] = Field(default_factory=list)
    exclude_question_ids: list[UUID] = Field(default_factory=list)
    max_per_knowledge_point: int | None = Field(default=None, ge=1)


class SelectedQuestionOut(_Base):
    question_id: UUID
    score: float
    reason: str
    metadata: dict[str, Any]


class SelectionOut(_Base):
    task_type: str
    considered: int
    questions: list[SelectedQuestionOut]


# -------------------------------------------------------------------- config
class AqseConfigOut(_Base):
    space_id: UUID | None
    config: dict[str, Any]
    weights: dict[str, float]
    difficulty_range: list[float]
    max_per_knowledge_point: int
    formal_task_types: list[str]
    formal_quality_grades: list[str]
    cooldown_rounds: int
    algo: str = "aqse_rules_v1"


class SchedulerConfigOut(_Base):
    space_id: UUID | None
    intervals_days: list[int]
    interval_scale: float
    prereq_floor: float
    study_weekdays: list[int]
    scheduler_algorithm: str
    scheduler_version: str
    scheduler_poc_enabled: bool
    capacity: dict[str, Any]