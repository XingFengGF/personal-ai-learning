"""Tests for the real taxonomy importer (``app.modules.knowledge.importers``).

Everything here is offline: the fixtures under ``tests/fixtures/taxonomy_sample.*``
are **hand-written 12-node / 12-edge samples**, explicitly marked ``fixture``.
They are *not* cn-math-taxonomy and not any upstream dataset — the importer must
never ship real taxonomy content.

The suite covers: both formats, idempotent re-import, custom field mapping,
every validation rule, cycles-as-warnings, dry-run, whole-batch rollback,
stage isolation, the ``SqlKnowledgeGraphService`` prerequisite closure, and the
CLI exit codes.
"""

from __future__ import annotations

import asyncio
import json
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import event, select

from app.kernel.contracts.context import RequestContext
from app.kernel.db.database import Database
from app.kernel.errors import NotFound
from app.modules.knowledge.importers import cli
from app.modules.knowledge.importers.mapping import MappingError
from app.modules.knowledge.importers.taxonomy import (
    TaxonomyParseError,
    TaxonomyValidationError,
    detect_format,
    import_taxonomy,
    load_document,
)
from app.modules.knowledge.models import KnowledgeEdge
from app.modules.knowledge.service import (
    SqlKnowledgeGraphService,
    SqlKnowledgeStore,
)

FIXTURE_DIR = Path(__file__).resolve().parents[1] / "fixtures"
JSON_SAMPLE = FIXTURE_DIR / "taxonomy_sample.json"
JSONL_SAMPLE = FIXTURE_DIR / "taxonomy_sample.jsonl"

SAMPLE_NODES = 12
SAMPLE_EDGES = 12

PROVENANCE: dict[str, Any] = {
    "stage_tag": "middle",
    "subject": "math",
    "source_ref": "fixture-taxonomy@v0.0.1",
    "graph_version": "fixture-2026.01",
    "license_ref": "fixture-only hand-written sample",
}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def write_json(path: Path, payload: Any) -> Path:
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def document(
    nodes: list[dict[str, Any]] | None = None,
    edges: list[dict[str, Any]] | None = None,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "meta": meta if meta is not None else dict(PROVENANCE),
        "nodes": nodes or [],
        "edges": edges or [],
    }


def node(code: str, name: str | None = None, **extra: Any) -> dict[str, Any]:
    return {"code": code, "name": name or code, **extra}


def edge(source: str, target: str, **extra: Any) -> dict[str, Any]:
    return {"from": source, "to": target, **extra}


async def counts(db: Database) -> tuple[int, int]:
    stats = await SqlKnowledgeStore(db).stats()
    return int(stats["nodes"]), int(stats["edges"])


async def node_by_code(db: Database, code: str, stage_tag: str = "middle") -> dict[str, Any]:
    items, _total = await SqlKnowledgeStore(db).list_nodes(
        stage_tag=stage_tag, limit=200
    )
    for item in items:
        if item["code"] == code:
            return item
    raise AssertionError(f"节点不存在：{code}/{stage_tag}")


def request_context() -> RequestContext:
    from uuid import uuid4

    return RequestContext(
        user_id=uuid4(),
        space_id=uuid4(),
        role="teacher",
        request_id="taxonomy-test",
        trace_id="taxonomy-test",
    )


# ---------------------------------------------------------------------------
# 1-2. both formats import and the counts match
# ---------------------------------------------------------------------------
async def test_json_import_creates_nodes_and_edges(db: Database) -> None:
    report = await import_taxonomy(db, JSON_SAMPLE, **PROVENANCE)

    assert report.format == "json"
    assert report.nodes_created == SAMPLE_NODES
    assert report.nodes_updated == 0
    assert report.edges_created == SAMPLE_EDGES
    assert report.edges_skipped == 0
    assert report.total_nodes == SAMPLE_NODES
    assert report.total_edges == SAMPLE_EDGES
    assert report.cycles == 0
    assert report.warnings == []
    assert await counts(db) == (SAMPLE_NODES, SAMPLE_EDGES)


async def test_jsonl_import_creates_nodes_and_edges(db: Database) -> None:
    report = await import_taxonomy(db, JSONL_SAMPLE, stage_tag="middle", subject="math")

    assert report.format == "jsonl"
    assert report.nodes_created == SAMPLE_NODES
    assert report.edges_created == SAMPLE_EDGES
    # The JSONL fixture carries source_ref/license/version in its meta line.
    assert report.source_ref == "fixture-taxonomy@v0.0.1"
    assert report.license_ref == "fixture-only: hand-written sample, not upstream data"
    assert report.graph_version == "fixture-2026.01"
    assert await counts(db) == (SAMPLE_NODES, SAMPLE_EDGES)


