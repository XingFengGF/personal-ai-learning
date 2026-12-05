"""Import an external knowledge taxonomy into the public knowledge graph.

This module is the real counterpart of :mod:`app.modules.knowledge.seed`: the
seed file ships **ten hand-written example nodes** that only exist so the module
has something to render in development, while production graphs come from an
upstream taxonomy (project book 8.4 mentions ``cn-math-taxonomy``). The importer
here is deliberately *generic*: it does not ship, mirror or generate upstream
data. Operators fetch the upstream file themselves, check its licence, and point
``--path`` at it.

Pipeline::

    file/jsonl/csv -> RawDocument -> PreparedGraph -> knowledge_nodes/edges

Design rules (8.4 / 2420-2433):

* provenance is mandatory **in spirit**: ``source_ref`` / ``license`` /
  ``graph_version`` travel from ``meta`` (or CLI flags) to every row; missing
  values only warn because a dry pass over a new file must stay cheap, but the
  warning is loud and reproducible;
* idempotency: nodes upsert on ``(stage_tag, code, graph_version)``, edges on
  ``(from_node_id, to_node_id, relation_type, graph_version)`` — importing the
  same version twice must not add a single row, while a new ``graph_version``
  keeps the previous version's rows (history) instead of overwriting them;
  an edge whose upstream ``weight`` changed is updated (``edges_updated``),
  not skipped;
* validation rejects structural lies (missing id/name, duplicate codes, dangling
  edges, self loops, cross-stage edges) and merely *warns* on prerequisite
  cycles, because K12 knowledge graphs legitimately contain cycles and every
  traversal in this repo is visited-guarded;
* one transaction per batch: a failure half-way leaves zero rows behind. Huge
  files may opt into commit-every-N (``--commit-every``), which is documented as
  a weaker guarantee.

Supported input formats are detected from the file suffix and fall back to
content sniffing:

* **JSON** — ``{"nodes": [...], "edges": [...], "meta": {...}}``; a bare array of
  records is also accepted and classified per item;
* **JSONL** — one JSON object per line (node, edge, or a ``{"kind": "meta"}``
  line); blank lines and ``#`` comments are ignored;
* **CSV/TSV** — header row, every row classified as node or edge.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.kernel.db.database import Database
from app.kernel.errors import ValidationFailed
from app.modules.knowledge.importers.mapping import (
    MappingSpec,
    as_mapping_spec,
    classify,
    pick,
    require,
)
from app.modules.knowledge.models import RELATION_TYPES
from app.modules.knowledge.service import GraphEdgeSpec, GraphNodeSpec, write_graph

logger = logging.getLogger(__name__)

__all__ = [
    "DEFAULT_CHUNK_SIZE",
    "FORMATS",
    "ImportCounters",
    "ImportReport",
    "ImportWarning",
    "PreparedEdge",
    "PreparedGraph",
    "PreparedNode",
    "RawDocument",
    "TaxonomyError",
    "TaxonomyParseError",
    "TaxonomyValidationError",
    "detect_format",
    "document_from_text",
    "import_taxonomy",
    "load_document",
    "prepare_graph",
]

FORMATS: tuple[str, ...] = ("auto", "json", "jsonl", "csv")
DEFAULT_CHUNK_SIZE = 500

PREREQUISITE = "prerequisite"

# Upstream files spell the relation in Chinese / with synonyms; anything not in
# ``RELATION_TYPES`` after normalisation is skipped with a warning instead of
# silently dropping the whole file.
_RELATION_SYNONYMS: dict[str, str] = {
    "prerequisite": PREREQUISITE,
    "prereq": PREREQUISITE,
    "requires": PREREQUISITE,
    "pre": PREREQUISITE,
    "先修": PREREQUISITE,
    "前置": PREREQUISITE,
    "依赖": PREREQUISITE,
    "unknown": "unknown",
    "未知": "unknown",
}

_META_LICENSE_KEYS = ("license", "license_ref", "licence")
_META_SOURCE_KEYS = ("source_ref", "source", "upstream", "provenance")
_META_VERSION_KEYS = ("graph_version", "version")
_META_STAGE_KEYS = ("stage_tag", "stage")
_META_SUBJECT_KEYS = ("subject",)

_MAX_CODE = 160
_MAX_NAME = 200
_MAX_SUBJECT = 64
_MAX_STAGE = 32
_MAX_REPORTED_CYCLES = 20


class TaxonomyError(Exception):
    """Base class for every expected importer failure.

    ``code`` is stable and machine readable; the CLI maps it to an exit code so
    scripts can distinguish "bad input" (2) from "database blew up" (1).
    """

    code = "taxonomy_error"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        detail: Mapping[str, Any] | None = None,
    ) -> None:
        self.message = message
        self.detail = dict(detail or {})
        if code is not None:
            self.code = code
        super().__init__(message)


class TaxonomyParseError(TaxonomyError):
    """The file could not be decoded / has the wrong shape."""

    code = "parse_error"


class TaxonomyValidationError(TaxonomyError):
    """A decoded record violates the knowledge-graph invariants."""

    code = "validation_error"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        field_name: str | None = None,
        record_index: int | None = None,
        detail: Mapping[str, Any] | None = None,
    ) -> None:
        self.field_name = field_name
        self.record_index = record_index
        extra = dict(detail or {})
        if field_name is not None:
            extra.setdefault("field", field_name)
        if record_index is not None:
            extra.setdefault("record_index", record_index)
        super().__init__(message, code=code, detail=extra)


# ---------------------------------------------------------------------------
# Value objects
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class ImportWarning:
    """Non-fatal data-quality signal collected during import."""

    code: str
    message: str
    detail: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "detail": dict(self.detail)}

    def __str__(self) -> str:
        return f"[{self.code}] {self.message}"


@dataclass(slots=True)
class RawDocument:
    """Decoded but unvalidated records."""

    nodes: list[dict[str, Any]] = field(default_factory=list)
    edges: list[dict[str, Any]] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)
    format: str = "json"
    source: str = "<memory>"

    @property
    def record_count(self) -> int:
        return len(self.nodes) + len(self.edges)


@dataclass(frozen=True, slots=True)
class PreparedNode:
    index: int
    code: str
    name: str
    stage_tag: str
    subject: str
    description: str | None
    parent_code: str | None
    ordinal: int
    metadata: dict[str, Any]
    source_ref: str | None
    license_ref: str | None
    graph_version: str | None

    @property
    def key(self) -> tuple[str, str]:
        return (self.stage_tag, self.code)


@dataclass(frozen=True, slots=True)
class PreparedEdge:
    index: int
    from_code: str
    to_code: str
    from_stage_tag: str
    to_stage_tag: str
    relation_type: str
    weight: float
    source_ref: str | None
    graph_version: str | None

    @property
    def from_key(self) -> tuple[str, str]:
        return (self.from_stage_tag, self.from_code)

    @property
    def to_key(self) -> tuple[str, str]:
        return (self.to_stage_tag, self.to_code)


@dataclass(slots=True)
class PreparedGraph:
    nodes: list[PreparedNode]
    edges: list[PreparedEdge]
    warnings: list[ImportWarning]
    meta: dict[str, Any]
    format: str
    source: str
    stage_tag: str | None
    subject: str | None
    graph_version: str | None
    source_ref: str | None
    license_ref: str | None
    ignored_edges: int = 0
    cycles: int = 0

    @property
    def node_keys(self) -> set[tuple[str, str]]:
        return {node.key for node in self.nodes}


@dataclass(slots=True)
class ImportCounters:
    nodes_created: int = 0
    nodes_updated: int = 0
    edges_created: int = 0
    edges_updated: int = 0
    edges_skipped: int = 0

    def add(self, other: ImportCounters) -> None:
        self.nodes_created += other.nodes_created
        self.nodes_updated += other.nodes_updated
        self.edges_created += other.edges_created
        self.edges_updated += other.edges_updated
        self.edges_skipped += other.edges_skipped


@dataclass(slots=True)
class ImportReport:
    """Result of one import run; ``as_dict`` is the CLI ``--json`` payload."""

    nodes_created: int
    nodes_updated: int
    edges_created: int
    edges_updated: int
    edges_skipped: int
    ignored_edges: int
    cycles: int
    warnings: list[ImportWarning]
    graph_version: str | None
    source_ref: str | None
    license_ref: str | None
    stage_tag: str | None
    subject: str | None
    dry_run: bool
    format: str
    source: str
    total_nodes: int
    total_edges: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "nodes_created": self.nodes_created,
            "nodes_updated": self.nodes_updated,
            "edges_created": self.edges_created,
            "edges_updated": self.edges_updated,
            "edges_skipped": self.edges_skipped,
            "ignored_edges": self.ignored_edges,
            "cycles": self.cycles,
            "warnings": [warning.as_dict() for warning in self.warnings],
            "graph_version": self.graph_version,
            "source_ref": self.source_ref,
            "license_ref": self.license_ref,
            "stage_tag": self.stage_tag,
            "subject": self.subject,
            "dry_run": self.dry_run,
            "format": self.format,
            "source": self.source,
            "total_nodes": self.total_nodes,
            "total_edges": self.total_edges,
        }


# ---------------------------------------------------------------------------
# Format detection & decoding
# ---------------------------------------------------------------------------
_SUFFIX_FORMATS: dict[str, str] = {
    ".json": "json",
    ".jsonl": "jsonl",
    ".ndjson": "jsonl",
    ".jsonlines": "jsonl",
    ".csv": "csv",
    ".tsv": "csv",
}


def detect_format(*, path: str | Path | None = None, text: str | None = None) -> str:
    """Return ``json`` / ``jsonl`` / ``csv`` for a file or a text blob."""

    if path is not None and str(path) != "-":
        suffix = Path(path).suffix.lower()
        if suffix in _SUFFIX_FORMATS:
            return _SUFFIX_FORMATS[suffix]
    if text is None and path is not None:
        text = Path(path).read_text(encoding="utf-8-sig")
    if text is None:
        raise TaxonomyParseError("无法判断格式：既没有路径也没有内容")
    stripped = text.lstrip("\ufeff \t\r\n")
    if not stripped:
        raise TaxonomyParseError("输入为空，无法判断格式")
    if stripped[0] == "[":
        return "json"
    if stripped[0] == "{":
        try:
            json.loads(stripped)
        except json.JSONDecodeError:
            return "jsonl"
        return "json"
    lowered = stripped.splitlines()[0].lstrip("\ufeff ")
    if "," in lowered or "\t" in lowered or ";" in lowered:
        return "csv"
    raise TaxonomyParseError(
        "无法判断格式：请显式传 --format json|jsonl|csv（首行不是 JSON 也不是 CSV 表头）"
    )


def _as_record(value: Any, *, where: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise TaxonomyParseError(f"{where} 必须是 JSON 对象，收到：{type(value).__name__}")
    return {str(key): item for key, item in value.items()}


def _edge_pair(entry: Any) -> Any:
    if isinstance(entry, (list, tuple)) and len(entry) == 2:
        first, second = entry
        return {"from": first, "to": second}
    return entry


def _meta_record(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}


def _document_from_json(payload: Any, *, source: str) -> RawDocument:
    if isinstance(payload, list):
        document = RawDocument(format="json", source=source)
        for index, entry in enumerate(payload):
            record = _as_record(_edge_pair(entry), where=f"第 {index + 1} 条记录")
            kind = classify(record)
            (document.edges if kind == "edge" else document.nodes).append(record)
        return document

    if not isinstance(payload, Mapping):
        raise TaxonomyParseError(
            f"JSON 顶层必须是对象或数组，收到：{type(payload).__name__}"
        )

    keys = set(str(key) for key in payload)
    looks_like_document = bool(
        keys & {"nodes", "edges", "relations", "links"}
    )
    if not looks_like_document:
        record = _as_record(payload, where="JSON 顶层")
        document = RawDocument(format="json", source=source)
        kind = classify(record)
        (document.edges if kind == "edge" else document.nodes).append(record)
        return document

    nodes_raw = payload.get("nodes") or []
    edges_raw = (
        payload.get("edges")
        or payload.get("relations")
        or payload.get("links")
        or []
    )
    if not isinstance(nodes_raw, (list, tuple)):
        raise TaxonomyParseError("JSON 的 nodes 必须是数组")
    if not isinstance(edges_raw, (list, tuple)):
        raise TaxonomyParseError("JSON 的 edges 必须是数组")
    document = RawDocument(
        format="json",
        source=source,
        meta=_meta_record(payload.get("meta")),
    )
    for index, entry in enumerate(nodes_raw):
        document.nodes.append(
            _as_record(entry, where=f"nodes[{index}]")
        )
    for index, entry in enumerate(edges_raw):
        document.edges.append(
            _as_record(_edge_pair(entry), where=f"edges[{index}]")
        )
    return document


def _document_from_jsonl(text: str, *, source: str) -> RawDocument:
    document = RawDocument(format="jsonl", source=source)
    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith("//"):
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError as exc:
            raise TaxonomyParseError(
                f"第 {line_number} 行不是合法 JSON：{exc.msg}（列 {exc.colno}）"
            ) from exc
        record = _as_record(entry, where=f"第 {line_number} 行")
        record_keys = set(record)
        is_meta_line = str(record.get("kind", "")).lower() == "meta" or (
            "meta" in record
            and record_keys <= {"meta", "metadata", "kind", "type"}
        )
        if is_meta_line:
            document.meta.update(_meta_record(record.get("meta") or record))
            continue
        kind = classify(record)
        (document.edges if kind == "edge" else document.nodes).append(record)
    return document


def _document_from_csv(text: str, *, source: str, suffix: str = "") -> RawDocument:
    stripped = text.lstrip("\ufeff")
    first_line = stripped.splitlines()[0] if stripped else ""
    delimiter = "\t" if (suffix == ".tsv" or "\t" in first_line) else ","
    if delimiter == "," and ";" in first_line and "," not in first_line:
        delimiter = ";"
    reader = csv.DictReader(io.StringIO(stripped), delimiter=delimiter)
    if reader.fieldnames is None:
        raise TaxonomyParseError("CSV 缺少表头行")
    document = RawDocument(format="csv", source=source)
    for index, row in enumerate(reader, start=1):
        record = {
            str(key).strip(): (None if value is None or str(value).strip() == "" else value)
            for key, value in row.items()
            if key is not None
        }
        if not any(value is not None for value in record.values()):
            continue
        kind = classify(record)
        (document.edges if kind == "edge" else document.nodes).append(record)
    return document


def document_from_text(
    text: str,
    *,
    fmt: str = "auto",
    source: str = "<memory>",
    suffix: str = "",
) -> RawDocument:
    """Decode ``text`` in ``fmt`` (``auto`` sniffs it)."""

    resolved = fmt.lower()
    if resolved == "auto":
        resolved = detect_format(text=text)
    if resolved == "json":
        try:
            payload = json.loads(text.lstrip("\ufeff"))
        except json.JSONDecodeError as exc:
            raise TaxonomyParseError(
                f"不是合法 JSON：{exc.msg}（第 {exc.lineno} 行第 {exc.colno} 列）"
            ) from exc
        return _document_from_json(payload, source=source)
    if resolved == "jsonl":
        return _document_from_jsonl(text.lstrip("\ufeff"), source=source)
    if resolved == "csv":
        return _document_from_csv(text.lstrip("\ufeff"), source=source, suffix=suffix)
    raise TaxonomyParseError(
        f"不支持的格式 {fmt!r}；可选：{', '.join(FORMATS)}"
    )


def load_document(
    path: str | Path,
    *,
    fmt: str = "auto",
) -> RawDocument:
    """Read ``path`` and decode it into a :class:`RawDocument`.

    Untyped JSONL/CSV rows are classified with the built-in aliases here;
    :func:`import_taxonomy` re-classifies them with the operator mapping when one
    is supplied.
    """

    if str(path) == "-":
        text = sys.stdin.read()
        document = document_from_text(text, fmt=fmt, source="<stdin>")
        _sanity_check_document(document)
        return document

    file_path = Path(path)
    if not file_path.exists():
        raise TaxonomyParseError(f"输入文件不存在：{file_path}")
    if not file_path.is_file():
        raise TaxonomyParseError(f"输入路径不是文件：{file_path}")
    try:
        text = file_path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise TaxonomyParseError(
            f"{file_path} 不是 UTF-8 文本（上游文件请先转成 UTF-8）：{exc}"
        ) from exc
    resolved = fmt.lower()
    if resolved == "auto":
        resolved = detect_format(path=file_path, text=text)
    document = document_from_text(
        text,
        fmt=resolved,
        source=str(file_path),
        suffix=file_path.suffix.lower(),
    )
    _sanity_check_document(document)
    return document


def _sanity_check_document(document: RawDocument) -> None:
    if document.record_count == 0:
        raise TaxonomyParseError(
            f"{document.source} 里没有可导入的记录（nodes=0 edges=0）"
        )


# ---------------------------------------------------------------------------
# Preparation & validation
# ---------------------------------------------------------------------------
def _meta_first(meta: Mapping[str, Any], keys: Sequence[str]) -> Any:
    for key in keys:
        value = meta.get(key)
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        return value
    return None


def _text(value: Any, *, what: str, limit: int) -> str:
    if not isinstance(value, str):
        value = str(value)
    cleaned = value.strip()
    if not cleaned:
        raise TaxonomyValidationError(f"{what}不能为空", field_name=what)
    if len(cleaned) > limit:
        raise TaxonomyValidationError(
            f"{what}超长（{len(cleaned)} > {limit} 字符）：{cleaned[:40]}…",
            field_name=what,
            detail={"length": len(cleaned), "limit": limit},
        )
    return cleaned


def _optional_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _int_field(value: Any, *, what: str, index: int, default: int | None = None) -> int:
    if value is None:
        if default is None:
            raise TaxonomyValidationError(
                f"{what}缺失", field_name=what, record_index=index
            )
        return default
    if isinstance(value, bool):
        raise TaxonomyValidationError(
            f"{what}不能是布尔值", field_name=what, record_index=index
        )
    try:
        if isinstance(value, str):
            return int(value.strip())
        return int(value)
    except (TypeError, ValueError) as exc:
        raise TaxonomyValidationError(
            f"{what}必须是整数，收到：{value!r}",
            code="invalid_field_type",
            field_name=what,
            record_index=index,
        ) from exc


def _float_field(value: Any, *, what: str, index: int, default: float) -> float:
    if value is None:
        return default
    try:
        return float(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise TaxonomyValidationError(
            f"{what}必须是数字，收到：{value!r}",
            code="invalid_field_type",
            field_name=what,
            record_index=index,
        ) from exc


def _dict_field(value: Any, *, what: str, index: int) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise TaxonomyValidationError(
            f"{what}必须是 JSON 对象，收到：{type(value).__name__}",
            code="invalid_field_type",
            field_name=what,
            record_index=index,
        )
    return {str(key): item for key, item in value.items()}


def _prepare_node(
    record: Mapping[str, Any],
    *,
    index: int,
    mapping: MappingSpec,
    default_stage: str | None,
    default_subject: str | None,
    default_source_ref: str | None,
    default_license_ref: str | None,
    default_graph_version: str | None,
) -> PreparedNode:
    code = _text(
        require(record, "code", kind="node", mapping=mapping, record_index=index),
        what="知识点 code",
        limit=_MAX_CODE,
    )
    name = _text(
        require(record, "name", kind="node", mapping=mapping, record_index=index),
        what="知识点 name",
        limit=_MAX_NAME,
    )
    stage_value = _optional_text(
        pick(record, "stage_tag", kind="node", mapping=mapping)[1]
    ) or default_stage
    if stage_value is None:
        raise TaxonomyValidationError(
            f"节点 {code} 缺少 stage_tag：请用 --stage-tag 或节点字段 stage/stage_tag 指定",
            code="missing_stage_tag",
            field_name="stage_tag",
            record_index=index,
            detail={"code": code},
        )
    stage_tag = _text(stage_value, what="学段", limit=_MAX_STAGE)

    subject_value = _optional_text(
        pick(record, "subject", kind="node", mapping=mapping)[1]
    ) or default_subject
    if subject_value is None:
        raise TaxonomyValidationError(
            f"节点 {code} 缺少 subject：请用 --subject 或节点字段 subject 指定",
            code="missing_subject",
            field_name="subject",
            record_index=index,
            detail={"code": code},
        )
    subject = _text(subject_value, what="学科", limit=_MAX_SUBJECT)

    description = _optional_text(
        pick(record, "description", kind="node", mapping=mapping)[1]
    )
    parent_code = _optional_text(
        pick(record, "parent_code", kind="node", mapping=mapping)[1]
    )
    if parent_code is not None and parent_code == code:
        raise TaxonomyValidationError(
            f"节点 {code} 的 parent 指向自身",
            code="self_parent",
            field_name="parent_code",
            record_index=index,
        )
    ordinal = _int_field(
        pick(record, "ordinal", kind="node", mapping=mapping)[1],
        what=f"节点 {code} 的 ordinal",
        index=index,
        default=(index + 1) * 10,
    )
    metadata = _dict_field(
        pick(record, "metadata", kind="node", mapping=mapping)[1],
        what=f"节点 {code} 的 metadata",
        index=index,
    )
    source_ref = (
        _optional_text(pick(record, "source_ref", kind="node", mapping=mapping)[1])
        or default_source_ref
    )
    license_ref = (
        _optional_text(
            pick(record, "license_ref", kind="node", mapping=mapping)[1]
        )
        or default_license_ref
    )
    graph_version = (
        _optional_text(
            pick(record, "graph_version", kind="node", mapping=mapping)[1]
        )
        or default_graph_version
    )
    return PreparedNode(
        index=index,
        code=code,
        name=name,
        stage_tag=stage_tag,
        subject=subject,
        description=description,
        parent_code=parent_code,
        ordinal=ordinal,
        metadata=metadata,
        source_ref=source_ref,
        license_ref=license_ref,
        graph_version=graph_version,
    )


def _prepare_edges(
    document: RawDocument,
    *,
    mapping: MappingSpec,
    nodes: Sequence[PreparedNode],
    default_stage: str | None,
    default_source_ref: str | None,
    default_graph_version: str | None,
    warnings: list[ImportWarning],
) -> tuple[list[PreparedEdge], int]:
    node_keys = {node.key for node in nodes}
    # Endpoint stages are taken from the referenced nodes whenever the edge record
    # does not spell them out; this is what makes "cross-stage edge" detectable
    # even when the file mixes stages without repeating the tag on each edge.
    stages_by_code: dict[str, set[str]] = {}
    for node in nodes:
        stages_by_code.setdefault(node.code, set()).add(node.stage_tag)
    stages_seen = {node.stage_tag for node in nodes}

    def resolve_stage(raw: Any, code: str) -> str | None:
        explicit = _optional_text(raw)
        if explicit:
            return explicit
        known = stages_by_code.get(code)
        if known and len(known) == 1:
            return next(iter(known))
        if default_stage:
            return default_stage
        if known:
            raise TaxonomyValidationError(
                f"知识点 code {code} 在多个学段出现，边必须写明 from_stage_tag/to_stage_tag",
                code="ambiguous_stage_tag",
                field_name="stage_tag",
                detail={"code": code, "stages": sorted(known)},
            )
        return None

    edges: list[PreparedEdge] = []
    ignored = 0
    for index, record in enumerate(document.edges):
        from_code = _text(
            require(record, "from_code", kind="edge", mapping=mapping, record_index=index),
            what="边 from",
            limit=_MAX_CODE,
        )
        to_code = _text(
            require(record, "to_code", kind="edge", mapping=mapping, record_index=index),
            what="边 to",
            limit=_MAX_CODE,
        )
        relation_raw = pick(record, "relation_type", kind="edge", mapping=mapping)[1]
        relation = _optional_text(relation_raw) or PREREQUISITE
        normalised = _RELATION_SYNONYMS.get(relation.strip().lower(), relation.strip().lower())
        if normalised not in RELATION_TYPES:
            ignored += 1
            warnings.append(
                ImportWarning(
                    code="relation_unsupported",
                    message=(
                        f"边 {from_code} -> {to_code} 的关系类型 {relation!r} 不在 "
                        f"{list(RELATION_TYPES)} 中，已跳过"
                    ),
                    detail={"from": from_code, "to": to_code, "relation": relation},
                )
            )
            continue

        from_stage = resolve_stage(
            pick(record, "from_stage_tag", kind="edge", mapping=mapping)[1],
            from_code,
        )
        to_stage = resolve_stage(
            pick(record, "to_stage_tag", kind="edge", mapping=mapping)[1],
            to_code,
        )
        if from_stage is None or to_stage is None:
            if len(stages_seen) == 1:
                from_stage = to_stage = next(iter(stages_seen))
            else:
                raise TaxonomyValidationError(
                    f"边 {from_code} -> {to_code} 无法确定学段："
                    "请用 --stage-tag 或边字段 from_stage_tag/to_stage_tag 指定",
                    code="missing_stage_tag",
                    field_name="stage_tag",
                    record_index=index,
                    detail={"from": from_code, "to": to_code},
                )

        if from_code == to_code and from_stage == to_stage:
            raise TaxonomyValidationError(
                f"边 {from_code} -> {to_code} 是自环（from 与 to 相同）",
                code="self_loop",
                field_name="from_code",
                record_index=index,
                detail={"code": from_code},
            )
        if from_stage != to_stage:
            raise TaxonomyValidationError(
                f"边 {from_code} -> {to_code} 跨学段（{from_stage} != {to_stage}）："
                "公共图谱禁止跨 stage 边",
                code="cross_stage_edge",
                field_name="stage_tag",
                record_index=index,
                detail={
                    "from": from_code,
                    "to": to_code,
                    "from_stage_tag": from_stage,
                    "to_stage_tag": to_stage,
                },
            )
        # Local (same-file) dangling check: a code absent from the file may still
        # exist in the database, so the authoritative check runs at write time.
        if (from_stage, from_code) not in node_keys or (to_stage, to_code) not in node_keys:
            logger.debug(
                "边 %s -> %s 的端点不在本次文件内，写入阶段再核对数据库",
                from_code,
                to_code,
            )

        weight = _float_field(
            pick(record, "weight", kind="edge", mapping=mapping)[1],
            what=f"边 {from_code} -> {to_code} 的 weight",
            index=index,
            default=1.0,
        )
        edges.append(
            PreparedEdge(
                index=index,
                from_code=from_code,
                to_code=to_code,
                from_stage_tag=from_stage,
                to_stage_tag=to_stage,
                relation_type=normalised,
                weight=weight,
                source_ref=(
                    _optional_text(
                        pick(record, "source_ref", kind="edge", mapping=mapping)[1]
                    )
                    or default_source_ref
                ),
                graph_version=(
                    _optional_text(
                        pick(record, "graph_version", kind="edge", mapping=mapping)[1]
                    )
                    or default_graph_version
                ),
            )
        )
    return edges, ignored


def _find_cycles(
    edges: Iterable[PreparedEdge],
    *,
    limit: int = _MAX_REPORTED_CYCLES,
) -> tuple[int, list[list[str]]]:
    """Return ``(cycle_count, sample_paths)`` for prerequisite cycles.

    Iterative DFS: ``color`` marks nodes on the current stack; every edge back
    into a node of that colour closes a cycle. Graphs are allowed to contain
    cycles (8.4) — the caller only records a warning.
    """

    adjacency: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for edge in edges:
        adjacency.setdefault(edge.from_key, []).append(edge.to_key)

    color: dict[tuple[str, str], int] = {}
    count = 0
    samples: list[list[str]] = []
    for start in adjacency:
        if color.get(start):
            continue
        color[start] = 1
        stack: list[tuple[tuple[str, str], Iterable[tuple[str, str]]]] = [
            (start, iter(adjacency.get(start, ())))
        ]
        path: list[tuple[str, str]] = [start]
        while stack:
            node, neighbours = stack[-1]
            descended = False
            for neighbour in neighbours:
                state = color.get(neighbour, 0)
                if state == 1:
                    count += 1
                    if len(samples) < limit:
                        try:
                            offset = path.index(neighbour)
                        except ValueError:
                            offset = 0
                        loop = path[offset:] + [neighbour]
                        samples.append([code for _stage, code in loop])
                    continue
                if state == 0:
                    color[neighbour] = 1
                    stack.append(
                        (neighbour, iter(adjacency.get(neighbour, ())))
                    )
                    path.append(neighbour)
                    descended = True
                    break
            if not descended:
                color[node] = 2
                stack.pop()
                path.pop()
    return count, samples


def prepare_graph(
    document: RawDocument,
    *,
    mapping: MappingSpec | str | Path | Mapping[str, Any] | None = None,
    stage_tag: str | None = None,
    subject: str | None = None,
    graph_version: str | None = None,
    source_ref: str | None = None,
    license_ref: str | None = None,
) -> PreparedGraph:
    """Validate a :class:`RawDocument` and return the writable plan.

    Raises:
        TaxonomyValidationError: missing id/name, duplicate ``(stage, code)``,
            self loop, cross-stage edge, bad field type.
    """

    spec = as_mapping_spec(mapping)
    meta = dict(document.meta)
    warnings: list[ImportWarning] = []

    # CLI flags are authoritative: they let one file be imported under several
    # stage tags (a stage-scoped copy) without editing the file.
    resolved_stage = _optional_text(stage_tag) or _optional_text(
        _meta_first(meta, _META_STAGE_KEYS)
    )
    resolved_subject = _optional_text(subject) or _optional_text(
        _meta_first(meta, _META_SUBJECT_KEYS)
    )
    resolved_source = _optional_text(source_ref) or _optional_text(
        _meta_first(meta, _META_SOURCE_KEYS)
    )
    resolved_license = _optional_text(license_ref) or _optional_text(
        _meta_first(meta, _META_LICENSE_KEYS)
    )
    resolved_version = _optional_text(graph_version) or _optional_text(
        _meta_first(meta, _META_VERSION_KEYS)
    )

    nodes: list[PreparedNode] = []
    seen: dict[tuple[str, str], int] = {}
    for index, record in enumerate(document.nodes):
        node = _prepare_node(
            record,
            index=index,
            mapping=spec,
            default_stage=resolved_stage,
            default_subject=resolved_subject,
            default_source_ref=resolved_source,
            default_license_ref=resolved_license,
            default_graph_version=resolved_version,
        )
        if node.key in seen:
            raise TaxonomyValidationError(
                f"知识点 code 重复：{node.code}（学段 {node.stage_tag}，"
                f"记录 {seen[node.key] + 1} 与 {index + 1}）",
                code="duplicate_code",
                field_name="code",
                record_index=index,
                detail={
                    "code": node.code,
                    "stage_tag": node.stage_tag,
                    "first_index": seen[node.key],
                },
            )
        seen[node.key] = index
        nodes.append(node)

    edges, ignored = _prepare_edges(
        document,
        mapping=spec,
        nodes=nodes,
        default_stage=resolved_stage,
        default_source_ref=resolved_source,
        default_graph_version=resolved_version,
        warnings=warnings,
    )

    cycles, samples = _find_cycles(edges)
    if cycles:
        warnings.append(
            ImportWarning(
                code="cycle",
                message=(
                    f"检测到 {cycles} 条回边（先修环）：导入继续，"
                    "所有遍历都有 visited 保护；请人工抽检确认是否上游错误"
                ),
                detail={"count": cycles, "samples": samples},
            )
        )

    if not resolved_license:
        warnings.append(
            ImportWarning(
                code="license_missing",
                message=(
                    "缺少 license/license_ref：按 8.4 规则 4，导入前必须核对并"
                    "归档上游数据许可证；本次导入继续但 `license_ref` 为空"
                ),
                detail={"meta_keys": sorted(meta)},
            )
        )
    if not resolved_source:
        warnings.append(
            ImportWarning(
                code="source_ref_missing",
                message=(
                    "缺少 source_ref：8.4 要求每个节点记录来源，"
                    "建议用 --source-ref 或 meta.source_ref 指定（如 "
                    "'cn-math-taxonomy@vYYYY.MM.DD'）"
                ),
                detail={"meta_keys": sorted(meta)},
            )
        )
    if not resolved_version:
        warnings.append(
            ImportWarning(
                code="graph_version_missing",
                message=(
                    "缺少 graph_version：换版本后无法区分新旧先验，"
                    "建议用 --graph-version 或 meta.version 指定"
                ),
                detail={"meta_keys": sorted(meta)},
            )
        )

    if not nodes:
        warnings.append(
            ImportWarning(
                code="no_nodes",
                message="文件里没有节点，只导入了边；请确认上游格式",
                detail={"edges": len(edges)},
            )
        )

    return PreparedGraph(
        nodes=nodes,
        edges=edges,
        warnings=warnings,
        meta=meta,
        format=document.format,
        source=document.source,
        stage_tag=resolved_stage,
        subject=resolved_subject,
        graph_version=resolved_version,
        source_ref=resolved_source,
        license_ref=resolved_license,
        ignored_edges=ignored,
        cycles=cycles,
    )


# ---------------------------------------------------------------------------
# Database write
#
# The importer does **not** touch ``knowledge_nodes`` / ``knowledge_edges``
# directly. It converts the validated :class:`PreparedGraph` into the same
# :class:`GraphNodeSpec` / :class:`GraphEdgeSpec` objects the HTTP route builds
# and calls :func:`app.modules.knowledge.service.write_graph`. One write core is
# what keeps the CLI and ``POST /graph/import`` from drifting:
#
# * the node natural key is ``(stage_tag, code, graph_version)``, so a new
#   ``graph_version`` adds a new generation of rows and never rewrites the old
#   one (nodes and edges of one version always agree);
# * the edge key is ``(from, to, relation_type, graph_version)``: importing the
#   same version twice does not add rows, but an upstream ``weight`` correction
#   updates the stored edge (``edges_updated``) instead of being skipped;
# * the new version's nodes carry ``metadata.previous_graph_versions`` so an
#   operator can walk back to the old generation without the import log.
# ---------------------------------------------------------------------------
def _node_specs(graph: PreparedGraph) -> list[GraphNodeSpec]:
    """Convert prepared nodes to the shared write core's input."""

    return [
        GraphNodeSpec(
            stage_tag=node.stage_tag,
            code=node.code,
            name=node.name,
            subject=node.subject,
            description=node.description,
            parent_code=node.parent_code,
            ordinal=node.ordinal,
            metadata=dict(node.metadata) if node.metadata else None,
            source_ref=node.source_ref or graph.source_ref,
            license_ref=node.license_ref or graph.license_ref,
            graph_version=node.graph_version or graph.graph_version,
        )
        for node in graph.nodes
    ]


