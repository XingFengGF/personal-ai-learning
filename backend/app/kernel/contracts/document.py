"""Document parsing contract (project book 7.2 / 12.3).

Parsing is asynchronous and cloud routed. The kernel only defines the normalized
shape so that import, knowledge-base and photographed-question flows share one
representation with full page/bbox provenance.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from app.kernel.contracts.context import RequestContext

BBox = tuple[float, float, float, float]


@dataclass(frozen=True, slots=True)
class SourceRef:
    """Reference to an immutable source object."""

    source_type: str
    source_id: str
    uri: str | None = None
    sha256: str | None = None


@dataclass(frozen=True, slots=True)
class DocNode:
    """Normalized document node with page and bbox provenance."""

    node_id: str
    node_type: str
    content: str
    page_no: int
    source_bbox: BBox | None = None
    source_page: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ParsedDocument:
    """Result of one parse generation, safe to persist and re-chunk."""

    doc_id: str
    source_ref: SourceRef
    parse_generation: int
    nodes: list[DocNode]
    root_sha256: str
    channel_used: str
    router_decision: dict[str, Any] = field(default_factory=dict)
    page_bboxes: list[dict[str, Any]] = field(default_factory=list)
    external_task_id: str | None = None
    cost_credits: float | None = None
    pii_scrubbed: bool = False
    parser_confidence: float | None = None
    source_page: int | None = None
    source_bbox: BBox | None = None


class DocumentParser(ABC):
    """Single entry point for turning a source file into ``ParsedDocument``."""

    @abstractmethod
    async def parse(
        self,
        ctx: RequestContext,
        source: SourceRef,
        *,
        parse_generation: int = 1,
    ) -> ParsedDocument:
        """Submit and resolve one parse task with idempotent external polling."""