def test_format_detection_from_suffix_and_content(tmp_path: Path) -> None:
    assert detect_format(path=JSON_SAMPLE) == "json"
    assert detect_format(path=JSONL_SAMPLE) == "jsonl"
    csv_path = write_text(tmp_path / "sample.csv", "code,name\nn1,节点一\n")
    assert detect_format(path=csv_path) == "csv"
    # Content sniffing when the suffix lies / is missing.
    assert detect_format(text='{"nodes": [], "edges": []}') == "json"
    assert detect_format(text='{"code": "a", "name": "b"}\n{"code": "c"}') == "jsonl"
    assert detect_format(text="code,name\nn1,节点一\n") == "csv"
    with pytest.raises(TaxonomyParseError):
        detect_format(text="   ")


def write_text(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


async def test_csv_import_with_mixed_rows(db: Database, tmp_path: Path) -> None:
    csv_path = write_text(
        tmp_path / "sample.csv",
        "node_id,name,from,to,weight\n"
        "csv.n1,节点一,,,\n"
        "csv.n2,节点二,,,\n"
        "csv.n3,节点三,,,\n"
        ",,csv.n1,csv.n2,\n"
        ",,csv.n2,csv.n3,\n",
    )
    report = await import_taxonomy(
        db, csv_path, stage_tag="middle", subject="math", **provenance_without_subject()
    )
    assert report.format == "csv"
    assert report.nodes_created == 3
    assert report.edges_created == 2
    assert await counts(db) == (3, 2)


def provenance_without_subject() -> dict[str, Any]:
    return {
        "source_ref": PROVENANCE["source_ref"],
        "graph_version": PROVENANCE["graph_version"],
        "license_ref": PROVENANCE["license_ref"],
    }


# ---------------------------------------------------------------------------
# 3. idempotency
# ---------------------------------------------------------------------------
async def test_second_import_is_idempotent(db: Database) -> None:
    first = await import_taxonomy(db, JSON_SAMPLE, **PROVENANCE)
    assert (first.nodes_created, first.edges_created) == (SAMPLE_NODES, SAMPLE_EDGES)

    second = await import_taxonomy(db, JSON_SAMPLE, **PROVENANCE)
    assert second.nodes_created == 0
    assert second.nodes_updated == SAMPLE_NODES
    assert second.edges_created == 0
    assert second.edges_skipped == SAMPLE_EDGES
    assert await counts(db) == (SAMPLE_NODES, SAMPLE_EDGES)

    # A third run must still be a no-op.
    third = await import_taxonomy(db, JSON_SAMPLE, **PROVENANCE)
    assert third.nodes_created == 0
    assert third.edges_created == 0


# ---------------------------------------------------------------------------
# 4. custom field mapping
# ---------------------------------------------------------------------------
async def test_custom_mapping_is_applied(db: Database, tmp_path: Path) -> None:
    payload = {
        "meta": {"license": "fixture-only", "source_ref": "fixture@v1", "version": "gv1"},
        "nodes": [
            {"weird_pk": "m.1", "weird_label": "映射一", "sort_hint": 10},
            {"weird_pk": "m.2", "weird_label": "映射二", "sort_hint": 20},
        ],
        "edges": [{"left": "m.1", "right": "m.2"}],
    }
    path = write_json(tmp_path / "mapped.json", payload)
    mapping_path = write_json(
        tmp_path / "mapping.json",
        {
            "node_id": "weird_pk",
            "node_name": "weird_label",
            "ordinal": "sort_hint",
            "from": "left",
            "to": "right",
        },
    )

    report = await import_taxonomy(
        db,
        path,
        mapping=mapping_path,
        stage_tag="middle",
        subject="math",
    )

    assert report.nodes_created == 2
    assert report.edges_created == 1
    mapped = await node_by_code(db, "m.2")
    assert mapped["name"] == "映射二"
    assert mapped["ordinal"] == 20


async def test_mapping_that_matches_nothing_names_the_field(db: Database) -> None:
    payload = document(nodes=[{"weird_pk": "x.1", "weird_label": "无 code"}])
    with pytest.raises(MappingError) as excinfo:
        await import_taxonomy(
            db, text=json.dumps(payload), stage_tag="middle", subject="math"
        )
    message = str(excinfo.value)
    assert excinfo.value.field_name == "code"
    assert "已尝试别名" in message
    # The error must also mention what the record actually had, so the operator
    # can fix the mapping without re-reading the file.
    assert "weird_pk" in message
    assert excinfo.value.record_index == 0


# ---------------------------------------------------------------------------
# 5. validation rules
# ---------------------------------------------------------------------------
async def test_missing_name_raises_and_points_at_field(db: Database) -> None:
    payload = document(nodes=[{"code": "bad.1"}], edges=[])
    with pytest.raises(MappingError) as excinfo:
        await import_taxonomy(
            db, text=json.dumps(payload), stage_tag="middle", subject="math"
        )
    assert excinfo.value.field_name == "name"
    assert "记录序号" in str(excinfo.value)


async def test_duplicate_code_raises(db: Database) -> None:
    payload = document(
        nodes=[node("dup.a"), node("dup.a", "重名")],
    )
    with pytest.raises(TaxonomyValidationError) as excinfo:
        await import_taxonomy(
            db, text=json.dumps(payload), stage_tag="middle", subject="math"
        )
    assert excinfo.value.code == "duplicate_code"
    assert await counts(db) == (0, 0)


async def test_cross_stage_edge_raises(db: Database) -> None:
    payload = document(
        nodes=[
            node("cs.a", stage_tag="middle"),
            node("cs.b", stage_tag="high"),
        ],
        edges=[edge("cs.a", "cs.b")],
    )
    with pytest.raises(TaxonomyValidationError) as excinfo:
        await import_taxonomy(db, text=json.dumps(payload), subject="math")
    assert excinfo.value.code == "cross_stage_edge"


async def test_self_loop_raises(db: Database) -> None:
    payload = document(nodes=[node("loop.a")], edges=[edge("loop.a", "loop.a")])
    with pytest.raises(TaxonomyValidationError) as excinfo:
        await import_taxonomy(
            db, text=json.dumps(payload), stage_tag="middle", subject="math"
        )
    assert excinfo.value.code == "self_loop"


async def test_dangling_edge_raises(db: Database) -> None:
    payload = document(nodes=[node("only.one")], edges=[edge("only.one", "ghost")])
    with pytest.raises(TaxonomyValidationError) as excinfo:
        await import_taxonomy(
            db, text=json.dumps(payload), stage_tag="middle", subject="math"
        )
    assert excinfo.value.code == "dangling_edge"
    assert "ghost" in str(excinfo.value)


async def test_unsupported_relation_type_is_skipped_with_warning(db: Database) -> None:
    payload = document(
        nodes=[node("rel.a"), node("rel.b")],
        edges=[edge("rel.a", "rel.b", relation_type="related")],
    )
    report = await import_taxonomy(
        db, text=json.dumps(payload), stage_tag="middle", subject="math"
    )
    assert report.ignored_edges == 1
    assert report.edges_created == 0
    assert any(warning.code == "relation_unsupported" for warning in report.warnings)
    assert await counts(db) == (2, 0)


async def test_missing_license_warns_but_imports(db: Database) -> None:
    payload = {
        "meta": {"source_ref": "fixture@v1", "version": "gv1"},
        "nodes": [node("lic.a")],
        "edges": [],
    }
    report = await import_taxonomy(
        db, text=json.dumps(payload), stage_tag="middle", subject="math"
    )
    codes = {warning.code for warning in report.warnings}
    assert "license_missing" in codes
    assert report.license_ref is None
    assert report.nodes_created == 1
    stored = await node_by_code(db, "lic.a")
    assert stored["license_ref"] is None


# ---------------------------------------------------------------------------
# 6. cycles are warnings, not rejections
# ---------------------------------------------------------------------------
async def test_cycle_is_imported_with_warning(db: Database) -> None:
    payload = document(
        nodes=[node("cyc.a"), node("cyc.b"), node("cyc.c")],
        edges=[
            edge("cyc.a", "cyc.b"),
            edge("cyc.b", "cyc.c"),
            edge("cyc.c", "cyc.a"),
        ],
    )
    report = await import_taxonomy(
        db, text=json.dumps(payload), stage_tag="middle", subject="math"
    )
    assert report.nodes_created == 3
    assert report.edges_created == 3
    assert report.cycles == 1
    cycle_warnings = [w for w in report.warnings if w.code == "cycle"]
    assert len(cycle_warnings) == 1
    assert cycle_warnings[0].detail["count"] == 1
    assert cycle_warnings[0].detail["samples"][0][0] in {"cyc.a", "cyc.b", "cyc.c"}

    # Traversal is visited-guarded: the closure must terminate.
    stored = await node_by_code(db, "cyc.a")
    graph = SqlKnowledgeGraphService(db)
    closure = await graph.prerequisite_ids(
        request_context(), stored["id"], max_depth=10
    )
    assert len(closure) == 2


# ---------------------------------------------------------------------------
# 7. dry run
# ---------------------------------------------------------------------------
async def test_dry_run_does_not_write(db: Database) -> None:
    report = await import_taxonomy(db, JSON_SAMPLE, dry_run=True, **PROVENANCE)
    assert report.dry_run is True
    assert report.nodes_created == SAMPLE_NODES
    assert report.nodes_updated == 0
    assert report.edges_created == SAMPLE_EDGES
    assert await counts(db) == (0, 0)

    await import_taxonomy(db, JSON_SAMPLE, **PROVENANCE)
    preview_again = await import_taxonomy(db, JSON_SAMPLE, dry_run=True, **PROVENANCE)
    assert preview_again.nodes_created == 0
    assert preview_again.nodes_updated == SAMPLE_NODES
    assert preview_again.edges_created == 0
    assert preview_again.edges_skipped == SAMPLE_EDGES
    assert await counts(db) == (SAMPLE_NODES, SAMPLE_EDGES)


# ---------------------------------------------------------------------------
# 8. transaction rollback
# ---------------------------------------------------------------------------
async def test_midway_failure_rolls_back_the_whole_batch(db: Database) -> None:
    # Nodes are written first, then the dangling edge blows up: without a single
    # transaction the 2 nodes would survive.
    payload = document(
        nodes=[node("rb.1"), node("rb.2")],
        edges=[edge("rb.1", "rb.2"), edge("rb.2", "missing.node")],
    )
    with pytest.raises(TaxonomyValidationError) as excinfo:
        await import_taxonomy(
            db, text=json.dumps(payload), stage_tag="middle", subject="math"
        )
    assert excinfo.value.code == "dangling_edge"
    assert await counts(db) == (0, 0)


# ---------------------------------------------------------------------------
# 9. stage isolation
# ---------------------------------------------------------------------------
async def test_stage_tag_isolates_same_codes(db: Database) -> None:
    middle = await import_taxonomy(db, JSON_SAMPLE, **PROVENANCE)
    high_provenance = {**PROVENANCE, "stage_tag": "high"}
    high = await import_taxonomy(db, JSON_SAMPLE, **high_provenance)

    assert middle.nodes_created == SAMPLE_NODES
    assert high.nodes_created == SAMPLE_NODES
    assert await counts(db) == (SAMPLE_NODES * 2, SAMPLE_EDGES * 2)

    store = SqlKnowledgeStore(db)
    middle_nodes, middle_total = await store.list_nodes(stage_tag="middle", limit=200)
    high_nodes, high_total = await store.list_nodes(stage_tag="high", limit=200)
    assert middle_total == SAMPLE_NODES
    assert high_total == SAMPLE_NODES
    assert {item["code"] for item in middle_nodes} == {
        item["code"] for item in high_nodes
    }
    assert {item["id"] for item in middle_nodes}.isdisjoint(
        {item["id"] for item in high_nodes}
    )


# ---------------------------------------------------------------------------
# 10. provenance / hierarchy / metadata land on the rows
# ---------------------------------------------------------------------------
async def test_provenance_parent_and_metadata_are_persisted(db: Database) -> None:
    await import_taxonomy(db, JSON_SAMPLE, **PROVENANCE)

    child = await node_by_code(db, "fixture.math.n04")
    parent = await node_by_code(db, "fixture.math.n03")
    assert child["parent_id"] == parent["id"]
    assert child["metadata"] == {"fixture": True}
    assert child["source_ref"] == PROVENANCE["source_ref"]
    assert child["graph_version"] == PROVENANCE["graph_version"]
    assert child["license_ref"] == PROVENANCE["license_ref"]
    assert child["subject"] == "math"

    # Edge weight from the fixture must survive.
    async with db.session() as session:
        edge_rows = (await session.scalars(select(KnowledgeEdge))).all()
    weights = {float(row.weight) for row in edge_rows}
    assert 0.8 in weights


# ---------------------------------------------------------------------------
# 11. integration with the read-only graph contract
# ---------------------------------------------------------------------------
async def test_prerequisite_closure_after_import(db: Database) -> None:
    await import_taxonomy(db, JSON_SAMPLE, **PROVENANCE)
    service = SqlKnowledgeGraphService(db)
    context = request_context()

    target = await node_by_code(db, "fixture.math.n11")
    closure = await service.prerequisite_ids(context, target["id"], max_depth=3)
    store = SqlKnowledgeStore(db)
    codes = {item["code"] for item in await store.nodes_by_ids(closure)}
    assert codes == {
        "fixture.math.n07",
        "fixture.math.n10",
        "fixture.math.n03",
        "fixture.math.n06",
        "fixture.math.n09",
        "fixture.math.n01",
        "fixture.math.n02",
        "fixture.math.n08",
    }

    depth_two = await service.prerequisite_ids(context, target["id"], max_depth=2)
    depth_two_codes = {
        item["code"] for item in await store.nodes_by_ids(depth_two)
    }
    assert depth_two_codes == {
        "fixture.math.n07",
        "fixture.math.n10",
        "fixture.math.n03",
        "fixture.math.n06",
        "fixture.math.n09",
    }

    direct = await service.prerequisite_ids(context, target["id"], max_depth=1)
    assert {item["code"] for item in await store.nodes_by_ids(direct)} == {
        "fixture.math.n07",
        "fixture.math.n10",
    }

    stage_ids = await service.node_ids_for_stage(context, "middle", subject="math")
    assert len(stage_ids) == SAMPLE_NODES


# ---------------------------------------------------------------------------
# 12. CLI
# ---------------------------------------------------------------------------
def _cli_database_url(tmp_path: Path) -> str:
    return f"sqlite+aiosqlite:///{tmp_path / 'cli.db'}"


async def _prepare_cli_db(url: str) -> None:
    database = Database(url)
    await database.create_all()
    await database.dispose()


async def _node_total(url: str) -> int:
    database = Database(url)
    try:
        return int((await SqlKnowledgeStore(database).stats())["nodes"])
    finally:
        await database.dispose()


def test_cli_success_and_dry_run(tmp_path: Path) -> None:
    url = _cli_database_url(tmp_path)
    asyncio.run(_prepare_cli_db(url))
    common = [
        "--path",
        str(JSON_SAMPLE),
        "--database-url",
        url,
        "--stage-tag",
        "middle",
        "--subject",
        "math",
        "--source-ref",
        "fixture-taxonomy@v0.0.1",
        "--graph-version",
        "fixture-2026.01",
        "--license-ref",
        "fixture-only",
        "--quiet",
    ]

    assert cli.main([*common, "--dry-run"]) == 0
    assert asyncio.run(_node_total(url)) == 0

    assert cli.main(common) == 0
    assert asyncio.run(_node_total(url)) == SAMPLE_NODES


def test_cli_exit_codes_for_bad_input(tmp_path: Path) -> None:
    url = _cli_database_url(tmp_path)
    asyncio.run(_prepare_cli_db(url))

    missing = cli.main(["--path", str(tmp_path / "nope.json"), "--database-url", url])
    assert missing == 2

    broken = write_text(tmp_path / "broken.json", "{not json")
    invalid = cli.main(["--path", str(broken), "--database-url", url])
    assert invalid == 2

    unmappable = write_json(
        tmp_path / "unmappable.json",
        document(nodes=[{"weird": "value"}]),
    )
    bad_mapping = cli.main(
        [
            "--path",
            str(unmappable),
            "--database-url",
            url,
            "--stage-tag",
            "middle",
            "--subject",
            "math",
        ]
    )
    assert bad_mapping == 2
    assert asyncio.run(_node_total(url)) == 0


def test_cli_help_exits_zero() -> None:
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["--help"])
    assert excinfo.value.code == 0


