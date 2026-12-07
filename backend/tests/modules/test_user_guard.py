"""回归：写接口必须有用户主体（kernel ``require_user`` 统一收口）。

审计发现的三类问题，本文件各用 HTTP 级用例钉住：

1. ``ingestion`` 写接口此前只挂 ``space_guard``：只有 ``X-Space-Id`` 的调用会
   静默落库为 ``user_id=NULL`` 的匿名文档/匿名解析任务；
2. ``planning`` 写接口缺 user 时抛 ``422 identity_required``，语义应为 ``401
   user_required``；
3. ``tutor`` 的 ``PUT /llm/config`` 与 ``platform`` 的管理写接口只校验 role，
   不带 user 也能写。

另外两类用例固定住边界：

* 依赖顺序：先 ``space_guard``（无 space → ``space_required``），后 user 校验
  （有 space 无 user → ``user_required``）；
* 读接口不因本次收口新增 401/行为漂移。
"""

from __future__ import annotations

import asyncio
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from app.modules.ingestion.models import ParseTask, SourceDocument

BASE_INGESTION = "/api/v1/ingestion"
BASE_PLANNING = "/api/v1/planning"
BASE_TUTOR = "/api/v1/tutor"
BASE_PLATFORM = "/api/v1/platform"


# --------------------------------------------------------------------- helpers
def space_headers(space_id: UUID, *, role: str = "owner") -> dict[str, str]:
    """只有 space（审计里的匿名调用者）：故意不带 ``X-User-Id``。"""

    return {"X-Space-Id": str(space_id), "X-Role": role}


def user_headers(
    space_id: UUID,
    *,
    user_id: UUID | None = None,
    role: str = "owner",
) -> dict[str, str]:
    return {
        "X-Space-Id": str(space_id),
        "X-User-Id": str(user_id or uuid4()),
        "X-Role": role,
    }


def error_code(response: Any) -> str:
    return response.json()["error"]["code"]


def run(coro: Any) -> Any:
    """同步测试里跑一次异步 DB 查询（NullPool 引擎可安全复用）。"""

    return asyncio.run(coro)


def count_scalar(app: Any, statement: Any) -> int:
    async def _do() -> int:
        async with app.state.db.session() as session:
            return int(await session.scalar(statement) or 0)

    return run(_do())


def document_count(app: Any, space_id: UUID) -> int:
    return count_scalar(
        app,
        select(func.count(SourceDocument.id)).where(
            SourceDocument.space_id == space_id
        ),
    )


def anonymous_document_count(app: Any) -> int:
    return count_scalar(
        app,
        select(func.count(SourceDocument.id)).where(
            SourceDocument.user_id.is_(None)
        ),
    )


def task_count_for_document(app: Any, document_id: str) -> int:
    return count_scalar(
        app,
        select(func.count(ParseTask.id)).where(
            ParseTask.document_id == UUID(document_id)
        ),
    )


def anonymous_task_count(app: Any) -> int:
    return count_scalar(
        app, select(func.count(ParseTask.id)).where(ParseTask.user_id.is_(None))
    )


def doc_payload(text: str, name: str = "doc.md") -> dict[str, str]:
    import base64

    return {
        "name": name,
        "mime": "text/markdown",
        "content_base64": base64.b64encode(text.encode("utf-8")).decode("ascii"),
    }


def create_document(client: Any, space_id: UUID, headers: dict[str, str], text: str) -> str:
    created = client.post(
        f"{BASE_INGESTION}/documents",
        json=doc_payload(text),
        headers=headers,
    )
    assert created.status_code == 201, created.text
    payload = created.json()
    assert payload["user_id"] == headers["X-User-Id"]
    return str(payload["id"])


# ------------------------------------------------------- ingestion（匿名落库）
def test_ingestion_create_document_without_user_is_401_and_writes_nothing(
    client, app
) -> None:
    space_id = uuid4()
    response = client.post(
        f"{BASE_INGESTION}/documents",
        json=doc_payload("匿名文档不应落库"),
        headers=space_headers(space_id),
    )

    assert response.status_code == 401, response.text
    assert error_code(response) == "user_required"
    # 关键回归：既没有该 space 的文档行，也没有任何 user_id=NULL 的匿名行。
    assert document_count(app, space_id) == 0
    assert anonymous_document_count(app) == 0


