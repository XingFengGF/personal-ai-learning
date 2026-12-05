"""Real taxonomy importers for the ``knowledge`` module.

Everything in this package is *data tooling*, not request-time code: it turns an
external taxonomy file into ``knowledge_nodes`` / ``knowledge_edges`` rows with
provenance, idempotency and validation. The module only ships a ten-node
``internal-seed`` example (see :mod:`app.modules.knowledge.seed`); the upstream
dataset itself is **not** bundled here — operators fetch it and check its licence
themselves (project book 8.4, rule 4).

Public API::

    from app.modules.knowledge.importers import import_taxonomy

    report = await import_taxonomy(db, "path/to/taxonomy.json", stage_tag="middle")
    print(report.as_dict())

Command line::

    uv run python -m app.modules.knowledge.importers.cli --path taxonomy.json \
        --stage-tag middle --subject math \
        --database-url sqlite+aiosqlite:///./dev.db
"""

from __future__ import annotations

from app.modules.knowledge.importers.mapping import (
    EDGE_ALIASES,
    NODE_ALIASES,
    MappingError,
    MappingSpec,
    as_mapping_spec,
    load_mapping_file,
    parse_mapping,
    pick,
    require,
    spec_fields,
)
from app.modules.knowledge.importers.taxonomy import (
    DEFAULT_CHUNK_SIZE,
    FORMATS,
    ImportCounters,
    ImportReport,
    ImportWarning,
    PreparedEdge,
    PreparedGraph,
    PreparedNode,
    RawDocument,
    TaxonomyError,
    TaxonomyParseError,
    TaxonomyValidationError,
    detect_format,
    document_from_text,
    import_taxonomy,
    load_document,
    prepare_graph,
)

__all__ = [
    "DEFAULT_CHUNK_SIZE",
    "EDGE_ALIASES",
    "FORMATS",
    "NODE_ALIASES",
    "ImportCounters",
    "ImportReport",
    "ImportWarning",
    "MappingError",
    "MappingSpec",
    "PreparedEdge",
    "PreparedGraph",
    "PreparedNode",
    "RawDocument",
    "TaxonomyError",
    "TaxonomyParseError",
    "TaxonomyValidationError",
    "as_mapping_spec",
    "detect_format",
    "document_from_text",
    "import_taxonomy",
    "load_document",
    "load_mapping_file",
    "parse_mapping",
    "pick",
    "prepare_graph",
    "require",
    "spec_fields",
]