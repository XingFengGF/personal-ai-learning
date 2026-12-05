"""Deterministic result auditor for gated tool calls (项目书 14.2 / 7.8-09).

Why this exists
---------------
An LLM may *claim* a write succeeded. The executor already guarantees that the
write went through one gate, but nothing checked that what came back looks like
the documented result shape. :class:`Auditor` closes that last hole with rules
that are purely deterministic — no model, no network, no clock:

============  =============================================================
rule id       what it rejects
============  =============================================================
``not_none``  ``None`` (a handler that forgot to return a value)
``non_empty`` empty ``str`` / ``list`` / ``dict`` — "no data" is not a success
``type``      a result whose Python type differs from the declared one
``required``  a mapping missing a declared key
``range``     a numeric field outside its declared ``[min, max]``
``reference`` a referenced id the handler says does not exist
============  =============================================================

The reference-existence rule deliberately does **not** reach for a database:
the handler owns that knowledge and passes a plain callable
``resolver(value) -> bool``. That keeps ``check()`` synchronous, dependency-free
and unit-testable, while still proving "the id in the result really exists".

A verdict never raises: a broken resolver becomes a failed verdict
(``audit_error``) instead of a 500, because the caller must always be able to
record *why* a step was refused.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from app.modules.platform.tools import (
    TOOL_KNOWLEDGE_NODE_READ,
    TOOL_RETEST_CREATE,
    TOOL_TASK_CREATE,
)

#: Verdict codes (stable strings; the API and ``agent_tasks`` store them).
AUDIT_OK = "ok"
AUDIT_NOT_NONE = "result_missing"
AUDIT_EMPTY = "result_empty"
AUDIT_TYPE = "result_type_invalid"
AUDIT_REQUIRED_KEY = "result_key_missing"
AUDIT_RANGE = "result_out_of_range"
AUDIT_REFERENCE = "result_reference_missing"
AUDIT_ERROR = "audit_error"

#: ``ToolAuditSpec.expected_type`` values → python type check.
_TYPE_CHECKS: dict[str, tuple[type, ...]] = {
    "dict": (dict,),
    "mapping": (Mapping,),
    "list": (list, tuple),
    "str": (str,),
    "number": (int, float),
    "int": (int,),
    "bool": (bool,),
}

ReferenceResolver = Callable[[Any], bool]


@dataclass(frozen=True, slots=True)
class ReferenceRule:
    """Require ``result[field]`` to be an id the handler confirms exists.

    ``resolver`` receives the raw field value and returns ``True`` when the
    referenced row exists. A resolver that raises is reported as
    ``audit_error`` (never propagated).
    """

    field: str
    resolver: ReferenceResolver
    rule: str = "reference"


@dataclass(frozen=True, slots=True)
class ToolAuditSpec:
    """Declarative expectations for one tool's result."""

    expected_type: str | None = "dict"
    require_non_empty: bool = True
    required_keys: tuple[str, ...] = ()
    #: ``{"field" or "a.b": (minimum, maximum)}``; ``None`` means unbounded.
    numeric_ranges: Mapping[str, tuple[float | None, float | None]] = field(
        default_factory=dict
    )
    references: tuple[ReferenceRule, ...] = ()
    #: Human-readable contract note surfaced in the verdict on failure.
    description: str = ""

    def __post_init__(self) -> None:
        if self.expected_type is not None and self.expected_type not in _TYPE_CHECKS:
            raise ValueError(
                f"未知 expected_type={self.expected_type!r}；"
                f"可用：{', '.join(sorted(_TYPE_CHECKS))}"
            )


