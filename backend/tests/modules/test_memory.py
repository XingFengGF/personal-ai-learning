"""``memory`` 模块测试（证据强约束 + 幂等 + 账号级隔离 + 证据回查）。

覆盖任务书要求的 6 类：无证据拒绝、假 id 拒绝、合法创建、归档、列表隔离、
sources 返回、幂等；另加越权引用、跨 space 连续性与 DDL 兜底，共 16 条。

证据事件按 ``attempts.models.AttemptEvent`` 直接种子（本模块只读，不写
``attempt_events``）；身份按 ``test_questions.py`` 的方式种 identity 表。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.kernel.db.base import Base
from app.modules.memory.contracts import MemoryService
from app.modules.memory.models import ATTEMPT_EVENTS_READ, UserMemoryFact
from app.modules.memory.service import SqlMemoryService

BASE = "/api/v1/memory"


# --------------------------------------------------------------------- helpers
def _run(coro):  # noqa: ANN001
    return asyncio.run(coro)


def _headers(user_id: UUID, space_id: UUID, role: str = "student") -> dict[str, str]:
    return {
        "X-User-Id": str(user_id),
        "X-Space-Id": str(space_id),
        "X-Role": role,
    }


def _error_code(response) -> str:  # noqa: ANN001
    return response.json()["error"]["code"]


@dataclass(slots=True)
class MemoryEnv:
    user_id: UUID
    other_id: UUID
    space_id: UUID
    other_space_id: UUID
    event_a1: UUID
    event_a2: UUID
    event_a_other_space: UUID
    event_b: UUID
    user: dict[str, str]
    other: dict[str, str]
    user_in_other_space: dict[str, str]


@pytest.fixture
def env(app) -> MemoryEnv:  # noqa: ANN001
    pytest.importorskip("app.modules.identity.contracts")
    from app.modules.attempts.models import AttemptEvent
    from app.modules.identity.models import Space, SpaceMembership, User

    user_id, other_id = uuid4(), uuid4()
    space_id, other_space_id = uuid4(), uuid4()
    joined = datetime.now(UTC)
    stage = next(iter(app.state.config.get(None, "stage_profiles")), "middle")

    def _event(
        owner: UUID,
        space: UUID,
        *,
        created_at: datetime,
        evidence_type: str = "E1",
        is_correct: bool = True,
    ) -> AttemptEvent:
        return AttemptEvent(
            attempt_id=uuid4(),
            space_id=space,
            user_id=owner,
            question_id=uuid4(),
            question_version=1,
            evidence_type=evidence_type,
            hint_level_used="L0",
            is_correct=is_correct,
            evidence_weight=1.0,
            client_attempt_id=uuid4(),
            knowledge_point_id=uuid4(),
            created_at=created_at,
        )

    now = datetime.now(UTC)
    events = [
        _event(user_id, space_id, created_at=now - timedelta(hours=2)),
        _event(
            user_id,
            space_id,
            created_at=now - timedelta(hours=1),
            evidence_type="E4",
            is_correct=False,
        ),
        # 同一账号在另一个 space 的证据：账号级记忆必须能引用它。
        _event(user_id, other_space_id, created_at=now - timedelta(minutes=30)),
        _event(other_id, space_id, created_at=now - timedelta(minutes=10)),
    ]

    async def _seed() -> None:
        async with app.state.db.session() as session:
            session.add_all(
                [
                    User(
                        id=user_id,
                        email=f"{user_id}@memory.test",
                        password_hash="x",
                        is_active=True,
                    ),
                    User(
                        id=other_id,
                        email=f"{other_id}@memory.test",
                        password_hash="x",
                        is_active=True,
                    ),
                    Space(
                        id=space_id,
                        name="记忆空间 A",
                        stage_tag=stage,
                        kind="individual",
                        owner_user_id=user_id,
                        status="active",
                    ),
                    Space(
                        id=other_space_id,
                        name="记忆空间 B",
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
                    SpaceMembership(
                        space_id=space_id,
                        user_id=other_id,
                        role="student",
                        status="active",
                        joined_at=joined,
                    ),
                    SpaceMembership(
                        space_id=other_space_id,
                        user_id=user_id,
                        role="owner",
                        status="active",
                        joined_at=joined,
                    ),
                    *events,
                ]
            )

    _run(_seed())
    return MemoryEnv(
        user_id=user_id,
        other_id=other_id,
        space_id=space_id,
        other_space_id=other_space_id,
        event_a1=events[0].attempt_id,
        event_a2=events[1].attempt_id,
        event_a_other_space=events[2].attempt_id,
        event_b=events[3].attempt_id,
        user=_headers(user_id, space_id),
        other=_headers(other_id, space_id),
        user_in_other_space=_headers(user_id, other_space_id),
    )


def _create(
    client: TestClient,
    headers: dict[str, str],
    **overrides: Any,
) -> Any:
    payload: dict[str, Any] = {
        "fact_type": "preference",
        "content": "喜欢通过动手项目学习",
        "confidence": 0.8,
    }
    payload.update(overrides)
    return client.post(f"{BASE}/facts", headers=headers, json=payload)


# --------------------------------------------------------- 1. 证据强约束
def test_create_rejects_empty_evidence(env: MemoryEnv, client: TestClient) -> None:
    response = _create(client, env.user, source_event_ids=[])
    assert response.status_code == 422
    assert _error_code(response) == "evidence_required"
    assert response.json()["error"]["details"]["reason"] == "empty_source_event_ids"


def test_create_rejects_missing_evidence_field(
    env: MemoryEnv, client: TestClient
) -> None:
    response = _create(client, env.user)
    assert response.status_code == 422
    assert _error_code(response) == "evidence_required"


def test_create_rejects_unknown_event_ids(
    env: MemoryEnv, client: TestClient
) -> None:
    fake = uuid4()
    response = _create(client, env.user, source_event_ids=[str(env.event_a1), str(fake)])
    assert response.status_code == 422
    assert _error_code(response) == "evidence_required"
    assert response.json()["error"]["details"]["missing"] == [str(fake)]


def test_create_rejects_other_users_evidence(
    env: MemoryEnv, client: TestClient
) -> None:
    response = _create(client, env.user, source_event_ids=[str(env.event_b)])
    assert response.status_code == 422
    assert _error_code(response) == "evidence_required"
    assert response.json()["error"]["details"]["reason"] == "foreign_source_event_ids"


def test_attempt_events_mirror_is_not_owned_by_memory() -> None:
    """只读镜像不能进 ``Base.metadata``（不能参与建表），也不能被写。"""

    assert ATTEMPT_EVENTS_READ.metadata is not Base.metadata
    assert "attempt_events" in Base.metadata.tables
    assert ATTEMPT_EVENTS_READ.metadata.tables["attempt_events"] is ATTEMPT_EVENTS_READ
    assert "user_memory_facts" in Base.metadata.tables


def test_source_event_ids_column_is_not_null() -> None:
    """DDL 兜底：``source_event_ids`` 必须 NOT NULL（PostgreSQL 会拒绝 SQL NULL）。

    SQLite 的 JSON 列会把 Python ``None`` 序列化成 JSON ``null`` 文本，所以这里
    断言表结构而不是插入行为——写入路径的强约束由 service 的 422 保证。
    """

    column = UserMemoryFact.__table__.c.source_event_ids
    assert column.nullable is False
    assert column.default is not None
    assert "source_event_ids" in UserMemoryFact.__table__.c


# --------------------------------------------------- 2. 合法创建 + 幂等
def test_create_and_get_fact(env: MemoryEnv, client: TestClient) -> None:
    response = _create(
        client,
        env.user,
        source_event_ids=[str(env.event_a1), str(env.event_a2)],
        confidence=0.9,
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["user_id"] == str(env.user_id)
    assert body["space_id"] == str(env.space_id)
    assert body["fact_type"] == "preference"
    assert body["status"] == "active"
    assert body["confidence"] == pytest.approx(0.9)
    assert body["source_event_ids"] == [str(env.event_a1), str(env.event_a2)]

    listed = client.get(f"{BASE}/facts", headers=env.user)
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["id"] == body["id"]


def test_create_is_idempotent(env: MemoryEnv, client: TestClient) -> None:
    payload = {"source_event_ids": [str(env.event_a1)]}
    first = _create(client, env.user, **payload)
    assert first.status_code == 201
    second = _create(client, env.user, **payload)
    assert second.status_code == 200, second.text
    assert second.json()["id"] == first.json()["id"]

    total = client.get(f"{BASE}/facts", headers=env.user).json()["total"]
    assert total == 1


def test_same_content_with_new_evidence_is_a_new_fact(
    env: MemoryEnv, client: TestClient
) -> None:
    first = _create(client, env.user, source_event_ids=[str(env.event_a1)])
    assert first.status_code == 201
    second = _create(
        client, env.user, source_event_ids=[str(env.event_a1), str(env.event_a2)]
    )
    assert second.status_code == 201
    assert second.json()["id"] != first.json()["id"]
    assert client.get(f"{BASE}/facts", headers=env.user).json()["total"] == 2


# ------------------------------------------------------------- 3. 归档
def test_archive_fact_is_idempotent(env: MemoryEnv, client: TestClient) -> None:
    fact = _create(client, env.user, source_event_ids=[str(env.event_a1)]).json()
    archived = client.post(f"{BASE}/facts/{fact['id']}/archive", headers=env.user)
    assert archived.status_code == 200, archived.text
    assert archived.json()["status"] == "archived"

    again = client.post(f"{BASE}/facts/{fact['id']}/archive", headers=env.user)
    assert again.status_code == 200
    assert again.json()["status"] == "archived"

    assert client.get(f"{BASE}/facts", headers=env.user).json()["total"] == 0
    archived_list = client.get(
        f"{BASE}/facts", headers=env.user, params={"status": "archived"}
    ).json()
    assert archived_list["total"] == 1
    assert archived_list["items"][0]["id"] == fact["id"]


# --------------------------------------------------------- 4. 账号级隔离
def test_list_is_account_scoped(env: MemoryEnv, client: TestClient) -> None:
    _create(client, env.user, content="我的偏好", source_event_ids=[str(env.event_a1)])
    _create(
        client,
        env.other,
        content="别人的偏好",
        source_event_ids=[str(env.event_b)],
    )

    mine = client.get(f"{BASE}/facts", headers=env.user).json()
    assert mine["total"] == 1
    assert mine["items"][0]["content"] == "我的偏好"

    theirs = client.get(f"{BASE}/facts", headers=env.other).json()
    assert theirs["total"] == 1
    assert theirs["items"][0]["content"] == "别人的偏好"


def test_memory_is_continuous_across_spaces(
    env: MemoryEnv, client: TestClient
) -> None:
    created = _create(
        client, env.user, source_event_ids=[str(env.event_a_other_space)]
    )
    assert created.status_code == 201, created.text

    # 换一个 space 读：账号级资源，不因切 space 而消失或复制。
    cross = client.get(f"{BASE}/facts", headers=env.user_in_other_space)
    assert cross.status_code == 200
    assert cross.json()["total"] == 1
    assert cross.json()["items"][0]["id"] == created.json()["id"]


def test_archive_other_users_fact_is_404(env: MemoryEnv, client: TestClient) -> None:
    fact = _create(client, env.other, source_event_ids=[str(env.event_b)]).json()
    response = client.post(f"{BASE}/facts/{fact['id']}/archive", headers=env.user)
    assert response.status_code == 404
    assert _error_code(response) == "memory_fact_not_found"


# -------------------------------------------------------- 5. sources 回查
def test_sources_returns_events(env: MemoryEnv, client: TestClient) -> None:
    fact = _create(
        client,
        env.user,
        source_event_ids=[str(env.event_a2), str(env.event_a1)],
    ).json()

    response = client.get(f"{BASE}/facts/{fact['id']}/sources", headers=env.user)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["fact_id"] == fact["id"]
    assert set(body["source_event_ids"]) == {str(env.event_a1), str(env.event_a2)}
    assert [event["attempt_id"] for event in body["events"]] == [
        str(env.event_a1),
        str(env.event_a2),
    ]
    assert {event["evidence_type"] for event in body["events"]} == {"E1", "E4"}
    assert body["events"][1]["is_correct"] is False


def test_sources_of_other_users_fact_is_404(
    env: MemoryEnv, client: TestClient
) -> None:
    fact = _create(client, env.other, source_event_ids=[str(env.event_b)]).json()
    response = client.get(f"{BASE}/facts/{fact['id']}/sources", headers=env.user)
    assert response.status_code == 404
    assert _error_code(response) == "memory_fact_not_found"


# ---------------------------------------------------------- 6. 校验与认证
def test_requires_user_identity(env: MemoryEnv, client: TestClient) -> None:
    response = client.post(
        f"{BASE}/facts",
        headers={"X-Space-Id": str(env.space_id)},
        json={
            "fact_type": "goal",
            "content": "匿名断言",
            "source_event_ids": [str(env.event_a1)],
        },
    )
    assert response.status_code == 401
    assert _error_code(response) == "user_required"


def test_invalid_fact_type_and_status(env: MemoryEnv, client: TestClient) -> None:
    bad_type = _create(client, env.user, fact_type="Not A Slug")
    assert bad_type.status_code == 422
    assert _error_code(bad_type) == "validation_failed"

    bad_status = client.get(f"{BASE}/facts", headers=env.user, params={"status": "deleted"})
    assert bad_status.status_code == 422
    assert _error_code(bad_status) == "invalid_status"

    bad_confidence = _create(
        client, env.user, confidence=1.5, source_event_ids=[str(env.event_a1)]
    )
    assert bad_confidence.status_code == 422


# ------------------------------------------------------- 7. 契约层（只读）
def test_contract_list_facts_is_read_only(env: MemoryEnv, client: TestClient, app) -> None:  # noqa: ANN001
    from app.kernel.contracts.context import RequestContext

    _create(client, env.user, source_event_ids=[str(env.event_a1)])
    service = app.state.services.get(MemoryService, requester="test")
    assert isinstance(service, SqlMemoryService)

    ctx = RequestContext(
        user_id=env.user_id,
        space_id=env.space_id,
        role="student",
        request_id="t1",
        trace_id="t1",
    )
    views = _run(service.list_fact_views(ctx))
    assert len(views) == 1
    assert views[0].fact_type == "preference"
    assert views[0].source_event_ids == (env.event_a1,)

    other_ctx = RequestContext(
        user_id=env.other_id,
        space_id=env.space_id,
        role="student",
        request_id="t2",
        trace_id="t2",
    )
    assert _run(service.list_fact_views(other_ctx)) == []