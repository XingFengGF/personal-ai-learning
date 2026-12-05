"""Tables for the knowledge graph and capability graph.

Two layers live here (project book 8.4 / 2396-2453):

* public objective topology: ``knowledge_nodes`` / ``knowledge_edges``;
* space-scoped trimming: ``space_graph_overrides`` (never skipped, even when a
  ready-made taxonomy is imported).

Capability dimensions and question links implement the five-layer capability
graph of 3.4 / 432-445. ``question_capability_links`` stores ``question_id``
only; the ``questions`` table belongs to the ``questions`` module and is
intentionally **not** imported or duplicated here. ``knowledge_chunk_links``
does the same for the ``ingestion`` module's retrieval chunks: it stores
``chunk_id`` + ``space_id`` only (P1-8 知识库↔图谱关联).
"""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.kernel.db.base import Base, SchemaVersionMixin, TimestampMixin
from app.kernel.db.types import JSONB

# V1 relation set (3.4 / 448-456): related/derived/conflicting edges must not be
# persisted at all, so the domain is closed and enforced by a CHECK constraint.
RELATION_TYPES: tuple[str, ...] = ("prerequisite", "unknown")

# Space trimming operations. ``add`` re-enables a node and may carry custom
# prerequisites; ``remove`` hides it; ``reorder`` only changes presentation order.
OVERRIDE_TYPES: tuple[str, ...] = ("add", "remove", "reorder")

# Five capability layers (3.4 / 432-438).
CAPABILITY_LAYERS: tuple[str, ...] = (
    "knowledge",
    "skill",
    "generic_cognitive",
    "subject",
    "composite",
)

_RELATION_CHECK = "relation_type IN ('prerequisite', 'unknown')"
_OVERRIDE_CHECK = "override_type IN ('add', 'remove', 'reorder')"
_LAYER_CHECK = (
    "layer IN ('knowledge', 'skill', 'generic_cognitive', 'subject', 'composite')"
)


class KnowledgeNode(Base, TimestampMixin, SchemaVersionMixin):
    """One public knowledge point (concept / theorem / formula / skill / ...)."""

    __tablename__ = "knowledge_nodes"
    # ``graph_version`` is part of the natural key: importing a new graph
    # version keeps the previous rows (history) instead of overwriting them, so
    # nodes and edges of one version can never drift apart. Rows without a
    # version (manual CRUD / NULL) are de-duplicated by the application layer;
    # SQL unique constraints treat NULLs as distinct on SQLite and PostgreSQL.
    __table_args__ = (
        UniqueConstraint(
            "stage_tag",
            "code",
            "graph_version",
            name="uq_knowledge_nodes_stage_code_version",
        ),
        Index("ix_knowledge_nodes_stage_subject", "stage_tag", "subject"),
        Index("ix_knowledge_nodes_stage_version", "stage_tag", "graph_version"),
        Index("ix_knowledge_nodes_code", "code"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    stage_tag: Mapped[str] = mapped_column(String(32), nullable=False)
    subject: Mapped[str] = mapped_column(String(64), nullable=False)
    code: Mapped[str] = mapped_column(String(160), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    parent_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("knowledge_nodes.id", ondelete="SET NULL"),
        nullable=True,
    )
    # 8.4 rule 3 / 2431: every imported row carries provenance + graph version.
    source_ref: Mapped[str | None] = mapped_column(String(200))
    license_ref: Mapped[str | None] = mapped_column(String(200))
    graph_version: Mapped[str | None] = mapped_column(String(64))
    ordinal: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    # ``metadata`` is reserved by SQLAlchemy declarative, so the attribute is
    # ``meta`` while the column keeps the documented name.
    meta: Mapped[dict[str, Any]] = mapped_column(
        "metadata",
        JSONB,
        nullable=False,
        default=dict,
    )

    @property
    def node_id(self) -> UUID:
        """Alias kept for the ``knowledge_nodes.node_id`` wording of 8.4."""

        return self.id


class KnowledgeEdge(Base, TimestampMixin):
    """Directed edge; ``from_node_id`` is a prerequisite of ``to_node_id``."""

    __tablename__ = "knowledge_edges"
    __table_args__ = (
        UniqueConstraint(
            "from_node_id",
            "to_node_id",
            "relation_type",
            "graph_version",
            name="uq_knowledge_edges_triple_version",
        ),
        CheckConstraint(_RELATION_CHECK, name="relation_type"),
        CheckConstraint("from_node_id <> to_node_id", name="no_self_loop"),
        Index("ix_knowledge_edges_to_relation", "to_node_id", "relation_type"),
        Index("ix_knowledge_edges_from_relation", "from_node_id", "relation_type"),
        Index("ix_knowledge_edges_graph_version", "graph_version"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    from_node_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("knowledge_nodes.id", ondelete="CASCADE"),
        nullable=False,
    )
    to_node_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("knowledge_nodes.id", ondelete="CASCADE"),
        nullable=False,
    )
    relation_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="prerequisite",
        server_default=text("'prerequisite'"),
    )
    weight: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        default=1.0,
        server_default=text("1.0"),
    )
    source_ref: Mapped[str | None] = mapped_column(String(200))
    graph_version: Mapped[str | None] = mapped_column(String(64))


