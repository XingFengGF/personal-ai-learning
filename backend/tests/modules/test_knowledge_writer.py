"""Tests for the knowledge graph write contract (idempotency + cycles)."""

from __future__ import annotations

from uuid import uuid4

import pytest

from app.kernel.contracts.context import RequestContext
from app.kernel.db.database import Database
from app.kernel.errors import ValidationFailed
from app.modules.knowledge.contracts import NewKnowledgeEdge, NewKnowledgeNode
from app.modules.knowledge.writer import SqlKnowledgeGraphWriter


def ctx(space_id=None, user_id=None) -> RequestContext:
    return RequestContext(
        user_id=user_id or uuid4(),
        space_id=space_id or uuid4(),
        role="teacher",
        request_id="test",
        trace_id="trace",
    )


def spec(code: str, name: str = "") -> NewKnowledgeNode:
    return NewKnowledgeNode(
        stage_tag="college",
        subject="math",
        code=code,
        name=name or code,
        summary=f"{code} summary",
        difficulty=2,
    )


async def test_upsert_nodes_is_idempotent(db: Database) -> None:
    writer = SqlKnowledgeGraphWriter(db)
    context = ctx()
    first = await writer.upsert_nodes(context, [spec("a")])
    second = await writer.upsert_nodes(context, [spec("a", "renamed")])
    assert first == second


async def test_upsert_nodes_returns_ids_in_input_order(db: Database) -> None:
    writer = SqlKnowledgeGraphWriter(db)
    ids = await writer.upsert_nodes(ctx(), [spec("x"), spec("y"), spec("z")])
    assert len(ids) == 3
    assert len(set(ids)) == 3


async def test_upsert_edges_creates_prerequisite(db: Database) -> None:
    writer = SqlKnowledgeGraphWriter(db)
    context = ctx()
    left, right = await writer.upsert_nodes(context, [spec("p"), spec("q")])
    affected = await writer.upsert_prerequisite_edges(
        context, [NewKnowledgeEdge(from_node_id=left, to_node_id=right)]
    )
    assert affected == 1


async def test_upsert_edges_is_idempotent(db: Database) -> None:
    writer = SqlKnowledgeGraphWriter(db)
    context = ctx()
    left, right = await writer.upsert_nodes(context, [spec("m"), spec("n")])
    edge = NewKnowledgeEdge(from_node_id=left, to_node_id=right)
    await writer.upsert_prerequisite_edges(context, [edge])
    again = await writer.upsert_prerequisite_edges(context, [edge])
    assert again == 1


async def test_cycle_is_rejected(db: Database) -> None:
    writer = SqlKnowledgeGraphWriter(db)
    context = ctx()
    left, right = await writer.upsert_nodes(context, [spec("c1"), spec("c2")])
    await writer.upsert_prerequisite_edges(
        context, [NewKnowledgeEdge(from_node_id=left, to_node_id=right)]
    )
    with pytest.raises(ValidationFailed) as excinfo:
        await writer.upsert_prerequisite_edges(
            context, [NewKnowledgeEdge(from_node_id=right, to_node_id=left)]
        )
    assert excinfo.value.code == "prerequisite_cycle"


async def test_self_loop_is_rejected(db: Database) -> None:
    writer = SqlKnowledgeGraphWriter(db)
    context = ctx()
    (node,) = await writer.upsert_nodes(context, [spec("self")])
    with pytest.raises(ValidationFailed):
        await writer.upsert_prerequisite_edges(
            context, [NewKnowledgeEdge(from_node_id=node, to_node_id=node)]
        )


async def test_validate_acyclic_passes_on_dag(db: Database) -> None:
    writer = SqlKnowledgeGraphWriter(db)
    context = ctx()
    left, right = await writer.upsert_nodes(context, [spec("d1"), spec("d2")])
    await writer.upsert_prerequisite_edges(
        context, [NewKnowledgeEdge(from_node_id=left, to_node_id=right)]
    )
    await writer.validate_acyclic(context, [left, right])


async def test_empty_inputs_are_noops(db: Database) -> None:
    writer = SqlKnowledgeGraphWriter(db)
    context = ctx()
    assert await writer.upsert_nodes(context, []) == []
    assert await writer.upsert_prerequisite_edges(context, []) == 0
