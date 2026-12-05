"""Thin entry point for the taxonomy importer.

Kept for operators who prefer ``scripts/`` over the module CLI; it delegates to
:mod:`app.modules.knowledge.importers.cli` so there is exactly one parser and one
set of exit codes.

Usage (from ``backend/``)::

    uv run python -m scripts.import_taxonomy --help
    uv run python -m scripts.import_taxonomy --path ../data/cn-math-taxonomy.json \
        --stage-tag middle --subject math --dry-run

``--help`` and every flag is documented by
``uv run python -m app.modules.knowledge.importers.cli --help``.
"""

from __future__ import annotations

from app.modules.knowledge.importers.cli import main

if __name__ == "__main__":
    raise SystemExit(main())