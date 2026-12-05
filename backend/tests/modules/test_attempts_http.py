"""``attempts`` 模块的 HTTP 层测试（黑盒，走真实的 identity/questions/attempts 装配）。

覆盖审计（``docs/audits/deadcode.md`` §5.3 / ``backend-core.md`` §5.3）点名的
8 条路由中全部写路径与状态读路径：

* ``POST /api/v1/attempts``：201/200、``evidence_weight=1.0``、
  ``knowledge_state_changes`` 非空且含 ``mastery_level``（此前 HTTP 层恒为
  null 的缺口）、``client_attempt_id`` 幂等；
* 硬规则：L2–L4 必须配 E3、``viewed_solution_before_answer=true`` 不得记独立证据；
* ``GET /api/v1/attempts``：本人隔离 / admin 看本 space；
* ``GET /states/knowledge``、``GET /states/knowledge/{kp}``、
  ``GET /states/capability``、``POST /states/knowledge/{kp}/recompute``；
* ``GET /weights`` 六档齐全；
* ``POST /{attempt_id}/correct`` 反向事件 + 状态回退；
* 无 space 401、跨 space 题目 403、非成员 403。

前置数据（用户 / space / 题）按 ``test_questions.py`` 的方式直接向 identity 与
questions 表种子，题目知识点用轻量 UUID（attempts 不依赖 taxonomy 模块）。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

BASE = "/api/v1/attempts"

MASTERY_LEVELS = {
    "unmastered",
    "preliminary",
    "basic",
    "proficient",
    "transfer",
}


# --------------------------------------------------------------------- helpers
def _run(coro):  # noqa: ANN001 - 与 test_questions.py 同款同步小助手
    return asyncio.run(coro)


def _headers(user_id: UUID, space_id: UUID | None, role: str = "student") -> dict[str, str]:
    headers = {"X-User-Id": str(user_id), "X-Role": role}
    if space_id is not None:
        headers["X-Space-Id"] = str(space_id)
    return headers


def _error_code(response) -> str:  # noqa: ANN001
    return response.json()["error"]["code"]


@dataclass(slots=True)
class AttemptEnv:
    user_id: UUID
    other_id: UUID
    admin_id: UUID
    outsider_id: UUID
    space_id: UUID
    other_space_id: UUID
    kp1: UUID
    kp2: UUID
    question_id: UUID
    question_b_id: UUID
    question_version: int
    user: dict[str, str]
    other: dict[str, str]
    admin: dict[str, str]
    outsider: dict[str, str]
    other_space: dict[str, str]


@pytest.fixture
def env(app) -> AttemptEnv:  # noqa: ANN001
    from app.modules.identity.models import Space, SpaceMembership, User
    from app.modules.questions.models import Question

    profiles = app.state.config.get(None, "stage_profiles")
    stage_tags = list(profiles) or ["middle"]
    stage = stage_tags[0]
    other_stage = stage_tags[1] if len(stage_tags) > 1 else stage_tags[0]

    user_id, other_id, admin_id, outsider_id = uuid4(), uuid4(), uuid4(), uuid4()
    space_id, other_space_id = uuid4(), uuid4()
    kp1, kp2 = uuid4(), uuid4()
    question_id, question_b_id = uuid4(), uuid4()
    joined = datetime.now(UTC)

    def _question(
        qid: UUID,
        space: UUID,
        question_stage: str,
        knowledge_points: tuple[UUID, ...],
    ) -> Question:
        return Question(
            id=qid,
            scope="space",
            space_id=space,
            owner_user_id=None,
            stage_tag=question_stage,
            subject="math",
            question_type="choice",
            stem="1 + 1 = ?",
            answer={"value": 2},
            solution_steps=[],
            error_taxonomy=[],
            knowledge_point_ids=[str(item) for item in knowledge_points],
            quality_grade="A",
            status="published",
            version=1,
            source="manual",
            created_by=user_id,
        )

    async def _seed() -> None:
        async with app.state.db.session() as session:
            session.add_all(
                [
                    User(
                        id=user_id,
                        email=f"{user_id}@attempts.test",
                        password_hash="x",
                        is_active=True,
                    ),
                    User(
                        id=other_id,
                        email=f"{other_id}@attempts.test",
                        password_hash="x",
                        is_active=True,
                    ),
                    User(
                        id=admin_id,
                        email=f"{admin_id}@attempts.test",
                        password_hash="x",
                        is_active=True,
                        platform_role="admin",
                    ),
                    # outsider 不加入 space A，用于「非成员 403」。
                    User(
                        id=outsider_id,
                        email=f"{outsider_id}@attempts.test",
                        password_hash="x",
                        is_active=True,
                    ),
                    Space(
                        id=space_id,
                        name="作答空间 A",
                        stage_tag=stage,
                        kind="individual",
                        owner_user_id=user_id,
                        status="active",
                    ),
                    Space(
                        id=other_space_id,
                        name="作答空间 B",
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
                    _question(question_id, space_id, stage, (kp1,)),
                    _question(question_b_id, other_space_id, other_stage, (kp1,)),
                ]
            )

    _run(_seed())
    return AttemptEnv(
        user_id=user_id,
        other_id=other_id,
        admin_id=admin_id,
        outsider_id=outsider_id,
        space_id=space_id,
        other_space_id=other_space_id,
        kp1=kp1,
        kp2=kp2,
        question_id=question_id,
        question_b_id=question_b_id,
        question_version=1,
        user=_headers(user_id, space_id),
        other=_headers(other_id, space_id),
        admin=_headers(admin_id, space_id, role="admin"),
        outsider=_headers(outsider_id, space_id),
        other_space=_headers(other_id, other_space_id),
    )


def _attempt_body(env: AttemptEnv, **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "question_id": str(env.question_id),
        "question_version": env.question_version,
        "evidence_type": "E1",
        "hint_level_used": "L0",
        "client_attempt_id": str(uuid4()),
        "is_correct": True,
        "duration_ms": 4500,
    }
    body.update(overrides)
    return body


def _correction_body(env: AttemptEnv, **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "question_id": str(env.question_id),
        "question_version": env.question_version,
        "evidence_type": "E1",
        "hint_level_used": "L0",
        "client_attempt_id": str(uuid4()),
    }
    body.update(overrides)
    return body


def _record(
    client: TestClient,
    headers: dict[str, str],
    body: dict[str, Any],
) -> dict[str, Any]:
    response = client.post(BASE, headers=headers, json=body)
    assert response.status_code == 200, response.text
    return response.json()


# --------------------------------------------------------------- 记录作答（POST）
def test_record_attempt_returns_weight_and_knowledge_state_changes(
    client: TestClient, env: AttemptEnv
) -> None:
    response = client.post(BASE, headers=env.user, json=_attempt_body(env))

    # 路由没有声明 201，按实现是 200（FastAPI 默认）。
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["evidence_weight"] == pytest.approx(1.0)
    assert body["weight_source"] == "v1_prior"
    assert body["user_id"] == str(env.user_id)
    assert body["space_id"] == str(env.space_id)
    assert body["metadata"]["from_cache"] is False
    assert body["metadata"]["knowledge_point_ids"] == [str(env.kp1)]

    changes = body["knowledge_state_changes"]
    assert isinstance(changes, list) and changes, "作答响应必须回填状态快照"
    change = changes[0]
    assert change["knowledge_point_id"] == str(env.kp1)
    assert change["mastery_level"] in MASTERY_LEVELS
    assert change["mastery_level"] == "preliminary"
    assert change["independent_sample_count"] == 1
    assert change["provisional"] is True
    assert 0.0 < change["mastery_prob"] < 1.0
    assert change["uncertainty"] > 0.0


def test_record_attempt_is_idempotent_by_client_attempt_id(
    client: TestClient, env: AttemptEnv
) -> None:
    client_attempt_id = str(uuid4())
    first = client.post(
        BASE,
        headers=env.user,
        json=_attempt_body(env, client_attempt_id=client_attempt_id),
    )
    assert first.status_code == 200, first.text
    second = client.post(
        BASE,
        headers=env.user,
        json=_attempt_body(env, client_attempt_id=client_attempt_id, is_correct=False),
    )
    assert second.status_code == 200, second.text

    first_body, second_body = first.json(), second.json()
    assert second_body["attempt_id"] == first_body["attempt_id"]
    assert second_body["metadata"]["from_cache"] is True
    assert second_body["is_correct"] is True  # 返回已入账事件，不被新请求覆盖
    assert second_body["knowledge_state_changes"][0][
        "independent_sample_count"
    ] == first_body["knowledge_state_changes"][0]["independent_sample_count"]

    listing = client.get(BASE, headers=env.user).json()
    assert listing["total"] == 1


def test_record_attempt_l2_hint_with_e1_is_rejected(
    client: TestClient, env: AttemptEnv
) -> None:
    response = client.post(
        BASE,
        headers=env.user,
        json=_attempt_body(env, evidence_type="E1", hint_level_used="L2"),
    )
    assert response.status_code == 422, response.text
    assert _error_code(response) == "hint_level_requires_e3"


def test_record_attempt_viewed_solution_with_e1_is_rejected(
    client: TestClient, env: AttemptEnv
) -> None:
    response = client.post(
        BASE,
        headers=env.user,
        json=_attempt_body(env, viewed_solution_before_answer=True),
    )
    assert response.status_code == 422, response.text
    assert _error_code(response) == "viewed_solution_requires_e3"


def test_record_e3_with_hint_is_accepted_but_not_independent(
    client: TestClient, env: AttemptEnv
) -> None:
    body = _record(
        client,
        env.user,
        _attempt_body(
            env,
            evidence_type="E3",
            hint_level_used="L2",
            viewed_solution_before_answer=True,
        ),
    )
    assert body["evidence_weight"] == pytest.approx(0.2)
    change = body["knowledge_state_changes"][0]
    assert change["mastery_level"] == "preliminary"
    # E3 不进 Beta 后验：n_ind 仍为 0。
    assert change["independent_sample_count"] == 0
    assert change["provisional"] is True


# ----------------------------------------------------------------- 列表（GET）
def test_list_attempts_scopes_to_self_unless_admin(
    client: TestClient, env: AttemptEnv
) -> None:
    _record(client, env.user, _attempt_body(env))
    _record(client, env.other, _attempt_body(env))

    own = client.get(BASE, headers=env.user)
    assert own.status_code == 200, own.text
    own_body = own.json()
    assert own_body["total"] == 1
    assert {item["user_id"] for item in own_body["items"]} == {str(env.user_id)}

    admin = client.get(BASE, headers=env.admin)
    assert admin.status_code == 200, admin.text
    admin_body = admin.json()
    assert admin_body["total"] == 2
    assert {item["user_id"] for item in admin_body["items"]} == {
        str(env.user_id),
        str(env.other_id),
    }
    # 列表项不额外做状态回填（避免 N+1），字段保持向后兼容的空列表。
    assert admin_body["items"][0]["knowledge_state_changes"] == []


# ------------------------------------------------------------- 认知状态（GET）
def test_list_knowledge_states_returns_snapshot_and_explicit_empty(
    client: TestClient, env: AttemptEnv
) -> None:
    _record(client, env.user, _attempt_body(env))

    response = client.get(
        f"{BASE}/states/knowledge",
        headers=env.user,
        params={"knowledge_point_ids": f"{env.kp1},{env.kp2}"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert [item["knowledge_point_id"] for item in body["items"]] == [str(env.kp1)]
    assert body["items"][0]["mastery_level"] == "preliminary"
    assert body["items"][0]["provisional"] is True
    # 显式查询但尚无证据的知识点返回 Beta(1,1) 空态。
    assert [item["knowledge_point_id"] for item in body["empty"]] == [str(env.kp2)]
    assert body["empty"][0]["provisional"] is True
    assert body["empty"][0]["mastery_prob"] == pytest.approx(0.5)


def test_get_single_knowledge_state(
    client: TestClient, env: AttemptEnv
) -> None:
    _record(client, env.user, _attempt_body(env))

    filled = client.get(f"{BASE}/states/knowledge/{env.kp1}", headers=env.user)
    assert filled.status_code == 200, filled.text
    assert filled.json()["knowledge_point_id"] == str(env.kp1)
    assert filled.json()["independent_sample_count"] == 1

    empty = client.get(f"{BASE}/states/knowledge/{env.kp2}", headers=env.user)
    assert empty.status_code == 200, empty.text
    assert empty.json()["provisional"] is True
    assert empty.json()["mastery_prob"] == pytest.approx(0.5)
    assert empty.json()["mastery_level"] == "unmastered"


def test_capability_states_is_empty_placeholder(
    client: TestClient, env: AttemptEnv
) -> None:
    response = client.get(f"{BASE}/states/capability", headers=env.user)
    assert response.status_code == 200, response.text
    assert response.json() == {"items": []}


def test_recompute_knowledge_state_requires_admin(
    client: TestClient, env: AttemptEnv
) -> None:
    _record(client, env.user, _attempt_body(env))
    path = f"{BASE}/states/knowledge/{env.kp1}/recompute"

    denied = client.post(path, headers=env.user)
    assert denied.status_code == 403, denied.text
    assert _error_code(denied) == "admin_required"

    allowed = client.post(path, headers=env.admin, params={"user_id": str(env.user_id)})
    assert allowed.status_code == 200, allowed.text
    body = allowed.json()
    assert body["user_id"] == str(env.user_id)
    assert body["knowledge_point_id"] == str(env.kp1)
    assert body["independent_sample_count"] == 1
    assert body["mastery_level"] == "preliminary"


# ----------------------------------------------------------------- 权重（GET）
def test_weights_endpoint_exposes_six_tiers(
    client: TestClient, env: AttemptEnv
) -> None:
    response = client.get(f"{BASE}/weights", headers=env.user)
    assert response.status_code == 200, response.text
    body = response.json()
    codes = {row["code"] for row in body["weights"]}
    assert codes == {"E1", "E2", "E3", "E4", "E5", "E6"}
    weights = {row["code"]: row["weight"] for row in body["weights"]}
    assert weights["E1"] == pytest.approx(1.0)
    assert weights["E3"] == pytest.approx(0.2)
    assert body["e6_subjective_weight"] == pytest.approx(0.6)
    assert body["independent_evidence_types"] == ["E1", "E4", "E5"]
    assert set(body["weight_source"]) == {"v1_prior", "degraded", "calibrated"}


# ------------------------------------------------------------------ 更正（POST）
def test_correct_attempt_writes_reverse_event_and_rolls_state_back(
    client: TestClient, env: AttemptEnv
) -> None:
    original = _record(client, env.user, _attempt_body(env))
    assert original["knowledge_state_changes"][0]["mastery_level"] == "preliminary"

    response = client.post(
        f"{BASE}/{original['attempt_id']}/correct",
        headers=env.user,
        json=_correction_body(env),
    )
    assert response.status_code == 200, response.text
    corrected = response.json()
    assert corrected["is_correct"] is False  # 反向事件：由服务端取反
    assert corrected["corrects_attempt_id"] == original["attempt_id"]
    assert corrected["knowledge_state_changes"], "更正响应也要回填状态快照"
    change = corrected["knowledge_state_changes"][0]
    assert change["knowledge_point_id"] == str(env.kp1)
    assert change["mastery_level"] == "unmastered"
    assert change["independent_sample_count"] == 1

    state = client.get(f"{BASE}/states/knowledge/{env.kp1}", headers=env.user)
    assert state.status_code == 200, state.text
    assert state.json()["mastery_level"] == "unmastered"
    assert state.json()["provisional"] is True


def test_correct_unknown_attempt_is_not_found(
    client: TestClient, env: AttemptEnv
) -> None:
    response = client.post(
        f"{BASE}/{uuid4()}/correct",
        headers=env.user,
        json=_correction_body(env),
    )
    assert response.status_code == 404, response.text
    assert _error_code(response) == "attempt_not_found"


# --------------------------------------------------------------- 身份 / 作用域
def test_attempt_without_space_is_401(
    client: TestClient, env: AttemptEnv
) -> None:
    response = client.post(
        BASE,
        headers={"X-User-Id": str(env.user_id)},
        json=_attempt_body(env),
    )
    assert response.status_code == 401, response.text
    assert _error_code(response) == "space_required"


def test_attempt_with_foreign_space_question_is_forbidden(
    client: TestClient, env: AttemptEnv
) -> None:
    response = client.post(
        BASE,
        headers=env.user,  # space A 的成员
        json=_attempt_body(env, question_id=str(env.question_b_id)),
    )
    assert response.status_code == 403, response.text
    assert _error_code(response) == "question_out_of_scope"


def test_attempt_by_non_member_is_forbidden(
    client: TestClient, env: AttemptEnv
) -> None:
    response = client.post(
        BASE,
        headers=env.outsider,
        json=_attempt_body(env),
    )
    assert response.status_code == 403, response.text
    assert _error_code(response) == "not_a_member"


# ------------------------------------------------- 写接口的用户身份（回归：500→401）
def _space_only_headers(env: AttemptEnv) -> dict[str, str]:
    """只有 ``X-Space-Id``：审计发现的 500 触发条件（无 user 上下文）。"""

    return {"X-Space-Id": str(env.space_id)}


def _user_only_headers(env: AttemptEnv) -> dict[str, str]:
    """只有 ``X-User-Id``：space 缺失，应先被 ``space_guard`` 拦成 401。"""

    return {"X-User-Id": str(env.user_id)}


def test_attempt_with_only_space_header_is_401_user_required(
    client: TestClient, env: AttemptEnv
) -> None:
    """回归：只有 X-Space-Id 时 ``payload.to_event(ctx)`` 曾抛裸 ValueError（500）。"""

    response = client.post(
        BASE,
        headers=_space_only_headers(env),
        json=_attempt_body(env),
    )
    assert response.status_code == 401, response.text
    assert _error_code(response) == "user_required"


def test_correct_attempt_with_only_space_header_is_401_user_required(
    client: TestClient, env: AttemptEnv
) -> None:
    response = client.post(
        f"{BASE}/{uuid4()}/correct",
        headers=_space_only_headers(env),
        json=_correction_body(env),
    )
    assert response.status_code == 401, response.text
    assert _error_code(response) == "user_required"


def test_recompute_with_only_space_header_is_401_user_required(
    client: TestClient, env: AttemptEnv
) -> None:
    response = client.post(
        f"{BASE}/states/knowledge/{env.kp1}/recompute",
        headers=_space_only_headers(env),
    )
    assert response.status_code == 401, response.text
    assert _error_code(response) == "user_required"


def test_write_with_only_user_header_is_401_space_required(
    client: TestClient, env: AttemptEnv
) -> None:
    """space 校验在 user 之前：缺 space 时报 space_required（与既有 POST 用例一致）。"""

    attempt = client.post(
        BASE,
        headers=_user_only_headers(env),
        json=_attempt_body(env),
    )
    assert attempt.status_code == 401, attempt.text
    assert _error_code(attempt) == "space_required"

    correction = client.post(
        f"{BASE}/{uuid4()}/correct",
        headers=_user_only_headers(env),
        json=_correction_body(env),
    )
    assert correction.status_code == 401, correction.text
    assert _error_code(correction) == "space_required"


def test_write_with_user_and_space_headers_succeeds(
    client: TestClient, env: AttemptEnv
) -> None:
    """两者齐全时写路径正常返回 200（避免校验过严）。"""

    recorded = client.post(BASE, headers=env.user, json=_attempt_body(env))
    assert recorded.status_code == 200, recorded.text
    attempt_id = recorded.json()["attempt_id"]

    corrected = client.post(
        f"{BASE}/{attempt_id}/correct",
        headers=env.user,
        json=_correction_body(env),
    )
    assert corrected.status_code == 200, corrected.text
    assert corrected.json()["corrects_attempt_id"] == attempt_id


# ------------------------------------------------- 预计耗时（expected_duration_ms）
def _validation_locs(response) -> list[list[str]]:  # noqa: ANN001
    return [list(item["loc"]) for item in response.json()["error"]["details"]["errors"]]


def test_attempt_accepts_expected_duration_ms_and_persists_it(
    client: TestClient, env: AttemptEnv
) -> None:
    """练习页提交 ``expected_duration_ms``：200、随 step_records 落库、metadata 回显。"""

    response = client.post(
        BASE,
        headers=env.user,
        json=_attempt_body(env, expected_duration_ms=60000),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["step_records"]["expected_duration_ms"] == 60000
    assert body["metadata"]["expected_duration_ms"] == 60000
    # 不新增列，也不改变既有权重口径。
    assert body["evidence_weight"] == pytest.approx(1.0)
    assert body["duration_ms"] == 4500

    listing = client.get(BASE, headers=env.user)
    assert listing.status_code == 200, listing.text
    stored = listing.json()["items"][0]
    assert stored["attempt_id"] == body["attempt_id"]
    assert stored["step_records"]["expected_duration_ms"] == 60000
    assert stored["metadata"]["expected_duration_ms"] == 60000


def test_attempt_expected_duration_ms_merges_with_existing_step_records(
    client: TestClient, env: AttemptEnv
) -> None:
    """客户端自带的 step_records 不被覆盖，只追加保留键。"""

    body = _record(
        client,
        env.user,
        _attempt_body(
            env,
            expected_duration_ms=0,
            step_records={"objective": True, "answers": ["2"]},
        ),
    )
    assert body["step_records"]["objective"] is True
    assert body["step_records"]["answers"] == ["2"]
    assert body["step_records"]["expected_duration_ms"] == 0
    assert body["metadata"]["expected_duration_ms"] == 0


def test_attempt_without_expected_duration_ms_still_accepted(
    client: TestClient, env: AttemptEnv
) -> None:
    """不带该字段仍 200（向后兼容），且不产生额外的 step_records / metadata 键。"""

    response = client.post(BASE, headers=env.user, json=_attempt_body(env))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["step_records"] is None
    assert "expected_duration_ms" not in body["metadata"]


@pytest.mark.parametrize("bad_value", [-1, -1000, 86400001, 10**12])
def test_attempt_rejects_out_of_range_expected_duration_ms(
    client: TestClient, env: AttemptEnv, bad_value: int
) -> None:
    """负数 / 超过 24h 的预计耗时按契约校验拦成 422 validation_failed。"""

    response = client.post(
        BASE,
        headers=env.user,
        json=_attempt_body(env, expected_duration_ms=bad_value),
    )
    assert response.status_code == 422, response.text
    assert _error_code(response) == "validation_failed"
    assert any("expected_duration_ms" in loc for loc in _validation_locs(response))

    listing = client.get(BASE, headers=env.user)
    assert listing.status_code == 200, listing.text
    assert listing.json()["total"] == 0, "非法请求不得落库"


def test_attempt_expected_duration_ms_boundaries_are_inclusive(
    client: TestClient, env: AttemptEnv
) -> None:
    """``ge=0 / le=86400000`` 的上下界本身合法。"""

    lower = client.post(
        BASE,
        headers=env.user,
        json=_attempt_body(env, expected_duration_ms=0),
    )
    assert lower.status_code == 200, lower.text

    upper = client.post(
        BASE,
        headers=env.user,
        json=_attempt_body(env, expected_duration_ms=86400000),
    )
    assert upper.status_code == 200, upper.text
    assert upper.json()["metadata"]["expected_duration_ms"] == 86400000
