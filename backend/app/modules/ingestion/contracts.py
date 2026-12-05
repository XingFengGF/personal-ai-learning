"""Public contracts of the ``ingestion`` module.

Ingestion owns two kernel contracts, not a bespoke cross-module API:

* :class:`~app.kernel.contracts.document.DocumentParser` — the only way to turn
  a source object into a ``ParsedDocument``.
* :class:`~app.kernel.contracts.retrieval.RetrievalService` — the only
  space-scoped hybrid search entry point.

Other modules import those kernel ABCs (or this re-export file) and ask the
kernel context for the registered service; they never import ``models`` /
``pipeline`` / ``retrieval`` internals.
"""

from __future__ import annotations

from app.kernel.contracts.document import (
    DocNode,
    DocumentParser,
    ParsedDocument,
    SourceRef,
)
from app.kernel.contracts.retrieval import (
    RetrievalFilters,
    RetrievalScope,
    RetrievalService,
    RetrievedChunk,
)

__all__ = [
    "DocNode",
    "DocumentParser",
    "ParsedDocument",
    "RetrievalFilters",
    "RetrievalScope",
    "RetrievalService",
    "RetrievedChunk",
    "SourceRef",
]