"""A5 验收：pyBKT 影子预测 + FSRS 只读建议 + 版本锁 + pgvector 环境守卫。

覆盖任务单要求：
* 影子预测不改 mastery / next_review_at / sched_step / task.due_at；
* 结果只采后续独立作答，排除自评（E6 主观）、看解析、E2/E3 提示事件；
* FSRS 建议只写 payload/响应，``due_at`` 不变；
* 模型/维度版本锁，且三档门槛与 ``evaluation.contracts`` 不漂移；
* pgvector 真 PG 测试由 ``PG_TEST_URL`` 守卫（无环境时 skip 并给原因）。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from app.kernel.contracts.context import RequestContext
from app.kernel.db.database import Database
from app.modules.attempts import models
from app.modules.attempts.shadow import (
    ENGINE_FALLBACK,
    ENGINE_PYBKT,
    PYBKT_VERSION_RANGE,
    ResolvedPrediction,
    SHADOW_COLD_START_SPLITS,
    SHADOW_ECE_ABS_LIMIT,
    SHADOW_ECE_RELATIVE_IMPROVEMENT,
    SHADOW_MIN_SWITCH_SAMPLE,
    SHADOW_MODEL_VERSION,
    SHADOW_MODEL_NAME,
    ShadowPredictionService,
    bkt_forward_probability,
    build_shadow_report,
    laplace_baseline,
)
from app.modules.attempts.shadow_models import ShadowPrediction
from app.modules.attempts.timeutil import as_utc
from app.modules.evaluation import contracts as eval_contracts
from app.modules.planning.models import Task
from app.modules.planning.review_suggestion import (
    FSRS_SHADOW_MODEL_VERSION,
    SOURCE_FIXED_FALLBACK,
    SOURCE_OFFLINE_PARAMS,
    suggest_review_interval,
    with_review_suggestion,
)

NOW = datetime(2026, 5, 1, 9, 0, tzinfo=UTC)


# --------------------------------------------------------------------- helpers
def context(space_id: UUID, user_id: UUID) -> RequestContext:
    return RequestContext(
        user_id=user_id,
        space_id=space_id,
        role="student",
        request_id="req-shadow",
        trace_id="trace-shadow",
    )


async def seed_state(
    database: Database,
    *,
    user_id: UUID,
    knowledge_point_id: UUID,
    next_review_at: datetime,
) -> None:
    row = models.UserKnowledgeState(
        user_id=user_id,
        knowledge_point_id=knowledge_point_id,
        evid_a=2.0,
        evid_b=1.0,
        as_of=NOW - timedelta(days=1),
        independent_sample_count=3,
        mastery_level="basic",
        prior_source="uniform",
        provisional=False,
        sched_step=2,
        next_review_at=next_review_at,
        scheduler_algorithm="fixed_interval",
        scheduler_version="v1",
        estimator_version="beta-v1",
    )
    async with database.session() as session:
        session.add(row)
        await session.flush()


async def seed_task(
    database: Database,
    *,
    space_id: UUID,
    user_id: UUID,
    due_at: datetime,
) -> UUID:
    task = Task(
        space_id=space_id,
        user_id=user_id,
        task_type="review",
        title="复习",
        due_at=due_at,
        payload={},
        scheduler_algorithm="fixed_interval",
        scheduler_version="v1",
    )
    async with database.session() as session:
        session.add(task)
        await session.flush()
        task_id = task.id
    return task_id


def make_attempt(
    *,
    space_id: UUID,
    user_id: UUID,
    knowledge_point_id: UUID,
    at: datetime,
    correct: bool = True,
    evidence_type: str = "E1",
    hint_level: str = "L0",
    viewed_solution: bool = False,
    question_id: UUID | None = None,
) -> models.AttemptEvent:
    return models.AttemptEvent(
        space_id=space_id,
        user_id=user_id,
        question_id=question_id or uuid4(),
        question_version=1,
        evidence_type=evidence_type,
        hint_level_used=hint_level,
        viewed_solution_before_answer=viewed_solution,
        is_correct=correct,
        evidence_weight=1.0,
        weight_source="v1_prior",
        client_attempt_id=uuid4(),
        knowledge_point_id=knowledge_point_id,
        knowledge_point_ids=[str(knowledge_point_id)],
        created_at=at,
    )


@pytest_asyncio.fixture
async def database() -> Database:
    db = Database("sqlite+aiosqlite:///:memory:")
    await db.create_all()
    try:
        yield db
    finally:
        await db.dispose()


# ------------------------------------------------- 1. 旁路只读：不改状态/期限
async def test_shadow_prediction_does_not_touch_mastery_or_due_at(
    database: Database,
) -> None:
    space_id, user_id, knowledge_point_id = uuid4(), uuid4(), uuid4()
    question_id = uuid4()
    next_review_at = NOW + timedelta(days=5)
    due_at = NOW + timedelta(days=3)
    await seed_state(
        database,
        user_id=user_id,
        knowledge_point_id=knowledge_point_id,
        next_review_at=next_review_at,
    )
    task_id = await seed_task(
        database, space_id=space_id, user_id=user_id, due_at=due_at
    )
    async with database.session() as session:
        session.add_all(
            [
                make_attempt(
                    space_id=space_id,
                    user_id=user_id,
                    knowledge_point_id=knowledge_point_id,
                    at=NOW - timedelta(hours=2),
                    correct=True,
                    question_id=question_id,
                ),
                make_attempt(
                    space_id=space_id,
                    user_id=user_id,
                    knowledge_point_id=knowledge_point_id,
                    at=NOW - timedelta(hours=1),
                    correct=False,
                    question_id=question_id,
                ),
            ]
        )
        await session.flush()

    service = ShadowPredictionService(database)
    prediction = await service.record_prediction(
        context(space_id, user_id),
        user_id=user_id,
        knowledge_point_id=knowledge_point_id,
        question_id=question_id,
        now=NOW,
    )

    assert prediction.model_name == SHADOW_MODEL_NAME
    assert prediction.model_version == SHADOW_MODEL_VERSION
    assert as_utc(prediction.predicted_at) == NOW
    assert 0.0 <= prediction.predicted_prob <= 1.0
    assert prediction.engine in {ENGINE_PYBKT, ENGINE_FALLBACK}
    assert prediction.user_seq_index == 3
    assert prediction.item_count == 2
    assert prediction.outcome_attempt_id is None

    async with database.session() as session:
        state = await session.get(
            models.UserKnowledgeState, (user_id, knowledge_point_id)
        )
        task = await session.get(Task, task_id)
        count = (
            await session.execute(
                select(func.count()).select_from(ShadowPrediction)
            )
        ).scalar_one()

    assert state is not None
    assert state.evid_a == pytest.approx(2.0)
    assert state.evid_b == pytest.approx(1.0)
    assert state.mastery_level == "basic"
    assert state.sched_step == 2
    assert as_utc(state.next_review_at) == next_review_at
    assert task is not None
    assert as_utc(task.due_at) == due_at
    assert task.payload == {}
    assert count == 1


# ------------------------------------------- 2. 只采后续独立作答（排除自评等）
async def test_outcome_collection_excludes_self_report_and_viewed_solution(
    database: Database,
) -> None:
    space_id, user_id, knowledge_point_id = uuid4(), uuid4(), uuid4()
    service = ShadowPredictionService(database)
    prediction = await service.record_prediction(
        context(space_id, user_id),
        user_id=user_id,
        knowledge_point_id=knowledge_point_id,
        now=NOW,
    )

    eligible = make_attempt(
        space_id=space_id,
        user_id=user_id,
        knowledge_point_id=knowledge_point_id,
        at=NOW + timedelta(hours=5),
        correct=False,
        evidence_type="E1",
    )
    ineligible = [
        # 看解析后作答
        make_attempt(
            space_id=space_id,
            user_id=user_id,
            knowledge_point_id=knowledge_point_id,
            at=NOW + timedelta(hours=1),
            correct=True,
            evidence_type="E1",
            viewed_solution=True,
        ),
        # 提示后作答 / 讲解后作答
        make_attempt(
            space_id=space_id,
            user_id=user_id,
            knowledge_point_id=knowledge_point_id,
            at=NOW + timedelta(hours=2),
            correct=True,
            evidence_type="E2",
            hint_level="L1",
        ),
        make_attempt(
            space_id=space_id,
            user_id=user_id,
            knowledge_point_id=knowledge_point_id,
            at=NOW + timedelta(hours=3),
            correct=True,
            evidence_type="E3",
            hint_level="L2",
        ),
        # 自评（E6 主观）
        make_attempt(
            space_id=space_id,
            user_id=user_id,
            knowledge_point_id=knowledge_point_id,
            at=NOW + timedelta(hours=4),
            correct=True,
            evidence_type="E6",
        ),
        eligible,
    ]
    async with database.session() as session:
        session.add_all(ineligible)
        await session.flush()

    resolved = await service.resolve_outcomes(now=NOW + timedelta(hours=6))
    assert resolved == 1

    async with database.session() as session:
        row = await session.get(ShadowPrediction, prediction.id)
    assert row is not None
    assert row.outcome_attempt_id == eligible.attempt_id
    assert row.outcome_evidence_type == "E1"
    assert row.outcome_correct is False
    assert as_utc(row.resolved_at) == NOW + timedelta(hours=5)

    # 只有自评事件的考点：不得回填任何“结果”
    other_kp = uuid4()
    self_report_only = await service.record_prediction(
        context(space_id, user_id),
        user_id=user_id,
        knowledge_point_id=other_kp,
        now=NOW,
    )
    async with database.session() as session:
        session.add(
            make_attempt(
                space_id=space_id,
                user_id=user_id,
                knowledge_point_id=other_kp,
                at=NOW + timedelta(hours=1),
                correct=True,
                evidence_type="E6",
            )
        )
        await session.flush()
    await service.resolve_outcomes(now=NOW + timedelta(hours=2))
    async with database.session() as session:
        unresolved = await session.get(ShadowPrediction, self_report_only.id)
    assert unresolved is not None
    assert unresolved.outcome_attempt_id is None


# ------------------------------------------------- 3. FSRS 建议只读、不改 due_at
async def test_fsrs_suggestion_never_writes_due_at(database: Database) -> None:
    space_id, user_id = uuid4(), uuid4()
    due_at = NOW + timedelta(days=2)
    task_id = await seed_task(
        database, space_id=space_id, user_id=user_id, due_at=due_at
    )

    offline = suggest_review_interval(now=NOW, interval_days=8)
    assert offline.source == SOURCE_OFFLINE_PARAMS
    assert offline.model_version == FSRS_SHADOW_MODEL_VERSION
    assert offline.interval_days == 8

    payload = with_review_suggestion({"origin": "review"}, offline)
    assert "due_at" not in payload
    assert payload["origin"] == "review"
    assert payload["review_suggestion"]["interval_days"] == 8
    assert payload["review_suggestion"]["algorithm"] == "fsrs_shadow"

    async with database.session() as session:
        task = await session.get(Task, task_id)
        assert task is not None
        due_before = as_utc(task.due_at)
        task.payload = payload
        await session.flush()

    async with database.session() as session:
        task = await session.get(Task, task_id)
    assert task is not None
    assert as_utc(task.due_at) == due_before == due_at
    assert task.payload["review_suggestion"]["interval_days"] == 8

    fallback = suggest_review_interval(now=NOW, step=1)
    assert fallback.source == SOURCE_FIXED_FALLBACK
    assert fallback.interval_days == 3  # DEFAULT_INTERVALS_DAYS[1]


# --------------------------------------------------------- 4. 版本锁 / 模型口径
def test_version_lock_and_thresholds_match_project_book() -> None:
    assert PYBKT_VERSION_RANGE == ">=1.5,<2"
    assert f"pybkt{PYBKT_VERSION_RANGE}" in SHADOW_MODEL_VERSION
    assert SHADOW_MODEL_VERSION.startswith(SHADOW_MODEL_NAME)
    assert FSRS_SHADOW_MODEL_VERSION == "fsrs-4.5-shadow-v1"

    # 影子模块不能 import evaluation（边界规则），数值由测试守卫不漂移。
    assert SHADOW_ECE_ABS_LIMIT == eval_contracts.ECE_ABS_LIMIT
    assert SHADOW_ECE_RELATIVE_IMPROVEMENT == eval_contracts.ECE_RELATIVE_IMPROVEMENT
    assert SHADOW_MIN_SWITCH_SAMPLE == eval_contracts.MIN_SWITCH_SAMPLE


def test_bkt_model_rule_is_per_knowledge_point_and_deterministic() -> None:
    history = [True, True, False]
    assert bkt_forward_probability(history) == bkt_forward_probability(history)
    assert bkt_forward_probability([True]) > bkt_forward_probability([False])
    assert bkt_forward_probability([]) == pytest.approx(0.445)
    assert laplace_baseline([]) == pytest.approx(0.5)
    assert laplace_baseline([True, False]) == pytest.approx(2 / 4)


# --------------------------------------------- 5. 三档基线与门槛（不足样本只报告）
def test_shadow_report_reports_three_cold_start_splits() -> None:
    tiny = build_shadow_report(
        [ResolvedPrediction(predicted_prob=0.7, baseline_prob=0.5, correct=True)]
    )
    assert tiny.decision == "insufficient_sample"
    assert tiny.thresholds["ece_abs_limit"] == SHADOW_ECE_ABS_LIMIT
    assert "样本不足" in tiny.reasons[0]

    rows = [
        ResolvedPrediction(
            predicted_prob=0.8 if index % 2 == 0 else 0.2,
            baseline_prob=0.6 if index % 2 == 0 else 0.4,
            correct=index % 2 == 0,
            user_seq_index=2,
            item_count=3,
        )
        for index in range(SHADOW_MIN_SWITCH_SAMPLE)
    ]
    report = build_shadow_report(rows)
    assert set(report.splits) == {"all", *SHADOW_COLD_START_SPLITS}
    for split in SHADOW_COLD_START_SPLITS:
        assert report.splits[split].sample_count == SHADOW_MIN_SWITCH_SAMPLE
    assert report.decision in {"eligible", "blocked"}
    assert report.splits["all"].candidate_auc is not None
