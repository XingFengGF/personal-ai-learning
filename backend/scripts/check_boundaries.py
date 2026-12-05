"""Static architecture boundary gate (project book 7.0 + appendix D).

Usage:
    uv run python -m scripts.check_boundaries
    uv run python -m scripts.check_boundaries --json
    uv run python -m scripts.check_boundaries --disable hardcoded-stage-branch

Violations print as ``file:line: RULE: message`` and exit with code 1.

Rules are deliberately data/config driven:

* ``BoundaryConfig`` holds the vendor/local-AI denylists, stage/provider
  literals and allowed ``attempt_events`` SQL prefixes.
* ``build_rules(config)`` returns the active rule objects; callers may pass a
  custom list to ``scan()``.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Protocol

RAW_SQL_RE = re.compile(r"\b(?:INSERT|UPDATE|DELETE)\b", re.IGNORECASE)
ATTEMPT_EVENTS_SQL_RE = re.compile(
    r"\b(?:INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+"
    r"(?:[A-Za-z_][\w$]*\.)?[\"`\[]?attempt_events\b",
    re.IGNORECASE,
)
#: A statement starts with UPDATE / DELETE (leading whitespace allowed).
MIGRATION_WRITE_SQL_RE = re.compile(
    r"^[ \t]*(?:UPDATE|DELETE)\b",
    re.IGNORECASE | re.MULTILINE,
)
#: Explicit "this write is intentionally global" escape hatch (project book 8.2).
DATA_SCOPE_GLOBAL_RE = re.compile(
    r"(?:#|--)\s*data_scope\s*:\s*global\b",
    re.IGNORECASE,
)
#: The per-file ownership filter the migration must mention when it writes.
MIGRATION_SCOPE_KEY_RE = re.compile(r"\bspace_id\b")
MIGRATION_PYTHON_GLOB = "alembic/versions"
MIGRATION_SQL_GLOB = "migrations/sql"
MIGRATION_RULE_ID = "migration-write-scope"

# ---------------------------------------------------------------------------
# Appendix D deny patterns (vendor-http-direct / raw-question-sql /
# embedding-order / cache-key-space / external-tool-cost / agents-write-sql).
#
# Every pattern is anchored to something that can only appear in *code that does
# the forbidden thing*: a real call node, a SQL statement shape, or a cache-key
# literal. Docstrings are excluded (they legitimately *describe* the pattern),
# and ``embedding\b`` deliberately does not match the sanctioned
# ``embedding_vec`` column.
# ---------------------------------------------------------------------------
#: LLM endpoint paths that may only be built inside ``app/adapters/``.
LLM_ENDPOINT_RE = re.compile(r"(?:v1/chat|chat/completions)", re.IGNORECASE)
#: ``SELECT ... FROM questions`` / ``JOIN questions`` inside one SQL string.
RAW_QUESTION_SQL_RE = re.compile(
    r"\b(?:SELECT\b[\s\S]{0,400}?\bFROM|JOIN)\s+"
    r'(?:[A-Za-z_][\w$]*\.)?["`\[]?questions\b',
    re.IGNORECASE,
)
#: Bare ``ORDER BY embedding``. ``\b`` keeps ``embedding_vec`` out.
EMBEDDING_ORDER_RE = re.compile(r"\bORDER\s+BY\s+embedding\b", re.IGNORECASE)
#: Cache-key variable names worth policing: exactly ``key`` / ``cache_key``.
#: ``api_key`` / ``idempotency_key`` / ``duplicate_key`` are deliberately out of
#: scope -- they are not LLM prompt caches and would be pure false positives.
CACHE_KEY_NAME_RE = re.compile(r"^(?:cache_)?key$", re.IGNORECASE)
#: Write statements in ``app/agents/`` -- needs a real statement shape so a
#: sentence such as "update the plan" does not trip the gate.
AGENT_WRITE_SQL_RE = re.compile(
    r"\b(?:INSERT\s+INTO|UPDATE\s+[\"`\[]?[A-Za-z_][\w$]*[\"`\]]?\s+SET|DELETE\s+FROM)\b",
    re.IGNORECASE,
)
#: Network-client roots that must stay inside ``app/adapters/``.
HTTP_CLIENT_ROOTS = ("requests", "httpx", "aiohttp")
#: SQLAlchemy Core write constructors (only flagged when sqlalchemy is imported).
SQLALCHEMY_WRITE_CALLS = frozenset({"insert", "update", "delete"})
#: Roots exempt from the appendix-D module rules.
ADAPTER_ROOTS = ("app/adapters/", "app/offline/")


@dataclass(frozen=True, slots=True)
class BoundaryConfig:
    vendor_roots: tuple[str, ...] = (
        "openai",
        "anthropic",
        "google.generativeai",
        "google.genai",
        "cohere",
        "mistralai",
        "groq",
        "together",
        "replicate",
        "dashscope",
        "zhipuai",
        "ollama",
    )
    local_ai_roots: tuple[str, ...] = (
        "pdfplumber",
        "fitz",
        "pymupdf",
        "pytesseract",
        "easyocr",
        "paddleocr",
        "sentence_transformers",
        "transformers",
        "torch",
        "tensorflow",
        "onnxruntime",
        "llama_cpp",
        "ctransformers",
        "docling",
        "marker",
        "mineru",
    )
    stage_literals: tuple[str, ...] = (
        "middle",
        "high",
        "college",
        "primary",
        "k12",
        "adult",
        "university",
        "初中",
        "高中",
        "大学",
    )
    provider_literals: tuple[str, ...] = (
        "openai",
        "anthropic",
        "google",
        "deepseek",
        "azure",
        "aws",
        "bedrock",
        "dashscope",
        "zhipu",
        "moonshot",
        "qwen",
        "gemini",
        "claude",
    )
    attempt_sql_allowed_prefixes: tuple[str, ...] = (
        "app/modules/attempts/",
    )
    disabled_rules: tuple[str, ...] = ()


DEFAULT_CONFIG = BoundaryConfig()


@dataclass(frozen=True, slots=True)
class Violation:
    path: str
    line: int
    rule: str
    message: str

    def render(self) -> str:
        return f"{self.path}:{self.line}: {self.rule}: {self.message}"


class Rule(Protocol):
    id: str
    description: str

    def check(
        self,
        rel_path: PurePosixPath,
        source: str,
        tree: ast.AST,
    ) -> Iterable[Violation]: ...


@dataclass(frozen=True, slots=True)
class ImportTarget:
    full_name: str
    line: int


def _module_name(rel_path: PurePosixPath) -> str:
    parts = list(rel_path.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _resolve_relative_import(
    current_module: str,
    *,
    is_package: bool,
    level: int,
    module: str | None,
) -> str | None:
    if level == 0:
        return module or ""
    current_parts = current_module.split(".") if current_module else []
    package_parts = current_parts if is_package else current_parts[:-1]
    drop = level - 1
    if drop > len(package_parts):
        return None
    base_parts = package_parts[: len(package_parts) - drop]
    if module:
        base_parts.extend(module.split("."))
    return ".".join(base_parts)


def iter_imports(
    tree: ast.AST,
    rel_path: PurePosixPath,
) -> Iterator[ImportTarget]:
    """Yield every imported dotted path (including ``from x import y``)."""

    current_module = _module_name(rel_path)
    is_package = rel_path.name == "__init__.py"
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield ImportTarget(alias.name, node.lineno)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = _resolve_relative_import(
                    current_module,
                    is_package=is_package,
                    level=node.level,
                    module=node.module,
                )
            else:
                base = node.module or ""
            if base is None:
                continue
            for alias in node.names:
                if alias.name == "*":
                    yield ImportTarget(base, node.lineno)
                else:
                    full = f"{base}.{alias.name}" if base else alias.name
                    yield ImportTarget(full, node.lineno)


def _matches_prefix(name: str, prefixes: Sequence[str]) -> bool:
    return any(name == prefix or name.startswith(f"{prefix}.") for prefix in prefixes)


def _is_under(rel_path: PurePosixPath, prefix: str) -> bool:
    path = rel_path.as_posix()
    return path == prefix.rstrip("/") or path.startswith(prefix)


def _constant_strings(tree: ast.AST) -> Iterator[tuple[str, int]]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            yield node.value, node.lineno


def _dotted_name(node: ast.AST) -> str:
    """Best-effort dotted name of an expression (``a.b.c``), else ``""``."""

    parts: list[str] = []
    current = node
    while isinstance(current, ast.Attribute):
        parts.append(current.attr)
        current = current.value
    if isinstance(current, ast.Name):
        parts.append(current.id)
    elif parts:
        # e.g. ``foo().bar`` -> "" so the root cannot be mistaken for a module.
        return ""
    else:
        return ""
    return ".".join(reversed(parts))


def _root_name(node: ast.AST) -> str:
    """Leftmost ``Name`` of an expression, walking through calls/attributes.

    ``httpx.AsyncClient().post`` and ``httpx.post`` both root at ``"httpx"``.
    """

    current = node
    while True:
        if isinstance(current, ast.Attribute):
            current = current.value
        elif isinstance(current, ast.Call):
            current = current.func
        elif isinstance(current, ast.Name):
            return current.id
        else:
            return ""


def _string_material(node: ast.AST) -> str | None:
    """Return the literal *material* of a string / f-string, ``None`` otherwise.

    Formatted values contribute their source form, so ``f"{ctx.space_id}:{x}"``
    materialises as ``ctx.space_id x`` -- the cache-key rule must not report a
    key that does carry ``space_id`` merely because it is interpolated.
    """

    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if not isinstance(node, ast.JoinedStr):
        return None
    parts: list[str] = []
    for value in node.values:
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            parts.append(value.value)
        elif isinstance(value, ast.FormattedValue):
            named = _dotted_name(value.value)
            if named:
                parts.append(named)
            else:
                try:
                    parts.append(ast.unparse(value.value))
                except (TypeError, ValueError):  # pragma: no cover - exotic node
                    parts.append("")
        else:  # pragma: no cover - JoinedStr only holds the two kinds above
            parts.append("")
    return "".join(parts)


def _imports_sqlalchemy(tree: ast.AST) -> bool:
    """True when the module imports SQLAlchemy (any form)."""

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[0] == "sqlalchemy":
                return True
        elif isinstance(node, ast.Import):
            if any(
                alias.name.split(".")[0] == "sqlalchemy" for alias in node.names
            ):
                return True
    return False


@dataclass(frozen=True)
class VendorSdkRule:
    config: BoundaryConfig
    id: str = "vendor-sdk-outside-adapters"
    description: str = "供应商 SDK 只允许出现在 app/adapters/"

    def check(
        self,
        rel_path: PurePosixPath,
        source: str,
        tree: ast.AST,
    ) -> Iterable[Violation]:
        if _is_under(rel_path, "app/adapters/"):
            return
        for imported in iter_imports(tree, rel_path):
            if _matches_prefix(imported.full_name, self.config.vendor_roots):
                yield Violation(
                    rel_path.as_posix(),
                    imported.line,
                    self.id,
                    f"禁止直接导入供应商 SDK {imported.full_name!r}；只能经 app/adapters/ 实现 kernel 契约",
                )


@dataclass(frozen=True)
class LocalAiImportRule:
    config: BoundaryConfig
    id: str = "local-ai-import"
    description: str = "业务模块禁止本地 PDF/OCR/embedding 模型依赖"

    def check(
        self,
        rel_path: PurePosixPath,
        source: str,
        tree: ast.AST,
    ) -> Iterable[Violation]:
        if not (
            _is_under(rel_path, "app/modules/")
            or _is_under(rel_path, "app/agents/")
        ):
            return
        for imported in iter_imports(tree, rel_path):
            if _matches_prefix(imported.full_name, self.config.local_ai_roots):
                yield Violation(
                    rel_path.as_posix(),
                    imported.line,
                    self.id,
                    f"禁止在业务模块导入 {imported.full_name!r}；解析/embedding 必须走 kernel 契约与云端通道",
                )


@dataclass(frozen=True)
class CrossModuleImportRule:
    id: str = "cross-module-internal-import"
    description: str = "模块之间只能 import 对方的 contracts"

    def check(
        self,
        rel_path: PurePosixPath,
        source: str,
        tree: ast.AST,
    ) -> Iterable[Violation]:
        parts = rel_path.parts
        if len(parts) < 3 or parts[0] != "app" or parts[1] != "modules":
            return
        current_module = parts[2]
        if current_module.startswith("_"):
            # Scaffolding is still checked, but its placeholder target is not a
            # real cross-module import.
            return
        for imported in iter_imports(tree, rel_path):
            target = imported.full_name.split(".")
            if target[:2] != ["app", "modules"]:
                continue
            rest = target[2:]
            if not rest:
                continue
            other_module = rest[0]
            if other_module == current_module:
                continue
            if len(rest) == 1:
                yield Violation(
                    rel_path.as_posix(),
                    imported.line,
                    self.id,
                    f"禁止直接导入模块包 {other_module!r}；只能导入 {other_module}.contracts",
                )
                continue
            if rest[1] != "contracts":
                yield Violation(
                    rel_path.as_posix(),
                    imported.line,
                    self.id,
                    f"禁止跨模块内部导入 app.modules.{other_module}.{'.'.join(rest[1:])}；"
                    f"只允许 app.modules.{other_module}.contracts",
                )


@dataclass(frozen=True)
class HardcodedBranchRule:
    config: BoundaryConfig
    id: str = "hardcoded-stage-provider-branch"
    description: str = "禁止学段/供应商字符串比较分支"

    def check(
        self,
        rel_path: PurePosixPath,
        source: str,
        tree: ast.AST,
    ) -> Iterable[Violation]:
        if not (
            _is_under(rel_path, "app/modules/")
            or _is_under(rel_path, "app/agents/")
        ):
            return
        seen: set[tuple[int, str]] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Compare) and any(
                isinstance(op, (ast.Eq, ast.NotEq)) for op in node.ops
            ):
                operands: list[ast.expr] = [node.left, *node.comparators]
                for operand in operands:
                    if not (
                        isinstance(operand, ast.Constant)
                        and isinstance(operand.value, str)
                    ):
                        continue
                    value = operand.value
                    if value in self.config.stage_literals:
                        key = (node.lineno, value)
                        if key not in seen:
                            seen.add(key)
                            yield Violation(
                                rel_path.as_posix(),
                                node.lineno,
                                self.id,
                                f"禁止硬编码学段分支 {value!r}；请读 ConfigRegistry 的 stage/配置段",
                            )
                    elif value in self.config.provider_literals:
                        key = (node.lineno, value)
                        if key not in seen:
                            seen.add(key)
                            yield Violation(
                                rel_path.as_posix(),
                                node.lineno,
                                self.id,
                                f"禁止硬编码供应商分支 {value!r}；请走配置路由与熔断",
                            )
            elif isinstance(node, ast.Match):
                for case in node.cases:
                    for pattern in ast.walk(case.pattern):
                        if not isinstance(pattern, ast.MatchValue):
                            continue
                        value_node = pattern.value
                        if (
                            isinstance(value_node, ast.Constant)
                            and isinstance(value_node.value, str)
                            and value_node.value in self.config.stage_literals
                        ):
                            key = (case.pattern.lineno, value_node.value)
                            if key not in seen:
                                seen.add(key)
                                yield Violation(
                                    rel_path.as_posix(),
                                    case.pattern.lineno,
                                    self.id,
                                    f"禁止硬编码学段分支 {value_node.value!r}；请读 ConfigRegistry",
                                )


@dataclass(frozen=True)
class AgentRawSqlRule:
    id: str = "agent-raw-sql"
    description: str = "app/agents/ 禁止 INSERT/UPDATE/DELETE 字符串"

    def check(
        self,
        rel_path: PurePosixPath,
        source: str,
        tree: ast.AST,
    ) -> Iterable[Violation]:
        if not _is_under(rel_path, "app/agents/"):
            return
        for value, line in _constant_strings(tree):
            match = RAW_SQL_RE.search(value)
            if match:
                yield Violation(
                    rel_path.as_posix(),
                    line,
                    self.id,
                    f"app/agents/ 出现原始写 SQL 关键字 {match.group(0)!r}；必须经 ToolExecutor",
                )


@dataclass(frozen=True)
class AttemptEventsSqlRule:
    config: BoundaryConfig
    id: str = "attempt-events-direct-sql"
    description: str = "禁止绕开 EvidenceEventStore 直接写 attempt_events"

    def check(
        self,
        rel_path: PurePosixPath,
        source: str,
        tree: ast.AST,
    ) -> Iterable[Violation]:
        if not _is_under(rel_path, "app/"):
            return
        if any(
            _is_under(rel_path, prefix)
            for prefix in self.config.attempt_sql_allowed_prefixes
        ):
            return
        for value, line in _constant_strings(tree):
            if ATTEMPT_EVENTS_SQL_RE.search(value):
                yield Violation(
                    rel_path.as_posix(),
                    line,
                    self.id,
                    "禁止直接写 attempt_events；必须调用 EvidenceEventStore.record/correct",
                )


# ---------------------------------------------------------------------------
# Appendix D rules
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class VendorHttpDirectRule:
    """Business modules must not speak HTTP to an LLM endpoint themselves.

    Two static surfaces, both cheap and precise:

    * a call whose expression roots at ``requests`` / ``httpx`` / ``aiohttp``;
    * a non-docstring literal containing ``v1/chat`` or ``chat/completions``
      (i.e. the endpoint path is being built outside the adapter).

    ``app/adapters/`` (the only legal egress) and ``app/offline/`` are exempt.
    """

    id: str = "vendor-http-direct"
    description: str = "业务模块禁止 requests/httpx 直连 LLM 端点"

    def check(
        self,
        rel_path: PurePosixPath,
        source: str,
        tree: ast.AST,
    ) -> Iterable[Violation]:
        if not (_is_under(rel_path, "app/modules/") or _is_under(rel_path, "app/agents/")):
            return
        if any(_is_under(rel_path, prefix) for prefix in ADAPTER_ROOTS):
            return
        docstrings = _docstring_line_spans(tree)
        seen: set[tuple[int, str]] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                root = _root_name(node.func)
                if root in HTTP_CLIENT_ROOTS:
                    key = (node.lineno, root)
                    if key not in seen:
                        seen.add(key)
                        yield Violation(
                            rel_path.as_posix(),
                            node.lineno,
                            self.id,
                            f"业务模块禁止直接调用 {root} 访问网络；"
                            "LLM/外部通道必须经 app/adapters/ 实现 kernel 契约",
                        )
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                if node.lineno in docstrings:
                    continue
                if LLM_ENDPOINT_RE.search(node.value):
                    key = (node.lineno, "endpoint")
                    if key not in seen:
                        seen.add(key)
                        yield Violation(
                            rel_path.as_posix(),
                            node.lineno,
                            self.id,
                            "业务模块出现 LLM 端点字面量（v1/chat | chat/completions）；"
                            "端点路径只能由 app/adapters/ 持有",
                        )


@dataclass(frozen=True)
class RawQuestionSqlRule:
    """Only the ``questions`` module owns the questions table.

    Every other module must go through the Retrieval / QuestionBank contracts,
    otherwise space scoping (``space_id`` filter) is silently bypassed.
    """

    id: str = "raw-question-sql"
    description: str = "app/modules 禁止直查 questions 表，必须走 Retrieval/QuestionBank 契约"

    def check(
        self,
        rel_path: PurePosixPath,
        source: str,
        tree: ast.AST,
    ) -> Iterable[Violation]:
        if not _is_under(rel_path, "app/modules/"):
            return
        # The owner module is allowed to query its own table.
        if _is_under(rel_path, "app/modules/questions/"):
            return
        docstrings = _docstring_line_spans(tree)
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
                continue
            if node.lineno in docstrings:
                continue
            match = RAW_QUESTION_SQL_RE.search(node.value)
            if match:
                yield Violation(
                    rel_path.as_posix(),
                    node.lineno,
                    self.id,
                    f"禁止直接查 questions 表（{match.group(0)!r}）；"
                    "请走 Retrieval/QuestionBank 契约以保证 space 隔离",
                )


@dataclass(frozen=True)
class EmbeddingOrderRule:
    """Vector ordering is a retrieval-service concern, not a module concern.

    Matches the bare column ``embedding`` only; ``embedding_vec`` (the real
    pgvector column, ordered exclusively by ``RetrievalService``) does not match
    because ``\\b`` requires a word boundary after ``embedding``.
    """

    id: str = "embedding-order"
    description: str = "app/modules 禁止手写 ORDER BY embedding，必须走 RetrievalService"

    def check(
        self,
        rel_path: PurePosixPath,
        source: str,
        tree: ast.AST,
    ) -> Iterable[Violation]:
        if not _is_under(rel_path, "app/modules/"):
            return
        docstrings = _docstring_line_spans(tree)
        for number, line in enumerate(source.splitlines(), start=1):
            if number in docstrings or line.lstrip().startswith("#"):
                continue
            if EMBEDDING_ORDER_RE.search(line):
                yield Violation(
                    rel_path.as_posix(),
                    number,
                    self.id,
                    "禁止手写「ORDER BY embedding」排序；相似度检索必须走 "
                    "RetrievalService（space_id 过滤 + pgvector 运算符）",
                )


@dataclass(frozen=True)
class CacheKeySpaceRule:
    """A cache key that mentions ``prompt`` must also mention ``space_id``.

    Threshold (kept deliberately narrow to avoid false positives):

    * the assignment target is exactly ``key`` or ``cache_key`` (case-insensitive);
    * the right-hand side is a plain string or f-string (no variables-only keys);
    * the key material contains ``prompt``;
    * the key material does *not* contain ``space_id``.

    Interpolated names count as material: ``f"{ctx.space_id}:{prompt_hash}"``
    passes because ``ctx.space_id`` is part of the key.
    """

    id: str = "cache-key-space"
    description: str = "缓存 key 含 prompt 时必须含 space_id"

    def check(
        self,
        rel_path: PurePosixPath,
        source: str,
        tree: ast.AST,
    ) -> Iterable[Violation]:
        if not _is_under(rel_path, "app/modules/"):
            return
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                targets: tuple[ast.expr, ...] = tuple(node.targets)
                value: ast.expr | None = node.value
            elif isinstance(node, ast.AnnAssign):
                targets = (node.target,)
                value = node.value
            else:
                continue
            if value is None:
                continue
            if not any(
                isinstance(target, ast.Name) and CACHE_KEY_NAME_RE.search(target.id)
                for target in targets
            ):
                continue
            material = _string_material(value)
            if material is None:
                continue
            lowered = material.lower()
            if "prompt" not in lowered or "space_id" in lowered:
                continue
            yield Violation(
                rel_path.as_posix(),
                node.lineno,
                self.id,
                "缓存 key 含 prompt 但缺 space_id：不同 space 的 prompt 配置/版本会串缓存；"
                "请把 space_id 纳入 key（如 f\"{space_id}:{prompt_version}:...\"）",
            )


@dataclass(frozen=True)
class ExternalToolCostRule:
    """``ToolPolicy(external_api=True)`` must carry a per-call cost ceiling.

    Keyword-only by design (the dataclass is keyword-friendly and positional
    construction would be unreadable anyway); ``external_api=bool(row.x)`` is
    not a literal ``True`` and is therefore left to the runtime validator.
    """

    id: str = "external-tool-cost"
    description: str = "external_api=True 的 ToolPolicy 必须声明 max_cost_per_call"

    def check(
        self,
        rel_path: PurePosixPath,
        source: str,
        tree: ast.AST,
    ) -> Iterable[Violation]:
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if _dotted_name(node.func).split(".")[-1] != "ToolPolicy":
                continue
            keywords = {kw.arg: kw.value for kw in node.keywords if kw.arg}
            flag = keywords.get("external_api")
            if not (isinstance(flag, ast.Constant) and flag.value is True):
                continue
            if "max_cost_per_call" in keywords:
                continue
            yield Violation(
                rel_path.as_posix(),
                node.lineno,
                self.id,
                "ToolPolicy(external_api=True) 未声明 max_cost_per_call；"
                "外部工具必须有单次成本上限（项目书 13.2 成本闸门）",
            )


@dataclass(frozen=True)
class AgentsWriteSqlRule:
    """``app/agents/`` must write through ToolExecutor / repositories.

    Detects real statement shapes (``INSERT INTO`` / ``UPDATE t SET`` /
    ``DELETE FROM``) in non-docstring strings, plus SQLAlchemy Core write
    constructors when the module imports sqlalchemy.

    Note: :class:`AgentRawSqlRule` is the older, looser keyword heuristic. Both
    stay enabled on purpose -- they answer different questions ("any DML word?"
    vs "an actual write statement / write constructor?") and the agents package
    does not exist yet, so no finding is reported twice today.
    """

    id: str = "agents-write-sql"
    description: str = "app/agents/ 禁止 INSERT/UPDATE/DELETE，必须经 ToolExecutor"

    def check(
        self,
        rel_path: PurePosixPath,
        source: str,
        tree: ast.AST,
    ) -> Iterable[Violation]:
        if not _is_under(rel_path, "app/agents/"):
            return
        docstrings = _docstring_line_spans(tree)
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
                continue
            if node.lineno in docstrings:
                continue
            match = AGENT_WRITE_SQL_RE.search(node.value)
            if match:
                yield Violation(
                    rel_path.as_posix(),
                    node.lineno,
                    self.id,
                    f"app/agents/ 出现写 SQL {match.group(0)!r}；写操作必须经 ToolExecutor/仓储契约",
                )
        if not _imports_sqlalchemy(tree):
            return
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = _dotted_name(node.func)
            if name and name.split(".")[-1] in SQLALCHEMY_WRITE_CALLS:
                yield Violation(
                    rel_path.as_posix(),
                    node.lineno,
                    self.id,
                    f"app/agents/ 使用 SQLAlchemy 写构造 {name}()；"
                    "写操作必须经 ToolExecutor/仓储契约",
                )


DEFAULT_RULES: tuple[Rule, ...] = (
    VendorSdkRule(DEFAULT_CONFIG),
    LocalAiImportRule(DEFAULT_CONFIG),
    CrossModuleImportRule(),
    HardcodedBranchRule(DEFAULT_CONFIG),
    AgentRawSqlRule(),
    AttemptEventsSqlRule(DEFAULT_CONFIG),
    VendorHttpDirectRule(),
    RawQuestionSqlRule(),
    EmbeddingOrderRule(),
    CacheKeySpaceRule(),
    ExternalToolCostRule(),
    AgentsWriteSqlRule(),
)


# ---------------------------------------------------------------------------
# Migration write-scope gate (project book 8.2 + 15 章「迁移门禁」)
#
# ``UPDATE`` / ``DELETE`` in ``alembic/versions/*.py`` and
# ``migrations/sql/*.sql`` may silently rewrite every tenant/account row. The
# rule therefore requires each writing file to *also* mention ``space_id`` (the
# ownership filter) or carry an explicit ``# data_scope: global`` /
# ``-- data_scope: global`` comment. It is a file-level heuristic by design:
# the point is to force the author to state the scope, not to understand SQL.
# ---------------------------------------------------------------------------
def _strip_sql_comments(source: str) -> str:
    """Remove ``--`` and ``/* ... */`` comments, preserving line numbers."""

    without_block = re.sub(
        r"/\*.*?\*/",
        lambda match: "\n" * match.group(0).count("\n"),
        source,
        flags=re.DOTALL,
    )
    return re.sub(r"--[^\n]*", "", without_block)


def _sql_write_hits(source: str) -> list[tuple[int, str]]:
    """Return ``(line, statement)`` for every UPDATE/DELETE statement head."""

    cleaned = _strip_sql_comments(source)
    hits: list[tuple[int, str]] = []
    for number, line in enumerate(cleaned.splitlines(), start=1):
        if MIGRATION_WRITE_SQL_RE.match(line):
            hits.append((number, " ".join(line.split())[:120]))
    return hits


def _docstring_line_spans(tree: ast.AST) -> set[int]:
    """Line numbers occupied by module/class/function docstrings."""

    spans: set[int] = set()
    owners = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
    for node in ast.walk(tree):
        if not isinstance(node, owners):
            continue
        body = getattr(node, "body", None)
        if not body:
            continue
        first = body[0]
        if not isinstance(first, ast.Expr):
            continue
        value = first.value
        if not (isinstance(value, ast.Constant) and isinstance(value.value, str)):
            continue
        start = getattr(value, "lineno", None)
        end = getattr(value, "end_lineno", start)
        if start is None:
            continue
        spans.update(range(start, (end or start) + 1))
    return spans


def _python_write_hits(source: str, tree: ast.AST) -> list[tuple[int, str]]:
    """Return ``(line, statement)`` for SQL strings actually handed to a driver.

    Docstrings are excluded on purpose: they legitimately *describe* a future
    ``UPDATE`` (e.g. the V2 backfill notes in ``003_pgvector_embedding_vec``)
    without executing it.
    """

    docstrings = _docstring_line_spans(tree)
    hits: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
            continue
        start = node.lineno
        end = getattr(node, "end_lineno", start) or start
        if start in docstrings and end in docstrings:
            continue
        if not MIGRATION_WRITE_SQL_RE.search(node.value):
            continue
        # Ignore SQL comments inside the executed string, preserving numbers.
        for offset, line in enumerate(_strip_sql_comments(node.value).splitlines()):
            if MIGRATION_WRITE_SQL_RE.match(line):
                hits.append((start + offset, " ".join(line.split())[:120]))
    return hits


def _has_declared_scope(source: str) -> bool:
    """True when the file states its write scope (space filter or global marker)."""

    return bool(
        MIGRATION_SCOPE_KEY_RE.search(source) or DATA_SCOPE_GLOBAL_RE.search(source)
    )


def _migration_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for directory, suffix in (
        (MIGRATION_PYTHON_GLOB, "*.py"),
        (MIGRATION_SQL_GLOB, "*.sql"),
    ):
        folder = root / directory
        if folder.is_dir():
            files.extend(sorted(path for path in folder.glob(suffix) if path.is_file()))
    return files


def check_migrations(root: Path | str) -> list[Violation]:
    """Scan migration directories for unscoped UPDATE/DELETE statements."""

    root_path = Path(root)
    violations: list[Violation] = []
    for path in _migration_files(root_path):
        rel_path = PurePosixPath(path.relative_to(root_path).as_posix())
        try:
            source = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError) as exc:
            violations.append(
                Violation(rel_path.as_posix(), 1, "parse-error", f"无法读取: {exc}")
            )
            continue
        if _has_declared_scope(source):
            continue
        if path.suffix == ".sql":
            hits = _sql_write_hits(source)
        else:
            try:
                tree = ast.parse(source, filename=rel_path.as_posix())
            except SyntaxError as exc:
                violations.append(
                    Violation(
                        rel_path.as_posix(),
                        exc.lineno or 1,
                        "parse-error",
                        f"Python 语法错误: {exc.msg}",
                    )
                )
                continue
            hits = _python_write_hits(source, tree)
        for line, statement in hits:
            violations.append(
                Violation(
                    rel_path.as_posix(),
                    line,
                    MIGRATION_RULE_ID,
                    (
                        f"迁移里的写语句 {statement!r} 未声明数据范围；"
                        "请带 space_id 过滤，或在文件注释加 '# data_scope: global'"
                    ),
                )
            )
    return violations


def build_rules(config: BoundaryConfig = DEFAULT_CONFIG) -> tuple[Rule, ...]:
    """Build the active rule list from one configuration object."""

    return (
        VendorSdkRule(config),
        LocalAiImportRule(config),
        CrossModuleImportRule(),
        HardcodedBranchRule(config),
        AgentRawSqlRule(),
        AttemptEventsSqlRule(config),
        VendorHttpDirectRule(),
        RawQuestionSqlRule(),
        EmbeddingOrderRule(),
        CacheKeySpaceRule(),
        ExternalToolCostRule(),
        AgentsWriteSqlRule(),
    )


def scan(
    root: Path | str,
    *,
    rules: Sequence[Rule] | None = None,
    config: BoundaryConfig = DEFAULT_CONFIG,
) -> tuple[list[Violation], int]:
    """Scan ``<root>/app/**/*.py`` plus the migration directories.

    Returns violations + the number of files checked (application Python files
    and migration ``.py`` / ``.sql`` files). A syntax error is itself a
    violation so the gate cannot be bypassed with unparsable code.
    """

    root_path = Path(root)
    active_rules = list(rules) if rules is not None else list(build_rules(config))
    active_rules = [
        rule for rule in active_rules if rule.id not in config.disabled_rules
    ]
    app_dir = root_path / "app"
    files = (
        sorted(path for path in app_dir.rglob("*.py") if path.is_file())
        if app_dir.is_dir()
        else []
    )
    violations: list[Violation] = []
    for path in files:
        rel_path = PurePosixPath(path.relative_to(root_path).as_posix())
        try:
            source = path.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            violations.append(
                Violation(rel_path.as_posix(), 1, "parse-error", f"不是 UTF-8: {exc}")
            )
            continue
        try:
            tree = ast.parse(source, filename=rel_path.as_posix())
        except SyntaxError as exc:
            violations.append(
                Violation(
                    rel_path.as_posix(),
                    exc.lineno or 1,
                    "parse-error",
                    f"Python 语法错误: {exc.msg}",
                )
            )
            continue
        for rule in active_rules:
            violations.extend(rule.check(rel_path, source, tree))

    # Migration write-scope gate (independent of the module rule list: it also
    # covers .sql files and must keep running even when a rule is disabled).
    migration_files = _migration_files(root_path)
    violations.extend(check_migrations(root_path))

    violations.sort(key=lambda item: (item.path, item.line, item.rule, item.message))
    return violations, len(files) + len(migration_files)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="架构边界静态检查")
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="backend 根目录（含 app/）",
    )
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument(
        "--disable",
        action="append",
        default=[],
        metavar="RULE",
        help="禁用某条规则（可重复）",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.disable:
        config = BoundaryConfig(
            disabled_rules=tuple(args.disable),
        )
    else:
        config = DEFAULT_CONFIG
    violations, file_count = scan(args.root, config=config)

    if args.json:
        payload = {
            "root": str(Path(args.root).resolve()),
            "files_checked": file_count,
            "count": len(violations),
            "violations": [
                {
                    "path": item.path,
                    "line": item.line,
                    "rule": item.rule,
                    "message": item.message,
                }
                for item in violations
            ],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for item in violations:
            print(item.render())
        if violations:
            print(
                f"FAIL: {len(violations)} violation(s) in {file_count} file(s)",
                file=sys.stderr,
            )
        else:
            print(f"OK: 0 boundary violations ({file_count} files checked)")
    return 1 if violations else 0


if __name__ == "__main__":
    raise SystemExit(main())