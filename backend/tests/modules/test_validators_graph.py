"""P1-10 题型验证器 + P1-8 UQFP/知识库↔图谱 + P1-7 图库浏览维护。

覆盖四个层次：

* **纯逻辑**：``questions/validators.py`` 的表达式等价、选项歧义、多选多解、
  文本归一化、主观题人工路由与注册表；
* **导入集成**：``POST /questions/import`` 自动跑验证器并把结论写进
  ``quality_evidence``（规则通过 → B，未通过 → 封 C）；
* **UQFP**：``PATCH /questions/{id}/profile`` 更新 knowledge_links /
  prereq_codes / difficulty_source / validated_by，链接写入幂等且知识点必须存在；
* **P1-7 图库**：``/knowledge/graph/tree``、``/graph/search``、边权重更新、删除
  别名与 admin/teacher 写权限；``/graph/link-chunk`` 的幂等与跨 space 拒绝。

身份约定与 ``test_questions.py`` 一致：业务路由要 ``X-Space-Id``；questions 的
教师校验（``can_curate_questions``）以 identity 成员角色为准，knowledge 的写权限
以 ``X-Role`` 为准（模块既有实现）。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.modules.questions.models import QuestionProfile
from app.modules.questions.validators import (
    ExpressionError,
    equivalent_expressions,
    evaluate_expression,
    registered_validators,
    validate_question,
)

QUESTIONS = "/api/v1/questions"
KNOWLEDGE = "/api/v1/knowledge"

DEFAULT_QUESTION: dict[str, Any] = {
    "question_type": "choice",
    "stem": "默认题干",
    "answer": {"value": "A"},
}


# --------------------------------------------------------------------- helpers
def _run(coro):  # noqa: ANN001 - sync wrapper for async helpers
    return asyncio.run(coro)


def _headers(
    user_id: UUID,
    space_id: UUID,
    role: str = "student",
) -> dict[str, str]:
    return {
        "X-User-Id": str(user_id),
        "X-Space-Id": str(space_id),
        "X-Role": role,
    }


@dataclass(slots=True)
class GraphEnv:
    """Seeded users/spaces plus the header bundles each test needs."""

    user_id: UUID
    other_id: UUID
    admin_id: UUID
    space_id: UUID
    other_space_id: UUID
    stage: str
    other_stage: str
    owner: dict[str, str]  # space owner (questions curator)
    student: dict[str, str]  # same space, plain student (no curator)
    teacher: dict[str, str]  # role header teacher (knowledge writes)
    admin: dict[str, str]  # platform admin
    other_space: dict[str, str]


@pytest.fixture
def env(app) -> GraphEnv:  # noqa: ANN001 - FastAPI fixture
    from datetime import UTC, datetime

    from app.modules.identity.models import Space, SpaceMembership, User

    profiles = app.state.config.get(None, "stage_profiles")
    stage_tags = list(profiles) or ["middle"]
    stage = stage_tags[0]
    other_stage = stage_tags[1] if len(stage_tags) > 1 else stage_tags[0]

    user_id, other_id, admin_id = uuid4(), uuid4(), uuid4()
    space_id, other_space_id = uuid4(), uuid4()
    joined = datetime.now(UTC)

    async def _seed() -> None:
        async with app.state.db.session() as session:
            session.add_all(
                [
                    User(
                        id=user_id,
                        email=f"{user_id}@validators.test",
                        password_hash="x",
                        is_active=True,
                    ),
                    User(
                        id=other_id,
                        email=f"{other_id}@validators.test",
                        password_hash="x",
                        is_active=True,
                    ),
                    User(
                        id=admin_id,
                        email=f"{admin_id}@validators.test",
                        password_hash="x",
                        is_active=True,
                        platform_role="admin",
                    ),
                    Space(
                        id=space_id,
                        name="验证空间",
                        stage_tag=stage,
                        kind="individual",
                        owner_user_id=user_id,
                        status="active",
                    ),
                    Space(
                        id=other_space_id,
                        name="另一空间",
                        stage_tag=other_stage,
                        kind="individual",
                        owner_user_id=other_id,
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
                        space_id=space_id,
                        user_id=admin_id,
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
                ]
            )

    _run(_seed())
    return GraphEnv(
        user_id=user_id,
        other_id=other_id,
        admin_id=admin_id,
        space_id=space_id,
        other_space_id=other_space_id,
        stage=stage,
        other_stage=other_stage,
        owner=_headers(user_id, space_id, role="owner"),
        student=_headers(other_id, space_id, role="student"),
        teacher=_headers(user_id, space_id, role="teacher"),
        admin=_headers(admin_id, space_id, role="admin"),
        other_space=_headers(other_id, other_space_id, role="teacher"),
    )


def _create_question(
    client: TestClient,
    headers: dict[str, str],
    **overrides: Any,
) -> dict[str, Any]:
    payload = {**DEFAULT_QUESTION, **overrides}
    response = client.post(f"{QUESTIONS}/", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _create_node(
    client: TestClient,
    headers: dict[str, str],
    *,
    code: str,
    name: str | None = None,
    stage_tag: str,
    subject: str = "math",
    parent_id: str | None = None,
    ordinal: int = 0,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "stage_tag": stage_tag,
        "subject": subject,
        "code": code,
        "name": name or code,
        "ordinal": ordinal,
    }
    if parent_id is not None:
        payload["parent_id"] = parent_id
    response = client.post(f"{KNOWLEDGE}/nodes", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _profile_row(app, question_id: str) -> QuestionProfile | None:  # noqa: ANN001
    async def _do() -> QuestionProfile | None:
        async with app.state.db.session() as session:
            return (
                await session.execute(
                    select(QuestionProfile).where(
                        QuestionProfile.question_id == UUID(question_id)
                    )
                )
            ).scalar_one_or_none()

    return _run(_do())


def _seed_chunk(app, *, space_id: UUID) -> UUID:  # noqa: ANN001
    """Insert one retrieval chunk owned by ``space_id`` (ingestion table)."""

    from app.modules.ingestion.models import KnowledgeChunk

    chunk_id = uuid4()

    async def _do() -> None:
        async with app.state.db.session() as session:
            session.add(
                KnowledgeChunk(
                    id=chunk_id,
                    space_id=space_id,
                    source_id=uuid4(),
                    parse_generation=1,
                    index_version=1,
                    chunk_type="text",
                    content="分数运算：1/2 + 1/2 = 1",
                    content_hash=uuid4().hex,
                )
            )

    _run(_do())
    return chunk_id


# ------------------------------------------------------------- validators
def test_math_expression_uses_numeric_equivalence() -> None:
    assert equivalent_expressions("1/2", "0.5")
    assert equivalent_expressions("2*(3+4)", "14")
    assert equivalent_expressions("2^10", "1024")
    assert equivalent_expressions(" -1 + 1 ", "0")
    assert not equivalent_expressions("1/2", "0.6")
    assert evaluate_expression("2*(3+4)") == 14


def test_math_expression_rejects_unsafe_syntax() -> None:
    for payload in (
        "__import__('os').system('echo hi')",
        "open('/etc/passwd')",
        "2 +",
        "x + 1",
        "2 ** 1000",
    ):
        with pytest.raises(ExpressionError):
            evaluate_expression(payload)


def test_math_validator_equivalence_and_grade_cap() -> None:
    passed = validate_question(
        {
            "question_type": "simple_calc",
            "answer": {"value": "1/2", "expected": "0.5"},
        }
    )
    assert passed.passed is True
    assert passed.validator == "math_expression"
    assert passed.evidence_grade_cap == "B"
    assert passed.details["equivalent"] is True

    failed = validate_question(
        {
            "question_type": "simple_calc",
            "answer": {"value": "1/2", "expected": "0.6"},
        }
    )
    assert failed.passed is False
    assert failed.evidence_grade_cap == "C"

    missing = validate_question(
        {"question_type": "complex_calc", "answer": {"value": "1/2"}}
    )
    assert missing.passed is False
    assert missing.details["reason"] == "missing_reference"


def test_choice_validator_detects_option_ambiguity() -> None:
    numeric = validate_question(
        {
            "question_type": "choice",
            "options": ["0.5", "1/2", "3"],
            "answer": {"value": "A"},
        }
    )
    assert numeric.passed is False
    assert numeric.details["reason"] == "ambiguous_options"
    assert numeric.details["detail"] == "two_options_are_numerically_equivalent"

    duplicated = validate_question(
        {
            "question_type": "choice",
            "options": [
                {"label": "A", "text": "同义选项"},
                {"label": "B", "text": " 同义选项 "},
            ],
            "answer": {"value": "A"},
        }
    )
    assert duplicated.passed is False
    assert duplicated.details["detail"] == "two_options_share_the_same_text"

    outside = validate_question(
        {"question_type": "choice", "options": ["1", "2"], "answer": {"value": "D"}}
    )
    assert outside.passed is False
    assert outside.details["reason"] == "answer_not_in_options"


def test_choice_single_rejects_multiple_answers() -> None:
    result = validate_question(
        {
            "question_type": "choice",
            "options": ["1", "2", "3"],
            "answer": {"values": ["A", "B"]},
        },
        validator="choice_single",
    )
    assert result.passed is False
    assert result.details["reason"] == "multiple_answers"


def test_choice_multiple_accepts_several_answers() -> None:
    result = validate_question(
        {
            "question_type": "choice",
            "options": ["1", "2", "3"],
            "answer": {"values": ["A", "C"]},
        }
    )
    assert result.passed is True
    assert result.validator == "choice_multiple"
    assert result.details["resolved_labels"] == ["A", "C"]

    duplicated = validate_question(
        {
            "question_type": "choice",
            "options": ["1", "2", "3"],
            "answer": {"values": ["A", "a", "C"]},
        },
        validator="choice_multiple",
    )
    assert duplicated.passed is False
    assert duplicated.details["reason"] == "duplicate_answers"


def test_text_normalized_folds_case_whitespace_and_width() -> None:
    payload = {"question_type": "fill", "answer": {"value": " ＡＢＣ ", "expected": "abc"}}
    normalized = validate_question(payload)
    assert normalized.passed is True
    assert normalized.validator == "text_normalized"

    exact = validate_question(payload, validator="text_exact")
    assert exact.passed is False

    spaced = validate_question(
        {
            "question_type": "fill",
            "answer": {"value": " hello   world ", "expected": "HELLO WORLD"},
        }
    )
    assert spaced.passed is True


def test_rubric_manual_routes_subjective_questions_to_human() -> None:
    result = validate_question(
        {
            "question_type": "essay",
            "answer": {"value": "我的论述"},
            "rubric": "要点一；要点二",
        }
    )
    assert result.validator == "rubric_manual"
    assert result.passed is False
    assert result.details["requires_human"] is True
    assert result.evidence_grade_cap == "C"


def test_registry_covers_the_v1_validator_set() -> None:
    assert set(registered_validators()) == {
        "math_expression",
        "choice_single",
        "choice_multiple",
        "text_exact",
        "text_normalized",
        "rubric_manual",
    }


# ------------------------------------------------------- validate endpoint
def test_validate_endpoint_returns_verdict_and_enforces_curator(
    client: TestClient,
    env: GraphEnv,
) -> None:
    created = _create_question(
        client,
        env.owner,
        question_type="simple_calc",
        scope="space",
        stage_tag=env.stage,
        answer={"value": "1/2", "expected": "0.5"},
    )
    question_id = created["question_id"]

    response = client.post(
        f"{QUESTIONS}/{question_id}/validate", headers=env.owner, json={}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"passed", "validator", "details", "evidence_grade_cap"}
    assert body["passed"] is True
    assert body["validator"] == "math_expression"
    assert body["evidence_grade_cap"] == "B"

    # 不带请求体也能跑（验证器按题型自动选择）。
    no_body = client.post(
        f"{QUESTIONS}/{question_id}/validate", headers=env.owner
    )
    assert no_body.status_code == 200, no_body.text
    assert no_body.json()["validator"] == "math_expression"

    # 平台管理员可强制指定验证器；主观题 → 人工。
    forced = client.post(
        f"{QUESTIONS}/{question_id}/validate",
        headers=env.admin,
        json={"validator": "rubric_manual"},
    )
    assert forced.status_code == 200, forced.text
    assert forced.json()["validator"] == "rubric_manual"
    assert forced.json()["passed"] is False
    assert forced.json()["details"]["requires_human"] is True

    # 同 space 普通学生不是 curator。
    denied = client.post(
        f"{QUESTIONS}/{question_id}/validate", headers=env.student, json={}
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "validation_requires_curator"

    unknown = client.post(
        f"{QUESTIONS}/{question_id}/validate",
        headers=env.owner,
        json={"validator": "no_such_validator"},
    )
    assert unknown.status_code == 422
    assert unknown.json()["error"]["code"] == "unknown_validator"


# ----------------------------------------------------------- import + grade
def test_import_runs_validator_and_writes_quality_evidence(
    client: TestClient,
    env: GraphEnv,
) -> None:
    response = client.post(
        f"{QUESTIONS}/import",
        headers=env.owner,
        json={
            "idempotency_key": "validator-batch",
            "items": [
                {
                    "question_type": "simple_calc",
                    "stem": "1/2 等于多少？",
                    "answer": {"value": "1/2", "expected": "0.5"},
                },
                {
                    "question_type": "simple_calc",
                    "stem": "1/2 等于多少？（错误答案）",
                    "answer": {"value": "1/2", "expected": "0.6"},
                },
                {
                    "question_type": "essay",
                    "stem": "论述题",
                    "answer": {"value": "要点", "rubric": "要点一"},
                },
            ],
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["created"] == 3
    ids = [item["question_id"] for item in response.json()["items"]]
    rows = [
        client.get(f"{QUESTIONS}/{question_id}", headers=env.owner).json()
        for question_id in ids
    ]
    passing, failing, subjective = rows

    # 规则校验通过 = 独立证据 → B，且结论落在 source_ref.quality_evidence。
    assert passing["quality_grade"] == "B"
    evidence = passing["source_ref"]["quality_evidence"]
    assert evidence["validator"] == "math_expression"
    assert evidence["passed"] is True
    assert evidence["evidence_grade_cap"] == "B"

    # 规则校验未通过 → 封 C（即使调用方自报 rule_validated）。
    assert failing["quality_grade"] == "C"
    assert failing["source_ref"]["quality_evidence"]["passed"] is False
    assert failing["source_ref"]["quality_evidence"]["evidence_grade_cap"] == "C"

    # 主观题 → 人工，仍为 C。
    assert subjective["quality_grade"] == "C"
    assert (
        subjective["source_ref"]["quality_evidence"]["validator"]
        == "rubric_manual"
    )

    overridden = client.post(
        f"{QUESTIONS}/import",
        headers=env.owner,
        json={
            "items": [
                {
                    "question_type": "simple_calc",
                    "stem": "自报通过但实际不等价",
                    "answer": {"value": "1/2", "expected": "0.6"},
                    "quality_evidence": {"rule_validated": True},
                }
            ]
        },
    )
    assert overridden.status_code == 200, overridden.text
    overridden_id = overridden.json()["items"][0]["question_id"]
    assert (
        client.get(f"{QUESTIONS}/{overridden_id}", headers=env.owner).json()[
            "quality_grade"
        ]
        == "C"
    )


# ---------------------------------------------------------------- UQFP profile
def test_profile_patch_updates_uqfp_fields(
    client: TestClient,
    app,  # noqa: ANN001 - app fixture
    env: GraphEnv,
) -> None:
    node = _create_node(
        client, env.teacher, code="uqfp.node", name="分数", stage_tag=env.stage
    )
    created = _create_question(client, env.owner)
    question_id = created["question_id"]

    response = client.patch(
        f"{QUESTIONS}/{question_id}/profile",
        headers=env.owner,
        json={
            "knowledge_links": [node["id"]],
            "prereq_codes": ["kp-1", "kp-1", " kp-2 "],
            "difficulty_source": "preset",
            "validated_by": "math_expression",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["question_id"] == question_id
    assert body["knowledge_links"] == [node["id"]]
    assert body["prereq_codes"] == ["kp-1", "kp-2"]
    assert body["difficulty_source"] == "preset"
    assert body["validated_by"] == "math_expression"
    assert body["profile"]["knowledge"]["knowledge_links"] == [node["id"]]
    assert body["profile"]["knowledge"]["prereq_codes"] == ["kp-1", "kp-2"]
    assert body["profile"]["measurement"]["difficulty_source"] == "preset"

    fetched = client.get(f"{QUESTIONS}/{question_id}/profile", headers=env.owner)
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["prereq_codes"] == ["kp-1", "kp-2"]

    stored = _profile_row(app, question_id)
    assert stored is not None
    assert list(stored.knowledge_links) == [node["id"]]
    assert list(stored.prereq_codes) == ["kp-1", "kp-2"]
    assert stored.difficulty_source == "preset"
    assert stored.validated_by == "math_expression"


def test_profile_patch_permissions_and_validation(
    client: TestClient,
    env: GraphEnv,
) -> None:
    created = _create_question(client, env.owner)
    question_id = created["question_id"]

    denied = client.patch(
        f"{QUESTIONS}/{question_id}/profile",
        headers=env.student,
        json={"validated_by": "someone"},
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "not_question_author"

    unknown_node = client.patch(
        f"{QUESTIONS}/{question_id}/profile",
        headers=env.owner,
        json={"knowledge_links": [str(uuid4())]},
    )
    assert unknown_node.status_code == 422
    assert unknown_node.json()["error"]["code"] == "knowledge_point_not_found"

    empty = client.patch(
        f"{QUESTIONS}/{question_id}/profile", headers=env.owner, json={}
    )
    assert empty.status_code == 422
    assert empty.json()["error"]["code"] == "empty_profile_patch"

    too_long = client.patch(
        f"{QUESTIONS}/{question_id}/profile",
        headers=env.owner,
        json={"difficulty_source": "x" * 40},
    )
    assert too_long.status_code == 422


# ------------------------------------------------------------- graph browsing
def test_graph_tree_nests_at_most_three_levels(
    client: TestClient,
    env: GraphEnv,
) -> None:
    root = _create_node(
        client, env.teacher, code="tree.root", name="根", stage_tag=env.stage, ordinal=10
    )
    child = _create_node(
        client,
        env.teacher,
        code="tree.child",
        name="子",
        stage_tag=env.stage,
        ordinal=20,
        parent_id=root["id"],
    )
    grand = _create_node(
        client,
        env.teacher,
        code="tree.grand",
        name="孙",
        stage_tag=env.stage,
        ordinal=30,
        parent_id=child["id"],
    )
    great = _create_node(
        client,
        env.teacher,
        code="tree.great",
        name="曾孙",
        stage_tag=env.stage,
        ordinal=40,
        parent_id=grand["id"],
    )

    response = client.get(
        f"{KNOWLEDGE}/graph/tree",
        params={"stage_tag": env.stage, "subject": "math"},
        headers=env.teacher,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["max_depth"] == 3
    assert body["total"] == 4
    assert body["returned"] == 3
    assert body["dropped"] == 1
    assert [item["id"] for item in body["roots"]] == [root["id"]]

    root_node = body["roots"][0]
    child_node = root_node["children"][0]
    grand_node = child_node["children"][0]
    assert (root_node["depth"], child_node["depth"], grand_node["depth"]) == (1, 2, 3)
    assert grand_node["id"] == grand["id"]
    assert grand_node["children"] == []
    assert great["id"] not in str(body)

    shallow = client.get(
        f"{KNOWLEDGE}/graph/tree",
        params={"stage_tag": env.stage, "subject": "math", "max_depth": 2},
        headers=env.teacher,
    )
    assert shallow.status_code == 200, shallow.text
    assert shallow.json()["max_depth"] == 2
    assert shallow.json()["dropped"] == 2

    out_of_range = client.get(
        f"{KNOWLEDGE}/graph/tree",
        params={"stage_tag": env.stage, "max_depth": 4},
        headers=env.teacher,
    )
    assert out_of_range.status_code == 422


def test_graph_search_matches_name_code_and_stage(
    client: TestClient,
    env: GraphEnv,
) -> None:
    fraction = _create_node(
        client, env.teacher, code="search.fraction", name="分数运算", stage_tag=env.stage
    )
    decimal = _create_node(
        client, env.teacher, code="search.decimal.node", name="小数", stage_tag=env.stage
    )
    other_stage = _create_node(
        client,
        env.teacher,
        code="search.fraction.high",
        name="分数（高中）",
        stage_tag=env.other_stage,
    )

    by_name = client.get(
        f"{KNOWLEDGE}/graph/search",
        params={"q": "分数", "stage_tag": env.stage},
        headers=env.teacher,
    )
    assert by_name.status_code == 200, by_name.text
    assert [item["id"] for item in by_name.json()["items"]] == [fraction["id"]]
    assert by_name.json()["items"][0]["matched_fields"] == ["name"]

    by_code = client.get(
        f"{KNOWLEDGE}/graph/search",
        params={"q": "decimal"},
        headers=env.teacher,
    )
    assert [item["id"] for item in by_code.json()["items"]] == [decimal["id"]]

    all_stages = client.get(
        f"{KNOWLEDGE}/graph/search",
        params={"q": "分数"},
        headers=env.teacher,
    )
    assert {item["id"] for item in all_stages.json()["items"]} == {
        fraction["id"],
        other_stage["id"],
    }

    assert (
        client.get(
            f"{KNOWLEDGE}/graph/search", params={"q": ""}, headers=env.teacher
        ).status_code
        == 422
    )


def test_graph_search_and_tree_apply_space_overrides(
    client: TestClient,
    app,  # noqa: ANN001 - app fixture
    env: GraphEnv,
) -> None:
    from app.modules.knowledge.models import SpaceGraphOverride

    hidden = _create_node(
        client, env.teacher, code="ov.hidden", name="被裁剪节点", stage_tag=env.stage
    )
    visible = _create_node(
        client, env.teacher, code="ov.visible", name="保留节点", stage_tag=env.stage
    )

    async def _hide() -> None:
        async with app.state.db.session() as session:
            session.add(
                SpaceGraphOverride(
                    space_id=env.space_id,
                    node_id=UUID(hidden["id"]),
                    override_type="remove",
                    payload={},
                )
            )

    _run(_hide())

    search = client.get(
        f"{KNOWLEDGE}/graph/search", params={"q": "ov."}, headers=env.teacher
    )
    assert search.status_code == 200, search.text
    assert [item["id"] for item in search.json()["items"]] == [visible["id"]]

    tree = client.get(
        f"{KNOWLEDGE}/graph/tree",
        params={"stage_tag": env.stage, "subject": "math"},
        headers=env.teacher,
    )
    assert [item["id"] for item in tree.json()["roots"]] == [visible["id"]]


# ------------------------------------------------------ graph edge maintenance
def test_edge_weight_update_and_delete_alias(
    client: TestClient,
    env: GraphEnv,
) -> None:
    first = _create_node(
        client, env.teacher, code="edge.first", stage_tag=env.stage
    )
    second = _create_node(
        client, env.teacher, code="edge.second", stage_tag=env.stage
    )
    edge = client.post(
        f"{KNOWLEDGE}/edges",
        headers=env.teacher,
        json={"from_node_id": first["id"], "to_node_id": second["id"]},
    )
    assert edge.status_code == 201, edge.text
    edge_id = edge.json()["id"]
    assert edge.json()["weight"] == 1.0

    updated = client.post(
        f"{KNOWLEDGE}/graph/edges/{edge_id}/weight",
        headers=env.teacher,
        json={"weight": 0.25},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["weight"] == 0.25
    assert updated.json()["id"] == edge_id

    invalid = client.post(
        f"{KNOWLEDGE}/graph/edges/{edge_id}/weight",
        headers=env.teacher,
        json={"weight": -1},
    )
    assert invalid.status_code == 422

    denied = client.post(
        f"{KNOWLEDGE}/graph/edges/{edge_id}/weight",
        headers=env.student,
        json={"weight": 0.5},
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "write_requires_role"

    deleted = client.delete(
        f"{KNOWLEDGE}/graph/edges/{edge_id}", headers=env.teacher
    )
    assert deleted.status_code == 200, deleted.text
    assert deleted.json() == {"deleted": True, "edge_id": edge_id}
    assert (
        client.delete(
            f"{KNOWLEDGE}/graph/edges/{edge_id}", headers=env.teacher
        ).status_code
        == 404
    )


# ---------------------------------------------------------- chunk ↔ graph link
def test_chunk_link_is_idempotent_and_rejects_cross_space(
    client: TestClient,
    app,  # noqa: ANN001 - app fixture
    env: GraphEnv,
) -> None:
    node = _create_node(
        client, env.teacher, code="chunk.node", name="分数", stage_tag=env.stage
    )
    chunk_id = _seed_chunk(app, space_id=env.space_id)
    payload = {"chunk_id": str(chunk_id), "node_ids": [node["id"]]}

    first = client.post(
        f"{KNOWLEDGE}/graph/link-chunk", headers=env.teacher, json=payload
    )
    assert first.status_code == 201, first.text
    assert first.json()["created"] == 1
    assert first.json()["existing"] == 0
    assert first.json()["idempotent"] is False
    link_id = first.json()["links"][0]["id"]
    assert first.json()["links"][0]["node_id"] == node["id"]

    second = client.post(
        f"{KNOWLEDGE}/graph/link-chunk", headers=env.teacher, json=payload
    )
    assert second.status_code == 201, second.text
    assert second.json()["created"] == 0
    assert second.json()["existing"] == 1
    assert second.json()["idempotent"] is True
    assert second.json()["links"][0]["id"] == link_id

    foreign_chunk = _seed_chunk(app, space_id=env.other_space_id)
    cross_space = client.post(
        f"{KNOWLEDGE}/graph/link-chunk",
        headers=env.teacher,
        json={"chunk_id": str(foreign_chunk), "node_ids": [node["id"]]},
    )
    assert cross_space.status_code == 403
    assert cross_space.json()["error"]["code"] == "chunk_out_of_scope"

    missing_chunk = client.post(
        f"{KNOWLEDGE}/graph/link-chunk",
        headers=env.teacher,
        json={"chunk_id": str(uuid4()), "node_ids": [node["id"]]},
    )
    assert missing_chunk.status_code == 404
    assert missing_chunk.json()["error"]["code"] == "chunk_not_found"

    missing_node = client.post(
        f"{KNOWLEDGE}/graph/link-chunk",
        headers=env.teacher,
        json={"chunk_id": str(chunk_id), "node_ids": [str(uuid4())]},
    )
    assert missing_node.status_code == 404
    assert missing_node.json()["error"]["code"] == "knowledge_node_not_found"

    denied = client.post(
        f"{KNOWLEDGE}/graph/link-chunk",
        headers=env.student,
        json=payload,
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "write_requires_role"