"""Cost accounting + budget gate for outbound LLM calls (§1.5, 项目书 1313–1321).

Pricing lives in ``config_registry.pricing`` and is hot-updatable; the project
book expresses it as RMB per **million** tokens::

    {"provider/model": {"in": 12.0, "out": 36.0},
     "tutor_quality":  {"in_per_1k": 0.012, "out_per_1k": 0.036}}

Lookup order is ``provider/model`` → ``model`` → ``task_type``. “无价格表 →
``cost_credits = NULL``，不许记 0”: :func:`compute_cost` returns ``None`` so the
report can show “未计价” separately.

Budget: ``config.get(space_id, "budget")`` gives
``monthly_credits[cost_class]`` and ``on_exceed``. When the month is already at
or above the limit, ``on_exceed`` decides between a cheaper tier
(``degrade_to_free_tier``) and a hard refusal (``reject`` / ``deny`` / …).
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.tutor.models import SpaceCostMonthly

logger = logging.getLogger(__name__)

#: Project-book prices are per million tokens.
DEFAULT_UNIT_TOKENS = 1_000_000.0

#: ``budget.on_exceed`` values that mean "refuse the call".
REJECT_MODES: frozenset[str] = frozenset(
    {"reject", "deny", "block", "terminate", "hard_fail", "fail"}
)

_UNIT_BY_KEY = {"1k": 1_000.0, "1m": 1_000_000.0}


@dataclass(frozen=True, slots=True)
class Price:
    """Normalized per-token price in RMB credits."""

    input_per_token: float
    output_per_token: float


@dataclass(frozen=True, slots=True)
class BudgetDecision:
    allowed: bool
    degraded: bool
    used_credits: float
    limit_credits: float | None
    on_exceed: str
    reason: str

    @property
    def remaining(self) -> float | None:
        if self.limit_credits is None:
            return None
        return max(0.0, self.limit_credits - self.used_credits)


@dataclass(frozen=True, slots=True)
class UsageLine:
    month: str
    cost_class: str
    used_credits: float
    limit_credits: float | None
    unpriced_calls: int


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def month_key(moment: datetime | None = None) -> str:
    """``YYYY-MM`` in UTC (CHAR(7), project book 1319)."""

    return (moment or utcnow()).astimezone(timezone.utc).strftime("%Y-%m")


def lookup_price(
    pricing: Mapping[str, Any] | None,
    *,
    provider: str | None,
    model: str | None,
    task_type: str | None,
) -> Price | None:
    """Resolve the price entry for this call; ``None`` means "unpriced"."""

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
            price = _price_from_entry(entry)
            if price is not None:
                return price
    return None


def _price_from_entry(entry: Mapping[str, Any]) -> Price | None:
    unit = str(entry.get("unit", "1m")).strip().lower()
    unit_tokens = _UNIT_BY_KEY.get(unit, DEFAULT_UNIT_TOKENS)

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


def _first_number(entry: Mapping[str, Any], keys: tuple[str, ...]) -> float | None:
    for key in keys:
        value = entry.get(key)
        if value is None:
            continue
        try:
            return float(value)
        except (TypeError, ValueError):
            continue
    return None


def compute_cost(
    price: Price | None,
    *,
    input_tokens: int,
    output_tokens: int,
) -> float | None:
    """RMB credits, or ``None`` when the call is unpriced (never 0)."""

    if price is None:
        return None
    total = price.input_per_token * max(0, int(input_tokens)) + price.output_per_token * max(
        0, int(output_tokens)
    )
    # cost_credits NUMERIC(10,6) semantics.
    return round(total, 6)


class CostAccountant:
    """Reads the budget gate and writes monthly aggregates."""

    def __init__(self, db: Any, config: Any, *, now_fn=utcnow) -> None:
        self.db = db
        self.config = config
        self.now_fn = now_fn

    def month(self) -> str:
        return month_key(self.now_fn())

    def budget_section(self, space_id: UUID) -> dict[str, Any]:
        if self.config is None:
            return {}
        return dict(self.config.get(space_id, "budget") or {})

    def monthly_limit(self, space_id: UUID, cost_class: str) -> float | None:
        limits = self.budget_section(space_id).get("monthly_credits") or {}
        if not isinstance(limits, Mapping):
            return None
        value = limits.get(cost_class)
        try:
            return float(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    async def usage(
        self,
        space_id: UUID,
        month: str,
        cost_class: str,
    ) -> SpaceCostMonthly | None:
        async with self.db.session() as session:
            return await session.get(SpaceCostMonthly, (space_id, month, cost_class))

    async def guard(self, space_id: UUID, cost_class: str) -> BudgetDecision:
        month = self.month()
        limit = self.monthly_limit(space_id, cost_class)
        row = await self.usage(space_id, month, cost_class)
        used = float(row.used_credits) if row is not None else 0.0
        on_exceed = str(
            self.budget_section(space_id).get("on_exceed", "degrade_to_free_tier")
        )
        if limit is None or used < limit:
            return BudgetDecision(
                allowed=True,
                degraded=False,
                used_credits=used,
                limit_credits=limit,
                on_exceed=on_exceed,
                reason="within_budget" if limit is not None else "no_limit",
            )
        if on_exceed.strip().lower() in REJECT_MODES:
            return BudgetDecision(
                allowed=False,
                degraded=False,
                used_credits=used,
                limit_credits=limit,
                on_exceed=on_exceed,
                reason="budget_exceeded",
            )
        return BudgetDecision(
            allowed=True,
            degraded=True,
            used_credits=used,
            limit_credits=limit,
            on_exceed=on_exceed,
            reason="degraded_to_free_tier",
        )

    async def add_usage(
        self,
        session: AsyncSession,
        *,
        space_id: UUID,
        month: str,
        cost_class: str,
        cost_credits: float | None,
        limit_credits: float | None,
    ) -> None:
        """Increment the aggregate inside the caller's transaction."""

        delta = float(cost_credits or 0.0)
        unpriced = 0 if cost_credits is not None else 1
        statement = (
            update(SpaceCostMonthly)
            .where(
                SpaceCostMonthly.space_id == space_id,
                SpaceCostMonthly.month == month,
                SpaceCostMonthly.cost_class == cost_class,
            )
            .values(
                used_credits=SpaceCostMonthly.used_credits + delta,
                unpriced_calls=SpaceCostMonthly.unpriced_calls + unpriced,
            )
        )
        result = await session.execute(statement)
        if result.rowcount:
            return
        session.add(
            SpaceCostMonthly(
                space_id=space_id,
                month=month,
                cost_class=cost_class,
                used_credits=delta,
                limit_credits=limit_credits,
                unpriced_calls=unpriced,
            )
        )
        await session.flush()

    async def report(self, space_id: UUID, month: str) -> list[UsageLine]:
        async with self.db.session() as session:
            rows = (
                await session.execute(
                    select(SpaceCostMonthly)
                    .where(
                        SpaceCostMonthly.space_id == space_id,
                        SpaceCostMonthly.month == month,
                    )
                    .order_by(SpaceCostMonthly.cost_class)
                )
            ).scalars().all()
        return [
            UsageLine(
                month=row.month,
                cost_class=row.cost_class,
                used_credits=float(row.used_credits),
                limit_credits=None if row.limit_credits is None else float(row.limit_credits),
                unpriced_calls=int(row.unpriced_calls),
            )
            for row in rows
        ]


__all__ = [
    "BudgetDecision",
    "CostAccountant",
    "DEFAULT_UNIT_TOKENS",
    "Price",
    "REJECT_MODES",
    "UsageLine",
    "compute_cost",
    "lookup_price",
    "month_key",
    "utcnow",
]