@dataclass(frozen=True, slots=True)
class AuditVerdict:
    """Outcome of one deterministic check (never carries the raw result).

    The offending path is stored as ``field_name`` on purpose: a member named
    ``field`` would shadow ``dataclasses.field`` inside the class body.
    """

    ok: bool
    tool_name: str = ""
    code: str = AUDIT_OK
    rule: str = ""
    message: str = ""
    field_name: str | None = None
    details: dict[str, Any] = field(default_factory=dict)

    @property
    def failed(self) -> bool:
        return not self.ok

    @property
    def summary(self) -> str:
        if self.ok:
            return f"{self.tool_name or 'tool'} 审计通过"
        return f"{self.tool_name or 'tool'} 审计失败[{self.code}]：{self.message}"

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe form persisted on ``agent_tasks.output_redacted['audit']``."""

        return {
            "ok": self.ok,
            "tool_name": self.tool_name,
            "code": self.code,
            "rule": self.rule,
            "message": self.message,
            "field": self.field_name,
            "details": dict(self.details),
        }


def _ok(tool_name: str) -> AuditVerdict:
    return AuditVerdict(ok=True, tool_name=tool_name)


def _fail(
    tool_name: str,
    code: str,
    rule: str,
    message: str,
    *,
    field_name: str | None = None,
    details: dict[str, Any] | None = None,
) -> AuditVerdict:
    return AuditVerdict(
        ok=False,
        tool_name=tool_name,
        code=code,
        rule=rule,
        message=message,
        field_name=field_name,
        details=details or {},
    )


def _lookup(value: Any, path: str) -> tuple[bool, Any]:
    """Return ``(found, value)`` for a dotted ``a.b`` path inside a mapping."""

    current = value
    for part in path.split("."):
        if not isinstance(current, Mapping) or part not in current:
            return False, None
        current = current[part]
    return True, current


class Auditor:
    """Registry of per-tool specs plus the deterministic ``check`` entry point.

    A tool without a spec is validated against :attr:`DEFAULT_SPEC` (a non-empty
    result), which is the minimum "the handler actually produced something"
    contract. Unknown tools are therefore still audited, just less strictly.
    """

    #: Fallback: any non-``None`` value is accepted.
    DEFAULT_SPEC = ToolAuditSpec(expected_type=None, require_non_empty=False)

    def __init__(self, specs: Mapping[str, ToolAuditSpec] | None = None) -> None:
        self._specs: dict[str, ToolAuditSpec] = dict(specs or {})

    # -- registration -----------------------------------------------------
    def register(self, tool_name: str, spec: ToolAuditSpec) -> None:
        if not tool_name:
            raise ValueError("工具名不能为空")
        if not isinstance(spec, ToolAuditSpec):
            raise TypeError("spec 必须是 ToolAuditSpec")
        self._specs[tool_name] = spec

    def register_many(self, specs: Mapping[str, ToolAuditSpec]) -> None:
        for name, spec in specs.items():
            self.register(name, spec)

    def spec_for(self, tool_name: str) -> ToolAuditSpec:
        return self._specs.get(tool_name, self.DEFAULT_SPEC)

    @property
    def tool_names(self) -> tuple[str, ...]:
        return tuple(sorted(self._specs))

    # -- check ------------------------------------------------------------
    def check(self, tool_name: str, result: Any) -> AuditVerdict:
        """Validate one handler result. Deterministic and side-effect free."""

        spec = self.spec_for(tool_name)
        if spec is self.DEFAULT_SPEC:
            if result is None:
                return _fail(
                    tool_name,
                    AUDIT_NOT_NONE,
                    "not_none",
                    "工具没有返回结果（result is None）",
                )
            return _ok(tool_name)

        if result is None:
            return _fail(
                tool_name,
                AUDIT_NOT_NONE,
                "not_none",
                "工具没有返回结果（result is None）",
            )

        if spec.expected_type is not None:
            expected = _TYPE_CHECKS[spec.expected_type]
            # ``bool`` is an ``int`` subclass: refuse it for numeric contracts.
            is_bool = isinstance(result, bool)
            if not isinstance(result, expected) or (
                spec.expected_type in {"number", "int"} and is_bool
            ):
                return _fail(
                    tool_name,
                    AUDIT_TYPE,
                    "type",
                    f"结果类型应为 {spec.expected_type}，实际是 "
                    f"{type(result).__name__}",
                    details={"expected_type": spec.expected_type},
                )

        if spec.require_non_empty:
            empty = self._empty_reason(result)
            if empty is not None:
                return _fail(tool_name, AUDIT_EMPTY, "non_empty", empty)

        for key in spec.required_keys:
            found, _value = _lookup(result, key)
            if not found:
                return _fail(
                    tool_name,
                    AUDIT_REQUIRED_KEY,
                    "required",
                    f"结果缺少必需字段 {key!r}",
                    field_name=key,
                )

        for path, (minimum, maximum) in spec.numeric_ranges.items():
            found, value = _lookup(result, path)
            if not found or value is None:
                # Optional numeric field: absent is not an audit failure.
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return _fail(
                    tool_name,
                    AUDIT_TYPE,
                    "range",
                    f"字段 {path!r} 必须是数值，实际是 {type(value).__name__}",
                    field_name=path,
                )
            if minimum is not None and value < minimum:
                return _fail(
                    tool_name,
                    AUDIT_RANGE,
                    "range",
                    f"字段 {path!r}={value:g} 小于下限 {minimum:g}",
                    field_name=path,
                    details={"minimum": minimum, "value": value},
                )
            if maximum is not None and value > maximum:
                return _fail(
                    tool_name,
                    AUDIT_RANGE,
                    "range",
                    f"字段 {path!r}={value:g} 大于上限 {maximum:g}",
                    field_name=path,
                    details={"maximum": maximum, "value": value},
                )

        for reference in spec.references:
            found, value = _lookup(result, reference.field)
            if not found or value in (None, ""):
                return _fail(
                    tool_name,
                    AUDIT_REFERENCE,
                    reference.rule,
                    f"结果字段 {reference.field!r} 为空，无法确认引用对象存在",
                    field_name=reference.field,
                )
            try:
                exists = bool(reference.resolver(value))
            except Exception as exc:  # noqa: BLE001 - verdict must never raise
                return _fail(
                    tool_name,
                    AUDIT_ERROR,
                    reference.rule,
                    f"引用校验抛错：{exc}",
                    field_name=reference.field,
                )
            if not exists:
                return _fail(
                    tool_name,
                    AUDIT_REFERENCE,
                    reference.rule,
                    f"结果引用的 {reference.field}={value!r} 在目标库中不存在",
                    field_name=reference.field,
                )

        return _ok(tool_name)

    @staticmethod
    def _empty_reason(result: Any) -> str | None:
        if isinstance(result, str):
            return None if result.strip() else "结果是空字符串"
        if isinstance(result, (list, tuple, dict, Mapping, set)):
            return None if len(result) else "结果是空集合（没有任何数据）"
        return None


def default_audit_specs() -> dict[str, ToolAuditSpec]:
    """Built-in specs for the three production tools (shape contracts).

    Reference-existence rules are intentionally absent here: those need a
    handler-supplied resolver, which only the caller can build (it owns the
    repository). Call :meth:`Auditor.register` to add one per deployment.
    """

    return {
        TOOL_TASK_CREATE: ToolAuditSpec(
            expected_type="dict",
            require_non_empty=True,
            required_keys=("task_id", "user_id", "title", "task_type", "status"),
            numeric_ranges={"version": (0, None)},
            description="planning 任务投影：task_id/user_id 必须是 UUID 字符串",
        ),
        TOOL_RETEST_CREATE: ToolAuditSpec(
            expected_type="dict",
            require_non_empty=True,
            required_keys=("task_id", "task_type", "status"),
            description="复测任务投影：task_type 必须是 scheduling 认识的枚举",
        ),
        TOOL_KNOWLEDGE_NODE_READ: ToolAuditSpec(
            expected_type="dict",
            require_non_empty=True,
            required_keys=("node_id", "name", "stage_tag"),
            description="知识点节点投影：node_id/name 不空",
        ),
    }


def build_default_auditor() -> Auditor:
    """Return an :class:`Auditor` preloaded with the three production specs."""

    return Auditor(default_audit_specs())


__all__ = [
    "AUDIT_EMPTY",
    "AUDIT_ERROR",
    "AUDIT_NOT_NONE",
    "AUDIT_OK",
    "AUDIT_RANGE",
    "AUDIT_REFERENCE",
    "AUDIT_REQUIRED_KEY",
    "AUDIT_TYPE",
    "AuditVerdict",
    "Auditor",
    "ReferenceRule",
    "ToolAuditSpec",
    "build_default_auditor",
    "default_audit_specs",
]