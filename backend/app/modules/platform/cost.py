"""Monthly cost reconciliation (P1-23 / 项目书 16.4、13.2-12).

Two independent records claim to know what a space spent this month:

* ``space_cost_monthly`` — the ledger the **budget gate** reads. It is
  incremented after each call, so it is the number that can block a user.
* ``llm_call_logs`` — one row per outbound call, with tokens and (when the
  pricing table covers the model) ``cost_credits``.

They disagree when a call was counted twice, when a call failed after the
ledger increment, or when a model has no price (``cost_credits IS NULL``, which
the project book forbids turning into ``0``). This module recomputes both sides
for one ``YYYY-MM`` month and reports the delta per ``cost_class``, plus the
"未计价" count so an operator sees *why* the numbers differ instead of a silent
``0``.

Pricing is read from the hot-updatable ``config_registry.pricing`` section and
interpreted exactly like ``tutor.billing`` (``provider/model`` → ``model`` →
``task_type``, ``in``/``out`` per million tokens, or ``in_per_1k``/``out_per_1k``).
The lookup is duplicated here on purpose: a module may import another module's
``contracts`` only, and pricing-envelope parsing is not part of any contract.
When the section is empty the endpoint still answers 200 and reports
``unpriced_calls`` — an unpriced deployment is data, not an error.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    Integer,
    MetaData,
    String,
    Table,
    Uuid,
    case,
    func,
    select,
)

from app.kernel.db.database import Database
from app.kernel.errors import ValidationFailed

MONTH_RE = re.compile(r"^\d{4}-(?:0[1-9]|1[0-2])$")

#: Absolute credit difference still treated as "reconciled" (float noise).
DEFAULT_TOLERANCE_CREDITS = 1e-6

_UNIT_TOKENS = {"1k": 1_000.0, "1m": 1_000_000.0}

#: Read-only mirror of ``space_cost_monthly`` (owned by ``tutor``).
SPACE_COST_MONTHLY = Table(
    "space_cost_monthly",
    MetaData(),
    Column("space_id", Uuid(as_uuid=True), primary_key=True),
    Column("month", String(7), primary_key=True),
    Column("cost_class", String(16), primary_key=True),
    Column("used_credits", Float, nullable=False),
    Column("limit_credits", Float, nullable=True),
    Column("unpriced_calls", Integer, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)

#: Read-only mirror of ``llm_call_logs`` (owned by ``tutor``).
LLM_CALL_LOGS = Table(
    "llm_call_logs",
    MetaData(),
    Column("id", Uuid(as_uuid=True), primary_key=True),
    Column("space_id", Uuid(as_uuid=True), nullable=False),
    Column("task_type", String(32), nullable=False),
    Column("model", String(128), nullable=False),
    Column("provider", String(128), nullable=True),
    Column("input_tokens", Integer, nullable=False),
    Column("output_tokens", Integer, nullable=False),
    # Non-nullable columns without a server default; declared so inserts in
    # tests/backfills are explicit rather than failing on a NOT NULL violation.
    Column("latency_ms", Integer, nullable=False),
    Column("cost_credits", Float, nullable=True),
    Column("cost_class", String(16), nullable=False),
    Column("cached", Boolean, nullable=False),
    Column("status", String(16), nullable=False),
    Column("pii_scrubbed", Boolean, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)


# ---------------------------------------------------------------------------
# month helpers
# ---------------------------------------------------------------------------
def current_month(now: datetime | None = None) -> str:
    """``YYYY-MM`` in UTC (the ledger stores the same key)."""

    moment = now or datetime.now(UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).strftime("%Y-%m")


def parse_month(value: str | None, *, now: datetime | None = None) -> str:
    """Validate ``YYYY-MM``; an empty value means "the current month"."""

    if value is None or not str(value).strip():
        return current_month(now)
    text = str(value).strip()
    if not MONTH_RE.match(text):
        raise ValidationFailed(
            "invalid_month",
            "month 必须是 YYYY-MM（例如 2026-12）",
            details={"month": text},
        )
    return text


def month_bounds(month: str) -> tuple[datetime, datetime]:
    """Return the UTC half-open ``[start, next_month)`` of ``month``."""

    parsed = datetime.strptime(month, "%Y-%m").replace(tzinfo=UTC)
    if parsed.month == 12:
        following = parsed.replace(year=parsed.year + 1, month=1)
    else:
        following = parsed.replace(month=parsed.month + 1)
    return parsed, following


# ---------------------------------------------------------------------------
# pricing lookup (mirror of the tutor billing semantics)
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class Price:
    input_per_token: float
    output_per_token: float


def _first_number(entry: Mapping[str, Any], keys: tuple[str, ...]) -> float | None:
    for key in keys:
        value = entry.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        return float(value)
    return None


def price_from_entry(entry: Mapping[str, Any]) -> Price | None:
    """Interpret one ``pricing`` entry; ``None`` when it declares no price."""

    unit = str(entry.get("unit", "1m")).strip().lower()
    unit_tokens = _UNIT_TOKENS.get(unit, 1_000_000.0)
    if "in_per_1k" in entry or "out_per_1k" in entry:
        try:
            return Price(
                input_per_token=float(entry.get("in_per_1k", 0.0) or 0.0) / 1_000.0,
                output_per_token=float(entry.get("out_per_1k", 0.0) or 0.0) / 1_000.0,
            )
        except (TypeError, ValueError):
            return None
    raw_in = _first_number(entry, ("in", "input", "prompt", "input_per_unit"))
    raw_out = _first_number(entry, ("out", "output", "completion", "output_per_unit"))
    if raw_in is None and raw_out is None:
        return None
    return Price(
        input_per_token=(raw_in or 0.0) / unit_tokens,
        output_per_token=(raw_out or 0.0) / unit_tokens,
    )


def lookup_price(
    pricing: Mapping[str, Any] | None,
    *,
    provider: str | None,
    model: str | None,
    task_type: str | None = None,
) -> Price | None:
    """Resolve the price for a call, in the documented lookup order."""

    if not isinstance(pricing, Mapping) or not pricing:
        return None
    candidates: list[str] = []
    if provider and model:
        candidates.append(f"{provider}/{model}")
    if model:
        candidates.append(model)
    if task_type:
        candidates.append(task_type)
    for key in candidates:
        entry = pricing.get(key)
        if isinstance(entry, Mapping):
            price = price_from_entry(entry)
            if price is not None:
                return price
    return None


def pricing_configured(pricing: Mapping[str, Any] | None) -> bool:
    """True only when at least one entry carries a usable price.

    A section that merely *declares* ``status: "unknown"`` is not "configured":
    reporting it as priced would hide that every call is unbilled. Entries with
    an explicit unknown marker still document *why* a model is unpriced.
    """

    if not isinstance(pricing, Mapping):
        return False
    for entry in pricing.values():
        if isinstance(entry, Mapping) and price_from_entry(entry) is not None:
            return True
    return False


# ---------------------------------------------------------------------------
# reconciliation
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class _LogGroup:
    cost_class: str
    provider: str | None
    model: str
    task_type: str
    calls: int
    unpriced_calls: int
    input_tokens: int
    output_tokens: int
    unpriced_input_tokens: int
    unpriced_output_tokens: int
    logged_credits: float


async def _log_groups(db: Database, *, space_id: UUID, month: str) -> list[_LogGroup]:
    start, end = month_bounds(month)
    unpriced = LLM_CALL_LOGS.c.cost_credits.is_(None)
    statement = (
        select(
            LLM_CALL_LOGS.c.cost_class,
            LLM_CALL_LOGS.c.provider,
            LLM_CALL_LOGS.c.model,
            LLM_CALL_LOGS.c.task_type,
            func.count().label("calls"),
            # ``count(*) - count(cost_credits)`` = rows whose credits are NULL,
            # without any dialect-specific aggregate.
            (
                func.count() - func.count(LLM_CALL_LOGS.c.cost_credits)
            ).label("unpriced_calls"),
            func.coalesce(func.sum(LLM_CALL_LOGS.c.input_tokens), 0).label("input_tokens"),
            func.coalesce(func.sum(LLM_CALL_LOGS.c.output_tokens), 0).label("output_tokens"),
            # Tokens of the *unpriced* rows only, so the estimate is exact
            # instead of proportional.
            func.coalesce(
                func.sum(case((unpriced, LLM_CALL_LOGS.c.input_tokens), else_=0)),
                0,
            ).label("unpriced_input_tokens"),
            func.coalesce(
                func.sum(case((unpriced, LLM_CALL_LOGS.c.output_tokens), else_=0)),
                0,
            ).label("unpriced_output_tokens"),
            func.coalesce(func.sum(LLM_CALL_LOGS.c.cost_credits), 0).label("credits"),
        )
        .where(
            LLM_CALL_LOGS.c.space_id == space_id,
            LLM_CALL_LOGS.c.created_at >= start,
            LLM_CALL_LOGS.c.created_at < end,
        )
        .group_by(
            LLM_CALL_LOGS.c.cost_class,
            LLM_CALL_LOGS.c.provider,
            LLM_CALL_LOGS.c.model,
            LLM_CALL_LOGS.c.task_type,
        )
    )
    async with db.session() as session:
        rows = (await session.execute(statement)).all()
    return [
        _LogGroup(
            cost_class=str(row.cost_class or "text"),
            provider=str(row.provider) if row.provider else None,
            model=str(row.model or ""),
            task_type=str(row.task_type or ""),
            calls=int(row.calls or 0),
            unpriced_calls=int(row.unpriced_calls or 0),
            input_tokens=int(row.input_tokens or 0),
            output_tokens=int(row.output_tokens or 0),
            unpriced_input_tokens=int(row.unpriced_input_tokens or 0),
            unpriced_output_tokens=int(row.unpriced_output_tokens or 0),
            logged_credits=float(row.credits or 0.0),
        )
        for row in rows
    ]


async def _ledger_rows(
    db: Database,
    *,
    space_id: UUID,
    month: str,
) -> dict[str, dict[str, float | int | None]]:
    statement = select(
        SPACE_COST_MONTHLY.c.cost_class,
        SPACE_COST_MONTHLY.c.used_credits,
        SPACE_COST_MONTHLY.c.limit_credits,
        SPACE_COST_MONTHLY.c.unpriced_calls,
    ).where(
        SPACE_COST_MONTHLY.c.space_id == space_id,
        SPACE_COST_MONTHLY.c.month == month,
    )
    async with db.session() as session:
        rows = (await session.execute(statement)).all()
    return {
        str(row.cost_class): {
            "used_credits": float(row.used_credits or 0.0),
            "limit_credits": (
                float(row.limit_credits) if row.limit_credits is not None else None
            ),
            "unpriced_calls": int(row.unpriced_calls or 0),
        }
        for row in rows
    }


def _empty_class(name: str) -> dict[str, Any]:
    return {
        "cost_class": name,
        "ledger_credits": 0.0,
        "logged_credits": 0.0,
        "estimated_unpriced_credits": 0.0,
        "delta_credits": 0.0,
        "delta_ratio": 0.0,
        "logged_calls": 0,
        "unpriced_calls": 0,
        "ledger_unpriced_calls": 0,
        "limit_credits": None,
        "reconciled": True,
    }


async def reconcile_month(
    db: Database,
    *,
    space_id: UUID,
    month: str,
    pricing: Mapping[str, Any] | None,
    tolerance: float = DEFAULT_TOLERANCE_CREDITS,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Compare the ledger with the call log for one month; never raises for data.

    A space with no rows at all answers ``by_cost_class: []`` and zero totals —
    an empty month is a valid, reconciled month.
    """

    ledger = await _ledger_rows(db, space_id=space_id, month=month)
    groups = await _log_groups(db, space_id=space_id, month=month)

    buckets: dict[str, dict[str, Any]] = {}
    for name, values in ledger.items():
        bucket = _empty_class(name)
        bucket["ledger_credits"] = float(values["used_credits"] or 0.0)
        bucket["limit_credits"] = values["limit_credits"]
        bucket["ledger_unpriced_calls"] = int(values["unpriced_calls"] or 0)
        buckets[name] = bucket

    has_pricing = pricing_configured(pricing)
    for group in groups:
        bucket = buckets.setdefault(group.cost_class, _empty_class(group.cost_class))
        bucket["logged_calls"] += group.calls
        bucket["unpriced_calls"] += group.unpriced_calls
        bucket["logged_credits"] = float(bucket["logged_credits"]) + group.logged_credits
        if has_pricing and group.unpriced_calls:
            price = lookup_price(
                pricing,
                provider=group.provider,
                model=group.model,
                task_type=group.task_type,
            )
            if price is not None:
                # Only the *unpriced* rows are estimated; priced calls are
                # already in ``logged_credits``.
                estimated = (
                    group.unpriced_input_tokens * price.input_per_token
                    + group.unpriced_output_tokens * price.output_per_token
                )
                bucket["estimated_unpriced_credits"] = round(
                    float(bucket["estimated_unpriced_credits"]) + estimated, 6
                )

    lines: list[dict[str, Any]] = []
    total_ledger = 0.0
    total_logged = 0.0
    total_unpriced = 0
    for name in sorted(buckets):
        bucket = buckets[name]
        ledger_credits = float(bucket["ledger_credits"])
        logged_credits = float(bucket["logged_credits"]) + float(
            bucket["estimated_unpriced_credits"]
        )
        delta = ledger_credits - logged_credits
        bucket["delta_credits"] = round(delta, 6)
        bucket["delta_ratio"] = (
            round(delta / ledger_credits, 6) if ledger_credits else 0.0
        )
        bucket["reconciled"] = abs(delta) <= max(0.0, float(tolerance))
        lines.append(bucket)
        total_ledger += ledger_credits
        total_logged += logged_credits
        total_unpriced += int(bucket["unpriced_calls"])

    total_delta = total_ledger - total_logged
    return {
        "space_id": str(space_id),
        "month": month,
        "generated_at": (now or datetime.now(UTC)).astimezone(UTC).isoformat(),
        "pricing_configured": has_pricing,
        "tolerance_credits": float(tolerance),
        "unpriced_calls": total_unpriced,
        "ledger_credits": round(total_ledger, 6),
        "logged_credits": round(total_logged, 6),
        "delta_credits": round(total_delta, 6),
        "delta_ratio": round(total_delta / total_ledger, 6) if total_ledger else 0.0,
        "reconciled": abs(total_delta) <= max(0.0, float(tolerance)),
        "by_cost_class": lines,
    }


__all__ = [
    "DEFAULT_TOLERANCE_CREDITS",
    "LLM_CALL_LOGS",
    "MONTH_RE",
    "Price",
    "SPACE_COST_MONTHLY",
    "current_month",
    "lookup_price",
    "month_bounds",
    "parse_month",
    "price_from_entry",
    "pricing_configured",
    "reconcile_month",
]