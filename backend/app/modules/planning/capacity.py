"""Deterministic capacity allocation and the 6.2.3 **time ledger**.

This module is pure: it never touches the database. The service layer loads the
account-level ledger, calls :func:`plan_allocation`, and persists the deltas in
the same transaction.

Rules implemented here (project book 6.2.3):

* time ledger::

      weighted_avg_sec  = Σ_c (7 日类别占比 × avg_sec[c])      # 无历史取默认值均值
      completion_factor = clamp(EMA(7 日完成率), 0.5, 1.0)     # 无历史 0.8
      raw_capacity      = floor(daily_minutes * 60 / weighted_avg_sec × completion_factor)
      daily_quota       = min(raw_capacity, daily_new_max + daily_review_max + daily_other_max)

* category soft caps: ``overdue`` 50%, ``due_recent`` 40%, ``e3_retest`` 15%,
  ``exam_prep`` ``exam_prep_max_ratio`` (raised by :func:`exam_prep_ratio` when
  the exam is closer than ``exam_prep_boost_days``), ``new`` ``daily_new_max``.
* ``exam_prep`` has its **own pool**: it is capped by the ratio, never squeezed
  by ``daily_other_max`` (that limit only bounds ``ability``).
* ``ability`` reserve ``max(1, 10% * quota)`` when this week's ability task
  count is below ``ability_min_per_week``.
* overflow is *deferred*, never an error; ordering is deterministic
  (``sort_by(due_at - priority_boost)`` then a stable id tie-break).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Mapping

from app.kernel.contracts.scheduler import DailyCapacity, ReviewCandidate
from app.modules.planning.domain import (
    ABILITY_CATEGORY,
    ALL_CATEGORIES,
    CAPACITY_POOLS,
    CATEGORY_GROUPS,
    CATEGORY_ORDER,
    ITEM_KINDS,
    ensure_utc,
)

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)

#: 6.2.3：``default_item_seconds[c]`` 的兜底（秒）。配置可给单个数字，也可给
#: ``{"S":…, "M":…, "L":…}``，取 ``M`` 作为代表值。
DEFAULT_ITEM_SECONDS = 180.0
DEFAULT_COMPLETION_FACTOR = 0.8
COMPLETION_FACTOR_FLOOR = 0.5
COMPLETION_FACTOR_CEIL = 1.0
DEFAULT_EMA_ALPHA = 0.2
DEFAULT_EXAM_WINDOW_DAYS = 30
DEFAULT_EXAM_BOOST_DAYS = 14


# --------------------------------------------------------------------- 时间账本
def resolve_item_seconds(raw: Any, *, default: float = DEFAULT_ITEM_SECONDS) -> float:
    """Parse one ``default_item_seconds[c]`` entry (number or S/M/L map)."""

    if isinstance(raw, Mapping):
        for key in ("M", "m", "medium"):
            if key in raw:
                try:
                    value = float(raw[key])
                except (TypeError, ValueError):
                    return default
                return value if value > 0 else default
        return default
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        value = float(raw)
        return value if value > 0 else default
    return default


def default_item_seconds_map(section: Mapping[str, Any] | None) -> dict[str, float]:
    """Return ``{kind: seconds}`` for each of the four item kinds."""

    raw = section.get("default_item_seconds") if isinstance(section, Mapping) else None
    raw = raw if isinstance(raw, Mapping) else {}
    return {
        kind: resolve_item_seconds(raw.get(kind)) for kind in ITEM_KINDS
    }


def weighted_average_seconds(
    avg_sec_by_kind: Mapping[str, float],
    shares: Mapping[str, float] | None = None,
) -> float:
    """``Σ_c (share_c × avg_sec[c])``; without history use the plain mean."""

    values = {
        kind: float(avg_sec_by_kind.get(kind) or 0.0) for kind in ITEM_KINDS
    }
    usable = {kind: value for kind, value in values.items() if value > 0}
    if not usable:
        return DEFAULT_ITEM_SECONDS
    shares = shares or {}
    weights = {
        kind: float(shares.get(kind) or 0.0) for kind in usable
    }
    total = sum(weights.values())
    if total <= 0:
        # No 7-day history: the spec falls back to the per-kind defaults' mean.
        return sum(usable.values()) / len(usable)
    return max(
        1.0,
        sum(usable[kind] * (weights[kind] / total) for kind in usable),
    )


def compute_completion_factor(
    completed: int,
    created: int,
    *,
    previous: float | None = None,
    alpha: float = DEFAULT_EMA_ALPHA,
    default: float = DEFAULT_COMPLETION_FACTOR,
) -> float:
    """``clamp(EMA(7 日完成率), 0.5, 1.0)``; no history → ``default``."""

    if created <= 0:
        base = float(previous) if previous is not None else default
    else:
        observed = max(0.0, min(1.0, completed / created))
        base = (
            observed
            if previous is None
            else float(previous) * (1.0 - alpha) + observed * alpha
        )
    return max(COMPLETION_FACTOR_FLOOR, min(COMPLETION_FACTOR_CEIL, base))


def compute_raw_capacity(
    daily_minutes: float,
    weighted_avg_sec: float,
    completion_factor: float,
) -> int:
    """``floor(daily_minutes × 60 / weighted_avg_sec × completion_factor)``."""

    minutes = max(0.0, float(daily_minutes))
    average = float(weighted_avg_sec)
    if average <= 0:
        average = DEFAULT_ITEM_SECONDS
    factor = max(0.0, float(completion_factor))
    return max(0, int(math.floor(minutes * 60.0 / average * factor)))


def compute_quota(
    *,
    daily_minutes: float,
    avg_sec_by_kind: Mapping[str, float],
    shares: Mapping[str, float] | None = None,
    completion_factor: float | None = None,
    cap_sum: int | None = None,
) -> tuple[int, float]:
    """Return ``(daily_quota, weighted_avg_sec)`` for one account-day."""

    weighted = weighted_average_seconds(avg_sec_by_kind, shares)
    factor = (
        DEFAULT_COMPLETION_FACTOR
        if completion_factor is None
        else float(completion_factor)
    )
    raw = compute_raw_capacity(daily_minutes, weighted, factor)
    quota = raw if cap_sum is None else min(raw, max(0, int(cap_sum)))
    return max(0, quota), weighted


def update_duration_ema(
    current: Mapping[str, Any] | None,
    *,
    kind: str,
    minutes: float,
    alpha: float = DEFAULT_EMA_ALPHA,
) -> dict[str, float]:
    """EMA of per-kind task minutes; unknown/new history seeds with the value."""

    result: dict[str, float] = {}
    for key, value in (current or {}).items():
        try:
            result[str(key)] = float(value)
        except (TypeError, ValueError):
            continue
    previous = result.get(kind)
    value = max(0.0, float(minutes))
    result[kind] = value if previous is None else previous * (1 - alpha) + value * alpha
    return result


def avg_sec_by_kind(
    avg_minutes_by_type: Mapping[str, Any] | None,
    defaults: Mapping[str, float],
) -> dict[str, float]:
    """Convert the stored per-kind EMA (minutes) into seconds, with defaults."""

    stored = avg_minutes_by_type or {}
    result: dict[str, float] = {}
    for kind in ITEM_KINDS:
        raw = stored.get(kind)
        try:
            minutes = float(raw) if raw is not None else 0.0
        except (TypeError, ValueError):
            minutes = 0.0
        result[kind] = minutes * 60.0 if minutes > 0 else float(defaults.get(kind, DEFAULT_ITEM_SECONDS))
    return result


def exam_prep_ratio(
    base_ratio: float,
    days_to_exam: int | None,
    *,
    boost_days: int = DEFAULT_EXAM_BOOST_DAYS,
    window_days: int = DEFAULT_EXAM_WINDOW_DAYS,
) -> float:
    """Exam-prep share of the quota, weighted by the remaining days.

    * no exam date, or farther than ``window_days`` → ``0`` (6.2.3: 仅当存在
      ``exam_date`` 且距考试 ≤ 30 天);
    * ``boost_days`` 内线性提比例，最多翻倍（``days_to_exam == 1``）；
    * 结果 clamp 到 ``[0, 1]``，且不低于 ``base_ratio``。
    """

    if days_to_exam is None:
        return 0.0
    days = int(days_to_exam)
    if days < 0 or days > int(window_days):
        return 0.0
    base = max(0.0, float(base_ratio))
    if base <= 0:
        return 0.0
    boost = max(1, int(boost_days))
    if days <= boost:
        span = max(1, boost - 1)
        progress = (boost - max(1, days)) / span
        ratio = base * (1.0 + max(0.0, min(1.0, progress)))
    else:
        ratio = base
    return max(base, min(1.0, ratio))


# ------------------------------------------------------------------------ 分配
@dataclass(frozen=True, slots=True)
class AllocationOutcome:
    """Result of one pure allocation pass."""

    allocated: list[ReviewCandidate] = field(default_factory=list)
    deferred: list[ReviewCandidate] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    quota: int = 0
    ability_reserve: int = 0
    exam_prep_ratio: float = 0.0

    @property
    def group_counts(self) -> dict[str, int]:
        """Aggregate per-category counts into ledger groups."""

        totals = {"new": 0, "review": 0, "other": 0}
        for category, count in self.counts.items():
            group = CATEGORY_GROUPS.get(category)
            if group is not None:
                totals[group] += count
        return totals


def candidate_category(
    candidate: ReviewCandidate,
    *,
    now: datetime | None = None,
) -> str:
    """Return the capacity category for a candidate.

    Explicit ``metadata['category']`` wins; otherwise the due date decides
    between ``overdue`` (more than two days late) and ``due_recent``.
    """

    raw = candidate.metadata.get("category") if candidate.metadata else None
    if isinstance(raw, str) and raw in ALL_CATEGORIES:
        return raw
    due = candidate.due_at
    if due is None:
        return "due_recent"
    current = ensure_utc(now or datetime.now(UTC))
    if ensure_utc(due) < current.replace(microsecond=0) - timedelta(days=2):
        return "overdue"
    return "due_recent"


def candidate_sort_key(candidate: ReviewCandidate) -> tuple[object, ...]:
    """``sort_by(due_at - priority_boost)`` with a stable, total tie-break."""

    due = ensure_utc(candidate.due_at) if candidate.due_at else _EPOCH
    question_ids = tuple(sorted(str(item) for item in candidate.question_ids))
    return (due, -float(candidate.priority), str(candidate.knowledge_point_id), question_ids)


def _sort_bucket(bucket: list[ReviewCandidate]) -> list[ReviewCandidate]:
    return sorted(bucket, key=candidate_sort_key)


def _category_cap(
    category: str,
    *,
    quota: int,
    capacity: DailyCapacity,
    exam_ratio: float = 0.0,
) -> int:
    ratios = {
        "overdue": 0.5,
        "due_recent": 0.4,
        "e3_retest": 0.15,
    }
    if category == "exam_prep":
        return max(0, int(math.floor(quota * exam_ratio + 1e-9)))
    if category == "new":
        return max(0, int(capacity.daily_new_max))
    if category in ratios:
        return max(0, int(math.floor(quota * ratios[category] + 1e-9)))
    return quota


def plan_allocation(
    candidates: list[ReviewCandidate],
    *,
    capacity: DailyCapacity,
    weekly_ability_count: int = 0,
    quota: int | None = None,
    used: dict[str, int] | None = None,
    now: datetime | None = None,
    days_to_exam: int | None = None,
    exam_prep_boost_days: int = DEFAULT_EXAM_BOOST_DAYS,
    exam_prep_window_days: int = DEFAULT_EXAM_WINDOW_DAYS,
) -> AllocationOutcome:
    """Allocate a deterministic batch inside the daily quota/ledger.

    ``used`` holds today's already-allocated ledger groups
    (``{"new": n, "review": n, "other": n, "total": n}``); repeated calls on the
    same day therefore cannot double-spend the quota.
    """

    cap_new = max(0, int(capacity.daily_new_max))
    cap_review = max(0, int(capacity.daily_review_max))
    cap_other = max(0, int(capacity.daily_other_max))
    cap_sum = cap_new + cap_review + cap_other
    total_quota = max(0, int(quota)) if quota is not None else cap_sum
    total_quota = min(total_quota, cap_sum) if cap_sum else total_quota

    used = used or {}
    used_new = max(0, int(used.get("new", 0)))
    used_review = max(0, int(used.get("review", 0)))
    used_other = max(0, int(used.get("other", 0)))
    used_total = max(
        0,
        int(used.get("total", used_new + used_review + used_other)),
    )

    min_ability = max(0, int(capacity.ability_min_per_week))
    if weekly_ability_count < min_ability and total_quota > 0:
        reserve = max(1, int(math.floor(total_quota * 0.10 + 1e-9)))
        reserve = min(reserve, total_quota)
    else:
        reserve = 0

    exam_ratio = exam_prep_ratio(
        capacity.exam_prep_max_ratio,
        days_to_exam,
        boost_days=exam_prep_boost_days,
        window_days=exam_prep_window_days,
    )

    remaining = max(0, total_quota - used_total - reserve)
    # ``exam`` 是独立池：只受比例上限与全局 remaining 约束（不被 other 挤压）。
    pool_remaining = {
        "new": max(0, cap_new - used_new),
        "review": max(0, cap_review - used_review),
        "other": max(0, cap_other - used_other),
        "exam": total_quota,
    }

    buckets: dict[str, list[ReviewCandidate]] = {category: [] for category in ALL_CATEGORIES}
    for candidate in candidates:
        buckets[candidate_category(candidate, now=now)].append(candidate)
    for category in buckets:
        buckets[category] = _sort_bucket(buckets[category])

    counts: dict[str, int] = {}
    allocated: list[ReviewCandidate] = []

    for category in CATEGORY_ORDER:
        pool = CAPACITY_POOLS[category]
        eligible = buckets[category]
        cap = min(
            _category_cap(
                category, quota=total_quota, capacity=capacity, exam_ratio=exam_ratio
            ),
            pool_remaining[pool],
        )
        take = min(len(eligible), cap, remaining)
        counts[category] = take
        if take:
            allocated.extend(eligible[:take])
            remaining -= take
            pool_remaining[pool] -= take

    # ``ability`` 只受 ``daily_other_max``（other 池）与 reserve/余量约束。
    ability_eligible = buckets[ABILITY_CATEGORY]
    ability_take = min(
        len(ability_eligible),
        reserve + max(0, remaining),
        pool_remaining["other"],
    )
    counts[ABILITY_CATEGORY] = ability_take
    if ability_take:
        allocated.extend(ability_eligible[:ability_take])

    allocated_ids = {id(item) for item in allocated}
    deferred = [
        candidate for candidate in candidates if id(candidate) not in allocated_ids
    ]
    return AllocationOutcome(
        allocated=allocated,
        deferred=deferred,
        counts=counts,
        quota=total_quota,
        ability_reserve=reserve,
        exam_prep_ratio=exam_ratio,
    )


__all__ = [
    "AllocationOutcome",
    "avg_sec_by_kind",
    "candidate_category",
    "candidate_sort_key",
    "compute_completion_factor",
    "compute_quota",
    "compute_raw_capacity",
    "default_item_seconds_map",
    "exam_prep_ratio",
    "plan_allocation",
    "resolve_item_seconds",
    "update_duration_ema",
    "weighted_average_seconds",
]