def test_ingestion_submit_parse_without_user_is_401_and_creates_no_task(
    client, app
) -> None:
    space_id = uuid4()
    document_id = create_document(
        client, space_id, user_headers(space_id), "待解析的文档正文"
    )

    response = client.post(
        f"{BASE_INGESTION}/documents/{document_id}/parse",
        json={},
        headers=space_headers(space_id),
    )

    assert response.status_code == 401, response.text
    assert error_code(response) == "user_required"
    assert task_count_for_document(app, document_id) == 0
    assert anonymous_task_count(app) == 0


def test_ingestion_retry_parse_task_without_user_is_401(client, app) -> None:
    space_id = uuid4()
    headers = user_headers(space_id)
    document_id = create_document(client, space_id, headers, "重试任务正文")

    submitted = client.post(
        f"{BASE_INGESTION}/documents/{document_id}/parse",
        json={},
        headers=headers,
    )
    assert submitted.status_code == 202, submitted.text
    task_id = submitted.json()["task_id"]

    response = client.post(
        f"{BASE_INGESTION}/parse-tasks/{task_id}/retry",
        headers=space_headers(space_id),
    )

    assert response.status_code == 401, response.text
    assert error_code(response) == "user_required"
    assert anonymous_task_count(app) == 0


def test_ingestion_embed_chunk_without_user_is_401(client) -> None:
    response = client.post(
        f"{BASE_INGESTION}/chunks/{uuid4()}/embed",
        headers=space_headers(uuid4()),
    )

    assert response.status_code == 401, response.text
    assert error_code(response) == "user_required"


# ------------------------------------------------------------- 依赖顺序（401 阶梯）
def test_guard_order_is_space_required_then_user_required(client) -> None:
    no_space = client.post(
        f"{BASE_INGESTION}/documents",
        json=doc_payload("无 space"),
        headers={"X-Role": "owner"},
    )
    assert no_space.status_code == 401, no_space.text
    assert error_code(no_space) == "space_required"

    with_space = client.post(
        f"{BASE_INGESTION}/documents",
        json=doc_payload("有 space 无 user"),
        headers=space_headers(uuid4()),
    )
    assert with_space.status_code == 401, with_space.text
    assert error_code(with_space) == "user_required"


# -------------------------------------------------------------- planning 写接口
PLANNING_WRITE_CALLS: list[tuple[str, str, dict[str, Any]]] = [
    ("POST", "/goals", {"title": "匿名目标"}),
    ("PATCH", f"/goals/{uuid4()}", {"title": "改名"}),
    ("POST", f"/goals/{uuid4()}/archive", {}),
    ("POST", "/plans", {"title": "匿名计划"}),
    ("PATCH", f"/plans/{uuid4()}", {"title": "改名"}),
    ("POST", f"/plans/{uuid4()}/archive", {}),
    ("POST", "/tasks", {"title": "匿名任务"}),
    ("PATCH", f"/tasks/{uuid4()}", {"title": "改名"}),
    ("POST", f"/tasks/{uuid4()}/complete", {}),
    ("POST", f"/tasks/{uuid4()}/postpone", {}),
    ("POST", "/capacity/allocate", {}),
    ("POST", "/schedule/review", {"knowledge_point_id": str(uuid4())}),
    ("POST", "/selection/next", {"task_type": "new"}),
]


@pytest.mark.parametrize(("method", "path", "body"), PLANNING_WRITE_CALLS)
def test_planning_write_without_user_is_401_not_422(
    client, method: str, path: str, body: dict[str, Any]
) -> None:
    response = client.request(
        method,
        f"{BASE_PLANNING}{path}",
        json=body,
        headers=space_headers(uuid4()),
    )

    assert response.status_code == 401, response.text
    assert error_code(response) == "user_required"
    # 审计前这里是 422 identity_required；语义已改为“未认证”。
    assert response.status_code != 422