def test_cli_rejects_unknown_format(tmp_path: Path) -> None:
    url = _cli_database_url(tmp_path)
    asyncio.run(_prepare_cli_db(url))
    with pytest.raises(SystemExit) as excinfo:
        cli.main(
            [
                "--path",
                str(JSON_SAMPLE),
                "--format",
                "xml",
                "--database-url",
                url,
            ]
        )
    assert excinfo.value.code == 2


# ---------------------------------------------------------------------------
# extra: loader behaviour
# ---------------------------------------------------------------------------
def test_load_document_keeps_meta_and_counts() -> None:
    decoded = load_document(JSON_SAMPLE)
    assert len(decoded.nodes) == SAMPLE_NODES
    assert len(decoded.edges) == SAMPLE_EDGES
    assert decoded.meta["fixture"] is True

    decoded_jsonl = load_document(JSONL_SAMPLE)
    assert len(decoded_jsonl.nodes) == SAMPLE_NODES
    assert len(decoded_jsonl.edges) == SAMPLE_EDGES
    assert decoded_jsonl.format == "jsonl"


def test_empty_file_is_rejected(tmp_path: Path) -> None:
    empty = write_json(tmp_path / "empty.json", {"nodes": [], "edges": []})
    with pytest.raises(TaxonomyParseError):
        load_document(empty)


