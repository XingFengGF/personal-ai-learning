"""Tests for the ``knowledge`` module: graph contract + HTTP surface.

The HTTP fixtures build a *minimal* application containing only this module so
the suite stays green even while sibling modules are being written in parallel.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.kernel.config.settings import Settings
from app.kernel.contracts.context import RequestContext
from app.kernel.db.database import Database
from app.kernel.errors import NotFound
from app.kernel.registry import ModuleRegistry
from app.main import create_app
from app.modules.knowledge.contracts import KnowledgeGraphService
from app.modules.knowledge.models import SpaceGraphOverride
from app.modules.knowledge.module import module as knowledge_module
from app.modules.knowledge.seed import seed
from app.modules.knowledge.service import (
    SqlKnowledgeGraphService,
    SqlKnowledgeStore,
)

BASE = "/api/v1/knowledge"
SPACE_ID = uuid4()
OTHER_SPACE_ID = uuid4()
USER_ID = uuid4()


def headers(role: str = "teacher", space_id: UUID = SPACE_ID) -> dict[str, str]:
    return {
        "X-User-Id": str(USER_ID),
        "X-Space-Id": str(space_id),
        "X-Role": role,
    }


def request_context(space_id: UUID = SPACE_ID, role: str = "teacher") -> RequestContext:
    return RequestContext(
        user_id=USER_ID,
        space_id=space_id,
        role=role,
        request_id="test-request",
        trace_id="test-trace",
    )


@pytest.fixture
def api_app(settings: Settings) -> Iterator[FastAPI]:
    """Application containing only the knowledge module."""

    registry = ModuleRegistry(specs=[knowledge_module])
    application = create_app(settings=settings, registry=registry)
    asyncio.run(application.state.db.create_all())
    try:
        yield application
    finally:
        asyncio.run(application.state.db.dispose())


@pytest.fixture
def api(api_app: FastAPI) -> Iterator[TestClient]:
    with TestClient(api_app) as client:
        yield client


def create_node(
    api: TestClient,
    *,
    code: str = "node-1",
    name: str = "测试知识点",
    stage_tag: str = "middle",
    subject: str = "math",
    parent_id: str | None = None,
    role: str = "teacher",
    **extra: Any,
) -> Any:
    payload: dict[str, Any] = {
        "stage_tag": stage_tag,
        "subject": subject,
        "code": code,
        "name": name,
        **extra,
    }
    if parent_id is not None:
        payload["parent_id"] = parent_id
    return api.post(f"{BASE}/nodes", json=payload, headers=headers(role))


def create_edge(
    api: TestClient,
    from_node_id: str,
    to_node_id: str,
    *,
    role: str = "teacher",
) -> Any:
    return api.post(
        f"{BASE}/edges",
        json={"from_node_id": from_node_id, "to_node_id": to_node_id},
        headers=headers(role),
    )


def insert_remove_override(
    database: Database,
    node_id: str,
    *,
    space_id: UUID = SPACE_ID,
) -> None:
    async def run() -> None:
        async with database.session() as session:
            session.add(
                SpaceGraphOverride(
                    space_id=space_id,
                    node_id=UUID(node_id),
                    override_type="remove",
                    payload={},
                )
            )

    asyncio.run(run())


# --------------------------------------------------------------------------
# Node CRUD
# --------------------------------------------------------------------------
def test_node_crud_roundtrip(api: TestClient) -> None:
    created = create_node(api, code="crud-1", name="原始名称")
    assert created.status_code == 201, created.text
    node_id = created.json()["id"]
    assert created.json()["metadata"] == {}
    assert created.json()["stage_tag"] == "middle"

    fetched = api.get(f"{BASE}/nodes/{node_id}", headers=headers())
    assert fetched.status_code == 200
    assert fetched.json()["name"] == "原始名称"

    listed = api.get(
        f"{BASE}/nodes",
        params={"stage_tag": "middle", "subject": "math"},
        headers=headers(),
    )
    assert listed.status_code == 200, listed.text
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["id"] == node_id

    patched = api.patch(
        f"{BASE}/nodes/{node_id}",
        json={"name": "改名后", "metadata": {"chapter": "7"}},
        headers=headers(),
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["name"] == "改名后"
    assert patched.json()["metadata"] == {"chapter": "7"}

    deleted = api.delete(f"{BASE}/nodes/{node_id}", headers=headers())
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True, "node_id": node_id}

    assert api.get(f"{BASE}/nodes/{node_id}", headers=headers()).status_code == 404
    assert (
        api.get(
            f"{BASE}/nodes/{uuid4()}", headers=headers()
        ).status_code
        == 404
    )


def test_duplicate_node_code_conflicts_but_other_stage_allowed(
    api: TestClient,
) -> None:
    assert create_node(api, code="dup-code").status_code == 201

    duplicate = create_node(api, code="dup-code")
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "duplicate_node_code"

    other_stage = create_node(
        api, code="dup-code", stage_tag="high", name="高中同名节点"
    )
    assert other_stage.status_code == 201, other_stage.text

    listed = api.get(
        f"{BASE}/nodes", params={"stage_tag": "high"}, headers=headers()
    )
    assert listed.json()["total"] == 1


def test_parent_and_children_listing(api: TestClient) -> None:
    parent = create_node(api, code="parent", name="父节点").json()
    for index in (1, 2):
        child = create_node(
            api,
            code=f"child-{index}",
            name=f"子节点{index}",
            parent_id=parent["id"],
        )
        assert child.status_code == 201, child.text
        assert child.json()["parent_id"] == parent["id"]

    children = api.get(
        f"{BASE}/nodes/{parent['id']}/children", headers=headers()
    )
    assert children.status_code == 200
    assert children.json()["total"] == 2

    filtered = api.get(
        f"{BASE}/nodes",
        params={"parent_id": parent["id"]},
        headers=headers(),
    )
    assert filtered.json()["total"] == 2


# --------------------------------------------------------------------------
# Edges
# --------------------------------------------------------------------------
def test_edge_self_loop_is_rejected_with_400(api: TestClient) -> None:
    node = create_node(api, code="loop-node").json()
    response = create_edge(api, node["id"], node["id"])
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "self_loop"


def test_duplicate_edge_conflicts_and_can_be_deleted(api: TestClient) -> None:
    first = create_node(api, code="edge-a").json()
    second = create_node(api, code="edge-b").json()

    created = create_edge(api, first["id"], second["id"])
    assert created.status_code == 201, created.text
    edge_id = created.json()["id"]

    duplicate = create_edge(api, first["id"], second["id"])
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "duplicate_edge"

    prerequisites = api.get(
        f"{BASE}/nodes/{second['id']}/prerequisites", headers=headers()
    )
    assert prerequisites.json()["prerequisite_ids"] == [first["id"]]

    deleted = api.delete(f"{BASE}/edges/{edge_id}", headers=headers())
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True

    after = api.get(
        f"{BASE}/nodes/{second['id']}/prerequisites", headers=headers()
    )
    assert after.json()["prerequisite_ids"] == []


# --------------------------------------------------------------------------
# Prerequisite closure
# --------------------------------------------------------------------------
def test_transitive_prerequisites_and_max_depth(api: TestClient) -> None:
    chain = [
        create_node(api, code=f"chain-{index}", name=f"链{index}").json()["id"]
        for index in range(1, 5)
    ]
    for index in range(3):
        assert create_edge(api, chain[index], chain[index + 1]).status_code == 201

    response = api.get(
        f"{BASE}/nodes/{chain[3]}/prerequisites",
        params={"max_depth": 3},
        headers=headers(),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["prerequisite_ids"] == [chain[2], chain[1], chain[0]]
    assert [node["id"] for node in body["nodes"]] == [
        chain[2],
        chain[1],
        chain[0],
    ]

    direct = api.get(
        f"{BASE}/nodes/{chain[3]}/prerequisites",
        params={"max_depth": 1},
        headers=headers(),
    )
    assert direct.json()["prerequisite_ids"] == [chain[2]]

    zero = api.get(
        f"{BASE}/nodes/{chain[3]}/prerequisites",
        params={"max_depth": 0},
        headers=headers(),
    )
    assert zero.json()["prerequisite_ids"] == []

    missing = api.get(
        f"{BASE}/nodes/{uuid4()}/prerequisites", headers=headers()
    )
    assert missing.status_code == 404


def test_prerequisite_cycle_does_not_hang(api: TestClient) -> None:
    first = create_node(api, code="cycle-a").json()
    second = create_node(api, code="cycle-b").json()
    assert create_edge(api, first["id"], second["id"]).status_code == 201
    assert create_edge(api, second["id"], first["id"]).status_code == 201

    response = api.get(
        f"{BASE}/nodes/{first['id']}/prerequisites",
        params={"max_depth": 8},
        headers=headers(),
    )
    assert response.status_code == 200, response.text
    # The start node is never reported as its own prerequisite.
    assert response.json()["prerequisite_ids"] == [second["id"]]


# --------------------------------------------------------------------------
# Space overrides and stage isolation
# --------------------------------------------------------------------------
def test_space_override_remove_hides_node(
    api: TestClient, api_app: FastAPI
) -> None:
    prerequisite = create_node(api, code="ov-prereq", name="被移除节点").json()
    dependent = create_node(api, code="ov-dependent", name="依赖节点").json()
    assert create_edge(api, prerequisite["id"], dependent["id"]).status_code == 201

    insert_remove_override(api_app.state.db, prerequisite["id"])

    assert (
        api.get(f"{BASE}/nodes/{prerequisite['id']}", headers=headers()).status_code
        == 404
    )
    listed = api.get(f"{BASE}/nodes", headers=headers())
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["id"] == dependent["id"]

    prerequisites = api.get(
        f"{BASE}/nodes/{dependent['id']}/prerequisites", headers=headers()
    )
    assert prerequisites.json()["prerequisite_ids"] == []

    service = api_app.state.services.get(KnowledgeGraphService, requester="test")
    hidden_space_ids = asyncio.run(
        service.node_ids_for_stage(request_context(), "middle")
    )
    assert hidden_space_ids == [UUID(dependent["id"])]

    other_space_ids = asyncio.run(
        service.node_ids_for_stage(request_context(OTHER_SPACE_ID), "middle")
    )
    assert {str(node_id) for node_id in other_space_ids} == {
        prerequisite["id"],
        dependent["id"],
    }


def test_stage_isolation(api: TestClient) -> None:
    middle = create_node(api, code="stage-middle", stage_tag="middle").json()
    high = create_node(api, code="stage-high", stage_tag="high").json()

    middle_list = api.get(
        f"{BASE}/nodes", params={"stage_tag": "middle"}, headers=headers()
    )
    assert [item["id"] for item in middle_list.json()["items"]] == [middle["id"]]

    high_list = api.get(
        f"{BASE}/nodes", params={"stage_tag": "high"}, headers=headers()
    )
    assert [item["id"] for item in high_list.json()["items"]] == [high["id"]]

    stats = api.get(f"{BASE}/graph/stats", headers=headers())
    assert stats.status_code == 200
    assert stats.json()["by_stage"] == {"high": 1, "middle": 1}


# --------------------------------------------------------------------------
# Capabilities
# --------------------------------------------------------------------------
def test_capability_link_is_unique(api: TestClient) -> None:
    capability = api.post(
        f"{BASE}/capabilities",
        json={"code": "cap.unique", "name": "运算求解", "layer": "skill"},
        headers=headers(),
    )
    assert capability.status_code == 201, capability.text
    capability_id = capability.json()["id"]

    question_id = str(uuid4())
    payload = {"question_id": question_id, "capability_id": capability_id}
    first = api.post(f"{BASE}/capabilities/links", json=payload, headers=headers())
    assert first.status_code == 201, first.text
    link_id = first.json()["id"]

    second = api.post(f"{BASE}/capabilities/links", json=payload, headers=headers())
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "duplicate_capability_link"

    listed = api.get(
        f"{BASE}/questions/{question_id}/capabilities", headers=headers()
    )
    assert listed.status_code == 200, listed.text
    items = listed.json()["items"]
    assert len(items) == 1
    assert items[0]["capability_code"] == "cap.unique"
    assert items[0]["layer"] == "skill"

    deleted = api.delete(
        f"{BASE}/capabilities/links/{link_id}", headers=headers()
    )
    assert deleted.status_code == 200
    assert (
        api.get(
            f"{BASE}/questions/{question_id}/capabilities", headers=headers()
        ).json()["items"]
        == []
    )


def test_capability_duplicate_code_and_layer_filter(api: TestClient) -> None:
    created = api.post(
        f"{BASE}/capabilities",
        json={"code": "cap.dup", "name": "概念", "layer": "knowledge"},
        headers=headers(),
    )
    assert created.status_code == 201, created.text

    duplicate = api.post(
        f"{BASE}/capabilities",
        json={"code": "cap.dup", "name": "重复", "layer": "knowledge"},
        headers=headers(),
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "duplicate_capability_code"

    filtered = api.get(
        f"{BASE}/capabilities", params={"layer": "knowledge"}, headers=headers()
    )
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 1
    assert filtered.json()["items"][0]["layer"] == "knowledge"

    other_layer = api.get(
        f"{BASE}/capabilities", params={"layer": "skill"}, headers=headers()
    )
    assert other_layer.json()["total"] == 0


# --------------------------------------------------------------------------
# Graph import / stats
# --------------------------------------------------------------------------
def _import_payload() -> dict[str, Any]:
    return {
        "stage_tag": "middle",
        "subject": "math",
        "graph_version": "test-graph-v1",
        "source_ref": "unit-test@v1",
        "nodes": [
            {"code": "imp-1", "name": "导入一", "ordinal": 10},
            {"code": "imp-2", "name": "导入二", "ordinal": 20},
            {"code": "imp-3", "name": "导入三", "ordinal": 30},
        ],
        "edges": [
            {"from_code": "imp-1", "to_code": "imp-2"},
            {"from_code": "imp-2", "to_code": "imp-3"},
        ],
    }


def test_graph_import_is_idempotent(api: TestClient) -> None:
    first = api.post(f"{BASE}/graph/import", json=_import_payload(), headers=headers())
    assert first.status_code == 200, first.text
    first_body = first.json()
    assert first_body["created"] == 3
    assert first_body["updated"] == 0
    assert first_body["edges_created"] == 2
    assert first_body["edges_skipped"] == 0

    second = api.post(
        f"{BASE}/graph/import", json=_import_payload(), headers=headers()
    )
    assert second.status_code == 200, second.text
    second_body = second.json()
    assert second_body["created"] == 0
    assert second_body["updated"] == 3
    assert second_body["edges_created"] == 0
    assert second_body["edges_skipped"] == 2
    assert second_body["nodes_total"] == 3
    assert second_body["edges_total"] == 2

    stats = api.get(f"{BASE}/graph/stats", headers=headers())
    assert stats.status_code == 200
    assert stats.json()["nodes"] == 3
    assert stats.json()["edges"] == 2
    assert stats.json()["by_relation"] == {"prerequisite": 2}


def test_graph_import_rejects_unknown_edge_code(api: TestClient) -> None:
    payload = {
        "stage_tag": "middle",
        "subject": "math",
        "nodes": [{"code": "only-one", "name": "唯一节点"}],
        "edges": [{"from_code": "only-one", "to_code": "ghost"}],
    }
    response = api.post(f"{BASE}/graph/import", json=payload, headers=headers())
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unknown_code"

    # The whole import runs in one transaction: the node created before the bad
    # edge must be rolled back.
    stats = api.get(f"{BASE}/graph/stats", headers=headers()).json()
    assert stats["nodes"] == 0
    assert stats["edges"] == 0


# --------------------------------------------------------------------------
# Authorization
# --------------------------------------------------------------------------
def test_non_teacher_cannot_write(api: TestClient) -> None:
    forbidden = create_node(api, code="denied", role="member")
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "write_requires_role"

    assert api.get(f"{BASE}/nodes", headers=headers("member")).status_code == 200

    allowed = create_node(api, code="allowed", role="owner")
    assert allowed.status_code == 201, allowed.text

    assert (
        api.post(
            f"{BASE}/capabilities",
            json={"code": "cap.denied", "name": "被拒", "layer": "knowledge"},
            headers=headers("student"),
        ).status_code
        == 403
    )


def test_requests_without_space_are_unauthorized(api: TestClient) -> None:
    assert api.get(f"{BASE}/nodes").status_code == 401


# --------------------------------------------------------------------------
# Service wiring and seed
# --------------------------------------------------------------------------
def test_startup_registers_graph_service(api_app: FastAPI) -> None:
    with TestClient(api_app):
        services = api_app.state.services
        assert services.has(KnowledgeGraphService)
        assert services.has(SqlKnowledgeStore)
        assert services.owner(KnowledgeGraphService) == "knowledge"
        service = services.get(KnowledgeGraphService, requester="test")
        assert isinstance(service, SqlKnowledgeGraphService)


async def test_service_get_node_applies_overrides(db: Database) -> None:
    store = SqlKnowledgeStore(db)
    graph = SqlKnowledgeGraphService(db)
    node = await store.create_node(
        {
            "stage_tag": "middle",
            "subject": "math",
            "code": "svc-node",
            "name": "服务层节点",
            "description": None,
            "parent_id": None,
            "source_ref": None,
            "license_ref": None,
            "graph_version": None,
            "ordinal": 0,
            "metadata": {},
        }
    )
    context = request_context()

    info = await graph.get_node(context, node["id"])
    assert info.code == "svc-node"
    assert info.stage_tag == "middle"
    assert await graph.prerequisite_ids(context, node["id"]) == []

    async with db.session() as session:
        session.add(
            SpaceGraphOverride(
                space_id=context.space_id,
                node_id=node["id"],
                override_type="remove",
                payload={},
            )
        )

    with pytest.raises(NotFound) as excinfo:
        await graph.get_node(context, node["id"])
    assert excinfo.value.code == "knowledge_node_hidden"
    assert await graph.node_ids_for_stage(context, "middle") == []


async def test_import_new_version_keeps_history_and_reads_by_version(
    db: Database,
) -> None:
    """A second ``graph_version`` adds rows; reads can pin either generation."""

    store = SqlKnowledgeStore(db)
    graph = SqlKnowledgeGraphService(db)
    context = request_context()
    base = {"stage_tag": "middle", "subject": "math"}

    v1 = {
        **base,
        "graph_version": "gv-1",
        "nodes": [
            {"code": "gv.a", "name": "A", "ordinal": 10},
            {"code": "gv.b", "name": "B", "ordinal": 20},
        ],
        "edges": [{"from_code": "gv.a", "to_code": "gv.b", "weight": 1.0}],
    }
    v2 = {
        **base,
        "graph_version": "gv-2",
        "nodes": [
            {"code": "gv.a", "name": "A", "ordinal": 10},
            {"code": "gv.b", "name": "B", "ordinal": 20},
        ],
        "edges": [],
    }

    first = await store.import_graph(v1)
    second = await store.import_graph(v2)
    assert (first["created"], first["edges_created"]) == (2, 1)
    assert (second["created"], second["updated"]) == (2, 0)
    assert (second["edges_created"], second["edges_skipped"]) == (0, 0)

    stats = await store.stats()
    assert (stats["nodes"], stats["edges"]) == (4, 1)

    nodes_v1, _ = await store.list_nodes(
        stage_tag="middle", graph_version="gv-1", limit=50
    )
    nodes_v2, _ = await store.list_nodes(
        stage_tag="middle", graph_version="gv-2", limit=50
    )
    assert {item["graph_version"] for item in nodes_v1} == {"gv-1"}
    assert {item["graph_version"] for item in nodes_v2} == {"gv-2"}
    assert all(
        item["metadata"]["previous_graph_versions"] == ["gv-1"]
        for item in nodes_v2
    )

    ids_v1 = {item["id"] for item in nodes_v1}
    ids_v2 = {item["id"] for item in nodes_v2}
    assert ids_v1.isdisjoint(ids_v2)

    # Default = newest generation (v2 has no edges), explicit = old graph.
    assert set(
        await graph.node_ids_for_stage(context, "middle", subject="math")
    ) == ids_v2
    assert set(
        await graph.node_ids_for_stage(
            context, "middle", subject="math", graph_version="gv-1"
        )
    ) == ids_v1

    b_v1 = next(item for item in nodes_v1 if item["code"] == "gv.b")
    a_v1 = next(item for item in nodes_v1 if item["code"] == "gv.a")
    b_v2 = next(item for item in nodes_v2 if item["code"] == "gv.b")
    assert await graph.prerequisite_ids(context, b_v2["id"], max_depth=2) == []
    assert await graph.prerequisite_ids(
        context, b_v1["id"], graph_version="gv-1", max_depth=2
    ) == [a_v1["id"]]


async def test_seed_is_idempotent(db: Database) -> None:
    first = await seed(db)
    assert (first["nodes"], first["edges"], first["capabilities"]) == (10, 10, 5)
    assert first["created"] == 10
    assert first["capabilities_created"] == 5

    second = await seed(db)
    assert (second["nodes"], second["edges"], second["capabilities"]) == (10, 10, 5)
    assert second["created"] == 0
    assert second["updated"] == 10
    assert second["edges_created"] == 0
    assert second["edges_skipped"] == 10
    assert second["capabilities_created"] == 0

    stats = await SqlKnowledgeStore(db).stats()
    assert stats["nodes"] == 10
    assert stats["edges"] == 10
    assert stats["capabilities"] == 5
    assert stats["by_layer"] == {
        "composite": 1,
        "generic_cognitive": 1,
        "knowledge": 1,
        "skill": 1,
        "subject": 1,
    }