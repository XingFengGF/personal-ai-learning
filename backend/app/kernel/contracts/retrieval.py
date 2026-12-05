"""Retrieval contract (project book 7.3).

Every search must apply ``space_id`` in the storage layer before candidates are
returned. Callers may rerank candidates but must never widen the candidate set.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from app.kernel.contracts.context import RequestContext
from app.kernel.contracts.document import BBox


class RetrievalScope(str, Enum):
    KNOWLEDGE_BASE = "knowledge_base"
    QUESTIONS = "questions"
    PERSONAL_NOTES = "personal_notes"


@dataclass(frozen=True, slots=True)
class RetrievalFilters:
    """Additional filters that never replace the mandatory space filter."""

    scopes: tuple[RetrievalScope, ...] = ()
    source_ids: tuple[str, ...] = ()
    stage_tag: str | None = None
    quality_grade_min: str | None = None
    knowledge_point_ids: tuple[str, ...] = ()
    exclude_recent_days: int = 0
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class RetrievedChunk:
    chunk_id: str
    source_id: str
    content: str
    score: float
    route: str
    source_page: int | None = None
    source_bbox: BBox | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


class RetrievalService(ABC):
    """Hybrid retrieval (vector + full-text + keyword, RRF fusion).

    Implementations must combine the three recall routes and may rerank the
    merged candidates. If filtering leaves too few candidates, they must return
    the smaller result set rather than dropping the space or quality filter.
    """

    @abstractmethod
    async def search(
        self,
        ctx: RequestContext,
        query: str,
        *,
        top_k: int = 20,
        filters: RetrievalFilters | None = None,
    ) -> list[RetrievedChunk]:
        """Search only inside ``ctx.space_id`` and return provenance-rich chunks."""