def _edge_specs(graph: PreparedGraph) -> list[GraphEdgeSpec]:
    """Convert prepared edges to the shared write core's input."""

    return [
        GraphEdgeSpec(
            from_code=edge.from_code,
            to_code=edge.to_code,
            from_stage_tag=edge.from_stage_tag,
            to_stage_tag=edge.to_stage_tag,
            relation_type=edge.relation_type,
            weight=edge.weight,
            source_ref=edge.source_ref or graph.source_ref,
            graph_version=edge.graph_version or graph.graph_version,
        )
        for edge in graph.edges
    ]


def _as_taxonomy_error(exc: ValidationFailed) -> TaxonomyValidationError:
    """Map a kernel ``ValidationFailed`` to this module's error type.

    ``write_graph`` reports unknown edge endpoints as ``unknown_code`` because
    that is the public HTTP code; the CLI has always documented the same
    failure as ``dangling_edge``, so both spellings collapse to the historical
    name here (scripts and docs depend on it).
    """

    details = dict(exc.details or {})
    code = exc.code or "write_failed"
    if code in {"unknown_code", "dangling_edge"}:
        code = "dangling_edge"
    field_name = details.get("field")
    return TaxonomyValidationError(
        exc.message,
        code=code,
        field_name=str(field_name) if isinstance(field_name, str) else None,
        detail=details,
    )


