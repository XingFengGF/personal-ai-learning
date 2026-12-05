"""Built-in section schemas for the six configurable sections (7.7 + 14.3).

The project book requires ``spaces.settings``-level sections to be validated
before they are hot-published. V1 deliberately does **not** add a JSON-Schema
dependency: :data:`SECTION_SCHEMAS` is a tiny declarative spec (type / range /
required / enum / nested list) evaluated by :func:`validate_section`.

Contract used by :class:`~app.modules.platform.config_service.ConfigService`:

* only the six sections below are validated; every other section passes
  through unchanged (forward compatible);
* validation runs against the **effective** value (defaults + stored override +
  the incoming patch), so partial publishes such as ``{"warn_at": 0.9}`` are
  compared against a complete section rather than rejected for "missing"
  fields that the defaults already supply;
* every issue carries a dotted field path (``budget.warn_at``,
  ``external_egress.allow_list[0].channel``) so the API can answer
  ``422 config_schema_invalid`` with a machine-usable location.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from math import isfinite
from typing import Any

from app.kernel.errors import ValidationFailed

#: Hard cap on reported issues; a malformed whole-section publish should not
#: return a 10k-entry error body.
MAX_ISSUES = 20


@dataclass(frozen=True, slots=True)
class FieldSpec:
    """One declarative validation rule.

    ``kind`` is one of ``object`` / ``list`` / ``int`` / ``number`` / ``str`` /
    ``bool``. ``fields`` describes object members (each child controls its own
    ``required``); ``item`` describes list elements.
    """

    kind: str
    required: bool = False
    minimum: float | None = None
    maximum: float | None = None
    exclusive_minimum: bool = False
    choices: tuple[Any, ...] = ()
    item: "FieldSpec | None" = None
    fields: Mapping[str, "FieldSpec"] = field(default_factory=dict)
    min_items: int | None = None
    max_items: int | None = None
    description: str = ""


@dataclass(frozen=True, slots=True)
class SectionSpec:
    fields: Mapping[str, FieldSpec]
    check: Callable[[Mapping[str, Any], str, list["SchemaIssue"]], None] | None = None


@dataclass(frozen=True, slots=True)
class SchemaIssue:
    path: str
    message: str

    def as_dict(self) -> dict[str, str]:
        return {"path": self.path, "message": self.message}


def _number(
    *,
    required: bool = False,
    minimum: float | None = None,
    maximum: float | None = None,
    description: str = "",
) -> FieldSpec:
    return FieldSpec(
        "number",
        required=required,
        minimum=minimum,
        maximum=maximum,
        description=description,
    )


def _integer(
    *,
    required: bool = False,
    minimum: float | None = None,
    maximum: float | None = None,
    description: str = "",
) -> FieldSpec:
    return FieldSpec(
        "int",
        required=required,
        minimum=minimum,
        maximum=maximum,
        description=description,
    )


def _string(*, required: bool = False, choices: tuple[str, ...] = ()) -> FieldSpec:
    return FieldSpec("str", required=required, choices=choices)


def _boolean(*, required: bool = False) -> FieldSpec:
    return FieldSpec("bool", required=required)


def _object(
    fields: Mapping[str, FieldSpec],
    *,
    required: bool = False,
) -> FieldSpec:
    return FieldSpec("object", required=required, fields=fields)


def _list(
    item: FieldSpec,
    *,
    required: bool = False,
    min_items: int | None = None,
    max_items: int | None = None,
) -> FieldSpec:
    return FieldSpec(
        "list",
        required=required,
        item=item,
        min_items=min_items,
        max_items=max_items,
    )


def _check_difficulty_range(
    value: Mapping[str, Any],
    prefix: str,
    issues: list[SchemaIssue],
) -> None:
    """``aqse.difficulty_range`` must be an ordered ``[low, high]`` pair."""

    candidates = value.get("difficulty_range")
    if isinstance(candidates, list) and len(candidates) == 2:
        low, high = candidates
        if (
            isinstance(low, (int, float))
            and not isinstance(low, bool)
            and isinstance(high, (int, float))
            and not isinstance(high, bool)
            and low > high
        ):
            issues.append(
                SchemaIssue(
                    f"{prefix}.difficulty_range",
                    "下界不能大于上界",
                )
            )


#: The six V1-validated sections, derived from ``kernel/config/defaults.json``.
SECTION_SCHEMAS: dict[str, SectionSpec] = {
    "scheduler": SectionSpec(
        fields={
            "intervals_days": _list(
                _integer(minimum=1, maximum=3650),
                required=True,
                min_items=1,
                max_items=64,
            ),
            "interval_scale": _number(required=True, minimum=0.1, maximum=2.0),
            "half_life_days": _integer(required=True, minimum=1, maximum=3650),
            "prereq_gap_threshold": _number(required=True, minimum=0.0, maximum=1.0),
            "max_interval_days": _integer(required=True, minimum=1, maximum=3650),
            "scheduler_algorithm": _string(
                required=True,
                choices=("fixed_interval", "fsrs"),
            ),
            "scheduler_version": _string(required=True),
        }
    ),
    "tutor": SectionSpec(
        fields={
            "max_hint_level": _integer(required=True, minimum=0, maximum=4),
            "policy": _string(required=True),
            # Contract values are ``tutor.contracts.SolutionView``. ``always`` /
            # ``never`` were the pre-contract spellings and stay accepted so an
            # existing override keeps validating after the rename.
            "solution_view": _string(
                required=True,
                choices=(
                    "on_request",
                    "after_attempt",
                    "after_hint_ladder",
                    "always",
                    "never",
                ),
            ),
            "l0_l4_thresholds": _object(
                {
                    "L1": _integer(minimum=0, maximum=4),
                    "L2": _integer(minimum=0, maximum=4),
                    "L3": _integer(minimum=0, maximum=4),
                    "L4": _integer(minimum=0, maximum=4),
                }
            ),
            "intervention_experiment": _object(
                {
                    "enabled": _boolean(),
                    "split": _string(),
                }
            ),
        }
    ),
    "aqse": SectionSpec(
        fields={
            "difficulty_range": _list(
                _number(minimum=0.0, maximum=1.0),
                required=True,
                min_items=2,
                max_items=2,
            ),
            "weights": _object(
                {
                    "mastery_gap": _number(minimum=0.0, maximum=1.0),
                    "difficulty_fit": _number(minimum=0.0, maximum=1.0),
                    "novelty": _number(minimum=0.0, maximum=1.0),
                    "cost": _number(minimum=0.0, maximum=1.0),
                },
                required=True,
            ),
            "max_per_knowledge_point": _integer(required=True, minimum=1, maximum=20),
        },
        check=_check_difficulty_range,
    ),
    "capacity": SectionSpec(
        fields={
            "daily_new_max": _integer(required=True, minimum=0, maximum=500),
            "daily_review_max": _integer(required=True, minimum=0, maximum=2000),
            "daily_other_max": _integer(required=True, minimum=0, maximum=500),
            "ability_min_per_week": _integer(required=True, minimum=0, maximum=100),
            "exam_prep_max_ratio": _number(required=True, minimum=0.0, maximum=1.0),
            # 6.2.3 时间账本：当日可用分钟数（默认 60 由代码/迁移给，可下调；
            # 0 表示当天不安排）。可选，兼容未携带该键的既有覆盖。
            "daily_minutes": _integer(minimum=0, maximum=1440),
        }
    ),
    "budget": SectionSpec(
        fields={
            "monthly_credits": _object(
                {
                    "text": _number(required=True, minimum=0.0, maximum=1_000_000),
                    "vision": _number(required=True, minimum=0.0, maximum=1_000_000),
                    "embedding": _number(required=True, minimum=0.0, maximum=1_000_000),
                    "parse": _number(required=True, minimum=0.0, maximum=1_000_000),
                },
                required=True,
            ),
            "on_exceed": _string(
                required=True,
                choices=("degrade_to_free_tier", "block", "warn"),
            ),
            "warn_at": _number(required=True, minimum=0.0, maximum=1.0),
            "per_doc_max_credits": _number(
                required=True,
                minimum=0.0,
                maximum=100.0,
            ),
        }
    ),
    "external_egress": SectionSpec(
        fields={
            "allow_list": _list(
                _object(
                    {
                        "channel": _string(
                            required=True,
                            choices=(
                                "llm_text",
                                "llm_vision",
                                "doc_parse",
                                "embedding",
                            ),
                        ),
                        "pii_policy": _string(
                            required=True,
                            choices=("scrub_required", "block"),
                        ),
                        "purpose": _list(_string(), required=True, min_items=1),
                    }
                ),
                required=True,
                max_items=32,
            ),
            "deny_by_default": _boolean(required=True),
            "retention_external_days": _integer(required=True, minimum=0, maximum=3650),
            "audit_every_call": _boolean(required=True),
        }
    ),
}


def _fits_range(spec: FieldSpec, value: float) -> str | None:
    if not isfinite(value):
        return "必须是有限数值"
    if spec.minimum is not None:
        if spec.exclusive_minimum and value <= spec.minimum:
            return f"必须大于 {spec.minimum:g}"
        if not spec.exclusive_minimum and value < spec.minimum:
            return f"不能小于 {spec.minimum:g}"
    if spec.maximum is not None and value > spec.maximum:
        return f"不能大于 {spec.maximum:g}"
    return None


def _validate(
    spec: FieldSpec,
    value: Any,
    path: str,
    issues: list[SchemaIssue],
) -> None:
    if len(issues) >= MAX_ISSUES:
        return
    kind = spec.kind
    if kind == "object":
        if not isinstance(value, Mapping):
            issues.append(SchemaIssue(path, "必须是 JSON object"))
            return
        for name, child in spec.fields.items():
            child_path = f"{path}.{name}" if path else name
            if name not in value or value[name] is None:
                if child.required:
                    issues.append(SchemaIssue(child_path, "必填字段缺失"))
                continue
            _validate(child, value[name], child_path, issues)
        return
    if kind == "list":
        if not isinstance(value, list):
            issues.append(SchemaIssue(path, "必须是 JSON 数组"))
            return
        if spec.min_items is not None and len(value) < spec.min_items:
            issues.append(SchemaIssue(path, f"至少需要 {spec.min_items} 项"))
        if spec.max_items is not None and len(value) > spec.max_items:
            issues.append(SchemaIssue(path, f"最多允许 {spec.max_items} 项"))
        if spec.item is not None:
            for index, element in enumerate(value):
                _validate(spec.item, element, f"{path}[{index}]", issues)
        return
    if kind == "bool":
        if not isinstance(value, bool):
            issues.append(SchemaIssue(path, "必须是布尔值"))
        return
    if kind == "str":
        if not isinstance(value, str):
            issues.append(SchemaIssue(path, "必须是字符串"))
            return
        if spec.choices and value not in spec.choices:
            issues.append(
                SchemaIssue(
                    path,
                    "必须是 " + " / ".join(repr(item) for item in spec.choices) + " 之一",
                )
            )
        return
    if kind == "int":
        if not isinstance(value, int) or isinstance(value, bool):
            issues.append(SchemaIssue(path, "必须是整数"))
            return
        problem = _fits_range(spec, float(value))
        if problem:
            issues.append(SchemaIssue(path, problem))
        return
    if kind == "number":
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            issues.append(SchemaIssue(path, "必须是数值"))
            return
        problem = _fits_range(spec, float(value))
        if problem:
            issues.append(SchemaIssue(path, problem))
        return
    # Unknown kind is a programming error, never silently accepted.
    raise ValueError(f"未知的 FieldSpec kind: {kind!r}")


def validate_section(section: str, value: Any) -> list[SchemaIssue]:
    """Return every schema issue of ``value`` for ``section`` (``[]`` = valid).

    Unknown sections are unvalidated by design: only the six V1 sections carry a
    schema. ``value`` must be a JSON object for those sections (the registry
    contract for a managed section).
    """

    spec = SECTION_SCHEMAS.get(section)
    if spec is None:
        return []
    issues: list[SchemaIssue] = []
    if not isinstance(value, Mapping):
        return [SchemaIssue(section, "配置段必须是 JSON object")]
    _validate(_object(spec.fields), value, section, issues)
    if spec.check is not None and len(issues) < MAX_ISSUES:
        spec.check(value, section, issues)
    return issues[:MAX_ISSUES]


def assert_section_valid(section: str, value: Any) -> None:
    """Raise ``422 config_schema_invalid`` with field paths; return otherwise."""

    issues = validate_section(section, value)
    if not issues:
        return
    first = issues[0]
    raise ValidationFailed(
        "config_schema_invalid",
        f"配置段 {section} 校验失败：{first.path}: {first.message}",
        details={
            "section": section,
            "fields": [issue.path for issue in issues],
            "errors": [issue.as_dict() for issue in issues],
        },
    )


def schema_section_names() -> tuple[str, ...]:
    """Sorted names of the sections with a built-in schema."""

    return tuple(sorted(SECTION_SCHEMAS))


__all__ = [
    "FieldSpec",
    "MAX_ISSUES",
    "SECTION_SCHEMAS",
    "SchemaIssue",
    "SectionSpec",
    "assert_section_valid",
    "schema_section_names",
    "validate_section",
]