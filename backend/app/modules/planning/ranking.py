"""AQSE stage-2 rule ranking (project book 5.1–5.2).

Eight configurable rule components collapse into one deterministic score::

    score = Σ_k weights[k] · component[k]        k ∈ DIMENSIONS

Every component is normalized to ``[0, 1]`` and "higher is better":

1. ``mastery_gap``      — ``1 - mastery`` over the candidate's knowledge points;
2. ``difficulty_fit``   — 1.0 at the middle of the allowed difficulty window,
   0.0 at either edge;
3. ``novelty``          — ``1 / (1 + seen_count)``;
4. ``cost``             — cheaper items score higher (reference seconds);
5. ``prereq_readiness`` — 1.0 when no prerequisite gap, decays with the gap
   (``1 - gap / reference_gap``);
6. ``review_urgency``   — overdue days / reference days, clamped to 1.0;
7. ``diversity``        — underrepresented knowledge points score higher
   (``1 - (occurrences - 1) / (pool_size - 1)``);
8. ``exam_proximity``   — ``(1 - days_to_exam / horizon) × relevance``; no exam
   (or a past exam) scores 0.

Weights are read from ``aqse.weights``. The four new dimensions default to
``0``, so a space without an explicit ``weights`` override produces exactly the
legacy four-dimension ordering. The tie-break is the ``question_id`` string, so
two identical calls always produce the same order. No stage/provider literals:
the caller passes the active stage and thresholds.
"""

from __future__ import annotations

from dataclasses import dataclass

DEFAULT_WEIGHTS: dict[str, float] = {
    "mastery_gap": 0.4,
    "difficulty_fit": 0.25,
    "novelty": 0.15,
    "cost": 0.2,
    # Extended dimensions: 0 by default → legacy behaviour is unchanged.
    "prereq_readiness": 0.0,
    "review_urgency": 0.0,
    "diversity": 0.0,
    "exam_proximity": 0.0,
}

#: Ranking dimension order; also the component order in ``reason``.
DIMENSIONS: tuple[str, ...] = tuple(DEFAULT_WEIGHTS)

DEFAULT_REFERENCE_SECONDS = 600.0
#: Prerequisite gap that already means "not ready" (same floor as the kernel).
DEFAULT_PREREQ_REFERENCE_GAP = 0.35
DEFAULT_REVIEW_URGENCY_DAYS = 7.0
DEFAULT_EXAM_HORIZON_DAYS = 30.0


@dataclass(frozen=True, slots=True)
class ScoredQuestion:
    question_id: object
    score: float
    reason: str
    components: dict[str, float]


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, float(value)))


def normalize_weights(raw: object) -> dict[str, float]:
    """Read ``aqse.weights`` and normalize to sum 1 (equal weights if empty).

    Unknown keys are ignored; negative weights are clamped to 0. Dimensions that
    the caller does not configure keep their ``DEFAULT_WEIGHTS`` value, so the
    four extended dimensions stay at 0 unless a space opts in.
    """

    values = dict(DEFAULT_WEIGHTS)
    if isinstance(raw, dict):
        for key in DIMENSIONS:
            if key in raw:
                try:
                    values[key] = float(raw[key])
                except (TypeError, ValueError):
                    continue
    for key, value in values.items():
        if value < 0:
            values[key] = 0.0
    total = sum(values.values())
    if total <= 0:
        equal = 1.0 / len(DIMENSIONS)
        return {key: equal for key in DIMENSIONS}
    return {key: value / total for key, value in values.items()}


# ------------------------------------------------------------------ components
def difficulty_fit(
    difficulty: float,
    *,
    low: float,
    high: float,
) -> float:
    """1.0 at the middle of the allowed range, 0.0 at either edge."""

    span = max(high - low, 1e-9)
    target = low + span / 2.0
    distance = abs(float(difficulty) - target)
    return max(0.0, 1.0 - min(1.0, distance / (span / 2.0 + 1e-9)))


def novelty_score(seen_count: int) -> float:
    """A question never shown scores 1; repeated exposure decays as 1/(1+n)."""

    return 1.0 / (1.0 + max(0, int(seen_count)))


def cost_score(seconds: float, *, reference_seconds: float = DEFAULT_REFERENCE_SECONDS) -> float:
    """Cheaper items score higher; the reference is a full minute budget chunk."""

    if reference_seconds <= 0:
        return 1.0
    return max(0.0, 1.0 - min(1.0, float(seconds) / reference_seconds))


