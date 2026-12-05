"""``projects`` 模块测试（黑盒 HTTP + 状态机 + E6 证据 + 隔离/权限）。

覆盖任务书要求的 5 类：CRUD、状态机、里程碑完成、跨 space 隔离、summary；
另加权限、删除级联、参数校验与幂等，共 14 条。身份按 ``test_questions.py``
的方式直接向 identity 表种子，dev 头 ``X-User-Id / X-Space-Id`` 提供上下文。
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

from app.kernel.errors import Conflict, NotFound
from app.modules.projects.contracts import ProjectsService
from app.modules.projects.models import Project, ProjectMilestone
from app.modules.projects.service import SqlProjectsService

BASE = "/api/v1/projects"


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


def _create_project(
    client: TestClient,
    headers: dict[str, str],
    **overrides: Any,
) -> dict[str, Any]:
    payload: dict[str, Any] = {"title": "毕业设计", "project_type": "practice"}
    payload.update(overrides)
    response = client.post(BASE, headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _create_milestone(
    client: TestClient,
    headers: dict[str, str],
    project_id: str,
    **overrides: Any,
) -> dict[str, Any]:
    payload: dict[str, Any] = {"title": "里程碑"}
    payload.update(overrides)
    response = client.post(
        f"{BASE}/{project_id}/milestones", headers=headers, json=payload
    )
    assert response.status_code == 201, response.text
    return response.json()


@dataclass(slots=True)
class ProjectEnv:
    user_id: UUID
    other_id: UUID
    admin_id: UUID
    space_id: UUID
    other_space_id: UUID
    user: dict[str, str]
    other: dict[str, str]
    admin: dict[str, str]
    user_in_other_space: dict[str, str]


@pytest.fixture
def env(app) -> ProjectEnv:  # noqa: ANN001
    pytest.importorskip("app.modules.identity.contracts")
    from app.modules.identity.models import Space, SpaceMembership, User

    user_id, other_id, admin_id = uuid4(), uuid4(), uuid4()
    space_id, other_space_id = uuid4(), uuid4()
    joined = datetime.now(UTC)
    stage = next(iter(app.state.config.get(None, "stage_profiles")), "middle")

    async def _seed() -> None:
        async with app.state.db.session() as session:
            session.add_all(
                [
                    User(
                        id=user_id,
                        email=f"{user_id}@projects.test",
                        password_hash="x",
                        is_active=True,
                    ),
                    User(
                        id=other_id,
                        email=f"{other_id}@projects.test",
                        password_hash="x",
                        is_active=True,
                    ),
                    User(
                        id=admin_id,
                        email=f"{admin_id}@projects.test",
                        password_hash="x",
                        is_active=True,
                        platform_role="admin",
                    ),
                    Space(
                        id=space_id,
                        name="项目空间 A",
                        stage_tag=stage,
                        kind="individual",
                        owner_user_id=user_id,
                        status="active",
                    ),
                    Space(
                        id=other_space_id,
                        name="项目空间 B",
                        stage_tag=stage,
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
                    SpaceMembership(
                        space_id=other_space_id,
                        user_id=user_id,
                        role="student",
                        status="active",
                        joined_at=joined,
                    ),
                ]
            )

    _run(_seed())
    return ProjectEnv(
        user_id=user_id,
        other_id=other_id,
        admin_id=admin_id,
        space_id=space_id,
        other_space_id=other_space_id,
        user=_headers(user_id, space_id),
        other=_headers(other_id, space_id),
        admin=_headers(admin_id, space_id, role="admin"),
        user_in_other_space=_headers(user_id, other_space_id),
    )


# ------------------------------------------------------------------ 1. CRUD
def test_create_and_get_project(env: ProjectEnv, client: TestClient) -> None:
    project = _create_project(
        client,
        env.user,
        title="  开源项目  ",
        description="带 GitHub 的实践",
        project_type="open_source",
        github_url="https://github.com/example/repo",
        metadata={"platform": "github", "tags": ["python"]},
    )
    assert project["title"] == "开源项目"
    assert project["status"] == "active"
    assert project["space_id"] == str(env.space_id)
    assert project["user_id"] == str(env.user_id)
    assert project["started_at"] is not None
    assert project["completed_at"] is None
    assert project["metadata"] == {"platform": "github", "tags": ["python"]}
    assert project["milestones_total"] == 0
    assert project["progress"] == 0.0

    fetched = client.get(f"{BASE}/{project['id']}", headers=env.user)
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["id"] == project["id"]


def test_list_projects_scopes_to_owner_and_filters(
    env: ProjectEnv, client: TestClient
) -> None:
    _create_project(client, env.user, title="我的进行中")
    _create_project(client, env.user, title="我的已完成")
    done = client.post(
        BASE, headers=env.user, json={"title": "临时", "project_type": "practice"}
    )
    assert done.status_code == 201
    client.patch(
        f"{BASE}/{done.json()['id']}", headers=env.user, json={"status": "completed"}
    )
    _create_project(client, env.other, title="别人的项目")

    mine = client.get(BASE, headers=env.user).json()
    assert mine["total"] == 3
    assert {item["title"] for item in mine["items"]} == {"我的进行中", "我的已完成", "临时"}

    completed = client.get(BASE, headers=env.user, params={"status": "completed"}).json()
    assert completed["total"] == 1
    assert completed["items"][0]["title"] == "临时"

    by_type = client.get(BASE, headers=env.user, params={"project_type": "practice"})
    assert by_type.json()["total"] == 3

    admin_view = client.get(BASE, headers=env.admin).json()
    assert admin_view["total"] == 4
    assert {item["user_id"] for item in admin_view["items"]} == {
        str(env.user_id),
        str(env.other_id),
    }


def test_patch_project_fields(env: ProjectEnv, client: TestClient) -> None:
    project = _create_project(client, env.user)
    response = client.patch(
        f"{BASE}/{project['id']}",
        headers=env.user,
        json={
            "title": "改名后的项目",
            "description": "新描述",
            "github_url": "https://github.com/example/new",
            "metadata": {"stage": 2},
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["title"] == "改名后的项目"
    assert body["description"] == "新描述"
    assert body["github_url"].endswith("/new")
    assert body["metadata"] == {"stage": 2}
    assert body["started_at"] is not None


# -------------------------------------------------------------- 2. 状态机
def test_project_status_machine(env: ProjectEnv, client: TestClient) -> None:
    project = _create_project(client, env.user)
    pid = project["id"]

    completed = client.patch(
        f"{BASE}/{pid}", headers=env.user, json={"status": "completed"}
    )
    assert completed.status_code == 200, completed.text
    assert completed.json()["status"] == "completed"
    assert completed.json()["completed_at"] is not None

    reopened = client.patch(f"{BASE}/{pid}", headers=env.user, json={"status": "active"})
    assert reopened.status_code == 200
    assert reopened.json()["status"] == "active"
    assert reopened.json()["completed_at"] is None

    archived = client.patch(
        f"{BASE}/{pid}", headers=env.user, json={"status": "archived"}
    )
    assert archived.status_code == 200
    assert archived.json()["status"] == "archived"

    blocked = client.patch(
        f"{BASE}/{pid}", headers=env.user, json={"status": "active"}
    )
    assert blocked.status_code == 409
    assert _error_code(blocked) == "invalid_status_transition"
    assert blocked.json()["error"]["details"]["current"] == "archived"


def test_completed_at_requires_completed_status(
    env: ProjectEnv, client: TestClient
) -> None:
    project = _create_project(client, env.user)
    response = client.patch(
        f"{BASE}/{project['id']}",
        headers=env.user,
        json={"completed_at": datetime.now(UTC).isoformat()},
    )
    assert response.status_code == 422
    assert _error_code(response) == "completed_at_requires_completed_status"


def test_invalid_status_rejected(env: ProjectEnv, client: TestClient) -> None:
    project = _create_project(client, env.user)
    response = client.patch(
        f"{BASE}/{project['id']}", headers=env.user, json={"status": "on_fire"}
    )
    assert response.status_code == 422
    assert _error_code(response) == "validation_failed"

    listed = client.get(BASE, headers=env.user, params={"status": "on_fire"})
    assert listed.status_code == 422
    assert _error_code(listed) == "invalid_status"


# --------------------------------------------------------- 3. 里程碑 CRUD
def test_milestone_crud_and_order(env: ProjectEnv, client: TestClient) -> None:
    project = _create_project(client, env.user)
    pid = project["id"]

    first = _create_milestone(client, env.user, pid, title="需求评审")
    second = _create_milestone(
        client,
        env.user,
        pid,
        title="原型",
        target_date=datetime.now(UTC).isoformat(),
    )
    assert first["order"] == 0
    assert second["order"] == 1
    assert first["status"] == "pending"

    listed = client.get(f"{BASE}/{pid}/milestones", headers=env.user)
    assert listed.status_code == 200
    assert [row["title"] for row in listed.json()] == ["需求评审", "原型"]

    patched = client.patch(
        f"{BASE}/{pid}/milestones/{second['id']}",
        headers=env.user,
        json={"title": "高保真原型", "order": 5},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["title"] == "高保真原型"
    assert patched.json()["order"] == 5

    deleted = client.delete(f"{BASE}/{pid}/milestones/{first['id']}", headers=env.user)
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True
    remaining = client.get(f"{BASE}/{pid}/milestones", headers=env.user).json()
    assert [row["id"] for row in remaining] == [second["id"]]

    detail = client.get(f"{BASE}/{pid}", headers=env.user).json()
    assert detail["milestones_total"] == 1


def test_milestone_order_conflict(env: ProjectEnv, client: TestClient) -> None:
    project = _create_project(client, env.user)
    pid = project["id"]
    _create_milestone(client, env.user, pid, order=0)
    duplicate = client.post(
        f"{BASE}/{pid}/milestones",
        headers=env.user,
        json={"title": "重复序号", "order": 0},
    )
    assert duplicate.status_code == 409
    assert _error_code(duplicate) == "milestone_order_conflict"


# ------------------------------------------------------- 4. 完成 + E6 证据
def test_complete_milestone_writes_e6_evidence(
    env: ProjectEnv, client: TestClient
) -> None:
    project = _create_project(client, env.user)
    pid = project["id"]
    milestone = _create_milestone(client, env.user, pid, title="提交验收")

    response = client.post(
        f"{BASE}/{pid}/milestones/{milestone['id']}/complete",
        headers=env.user,
        json={
            "evidence_type": "E6",
            "step_records": {"passed": 9, "total": 10, "objective": True},
            "objective": True,
            "note": "沙箱判分",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    assert body["completed_at"] is not None
    evidence = body["evidence"]
    assert evidence["evidence_type"] == "E6"
    assert evidence["objective"] is True
    # 权重取 kernel 常量（E6 客观判分 0.85），不写死。
    assert evidence["evidence_weight"] == pytest.approx(0.85)
    assert evidence["step_records"] == {
        "passed": 9,
        "total": 10,
        "objective": True,
    }
    # E6 无法走 EvidenceEventStore，必须显式标注降级路径。
    assert evidence["attempt_event_id"] is None
    assert evidence["kernel_evidence_store"] == "not_supported:no_question"

    # 幂等：重复完成不覆盖首次证据与时间戳。
    again = client.post(
        f"{BASE}/{pid}/milestones/{milestone['id']}/complete",
        headers=env.user,
        json={"evidence_type": "E6", "step_records": {"passed": 0}},
    )
    assert again.status_code == 200
    assert again.json()["completed_at"] == body["completed_at"]
    assert again.json()["evidence"]["step_records"] == evidence["step_records"]


def test_complete_milestone_subjective_weight(
    env: ProjectEnv, client: TestClient
) -> None:
    project = _create_project(client, env.user)
    pid = project["id"]
    milestone = _create_milestone(client, env.user, pid, title="作品自评")
    response = client.post(
        f"{BASE}/{pid}/milestones/{milestone['id']}/complete",
        headers=env.user,
        json={"evidence_type": "E6", "objective": False},
    )
    assert response.status_code == 200, response.text
    assert response.json()["evidence"]["evidence_weight"] == pytest.approx(0.60)


def test_complete_milestone_rejects_other_evidence_types(
    env: ProjectEnv, client: TestClient
) -> None:
    project = _create_project(client, env.user)
    pid = project["id"]
    milestone = _create_milestone(client, env.user, pid)
    response = client.post(
        f"{BASE}/{pid}/milestones/{milestone['id']}/complete",
        headers=env.user,
        json={"evidence_type": "E1"},
    )
    assert response.status_code == 422
    assert _error_code(response) == "validation_failed"


def test_milestone_of_other_project_is_not_found(
    env: ProjectEnv, client: TestClient
) -> None:
    first = _create_project(client, env.user, title="项目一")
    second = _create_project(client, env.user, title="项目二")
    milestone = _create_milestone(client, env.user, first["id"])

    response = client.post(
        f"{BASE}/{second['id']}/milestones/{milestone['id']}/complete",
        headers=env.user,
        json={"evidence_type": "E6"},
    )
    assert response.status_code == 404
    assert _error_code(response) == "milestone_not_found"


# ------------------------------------------------------------ 5. 跨 space
def test_cross_space_isolation(env: ProjectEnv, client: TestClient) -> None:
    project = _create_project(client, env.user)
    pid = project["id"]

    # 同一个用户在另一个 space 里看不到 A 空间的项目。
    cross = client.get(f"{BASE}/{pid}", headers=env.user_in_other_space)
    assert cross.status_code == 404
    assert _error_code(cross) == "project_not_found"

    cross_patch = client.patch(
        f"{BASE}/{pid}",
        headers=env.user_in_other_space,
        json={"title": "越权改名"},
    )
    assert cross_patch.status_code == 404

    cross_list = client.get(BASE, headers=env.user_in_other_space)
    assert cross_list.status_code == 200
    assert cross_list.json()["total"] == 0

    milestone = _create_milestone(client, env.user, pid)
    cross_milestone = client.get(
        f"{BASE}/{pid}/milestones", headers=env.user_in_other_space
    )
    assert cross_milestone.status_code == 404

    cross_complete = client.post(
        f"{BASE}/{pid}/milestones/{milestone['id']}/complete",
        headers=env.user_in_other_space,
        json={"evidence_type": "E6"},
    )
    assert cross_complete.status_code == 404


def test_same_space_non_owner_is_isolated(
    env: ProjectEnv, client: TestClient
) -> None:
    project = _create_project(client, env.user)
    response = client.get(f"{BASE}/{project['id']}", headers=env.other)
    assert response.status_code == 404
    blocked = client.delete(f"{BASE}/{project['id']}", headers=env.other)
    assert blocked.status_code == 404
    # admin 例外：可见并可管理同一 space 内的项目。
    assert client.get(f"{BASE}/{project['id']}", headers=env.admin).status_code == 200
    assert (
        client.patch(
            f"{BASE}/{project['id']}", headers=env.admin, json={"title": "admin 改名"}
        ).status_code
        == 200
    )


def test_requires_space_and_user(env: ProjectEnv, client: TestClient) -> None:
    no_space = client.get(BASE, headers={"X-User-Id": str(env.user_id)})
    assert no_space.status_code == 401
    assert _error_code(no_space) == "space_required"

    no_user = client.post(
        BASE,
        headers={"X-Space-Id": str(env.space_id)},
        json={"title": "匿名项目"},
    )
    assert no_user.status_code == 401
    assert _error_code(no_user) == "user_required"


# ------------------------------------------------------------ 6. summary
def test_project_summary(env: ProjectEnv, client: TestClient) -> None:
    project = _create_project(client, env.user, title="有进度的项目")
    pid = project["id"]
    first = _create_milestone(client, env.user, pid, title="需求")
    _create_milestone(client, env.user, pid, title="开发")
    _create_milestone(client, env.user, pid, title="验收")
    client.post(
        f"{BASE}/{pid}/milestones/{first['id']}/complete",
        headers=env.user,
        json={"evidence_type": "E6", "step_records": {"done": True}},
    )

    response = client.get(f"{BASE}/{pid}/summary", headers=env.user)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["milestones_total"] == 3
    assert body["milestones_completed"] == 1
    assert body["milestones_pending"] == 2
    assert body["progress"] == pytest.approx(1 / 3, rel=1e-3)
    assert body["evidence_counts"] == {"E6": 1}
    assert body["last_milestone_completed_at"] is not None
    assert body["next_milestone"]["title"] == "开发"

    empty = client.get(f"{BASE}/{project['id']}/summary", headers=env.other)
    assert empty.status_code == 404


def test_summary_evidence_counts_multiple(
    env: ProjectEnv, client: TestClient
) -> None:
    project = _create_project(client, env.user)
    pid = project["id"]
    for index in range(2):
        milestone = _create_milestone(client, env.user, pid, title=f"m{index}")
        client.post(
            f"{BASE}/{pid}/milestones/{milestone['id']}/complete",
            headers=env.user,
            json={"evidence_type": "E6"},
        )
    summary = client.get(f"{BASE}/{pid}/summary", headers=env.user).json()
    assert summary["milestones_completed"] == 2
    assert summary["progress"] == pytest.approx(1.0)
    assert summary["evidence_counts"] == {"E6": 2}


# --------------------------------------------------------- 7. 删除 + 校验
def test_delete_project_cascades_milestones(
    env: ProjectEnv, client: TestClient, app
) -> None:  # noqa: ANN001
    project = _create_project(client, env.user)
    pid = project["id"]
    milestone = _create_milestone(client, env.user, pid)

    response = client.delete(f"{BASE}/{pid}", headers=env.user)
    assert response.status_code == 200
    assert response.json() == {"deleted": True, "id": pid}

    assert client.get(f"{BASE}/{pid}", headers=env.user).status_code == 404
    assert client.get(f"{BASE}/{pid}/milestones", headers=env.user).status_code == 404

    async def _check() -> tuple[int, int]:
        async with app.state.db.session() as session:
            projects = (
                (await session.execute(select(Project).where(Project.id == UUID(pid))))
                .scalars()
                .all()
            )
            milestones = (
                (
                    await session.execute(
                        select(ProjectMilestone).where(
                            ProjectMilestone.id == UUID(milestone["id"])
                        )
                    )
                )
                .scalars()
                .all()
            )
            return len(projects), len(milestones)

    assert _run(_check()) == (0, 0)


def test_title_and_url_validation(env: ProjectEnv, client: TestClient) -> None:
    empty_title = client.post(BASE, headers=env.user, json={"title": "   "})
    assert empty_title.status_code == 422

    bad_url = client.post(
        BASE,
        headers=env.user,
        json={"title": "项目", "github_url": "file:///etc/passwd"},
    )
    assert bad_url.status_code == 422

    unknown_field = client.post(
        BASE, headers=env.user, json={"title": "项目", "owner": "hacker"}
    )
    assert unknown_field.status_code == 422


# ------------------------------------------------- 8. 契约层（跨模块只读）
def test_contract_get_summary_is_read_only_and_scoped(
    env: ProjectEnv, client: TestClient, app
) -> None:  # noqa: ANN001
    from app.kernel.contracts.context import RequestContext

    project = _create_project(client, env.user)
    service = app.state.services.get(ProjectsService, requester="test")
    assert isinstance(service, SqlProjectsService)

    ctx = RequestContext(
        user_id=env.user_id,
        space_id=env.space_id,
        role="student",
        request_id="t1",
        trace_id="t1",
    )
    view = _run(service.get_summary(ctx, UUID(project["id"])))
    assert view is not None
    assert view.project_id == UUID(project["id"])

    other_ctx = RequestContext(
        user_id=env.other_id,
        space_id=env.space_id,
        role="student",
        request_id="t2",
        trace_id="t2",
    )
    assert _run(service.get_summary(other_ctx, UUID(project["id"]))) is None

    with pytest.raises(NotFound):
        # 契约的主写路径只留 HTTP；service 层用 NotFound 表达不可见。
        _run(service.get_project(other_ctx, UUID(project["id"])))