async def test_missing_stage_and_subject_are_reported(db: Database) -> None:
    payload = document(nodes=[node("ns.a")], meta={"license": "x"})
    with pytest.raises(TaxonomyValidationError) as excinfo:
        await import_taxonomy(db, text=json.dumps(payload), subject="math")
    assert excinfo.value.code == "missing_stage_tag"

    with pytest.raises(TaxonomyValidationError) as excinfo:
        await import_taxonomy(db, text=json.dumps(payload), stage_tag="middle")
    assert excinfo.value.code == "missing_subject"

# ---------------------------------------------------------------------------
# 13. graph_version semantics (audit high-priority)
#
# Same ``(stage_tag, code)`` re-imported under a new version must never leave
# nodes and edges on different versions, the old generation must stay readable,
# and an upstream weight correction inside one version must update the stored
# edge instead of being skipped as "idempotent".
# ---------------------------------------------------------------------------
V1 = "fx-graph-2026.01"
V2 = "fx-graph-2026.02"

V1_EDGES: list[dict[str, Any]] = [
    {"from": "ver.a", "to": "ver.b", "weight": 1.0},
    {"from": "ver.b", "to": "ver.c", "weight": 1.0},
]
V2_EDGES: list[dict[str, Any]] = [
    {"from": "ver.a", "to": "ver.c", "weight": 0.5},
]


