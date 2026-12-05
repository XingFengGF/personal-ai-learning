"""Token accounting for the ``budget_max_tokens`` gate (项目书 14.3 预算③).

The executor must refuse an LLM-backed tool *before* it runs once the space has
already consumed its daily token allowance. There is no dedicated token column
on ``agent_tasks`` (adding one would need a migration this change set does not
own), so the daily usage is aggregated from the rows the executor already
writes: the tool's own result (``result`` / ``output_redacted``) is scanned for
the usage envelope every LLM adapter returns.

Scanning JSON in Python instead of SQL keeps the aggregation dialect-neutral
(SQLite for tests, PostgreSQL for production) and honest: only rows whose
handler actually reported usage are counted, never a guess.

Recognised shapes (any nesting depth, first match wins per mapping)::

    {"usage": {"total_tokens": 120}}
    {"tokens": 120}
    {"input_tokens": 80, "output_tokens": 40}
    {"token_usage": {"prompt_tokens": 80, "completion_tokens": 40}}

The bound ``MAX_ROWS_SCANNED`` documents the V1 trade-off: the daily call budget
(``budget_max_calls``) keeps a day's rows small; a workspace that legitimately
exceeds it should move the counter to a column/Redis in V2.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select

from app.kernel.db.database import Database
from app.modules.platform.models import AgentTask

#: Per-day safety bound on the number of rows the token aggregation reads.
MAX_ROWS_SCANNED = 5_000

#: Keys whose integer value *is* a token total.
_TOTAL_KEYS: tuple[str, ...] = ("total_tokens", "total_token_count", "tokens", "token_count")
#: Nested mappings that hold the usage envelope.
_USAGE_CONTAINERS: tuple[str, ...] = ("usage", "token_usage", "metrics", "billing")
#: Pair-keyed envelopes (summed, never doubled with a total key).
_PROMPT_KEYS: tuple[str, ...] = ("input_tokens", "prompt_tokens")
_COMPLETION_KEYS: tuple[str, ...] = ("output_tokens", "completion_tokens")


def _as_count(value: Any) -> int | None:
    """Return a non-negative int for a plausible token count, else ``None``."""

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value < 0:
        return None
    return int(value)


def _mapping_tokens(mapping: Any) -> int:
    """Best-effort token count of one mapping (recursive on usage containers)."""

    if not isinstance(mapping, dict):
        return 0
    for key in _TOTAL_KEYS:
        count = _as_count(mapping.get(key))
        if count is not None:
            return count
    prompt: int | None = None
    for key in _PROMPT_KEYS:
        prompt = _as_count(mapping.get(key))
        if prompt is not None:
            break
    completion: int | None = None
    for key in _COMPLETION_KEYS:
        completion = _as_count(mapping.get(key))
        if completion is not None:
            break
    if prompt is not None or completion is not None:
        return int(prompt or 0) + int(completion or 0)
    for key in _USAGE_CONTAINERS:
        nested = mapping.get(key)
        if isinstance(nested, dict):
            total = _mapping_tokens(nested)
            if total:
                return total
    return 0


def extract_tokens(value: Any) -> int:
    """Return the token count carried by a tool result (0 when unreported)."""

    if isinstance(value, dict):
        return _mapping_tokens(value)
    return 0


def extract_row_tokens(result: Any, output_redacted: Any) -> int:
    """Token count of one ``agent_tasks`` row (``result`` wins over the copy)."""

    total = extract_tokens(result)
    if total:
        return total
    return extract_tokens(output_redacted)


def today_bounds_utc(now: datetime | None = None) -> tuple[datetime, datetime]:
    """Return the UTC ``[start, end)`` of the current day."""

    moment = now or datetime.now(UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    start = moment.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return start, start + timedelta(days=1)


async def sum_today_tokens(
    db: Database,
    space_id: UUID,
    *,
    now: datetime | None = None,
    limit: int = MAX_ROWS_SCANNED,
) -> int:
    """Sum today's reported tokens for one space (bounded, dialect-neutral)."""

    start, end = today_bounds_utc(now)
    statement = (
        select(AgentTask.result, AgentTask.output_redacted)
        .where(
            AgentTask.space_id == space_id,
            AgentTask.created_at >= start,
            AgentTask.created_at < end,
        )
        .order_by(AgentTask.created_at.desc())
        .limit(max(1, int(limit)))
    )
    async with db.session() as session:
        rows = (await session.execute(statement)).all()
    return sum(extract_row_tokens(row[0], row[1]) for row in rows)


__all__ = [
    "MAX_ROWS_SCANNED",
    "extract_row_tokens",
    "extract_tokens",
    "sum_today_tokens",
    "today_bounds_utc",
]