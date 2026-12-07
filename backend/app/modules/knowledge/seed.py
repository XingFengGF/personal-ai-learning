"""Seed the public knowledge graph with a *tiny hand-written example*.

Usage (from ``backend/``)::

    uv run python -m app.modules.knowledge.seed

.. warning::

   The ten nodes / ten edges below are **example data written by hand** for
   development and tests. They are not ``cn-math-taxonomy``, contain no upstream
   provenance, and must never be presented as a real K12 graph. ``license_ref``
   therefore reads ``internal-seed``. Real graphs are imported through
   ``python -m app.modules.knowledge.importers.cli`` (see
   ``docs/integrations/cn_math_taxonomy.md``): that importer parses
   JSON/JSONL/CSV, validates ids/edges/cycles, upserts idempotently and records
   ``source_ref`` / ``license_ref`` / ``graph_version`` per row.

The script is **idempotent**: nodes are upserted by ``(stage_tag, code)``, edges
by ``(from_node_id, to_node_id, relation_type)`` and capability dimensions by
``code``. Running it twice leaves the row counts unchanged (10 / 10 / 5).
"""

from __future__ import annotations

import asyncio
import logging
import sys
from typing import Any

from app.kernel.config.settings import Settings
from app.kernel.db.database import Database
from app.modules.knowledge.service import SqlKnowledgeStore

logger = logging.getLogger(__name__)

STAGE_TAG = "middle"
SUBJECT = "math"
GRAPH_VERSION = "middle-math-2026.01"
#: Provenance of *these* rows. They are hand-written examples, so the ref must
#: say "internal seed" — a taxonomy ref here would make the database claim an
#: upstream import that never happened (audit D8).
SOURCE_REF = "internal-seed@v0"
LICENSE_REF = "internal-seed (no upstream dataset); upstream license to be archived before a real import (8.4 rule 4)"

# Hand-written example nodes (10), NOT upstream taxonomy content. They exist so
# a fresh checkout has something to render; treat them as fixtures, not data.
NODES: tuple[dict[str, Any], ...] = (
    {
        "code": "math.middle.rational-numbers",
        "name": "有理数",
        "description": "有理数的概念、数轴、相反数与绝对值，是初中代数运算的起点。",
        "ordinal": 10,
    },
    {
        "code": "math.middle.integral-expressions",
        "name": "整式",
        "description": "单项式、多项式与整式的加减运算。",
        "ordinal": 20,
    },
    {
        "code": "math.middle.linear-equations",
        "name": "一元一次方程",
        "description": "等式的基本性质与一元一次方程的解法及应用。",
        "ordinal": 30,
    },
    {
        "code": "math.middle.linear-systems",
        "name": "二元一次方程组",
        "description": "代入消元法、加减消元法及方程组的实际应用。",
        "ordinal": 40,
    },
    {
        "code": "math.middle.inequalities",
        "name": "不等式与不等式组",
        "description": "不等式的基本性质、解集表示与一元一次不等式组。",
        "ordinal": 50,
    },
    {
        "code": "math.middle.cartesian-coordinates",
        "name": "平面直角坐标系",
        "description": "点的坐标、象限与坐标平移。",
        "ordinal": 60,
    },
    {
        "code": "math.middle.linear-functions",
        "name": "一次函数",
        "description": "一次函数的图象、性质与在实际问题中的应用。",
        "ordinal": 70,
    },
    {
        "code": "math.middle.polynomial-multiplication",
        "name": "整式乘法与因式分解",
        "description": "幂的运算、乘法公式与提公因式/公式法因式分解。",
        "ordinal": 80,
    },
    {
        "code": "math.middle.quadratic-equations",
        "name": "一元二次方程",
        "description": "配方法、公式法、因式分解法及根的判别式。",
        "ordinal": 90,
    },
    {
        "code": "math.middle.quadratic-functions",
        "name": "二次函数",
        "description": "二次函数的图象、性质、最值与实际建模。",
        "ordinal": 100,
    },
)