# ------------------------------------------------------------------ tutor 写接口
TUTOR_WRITE_CALLS: list[tuple[str, str, dict[str, Any]]] = [
    ("POST", "/sessions", {}),
    ("POST", f"/sessions/{uuid4()}/turn", {"message": "匿名提问"}),
    ("POST", f"/sessions/{uuid4()}/hint/accept", {}),
    ("POST", f"/sessions/{uuid4()}/hint/decline", {}),
    ("POST", f"/sessions/{uuid4()}/pause", {}),
    ("POST", f"/sessions/{uuid4()}/solution", {}),
    ("POST", f"/sessions/{uuid4()}/rubric", {"self_explanation": "匿名自述"}),
    ("PUT", "/llm/config", {"model_alias": "tutor_main"}),
]


@pytest.mark.parametrize(("method", "path", "body"), TUTOR_WRITE_CALLS)
def test_tutor_write_without_user_is_401(
    client, method: str, path: str, body: dict[str, Any]
) -> None:
    response = client.request(
        method,
        f"{BASE_TUTOR}{path}",
        json=body,
        headers=space_headers(uuid4()),
    )

    assert response.status_code == 401, response.text
    assert error_code(response) == "user_required"


def test_tutor_llm_config_keeps_admin_check_after_user_check(client) -> None:
    space_id = uuid4()
    no_user = client.put(
        f"{BASE_TUTOR}/llm/config",
        json={"model_alias": "tutor_main"},
        headers=space_headers(space_id, role="owner"),
    )
    assert no_user.status_code == 401, no_user.text
    assert error_code(no_user) == "user_required"

    # 有 user、非 admin：原有 403 admin_required 保持不变。
    non_admin = client.put(
        f"{BASE_TUTOR}/llm/config",
        json={"model_alias": "tutor_main"},
        headers=user_headers(space_id, role="member"),
    )
    assert non_admin.status_code == 403, non_admin.text
    assert error_code(non_admin) == "admin_required"


# --------------------------------------------------------------- platform 写接口
PLATFORM_ADMIN_WRITES: list[tuple[str, str, dict[str, Any] | None]] = [
    ("PUT", "/config/tutor", {"value": {"max_hint_level": 3}}),
    ("POST", "/config/rollback/1", None),
    ("POST", "/killswitch", {"level": "global", "enabled": True}),
    ("POST", "/tools/invoke", {"tool_name": "record_note", "intent": "demo"}),
    ("POST", "/growth/snapshots/rebuild?period_type=week", None),
]


@pytest.mark.parametrize(("method", "path", "body"), PLATFORM_ADMIN_WRITES)
def test_platform_admin_write_without_user_is_401(
    client, method: str, path: str, body: dict[str, Any] | None
) -> None:
    # role=admin 也不够：admin 写接口必须先有用户主体。
    response = client.request(
        method,
        f"{BASE_PLATFORM}{path}",
        json=body,
        headers=space_headers(uuid4(), role="admin"),
    )

    assert response.status_code == 401, response.text
    assert error_code(response) == "user_required"


def test_platform_killswitch_write_without_user_is_401(client) -> None:
    space_id = uuid4()
    response = client.post(
        f"{BASE_PLATFORM}/killswitch",
        json={"level": "global", "enabled": True},
        headers=space_headers(space_id, role="admin"),
    )
    assert response.status_code == 401, response.text
    assert error_code(response) == "user_required"

    # 有 user、role 不是 admin：原有 403 admin_required 保持不变。
    non_admin = client.post(
        f"{BASE_PLATFORM}/killswitch",
        json={"level": "global", "enabled": True},
        headers=user_headers(space_id, role="member"),
    )
    assert non_admin.status_code == 403, non_admin.text
    assert error_code(non_admin) == "admin_required"


def test_platform_member_write_without_user_is_401(client) -> None:
    """confirmations / pii 调试写接口不是 admin-only，但同样需要用户主体。"""

    space_id = uuid4()
    created = client.post(
        f"{BASE_PLATFORM}/confirmations",
        json={"kind": "other", "payload": {"tool": "record_note"}},
        headers=space_headers(space_id, role="member"),
    )
    assert created.status_code == 401, created.text
    assert error_code(created) == "user_required"

    scrubbed = client.post(
        f"{BASE_PLATFORM}/pii/scrub",
        json={"text": "手机 13700001111"},
        headers=space_headers(space_id, role="member"),
    )
    assert scrubbed.status_code == 401, scrubbed.text
    assert error_code(scrubbed) == "user_required"