def version_document(version: str, edges: list[dict[str, Any]]) -> str:
    """One three-node generation differing only in ``version`` and its edges."""

    return json.dumps(
        {
            "meta": {
                "stage_tag": "middle",
                "subject": "math",
                "source_ref": f"fixture-taxonomy@{version}",
                "version": version,
                "license": "fixture-only hand-written sample",
            },
            "nodes": [
                {"code": "ver.a", "name": "节点 A"},
                {"code": "ver.b", "name": "节点 B"},
                {"code": "ver.c", "name": "节点 C"},
            ],
            "edges": edges,
        },
        ensure_ascii=False,
    )


async def test_new_version_keeps_generations_consistent_and_traceable(
    db: Database,
) -> None:
    await import_taxonomy(db, text=version_document(V1, V1_EDGES))
    await import_taxonomy(db, text=version_document(V2, V2_EDGES))

    store = SqlKnowledgeStore(db)
    nodes_v1, total_v1 = await store.list_nodes(
        stage_tag="middle", graph_version=V1, limit=200
    )
    nodes_v2, total_v2 = await store.list_nodes(
        stage_tag="middle", graph_version=V2, limit=200
    )
    assert (total_v1, total_v2) == (3, 3)
    assert {item["code"] for item in nodes_v1} == {"ver.a", "ver.b", "ver.c"}
    assert {item["graph_version"] for item in nodes_v1} == {V1}
    assert {item["graph_version"] for item in nodes_v2} == {V2}
    # Old rows untouched, new rows point back at the generation they replaced.
    assert all("previous_graph_versions" not in item["metadata"] for item in nodes_v1)
    for item in nodes_v2:
        assert item["metadata"]["previous_graph_versions"] == [V1]

    ids_v1 = {item["id"] for item in nodes_v1}
    ids_v2 = {item["id"] for item in nodes_v2}
    assert ids_v1.isdisjoint(ids_v2)

    async with db.session() as session:
        edge_rows = (await session.scalars(select(KnowledgeEdge))).all()
    by_version: dict[Any, list[Any]] = {}
    for row in edge_rows:
        by_version.setdefault(row.graph_version, []).append(row)
    assert set(by_version) == {V1, V2}
    assert len(by_version[V1]) == len(V1_EDGES)
    assert len(by_version[V2]) == len(V2_EDGES)
    # Edges of a version only ever touch that version's nodes.
    for row in by_version[V1]:
        assert row.from_node_id in ids_v1 and row.to_node_id in ids_v1
    for row in by_version[V2]:
        assert row.from_node_id in ids_v2 and row.to_node_id in ids_v2
    assert [float(row.weight) for row in by_version[V2]] == [0.5]

    # Re-importing the current version must not erase the trace signpost.
    again = await import_taxonomy(db, text=version_document(V2, V2_EDGES))
    assert (again.nodes_created, again.edges_created) == (0, 0)
    nodes_v2_again, _ = await store.list_nodes(
        stage_tag="middle", graph_version=V2, limit=200
    )
    for item in nodes_v2_again:
        assert item["metadata"]["previous_graph_versions"] == [V1]