def prereq_readiness(
    gap: float | None,
    *,
    reference_gap: float = DEFAULT_PREREQ_REFERENCE_GAP,
) -> float:
    """1.0 when prerequisites are satisfied; decays linearly with the gap.

    ``None`` (or a non-positive gap) means "no unmet prerequisite", which the
    kernel's only implementation reports for a ready node.
    """

    if gap is None:
        return 1.0
    try:
        value = float(gap)
    except (TypeError, ValueError):
        return 1.0
    if value <= 0:
        return 1.0
    if reference_gap <= 0:
        return 0.0
    return _clamp(1.0 - value / reference_gap)


def review_urgency(
    overdue_days: float,
    *,
    reference_days: float = DEFAULT_REVIEW_URGENCY_DAYS,
) -> float:
    """0 for a not-yet-due item, 1 once it is ``reference_days`` overdue."""

    try:
        days = float(overdue_days)
    except (TypeError, ValueError):
        return 0.0
    if days <= 0:
        return 0.0
    if reference_days <= 0:
        return 1.0
    return _clamp(days / reference_days)


def diversity_score(occurrences: int, *, pool_size: int) -> float:
    """Underrepresented knowledge points score higher inside the candidate pool.

    ``occurrences`` is how many pool candidates cover the *most common* of the
    candidate's knowledge points; a unique point scores 1.0, a point covered by
    the whole pool scores 0.0.
    """

    try:
        pool = int(pool_size)
        hits = int(occurrences)
    except (TypeError, ValueError):
        return 1.0
    if pool <= 1:
        return 1.0
    hits = max(1, min(pool, hits))
    return _clamp(1.0 - (hits - 1) / (pool - 1))


def exam_proximity(
    days_to_exam: float | None,
    *,
    horizon_days: float = DEFAULT_EXAM_HORIZON_DAYS,
    relevance: float = 1.0,
) -> float:
    """1.0 on exam day, decaying to 0.0 at ``horizon_days`` before the exam."""

    if days_to_exam is None:
        return 0.0
    try:
        days = float(days_to_exam)
    except (TypeError, ValueError):
        return 0.0
    if days < 0:  # exam already happened: no pressure
        return 0.0
    try:
        weight = float(relevance)
    except (TypeError, ValueError):
        weight = 1.0
    weight = _clamp(weight)
    if horizon_days <= 0:
        return weight
    proximity = _clamp(1.0 - days / float(horizon_days))
    return _clamp(proximity * weight)


# ---------------------------------------------------------------------- scoring
def score_question(
    *,
    question_id: object,
    mastery_gap: float,
    difficulty: float,
    low: float,
    high: float,
    seen_count: int,
    seconds: float,
    weights: dict[str, float],
    reference_seconds: float = DEFAULT_REFERENCE_SECONDS,
    prereq_gap: float | None = None,
    overdue_days: float = 0.0,
    diversity: float = 1.0,
    days_to_exam: float | None = None,
    exam_relevance: float = 1.0,
    prereq_reference_gap: float = DEFAULT_PREREQ_REFERENCE_GAP,
    review_urgency_days: float = DEFAULT_REVIEW_URGENCY_DAYS,
    exam_horizon_days: float = DEFAULT_EXAM_HORIZON_DAYS,
) -> ScoredQuestion:
    """Combine the eight configurable rule components into one deterministic score.

    Every keyword after ``weights`` is optional, so callers that only know the
    legacy four inputs still get the legacy four-dimension score (the extended
    weights are 0 by default).
    """

    components = {
        "mastery_gap": _clamp(mastery_gap),
        "difficulty_fit": difficulty_fit(difficulty, low=low, high=high),
        "novelty": novelty_score(seen_count),
        "cost": cost_score(seconds, reference_seconds=reference_seconds),
        "prereq_readiness": prereq_readiness(
            prereq_gap, reference_gap=prereq_reference_gap
        ),
        "review_urgency": review_urgency(
            overdue_days, reference_days=review_urgency_days
        ),
        "diversity": _clamp(diversity),
        "exam_proximity": exam_proximity(
            days_to_exam,
            horizon_days=exam_horizon_days,
            relevance=exam_relevance,
        ),
    }
    score = 0.0
    for key in DIMENSIONS:
        score += float(weights.get(key, 0.0)) * components[key]
    reason = ";".join(f"{key}={components[key]:.3f}" for key in DIMENSIONS)
    reason = f"{reason};score={score:.3f}"
    return ScoredQuestion(
        question_id=question_id,
        score=score,
        reason=reason,
        components=components,
    )