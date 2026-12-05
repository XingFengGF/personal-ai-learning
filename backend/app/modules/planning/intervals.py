"""Fixed-interval arithmetic (project book 6.2.1 / CONTRACTS §5).

``eff(s) = max(1, round(intervals_days[s] * interval_scale))``

The step is clamped into ``[0, len(intervals_days) - 1]`` so a caller that
overshoots the table reuses the last interval instead of raising. Rounding is
half-up, which keeps SQLite/PostgreSQL and Python consistent for the default
``interval_scale`` values.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta

from app.kernel.errors import ValidationFailed
from app.modules.planning.domain import ensure_utc, utcnow

DEFAULT_INTERVALS_DAYS: tuple[int, ...] = (1, 3, 7, 14, 30, 60)
DEFAULT_INTERVAL_SCALE = 1.0
MAX_STEP = len(DEFAULT_INTERVALS_DAYS) - 1

# Events of the 6.2.1 update table that move the step level.
STEP_EVENTS: tuple[str, ...] = (
    "first_contact",
    "E3",
    "pass",
    "pass_slow",
    "E5",
    "E2",
    "fail",
    "overdue_pass",
)


def normalize_intervals(raw: object) -> tuple[int, ...]:
    """Parse the configured interval table, falling back to the V1 default."""

    if not isinstance(raw, (list, tuple)) or not raw:
        return DEFAULT_INTERVALS_DAYS
    values: list[int] = []
    for item in raw:
        try:
            value = int(item)
        except (TypeError, ValueError) as exc:
            raise ValidationFailed(
                "invalid_scheduler_config",
                f"intervals_days 必须是整数列表，收到 {item!r}",
            ) from exc
        if value < 1:
            raise ValidationFailed(
                "invalid_scheduler_config",
                f"intervals_days 的每一项必须 >= 1，收到 {value}",
            )
        values.append(value)
    return tuple(values)


def normalize_scale(raw: object) -> float:
    """Parse ``interval_scale``; non-positive values fall back to 1.0."""

    if raw is None:
        return DEFAULT_INTERVAL_SCALE
    try:
        scale = float(raw)
    except (TypeError, ValueError) as exc:
        raise ValidationFailed(
            "invalid_scheduler_config",
            f"interval_scale 必须是数字，收到 {raw!r}",
        ) from exc
    if scale <= 0:
        raise ValidationFailed(
            "invalid_scheduler_config",
            f"interval_scale 必须 > 0，收到 {scale}",
        )
    return scale


def clamp_step(step: int, intervals: tuple[int, ...] = DEFAULT_INTERVALS_DAYS) -> int:
    """Clamp ``step`` into the configured table; out-of-range uses the last entry."""

    try:
        value = int(step)
    except (TypeError, ValueError) as exc:
        raise ValidationFailed(
            "invalid_scheduler_step",
            f"step 必须是整数，收到 {step!r}",
        ) from exc
    if value < 0:
        return 0
    return min(value, len(intervals) - 1)


def effective_interval_days(
    step: int,
    intervals: tuple[int, ...] = DEFAULT_INTERVALS_DAYS,
    scale: float = DEFAULT_INTERVAL_SCALE,
) -> int:
    """Return the effective interval in whole days for one step level."""

    table = normalize_intervals(list(intervals))
    factor = normalize_scale(scale)
    index = clamp_step(step, table)
    raw = table[index] * factor
    # floor(x + 0.5) == round-half-up; ``round`` is banker's rounding in Python.
    return max(1, int(math.floor(raw + 0.5)))


def fixed_interval_due(
    step: int,
    *,
    base: datetime | None = None,
    intervals: tuple[int, ...] = DEFAULT_INTERVALS_DAYS,
    scale: float = DEFAULT_INTERVAL_SCALE,
) -> datetime:
    """Return ``base + eff(step)`` days as a timezone-aware UTC instant."""

    days = effective_interval_days(step, intervals, scale)
    start = ensure_utc(base or utcnow())
    return start + timedelta(days=days)

def step_after_event(current_step: int, event: str) -> int:
    """Apply the 6.2.1 step transition table.

    ``current_step`` is the pre-event ``sched_step``. ``overdue_pass`` covers a
    passed review that is later than the current interval (no upgrade); a slow
    pass / hint-assisted pass also keeps the step unchanged. The attempts module
    owns the actual persisted ``sched_step``; this is the only planning-side
    implementation of the table.
    """

    step = max(0, int(current_step))
    key = (event or "").strip()
    if key not in STEP_EVENTS:
        raise ValidationFailed(
            "invalid_step_event",
            f"未知的复习事件 {event!r}，允许值 {STEP_EVENTS}",
        )
    if key in ("first_contact", "E3"):
        return 0
    if key == "pass":
        return min(step + 1, MAX_STEP)
    if key == "E5":
        return min(step + 2, MAX_STEP)
    if key == "fail":
        return max(step - 2, 0)
    # pass_slow / E2 / overdue_pass: step unchanged.
    return step