async def _write(
    db: Database,
    graph: PreparedGraph,
    *,
    chunk_size: int,
    atomic: bool,
    dry_run: bool,
    on_progress: Callable[[str], None] | None,
) -> ImportCounters:
    """Call the shared write core and translate its result / errors."""

    try:
        result = await write_graph(
            db,
            _node_specs(graph),
            _edge_specs(graph),
            chunk_size=chunk_size,
            atomic=atomic,
            strict_parents=False,
            dry_run=dry_run,
            unknown_code_error="dangling_edge",
            on_progress=on_progress,
        )
    except ValidationFailed as exc:
        raise _as_taxonomy_error(exc) from exc
    graph.warnings.extend(
        ImportWarning(
            code=str(item.get("code") or "write_warning"),
            message=str(item.get("message") or ""),
            detail=dict(item.get("detail") or {}),
        )
        for item in result.warnings
    )
    return ImportCounters(
        nodes_created=result.nodes_created,
        nodes_updated=result.nodes_updated,
        edges_created=result.edges_created,
        edges_updated=result.edges_updated,
        edges_skipped=result.edges_skipped,
    )


async def import_taxonomy(
    db: Database,
    path: str | Path | None = None,
    *,
    text: str | None = None,
    fmt: str = "auto",
    mapping: MappingSpec | str | Path | Mapping[str, Any] | None = None,
    dry_run: bool = False,
    graph_version: str | None = None,
    source_ref: str | None = None,
    license_ref: str | None = None,
    stage_tag: str | None = None,
    subject: str | None = None,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    atomic: bool = True,
    on_progress: Callable[[str], None] | None = None,
) -> ImportReport:
    """Import one taxonomy file into ``knowledge_nodes`` / ``knowledge_edges``.

    Args:
        db: kernel database wrapper (one engine).
        path: input file; ``-`` reads stdin. Mutually exclusive with ``text``.
        text: inline content (used by tests and by callers that already fetched
            the file themselves).
        fmt: ``auto`` / ``json`` / ``jsonl`` / ``csv``.
        mapping: explicit field mapping (path, decoded object or spec).
        dry_run: validate and count without writing anything.
        graph_version / source_ref / license_ref / stage_tag / subject: overrides
            for ``meta`` values (CLI wins over the file).
        chunk_size: rows per internal batch (progress granularity, default 500).
        atomic: one transaction for the whole batch (default). ``False`` commits
            every ``chunk_size`` rows and is documented as a weaker guarantee.
        on_progress: called with a human readable line per batch.

    Returns:
        :class:`ImportReport` with counters and warnings.

    Raises:
        TaxonomyParseError: undecodable input.
        TaxonomyValidationError: structural violations (dangling edges are
            detected here, at write time, because the target node may already
            exist in the database).
        MappingError: a required field could not be mapped.
    """

    if (path is None) == (text is None):
        raise ValueError("必须且只能提供 path 或 text 之一")
    resolved_format = (fmt or "auto").lower()
    if resolved_format not in FORMATS:
        raise TaxonomyParseError(
            f"不支持的格式 {fmt!r}；可选：{', '.join(FORMATS)}"
        )
    spec = as_mapping_spec(mapping)
    if text is not None:
        document = document_from_text(text, fmt=resolved_format, source="<text>")
    else:
        document = load_document(str(path), fmt=resolved_format)
    # Classification of untyped rows must see the operator mapping.
    if not spec.is_empty:
        document = _reclassify(document, spec)

    graph = prepare_graph(
        document,
        mapping=spec,
        stage_tag=stage_tag,
        subject=subject,
        graph_version=graph_version,
        source_ref=source_ref,
        license_ref=license_ref,
    )

    chunk = max(1, int(chunk_size))
    counters = await _write(
        db,
        graph,
        chunk_size=chunk,
        atomic=atomic,
        dry_run=dry_run,
        on_progress=on_progress,
    )

    return ImportReport(
        nodes_created=counters.nodes_created,
        nodes_updated=counters.nodes_updated,
        edges_created=counters.edges_created,
        edges_updated=counters.edges_updated,
        edges_skipped=counters.edges_skipped,
        ignored_edges=graph.ignored_edges,
        cycles=graph.cycles,
        warnings=list(graph.warnings),
        graph_version=graph.graph_version,
        source_ref=graph.source_ref,
        license_ref=graph.license_ref,
        stage_tag=graph.stage_tag,
        subject=graph.subject,
        dry_run=dry_run,
        format=graph.format,
        source=graph.source,
        total_nodes=len(graph.nodes),
        total_edges=len(graph.edges),
    )


def _reclassify(document: RawDocument, spec: MappingSpec) -> RawDocument:
    """Re-run node/edge classification with the explicit mapping applied."""

    if spec.is_empty:
        return document
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    for record in document.nodes:
        (edges if classify(record, mapping=spec) == "edge" else nodes).append(record)
    for record in document.edges:
        (edges if classify(record, mapping=spec) == "edge" else nodes).append(record)
    return RawDocument(
        nodes=nodes,
        edges=edges,
        meta=document.meta,
        format=document.format,
        source=document.source,
    )