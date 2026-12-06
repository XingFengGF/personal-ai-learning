"""SQL implementation of the knowledge graph write contract.

Only this module may write ``knowledge_nodes`` / ``knowledge_edges``. Other
modules build curricula through :class:`KnowledgeGraphWriter` so the module
boundary and the space isolation rules stay in one place.
"""

from __future__ import annotations

from typing import Sequence
from uuid import UUID, uuid4

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.kernel.contracts.context import RequestContext
from app.kernel.db.database import Database
from app.kernel.errors import ValidationFailed
from app.modules.knowledge.contracts import (
    KnowledgeGraphWriter,
    NewKnowledgeEdge,
    NewKnowledgeNode,
)
from app.modules.knowledge.graph_algo import CycleDetected, detect_cycles
from app.modules.knowledge.models import KnowledgeEdge, KnowledgeNode

PREREQUISITE = "prerequisite"


class SqlKnowledgeGraphWriter(KnowledgeGraphWriter):
    """Idempotent, cycle-checked writes into the shared graph."""

    def __init__(self, db: Database) -> None:
        self._db = db

    async def upsert_nodes(
        self,
        ctx: RequestContext,
        nodes: Sequence[NewKnowledgeNode],
    ) -> list[UUID]:
        """Create or update nodes keyed by (stage, subject, code)."""

        if not nodes:
            return []
        ids: list[UUID] = []
        async with self._db.session() as session:
            for spec in nodes:
                node = await self._find_node(
                    session, spec.stage_tag, spec.subject, spec.code
                )
                if node is None:
                    node = KnowledgeNode(
                        id=uuid4(),
                        stage_tag=spec.stage_tag,
                        subject=spec.subject,
                        code=spec.code,
                        name=spec.name,
                        description=spec.summary,
                        parent_id=spec.parent_id,
                        source_ref=spec.source_ref,
                        ordinal=0,
                        meta={"difficulty": spec.difficulty}
                        if spec.difficulty is not None
                        else {},
                    )
                    session.add(node)
                    await session.flush()
                else:
                    node.name = spec.name
                    if spec.summary is not None:
                        node.description = spec.summary
                    if spec.parent_id is not None:
                        node.parent_id = spec.parent_id
                    if spec.source_ref is not None:
                        node.source_ref = spec.source_ref
                    if spec.difficulty is not None:
                        meta = dict(node.meta or {})
                        meta["difficulty"] = spec.difficulty
                        node.meta = meta
                ids.append(node.id)
            await session.commit()
        return ids

    async def upsert_prerequisite_edges(
        self,
        ctx: RequestContext,
        edges: Sequence[NewKnowledgeEdge],
    ) -> int:
        """Create or update prerequisite edges after a cycle check."""

        if not edges:
            return 0
        async with self._db.session() as session:
            existing = await self._load_edges(session)
            planned = list(existing)
            for edge in edges:
                pair = (edge.from_node_id, edge.to_node_id)
                if pair not in planned:
                    planned.append(pair)
            self._assert_acyclic(planned)

            affected = 0
            for edge in edges:
                row = await session.scalar(
                    select(KnowledgeEdge).where(
                        KnowledgeEdge.from_node_id == edge.from_node_id,
                        KnowledgeEdge.to_node_id == edge.to_node_id,
                        KnowledgeEdge.relation_type == edge.relation_type,
                    )
                )
                if row is None:
                    session.add(
                        KnowledgeEdge(
                            id=uuid4(),
                            from_node_id=edge.from_node_id,
                            to_node_id=edge.to_node_id,
                            relation_type=edge.relation_type,
                            weight=edge.weight,
                        )
                    )
                else:
                    row.weight = edge.weight
                affected += 1
            await session.commit()
        return affected

    async def validate_acyclic(
        self,
        ctx: RequestContext,
        node_ids: Sequence[UUID],
    ) -> None:
        """Raise when the prerequisite edges among ``node_ids`` form a cycle."""

        async with self._db.session() as session:
            pairs = await self._load_edges(session)
        self._assert_acyclic(pairs)

    async def delete_by_source(self, ctx: RequestContext, source_ref: str) -> int:
        """Delete every node tagged with ``source_ref`` plus its edges.

        Curriculum materialises a topic into ordinary graph nodes; deleting
        the topic has to take those nodes with it, otherwise they linger as
        orphans that later topics then depend on by accident.

        Edges are removed first because SQLite enforces the foreign keys.
        Returns the number of nodes deleted.
        """

        async with self._db.session() as session:
            node_ids = list(
                await session.scalars(
                    select(KnowledgeNode.id).where(
                        KnowledgeNode.source_ref == source_ref
                    )
                )
            )
            if not node_ids:
                return 0
            await session.execute(
                delete(KnowledgeEdge).where(
                    or_(
                        KnowledgeEdge.from_node_id.in_(node_ids),
                        KnowledgeEdge.to_node_id.in_(node_ids),
                    )
                )
            )
            await session.execute(
                delete(KnowledgeNode).where(KnowledgeNode.id.in_(node_ids))
            )
            await session.commit()
        return len(node_ids)

    # ------------------------------------------------------------- internals
    async def _find_node(
        self,
        session: AsyncSession,
        stage_tag: str,
        subject: str,
        code: str,
    ) -> KnowledgeNode | None:
        return await session.scalar(
            select(KnowledgeNode).where(
                KnowledgeNode.stage_tag == stage_tag,
                KnowledgeNode.subject == subject,
                KnowledgeNode.code == code,
            )
        )

    async def _load_edges(self, session: AsyncSession) -> list[tuple[UUID, UUID]]:
        rows = (
            await session.execute(
                select(KnowledgeEdge.from_node_id, KnowledgeEdge.to_node_id).where(
                    KnowledgeEdge.relation_type == PREREQUISITE
                )
            )
        ).all()
        return [(row[0], row[1]) for row in rows]

    def _assert_acyclic(self, pairs: Sequence[tuple[UUID, UUID]]) -> None:
        nodes: list[UUID] = []
        seen: set[UUID] = set()
        for source, target in pairs:
            for node in (source, target):
                if node not in seen:
                    seen.add(node)
                    nodes.append(node)
        try:
            detect_cycles(nodes, list(pairs))
        except CycleDetected:  # pragma: no cover - detect_cycles returns a list
            raise
        cycles = detect_cycles(nodes, list(pairs))
        if cycles:
            raise ValidationFailed(
                code="prerequisite_cycle",
                message="前置关系存在环，无法构成可学习路径",
                details={
                    "cycles": [
                        [str(node) for node in cycle] for cycle in cycles
                    ]
                },
            )
