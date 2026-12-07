"""Field mapping for external taxonomy files.

Upstream taxonomies never agree on field names: one project calls the node
identifier ``id``, another ``code``, a third ``node_id``. This module turns an
arbitrary record into the canonical field set the importer needs.

Two layers of mapping exist:

* **built-in aliases** (:data:`NODE_ALIASES` / :data:`EDGE_ALIASES`) cover the
  common Chinese/English spellings;
* **an explicit mapping file** (``--mapping mapping.json``) lets an operator pin
  one source field per canonical field, e.g.
  ``{"node_id": "id", "node_name": "name", "parent_id": "parent"}``.

Resolution order for one canonical field is: explicit mapping first (when it
names a field that is actually present), then the built-in aliases in order.
When nothing matches, :func:`require` raises :class:`MappingError` naming the
canonical field, the aliases that were tried and the record's own keys, so the
operator can write the mapping file without guessing.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

__all__ = [
    "EDGE_ALIASES",
    "NODE_ALIASES",
    "MappingError",
    "MappingSpec",
    "as_mapping_spec",
    "classify",
    "load_mapping_file",
    "load_preset",
    "parse_mapping",
    "pick",
    "preset_dir",
    "require",
    "spec_fields",
]

# Canonical field -> accepted spellings, most specific first. ``None`` is not a
# valid value: an empty string / empty list counts as "absent".
NODE_ALIASES: dict[str, tuple[str, ...]] = {
    "code": (
        "code",
        "node_code",
        "node_id",
        "id",
        "key",
        "slug",
        "uid",
        "编号",
        "编码",
    ),
    "name": ("name", "node_name", "title", "label", "名称", "知识点", "考点"),
    "description": ("description", "desc", "summary", "definition", "说明", "描述"),
    "parent_code": ("parent_code", "parent_id", "parent", "parent_node_id", "父节点"),
    "stage_tag": ("stage_tag", "stage", "grade_band", "phase", "学段"),
    "subject": ("subject", "discipline", "course", "科目", "学科"),
    "ordinal": ("ordinal", "order", "sort", "sort_order", "seq", "sequence", "序号"),
    "license_ref": ("license_ref", "license", "licence", "许可证"),
    "source_ref": ("source_ref", "provenance", "source_uri", "origin", "来源"),
    "graph_version": ("graph_version", "version", "版本"),
    "metadata": ("metadata", "meta", "extra", "attrs"),
}

EDGE_ALIASES: dict[str, tuple[str, ...]] = {
    "from_code": (
        "from_code",
        "from_id",
        "from",
        "from_node",
        "source_code",
        "source_id",
        "prerequisite",
        "prereq",
        "先修",
        "前置",
    ),
    "to_code": (
        "to_code",
        "to_id",
        "to",
        "to_node",
        "target_code",
        "target_id",
        "target",
        "dependent",
        "后继",
    ),
    "relation_type": ("relation_type", "relation", "edge_type", "type", "kind"),
    "weight": ("weight", "strength", "confidence", "权重"),
    "from_stage_tag": ("from_stage_tag", "from_stage"),
    "to_stage_tag": ("to_stage_tag", "to_stage"),
    "license_ref": ("license_ref", "license", "licence"),
    "source_ref": ("source_ref", "provenance", "origin"),
    "graph_version": ("graph_version", "version"),
}

# Operators may write the *canonical* keys with the wording used by the project
# book (``node_id`` / ``parent_id``) instead of the internal names.
_CANONICAL_SYNONYMS: dict[str, str] = {
    "node_id": "code",
    "node_code": "code",
    "id": "code",
    "node_name": "name",
    "name": "name",
    "title": "name",
    "description": "description",
    "desc": "description",
    "parent_id": "parent_code",
    "parent": "parent_code",
    "parent_code": "parent_code",
    "stage": "stage_tag",
    "stage_tag": "stage_tag",
    "subject": "subject",
    "ordinal": "ordinal",
    "order": "ordinal",
    "from": "from_code",
    "from_id": "from_code",
    "from_code": "from_code",
    "to": "to_code",
    "to_id": "to_code",
    "to_code": "to_code",
    "relation": "relation_type",
    "relation_type": "relation_type",
    "type": "relation_type",
    "weight": "weight",
    "from_stage": "from_stage_tag",
    "from_stage_tag": "from_stage_tag",
    "to_stage": "to_stage_tag",
    "to_stage_tag": "to_stage_tag",
    "license": "license_ref",
    "license_ref": "license_ref",
    "licence": "license_ref",
    "source_ref": "source_ref",
    "graph_version": "graph_version",
    "version": "graph_version",
    "metadata": "metadata",
    "meta": "metadata",
}

_NODE_FIELDS = frozenset(NODE_ALIASES)
_EDGE_FIELDS = frozenset(EDGE_ALIASES)


class MappingError(ValueError):
    """Raised when a mapping file is invalid or a required field is absent."""

    def __init__(
        self,
        message: str,
        *,
        field_name: str | None = None,
        aliases: Sequence[str] = (),
        record_index: int | None = None,
        available: Sequence[str] = (),
    ) -> None:
        self.field_name = field_name
        self.aliases = tuple(aliases)
        self.record_index = record_index
        self.available = tuple(available)
        detail = [message]
        if field_name:
            tried = ", ".join(self.aliases) if self.aliases else "(无)"
            detail.append(f"字段：{field_name}")
            detail.append(f"已尝试别名：{tried}")
        if record_index is not None:
            detail.append(f"记录序号：{record_index}")
        if self.available:
            shown = ", ".join(sorted(str(item) for item in self.available)[:20])
            detail.append(f"记录实际字段：{shown}")
        super().__init__(" | ".join(detail))


@dataclass(frozen=True, slots=True)
class MappingSpec:
    """Explicit canonical-field -> source-field mapping."""

    node: dict[str, str] = field(default_factory=dict)
    edge: dict[str, str] = field(default_factory=dict)

    @property
    def is_empty(self) -> bool:
        return not self.node and not self.edge

    def source_field(self, canonical: str) -> str | None:
        if canonical in self.edge:
            return self.edge[canonical]
        return self.node.get(canonical)


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise MappingError(f"映射文件不存在：{path}") from exc
    except json.JSONDecodeError as exc:
        raise MappingError(f"映射文件不是合法 JSON：{path}（{exc}）") from exc


def load_mapping_file(path: str | Path) -> MappingSpec:
    """Load ``--mapping`` JSON from disk."""

    spec = parse_mapping(_read_json(Path(path)))
    if spec.is_empty:
        raise MappingError(f"映射文件没有任何字段：{path}")
    return spec


def parse_mapping(payload: Any) -> MappingSpec:
    """Validate a decoded mapping document.

    Accepted shapes::

        {"node_id": "id", "node_name": "name", "parent_id": "parent"}
        {"nodes": {"node_id": "id"}, "edges": {"from": "a", "to": "b"}}
    """

    if not isinstance(payload, Mapping):
        raise MappingError("映射文件必须是 JSON 对象")

    node_map: dict[str, str] = {}
    edge_map: dict[str, str] = {}

    nested_nodes = payload.get("nodes")
    nested_edges = payload.get("edges")
    if isinstance(nested_nodes, Mapping) or isinstance(nested_edges, Mapping):
        for canonical, source in (nested_nodes or {}).items():
            if _is_metadata_key(canonical):
                continue
            _assign(node_map, edge_map, str(canonical), source)
        for canonical, source in (nested_edges or {}).items():
            if _is_metadata_key(canonical):
                continue
            _assign(node_map, edge_map, str(canonical), source)
        leftovers = {
            key: value
            for key, value in payload.items()
            if key not in {"nodes", "edges"}
        }
        for canonical, source in leftovers.items():
            if _is_metadata_key(canonical):
                continue
            _assign(node_map, edge_map, str(canonical), source)
        return MappingSpec(node=node_map, edge=edge_map)

    for canonical, source in payload.items():
        if _is_metadata_key(canonical):
            continue
        _assign(node_map, edge_map, str(canonical), source)
    return MappingSpec(node=node_map, edge=edge_map)


def _is_metadata_key(key: Any) -> bool:
    """``_meta``-style keys document a preset; they are never field mappings."""

    return isinstance(key, str) and key.startswith("_")


def preset_dir() -> Path:
    return Path(__file__).with_name("presets")


def load_preset(name: str) -> MappingSpec:
    """Load a named, version-controlled mapping preset (``--preset``).

    Presets live next to this module under ``presets/<name>.json`` and carry a
    ``_meta`` block (source / license / checked_at) so the provenance of a field
    mapping travels with the file instead of living in someone's shell history.
    """

    safe = "".join(char for char in str(name) if char.isalnum() or char in "_-")
    if not safe or safe != str(name):
        raise MappingError(f"预设名不合法：{name!r}")
    path = preset_dir() / f"{safe}.json"
    if not path.is_file():
        available = sorted(item.stem for item in preset_dir().glob("*.json"))
        raise MappingError(
            f"预设不存在：{name!r}；可用：{', '.join(available) or '（无）'}"
        )
    return load_mapping_file(path)


def _assign(
    node_map: dict[str, str],
    edge_map: dict[str, str],
    canonical_raw: str,
    source: Any,
) -> None:
    canonical = _CANONICAL_SYNONYMS.get(canonical_raw)
    if canonical is None:
        allowed = ", ".join(sorted(_CANONICAL_SYNONYMS))
        raise MappingError(
            f"映射文件里的字段名无法识别：{canonical_raw!r}；可用：{allowed}"
        )
    if not isinstance(source, str) or not source.strip():
        raise MappingError(
            f"映射 {canonical_raw!r} 的目标必须是字段名字符串，收到：{source!r}"
        )
    target = source.strip()
    if canonical in _NODE_FIELDS and canonical not in _EDGE_FIELDS:
        node_map[canonical] = target
    elif canonical in _EDGE_FIELDS and canonical not in _NODE_FIELDS:
        edge_map[canonical] = target
    else:
        # Fields shared by nodes and edges (stage / subject / source / license /
        # version / ordinal / metadata) apply to whichever kind the record is.
        node_map[canonical] = target
        edge_map[canonical] = target


def _lookup(record: Mapping[str, Any], source_field: str) -> tuple[bool, Any]:
    """Read ``source_field`` (dotted paths allowed) from ``record``."""

    if source_field in record:
        return True, record[source_field]
    if "." not in source_field:
        return False, None
    current: Any = record
    for part in source_field.split("."):
        if not isinstance(current, Mapping) or part not in current:
            return False, None
        current = current[part]
    return True, current


def _is_empty(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, tuple, set, dict)):
        return not value
    return False


def pick(
    record: Mapping[str, Any],
    canonical: str,
    *,
    kind: str,
    mapping: MappingSpec | None = None,
) -> tuple[bool, Any]:
    """Return ``(found, value)`` for one canonical field of one record."""

    aliases = NODE_ALIASES if kind == "node" else EDGE_ALIASES
    spec = mapping or MappingSpec()
    explicit = spec.source_field(canonical)
    if explicit is not None:
        found, value = _lookup(record, explicit)
        if found and not _is_empty(value):
            return True, value
    for alias in aliases.get(canonical, ()):
        found, value = _lookup(record, alias)
        if found and not _is_empty(value):
            return True, value
    return False, None


def require(
    record: Mapping[str, Any],
    canonical: str,
    *,
    kind: str,
    mapping: MappingSpec | None = None,
    record_index: int | None = None,
) -> Any:
    """Like :func:`pick` but raise :class:`MappingError` when absent."""

    found, value = pick(record, canonical, kind=kind, mapping=mapping)
    if found:
        return value
    aliases = (NODE_ALIASES if kind == "node" else EDGE_ALIASES).get(canonical, ())
    spec = mapping or MappingSpec()
    explicit = spec.source_field(canonical)
    ordered = ((explicit,) if explicit else ()) + tuple(aliases)
    label = "节点" if kind == "node" else "边"
    raise MappingError(
        f"{label}缺少必填字段 {canonical!r}（可用 --mapping 指定来源字段）",
        field_name=canonical,
        aliases=ordered,
        record_index=record_index,
        available=tuple(str(key) for key in record),
    )


def classify(record: Mapping[str, Any], *, mapping: MappingSpec | None = None) -> str:
    """Return ``"node"`` or ``"edge"`` for an untyped record."""

    kind_marker = record.get("kind") or record.get("type")
    if isinstance(kind_marker, str):
        marker = kind_marker.strip().lower()
        if marker in {"edge", "edges", "relation", "prerequisite", "边"}:
            return "edge"
        if marker in {"node", "nodes", "knowledge", "知识点"}:
            return "node"
    has_from, _ = pick(record, "from_code", kind="edge", mapping=mapping)
    has_to, _ = pick(record, "to_code", kind="edge", mapping=mapping)
    if has_from and has_to:
        return "edge"
    return "node"


def as_mapping_spec(
    value: MappingSpec | str | Path | Mapping[str, Any] | None,
) -> MappingSpec:
    """Coerce the public ``mapping`` argument into a :class:`MappingSpec`."""

    if value is None:
        return MappingSpec()
    if isinstance(value, MappingSpec):
        return value
    if isinstance(value, (str, Path)):
        return load_mapping_file(value)
    return parse_mapping(value)


def spec_fields(spec: MappingSpec) -> list[str]:
    """Human readable, stable description of an explicit mapping."""

    items: list[str] = []
    for canonical, source in sorted(spec.node.items()):
        items.append(f"node.{canonical} <- {source}")
    for canonical, source in sorted(spec.edge.items()):
        if spec.node.get(canonical) == source:
            continue
        items.append(f"edge.{canonical} <- {source}")
    return items