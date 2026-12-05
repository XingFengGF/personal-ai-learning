"""``experiments`` 模块测试（确定性分臂 + 一次性写入 + 生命周期 + 隔离）。

覆盖任务书要求的 6 类：确定性分配、不可改、停止后拒绝、唯一约束、跨 space，
另加生命周期/权限、参数校验与 tutor 臂常量一致性，共 9 条。身份按
``test_projects.py`` 的方式直接向 identity 表种子，dev 头提供请求上下文。
"""

from __future__ import annotations

import asyncio
import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.modules.experiments.models import EXPERIMENT_ARMS, ExperimentAssignment

BASE = "/api/v1/experiments"


# --------------------------------------------------------------------- helpers
def _run(coro):  # noqa: ANN001 - 与仓库其他模块测试同款同步小助手
    return asyncio.run(coro)


def _headers(user_id: UUID, space_id: UUID, role: str = "student") -> dict[str, str]:
    return {
        "X-User-Id": str(user_id),
        "X-Space-Id": str(space_id),
        "X-Role": role,
    }


def _error_code(response) -> str:  # noqa: ANN001
    return response.json()["error"]["code"]


def _expected_arm(experiment_id: str, user_id: UUID, block_key: str) -> str:
    """独立复算预注册口径：sha256 十六进制取模 2 → 两臂。"""

    payload = f"{experiment_id}:{user_id}:{block_key}".encode()
    digest = hashlib.sha256(payload).hexdigest()
    return EXPERIMENT_ARMS[int(digest, 16) % len(EXPERIMENT_ARMS)]


