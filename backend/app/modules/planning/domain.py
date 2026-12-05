"""Shared planning vocabulary and time helpers.

No stage/provider literals live here: every threshold is read from
``ConfigRegistry`` by the caller. Times are always handled in UTC.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

GOAL_TYPES: tuple[str, ...] = ("long", "stage", "short")
GOAL_STATUSES: tuple[str, ...] = ("active", "achieved", "archived")
PLAN_STATUSES: tuple[str, ...] = ("active", "completed", "archived")
TASK_TYPES: tuple[str, ...] = (
    "new",
    "review",
    "ability",
    "exam_prep",
    "retest",
    "other",
)
TASK_STATUSES: tuple[str, ...] = (
    "pending",
    "in_progress",
    "done",
    "postponed",
    "cancelled",
)
# Statuses that still occupy capacity and may be rescheduled.
OPEN_TASK_STATUSES: tuple[str, ...] = ("pending", "in_progress", "postponed")

# Capacity categories, in the priority order fixed by project book 6.2.3.
CATEGORY_ORDER: tuple[str, ...] = (
    "overdue",
    "due_recent",
    "e3_retest",
    "exam_prep",
    "new",
)
ABILITY_CATEGORY = "ability"
ALL_CATEGORIES: tuple[str, ...] = (*CATEGORY_ORDER, ABILITY_CATEGORY)

CATEGORY_GROUPS: dict[str, str] = {
    "overdue": "review",
    "due_recent": "review",
    "e3_retest": "review",
    "exam_prep": "other",
    "new": "new",
    "ability": "other",
}

#: 6.2.3 时间账本的「耗时类别」：``avg_sec[c]`` 按这四类统计。
CATEGORY_ITEM_KIND: dict[str, str] = {
    "overdue": "review",
    "due_recent": "review",
    "e3_retest": "review",
    "exam_prep": "exam",
    "new": "new",
    "ability": "ability",
}
ITEM_KINDS: tuple[str, ...] = ("review", "new", "ability", "exam")

#: ``tasks.task_type`` → 时间账本耗时类别；未知类型按 ``review`` 记账。
TASK_TYPE_ITEM_KIND: dict[str, str] = {
    "new": "new",
    "review": "review",
    "retest": "review",
    "ability": "ability",
    "exam_prep": "exam",
    "other": "review",
}

#: 分配时的「池」：``exam_prep`` 有独立池，不再与 ability 共享
#: ``daily_other_max``（6.2.3 审计 bug：套卷配额被其他类挤压）。
CAPACITY_POOLS: dict[str, str] = {
    "overdue": "review",
    "due_recent": "review",
    "e3_retest": "review",
    "exam_prep": "exam",
    "new": "new",
    "ability": "other",
}

GROUP_LEDGER_FIELDS: dict[str, str] = {
    "new": "allocated_new",
    "review": "allocated_review",
    "other": "allocated_other",
}


def utcnow() -> datetime:
    """Return the current timezone-aware UTC timestamp."""

    return datetime.now(UTC)


def ensure_utc(value: datetime) -> datetime:
    """Normalize a datetime to timezone-aware UTC (naive means UTC)."""

    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def today_utc(now: datetime | None = None) -> date:
    """UTC calendar day used by the account-level capacity ledger."""

    return ensure_utc(now or utcnow()).date()


def day_bounds(day: date) -> tuple[datetime, datetime]:
    """Return ``[start, end)`` of one UTC calendar day."""

    start = datetime(day.year, day.month, day.day, tzinfo=UTC)
    return start, start + timedelta(days=1)


def normalize_due(value: datetime | None) -> datetime | None:
    """Truncate to microseconds and force UTC for deterministic comparisons."""

    if value is None:
        return None
    return ensure_utc(value).replace(microsecond=0)


def coerce_enum(value: str | None, allowed: tuple[str, ...], *, field: str) -> str:
    """Validate an enum-like string without stage-specific branching."""

    candidate = (value or "").strip().lower()
    if candidate not in allowed:
        from app.kernel.errors import ValidationFailed

        raise ValidationFailed(
            "invalid_enum",
            f"{field} 必须是 {allowed} 之一，收到 {value!r}",
        )
    return candidate