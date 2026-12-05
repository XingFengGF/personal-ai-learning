"""``diagnosis`` 模块测试（4.4 冷启动第 0 层 + 第 1 层）。

覆盖三类：

* **纯函数**：先验三级降级链、``n0`` 封顶/正确率收缩、跨用户样本门槛、
  LLM 草案禁止出概率、``q_j`` 选题公式与确定性 tie-break、停诊规则；
* **REST + 真实服务装配**（identity/questions/attempts/diagnosis 全真）：
  会话创建/答题/停诊、四条规则各 1 例、题量与每知识点上限、active 唯一、
  ``max_sessions`` 超限、verdict 为 provisional、非成员 403；
* **接线**：``attempts`` 首次答某知识点时经注入的 ``PriorSignalService`` 取到
  ``imported`` 先验（``prior_source`` 不再是 ``uniform``）；诊断答题只经
  kernel ``EvidenceEventStore`` 落 ``E1`` / ``L0``。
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

from app.modules.diagnosis.contracts import (
    PRIOR_N0_CAP,
    PriorSignal,
    PriorSignalService,
    UNIFORM_PRIOR,
)

BASE = "/api/v1/diagnosis"
ATTEMPTS_BASE = "/api/v1/attempts"


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _run(coro):  # noqa: ANN001 - 同步测试里跑异步小段
    return asyncio.run(coro)


def _headers(user_id: UUID, space_id: UUID | None, role: str = "student") -> dict[str, str]:
    headers = {"X-User-Id": str(user_id), "X-Role": role}
    if space_id is not None:
        headers["X-Space-Id"] = str(space_id)
    return headers


def _error_code(response) -> str:  # noqa: ANN001
    return response.json()["error"]["code"]


@dataclass(slots=True)
class Harness:
    app: Any
    client: TestClient
    user_id: UUID
    outsider_id: UUID
    space_id: UUID
    stage: str
    user: dict[str, str]
    outsider: dict[str, str]

    # -- 数据种子 -----------------------------------------------------------
    def make_questions(
        self,
        knowledge_points: list[UUID],
        *,
        per_knowledge_point: int = 1,
        difficulty: float | None = 0.5,
        question_type: str = "choice",
    ) -> list[UUID]:
        from app.modules.questions.models import Question

        question_ids: list[UUID] = []
        rows: list[Question] = []
        for knowledge_point_id in knowledge_points:
            for index in range(per_knowledge_point):
                question_id = uuid4()
                question_ids.append(question_id)
                rows.append(
                    Question(
                        id=question_id,
                        scope="space",
                        space_id=self.space_id,
                        owner_user_id=None,
                        stage_tag=self.stage,
                        subject="math",
                        question_type=question_type,
                        stem=f"diagnosis q {knowledge_point_id} #{index}",
                        answer={"value": 1},
                        solution_steps=[],
                        error_taxonomy=[],
                        knowledge_point_ids=[str(knowledge_point_id)],
                        difficulty=difficulty,
                        quality_grade="A",
                        status="published",
                        version=1,
                        source="manual",
                        created_by=self.user_id,
                    )
                )
        _run(self._insert(rows))
        return question_ids

    async def _insert(self, rows: list[Any]) -> None:
        async with self.app.state.db.session() as session:
            session.add_all(rows)

    def query(self, statement) -> list[Any]:  # noqa: ANN001
        async def _query() -> list[Any]:
            async with self.app.state.db.session() as session:
                result = await session.execute(statement)
                return list(result.scalars().all())

        return _run(_query())

    # -- 常用组合动作 -------------------------------------------------------
    def create_session(self, *, headers: dict[str, str] | None = None, stage_tag: str | None = None):
        body: dict[str, Any] = {}
        if stage_tag is not None:
            body["stage_tag"] = stage_tag
        return self.client.post(
            f"{BASE}/sessions", json=body, headers=headers or self.user
        )

    def answer(
        self,
        session_id: str,
        question_id: UUID,
        *,
        is_correct: bool,
        duration_ms: int | None = 1000,
        headers: dict[str, str] | None = None,
    ):
        return self.client.post(
            f"{BASE}/sessions/{session_id}/answer",
            json={
                "question_id": str(question_id),
                "is_correct": is_correct,
                "duration_ms": duration_ms,
            },
            headers=headers or self.user,
        )

    def seed_signal(
        self,
        knowledge_point_id: UUID,
        *,
        source: str,
        payload: dict[str, Any],
    ):
        return self.client.post(
            f"{BASE}/prior-signals",
            json={
                "knowledge_point_id": str(knowledge_point_id),
                "source": source,
                "payload": payload,
            },
            headers=self.user,
        )


@pytest.fixture
def env(app, client) -> Harness:  # noqa: ANN001
    from app.modules.identity.models import Space, SpaceMembership, User

    profiles = app.state.config.get(None, "stage_profiles")
    stage = list(profiles)[0]
    user_id, outsider_id = uuid4(), uuid4()
    space_id = uuid4()
    joined = datetime.now(UTC)

    async def _seed() -> None:
        async with app.state.db.session() as session:
            session.add_all(
                [
                    User(
                        id=user_id,
                        email=f"{user_id}@diagnosis.test",
                        password_hash="x",
                        is_active=True,
                    ),
                    # outsider 不是该 space 成员，用于「非成员 403」。
                    User(
                        id=outsider_id,
                        email=f"{outsider_id}@diagnosis.test",
                        password_hash="x",
                        is_active=True,
                    ),
                    Space(
                        id=space_id,
                        name="诊断空间",
                        stage_tag=stage,
                        kind="individual",
                        owner_user_id=user_id,
                        status="active",
                    ),
                    SpaceMembership(
                        space_id=space_id,
                        user_id=user_id,
                        role="owner",
                        status="active",
                        joined_at=joined,
                    ),
                ]
            )

    _run(_seed())
    return Harness(
        app=app,
        client=client,
        user_id=user_id,
        outsider_id=outsider_id,
        space_id=space_id,
        stage=stage,
        user=_headers(user_id, space_id),
        outsider=_headers(outsider_id, space_id),
    )


# ---------------------------------------------------------------------------
# 第 0 层：先验降级链（纯函数）
# ---------------------------------------------------------------------------


def test_prior_imported_beats_self_report() -> None:
    from app.modules.diagnosis.prior import resolve_prior

    signals = {
        "imported": PriorSignal(
            "imported", {"accuracy": 0.8, "question_count": 30}
        ),
        "self_report": PriorSignal("self_report", {"level": "low"}),
    }
    prior = resolve_prior(signals)
    assert prior.source == "imported"
    assert prior.m == pytest.approx(0.8)
    assert prior.n0 == pytest.approx(10.0)  # min(0.5 × 30, 10)
    assert prior.confidence == pytest.approx(0.45)


def test_prior_self_report_used_when_no_imported() -> None:
    from app.modules.diagnosis.prior import resolve_prior

    prior = resolve_prior(
        {"self_report": PriorSignal("self_report", {"level": "high"})}
    )
    assert prior.source == "self_report"
    assert prior.m == pytest.approx(0.7)
    assert prior.n0 == pytest.approx(2.0)
    assert prior.confidence == pytest.approx(0.30)


def test_prior_graph_topology_falls_back_to_beta_1_1() -> None:
    from app.modules.diagnosis.prior import resolve_prior

    prior = resolve_prior(
        {
            "graph_topology": PriorSignal(
                "graph_topology", {"graph_version": "cn-math-v1"}
            )
        }
    )
    assert prior.source == "graph_topology"
    assert (prior.alpha, prior.beta) == (1.0, 1.0)  # 均匀 CPT
    assert prior.confidence == pytest.approx(0.35)
    assert prior.version == "cn-math-v1"


def test_prior_uniform_when_no_signal() -> None:
    from app.modules.diagnosis.prior import resolve_prior

    prior = resolve_prior({})
    assert prior == UNIFORM_PRIOR
    assert prior.source == "uniform"
    assert (prior.m, prior.n0) == (0.5, 1.0)
    # 4.3.1：uniform 先验落库为 Beta(1,1)
    assert (prior.alpha, prior.beta) == (1.0, 1.0)


def test_prior_n0_is_capped_at_ten() -> None:
    from app.modules.diagnosis.prior import resolve_prior

    prior = resolve_prior(
        {
            "imported": PriorSignal(
                "imported", {"accuracy": 0.6, "question_count": 1000}
            )
        }
    )
    assert prior.n0 == pytest.approx(PRIOR_N0_CAP)
    assert prior.alpha == pytest.approx(6.0)
    assert prior.beta == pytest.approx(4.0)


def test_prior_imported_accuracy_is_clamped_to_0_1_0_9() -> None:
    from app.modules.diagnosis.prior import imported_prior

    low = imported_prior({"accuracy": 0.0, "question_count": 10})
    high = imported_prior({"accuracy": 1.0, "question_count": 10})
    assert low is not None and high is not None
    assert low.m == pytest.approx(0.1)
    assert high.m == pytest.approx(0.9)


def test_prior_peer_aggregate_requires_thirty_samples() -> None:
    from app.modules.diagnosis.prior import resolve_prior

    too_small = resolve_prior(
        {
            "peer_aggregate": PriorSignal(
                "peer_aggregate", {"success_rate": 0.6, "sample_count": 20}
            )
        }
    )
    assert too_small.source == "uniform"
    usable = resolve_prior(
        {
            "peer_aggregate": PriorSignal(
                "peer_aggregate", {"success_rate": 0.6, "sample_count": 45}
            )
        }
    )
    assert usable.source == "peer_aggregate"
    assert usable.m == pytest.approx(0.6)
    assert usable.n0 == pytest.approx(10.0)  # min(45/3, 10)


def test_prior_llm_draft_never_uses_numeric_probability() -> None:
    from app.modules.diagnosis.prior import resolve_prior

    prior = resolve_prior(
        {
            "llm_draft": PriorSignal(
                "llm_draft", {"m": 0.95, "accuracy": 0.9, "graph_version": "draft-2"}
            )
        }
    )
    assert prior.source == "llm_draft"
    assert prior.m == pytest.approx(0.5)  # 硬约束①：LLM 不产出概率
    assert prior.n0 == pytest.approx(2.0)


# ---------------------------------------------------------------------------
# 选题 / 停诊（纯函数）
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _FakeQuestion:
    question_id: UUID
    knowledge_point_ids: tuple[UUID, ...]
    difficulty: float | None
    question_type: str = "choice"


def test_predicted_probability_formula_and_clamp() -> None:
    from app.modules.diagnosis.selection import predicted_probability

    assert predicted_probability(0.8, 0.5) == pytest.approx(0.8)
    assert predicted_probability(0.8, 0.9) == pytest.approx(0.6)
    assert predicted_probability(0.8, 0.1) == pytest.approx(0.95)  # 上界截断
    assert predicted_probability(0.1, 0.9) == pytest.approx(0.05)  # 下界截断
    assert predicted_probability(0.7, None) == pytest.approx(0.7)  # 难度缺失


def test_selection_prefers_closest_to_half_and_is_deterministic() -> None:
    from app.modules.diagnosis.selection import select_question

    kp = uuid4()
    easy = _FakeQuestion(uuid4(), (kp,), 0.2)
    middle = _FakeQuestion(uuid4(), (kp,), 0.5)
    hard = _FakeQuestion(uuid4(), (kp,), 0.9)
    candidates = [easy, hard, middle]
    first = select_question(
        candidates,
        p_by_knowledge_point={kp: 0.6},
    )
    second = select_question(
        list(reversed(candidates)),
        p_by_knowledge_point={kp: 0.6},
    )
    assert first is not None and second is not None
    # p=0.6 → 理想难度 0.7；|q−0.5| 最小者为 difficulty=0.5 的 middle
    assert first.question.question_id == middle.question_id
    assert first.question.question_id == second.question.question_id


def test_selection_respects_per_knowledge_point_cap() -> None:
    from app.modules.diagnosis.selection import select_question

    kp = uuid4()
    candidates = [_FakeQuestion(uuid4(), (kp,), 0.5) for _ in range(5)]
    picked = select_question(
        candidates,
        p_by_knowledge_point={kp: 0.5},
        per_knowledge_point_counts={kp: 3},
        max_per_knowledge_point=3,
    )
    assert picked is None


def test_stop_rule_prediction_streak_pure_function() -> None:
    from app.modules.diagnosis.stop_rules import NodeRecord, evaluate

    kp = uuid4()
    nodes = [
        NodeRecord(kp, True, predicted_probability=0.7, duration_ms=100),
        NodeRecord(kp, True, predicted_probability=0.8, duration_ms=100),
        NodeRecord(kp, True, predicted_probability=0.6, duration_ms=100),
    ]
    decision = evaluate(nodes, asked_count=3)
    assert decision.should_stop is True
    assert decision.reason == "prediction_streak"


# ---------------------------------------------------------------------------
# 第 1 层：HTTP 全链路
# ---------------------------------------------------------------------------


def test_create_session_and_get(env: Harness) -> None:
    created = env.create_session()
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["status"] == "active"
    assert body["question_budget"] == 20
    assert body["asked_count"] == 0
    assert body["max_sessions"] == 3
    assert body["provisional"] is True
    assert body["stage_tag"] == env.stage

    fetched = env.client.get(
        f"{BASE}/sessions/{body['session_id']}", headers=env.user
    )
    assert fetched.status_code == 200
    assert fetched.json()["session_id"] == body["session_id"]


def test_active_session_is_unique_per_stage(env: Harness) -> None:
    assert env.create_session().status_code == 201
    second = env.create_session()
    assert second.status_code == 409
    assert _error_code(second) == "diagnosis_session_active_exists"


def test_max_sessions_limit(env: Harness) -> None:
    for _ in range(3):
        created = env.create_session()
        assert created.status_code == 201, created.text
        session_id = created.json()["session_id"]
        stopped = env.client.post(
            f"{BASE}/sessions/{session_id}/stop", headers=env.user
        )
        assert stopped.status_code == 200
        assert stopped.json()["status"] == "stopped"
    blocked = env.create_session()
    assert blocked.status_code == 409
    assert _error_code(blocked) == "diagnosis_session_limit_reached"


def test_answer_writes_e1_l0_evidence(env: Harness) -> None:
    from app.modules.attempts.models import AttemptEvent

    kp = uuid4()
    (question_id,) = env.make_questions([kp], per_knowledge_point=1)
    session_id = env.create_session().json()["session_id"]

    response = env.answer(session_id, question_id, is_correct=True)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["session"]["asked_count"] == 1

    events = env.query(
        select(AttemptEvent).where(AttemptEvent.question_id == question_id)
    )
    assert len(events) == 1
    event = events[0]
    assert event.evidence_type == "E1"
    assert event.hint_level_used == "L0"
    assert event.user_id == env.user_id
    assert event.knowledge_point_id == kp
    assert event.viewed_solution_before_answer is False


def test_stop_rule_question_budget_twenty(env: Harness) -> None:
    knowledge_points = [uuid4() for _ in range(7)]
    question_ids = env.make_questions(knowledge_points, per_knowledge_point=3)
    session_id = env.create_session().json()["session_id"]

    # 每个知识点按 对/错/对 作答，避免触发「连续 3 题与预测一致」。
    grouped: dict[UUID, list[UUID]] = {kp: [] for kp in knowledge_points}
    for index, question_id in enumerate(question_ids):
        grouped[knowledge_points[index // 3]].append(question_id)
    pattern = [True, False, True]
    answers: list[tuple[UUID, bool]] = []
    for knowledge_point_id in knowledge_points:
        for position, question_id in enumerate(grouped[knowledge_point_id]):
            answers.append((question_id, pattern[position]))
    assert len(answers) >= 21

    last = None
    for question_id, is_correct in answers[:20]:
        last = env.answer(session_id, question_id, is_correct=is_correct)
        assert last.status_code == 200, last.text
    assert last is not None
    body = last.json()
    assert body["stopped"] is True
    assert body["stop_reason"] == "question_budget_exhausted"
    assert body["session"]["asked_count"] == 20
    assert body["session"]["status"] == "stopped"

    # 21 题不允许：会话已停诊
    extra = env.answer(session_id, answers[20][0], is_correct=True)
    assert extra.status_code == 409
    assert _error_code(extra) == "diagnosis_session_not_active"


def test_stop_rule_credible_interval_narrow(env: Harness) -> None:
    kp = uuid4()
    (question_id,) = env.make_questions([kp], per_knowledge_point=1)
    # imported 先验 m=0.9, n0=10 → Beta(9,1)，半宽已接近阈值；
    # 再答对 1 题后 Beta(10,1) 半宽 < 0.15。
    signal = env.seed_signal(
        kp, source="imported", payload={"accuracy": 0.9, "question_count": 20}
    )
    assert signal.status_code == 201, signal.text
    session_id = env.create_session().json()["session_id"]
    response = env.answer(session_id, question_id, is_correct=True)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["stopped"] is True
    assert body["stop_reason"] == "credible_interval_narrow"
    assert body["session"]["verdict"]["stopped_reason"] == "credible_interval_narrow"


def test_stop_rule_prediction_streak_three(env: Harness) -> None:
    kp = uuid4()
    question_ids = env.make_questions([kp], per_knowledge_point=4)
    session_id = env.create_session().json()["session_id"]

    first = env.answer(session_id, question_ids[0], is_correct=True)
    second = env.answer(session_id, question_ids[1], is_correct=True)
    third = env.answer(session_id, question_ids[2], is_correct=True)
    assert first.json()["stopped"] is False
    assert second.json()["stopped"] is False
    body = third.json()
    assert body["stopped"] is True
    assert body["stop_reason"] == "prediction_streak"


def test_stop_rule_duration_exceeded(env: Harness) -> None:
    kp = uuid4()
    (question_id,) = env.make_questions([kp], per_knowledge_point=1)
    session_id = env.create_session().json()["session_id"]
    response = env.answer(
        session_id, question_id, is_correct=True, duration_ms=600_000
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["stopped"] is True
    assert body["stop_reason"] == "duration_exceeded"


def test_stop_rule_user_stop(env: Harness) -> None:
    session_id = env.create_session().json()["session_id"]
    stopped = env.client.post(
        f"{BASE}/sessions/{session_id}/stop", headers=env.user
    )
    assert stopped.status_code == 200
    body = stopped.json()
    assert body["status"] == "stopped"
    assert body["stopped_reason"] == "user_stopped"
    assert body["provisional"] is True
    assert body["ended_at"] is not None


def test_verdict_is_provisional(env: Harness) -> None:
    kp = uuid4()
    (question_id,) = env.make_questions([kp], per_knowledge_point=1)
    session_id = env.create_session().json()["session_id"]
    env.answer(session_id, question_id, is_correct=True)
    env.client.post(f"{BASE}/sessions/{session_id}/stop", headers=env.user)

    response = env.client.get(
        f"{BASE}/sessions/{session_id}/verdict", headers=env.user
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["provisional"] is True
    assert body["status"] == "stopped"
    assert len(body["entries"]) == 1
    entry = body["entries"][0]
    assert entry["knowledge_point_id"] == str(kp)
    assert entry["is_provisional"] is True
    assert entry["level"] in {"likely_mastered", "likely_unmastered", "unsure"}

    from app.modules.diagnosis.models import DiagnosisVerdict

    stored = env.query(
        select(DiagnosisVerdict).where(
            DiagnosisVerdict.session_id == UUID(session_id)
        )
    )
    assert len(stored) == 1
    assert stored[0].is_provisional is True


def test_per_knowledge_point_cap_in_next_question(env: Harness) -> None:
    kp = uuid4()
    question_ids = env.make_questions([kp], per_knowledge_point=6)
    session_id = env.create_session().json()["session_id"]
    for position, question_id in enumerate(question_ids[:3]):
        result = env.answer(
            session_id, question_id, is_correct=(position != 1)
        )
        assert result.status_code == 200
        assert result.json()["stopped"] is False

    response = env.client.get(
        f"{BASE}/sessions/{session_id}/next-question", headers=env.user
    )
    assert response.status_code == 200, response.text
    assert response.json() is None  # 该知识点已出满 3 题


def test_question_budget_cannot_exceed_twenty(env: Harness) -> None:
    env.app.state.config.set_override(
        env.space_id, "diagnosis", {"question_budget": 50}
    )
    created = env.create_session()
    assert created.status_code == 201
    assert created.json()["question_budget"] == 20


def test_non_member_is_forbidden(env: Harness) -> None:
    response = env.client.post(
        f"{BASE}/sessions", json={}, headers=env.outsider
    )
    assert response.status_code == 403
    assert _error_code(response) == "not_a_member"


def test_answer_on_stopped_session_conflicts(env: Harness) -> None:
    kp = uuid4()
    question_ids = env.make_questions([kp], per_knowledge_point=2)
    session_id = env.create_session().json()["session_id"]
    env.client.post(f"{BASE}/sessions/{session_id}/stop", headers=env.user)
    response = env.answer(session_id, question_ids[0], is_correct=True)
    assert response.status_code == 409
    assert _error_code(response) == "diagnosis_session_not_active"


def test_duplicate_question_is_rejected(env: Harness) -> None:
    kp = uuid4()
    (question_id,) = env.make_questions([kp], per_knowledge_point=1)
    session_id = env.create_session().json()["session_id"]
    assert env.answer(session_id, question_id, is_correct=True).status_code == 200
    duplicate = env.answer(session_id, question_id, is_correct=False)
    assert duplicate.status_code == 409
    assert _error_code(duplicate) == "diagnosis_question_already_answered"


# ---------------------------------------------------------------------------
# 接线：attempts 首答消费诊断先验
# ---------------------------------------------------------------------------


def test_attempts_first_answer_uses_imported_prior(env: Harness) -> None:
    from app.modules.attempts.models import UserKnowledgeState

    kp = uuid4()
    (question_id,) = env.make_questions([kp], per_knowledge_point=1)
    signal = env.seed_signal(
        kp, source="imported", payload={"accuracy": 0.8, "question_count": 40}
    )
    assert signal.status_code == 201, signal.text

    response = env.client.post(
        ATTEMPTS_BASE,
        json={
            "question_id": str(question_id),
            "question_version": 1,
            "evidence_type": "E1",
            "hint_level_used": "L0",
            "client_attempt_id": str(uuid4()),
            "is_correct": True,
        },
        headers=env.user,
    )
    assert response.status_code in (200, 201), response.text

    rows = env.query(
        select(UserKnowledgeState).where(
            UserKnowledgeState.user_id == env.user_id,
            UserKnowledgeState.knowledge_point_id == kp,
        )
    )
    assert len(rows) == 1
    row = rows[0]
    assert row.prior_source == "imported"  # 不再是 uniform
    assert float(row.prior_alpha) == pytest.approx(8.0)  # 0.8 × 10
    assert float(row.prior_beta) == pytest.approx(2.0)
    assert float(row.prior_confidence) == pytest.approx(0.45)


def test_prior_signal_service_reads_db_and_upserts(env: Harness) -> None:
    from app.modules.diagnosis.models import UserPriorSignal

    kp = uuid4()
    assert (
        env.seed_signal(kp, source="self_report", payload={"level": "high"}).status_code
        == 201
    )
    # 同 (user, kp, source) 覆盖而不是新增
    assert (
        env.seed_signal(kp, source="self_report", payload={"level": "low"}).status_code
        == 201
    )
    rows = env.query(
        select(UserPriorSignal).where(
            UserPriorSignal.user_id == env.user_id,
            UserPriorSignal.knowledge_point_id == kp,
        )
    )
    assert len(rows) == 1

    service = env.app.state.ctx.get_service(PriorSignalService)
    prior = _run(service.get_prior(env.user_id, kp))
    assert prior.source == "self_report"
    assert prior.m == pytest.approx(0.3)
    assert prior.n0 == pytest.approx(2.0)


def test_prior_signal_rejects_uniform_source(env: Harness) -> None:
    kp = uuid4()
    response = env.client.post(
        f"{BASE}/prior-signals",
        json={
            "knowledge_point_id": str(kp),
            "source": "uniform",
            "payload": {},
        },
        headers=env.user,
    )
    assert response.status_code == 422