EDGES: tuple[dict[str, str], ...] = (
    {
        "from_code": "math.middle.rational-numbers",
        "to_code": "math.middle.linear-equations",
    },
    {
        "from_code": "math.middle.integral-expressions",
        "to_code": "math.middle.linear-equations",
    },
    {
        "from_code": "math.middle.linear-equations",
        "to_code": "math.middle.linear-systems",
    },
    {
        "from_code": "math.middle.linear-equations",
        "to_code": "math.middle.inequalities",
    },
    {
        "from_code": "math.middle.rational-numbers",
        "to_code": "math.middle.cartesian-coordinates",
    },
    {
        "from_code": "math.middle.cartesian-coordinates",
        "to_code": "math.middle.linear-functions",
    },
    {
        "from_code": "math.middle.integral-expressions",
        "to_code": "math.middle.polynomial-multiplication",
    },
    {
        "from_code": "math.middle.polynomial-multiplication",
        "to_code": "math.middle.quadratic-equations",
    },
    {
        "from_code": "math.middle.linear-functions",
        "to_code": "math.middle.quadratic-functions",
    },
    {
        "from_code": "math.middle.quadratic-equations",
        "to_code": "math.middle.quadratic-functions",
    },
)

CAPABILITIES: tuple[dict[str, Any], ...] = (
    {
        "code": "knowledge.math.concept",
        "name": "数学概念理解",
        "layer": "knowledge",
        "description": "理解定义、定理与公式的适用条件。",
        "ordinal": 10,
    },
    {
        "code": "skill.math.computation",
        "name": "运算求解",
        "layer": "skill",
        "description": "准确、规范地完成代数与几何运算。",
        "ordinal": 20,
    },
    {
        "code": "generic_cognitive.reasoning",
        "name": "逻辑推理",
        "layer": "generic_cognitive",
        "description": "归纳、演绎与证明过程中的推理能力。",
        "ordinal": 30,
    },
    {
        "code": "subject.math.modeling",
        "name": "数学建模",
        "layer": "subject",
        "description": "把实际问题抽象为数学模型并求解。",
        "ordinal": 40,
    },
    {
        "code": "composite.math.problem_solving",
        "name": "综合问题解决",
        "layer": "composite",
        "description": "综合运用多个知识点与能力解决复杂问题。",
        "ordinal": 50,
    },
)


def import_payload() -> dict[str, Any]:
    """Return the seed graph in the shape accepted by ``POST /graph/import``."""

    return {
        "stage_tag": STAGE_TAG,
        "subject": SUBJECT,
        "graph_version": GRAPH_VERSION,
        "source_ref": SOURCE_REF,
        "license_ref": LICENSE_REF,
        "nodes": [
            {
                **node,
                "stage_tag": STAGE_TAG,
                "subject": SUBJECT,
                "source_ref": SOURCE_REF,
                "license_ref": LICENSE_REF,
                "graph_version": GRAPH_VERSION,
            }
            for node in NODES
        ],
        "edges": list(EDGES),
    }


async def seed(db: Database) -> dict[str, int]:
    """Upsert the seed data and return the resulting counters."""

    await db.create_all()
    store = SqlKnowledgeStore(db)
    imported = await store.import_graph(import_payload())

    capabilities_created = 0
    for capability in CAPABILITIES:
        _, created = await store.upsert_capability(
            {
                **capability,
                "description": capability["description"],
            }
        )
        capabilities_created += int(created)

    stats = await store.stats()
    return {
        **{key: int(value) for key, value in imported.items()},
        "capabilities_created": capabilities_created,
        "nodes": int(stats["nodes"]),
        "edges": int(stats["edges"]),
        "capabilities": int(stats["capabilities"]),
    }


async def _run() -> dict[str, int]:
    settings = Settings()
    database = Database(settings.database_url)
    try:
        return await seed(database)
    finally:
        await database.dispose()


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    # Windows consoles default to a legacy code page; force UTF-8 so the
    # Chinese summary is readable everywhere.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    summary = asyncio.run(_run())
    print(
        "knowledge seed 完成："
        f"nodes={summary['nodes']} edges={summary['edges']} "
        f"capabilities={summary['capabilities']}"
    )
    print(
        "本次写入："
        f"created={summary['created']} updated={summary['updated']} "
        f"edges_created={summary['edges_created']} "
        f"edges_skipped={summary['edges_skipped']} "
        f"capabilities_created={summary['capabilities_created']}"
    )
    print(f"graph_version={GRAPH_VERSION} source_ref={SOURCE_REF}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())