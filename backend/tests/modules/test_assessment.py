"""``assessment`` 模块的 HTTP 层测试（P1-5 能力测评 + P2-4 模拟套卷 + 报告）。

覆盖（≥14 条）：创建（10/20 题、A/B 级优先、确定性）、空题库/题量不足 422、
开始（幂等）、作答（未开始 409、超时 409、未知题 404）、交卷（自动判分、
主观题 pending_review、重复提交幂等、跨用户/跨 space 403）、报告（总分/正确率/
知识点变化/能力雷达/薄弱点/provisional）、``capability_results`` 落库与账号级
「掌握变化」、证据只经 kernel ``EvidenceEventStore``（capability=E1、mock_exam=E4）。

前置数据按 ``test_attempts_http.py`` 的方式直接向 identity / questions 表种子：
每个知识点一个题池，题池规模是判定「选满 10 题」的唯一变量，因此用例对随机
UUID 不敏感（选题本身是确定性的）。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

BASE = "/api/v1/assessment"

OBJECTIVE_TYPES = {"choice", "fill"}


# --------------------------------------------------------------------- helpers
def _run(coro):  # noqa: ANN001 - 与 test_attempts_http.py 同款同步小助手
    return asyncio.run(coro)


def _headers(
    user_id: UUID, space_id: UUID | None, role: str = "student"
) -> dict[str, str]:
    headers = {"X-User-Id": str(user_id), "X-Role": role}
    if space_id is not None:
        headers["X-Space-Id"] = str(space_id)
    return headers


def _error_code(response) -> str:  # noqa: ANN001
    return response.json()["error"]["code"]


def _create(client: TestClient, headers: dict[str, str], **body: Any):
    payload: dict[str, Any] = {"kind": "capability"}
    payload.update(body)
    return client.post(f"{BASE}/", headers=headers, json=payload)


def _create_ok(client: TestClient, headers: dict[str, str], **body: Any) -> dict:
    response = _create(client, headers, **body)
    assert response.status_code == 201, response.text
    return response.json()


def _start(client: TestClient, headers: dict[str, str], assessment_id: str):
    return client.post(f"{BASE}/{assessment_id}/start", headers=headers)


def _answer(
    client: TestClient,
    headers: dict[str, str],
    assessment_id: str,
    question_id: str,
    answer: Any,
    duration_ms: int | None = 1200,
):
    body: dict[str, Any] = {"question_id": question_id, "answer": answer}
    if duration_ms is not None:
        body["duration_ms"] = duration_ms
    return client.post(
        f"{BASE}/{assessment_id}/answer", headers=headers, json=body
    )


def _submit(
    client: TestClient,
    headers: dict[str, str],
    assessment_id: str,
    **params: Any,
):
    return client.post(
        f"{BASE}/{assessment_id}/submit",
        headers=headers,
        params=params or None,
    )


def _get(client: TestClient, headers: dict[str, str], assessment_id: str) -> dict:
    response = client.get(f"{BASE}/{assessment_id}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _report(client: TestClient, headers: dict[str, str], assessment_id: str) -> dict:
    response = client.get(f"{BASE}/{assessment_id}/report", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _answer_all(
    client: TestClient,
    headers: dict[str, str],
    detail: dict,
    specs: dict[UUID, dict],
    *,
    correct: bool,
) -> None:
    """按题池元数据作答：客观题答对/答错，主观题写一段文字。"""

    for item in detail["items"]:
        spec = specs[UUID(item["question_id"])]
        if spec["type"] in OBJECTIVE_TYPES:
            value = spec["value"] if correct else "__definitely_wrong__"
            response = _answer(
                client, headers, detail["assessment_id"], item["question_id"], value
            )
        else:
            response = _answer(
                client, headers, detail["assessment_id"], item["question_id"], "我的解答"
            )
        assert response.status_code == 200, response.text


def _expire(app, assessment_id: str) -> None:  # noqa: ANN001
    """把测评的截止时间改到过去（模拟时限过期，不改状态机）。"""

    from app.modules.assessment.models import Assessment

    async def go() -> None:
        async with app.state.db.session() as session:
            row = await session.get(Assessment, UUID(assessment_id))
            assert row is not None
            config = dict(row.config or {})
            config["deadline_at"] = (
                datetime.now(UTC) - timedelta(minutes=5)
            ).isoformat()
            row.config = config

    _run(go())


def _fetch_evidence(app, user_id: UUID) -> list[dict[str, Any]]:  # noqa: ANN001
    from sqlalchemy import select

    from app.modules.attempts.models import AttemptEvent

    async def go() -> list[dict[str, Any]]:
        async with app.state.db.session() as session:
            rows = (
                await session.execute(
                    select(AttemptEvent).where(AttemptEvent.user_id == user_id)
                )
            ).scalars().all()
            return [
                {
                    "question_id": row.question_id,
                    "evidence_type": row.evidence_type,
                    "is_correct": row.is_correct,
                    "step_records": dict(row.step_records or {}),
                }
                for row in rows
            ]

    return _run(go())


def _fetch_capability_results(app, user_id: UUID) -> list[dict[str, Any]]:  # noqa: ANN001
    from sqlalchemy import select

    from app.modules.assessment.models import CapabilityResult

    async def go() -> list[dict[str, Any]]:
        async with app.state.db.session() as session:
            rows = (
                await session.execute(
                    select(CapabilityResult)
                    .where(CapabilityResult.user_id == user_id)
                    .order_by(CapabilityResult.created_at)
                )
            ).scalars().all()
            return [
                {
                    "capability_id": row.capability_id,
                    "score": row.score,
                    "level": row.level,
                    "uncertainty": row.uncertainty,
                    "source_assessment_id": row.source_assessment_id,
                }
                for row in rows
            ]

    return _run(go())


@dataclass(slots=True)
class Env:
    user_id: UUID
    other_id: UUID
    outsider_id: UUID
    empty_user_id: UUID
    space_id: UUID
    other_space_id: UUID
    empty_space_id: UUID
    kp_obj: UUID
    kp_mix: UUID
    kp_thin: UUID
    kp_grade: UUID
    kp_grades: UUID
    grade_mix_ids: dict[str, tuple[UUID, ...]]
    kp_all_c: UUID
    all_c_ids: tuple[UUID, ...]
    kp_thin_allowed: UUID
    thin_allowed_ids: tuple[UUID, ...]
    kp_mock: UUID
    mock_grade_ids: dict[str, tuple[UUID, ...]]
    a_grade_question: UUID
    specs: dict[UUID, dict[str, Any]]
    user: dict[str, str]
    other: dict[str, str]
    outsider: dict[str, str]
    empty_user: dict[str, str]
    other_space_user: dict[str, str]


@pytest.fixture
def env(app) -> Env:  # noqa: ANN001
    from app.modules.identity.models import Space, SpaceMembership, User
    from app.modules.questions.models import Question

    raw_stage = app.state.config.get(None, "stage_tag")
    stage = raw_stage if isinstance(raw_stage, str) and raw_stage else "middle"

    user_id, other_id, outsider_id, empty_user_id = (
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
    )
    space_id, other_space_id, empty_space_id = uuid4(), uuid4(), uuid4()
    kp_obj, kp_mix, kp_thin, kp_grade = uuid4(), uuid4(), uuid4(), uuid4()
    joined = datetime.now(UTC)
    specs: dict[UUID, dict[str, Any]] = {}
    questions: list[Question] = []

    def add_question(
        space: UUID,
        knowledge_points: tuple[UUID, ...],
        *,
        qtype: str,
        value: Any = None,
        grade: str = "A",
        answer: dict[str, Any] | None = None,
    ) -> UUID:
        question_id = uuid4()
        expected = answer if answer is not None else {"value": value}
        specs[question_id] = {"type": qtype, "value": value, "answer": expected}
        questions.append(
            Question(
                id=question_id,
                scope="space",
                space_id=space,
                owner_user_id=None,
                stage_tag=stage,
                subject="math",
                question_type=qtype,
                stem=f"测评题 {question_id}",
                options=[{"key": "A", "text": "选项 A"}] if qtype == "choice" else None,
                answer=expected,
                solution_steps=[],
                error_taxonomy=[],
                knowledge_point_ids=[str(item) for item in knowledge_points],
                quality_grade=grade,
                status="published",
                version=1,
                source="manual",
                created_by=user_id,
            )
        )
        return question_id

    # 能力测评：一个纯客观题池（12 题，够选 10 题）。
    for index in range(12):
        if index % 2 == 0:
            add_question(space_id, (kp_obj,), qtype="choice", value="A")
        else:
            add_question(space_id, (kp_obj,), qtype="fill", value=100 + index)
    # 混合题池：6 客观 + 4 主观（选满 10 题，用于 pending_review）。
    for index in range(6):
        add_question(
            space_id,
            (kp_mix,),
            qtype="choice" if index % 2 == 0 else "fill",
            value="B" if index % 2 == 0 else 200 + index,
        )
    for _ in range(4):
        add_question(
            space_id,
            (kp_mix,),
            qtype="subjective",
            answer={"rubric": "论证清晰、步骤完整"},
        )
    # 题量不足：只有 2 题（=> 422 insufficient_questions）。
    for index in range(2):
        add_question(space_id, (kp_thin,), qtype="choice", value="C")
    # A/B 级优先：11 道 B + 1 道 A。
    a_grade_question = add_question(
        space_id, (kp_grade,), qtype="choice", value="A", grade="A"
    )
    for index in range(11):
        add_question(
            space_id, (kp_grade,), qtype="fill", value=300 + index, grade="B"
        )
    # 另一个 space 的题池（10 题，够建一个 capability 测评；不可被 space A 看到）。
    for index in range(10):
        add_question(
            other_space_id,
            (kp_obj,),
            qtype="choice",
            value="A",
        )

    # 正式测评质量门槛（项目书 3.2 / 16）：A/B/C 各 5 题，capability 恰好能选满 10。
    kp_grades = uuid4()
    grade_mix: dict[str, list[UUID]] = {"A": [], "B": [], "C": []}
    for grade in ("A", "B", "C"):
        for _ in range(5):
            grade_mix[grade].append(
                add_question(
                    space_id, (kp_grades,), qtype="choice", value="A", grade=grade
                )
            )
    # 全 C 级题池：正式测评必须 422 no_eligible_questions，不能静默降级。
    kp_all_c = uuid4()
    all_c_ids = [
        add_question(space_id, (kp_all_c,), qtype="choice", value="A", grade="C")
        for _ in range(5)
    ]
    # A/B 不足额：3 A + 1 B + 6 C ⇒ capability 需 10 题，A/B 只有 4 道。
    kp_thin_allowed = uuid4()
    thin_allowed_ids: list[UUID] = []
    for grade, amount in (("A", 3), ("B", 1), ("C", 6)):
        for _ in range(amount):
            thin_allowed_ids.append(
                add_question(
                    space_id,
                    (kp_thin_allowed,),
                    qtype="choice",
                    value="A",
                    grade=grade,
                )
            )
    # mock_exam（需 20 题）：12 A + 12 B + 5 C ⇒ 只能从 24 道 A/B 里选。
    kp_mock = uuid4()
    mock_grade: dict[str, list[UUID]] = {"A": [], "B": [], "C": []}
    for grade, amount in (("A", 12), ("B", 12), ("C", 5)):
        for _ in range(amount):
            mock_grade[grade].append(
                add_question(
                    space_id, (kp_mock,), qtype="choice", value="A", grade=grade
                )
            )

    async def seed() -> None:
        async with app.state.db.session() as session:
            session.add_all(
                [
                    User(
                        id=user_id,
                        email=f"{user_id}@assessment.test",
                        password_hash="x",
                        is_active=True,
                    ),
                    User(
                        id=other_id,
                        email=f"{other_id}@assessment.test",
                        password_hash="x",
                        is_active=True,
                    ),
                    User(
                        id=outsider_id,
                        email=f"{outsider_id}@assessment.test",
                        password_hash="x",
                        is_active=True,
                    ),
                    User(
                        id=empty_user_id,
                        email=f"{empty_user_id}@assessment.test",
                        password_hash="x",
                        is_active=True,
                    ),
                    Space(
                        id=space_id,
                        name="测评空间 A",
                        stage_tag=stage,
                        kind="individual",
                        owner_user_id=user_id,
                        status="active",
                    ),
                    Space(
                        id=other_space_id,
                        name="测评空间 B",
                        stage_tag=stage,
                        kind="individual",
                        owner_user_id=other_id,
                        status="active",
                    ),
                    Space(
                        id=empty_space_id,
                        name="空题库空间",
                        stage_tag=stage,
                        kind="individual",
                        owner_user_id=empty_user_id,
                        status="active",
                    ),
                    SpaceMembership(
                        space_id=space_id,
                        user_id=user_id,
                        role="owner",
                        status="active",
                        joined_at=joined,
                    ),
                    SpaceMembership(
                        space_id=space_id,
                        user_id=other_id,
                        role="student",
                        status="active",
                        joined_at=joined,
                    ),
                    SpaceMembership(
                        space_id=other_space_id,
                        user_id=other_id,
                        role="owner",
                        status="active",
                        joined_at=joined,
                    ),
                    SpaceMembership(
                        space_id=empty_space_id,
                        user_id=empty_user_id,
                        role="owner",
                        status="active",
                        joined_at=joined,
                    ),
                    *questions,
                ]
            )

    _run(seed())
    return Env(
        user_id=user_id,
        other_id=other_id,
        outsider_id=outsider_id,
        empty_user_id=empty_user_id,
        space_id=space_id,
        other_space_id=other_space_id,
        empty_space_id=empty_space_id,
        kp_obj=kp_obj,
        kp_mix=kp_mix,
        kp_thin=kp_thin,
        kp_grade=kp_grade,
        kp_grades=kp_grades,
        grade_mix_ids={key: tuple(value) for key, value in grade_mix.items()},
        kp_all_c=kp_all_c,
        all_c_ids=tuple(all_c_ids),
        kp_thin_allowed=kp_thin_allowed,
        thin_allowed_ids=tuple(thin_allowed_ids),
        kp_mock=kp_mock,
        mock_grade_ids={key: tuple(value) for key, value in mock_grade.items()},
        a_grade_question=a_grade_question,
        specs=specs,
        user=_headers(user_id, space_id),
        other=_headers(other_id, space_id),
        outsider=_headers(outsider_id, space_id),
        empty_user=_headers(empty_user_id, empty_space_id),
        other_space_user=_headers(other_id, other_space_id),
    )


# ------------------------------------------------------------------ 创建（POST）
def test_create_capability_returns_draft_with_ten_items(
    client: TestClient, env: Env
) -> None:
    body = _create_ok(
        client, env.user, kind="capability", knowledge_point_ids=[str(env.kp_obj)]
    )

    assert body["kind"] == "capability"
    assert body["status"] == "draft"
    assert body["space_id"] == str(env.space_id)
    assert body["user_id"] == str(env.user_id)
    assert body["question_count"] == 10
    assert len(body["items"]) == 10
    assert [item["order"] for item in body["items"]] == list(range(1, 11))
    assert [item["question_id"] for item in body["items"]] == body["config"][
        "question_ids"
    ]
    assert all(item["score"] == pytest.approx(1.0) for item in body["items"])
    assert body["config"]["total_score"] == pytest.approx(10.0)
    assert body["config"]["selection"]["algorithm"] == "deterministic_grade_then_id"
    assert body["config"]["knowledge_point_ids"] == [str(env.kp_obj)]
    assert body["started_at"] is None
    assert body["report"] is None


def test_create_mock_exam_selects_twenty_and_sets_time_limit(
    client: TestClient, env: Env
) -> None:
    body = _create_ok(client, env.user, kind="mock_exam", subject="math")

    assert body["kind"] == "mock_exam"
    assert body["status"] == "draft"
    assert body["question_count"] == 20
    assert len(body["items"]) == 20
    assert body["config"]["time_limit_minutes"] == 90
    assert body["config"]["total_score"] == pytest.approx(20.0)
    assert body["subject"] == "math"


def test_selection_is_deterministic_for_same_inputs(
    client: TestClient, env: Env
) -> None:
    first = _create_ok(
        client, env.user, kind="capability", knowledge_point_ids=[str(env.kp_obj)]
    )
    second = _create_ok(
        client, env.user, kind="capability", knowledge_point_ids=[str(env.kp_obj)]
    )

    assert first["config"]["question_ids"] == second["config"]["question_ids"]
    assert [item["question_id"] for item in first["items"]] == [
        item["question_id"] for item in second["items"]
    ]


def test_selection_prefers_grade_a(client: TestClient, env: Env) -> None:
    body = _create_ok(
        client, env.user, kind="capability", knowledge_point_ids=[str(env.kp_grade)]
    )
    question_ids = body["config"]["question_ids"]

    assert len(question_ids) == 10
    # 唯一一道 A 级题必须入选且排第一（其余 11 道都是 B）。
    assert question_ids[0] == str(env.a_grade_question)


def test_empty_question_bank_is_422(client: TestClient, env: Env) -> None:
    response = _create(client, env.empty_user, kind="capability")

    assert response.status_code == 422, response.text
    assert _error_code(response) == "empty_question_bank"


def test_insufficient_questions_is_422(client: TestClient, env: Env) -> None:
    response = _create(
        client, env.user, kind="capability", knowledge_point_ids=[str(env.kp_thin)]
    )

    assert response.status_code == 422, response.text
    assert _error_code(response) == "insufficient_questions"
    details = response.json()["error"]["details"]
    assert details["required"] == 10
    assert details["available"] == 2


# ------------------------------------------------------------------ 开始（POST）
def test_start_activates_and_is_idempotent(client: TestClient, env: Env) -> None:
    created = _create_ok(
        client, env.user, kind="capability", knowledge_point_ids=[str(env.kp_obj)]
    )
    first = _start(client, env.user, created["assessment_id"])
    assert first.status_code == 200, first.text
    started = first.json()
    assert started["status"] == "active"
    assert started["started_at"] is not None
    assert started["deadline_at"] is None  # capability 默认不限时

    second = _start(client, env.user, created["assessment_id"])
    assert second.status_code == 200, second.text
    assert second.json()["started_at"] == started["started_at"]


def test_mock_exam_start_sets_deadline(client: TestClient, env: Env) -> None:
    created = _create_ok(client, env.user, kind="mock_exam", subject="math")
    started = _start(client, env.user, created["assessment_id"])

    assert started.status_code == 200, started.text
    body = started.json()
    assert body["status"] == "active"
    assert body["deadline_at"] is not None
    # 截止时间 = 开始时间 + 90 分钟（ISO 字符串可直接比较先后）。
    assert body["deadline_at"] > body["started_at"]


def test_start_after_submit_is_409(client: TestClient, env: Env) -> None:
    created = _create_ok(
        client, env.user, kind="capability", knowledge_point_ids=[str(env.kp_obj)]
    )
    assert _start(client, env.user, created["assessment_id"]).status_code == 200
    submitted = _submit(client, env.user, created["assessment_id"])
    assert submitted.status_code == 200, submitted.text

    again = _start(client, env.user, created["assessment_id"])
    assert again.status_code == 409, again.text
    assert _error_code(again) == "assessment_already_submitted"


# ------------------------------------------------------------------ 作答（POST）
def test_answer_requires_started_assessment(client: TestClient, env: Env) -> None:
    created = _create_ok(
        client, env.user, kind="capability", knowledge_point_ids=[str(env.kp_obj)]
    )
    response = _answer(
        client,
        env.user,
        created["assessment_id"],
        created["items"][0]["question_id"],
        "A",
    )

    assert response.status_code == 409, response.text
    assert _error_code(response) == "assessment_not_started"


def test_answer_records_answer_and_duration(client: TestClient, env: Env) -> None:
    created = _create_ok(
        client, env.user, kind="capability", knowledge_point_ids=[str(env.kp_obj)]
    )
    assert _start(client, env.user, created["assessment_id"]).status_code == 200
    item = created["items"][0]

    response = _answer(
        client,
        env.user,
        created["assessment_id"],
        item["question_id"],
        "A",
        duration_ms=2345,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    answered = next(
        row for row in body["items"] if row["question_id"] == item["question_id"]
    )
    assert answered["answer"] == "A"
    assert answered["duration_ms"] == 2345
    assert answered["answered"] is True
    assert body["answered_count"] == 1
    # 判分推迟到交卷：作答阶段不回传正确性，避免泄题。
    assert answered["is_correct"] is None


def test_answer_unknown_question_is_404(client: TestClient, env: Env) -> None:
    created = _create_ok(
        client, env.user, kind="capability", knowledge_point_ids=[str(env.kp_obj)]
    )
    assert _start(client, env.user, created["assessment_id"]).status_code == 200

    response = _answer(
        client, env.user, created["assessment_id"], str(uuid4()), "A"
    )
    assert response.status_code == 404, response.text
    assert _error_code(response) == "assessment_item_not_found"


def test_answer_after_deadline_is_409(client: TestClient, app, env: Env) -> None:
    created = _create_ok(client, env.user, kind="mock_exam", subject="math")
    assert _start(client, env.user, created["assessment_id"]).status_code == 200
    _expire(app, created["assessment_id"])

    response = _answer(
        client,
        env.user,
        created["assessment_id"],
        created["items"][0]["question_id"],
        "A",
    )
    assert response.status_code == 409, response.text
    assert _error_code(response) == "assessment_time_limit_exceeded"


# ------------------------------------------------------------------ 交卷（POST）
def test_submit_auto_grades_objective_items(
    client: TestClient, env: Env
) -> None:
    created = _create_ok(
        client, env.user, kind="capability", knowledge_point_ids=[str(env.kp_obj)]
    )
    assert _start(client, env.user, created["assessment_id"]).status_code == 200
    _answer_all(client, env.user, created, env.specs, correct=True)

    response = _submit(client, env.user, created["assessment_id"])
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["status"] == "graded"
    assert body["graded_at"] is not None
    assert body["submitted_at"] is not None
    assert body["score"] == pytest.approx(10.0)
    assert all(item["is_correct"] is True for item in body["items"])
    assert all(item["score"] == pytest.approx(1.0) for item in body["items"])
    report = body["report"]
    assert report["provisional"] is True
    assert report["graded_count"] == 10
    assert report["pending_review_count"] == 0
    assert report["unanswered_count"] == 0
    assert report["accuracy"] == pytest.approx(1.0)


def test_submit_marks_subjective_items_pending_review(
    client: TestClient, env: Env
) -> None:
    created = _create_ok(
        client, env.user, kind="capability", knowledge_point_ids=[str(env.kp_mix)]
    )
    assert _start(client, env.user, created["assessment_id"]).status_code == 200
    _answer_all(client, env.user, created, env.specs, correct=True)

    response = _submit(client, env.user, created["assessment_id"])
    assert response.status_code == 200, response.text
    body = response.json()

    # 仍有主观题待复核：status=submitted，graded_at 留空。
    assert body["status"] == "submitted"
    assert body["graded_at"] is None
    report = body["report"]
    assert report["pending_review_count"] == 4
    assert report["graded_count"] == 6
    assert report["status"] == "submitted"

    subjective = [
        item
        for item in body["items"]
        if env.specs[UUID(item["question_id"])]["type"] not in OBJECTIVE_TYPES
    ]
    assert len(subjective) == 4
    assert all(item["is_correct"] is None for item in subjective)
    objective = [
        item
        for item in body["items"]
        if env.specs[UUID(item["question_id"])]["type"] in OBJECTIVE_TYPES
    ]
    assert all(item["is_correct"] is True for item in objective)


def test_submit_is_idempotent(client: TestClient, app, env: Env) -> None:
    created = _create_ok(
        client, env.user, kind="capability", knowledge_point_ids=[str(env.kp_obj)]
    )
    assert _start(client, env.user, created["assessment_id"]).status_code == 200
    _answer_all(client, env.user, created, env.specs, correct=True)

    first = _submit(client, env.user, created["assessment_id"])
    assert first.status_code == 200, first.text
    evidence_after_first = _fetch_evidence(app, env.user_id)
    results_after_first = _fetch_capability_results(app, env.user_id)

    second = _submit(client, env.user, created["assessment_id"])
    assert second.status_code == 200, second.text

    first_body, second_body = first.json(), second.json()
    assert second_body["assessment_id"] == first_body["assessment_id"]
    assert second_body["score"] == first_body["score"]
    assert second_body["status"] == first_body["status"]
    assert second_body["report"]["generated_at"] == first_body["report"]["generated_at"]
    # 幂等：不重复写证据、不重复写能力结果。
    assert len(_fetch_evidence(app, env.user_id)) == len(evidence_after_first)
    assert len(_fetch_capability_results(app, env.user_id)) == len(
        results_after_first
    )


def test_submit_before_start_is_409(client: TestClient, env: Env) -> None:
    created = _create_ok(
        client, env.user, kind="capability", knowledge_point_ids=[str(env.kp_obj)]
    )
    response = _submit(client, env.user, created["assessment_id"])

    assert response.status_code == 409, response.text
    assert _error_code(response) == "assessment_not_started"


def test_submit_after_deadline_is_409_unless_forced(
    client: TestClient, app, env: Env
) -> None:
    created = _create_ok(client, env.user, kind="mock_exam", subject="math")
    assert _start(client, env.user, created["assessment_id"]).status_code == 200
    _expire(app, created["assessment_id"])

    denied = _submit(client, env.user, created["assessment_id"])
    assert denied.status_code == 409, denied.text
    assert _error_code(denied) == "assessment_time_limit_exceeded"

    forced = _submit(client, env.user, created["assessment_id"], force="true")
    assert forced.status_code == 200, forced.text
    body = forced.json()
    assert body["status"] == "graded"
    assert body["report"]["expired"] is True


# ------------------------------------------------------------------ 报告（GET）
def test_report_before_submit_is_409(client: TestClient, env: Env) -> None:
    created = _create_ok(
        client, env.user, kind="capability", knowledge_point_ids=[str(env.kp_obj)]
    )
    response = client.get(
        f"{BASE}/{created['assessment_id']}/report", headers=env.user
    )

    assert response.status_code == 409, response.text
    assert _error_code(response) == "assessment_report_not_ready"


def test_report_has_radar_weak_points_and_provisional(
    client: TestClient, env: Env
) -> None:
    created = _create_ok(
        client, env.user, kind="capability", knowledge_point_ids=[str(env.kp_mix)]
    )
    assert _start(client, env.user, created["assessment_id"]).status_code == 200
    _answer_all(client, env.user, created, env.specs, correct=False)
    assert _submit(client, env.user, created["assessment_id"]).status_code == 200

    report = _report(client, env.user, created["assessment_id"])

    assert report["provisional"] is True
    assert report["status"] == "submitted"
    assert report["total_score"] == pytest.approx(0.0)
    assert report["max_score"] == pytest.approx(10.0)
    assert report["accuracy"] == pytest.approx(0.0)
    assert report["graded_count"] == 6
    assert report["pending_review_count"] == 4

    assert len(report["capability_radar"]) == 1
    radar = report["capability_radar"][0]
    assert radar["capability_id"] == str(env.kp_mix)
    assert radar["score"] == pytest.approx(0.0)
    assert radar["level"] == "unmastered"
    assert radar["uncertainty"] > 0.0

    assert len(report["knowledge_changes"]) == 1
    change = report["knowledge_changes"][0]
    assert change["knowledge_point_id"] == str(env.kp_mix)
    assert change["before_score"] is None  # 首次测量没有基线
    assert change["delta"] is None
    assert change["correct"] == 0
    assert change["total"] == 6

    assert len(report["weak_points"]) == 1
    assert report["weak_points"][0]["capability_id"] == str(env.kp_mix)


# ------------------------------------------------- 证据 / 能力结果落库（账号级）
def test_capability_writes_e1_evidence_through_kernel_store(
    client: TestClient, app, env: Env
) -> None:
    created = _create_ok(
        client, env.user, kind="capability", knowledge_point_ids=[str(env.kp_obj)]
    )
    assert _start(client, env.user, created["assessment_id"]).status_code == 200
    _answer_all(client, env.user, created, env.specs, correct=True)
    assert _submit(client, env.user, created["assessment_id"]).status_code == 200

    evidence = _fetch_evidence(app, env.user_id)
    assert len(evidence) == 10
    assert {row["evidence_type"] for row in evidence} == {"E1"}
    assert all(row["is_correct"] is True for row in evidence)
    assert all(
        row["step_records"].get("source") == "assessment" for row in evidence
    )
    assert {
        row["step_records"].get("assessment_id") for row in evidence
    } == {created["assessment_id"]}


def test_mock_exam_writes_e4_evidence(
    client: TestClient, app, env: Env
) -> None:
    created = _create_ok(client, env.user, kind="mock_exam", subject="math")
    assert _start(client, env.user, created["assessment_id"]).status_code == 200

    objective_items = [
        item
        for item in created["items"]
        if env.specs[UUID(item["question_id"])]["type"] in OBJECTIVE_TYPES
    ][:2]
    assert len(objective_items) == 2
    for item in objective_items:
        spec = env.specs[UUID(item["question_id"])]
        response = _answer(
            client,
            env.user,
            created["assessment_id"],
            item["question_id"],
            spec["value"],
        )
        assert response.status_code == 200, response.text

    submitted = _submit(client, env.user, created["assessment_id"])
    assert submitted.status_code == 200, submitted.text
    body = submitted.json()
    assert body["status"] == "graded"  # 未作答的题不阻断判分
    assert body["report"]["unanswered_count"] == 18

    evidence = _fetch_evidence(app, env.user_id)
    assert len(evidence) == 2
    assert {row["evidence_type"] for row in evidence} == {"E4"}
    assert all(row["is_correct"] is True for row in evidence)


def test_capability_results_are_persisted_account_level(
    client: TestClient, app, env: Env
) -> None:
    created = _create_ok(
        client, env.user, kind="capability", knowledge_point_ids=[str(env.kp_obj)]
    )
    assert _start(client, env.user, created["assessment_id"]).status_code == 200
    _answer_all(client, env.user, created, env.specs, correct=True)
    assert _submit(client, env.user, created["assessment_id"]).status_code == 200

    results = _fetch_capability_results(app, env.user_id)
    assert len(results) == 1
    row = results[0]
    assert row["capability_id"] == env.kp_obj
    assert row["score"] == pytest.approx(1.0)
    assert row["level"] == "proficient"
    assert row["uncertainty"] > 0.0
    assert row["source_assessment_id"] == UUID(created["assessment_id"])


def test_knowledge_change_delta_uses_previous_capability_result(
    client: TestClient, env: Env
) -> None:
    first = _create_ok(
        client, env.user, kind="capability", knowledge_point_ids=[str(env.kp_obj)]
    )
    assert _start(client, env.user, first["assessment_id"]).status_code == 200
    _answer_all(client, env.user, first, env.specs, correct=True)
    assert _submit(client, env.user, first["assessment_id"]).status_code == 200

    second = _create_ok(
        client, env.user, kind="capability", knowledge_point_ids=[str(env.kp_obj)]
    )
    assert _start(client, env.user, second["assessment_id"]).status_code == 200
    _answer_all(client, env.user, second, env.specs, correct=False)
    assert _submit(client, env.user, second["assessment_id"]).status_code == 200

    report = _report(client, env.user, second["assessment_id"])
    change = report["knowledge_changes"][0]
    assert change["capability_id"] == str(env.kp_obj)
    assert change["before_score"] == pytest.approx(1.0)
    assert change["after_score"] == pytest.approx(0.0)
    assert change["delta"] == pytest.approx(-1.0)
    assert len(report["weak_points"]) == 1


# ------------------------------------------------------ 列表 / 归属（读接口）
def test_list_is_scoped_to_own_assessments(
    client: TestClient, env: Env
) -> None:
    _create_ok(
        client, env.user, kind="capability", knowledge_point_ids=[str(env.kp_obj)]
    )

    mine = client.get(f"{BASE}/", headers=env.user)
    assert mine.status_code == 200, mine.text
    body = mine.json()
    assert body["total"] == 1
    assert body["items"][0]["user_id"] == str(env.user_id)
    assert body["items"][0]["question_count"] == 10

    theirs = client.get(f"{BASE}/", headers=env.other)
    assert theirs.status_code == 200, theirs.text
    assert theirs.json()["total"] == 0


def test_assessment_of_other_user_is_403(
    client: TestClient, env: Env
) -> None:
    created = _create_ok(
        client, env.user, kind="capability", knowledge_point_ids=[str(env.kp_obj)]
    )
    path = f"{BASE}/{created['assessment_id']}"

    fetched = client.get(path, headers=env.other)
    assert fetched.status_code == 403, fetched.text
    assert _error_code(fetched) == "assessment_forbidden"

    started = client.post(f"{path}/start", headers=env.other)
    assert started.status_code == 403, started.text

    submitted = client.post(f"{path}/submit", headers=env.other)
    assert submitted.status_code == 403, submitted.text


def test_assessment_in_other_space_is_403(
    client: TestClient, env: Env
) -> None:
    created = _create_ok(
        client,
        env.other_space_user,
        kind="capability",
        knowledge_point_ids=[str(env.kp_obj)],
    )
    # space A 的用户拿着 space A 的上下文访问 space B 的测评。
    response = client.get(
        f"{BASE}/{created['assessment_id']}", headers=env.user
    )

    assert response.status_code == 403, response.text
    assert _error_code(response) == "assessment_space_mismatch"


def test_assessment_without_space_is_401(
    client: TestClient, env: Env
) -> None:
    response = client.post(
        f"{BASE}/",
        headers={"X-User-Id": str(env.user_id)},
        json={"kind": "capability"},
    )
    assert response.status_code == 401, response.text
    assert _error_code(response) == "space_required"


# --------------------------------------------------------------- 判分纯函数
def test_select_questions_round_robins_across_knowledge_points() -> None:
    from app.modules.assessment.service import select_questions
    from app.modules.questions.contracts import QuestionInfo

    kp1, kp2, kp3 = uuid4(), uuid4(), uuid4()

    def info(kp: UUID) -> QuestionInfo:
        return QuestionInfo(
            question_id=uuid4(),
            version=1,
            stage_tag="s",
            scope="space",
            space_id=None,
            owner_user_id=None,
            quality_grade="A",
            question_type="choice",
            difficulty=None,
            knowledge_point_ids=(kp,),
            stem="x",
            answer={"value": "A"},
            solution_steps=[],
        )

    candidates = [info(kp) for kp in (kp1, kp2, kp3, kp1, kp2, kp3)]
    selected = select_questions(candidates, count=6, group_ids=(kp3, kp1, kp2))

    assert len(selected) == 6
    # 轮转：前三个位次必须覆盖全部三个维度（否则雷达图会出现空洞）。
    assert {
        selected[0].knowledge_point_ids[0],
        selected[1].knowledge_point_ids[0],
        selected[2].knowledge_point_ids[0],
    } == {kp1, kp2, kp3}
    # 同一道题不会因属于多个桶而重复入选。
    assert len({item.question_id for item in selected}) == 6


def test_answer_normalisation_rules() -> None:
    from app.modules.assessment.service import (
        answers_equal,
        capability_level,
        grade_answer,
    )

    # 数字 / 字符串同一口径（1 == "1.0"）。
    assert answers_equal(1, "1.0") is True
    # NFKC + casefold：全角字母与大小写归一。
    assert answers_equal("Ａ", "a") is True
    # 空答案一律判错。
    assert answers_equal("A", "  ") is False
    # 多选按集合比较（顺序无关）。
    assert answers_equal(["A", "B"], ["b", "a"]) is True
    # 主观题不自动判分。
    assert grade_answer("subjective", {"rubric": "x"}, "自由作答") is None
    assert grade_answer("proof", {"value": 1}, "1") is None
    # 客观题：填空字符串比对 + 单选选项比对。
    assert grade_answer("fill_blank", {"value": 42}, "42") is True
    assert grade_answer("choice", {"value": "A"}, "a") is True
    assert grade_answer("choice", {"value": "A"}, "B") is False
    # 能力分档（V1 固定阈值，provisional）。
    assert capability_level(0.0) == "unmastered"
    assert capability_level(0.5) == "preliminary"
    assert capability_level(0.7) == "basic"
    assert capability_level(1.0) == "proficient"


# --------------------------------- 正式测评质量门槛（项目书 3.2 / 16：仅 A/B 题）
def test_formal_assessment_excludes_grade_c(
    client: TestClient, env: Env
) -> None:
    """capability 硬过滤 C 级题：A/B 各 5 题恰好选满，一道 C 都不许进。"""

    body = _create_ok(
        client, env.user, kind="capability", knowledge_point_ids=[str(env.kp_grades)]
    )
    question_ids = body["config"]["question_ids"]
    grade_a = {str(item) for item in env.grade_mix_ids["A"]}
    grade_b = {str(item) for item in env.grade_mix_ids["B"]}
    grade_c = {str(item) for item in env.grade_mix_ids["C"]}

    assert len(question_ids) == 10
    assert set(question_ids) == grade_a | grade_b
    assert not set(question_ids) & grade_c
    # 「A 级优先」排序仍然成立（这是排序，不是资格）：前 5 位全是 A 级。
    assert set(question_ids[:5]) == grade_a
    assert set(question_ids[5:]) == grade_b

    selection = body["config"]["selection"]
    assert selection["eligible_grades"] == ["A", "B"]
    assert selection["candidate_pool"] == 15  # 过滤前：5 A + 5 B + 5 C
    assert selection["eligible_pool"] == 10  # 过滤后：只有 A/B


def test_all_grade_c_pool_is_422_no_eligible_questions(
    client: TestClient, env: Env
) -> None:
    """候选全是 C 级：显式 422，绝不用低质量题凑数（不静默降级）。"""

    response = _create(
        client, env.user, kind="capability", knowledge_point_ids=[str(env.kp_all_c)]
    )

    assert response.status_code == 422, response.text
    assert _error_code(response) == "no_eligible_questions"
    details = response.json()["error"]["details"]
    assert details["reason"] == "quality_grade"
    assert details["required_grades"] == ["A", "B"]
    assert details["candidate_pool"] == 5
    assert details["candidate_pool"] == len(env.all_c_ids)


def test_insufficient_eligible_questions_is_422(
    client: TestClient, env: Env
) -> None:
    """A/B 过滤后不足额：仍走 insufficient_questions，并暴露过滤前后池大小。"""

    response = _create(
        client,
        env.user,
        kind="capability",
        knowledge_point_ids=[str(env.kp_thin_allowed)],
    )

    assert response.status_code == 422, response.text
    assert _error_code(response) == "insufficient_questions"
    details = response.json()["error"]["details"]
    assert details["required"] == 10
    assert details["available"] == 4  # 3 A + 1 B
    assert details["eligible_pool"] == 4
    assert details["candidate_pool"] == 10  # 另含 6 道 C 级
    assert details["required_grades"] == ["A", "B"]


def test_mock_exam_excludes_grade_c(client: TestClient, env: Env) -> None:
    """mock_exam 同样只从 A/B 里选：24 道合格题里选 20，5 道 C 级全部落选。"""

    body = _create_ok(
        client,
        env.user,
        kind="mock_exam",
        knowledge_point_ids=[str(env.kp_mock)],
    )
    question_ids = body["config"]["question_ids"]
    allowed = {
        str(item)
        for item in env.mock_grade_ids["A"] + env.mock_grade_ids["B"]
    }
    forbidden = {str(item) for item in env.mock_grade_ids["C"]}

    assert len(question_ids) == 20
    assert set(question_ids) <= allowed
    assert not set(question_ids) & forbidden

    selection = body["config"]["selection"]
    assert selection["candidate_pool"] == 29  # 12 A + 12 B + 5 C
    assert selection["eligible_pool"] == 24


def test_eligible_grade_normalises_case_and_treats_none_as_c() -> None:
    """大小写/空白归一；``None`` 与未知等级按 C 处理（排除）。"""

    from app.modules.assessment.service import (
        eligible_candidates,
        is_eligible_grade,
    )
    from app.modules.questions.contracts import QuestionInfo

    def info(grade: object) -> QuestionInfo:
        return QuestionInfo(
            question_id=uuid4(),
            version=1,
            stage_tag="s",
            scope="space",
            space_id=None,
            owner_user_id=None,
            quality_grade=grade,  # type: ignore[arg-type]
            question_type="choice",
            difficulty=None,
            knowledge_point_ids=(),
            stem="x",
            answer={"value": "A"},
            solution_steps=[],
        )

    assert is_eligible_grade("A") is True
    assert is_eligible_grade("b") is True
    assert is_eligible_grade("  B  ") is True
    assert is_eligible_grade("C") is False
    assert is_eligible_grade("c") is False
    assert is_eligible_grade("") is False
    assert is_eligible_grade(None) is False
    assert is_eligible_grade("D") is False

    candidates = [info(grade) for grade in ("A", "c", None, " b ", "D")]
    kept = eligible_candidates(candidates)
    assert [item.quality_grade for item in kept] == ["A", " b "]