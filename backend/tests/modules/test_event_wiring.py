"""事件装配（event wiring）集成测试：P0 断链修复的回归栅栏。

覆盖三条链路（全部走 ``TestClient`` 真 HTTP + 真 lifespan，10 模块 startup）：

* ``attempt.recorded``（E3, ``requires_variant_retest=True``）→ planning
  ``create_retest_task`` 入队；E1 不入队；重复 E3 幂等；
* ``review.scheduled`` → attempts 回写 ``user_knowledge_states`` 的
  ``sched_step`` / ``next_review_at`` / ``schedule_reason`` / 调度口径；
* 订阅者异常隔离：handler 抛错或内部依赖失败时，作答响应仍为 200；
* 生产装配下 ``attempt.recorded`` 有且只有 2 个订阅者（planning 自动排程 +
  questions/wrongbook 错题本），``review.scheduled`` 有且只有 1 个
  （attempts 回写知识状态）。

身份约定与 ``tests/modules/test_questions.py`` 一致：直接种 identity 表 +
开发头（``X-User-Id / X-Space-Id``），让 ``space_guard`` 与
``identity.ensure_member`` 都能通过。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.kernel.contracts.estimator import CognitiveStateEstimator
from app.modules.attempts.models import UserKnowledgeState
from app.modules.attempts.module import module as attempts_module
from app.modules.attempts.service import StateRepository
from app.modules.attempts.timeutil import as_utc
from app.modules.identity.models import Space, SpaceMembership, User
from app.modules.planning.contracts import LearningTaskService
from app.modules.planning.models import Task
from app.modules.planning.module import AttemptRecordedHandler
from app.modules.planning.module import module as planning_module
from app.modules.planning.tasks import PlanningService
from app.modules.questions.models import Question

ATTEMPTS = "/api/v1/attempts"
PLANNING_TASKS = "/api/v1/planning/tasks"
SCHEDULE_REVIEW = "/api/v1/planning/schedule/review"


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


@dataclass(frozen=True, slots=True)
class WiringEnv:
    app: Any
    client: TestClient
    user_id: UUID
    space_id: UUID
    knowledge_point_id: UUID
    question_id: UUID
    headers: dict[str, str]


def _headers(user_id: UUID, space_id: UUID) -> dict[str, str]:
    return {
        "X-User-Id": str(user_id),
        "X-Space-Id": str(space_id),
        "X-Role": "owner",
    }


def _attempt_body(env: WiringEnv, evidence_type: str) -> dict[str, Any]:
    return {
        "question_id": str(env.question_id),
        "question_version": 1,
        "evidence_type": evidence_type,
        "hint_level_used": "L0",
        "client_attempt_id": str(uuid4()),
        "is_correct": True,
    }


@pytest.fixture
def wiring(app, client) -> WiringEnv:
    """种一个 active 用户 + space + 成员关系 + 个人题（全部字段最小集）。"""

    user_id, space_id, knowledge_point_id, question_id = (
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
    )

    async def _seed() -> None:
        async with app.state.db.session() as session:
            session.add(
                User(
                    id=user_id,
                    email=f"{user_id}@wiring.test",
                    password_hash="x",
                    is_active=True,
                )
            )
            session.add(
                Space(
                    id=space_id,
                    name="事件装配空间",
                    stage_tag="middle",
                    kind="individual",
                    owner_user_id=user_id,
                    status="active",
                )
            )
            session.add(
                SpaceMembership(
                    space_id=space_id,
                    user_id=user_id,
                    role="owner",
                    status="active",
                    joined_at=datetime.now(UTC),
                )
            )
            session.add(
                Question(
                    id=question_id,
                    scope="personal",
                    owner_user_id=user_id,
                    stage_tag="middle",
                    question_type="choice",
                    stem="1 + 1 = ?",
                    answer={"value": "2"},
                    knowledge_point_ids=[str(knowledge_point_id)],
                    version=1,
                    status="published",
                )
            )

    _run(_seed())
    return WiringEnv(
        app=app,
        client=client,
        user_id=user_id,
        space_id=space_id,
        knowledge_point_id=knowledge_point_id,
        question_id=question_id,
        headers=_headers(user_id, space_id),
    )


def _record(env: WiringEnv, evidence_type: str) -> dict[str, Any]:
    response = env.client.post(
        ATTEMPTS,
        headers=env.headers,
        json=_attempt_body(env, evidence_type),
    )
    assert response.status_code == 200, response.text
    return response.json()


def _tasks(env: WiringEnv) -> list[dict[str, Any]]:
    response = env.client.get(PLANNING_TASKS, headers=env.headers)
    assert response.status_code == 200, response.text
    return response.json()


def _state(env: WiringEnv) -> UserKnowledgeState | None:
    async def _do() -> UserKnowledgeState | None:
        async with env.app.state.db.session() as session:
            return await session.get(
                UserKnowledgeState,
                (env.user_id, env.knowledge_point_id),
            )

    return _run(_do())


def _retest_rows(env: WiringEnv) -> list[Task]:
    async def _do() -> list[Task]:
        async with env.app.state.db.session() as session:
            result = await session.scalars(
                select(Task).where(Task.task_type == "retest")
            )
            return list(result)

    return _run(_do())


# --------------------------------------------------------------- 订阅装配断言
def test_startup_subscribes_both_topics_exactly_once(
    app, wiring: WiringEnv
) -> None:
    events = app.state.events
    # attempt.recorded: planning（自动排程）+ questions（错题本自动收录）。
    assert events.subscriber_count("attempt.recorded") == 2
    # review.scheduled: 只有 attempts 回写 user_knowledge_states。
    assert events.subscriber_count("review.scheduled") == 1


def test_repeated_wiring_is_idempotent(app, wiring: WiringEnv) -> None:
    """同一总线重复装配不重复订阅（单实例语义）。"""

    ctx = app.state.ctx
    events = app.state.events
    attempts_module._wire_events(
        ctx,
        StateRepository(
            config=ctx.config,
            estimator=ctx.get_service(CognitiveStateEstimator),
        ),
    )
    planning_module._wire_events(ctx, ctx.get_service(LearningTaskService))
    attempts_module._wire_events(
        ctx,
        StateRepository(
            config=ctx.config,
            estimator=ctx.get_service(CognitiveStateEstimator),
        ),
    )
    planning_module._wire_events(ctx, ctx.get_service(LearningTaskService))

    assert events.subscriber_count("attempt.recorded") == 2
    assert events.subscriber_count("review.scheduled") == 1


# ------------------------------------------------------------- E3 自动复测入队
def test_e1_does_not_enqueue_retest(wiring: WiringEnv) -> None:
    _record(wiring, "E1")

    tasks = _tasks(wiring)
    assert [task for task in tasks if task["task_type"] == "retest"] == []
    assert _retest_rows(wiring) == []


def test_e3_enqueues_exactly_one_retest_task(wiring: WiringEnv) -> None:
    _record(wiring, "E3")

    retests = [task for task in _tasks(wiring) if task["task_type"] == "retest"]
    assert len(retests) == 1
    assert retests[0]["payload"]["knowledge_point_id"] == str(
        wiring.knowledge_point_id
    )
    assert retests[0]["payload"]["is_retest"] is True
    assert retests[0]["payload"]["source_event"] == "E3"
    assert retests[0]["status"] in {"pending", "in_progress"}
    assert retests[0]["due_at"] is not None


def test_repeated_e3_is_idempotent(wiring: WiringEnv) -> None:
    _record(wiring, "E3")
    _record(wiring, "E3")

    assert len(_retest_rows(wiring)) == 1
    retests = [task for task in _tasks(wiring) if task["task_type"] == "retest"]
    assert len(retests) == 1


def test_e3_retest_task_carries_source_question_and_degraded(
    wiring: WiringEnv,
) -> None:
    """E3 复测任务带原题 ``question_id``；无变式 → ``retest_degraded=True``。"""

    _record(wiring, "E3")

    retests = [task for task in _tasks(wiring) if task["task_type"] == "retest"]
    assert len(retests) == 1
    payload = retests[0]["payload"]
    assert payload["question_id"] == str(wiring.question_id)
    assert payload["is_retest"] is True
    # planning 只能带原题（跨模块不允许读 questions 内部选变式），因此自动入队
    # 的复测一律先标降级；调用方选到变式后经任务 payload 回填。
    assert payload["retest_degraded"] is True
    assert "variant_type" not in payload


def test_degraded_retest_attempt_records_reduced_weight(
    wiring: WiringEnv,
) -> None:
    """降级复测证据：``weight_source=degraded``、E4 权重 0.90→0.80；幂等。"""

    _record(wiring, "E3")
    retest = [task for task in _tasks(wiring) if task["task_type"] == "retest"][0]
    assert retest["payload"]["retest_degraded"] is True
    parent = _record(wiring, "E1")["attempt_id"]

    body = {
        "question_id": str(wiring.question_id),
        "question_version": 1,
        "evidence_type": "E4",
        "hint_level_used": "L0",
        "client_attempt_id": str(uuid4()),
        "is_correct": True,
        "is_retest": True,
        "parent_attempt_id": parent,
        # 复测任务 payload 的无变式标记随证据带下来（V1 不新增列，沿用
        # step_records 的保留键，与 expected_duration_ms 同一先例）。
        "step_records": {
            "retest_degraded": retest["payload"]["retest_degraded"]
        },
    }
    response = wiring.client.post(ATTEMPTS, headers=wiring.headers, json=body)
    assert response.status_code == 200, response.text
    recorded = response.json()
    assert recorded["weight_source"] == "degraded"
    assert recorded["evidence_weight"] == pytest.approx(0.80)
    assert recorded["is_retest"] is True

    # 幂等：同一 client_attempt_id 重放不重复入账，权重仍是 0.80。
    replay = wiring.client.post(ATTEMPTS, headers=wiring.headers, json=body)
    assert replay.status_code == 200, replay.text
    assert replay.json()["attempt_id"] == recorded["attempt_id"]
    assert replay.json()["weight_source"] == "degraded"
    assert replay.json()["evidence_weight"] == pytest.approx(0.80)


# ------------------------------------------------- review.scheduled 状态回写
def test_review_scheduled_updates_knowledge_state(wiring: WiringEnv) -> None:
    # 作答先建出 user_knowledge_states 行（状态只由证据产生）。
    _record(wiring, "E1")
    # 6.2.1 闭环：E1 现在会自动算下一次复习并广播 review.scheduled。
    auto = _state(wiring)
    assert auto is not None
    assert auto.sched_step == 0
    assert auto.next_review_at is not None
    assert auto.schedule_reason == "attempt:first_contact"
    auto_due = as_utc(auto.next_review_at)

    response = wiring.client.post(
        SCHEDULE_REVIEW,
        headers=wiring.headers,
        json={
            "knowledge_point_id": str(wiring.knowledge_point_id),
            "step": 2,
            "reason": "review_pass",
        },
    )
    assert response.status_code == 200, response.text
    scheduled = response.json()
    assert scheduled["step"] == 2
    assert scheduled["algorithm"] == "fixed_interval"
    assert scheduled["version"] == "v1"

    after = _state(wiring)
    assert after is not None
    assert after.sched_step == 2
    assert after.next_review_at is not None
    assert after.schedule_reason == "review_pass"
    assert after.scheduler_algorithm == "fixed_interval"
    assert after.scheduler_version == "v1"
    expected = datetime.fromisoformat(scheduled["next_review_at"])
    assert abs((as_utc(after.next_review_at) - as_utc(expected)).total_seconds()) < 1
    # 手动排程确实覆盖了自动算出的 due（不是同一个值）。
    assert abs((as_utc(expected) - auto_due).total_seconds()) > 1


def test_review_scheduled_ignores_missing_state_row(wiring: WiringEnv) -> None:
    """没有状态行时只忽略（不凭空建行），排程接口本身仍成功。"""

    response = wiring.client.post(
        SCHEDULE_REVIEW,
        headers=wiring.headers,
        json={
            "knowledge_point_id": str(uuid4()),
            "step": 1,
            "reason": "review_pass",
        },
    )
    assert response.status_code == 200, response.text
    assert _state(wiring) is None


# --------------------------------------------------------------- 异常隔离
def test_handler_exception_does_not_break_attempt(
    wiring: WiringEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    """订阅者自身抛错时，EventBus 隔离 → 作答仍 200、且不入队。"""

    async def _boom(self, payload):  # noqa: ANN001 - 模拟 handler 崩溃
        raise RuntimeError("subscriber exploded")

    monkeypatch.setattr(AttemptRecordedHandler, "__call__", _boom)

    body = _record(wiring, "E3")
    assert UUID(body["attempt_id"])
    assert _retest_rows(wiring) == []


def test_retest_failure_is_swallowed_by_handler(
    wiring: WiringEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    """入队失败只在 handler 内部记日志，不放任异常穿透作答事务。"""

    async def _boom(self, *args, **kwargs):  # noqa: ANN001 - 模拟 planning 故障
        raise RuntimeError("planning down")

    monkeypatch.setattr(PlanningService, "create_retest_task", _boom)

    body = _record(wiring, "E3")
    assert UUID(body["attempt_id"])
    assert _retest_rows(wiring) == []

# --------------------------------------------- 自动排程闭环（6.2.1 端到端）
def _review_rows(env: WiringEnv) -> list[Task]:
    async def _do() -> list[Task]:
        async with env.app.state.db.session() as session:
            result = await session.scalars(
                select(Task).where(Task.task_type == "review")
            )
            return list(result)

    return _run(_do())


def test_e1_auto_schedules_and_creates_review_task(wiring: WiringEnv) -> None:
    _record(wiring, "E1")

    reviews = _review_rows(wiring)
    assert len(reviews) == 1
    review = reviews[0]
    assert review.payload["knowledge_point_id"] == str(wiring.knowledge_point_id)
    assert review.payload["scheduler_algorithm"] == "fixed_interval"
    assert review.payload["scheduler_version"] == "v1"
    assert review.payload["scheduled_from"] == "state"
    assert review.payload["sched_step"] == 0
    assert review.due_at is not None

    state = _state(wiring)
    assert state is not None
    assert state.sched_step == 0
    assert state.next_review_at is not None
    # 自动排程写入的 due 与任务 due 完全一致（单一权威）。
    assert abs(
        (as_utc(state.next_review_at) - as_utc(review.due_at)).total_seconds()
    ) < 1
    # E1 首次接触 → step 0 → 24h 后复习
    delta = as_utc(review.due_at) - datetime.now(UTC)
    assert 23 * 3600 < delta.total_seconds() < 25 * 3600


def test_e3_keeps_retest_and_does_not_duplicate_review_task(
    wiring: WiringEnv,
) -> None:
    _record(wiring, "E3")

    retests = _retest_rows(wiring)
    assert len(retests) == 1
    # E3 的 24h 复测任务本身就是那次排期，不再重复建 review 任务。
    assert _review_rows(wiring) == []
    state = _state(wiring)
    assert state is not None
    assert state.sched_step == 0
    assert state.next_review_at is not None


def test_second_independent_pass_advances_step(wiring: WiringEnv) -> None:
    _record(wiring, "E1")
    first_due = _review_rows(wiring)[0].due_at
    # 第二次独立通过：step 0 → 1，eff(1)=round(3*0.8)=2 天
    _record(wiring, "E1")

    state = _state(wiring)
    assert state is not None
    assert state.sched_step == 1
    # 2 天后的复习超出「now+1 天」入队窗口 → 不再新建任务（等 from-state 补齐）
    reviews = _review_rows(wiring)
    assert len(reviews) == 1
    assert as_utc(reviews[0].due_at) == as_utc(first_due)
    assert state.next_review_at is not None
    assert (as_utc(state.next_review_at) - as_utc(first_due)).days == 1


def test_schedule_from_state_endpoint_materialises_due_reviews(
    wiring: WiringEnv,
) -> None:
    _record(wiring, "E1")
    # 把状态表里的 due 拉近到「现在之前」，模拟定时任务到期
    async def _rewind() -> None:
        async with wiring.app.state.db.session() as session:
            row = await session.get(
                UserKnowledgeState,
                (wiring.user_id, wiring.knowledge_point_id),
            )
            assert row is not None
            row.next_review_at = datetime(2020, 1, 1, tzinfo=UTC)
        async with wiring.app.state.db.session() as session:
            for task in (await session.scalars(select(Task))).all():
                await session.delete(task)

    _run(_rewind())

    response = wiring.client.post(
        "/api/v1/planning/schedule/from-state",
        headers=wiring.headers,
        json={"days": 1},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["created"] == 1
    assert body["tasks"][0]["payload"]["knowledge_point_id"] == str(
        wiring.knowledge_point_id
    )

    # 幂等：再次调用不会多建任务
    again = wiring.client.post(
        "/api/v1/planning/schedule/from-state",
        headers=wiring.headers,
        json={"days": 1},
    )
    assert again.status_code == 200
    assert again.json()["created"] == 1
    assert len(_review_rows(wiring)) == 1

    # GET /due 也读状态表：同样返回这条到期复习
    due = wiring.client.get("/api/v1/planning/due", headers=wiring.headers)
    assert due.status_code == 200, due.text
    assert [item["task_id"] for item in due.json()] == [body["tasks"][0]["task_id"]]
    assert due.json()[0]["source"] == "state"


def test_exam_date_clips_scheduled_review(wiring: WiringEnv) -> None:
    exam = datetime.now(UTC).date()
    created = wiring.client.post(
        "/api/v1/planning/exams",
        headers=wiring.headers,
        json={"subject": "数学", "exam_date": exam.isoformat()},
    )
    assert created.status_code == 201, created.text

    _record(wiring, "E1")
    state = _state(wiring)
    assert state is not None
    assert state.next_review_at is not None
    # 考试就在今天：due 不能排到考后。
    assert as_utc(state.next_review_at).date() <= exam