def _create_experiment(
    client: TestClient,
    headers: dict[str, str],
    **overrides: Any,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "name": "L1 封顶 vs L0–L3 自适应",
        "config": {"hypothesis": "capped_L1 更快收敛"},
    }
    payload.update(overrides)
    response = client.post(BASE, headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _start(client: TestClient, headers: dict[str, str], experiment_id: str) -> dict:
    response = client.post(f"{BASE}/{experiment_id}/start", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _assign(
    client: TestClient,
    headers: dict[str, str],
    experiment_id: str,
    block_key: str,
):
    return client.post(
        f"{BASE}/{experiment_id}/assignments",
        headers=headers,
        json={"block_key": block_key},
    )


def _assignment_count(app, experiment_id: UUID, user_id: UUID, block_key: str) -> int:  # noqa: ANN001
    async def _count() -> int:
        async with app.state.db.session() as session:
            return (
                await session.execute(
                    select(func.count())
                    .select_from(ExperimentAssignment)
                    .where(
                        ExperimentAssignment.experiment_id == experiment_id,
                        ExperimentAssignment.user_id == user_id,
                        ExperimentAssignment.block_key == block_key,
                    )
                )
            ).scalar_one()

    return _run(_count())


@dataclass(slots=True)
class ExperimentEnv:
    owner_id: UUID
    student_id: UUID
    outsider_id: UUID
    space_id: UUID
    other_space_id: UUID
    owner: dict[str, str]
    student: dict[str, str]
    student_in_other_space: dict[str, str]
    outsider: dict[str, str]


@pytest.fixture
def env(app) -> ExperimentEnv:  # noqa: ANN001
    pytest.importorskip("app.modules.identity.contracts")
    from app.modules.identity.models import Space, SpaceMembership, User

    owner_id, student_id, outsider_id = uuid4(), uuid4(), uuid4()
    space_id, other_space_id = uuid4(), uuid4()
    joined = datetime.now(UTC)
    stage = next(iter(app.state.config.get(None, "stage_profiles")), "middle")

    async def _seed() -> None:
        async with app.state.db.session() as session:
            session.add_all(
                [
                    User(
                        id=owner_id,
                        email=f"{owner_id}@experiments.test",
                        password_hash="x",
                        is_active=True,
                    ),
                    User(
                        id=student_id,
                        email=f"{student_id}@experiments.test",
                        password_hash="x",
                        is_active=True,
                    ),
                    User(
                        id=outsider_id,
                        email=f"{outsider_id}@experiments.test",
                        password_hash="x",
                        is_active=True,
                    ),
                    Space(
                        id=space_id,
                        name="实验空间 A",
                        stage_tag=stage,
                        kind="individual",
                        owner_user_id=owner_id,
                        status="active",
                    ),
                    Space(
                        id=other_space_id,
                        name="实验空间 B",
                        stage_tag=stage,
                        kind="individual",
                        owner_user_id=outsider_id,
                        status="active",
                    ),
                    SpaceMembership(
                        space_id=space_id,
                        user_id=owner_id,
                        role="owner",
                        status="active",
                        joined_at=joined,
                    ),
                    SpaceMembership(
                        space_id=space_id,
                        user_id=student_id,
                        role="student",
                        status="active",
                        joined_at=joined,
                    ),
                    SpaceMembership(
                        space_id=other_space_id,
                        user_id=student_id,
                        role="student",
                        status="active",
                        joined_at=joined,
                    ),
                    SpaceMembership(
                        space_id=other_space_id,
                        user_id=outsider_id,
                        role="owner",
                        status="active",
                        joined_at=joined,
                    ),
                ]
            )

    _run(_seed())
    return ExperimentEnv(
        owner_id=owner_id,
        student_id=student_id,
        outsider_id=outsider_id,
        space_id=space_id,
        other_space_id=other_space_id,
        owner=_headers(owner_id, space_id),
        student=_headers(student_id, space_id),
        student_in_other_space=_headers(student_id, other_space_id),
        outsider=_headers(outsider_id, other_space_id),
    )


# ------------------------------------------------- 1. 生命周期与管理者权限
def test_lifecycle_and_manager_permission(
    env: ExperimentEnv, app, client: TestClient
) -> None:
    forbidden = client.post(
        BASE,
        headers=env.student,
        json={"name": "学生越权建实验", "config": {}},
    )
    assert forbidden.status_code == 403
    assert _error_code(forbidden) == "experiment_forbidden"

    experiment = _create_experiment(client, env.owner)
    assert experiment["status"] == "draft"
    assert experiment["space_id"] == str(env.space_id)
    assert experiment["config"] == {"hypothesis": "capped_L1 更快收敛"}
    assert experiment["started_at"] is None
    assert experiment["stopped_at"] is None
    assert experiment["schema_version"] == 1
    experiment_id = experiment["id"]

    running = _start(client, env.owner, experiment_id)
    assert running["status"] == "running"
    assert running["started_at"] is not None
    replay = _start(client, env.owner, experiment_id)
    assert replay["started_at"] == running["started_at"]

    stopped = client.post(f"{BASE}/{experiment_id}/stop", headers=env.owner)
    assert stopped.status_code == 200, stopped.text
    assert stopped.json()["status"] == "stopped"
    assert stopped.json()["stopped_at"] is not None

    restart = client.post(f"{BASE}/{experiment_id}/start", headers=env.owner)
    assert restart.status_code == 409
    assert _error_code(restart) == "experiment_stopped"

    draft = _create_experiment(client, env.owner, name="未启动的草稿")
    stop_draft = client.post(f"{BASE}/{draft['id']}/stop", headers=env.owner)
    assert stop_draft.status_code == 409
    assert _error_code(stop_draft) == "experiment_not_running"


# ----------------------------------------------------- 2. 非 running 拒绝新分配
def test_assign_requires_running_experiment(
    env: ExperimentEnv, app, client: TestClient
) -> None:
    draft = _create_experiment(client, env.owner)
    rejected = _assign(client, env.student, draft["id"], "kp:draft")
    assert rejected.status_code == 409
    assert _error_code(rejected) == "experiment_not_running"
    assert rejected.json()["error"]["details"]["status"] == "draft"
    assert _assignment_count(app, UUID(draft["id"]), env.student_id, "kp:draft") == 0


# ------------------------------------------------------- 3. sha256 确定性分配
def test_assignment_is_deterministic_on_sha256(
    env: ExperimentEnv, app, client: TestClient
) -> None:
    experiment_id = _create_experiment(client, env.owner)["id"]
    _start(client, env.owner, experiment_id)

    first = _assign(client, env.student, experiment_id, "kp:fractions")
    assert first.status_code == 201, first.text
    body = first.json()
    assert body["user_id"] == str(env.student_id)
    assert body["block_key"] == "kp:fractions"
    assert body["arm"] == _expected_arm(experiment_id, env.student_id, "kp:fractions")
    assert body["assigned_at"]

    # 同一三元组重放：状态码降为 200，臂与时间戳都不变（纯函数可复算）。
    again = _assign(client, env.student, experiment_id, "kp:fractions")
    assert again.status_code == 200
    assert again.json()["arm"] == body["arm"]
    assert again.json()["assigned_at"] == body["assigned_at"]

    # 不同知识块独立计算，但仍由同一公式决定。
    other = _assign(client, env.student, experiment_id, "week:2026-W49")
    assert other.status_code == 201
    assert other.json()["arm"] == _expected_arm(
        experiment_id, env.student_id, "week:2026-W49"
    )


# ------------------------------------------- 4. 写入后不可改 + 停止后拒绝新分配
def test_assignment_is_write_once_and_survives_stop(
    env: ExperimentEnv, app, client: TestClient
) -> None:
    experiment_id = _create_experiment(client, env.owner)["id"]
    _start(client, env.owner, experiment_id)

    original = _assign(client, env.student, experiment_id, "kp:block-1")
    assert original.status_code == 201
    arm = original.json()["arm"]
    assigned_at = original.json()["assigned_at"]

    assert client.post(
        f"{BASE}/{experiment_id}/stop", headers=env.owner
    ).status_code == 200

    # 停止后不能拿新块的新臂。
    blocked = _assign(client, env.student, experiment_id, "kp:block-2")
    assert blocked.status_code == 409
    assert _error_code(blocked) == "experiment_not_running"

    # 但已发出去的凭证不失效：重放仍回原臂，且没有第二行。
    replay = _assign(client, env.student, experiment_id, "kp:block-1")
    assert replay.status_code == 200
    assert replay.json()["arm"] == arm
    assert replay.json()["assigned_at"] == assigned_at

    mine = client.get(
        f"{BASE}/{experiment_id}/assignments/me",
        headers=env.student,
        params={"block_key": "kp:block-1"},
    )
    assert mine.status_code == 200
    assert mine.json()["arm"] == arm
    assert _assignment_count(app, UUID(experiment_id), env.student_id, "kp:block-1") == 1


# ------------------------------------------------------------- 5. 唯一约束兜底
def test_uniqueness_is_enforced_by_the_database(
    env: ExperimentEnv, app, client: TestClient
) -> None:
    experiment_id = _create_experiment(client, env.owner)["id"]
    _start(client, env.owner, experiment_id)
    created = _assign(client, env.student, experiment_id, "kp:unique")
    assert created.status_code == 201
    arm = created.json()["arm"]
    other_arm = next(item for item in EXPERIMENT_ARMS if item != arm)

    async def _duplicate() -> None:
        async with app.state.db.session() as session:
            session.add(
                ExperimentAssignment(
                    experiment_id=UUID(experiment_id),
                    user_id=env.student_id,
                    block_key="kp:unique",
                    arm=other_arm,
                )
            )
            await session.flush()

    with pytest.raises(IntegrityError):
        _run(_duplicate())
    assert _assignment_count(app, UUID(experiment_id), env.student_id, "kp:unique") == 1

    again = _assign(client, env.student, experiment_id, "kp:unique")
    assert again.status_code == 200
    assert again.json()["arm"] == arm  # 冲突没有覆盖原臂


# --------------------------------------------------------------- 6. 跨 space 隔离
def test_cross_space_isolation(env: ExperimentEnv, client: TestClient) -> None:
    experiment_id = _create_experiment(client, env.owner)["id"]
    _start(client, env.owner, experiment_id)

    # 另一个 space 的成员既看不到、也不能分臂（统一 404，不泄露存在性）。
    assert (
        client.get(
            f"{BASE}/{experiment_id}", headers=env.student_in_other_space
        ).status_code
        == 404
    )
    cross = _assign(client, env.student_in_other_space, experiment_id, "kp:cross")
    assert cross.status_code == 404
    assert _error_code(cross) == "experiment_not_found"
    assert (
        _assign(client, env.outsider, experiment_id, "kp:cross").status_code == 404
    )

    listed = client.get(BASE, headers=env.student_in_other_space)
    assert listed.status_code == 200
    assert listed.json()["total"] == 0

    # 本 space 的成员照常可用。
    assert (
        client.get(f"{BASE}/{experiment_id}", headers=env.student).status_code == 200
    )
    assert _assign(client, env.student, experiment_id, "kp:inside").status_code == 201


# --------------------------------------------------- 7. 身份与参数守卫
def test_identity_and_block_key_guards(
    env: ExperimentEnv, client: TestClient
) -> None:
    no_space = client.get(BASE, headers={"X-User-Id": str(env.owner_id)})
    assert no_space.status_code == 401
    assert _error_code(no_space) == "space_required"

    no_user = client.post(
        BASE,
        headers={"X-Space-Id": str(env.space_id)},
        json={"name": "匿名实验", "config": {}},
    )
    assert no_user.status_code == 401
    assert _error_code(no_user) == "user_required"

    experiment_id = _create_experiment(client, env.owner)["id"]
    _start(client, env.owner, experiment_id)

    empty = _assign(client, env.student, experiment_id, "   ")
    assert empty.status_code == 422
    assert _error_code(empty) == "validation_failed"

    too_long = _assign(client, env.student, experiment_id, "k" * 65)
    assert too_long.status_code == 422
    assert _error_code(too_long) == "validation_failed"

    missing = client.get(
        f"{BASE}/{experiment_id}/assignments/me", headers=env.student
    )
    assert missing.status_code == 422

    unassigned = client.get(
        f"{BASE}/{experiment_id}/assignments/me",
        headers=env.student,
        params={"block_key": "kp:never-assigned"},
    )
    assert unassigned.status_code == 404
    assert _error_code(unassigned) == "assignment_not_found"


# --------------------------------------- 8. 分臂按用户隔离 + 未知实验
def test_assignment_is_per_user(env: ExperimentEnv, client: TestClient) -> None:
    experiment_id = _create_experiment(client, env.owner)["id"]
    _start(client, env.owner, experiment_id)

    student_row = _assign(client, env.student, experiment_id, "kp:shared").json()
    # 同一块键下，另一位用户尚无分配（凭证不共享）。
    assert (
        client.get(
            f"{BASE}/{experiment_id}/assignments/me",
            headers=env.owner,
            params={"block_key": "kp:shared"},
        ).status_code
        == 404
    )

    owner_row = _assign(client, env.owner, experiment_id, "kp:shared").json()
    assert owner_row["user_id"] == str(env.owner_id)
    assert student_row["user_id"] == str(env.student_id)
    assert owner_row["arm"] == _expected_arm(
        experiment_id, env.owner_id, "kp:shared"
    )
    mine = client.get(
        f"{BASE}/{experiment_id}/assignments/me",
        headers=env.student,
        params={"block_key": "kp:shared"},
    )
    assert mine.json()["arm"] == student_row["arm"]

    unknown = client.get(
        f"{BASE}/{uuid4()}/assignments/me",
        headers=env.student,
        params={"block_key": "kp:shared"},
    )
    assert unknown.status_code == 404
    assert _error_code(unknown) == "experiment_not_found"


# ------------------------------------------- 9. 两臂常量与 tutor 契约不漂移
def test_arms_match_tutor_policy() -> None:
    from app.modules.tutor.contracts import Policy

    assert list(EXPERIMENT_ARMS) == [policy.value for policy in Policy]

    from app.modules.experiments.service import deterministic_arm

    experiment_id, user_id = uuid4(), uuid4()
    arms = {
        deterministic_arm(experiment_id, user_id, f"kp:{index}")
        for index in range(32)
    }
    assert arms <= set(EXPERIMENT_ARMS)
    assert deterministic_arm(experiment_id, user_id, "kp:1") == _expected_arm(
        str(experiment_id), user_id, "kp:1"
    )