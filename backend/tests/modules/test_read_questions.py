"""只读审计接口测试：``GET /{question_id}/versions`` 与 ``/review-events``。

覆盖：

* 版本历史：造题 + 两次 PATCH → 3 条、按 ``version`` 升序、快照仅摘要
  （绝不返回 ``answer`` / ``solution_steps`` 全包）、分页、作者/管理员可见、
  非作者 403、不存在/已归档 404；
* 审核记录：提交贡献 + admin approve 后可读到 approve 记录（来源题与
  发布出的公共题两侧都能读到），非管理员 403，仅返回该题的记录，分页边界。

身份约定与 ``test_questions.py`` 一致：业务路由要求 ``X-Space-Id``，
管理员以 identity 表的 ``platform_role='admin'`` 为准，``X-Role: admin``
开发头只是兜底，单靠它不能提权。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

BASE = "/api/v1/questions"

DEFAULT_CREATE: dict[str, Any] = {
    "question_type": "choice",
    "stem": "默认题干",
    "answer": {"value": "A"},
    "solution_steps": [{"step": 1, "detail": "先读题"}],
}

SUMMARY_KEYS = {
    "subject",
    "question_type",
    "status",
    "quality_grade",
    "version",
    "difficulty",
    "stem_preview",
}


# --------------------------------------------------------------------- helpers
def _run(coro):  # noqa: ANN001 - 同步测试里跑一小段异步会话
    return asyncio.run(coro)


def _headers(user_id: UUID, space_id: UUID, role: str = "student") -> dict[str, str]:
    return {
        "X-User-Id": str(user_id),
        "X-Space-Id": str(space_id),
        "X-Role": role,
    }


def _create(
    client: TestClient,
    headers: dict[str, str],
    **overrides: Any,
) -> dict[str, Any]:
    payload = {**DEFAULT_CREATE, **overrides}
    response = client.post(f"{BASE}/", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _patch(
    client: TestClient,
    headers: dict[str, str],
    question_id: str,
    **payload: Any,
) -> dict[str, Any]:
    response = client.patch(
        f"{BASE}/{question_id}", headers=headers, json=payload
    )
    assert response.status_code == 200, response.text
    return response.json()


def _versions(
    client: TestClient, headers: dict[str, str], question_id: str, **params: Any
):
    return client.get(
        f"{BASE}/{question_id}/versions", headers=headers, params=params
    )


def _review_events(
    client: TestClient, headers: dict[str, str], question_id: str, **params: Any
):
    return client.get(
        f"{BASE}/{question_id}/review-events", headers=headers, params=params
    )


# ------------------------------------------------------------------- fixtures
@dataclass(slots=True)
class ReadEnv:
    user_id: UUID
    other_id: UUID
    admin_id: UUID
    space_id: UUID
    other_space_id: UUID
    stage: str
    other_stage: str
    user: dict[str, str]
    other: dict[str, str]
    other_in_space: dict[str, str]
    admin: dict[str, str]


@pytest.fixture
def identity_ready() -> None:
    pytest.importorskip("app.modules.identity.contracts")


@pytest.fixture
def env(identity_ready: None, app) -> ReadEnv:  # noqa: ANN001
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
                        email=f"{user_id}@read-questions.test",
                        password_hash="x",
                        is_active=True,
                    ),
                    User(
                        id=other_id,
                        email=f"{other_id}@read-questions.test",
                        password_hash="x",
                        is_active=True,
                    ),
                    User(
                        id=admin_id,
                        email=f"{admin_id}@read-questions.test",
                        password_hash="x",
                        is_active=True,
                        platform_role="admin",
                    ),
                    Space(
                        id=space_id,
                        name="审计空间 A",
                        stage_tag=stage,
                        kind="individual",
                        owner_user_id=user_id,
                        status="active",
                    ),
                    Space(
                        id=other_space_id,
                        name="审计空间 B",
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
    return ReadEnv(
        user_id=user_id,
        other_id=other_id,
        admin_id=admin_id,
        space_id=space_id,
        other_space_id=other_space_id,
        stage=stage,
        other_stage=other_stage,
        user=_headers(user_id, space_id),
        other=_headers(other_id, other_space_id),
        other_in_space=_headers(other_id, space_id),
        admin=_headers(admin_id, space_id, role="admin"),
    )


def _three_versions(client: TestClient, env: ReadEnv) -> str:
    """造题 + PATCH 两次 → version 1/2/3。"""

    created = _create(client, env.user, stem="初始题干 v1")
    question_id = created["question_id"]
    assert created["version"] == 1
    _patch(
        client,
        env.user,
        question_id,
        stem="第一次修订 v2",
        change_note="第一次修订",
    )
    _patch(
        client,
        env.user,
        question_id,
        stem="第二次修订 v3",
        answer={"value": "B"},
        change_note="第二次修订",
    )
    return question_id


# ------------------------------------------------------------ versions: happy
def test_versions_returns_three_ascending(client: TestClient, env: ReadEnv) -> None:
    question_id = _three_versions(client, env)

    response = _versions(client, env.user, question_id)
    assert response.status_code == 200, response.text
    versions = response.json()
    assert [item["version"] for item in versions] == [1, 2, 3]
    assert versions[0]["change_note"] == "create"
    assert versions[1]["change_note"] == "第一次修订"
    assert versions[2]["change_note"] == "第二次修订"
    assert versions[1]["created_by"] == str(env.user_id)
    assert versions[0]["snapshot_summary"]["stem_preview"] == "初始题干 v1"
    assert versions[2]["snapshot_summary"]["stem_preview"] == "第二次修订 v3"
    # 每行都有 created_at（可解析的 ISO 时间）。
    assert all(item["created_at"] for item in versions)


def test_versions_admin_can_read_author_history(
    client: TestClient, env: ReadEnv
) -> None:
    question_id = _three_versions(client, env)

    response = _versions(client, env.admin, question_id)
    assert response.status_code == 200, response.text
    assert [item["version"] for item in response.json()] == [1, 2, 3]


def test_versions_forbidden_for_non_author(client: TestClient, env: ReadEnv) -> None:
    # personal 题：同 space 的其他成员也不是作者。
    personal_id = _create(client, env.user, stem="只有作者能看历史")["question_id"]
    denied = _versions(client, env.other_in_space, personal_id)
    assert denied.status_code == 403, denied.text
    assert denied.json()["error"]["code"] == "not_question_author"

    # space 题：同 space 成员仍不是作者 → 403。
    space_id = _create(
        client, env.user, scope="space", stage_tag=env.stage, stem="空间题历史"
    )["question_id"]
    denied_space = _versions(client, env.other_in_space, space_id)
    assert denied_space.status_code == 403, denied_space.text

    # 作者自己 200。
    assert _versions(client, env.user, personal_id).status_code == 200


def test_versions_not_found_and_archived(client: TestClient, env: ReadEnv) -> None:
    assert _versions(client, env.user, str(uuid4())).status_code == 404

    question_id = _create(client, env.user, stem="将被归档")["question_id"]
    archived = client.delete(f"{BASE}/{question_id}", headers=env.user)
    assert archived.status_code == 200, archived.text
    assert _versions(client, env.user, question_id).status_code == 404


def test_versions_pagination_and_summary_whitelist(
    client: TestClient, env: ReadEnv
) -> None:
    question_id = _three_versions(client, env)

    page = _versions(client, env.user, question_id, limit=1, offset=1)
    assert page.status_code == 200, page.text
    rows = page.json()
    assert [item["version"] for item in rows] == [2]
    assert rows[0]["snapshot_summary"]["stem_preview"] == "第一次修订 v2"

    # 上限 200，超界/非法分页参数由 FastAPI 拒绝。
    assert _versions(client, env.user, question_id, limit=200).status_code == 200
    assert _versions(client, env.user, question_id, limit=201).status_code == 422
    assert _versions(client, env.user, question_id, limit=0).status_code == 422
    assert _versions(client, env.user, question_id, offset=-1).status_code == 422

    every = _versions(client, env.user, question_id, limit=200).json()
    for item in every:
        summary = item["snapshot_summary"]
        assert set(summary) <= SUMMARY_KEYS
        # 摘要绝不能整包返回答案/解题步骤/知识点等敏感内容。
        assert "answer" not in summary
        assert "solution_steps" not in summary
        assert "knowledge_point_ids" not in summary
        assert "options" not in summary


# -------------------------------------------------------- review-events: happy
def _submit(client: TestClient, headers: dict[str, str], question_id: str):
    response = client.post(
        f"{BASE}/{question_id}/submit", headers=headers, json={"submit_note": "请审核"}
    )
    assert response.status_code == 200, response.text
    return response.json()


def _approve(
    client: TestClient, env: ReadEnv, contribution_id: str, reason: str
) -> dict[str, Any]:
    response = client.post(
        f"{BASE}/contributions/{contribution_id}/review",
        headers=env.admin,
        json={
            "action": "approve",
            "reason": reason,
            "independent_evidence": True,
            "quality_evidence": {"rule_validated": True},
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_review_events_admin_reads_approve_record(
    client: TestClient, env: ReadEnv
) -> None:
    source_id = _create(client, env.user, stem="贡献来源：审核记录")["question_id"]
    contribution = _submit(client, env.user, source_id)
    contribution_id = contribution["contribution_id"]
    reviewed = _approve(client, env, contribution_id, "独立校验通过")
    public_id = reviewed["question"]["question_id"]

    response = _review_events(client, env.admin, source_id)
    assert response.status_code == 200, response.text
    events = response.json()
    assert len(events) == 1
    event = events[0]
    assert event["action"] == "approve"
    assert event["reviewer_user_id"] == str(env.admin_id)
    assert event["reason"] == "独立校验通过"
    assert event["before_summary"]["contribution_status"] == "pending"
    assert event["after_summary"]["contribution_status"] == "approved"
    assert event["after_summary"]["published_question_id"] == public_id
    # 摘要里的题目信息同样是白名单摘要，不含答案。
    assert event["after_summary"]["question"]["stem_preview"] == "贡献来源：审核记录"
    assert "answer" not in event["after_summary"]["question"]

    # 发布出的公共题一侧也能读到同一条审核记录。
    public_events = _review_events(client, env.admin, public_id)
    assert public_events.status_code == 200, public_events.text
    assert [row["action"] for row in public_events.json()] == ["approve"]


def test_review_events_forbidden_for_non_admin(
    client: TestClient, env: ReadEnv
) -> None:
    # 作者本人也不是管理员 → 403。
    source_id = _create(client, env.user, stem="作者不能看审核记录")["question_id"]
    denied = _review_events(client, env.user, source_id)
    assert denied.status_code == 403, denied.text
    assert denied.json()["error"]["code"] == "admin_required"

    # 伪造 X-Role: admin 的开发头同样无效。
    fake_admin = _headers(env.user_id, env.space_id, role="admin")
    assert _review_events(client, fake_admin, source_id).status_code == 403
    assert _review_events(client, env.other_in_space, source_id).status_code == 403


def test_review_events_not_found_for_admin(
    client: TestClient, env: ReadEnv
) -> None:
    response = _review_events(client, env.admin, str(uuid4()))
    assert response.status_code == 404, response.text
    assert response.json()["error"]["code"] == "question_not_found"


def test_review_events_scoped_to_single_question(
    client: TestClient, env: ReadEnv
) -> None:
    first_id = _create(client, env.user, stem="隔离题 A")["question_id"]
    second_id = _create(client, env.user, stem="隔离题 B")["question_id"]
    first_contribution = _submit(client, env.user, first_id)["contribution_id"]
    second_contribution = _submit(client, env.user, second_id)["contribution_id"]
    first_review = _approve(client, env, first_contribution, "A 通过")
    second_review = _approve(client, env, second_contribution, "B 通过")

    first_events = _review_events(client, env.admin, first_id).json()
    second_events = _review_events(client, env.admin, second_id).json()
    assert [row["reason"] for row in first_events] == ["A 通过"]
    assert [row["reason"] for row in second_events] == ["B 通过"]
    assert (
        first_events[0]["after_summary"]["published_question_id"]
        == first_review["question"]["question_id"]
    )
    assert (
        second_events[0]["after_summary"]["published_question_id"]
        == second_review["question"]["question_id"]
    )


def test_review_events_pagination_defaults_and_limits(
    client: TestClient, env: ReadEnv
) -> None:
    source_id = _create(client, env.user, stem="分页边界")["question_id"]
    contribution_id = _submit(client, env.user, source_id)["contribution_id"]
    _approve(client, env, contribution_id, "分页用")

    default_page = _review_events(client, env.admin, source_id)
    assert default_page.status_code == 200, default_page.text
    assert [row["action"] for row in default_page.json()] == ["approve"]

    assert (
        _review_events(client, env.admin, source_id, limit=200).status_code == 200
    )
    assert (
        _review_events(client, env.admin, source_id, limit=201).status_code == 422
    )
    assert _review_events(client, env.admin, source_id, limit=0).status_code == 422
    empty = _review_events(client, env.admin, source_id, offset=10)
    assert empty.status_code == 200
    assert empty.json() == []