async def test_edge_weight_change_in_same_version_updates_instead_of_skipping(
    db: Database,
) -> None:
    first = await import_taxonomy(db, text=version_document(V1, V1_EDGES))
    assert (first.edges_created, first.edges_updated, first.edges_skipped) == (2, 0, 0)

    corrected = [
        {"from": "ver.a", "to": "ver.b", "weight": 0.35},
        {"from": "ver.b", "to": "ver.c", "weight": 1.0},
    ]
    second = await import_taxonomy(db, text=version_document(V1, corrected))
    assert (second.nodes_created, second.nodes_updated) == (0, 3)
    assert second.edges_created == 0
    assert second.edges_updated == 1
    assert second.edges_skipped == 1

    async with db.session() as session:
        rows = (await session.scalars(select(KnowledgeEdge))).all()
    assert len(rows) == 2
    weights = sorted(float(row.weight) for row in rows)
    assert weights[0] == pytest.approx(0.35)
    assert weights[1] == pytest.approx(1.0)

    # Third run is a real no-op: nothing changed, nothing updated.
    third = await import_taxonomy(db, text=version_document(V1, corrected))
    assert (third.edges_created, third.edges_updated, third.edges_skipped) == (0, 0, 2)


async def test_prerequisite_ids_reads_old_and_latest_graph_versions(
    db: Database,
) -> None:
    await import_taxonomy(db, text=version_document(V1, V1_EDGES))
    await import_taxonomy(db, text=version_document(V2, V2_EDGES))

    store = SqlKnowledgeStore(db)
    service = SqlKnowledgeGraphService(db)
    context = request_context()

    nodes_v1, _ = await store.list_nodes(
        stage_tag="middle", graph_version=V1, limit=200
    )
    nodes_v2, _ = await store.list_nodes(
        stage_tag="middle", graph_version=V2, limit=200
    )
    by_code_v1 = {item["code"]: item for item in nodes_v1}
    by_code_v2 = {item["code"]: item for item in nodes_v2}
    ids_v1 = {item["id"] for item in nodes_v1}
    ids_v2 = {item["id"] for item in nodes_v2}

    # Explicit old version from a current node id: the old graph is walkable.
    old = await service.prerequisite_ids(
        context, by_code_v2["ver.c"]["id"], graph_version=V1
    )
    assert old == [by_code_v1["ver.b"]["id"], by_code_v1["ver.a"]["id"]]
    assert set(old) <= ids_v1

    # Explicit new version from an old node id: remapped to the same code.
    new = await service.prerequisite_ids(
        context, by_code_v1["ver.c"]["id"], graph_version=V2
    )
    assert new == [by_code_v2["ver.a"]["id"]]

    # Omitted: the newest generation of the stage (same as node_ids_for_stage).
    default_from_old = await service.prerequisite_ids(
        context, by_code_v1["ver.c"]["id"]
    )
    assert default_from_old == [by_code_v2["ver.a"]["id"]]
    assert set(default_from_old) <= ids_v2
    default_from_new = await service.prerequisite_ids(
        context, by_code_v2["ver.c"]["id"]
    )
    assert default_from_new == [by_code_v2["ver.a"]["id"]]

    # Stage listing follows the same default and can pin a version.
    assert set(
        await service.node_ids_for_stage(context, "middle", subject="math")
    ) == ids_v2
    assert set(
        await service.node_ids_for_stage(
            context, "middle", subject="math", graph_version=V1
        )
    ) == ids_v1

    with pytest.raises(NotFound) as excinfo:
        await service.prerequisite_ids(
            context, by_code_v2["ver.c"]["id"], graph_version="fx-missing"
        )
    assert excinfo.value.code == "knowledge_graph_version_not_found"