# ------------------------------------------------------------------- 正常写路径
def test_writes_succeed_with_user_space_and_role(client) -> None:
    space_id = uuid4()
    owner = user_headers(space_id, role="owner")

    document = client.post(
        f"{BASE_INGESTION}/documents",
        json=doc_payload("正常写入的文档"),
        headers=owner,
    )
    assert document.status_code == 201, document.text
    document_id = document.json()["id"]

    parsed = client.post(
        f"{BASE_INGESTION}/documents/{document_id}/parse",
        json={},
        headers=owner,
    )
    assert parsed.status_code == 202, parsed.text

    goal = client.post(
        f"{BASE_PLANNING}/goals",
        json={"title": "正常目标"},
        headers=owner,
    )
    assert goal.status_code == 201, goal.text

    config = client.put(
        f"{BASE_TUTOR}/llm/config",
        json={"model_alias": "tutor_main"},
        headers=owner,
    )
    assert config.status_code == 200, config.text

    killswitch = client.post(
        f"{BASE_PLATFORM}/killswitch",
        json={"level": "global", "enabled": False},
        headers=user_headers(space_id, role="admin"),
    )
    assert killswitch.status_code == 200, killswitch.text


# ------------------------------------------------------------------ 读接口不变
def test_reads_without_user_keep_previous_behaviour(client) -> None:
    space_id = uuid4()
    member_only_space = space_headers(space_id, role="member")

    assert (
        client.get(
            f"{BASE_INGESTION}/documents", headers=member_only_space
        ).status_code
        == 200
    )
    assert (
        client.get(
            f"{BASE_INGESTION}/parse-tasks", headers=member_only_space
        ).status_code
        == 200
    )
    assert (
        client.get(
            f"{BASE_INGESTION}/parse/config", headers=member_only_space
        ).status_code
        == 200
    )
    # retrieval/search 是 POST 但语义是读：不强制 user。
    searched = client.post(
        f"{BASE_INGESTION}/retrieval/search",
        json={"query": "读接口"},
        headers=member_only_space,
    )
    assert searched.status_code == 200, searched.text

    assert client.get(f"{BASE_PLANNING}/ping", headers=member_only_space).status_code == 200
    assert (
        client.get(
            f"{BASE_PLANNING}/aqse/config", headers=member_only_space
        ).status_code
        == 200
    )
    # 读接口保持原样：planning 的读路径仍由 service 层抛 422 identity_required，
    # 没有被本次收口改成 401（写接口才走 require_user）。
    for path in ("/goals", "/plans", "/tasks", "/capacity/today"):
        read = client.get(f"{BASE_PLANNING}{path}", headers=member_only_space)
        assert read.status_code == 422, (path, read.text)
        assert error_code(read) == "identity_required", path

    assert (
        client.get(
            f"{BASE_PLATFORM}/killswitch", headers=member_only_space
        ).status_code
        == 200
    )
    assert (
        client.get(f"{BASE_TUTOR}/llm/models", headers=member_only_space).status_code
        == 200
    )
    # 例外（2026-12-07, N3）：tutor 的**会话**读接口要求 user 主体——会话属于
    # 个人数据，只带 space 的调用现在得到 401 user_required，不再能读同空间他人
    # 会话；见 test_tutor.py::TestTutorAPI::test_session_reads_are_scoped_to_the_owner。
    # 本用例的「读接口不变」只针对空间级配置/目录类读接口。
    # admin 读接口按 identity 的 ``users.platform_role`` 判权：只有 space、没有
    # user 身份时无法解析 platform_role，因此 403 admin_required（不再回落到
    # JWT 的 role claim —— identity 只签 space 角色，claim 不是权威来源）。
    versions = client.get(
        f"{BASE_PLATFORM}/config/versions",
        headers=space_headers(space_id, role="admin"),
    )
    assert versions.status_code == 403, versions.text
    assert error_code(versions) == "admin_required"