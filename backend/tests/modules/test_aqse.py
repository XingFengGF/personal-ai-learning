"""AQSE stage-2 extensions: 8-dimension ranking, task profiles, cooldown.

The tests are pure unit tests (no HTTP, no module boot): ranking math, the six
task profiles, the ``attempt_events`` cooldown (read-only, injected lookup or
candidate metadata) and the deterministic tie-break.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from functools import partial
from uuid import UUID, uuid4

import pytest

from app.kernel.config.registry import ConfigRegistry
from app.kernel.contracts.context import RequestContext
from app.kernel.contracts.selector import QuestionCandidate, SelectionLimits
from app.modules.planning import container
from app.modules.planning.ranking import (
    DIMENSIONS,
    diversity_score,
    exam_proximity,
    normalize_weights,
    prereq_readiness,
    review_urgency,
)
from app.modules.planning.selector import (
    DEFAULT_TASK_PROFILES,
    AqseQuestionSelector,
    attempt_cooldown_lookup,
)

NOW = datetime(2026, 5, 8, 9, 0, tzinfo=UTC)
TASK_TYPES = ("new", "review", "ability", "exam_prep", "retest", "diagnosis")


# ------------------------------------------------------------------ fixtures
@pytest.fixture
def config() -> ConfigRegistry:
    return ConfigRegistry()


@pytest.fixture
def space_id() -> UUID:
    return uuid4()


@pytest.fixture
def ctx(space_id: UUID) -> RequestContext:
    return RequestContext(
        user_id=uuid4(),
        space_id=space_id,
        role="member",
        request_id="test-aqse",
        trace_id="test-aqse",
    )


# ------------------------------------------------------------------- helpers
def make_question(
    *,
    question_id: UUID | None = None,
    difficulty: float = 0.5,
    grade: str | None = "A",
    stage_tag: str | None = "middle",
    point_ids: tuple[UUID, ...] = (),
    **metadata: object,
) -> QuestionCandidate:
    meta: dict[str, object] = {"seen_count": 0}
    meta.update(metadata)
    return QuestionCandidate(
        question_id=question_id or uuid4(),
        difficulty=difficulty,
        knowledge_point_ids=tuple(point_ids),
        stage_tag=stage_tag,
        quality_grade=grade,
        metadata=meta,
    )


def ids(selected: list) -> list[str]:
    return [str(item.question_id) for item in selected]


def limits(count: int = 10, **kwargs: object) -> SelectionLimits:
    return SelectionLimits(count=count, max_per_knowledge_point=10, **kwargs)


# ---------------------------------------------------- 1. weights & dimensions
def test_eight_dimensions_and_legacy_weight_share() -> None:
    weights = normalize_weights(None)
    assert tuple(weights) == DIMENSIONS
    assert len(DIMENSIONS) == 8
    assert set(DIMENSIONS) == {
        "mastery_gap",
        "difficulty_fit",
        "novelty",
        "cost",
        "prereq_readiness",
        "review_urgency",
        "diversity",
        "exam_proximity",
    }
    # Legacy four dimensions keep their historical share → identical ordering.
    assert weights["mastery_gap"] == pytest.approx(0.4)
    assert weights["difficulty_fit"] == pytest.approx(0.25)
    assert weights["novelty"] == pytest.approx(0.15)
    assert weights["cost"] == pytest.approx(0.2)
    for key in ("prereq_readiness", "review_urgency", "diversity", "exam_proximity"):
        assert weights[key] == 0.0
    assert sum(weights.values()) == pytest.approx(1.0)


def test_partial_weight_override_normalizes_over_eight_dimensions() -> None:
    weights = normalize_weights({"mastery_gap": 1.0, "diversity": 1.0})
    total = 1.0 + 0.25 + 0.15 + 0.2 + 1.0
    assert weights["mastery_gap"] == pytest.approx(1.0 / total)
    assert weights["diversity"] == pytest.approx(1.0 / total)
    assert sum(weights.values()) == pytest.approx(1.0)
    # Negative weights are clamped, never rewarded.
    clamped = normalize_weights({"diversity": -5.0})
    assert clamped["diversity"] == 0.0


def test_extended_component_helpers_are_normalized() -> None:
    assert prereq_readiness(None) == 1.0
    assert prereq_readiness(0.0) == 1.0
    assert prereq_readiness(0.35) == pytest.approx(0.0)
    assert prereq_readiness(0.175) == pytest.approx(0.5)
    assert review_urgency(0) == 0.0
    assert review_urgency(7) == pytest.approx(1.0)
    assert review_urgency(70) == pytest.approx(1.0)
    assert review_urgency(3.5) == pytest.approx(0.5)
    assert diversity_score(1, pool_size=5) == 1.0
    assert diversity_score(5, pool_size=5) == 0.0
    assert diversity_score(3, pool_size=5) == pytest.approx(0.5)
    assert diversity_score(1, pool_size=1) == 1.0
    assert exam_proximity(None) == 0.0
    assert exam_proximity(0) == 1.0
    assert exam_proximity(30) == 0.0
    assert exam_proximity(3) == pytest.approx(0.9)
    assert exam_proximity(-1) == 0.0  # exam already happened
    assert exam_proximity(3, relevance=0.5) == pytest.approx(0.45)


# --------------------------------------------------- 2. new dimensions rank
@pytest.mark.asyncio
async def test_diversity_weight_changes_the_order(
    config: ConfigRegistry, ctx: RequestContext
) -> None:
    shared = uuid4()
    unique = uuid4()
    # Question ids chosen so the legacy tie-break alone would put ``shared_q``
    # first; the diversity component must be what flips the order.
    shared_q = make_question(question_id=UUID(int=1), point_ids=(shared,))
    unique_q = make_question(question_id=UUID(int=9), point_ids=(unique,))
    pool = [unique_q, shared_q] + [
        make_question(point_ids=(shared,)) for _ in range(2)
    ]
    legacy = await AqseQuestionSelector(config=config).select(ctx, list(pool), limits=limits())
    assert ids(legacy)[0] == str(shared_q.question_id)  # (-score, str(question_id))

    config.set_override(ctx.space_id, "aqse", {"weights": {"diversity": 1.0}})
    boosted = await AqseQuestionSelector(config=config).select(ctx, list(pool), limits=limits())
    assert ids(boosted)[0] == str(unique_q.question_id)


@pytest.mark.asyncio
async def test_review_urgency_promotes_overdue_questions(
    config: ConfigRegistry, ctx: RequestContext
) -> None:
    config.set_override(ctx.space_id, "aqse", {"weights": {"review_urgency": 1.0}})
    selector = AqseQuestionSelector(config=config)
    fresh = make_question(
        question_id=UUID(int=1), point_ids=(uuid4(),), overdue_days=1
    )
    overdue = make_question(
        question_id=UUID(int=9), point_ids=(uuid4(),), overdue_days=14
    )
    selected = await selector.select(ctx, [fresh, overdue], limits=limits())
    assert ids(selected)[0] == str(overdue.question_id)
    components = {
        str(item.question_id): item.metadata["components"] for item in selected
    }
    assert components[str(overdue.question_id)]["review_urgency"] == pytest.approx(1.0)
    assert components[str(fresh.question_id)]["review_urgency"] == pytest.approx(1 / 7)


@pytest.mark.asyncio
async def test_prereq_readiness_ranks_ready_questions_first(
    config: ConfigRegistry, ctx: RequestContext
) -> None:
    config.set_override(ctx.space_id, "aqse", {"weights": {"prereq_readiness": 1.0}})
    selector = AqseQuestionSelector(config=config)
    blocked = make_question(
        question_id=UUID(int=1), point_ids=(uuid4(),), prereq_readiness=0.2
    )
    ready = make_question(
        question_id=UUID(int=9), point_ids=(uuid4(),), prereq_readiness=1.0
    )
    selected = await selector.select(ctx, [blocked, ready], limits=limits())
    assert ids(selected)[0] == str(ready.question_id)
    assert selected[0].metadata["components"]["prereq_readiness"] == pytest.approx(1.0)


@pytest.mark.asyncio
async def test_exam_proximity_boosts_when_an_exam_is_near(
    config: ConfigRegistry, ctx: RequestContext
) -> None:
    config.set_override(
        ctx.space_id,
        "aqse",
        {
            "weights": {
                "mastery_gap": 0.0,
                "difficulty_fit": 0.0,
                "novelty": 0.0,
                "cost": 0.0,
                "prereq_readiness": 0.0,
                "review_urgency": 0.0,
                "diversity": 0.0,
                "exam_proximity": 1.0,
            }
        },
    )
    selector = AqseQuestionSelector(config=config)
    question = make_question(question_id=UUID(int=1), point_ids=(uuid4(),))
    no_exam = await selector.select(ctx, [question], limits=limits())
    near_exam = await selector.select(
        ctx, [question], limits=limits(extra={"days_to_exam": 3})
    )
    # The exam dimension is additive: only the exam share of the score moves.
    assert no_exam[0].metadata["components"]["exam_proximity"] == pytest.approx(0.0)
    assert near_exam[0].metadata["components"]["exam_proximity"] == pytest.approx(0.9)
    assert near_exam[0].score - no_exam[0].score == pytest.approx(0.9)
    # A passed exam must not create pressure.
    past_exam = await selector.select(
        ctx, [question], limits=limits(extra={"days_to_exam": -2})
    )
    assert past_exam[0].score == pytest.approx(no_exam[0].score)


@pytest.mark.asyncio
async def test_exam_scope_relevance_breaks_the_tie(
    config: ConfigRegistry, ctx: RequestContext
) -> None:
    config.set_override(ctx.space_id, "aqse", {"weights": {"exam_proximity": 1.0}})
    selector = AqseQuestionSelector(config=config)
    in_scope_kp = uuid4()
    other_kp = uuid4()
    out_scope = make_question(question_id=UUID(int=1), point_ids=(other_kp,))
    in_scope = make_question(question_id=UUID(int=9), point_ids=(in_scope_kp,))
    selected = await selector.select(
        ctx,
        [out_scope, in_scope],
        limits=limits(
            extra={
                "days_to_exam": 3,
                "exam_knowledge_point_ids": [str(in_scope_kp)],
            }
        ),
    )
    assert ids(selected)[0] == str(in_scope.question_id)
    assert selected[0].metadata["components"]["exam_proximity"] == pytest.approx(0.9)


# ------------------------------------- 3. default weights keep legacy scores
@pytest.mark.asyncio
async def test_new_dimension_defaults_do_not_change_legacy_scores(
    config: ConfigRegistry, ctx: RequestContext
) -> None:
    pool = [
        make_question(difficulty=0.3, seen=0),
        make_question(difficulty=0.6, seen=2),
        make_question(difficulty=0.5, seen=5, grade="B"),
        make_question(difficulty=0.45, seen=1, point_ids=(uuid4(),)),
    ]
    selected = await AqseQuestionSelector(config=config).select(
        ctx, pool, limits=limits(count=4)
    )
    assert len(selected) == 4
    for item in selected:
        components = item.metadata["components"]
        legacy = (
            0.4 * components["mastery_gap"]
            + 0.25 * components["difficulty_fit"]
            + 0.15 * components["novelty"]
            + 0.2 * components["cost"]
        )
        assert item.score == pytest.approx(legacy)
        # The four extended components exist but carry no weight by default.
        for key in ("prereq_readiness", "review_urgency", "diversity", "exam_proximity"):
            assert 0.0 <= components[key] <= 1.0


# --------------------------------------------------------- 4. task profiles
@pytest.mark.asyncio
async def test_six_task_profiles_filter_differently(
    config: ConfigRegistry, ctx: RequestContext
) -> None:
    config.set_override(
        ctx.space_id,
        "aqse",
        {
            "difficulty_range": [0.0, 1.0],
            "task_profiles": {
                "new": {
                    "difficulty_range": [0.2, 0.7],
                    "max_per_kp": 2,
                    "exclude_recent_days": 0,
                    "quality_floor": "B",
                },
                "review": {
                    "difficulty_range": [0.2, 0.7],
                    "max_per_kp": 3,
                    "exclude_recent_days": 0,
                    "quality_floor": "C",
                },
                "ability": {
                    "difficulty_range": [0.45, 0.85],
                    "max_per_kp": 2,
                    "exclude_recent_days": 0,
                    "quality_floor": "B",
                },
                "exam_prep": {
                    "difficulty_range": [0.3, 0.8],
                    "max_per_kp": 2,
                    "exclude_recent_days": 0,
                    "quality_floor": "B",
                },
                "retest": {
                    "difficulty_range": [0.2, 0.6],
                    "max_per_kp": 1,
                    "exclude_recent_days": 0,
                    "quality_floor": "B",
                },
                "diagnosis": {
                    "difficulty_range": [0.1, 0.9],
                    "max_per_kp": 5,
                    "exclude_recent_days": 0,
                    "quality_floor": "C",
                },
            },
        },
    )
    selector = AqseQuestionSelector(config=config)
    cfg = selector.aqse_config(ctx)
    for task_type in TASK_TYPES:
        profile = selector.task_profile(cfg, task_type)
        assert profile["quality_floor"] in {"A", "B", "C"}
        assert profile["max_per_kp"] >= 1

    pool = [
        make_question(question_id=UUID(int=1), difficulty=0.15, grade="C"),
        make_question(question_id=UUID(int=2), difficulty=0.25, grade="C"),
        make_question(question_id=UUID(int=3), difficulty=0.25, grade="A"),
        make_question(question_id=UUID(int=4), difficulty=0.55, grade="B"),
        make_question(question_id=UUID(int=5), difficulty=0.75, grade="A"),
        make_question(question_id=UUID(int=6), difficulty=0.95, grade="A"),
    ]
    expected = {
        # 0.2–0.7 and grade ≥ B → q3 (0.25/A) and q4 (0.55/B)
        "new": {3, 4},
        # 0.2–0.7 and grade ≥ C → the two 0.25 items plus 0.55
        "review": {2, 3, 4},
        # 0.45–0.85 and grade ≥ B → 0.55 and 0.75
        "ability": {4, 5},
        # 0.30–0.80 and grade ≥ B → 0.55 and 0.75
        "exam_prep": {4, 5},
        # 0.20–0.60, grade ≥ B, max_per_kp=1 → 0.25/A and 0.55/B
        "retest": {3, 4},
        # 0.10–0.90 and grade ≥ C (0.95 is outside) → everything but q6
        "diagnosis": {1, 2, 3, 4, 5},
    }
    for task_type in TASK_TYPES:
        selected = await selector.select(
            ctx,
            list(pool),
            limits=limits(count=10, extra={"task_type": task_type}),
        )
        got = {item.question_id for item in selected}
        want = {UUID(int=index) for index in expected[task_type]}
        assert got == want, task_type


@pytest.mark.asyncio
async def test_task_profile_difficulty_only_narrows(
    config: ConfigRegistry, ctx: RequestContext
) -> None:
    selector = AqseQuestionSelector(config=config)
    easy = make_question(difficulty=0.25)
    hard = make_question(difficulty=0.65)
    # Global default is [0.2, 0.7]; a request may narrow it further.
    narrowed = await selector.select(
        ctx,
        [easy, hard],
        limits=limits(difficulty_range=(0.3, 0.9), extra={"task_type": "new"}),
    )
    assert ids(narrowed) == [str(hard.question_id)]
    # But a profile can never widen what the space configured.
    config.set_override(
        ctx.space_id, "aqse", {"task_profiles": {"diagnosis": {"difficulty_range": [0.0, 1.0]}}}
    )
    still_narrow = await AqseQuestionSelector(config=config).select(
        ctx,
        [easy, hard],
        limits=limits(difficulty_range=(0.6, 1.0), extra={"task_type": "diagnosis"}),
    )
    assert ids(still_narrow) == [str(hard.question_id)]


@pytest.mark.asyncio
async def test_profile_max_per_kp_only_narrows_the_global_cap(
    config: ConfigRegistry, ctx: RequestContext
) -> None:
    point = uuid4()
    candidates = [make_question(point_ids=(point,)) for _ in range(5)]
    config.set_override(ctx.space_id, "aqse", {"max_per_knowledge_point": 5})
    selector = AqseQuestionSelector(config=config)
    baseline = await selector.select(ctx, candidates, limits=limits(count=5))
    assert len(baseline) == 5
    narrowed = await selector.select(
        ctx, candidates, limits=limits(count=5, extra={"task_type": "retest"})
    )
    assert len(narrowed) == 1  # retest profile max_per_kp = 1
    assert narrowed[0].metadata["task_profile"] == "retest"


def test_task_profiles_have_six_builtin_defaults() -> None:
    assert set(DEFAULT_TASK_PROFILES) == set(TASK_TYPES)
    for task_type in TASK_TYPES:
        profile = DEFAULT_TASK_PROFILES[task_type]
        assert set(profile) == {
            "difficulty_range",
            "max_per_kp",
            "exclude_recent_days",
            "quality_floor",
        }


# -------------------------------------------------------------- 5. cooldown
@pytest.mark.asyncio
async def test_cooldown_days_excludes_recent_answers_and_defaults_off(
    config: ConfigRegistry, ctx: RequestContext
) -> None:
    recent = make_question(question_id=UUID(int=1), last_attempt_days_ago=1)
    stale = make_question(question_id=UUID(int=2), last_attempt_days_ago=9)
    never = make_question(question_id=UUID(int=3))
    selector = AqseQuestionSelector(config=config)
    off = await selector.select(ctx, [recent, stale, never], limits=limits())
    assert set(ids(off)) == {str(recent.question_id), str(stale.question_id), str(never.question_id)}

    config.set_override(ctx.space_id, "aqse", {"cooldown_days": 3})
    on = await AqseQuestionSelector(config=config).select(
        ctx, [recent, stale, never], limits=limits()
    )
    assert set(ids(on)) == {str(stale.question_id), str(never.question_id)}


@pytest.mark.asyncio
async def test_profile_exclude_recent_days_applies_with_cooldown_off(
    config: ConfigRegistry, ctx: RequestContext
) -> None:
    config.set_override(
        ctx.space_id,
        "aqse",
        {"cooldown_days": 0, "task_profiles": {"diagnosis": {"exclude_recent_days": 10}}},
    )
    selector = AqseQuestionSelector(config=config)
    fresh = make_question(question_id=UUID(int=1), last_attempt_days_ago=2)
    stale = make_question(question_id=UUID(int=2), last_attempt_days_ago=30)
    without_profile = await selector.select(ctx, [fresh, stale], limits=limits())
    assert len(without_profile) == 2
    with_profile = await selector.select(
        ctx, [fresh, stale], limits=limits(extra={"task_type": "diagnosis"})
    )
    assert ids(with_profile) == [str(stale.question_id)]


class _FakeResult:
    def __init__(self, rows: list[tuple[UUID, datetime]]) -> None:
        self._rows = rows

    def all(self) -> list[tuple[UUID, datetime]]:
        return list(self._rows)


class _FakeSession:
    def __init__(self, rows: list[tuple[UUID, datetime]]) -> None:
        self._rows = rows

    async def __aenter__(self) -> _FakeSession:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def execute(self, statement: object) -> _FakeResult:
        return _FakeResult(self._rows)


class _FakeDb:
    """Stands in for the kernel ``Database`` in ``attempt_cooldown_lookup``."""

    def __init__(self, rows: list[tuple[UUID, datetime]]) -> None:
        self.rows = rows
        self.calls = 0

    def session(self) -> _FakeSession:
        self.calls += 1
        return _FakeSession(self.rows)


@pytest.mark.asyncio
async def test_cooldown_reads_attempt_events_through_the_read_only_lookup(
    config: ConfigRegistry, ctx: RequestContext
) -> None:
    answered = make_question(question_id=UUID(int=1))
    stale = make_question(question_id=UUID(int=2))
    db = _FakeDb(
        [
            (answered.question_id, datetime.now(UTC) - timedelta(days=1)),
            (stale.question_id, datetime.now(UTC) - timedelta(days=20)),
        ]
    )
    found = await attempt_cooldown_lookup(db, ctx, (answered.question_id, stale.question_id))
    assert set(found) == {answered.question_id, stale.question_id}
    db.calls = 0  # count only the lookup issued by ``select``

    config.set_override(ctx.space_id, "aqse", {"cooldown_days": 7})
    selector = AqseQuestionSelector(
        config=config, cooldown_lookup=partial(attempt_cooldown_lookup, db)
    )
    selected = await selector.select(ctx, [answered, stale], limits=limits())
    assert ids(selected) == [str(stale.question_id)]
    assert db.calls == 1


@pytest.mark.asyncio
async def test_candidate_metadata_short_circuits_the_event_lookup(
    config: ConfigRegistry, ctx: RequestContext
) -> None:
    config.set_override(ctx.space_id, "aqse", {"cooldown_days": 5})
    db = _FakeDb([])
    selector = AqseQuestionSelector(
        config=config, cooldown_lookup=partial(attempt_cooldown_lookup, db)
    )
    candidate = make_question(last_attempt_at=datetime.now(UTC) - timedelta(days=1))
    assert await selector.select(ctx, [candidate], limits=limits()) == []
    assert db.calls == 0  # metadata already answered "when"
    stale = make_question(last_attempt_at="2026-01-01T00:00:00+00:00")
    assert len(await selector.select(ctx, [stale], limits=limits())) == 1


class _ScalarSession:
    def __init__(self, value: date | None) -> None:
        self._value = value

    async def __aenter__(self) -> _ScalarSession:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def scalar(self, statement: object) -> date | None:
        return self._value


class _ExamDb:
    """Stands in for the kernel ``Database`` in ``nearest_exam_days``."""

    def __init__(self, value: date | None) -> None:
        self._value = value

    def session(self) -> _ScalarSession:
        return _ScalarSession(self._value)


@pytest.mark.asyncio
async def test_container_nearest_exam_days_feeds_exam_proximity(
    ctx: RequestContext,
) -> None:
    days = await container.nearest_exam_days(
        _ExamDb(NOW.date() + timedelta(days=4)), ctx, NOW
    )
    assert days == pytest.approx(4.0)
    assert await container.nearest_exam_days(_ExamDb(None), ctx, NOW) is None

    # A selector wired with that lookup ranks by the real countdown:
    # (1 - 4/30) = 0.8667 exam pressure on the only candidate.
    async def lookup(ctx_: RequestContext, now_: datetime) -> float | None:
        return days

    config = ConfigRegistry()
    config.set_override(
        ctx.space_id,
        "aqse",
        {
            "weights": {
                "mastery_gap": 0.0,
                "difficulty_fit": 0.0,
                "novelty": 0.0,
                "cost": 0.0,
                "prereq_readiness": 0.0,
                "review_urgency": 0.0,
                "diversity": 0.0,
                "exam_proximity": 1.0,
            }
        },
    )
    wired = AqseQuestionSelector(config=config, exam_days_lookup=lookup)
    question = make_question(question_id=UUID(int=1), point_ids=(uuid4(),))
    selected = await wired.select(ctx, [question], limits=limits())
    assert selected[0].metadata["components"]["exam_proximity"] == pytest.approx(
        26 / 30
    )
    assert selected[0].score == pytest.approx(26 / 30)


# ------------------------------------------------------- 6. determinism
@pytest.mark.asyncio
async def test_tie_break_is_the_question_id_string(
    config: ConfigRegistry, ctx: RequestContext
) -> None:
    candidates = [make_question() for _ in range(6)]
    selector = AqseQuestionSelector(config=config)
    first = await selector.select(ctx, list(candidates), limits=limits(count=6))
    second = await selector.select(ctx, list(reversed(candidates)), limits=limits(count=6))
    expected = sorted(str(item.question_id) for item in candidates)
    assert ids(first) == expected
    assert ids(second) == expected
    assert [item.reason for item in first] == [item.reason for item in second]


@pytest.mark.asyncio
async def test_ranked_output_is_byte_identical_across_calls(
    config: ConfigRegistry, ctx: RequestContext
) -> None:
    point = uuid4()
    candidates = [
        make_question(
            difficulty=0.5,
            seen=index,
            point_ids=(point,),
            overdue_days=index,
            exam_relevance=1.0,
        )
        for index in range(5)
    ]
    config.set_override(
        ctx.space_id,
        "aqse",
        {
            "weights": {
                "mastery_gap": 0.2,
                "difficulty_fit": 0.2,
                "novelty": 0.1,
                "cost": 0.1,
                "review_urgency": 0.2,
                "exam_proximity": 0.2,
            }
        },
    )
    selector = AqseQuestionSelector(config=config)
    first = await selector.select(
        ctx,
        candidates,
        limits=limits(count=5, extra={"days_to_exam": 5}),
    )
    second = await selector.select(
        ctx,
        list(candidates),
        limits=limits(count=5, extra={"days_to_exam": 5}),
    )
    assert ids(first) == ids(second)
    assert [round(item.score, 9) for item in first] == [
        round(item.score, 9) for item in second
    ]
    scores = [item.score for item in first]
    assert scores == sorted(scores, reverse=True)


# ------------------------------------ 7. batched prerequisite gap prefetch
class _BatchGapKernel:
    """Minimal ``SchedulerKernel`` surface the selector discovers.

    ``prereq_gap`` is the single-node contract and ``prereq_gaps`` its batch
    form; the selector must call the batch form once per candidate set and
    never fall back to a per-point call when the batch answered every point.
    """

    def __init__(self, gaps: dict[UUID, float | None]) -> None:
        self.gaps = gaps
        self.batch_calls: list[tuple[UUID, ...]] = []
        self.single_calls: list[UUID] = []

    async def prereq_gap(
        self,
        ctx: RequestContext,
        *,
        user_id: UUID,
        knowledge_point_id: UUID,
    ) -> float | None:
        self.single_calls.append(knowledge_point_id)
        return self.gaps.get(knowledge_point_id)

    async def prereq_gaps(
        self,
        ctx: RequestContext,
        *,
        user_id: UUID,
        knowledge_point_ids: tuple[UUID, ...],
    ) -> dict[UUID, float | None]:
        self.batch_calls.append(tuple(knowledge_point_ids))
        return {point: self.gaps.get(point) for point in knowledge_point_ids}


@pytest.mark.asyncio
async def test_selector_resolves_prereq_gaps_once_per_candidate_set(
    config: ConfigRegistry, ctx: RequestContext
) -> None:
    blocked = uuid4()
    open_point = uuid4()
    kernel = _BatchGapKernel({blocked: 0.2})
    selector = AqseQuestionSelector(config=config, prereq_gap=kernel.prereq_gap)
    candidates = [
        make_question(question_id=UUID(int=2), point_ids=(blocked,)),
        make_question(question_id=UUID(int=1), point_ids=(open_point,)),
    ]
    limits_ = limits(count=2)

    first = await selector.select(ctx, list(candidates), limits=limits_)
    second = await selector.select(ctx, list(candidates), limits=limits_)

    # One batch lookup per selection, zero per-point contract calls.
    assert kernel.batch_calls == [(blocked, open_point), (blocked, open_point)]
    assert kernel.single_calls == []
    # The collapsed point is still filtered out, deterministically.
    assert ids(first) == ids(second) == [str(UUID(int=1))]


@pytest.mark.asyncio
async def test_selector_takes_the_worst_gap_of_a_multi_point_candidate(
    config: ConfigRegistry, ctx: RequestContext
) -> None:
    ready = uuid4()
    blocked = uuid4()
    kernel = _BatchGapKernel({ready: None, blocked: 0.25})
    selector = AqseQuestionSelector(config=config, prereq_gap=kernel.prereq_gap)
    mixed = make_question(question_id=UUID(int=3), point_ids=(ready, blocked))
    standalone = make_question(question_id=UUID(int=4), point_ids=(ready,))
    selected = await selector.select(
        ctx, [mixed, standalone], limits=limits(count=2)
    )
    assert [item.question_id for item in selected] == [standalone.question_id]
    assert kernel.batch_calls == [(ready, blocked)]


@pytest.mark.asyncio
async def test_selector_falls_back_when_the_batch_misses_a_point(
    config: ConfigRegistry, ctx: RequestContext
) -> None:
    """A partial batch answer must not silently mark the point as ready."""

    blocked = uuid4()
    covered = uuid4()

    class _PartialKernel(_BatchGapKernel):
        async def prereq_gaps(self, ctx, *, user_id, knowledge_point_ids):
            self.batch_calls.append(tuple(knowledge_point_ids))
            # Answers only ``covered``; the other point needs the contract call.
            return {covered: None}

        async def prereq_gap(self, ctx, *, user_id, knowledge_point_id):
            self.single_calls.append(knowledge_point_id)
            return 0.2 if knowledge_point_id == blocked else None

    kernel = _PartialKernel({})
    selector = AqseQuestionSelector(config=config, prereq_gap=kernel.prereq_gap)
    candidates = [
        make_question(question_id=UUID(int=5), point_ids=(blocked,)),
        make_question(question_id=UUID(int=6), point_ids=(covered,)),
    ]
    selected = await selector.select(ctx, candidates, limits=limits(count=2))
    assert [item.question_id for item in selected] == [UUID(int=6)]
    assert kernel.single_calls == [blocked]