# ---------------------------------------------------------------------------
# 14. parent chain is resolved in batches (P1 performance regression guard)
#
# The old ``_apply_parents`` called ``session.get`` once per node, so a 100-node
# taxonomy with a parent chain issued ~99 SELECTs (107 statements in total).
# Parents are now resolved with ``WHERE code IN (...)`` batches of 500 and
# children with one ``WHERE id IN (...)``; the whole import must stay well under
# 20 statements while producing exactly the same rows.
# ---------------------------------------------------------------------------
PARENT_CHAIN_NODES = 100


def parent_chain_document(depth: int = PARENT_CHAIN_NODES) -> str:
    """A ``depth``-node chain where every node points at the previous one."""

    nodes: list[dict[str, Any]] = []
    for index in range(depth):
        item: dict[str, Any] = {
            "code": f"chain.{index:03d}",
            "name": f"链节点{index}",
        }
        if index:
            item["parent_code"] = f"chain.{index - 1:03d}"
        nodes.append(item)
    edges = [
        {"from": f"chain.{index - 1:03d}", "to": f"chain.{index:03d}"}
        for index in range(1, depth)
    ]
    return json.dumps(
        {
            "meta": {
                "stage_tag": "middle",
                "subject": "math",
                "source_ref": "fixture-parent-chain@v1",
                "version": "fixture-parent-chain-2026.01",
                "license": "fixture-only hand-written sample",
            },
            "nodes": nodes,
            "edges": edges,
        },
        ensure_ascii=False,
    )