class SpaceGraphOverride(Base, TimestampMixin):
    """Space-scoped trimming of the shared public graph (8.4 / 2444-2450)."""

    __tablename__ = "space_graph_overrides"
    __table_args__ = (
        UniqueConstraint(
            "space_id",
            "node_id",
            "override_type",
            name="uq_space_graph_overrides_triple",
        ),
        CheckConstraint(_OVERRIDE_CHECK, name="override_type"),
        Index("ix_space_graph_overrides_space", "space_id"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    space_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    node_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("knowledge_nodes.id", ondelete="CASCADE"),
        nullable=False,
    )
    override_type: Mapped[str] = mapped_column(String(16), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
    )


class CapabilityDimension(Base, TimestampMixin, SchemaVersionMixin):
    """One node of the five-layer capability graph."""

    __tablename__ = "capability_dimensions"
    __table_args__ = (
        UniqueConstraint("code", name="uq_capability_dimensions_code"),
        CheckConstraint(_LAYER_CHECK, name="layer"),
        Index("ix_capability_dimensions_layer", "layer", "ordinal"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    code: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    layer: Mapped[str] = mapped_column(String(32), nullable=False)
    parent_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("capability_dimensions.id", ondelete="SET NULL"),
        nullable=True,
    )
    description: Mapped[str | None] = mapped_column(Text)
    ordinal: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )


class QuestionCapabilityLink(Base, TimestampMixin):
    """Manual question ↔ capability association (V1, 3294).

    Only ``question_id`` is stored: no ``questions`` table and no cross-module
    import lives in this module.
    """

    __tablename__ = "question_capability_links"
    __table_args__ = (
        UniqueConstraint(
            "question_id",
            "capability_id",
            name="uq_question_capability_links_pair",
        ),
        Index("ix_question_capability_links_question", "question_id"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    question_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    capability_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("capability_dimensions.id", ondelete="CASCADE"),
        nullable=False,
    )
    weight: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        default=1.0,
        server_default=text("1.0"),
    )
    source: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default="manual",
        server_default=text("'manual'"),
    )


class KnowledgeChunkLink(Base, TimestampMixin):
    """Space-scoped bridge between one retrieval chunk and knowledge nodes.

    ``knowledge`` owns this table and stores ``chunk_id`` only — no import of
    the ``ingestion`` module's models and no duplicated chunk columns. The chunk
    ownership check is a read-only query issued by this module's API layer (see
    ``SqlKnowledgeStore.link_chunk``), so the row can never point at a chunk of
    another space. ``UNIQUE(chunk_id, node_id)`` makes re-posting a link
    idempotent.
    """

    __tablename__ = "knowledge_chunk_links"
    __table_args__ = (
        UniqueConstraint(
            "chunk_id", "node_id", name="uq_knowledge_chunk_links_pair"
        ),
        Index("ix_knowledge_chunk_links_chunk", "chunk_id"),
        Index("ix_knowledge_chunk_links_space_node", "space_id", "node_id"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    space_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    chunk_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    node_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("knowledge_nodes.id", ondelete="CASCADE"),
        nullable=False,
    )
    source: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default="manual",
        server_default=text("'manual'"),
    )


KNOWLEDGE_TABLES: tuple[str, ...] = (
    KnowledgeNode.__tablename__,
    KnowledgeEdge.__tablename__,
    SpaceGraphOverride.__tablename__,
    CapabilityDimension.__tablename__,
    QuestionCapabilityLink.__tablename__,
    KnowledgeChunkLink.__tablename__,
)

__all__ = [
    "CAPABILITY_LAYERS",
    "KNOWLEDGE_TABLES",
    "OVERRIDE_TYPES",
    "RELATION_TYPES",
    "CapabilityDimension",
    "KnowledgeChunkLink",
    "KnowledgeEdge",
    "KnowledgeNode",
    "QuestionCapabilityLink",
    "SpaceGraphOverride",
]