@contextmanager
def count_statements(database: Database):
    """Record every SQL statement the database engine executes."""

    statements: list[str] = []

    def _record(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001
        statements.append(statement)

    event.listen(database.engine.sync_engine, "before_cursor_execute", _record)
    try:
        yield statements
    finally:
        event.remove(database.engine.sync_engine, "before_cursor_execute", _record)


async def test_parent_chain_import_uses_batched_lookups(db: Database) -> None:
    payload = parent_chain_document()

    with count_statements(db) as first_statements:
        first = await import_taxonomy(db, text=payload)

    assert first.nodes_created == PARENT_CHAIN_NODES
    assert first.edges_created == PARENT_CHAIN_NODES - 1
    # 107 statements before the batch fix (99 parent SELECTs + per-node gets).
    assert len(first_statements) < 20, first_statements
    assert not [
        warning for warning in first.warnings if warning.code == "parent_missing"
    ]

    # Every link is still resolved to the previous node, in one version.
    store = SqlKnowledgeStore(db)
    items, total = await store.list_nodes(stage_tag="middle", limit=200)
    assert total == PARENT_CHAIN_NODES
    by_code = {item["code"]: item for item in items}
    assert by_code["chain.000"]["parent_id"] is None
    for index in range(1, PARENT_CHAIN_NODES):
        assert by_code[f"chain.{index:03d}"]["parent_id"] == by_code[
            f"chain.{index - 1:03d}"
        ]["id"]
        assert by_code[f"chain.{index:03d}"]["graph_version"] == (
            "fixture-parent-chain-2026.01"
        )

    # Re-import stays idempotent and equally cheap (5 statements measured).
    with count_statements(db) as second_statements:
        second = await import_taxonomy(db, text=payload)

    assert second.nodes_created == 0
    assert second.nodes_updated == PARENT_CHAIN_NODES
    assert second.edges_created == 0
    assert second.edges_skipped == PARENT_CHAIN_NODES - 1
    assert len(second_statements) < 20, second_statements
    assert await counts(db) == (PARENT_CHAIN_NODES, PARENT_CHAIN_NODES - 1)
    # Parent links survive the idempotent update.
    again, _ = await store.list_nodes(stage_tag="middle", limit=200)
    again_by_code = {item["code"]: item for item in again}
    assert again_by_code["chain.099"]["parent_id"] == again_by_code["chain.098"]["id"]
