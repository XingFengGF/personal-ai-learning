"""Offline third-party license gate (project book 13.1 / 17.2).

Usage:
    uv run python -m scripts.license_check
    uv run python -m scripts.license_check --json
    uv run python -m scripts.license_check --include-optional
    uv run python -m scripts.license_check --render-md

The gate is deny-by-default, fully offline and does not read license text:

1. collect dependency names from ``backend/pyproject.toml`` (project
   dependencies, dependency-groups and optional-dependencies) and
   ``frontend/package.json`` (dependencies / devDependencies / peers / optional);
2. look each name up in ``docs/licenses/inventory.json`` -- the single source of
   truth.  ``docs/licenses/inventory.md`` is rendered from it by ``--render-md``
   and is parsed only when the JSON file does not exist;
3. normalize the registered license (SPDX spelling, common aliases, case) and
   compare it with ``docs/licenses/allowlist.json``.

Unregistered packages, ``UNKNOWN`` licenses, GPL-family licenses and anything
outside the allowlist fail the gate with exit code 1.

``requirements-eval.txt`` / ``requirements-offline.txt`` are not installed by
production (``uv sync`` never reads them), therefore they are gated only with
``--include-optional``.  That mode is expected to stay red until the PyEdmine
license is verified and its LICENSE text archived -- do not "fix" it by
guessing a license.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

#: Repository root: backend/scripts/license_check.py -> backend/scripts -> backend.
REPO_ROOT = Path(__file__).resolve().parents[2]

DOCS_LICENSES = Path("docs") / "licenses"
DEFAULT_INVENTORY_JSON = DOCS_LICENSES / "inventory.json"
DEFAULT_INVENTORY_MD = DOCS_LICENSES / "inventory.md"
DEFAULT_ALLOWLIST = DOCS_LICENSES / "allowlist.json"
PYPROJECT_MANIFEST = Path("backend") / "pyproject.toml"
PACKAGE_JSON_MANIFEST = Path("frontend") / "package.json"
OPTIONAL_REQUIREMENTS = (
    Path("backend") / "requirements-eval.txt",
    Path("backend") / "requirements-offline.txt",
)

SCOPE_ORDER = ("backend", "frontend", "optional")
SCOPE_TITLES = {
    "backend": "后端（backend/pyproject.toml）",
    "frontend": "前端（frontend/package.json）",
    "optional": "可选离线/评估依赖（requirements-eval.txt / requirements-offline.txt）",
    "other": "其他",
}

#: Keys are produced by ``_license_key``; values are the canonical SPDX-ish id.
LICENSE_ALIASES: dict[str, str] = {
    "mit": "MIT",
    "the-mit": "MIT",
    "expat": "MIT",
    "mit-0": "MIT-0",
    "bsd-2-clause": "BSD-2-Clause",
    "simplified-bsd": "BSD-2-Clause",
    "freebsd": "BSD-2-Clause",
    "bsd-3-clause": "BSD-3-Clause",
    "new-bsd": "BSD-3-Clause",
    "modified-bsd": "BSD-3-Clause",
    "apache-2.0": "Apache-2.0",
    "apache-2": "Apache-2.0",
    "apache": "Apache-2.0",
    "asl-2.0": "Apache-2.0",
    "isc": "ISC",
    "psf": "PSF",
    "psf-2.0": "PSF",
    "python-2.0": "PSF",
    "python-software-foundation": "PSF",
    "gpl-2.0": "GPL-2.0",
    "gpl-2.0-only": "GPL-2.0",
    "gplv2": "GPL-2.0",
    "gpl2": "GPL-2.0",
    "gpl-3.0": "GPL-3.0",
    "gpl-3.0-only": "GPL-3.0",
    "gpl-3.0-or-later": "GPL-3.0",
    "gplv3": "GPL-3.0",
    "gpl3": "GPL-3.0",
    "gnu-general-public-v3.0": "GPL-3.0",
    "agpl-3.0": "AGPL-3.0",
    "agpl-3.0-only": "AGPL-3.0",
    "agplv3": "AGPL-3.0",
    "gnu-affero-general-public-v3.0": "AGPL-3.0",
    "lgpl-3.0": "LGPL-3.0",
    "lgplv3": "LGPL-3.0",
    "unknown": "UNKNOWN",
    "unverified": "UNKNOWN",
    "todo": "UNKNOWN",
    "n/a": "UNKNOWN",
}


class LicenseGateError(RuntimeError):
    """The gate itself is misconfigured (missing manifest / inventory / allowlist)."""


def _license_key(raw: str) -> str:
    """Normalize free-form license spellings into an alias key."""
    text = " ".join(raw.split()).strip().lower()
    text = text.replace("_", "-")
    text = re.sub(r"[(),]", "", text)
    text = text.replace(" license", "")
    text = re.sub(r"\s+", "-", text)
    text = text.replace("version-", "")
    return text.strip("-.")


def normalize_license(raw: object) -> str:
    """Return the canonical license id, or ``UNKNOWN`` for empty/unknown values.

    Known spellings ("MIT License", "Apache License, Version 2.0", "PSF-2.0",
    "GNU General Public License v3.0", ...) map to one canonical id so the
    allowlist never depends on case or punctuation.
    """
    if raw is None:
        return "UNKNOWN"
    text = " ".join(str(raw).split()).strip()
    if not text:
        return "UNKNOWN"
    return LICENSE_ALIASES.get(_license_key(text), text)


def canonical_name(name: str) -> str:
    """Canonical package name: PEP 503 for PyPI, lower-case for npm scopes."""
    text = name.strip()
    if text.startswith("@"):
        return text.lower()
    return re.sub(r"[-_.]+", "-", text).lower()


def _display_path(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


@dataclass(frozen=True, slots=True)
class Requirement:
    name: str
    canonical: str
    specifier: str
    source: str


@dataclass(frozen=True, slots=True)
class InventoryEntry:
    name: str
    canonical: str
    version: str
    license: str
    raw_license: str
    source: str
    scope: str
    status: str
    archive: str
    notes: str

    @classmethod
    def from_mapping(cls, data: Mapping[str, object]) -> InventoryEntry:
        name = str(data.get("name") or "").strip()
        if not name:
            raise LicenseGateError("inventory entry is missing a package name")
        raw = data.get("license")
        raw_text = " ".join(str(raw).split()).strip() if raw is not None else ""
        return cls(
            name=name,
            canonical=canonical_name(name),
            version=str(data.get("version") or "").strip(),
            license=normalize_license(raw),
            raw_license=raw_text,
            source=str(data.get("source") or "").strip(),
            scope=str(data.get("scope") or "").strip().lower(),
            status=str(data.get("status") or "").strip() or "已登记",
            archive=str(data.get("archive") or "").strip() or "TODO",
            notes=str(data.get("notes") or "").strip(),
        )


@dataclass(frozen=True, slots=True)
class Allowlist:
    allowed: frozenset[str]
    denied: frozenset[str]
    policy: str = "deny-by-default"

    def violation_rule(self, license_value: str) -> str | None:
        """Return the violation rule for a license, or ``None`` when allowed."""
        if license_value in self.allowed:
            return None
        if license_value in self.denied:
            return "denied-license"
        if license_value == "UNKNOWN":
            return "unknown-license"
        return "not-allowed"


@dataclass(frozen=True, slots=True)
class CheckedDependency:
    requirement: Requirement
    license: str
    rule: str | None

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.requirement.name,
            "specifier": self.requirement.specifier,
            "source": self.requirement.source,
            "license": self.license,
            "status": "ok" if self.rule is None else "violation",
            "rule": self.rule,
        }


@dataclass(frozen=True, slots=True)
class Violation:
    name: str
    specifier: str
    source: str
    license: str
    rule: str
    message: str

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "specifier": self.specifier,
            "source": self.source,
            "license": self.license,
            "rule": self.rule,
            "message": self.message,
        }


@dataclass(frozen=True, slots=True)
class Report:
    dependencies: tuple[CheckedDependency, ...]
    violations: tuple[Violation, ...]
    allowlist: Allowlist
    inventory_path: str
    sources: tuple[str, ...]

    @property
    def ok(self) -> bool:
        return not self.violations

    def to_dict(self) -> dict[str, object]:
        return {
            "ok": self.ok,
            "checked": len(self.dependencies),
            "inventory": self.inventory_path,
            "sources": list(self.sources),
            "allowlist": sorted(self.allowlist.allowed),
            "denied": sorted(self.allowlist.denied),
            "violations": [violation.to_dict() for violation in self.violations],
            "dependencies": [dependency.to_dict() for dependency in self.dependencies],
        }


def _requirement_from_text(text: str, source: str) -> Requirement | None:
    """Parse one pyproject/requirements line into a name-only requirement."""
    line = text.split("#", 1)[0].strip()
    if not line or line.startswith("-"):
        return None
    match = re.match(r"([A-Za-z0-9][A-Za-z0-9._-]*)", line)
    if match is None:
        return None
    name = match.group(1)
    return Requirement(
        name=name,
        canonical=canonical_name(name),
        specifier=line[len(name) :].strip(),
        source=source,
    )


def parse_pyproject(path: Path) -> list[Requirement]:
    """Read project dependencies, dependency-groups and optional-dependencies."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise LicenseGateError(f"cannot read {path}: {exc}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise LicenseGateError(f"invalid TOML in {path}: {exc}") from exc

    project = data.get("project")
    if not isinstance(project, dict):
        raise LicenseGateError(f"{path} has no [project] table")

    raw: list[object] = []
    dependencies = project.get("dependencies")
    if isinstance(dependencies, list):
        raw.extend(dependencies)
    groups = data.get("dependency-groups")
    if isinstance(groups, dict):
        for group in groups.values():
            if isinstance(group, list):
                raw.extend(group)
    optional = project.get("optional-dependencies")
    if isinstance(optional, dict):
        for extra in optional.values():
            if isinstance(extra, list):
                raw.extend(extra)

    requirements: list[Requirement] = []
    for item in raw:
        if not isinstance(item, str):
            continue
        requirement = _requirement_from_text(item, path.as_posix())
        if requirement is not None:
            requirements.append(requirement)
    return requirements


def parse_package_json(path: Path) -> list[Requirement]:
    """Read dependencies / devDependencies / peer / optional sections."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise LicenseGateError(f"cannot read {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise LicenseGateError(f"invalid JSON in {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise LicenseGateError(f"{path} must contain a JSON object")

    requirements: list[Requirement] = []
    for section in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
        packages = data.get(section)
        if not isinstance(packages, dict):
            continue
        for name, specifier in packages.items():
            requirements.append(
                Requirement(
                    name=str(name),
                    canonical=canonical_name(str(name)),
                    specifier=str(specifier),
                    source=path.as_posix(),
                )
            )
    return requirements


def parse_requirements_file(path: Path) -> list[Requirement]:
    """Read a pip requirements file (comments and pip flags are skipped)."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise LicenseGateError(f"cannot read {path}: {exc}") from exc

    requirements: list[Requirement] = []
    for line in lines:
        requirement = _requirement_from_text(line, path.as_posix())
        if requirement is not None:
            requirements.append(requirement)
    return requirements


def _rebase_source(requirements: list[Requirement], root: Path) -> list[Requirement]:
    """Report manifest paths relative to the repo root (stable JSON output)."""
    return [
        Requirement(
            name=requirement.name,
            canonical=requirement.canonical,
            specifier=requirement.specifier,
            source=_display_path(Path(requirement.source), root),
        )
        for requirement in requirements
    ]


def collect_requirements(repo_root: Path, *, include_optional: bool = False) -> list[Requirement]:
    """Collect declared direct dependencies, de-duplicated, in stable order."""
    for relative in (PYPROJECT_MANIFEST, PACKAGE_JSON_MANIFEST):
        if not (repo_root / relative).is_file():
            raise LicenseGateError(f"manifest not found: {repo_root / relative}")

    requirements: list[Requirement] = []
    requirements.extend(parse_pyproject(repo_root / PYPROJECT_MANIFEST))
    requirements.extend(parse_package_json(repo_root / PACKAGE_JSON_MANIFEST))
    if include_optional:
        for relative in OPTIONAL_REQUIREMENTS:
            path = repo_root / relative
            if path.is_file():
                requirements.extend(parse_requirements_file(path))
    requirements = _rebase_source(requirements, repo_root)

    unique: list[Requirement] = []
    seen: set[tuple[str, str]] = set()
    for requirement in requirements:
        key = (requirement.canonical, requirement.source)
        if key in seen:
            continue
        seen.add(key)
        unique.append(requirement)
    return unique


def _clean_cell(value: str) -> str:
    return value.strip().strip("`*").strip()


def _parse_inventory_markdown(text: str, path: Path) -> list[dict[str, str]]:
    """Fallback parser for a generated inventory.md table."""
    entries: list[dict[str, str]] = []
    columns: dict[str, int] | None = None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line.startswith("|"):
            columns = None
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if columns is None:
            if any("包名" in cell for cell in cells) and any("许可证" in cell for cell in cells):
                columns = {}
                for index, cell in enumerate(cells):
                    for key in ("包名", "版本", "许可证", "来源", "状态", "原文"):
                        if key in cell and key not in columns:
                            columns[key] = index
                if "包名" not in columns or "许可证" not in columns:
                    raise LicenseGateError(f"{path}: inventory table needs 包名 and 许可证 columns")
            continue
        if all(set(cell) <= set("-: ") for cell in cells):
            continue

        def cell_value(key: str) -> str:
            index = columns.get(key) if columns else None
            if index is None or index >= len(cells):
                return ""
            return _clean_cell(cells[index])

        name = cell_value("包名")
        if not name:
            continue
        entries.append(
            {
                "name": name,
                "version": cell_value("版本"),
                "license": cell_value("许可证"),
                "source": cell_value("来源"),
                "status": cell_value("状态"),
                "archive": cell_value("原文"),
            }
        )
    return entries


def load_inventory(path: Path) -> dict[str, InventoryEntry]:
    """Load inventory.json (or fall back to inventory.md) keyed by canonical name."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise LicenseGateError(f"cannot read inventory {path}: {exc}") from exc

    if path.suffix.lower() == ".json":
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise LicenseGateError(f"invalid inventory JSON {path}: {exc}") from exc
        packages = data.get("packages") if isinstance(data, dict) else data
        if not isinstance(packages, list):
            raise LicenseGateError(f"{path} must be a package list or contain a 'packages' list")
        mappings: list[object] = packages
    else:
        mappings = list(_parse_inventory_markdown(text, path))

    inventory: dict[str, InventoryEntry] = {}
    for item in mappings:
        if not isinstance(item, dict):
            raise LicenseGateError(
                f"{path}: every inventory entry must be an object, got {type(item).__name__}"
            )
        entry = InventoryEntry.from_mapping(item)
        if entry.canonical in inventory:
            raise LicenseGateError(f"{path}: duplicate inventory entry for {entry.name}")
        inventory[entry.canonical] = entry
    if not inventory:
        raise LicenseGateError(f"{path}: no packages registered")
    return inventory


def load_allowlist(path: Path) -> Allowlist:
    """Load the data-driven allowlist (deny-by-default)."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise LicenseGateError(f"cannot read allowlist {path}: {exc}") from exc
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise LicenseGateError(f"invalid allowlist JSON {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise LicenseGateError(f"{path} must contain a JSON object")

    raw_allowed = data.get("allowed") or data.get("licenses")
    if not isinstance(raw_allowed, list) or not raw_allowed:
        raise LicenseGateError(f"{path}: 'allowed' must be a non-empty list")
    allowed = frozenset(normalize_license(item) for item in raw_allowed)
    if "UNKNOWN" in allowed:
        raise LicenseGateError(f"{path}: UNKNOWN must not be allowlisted")

    raw_denied = data.get("denied") or []
    if not isinstance(raw_denied, list):
        raise LicenseGateError(f"{path}: 'denied' must be a list")
    denied = frozenset(normalize_license(item) for item in raw_denied)
    return Allowlist(
        allowed=allowed,
        denied=denied,
        policy=str(data.get("policy") or "deny-by-default"),
    )


def _resolve_inventory_path(repo_root: Path, explicit: Path | None) -> Path:
    if explicit is not None:
        return Path(explicit)
    json_path = repo_root / DEFAULT_INVENTORY_JSON
    if json_path.is_file():
        return json_path
    return repo_root / DEFAULT_INVENTORY_MD


def _violation(
    requirement: Requirement,
    license_value: str,
    rule: str,
    inventory_path: Path,
) -> Violation:
    version = requirement.specifier or "(no version constraint)"
    where = f"{requirement.name} {version} ({requirement.source})"
    if rule == "unregistered":
        message = f"{where}: 未在 {inventory_path.as_posix()} 登记，先补 inventory 再提 PR"
    elif rule == "unknown-license":
        message = f"{where}: 许可证为 UNKNOWN，先核对上游 LICENSE 并登记 SPDX 名称"
    elif rule == "denied-license":
        message = f"{where}: 许可证 {license_value} 属 GPL 家族，策略禁止"
    else:
        message = f"{where}: 许可证 {license_value} 不在白名单内"
    return Violation(
        name=requirement.name,
        specifier=requirement.specifier,
        source=requirement.source,
        license=license_value,
        rule=rule,
        message=message,
    )


def check(
    repo_root: Path | str = REPO_ROOT,
    *,
    inventory_path: Path | str | None = None,
    allowlist_path: Path | str | None = None,
    include_optional: bool = False,
) -> Report:
    """Run the gate and return a structured report (never exits)."""
    root = Path(repo_root)
    inventory_file = _resolve_inventory_path(
        root, Path(inventory_path) if inventory_path is not None else None
    )
    allowlist_file = Path(allowlist_path) if allowlist_path is not None else root / DEFAULT_ALLOWLIST

    inventory = load_inventory(inventory_file)
    allowlist = load_allowlist(allowlist_file)
    requirements = collect_requirements(root, include_optional=include_optional)

    checked: list[CheckedDependency] = []
    violations: list[Violation] = []
    for requirement in requirements:
        entry = inventory.get(requirement.canonical)
        if entry is None:
            license_value = "UNREGISTERED"
            rule: str | None = "unregistered"
        else:
            license_value = entry.license
            rule = allowlist.violation_rule(license_value)
        checked.append(
            CheckedDependency(requirement=requirement, license=license_value, rule=rule)
        )
        if rule is not None:
            violations.append(_violation(requirement, license_value, rule, inventory_file))

    return Report(
        dependencies=tuple(checked),
        violations=tuple(violations),
        allowlist=allowlist,
        inventory_path=_display_path(inventory_file, root),
        sources=tuple(sorted({requirement.source for requirement in requirements})),
    )


def _markdown_cell(value: str) -> str:
    text = value.replace("|", "\\|").replace("\n", " ").strip()
    return text or "—"


def render_inventory_markdown(inventory: Mapping[str, InventoryEntry]) -> str:
    """Render docs/licenses/inventory.md from the JSON inventory."""
    grouped: dict[str, list[InventoryEntry]] = {scope: [] for scope in SCOPE_ORDER}
    grouped["other"] = []
    for entry in inventory.values():
        scope = entry.scope if entry.scope in grouped else "other"
        grouped[scope].append(entry)
    for entries in grouped.values():
        entries.sort(key=lambda item: item.name.lower())

    counts = {scope: len(entries) for scope, entries in grouped.items()}
    unknown = [entry for entry in inventory.values() if entry.license == "UNKNOWN"]

    lines: list[str] = [
        "# 第三方依赖许可证清单（inventory）",
        "",
        "> 本文件由 [`backend/scripts/license_check.py`](../../backend/scripts/license_check.py)",
        "> 的 `--render-md` 从 [`inventory.json`](inventory.json) 生成，**不要手改**。",
        "> 改许可证信息请改 `inventory.json`，然后执行",
        "> `cd backend && uv run python -m scripts.license_check --render-md`。",
        "> 归档规则见 [`README.md`](README.md)，白名单见 [`allowlist.json`](allowlist.json)。",
        "",
        "口径：",
        "",
        "- 只登记 **直接依赖**（含 dev / 可选），不展开传递依赖；传递依赖由各自的直接依赖负责。",
        "- 许可证只写 SPDX 名称与出处，**不复制上游 LICENSE 原文**；原文未归档的条目统一标 `TODO`。",
        "- 默认门禁只检查 `backend/pyproject.toml` 与 `frontend/package.json`；",
        "  `requirements-eval.txt` / `requirements-offline.txt` 里的可选依赖需要 `--include-optional`。",
        "- `UNKNOWN` 会让门禁失败（`--include-optional` 模式下立即生效）；不要为了通过而猜许可证。",
        "",
    ]
    count_rows = [
        "| 范围 | 数量 | 门禁口径 |",
        "| --- | --- | --- |",
        f"| 后端 | {counts['backend']} | 默认检查 |",
        f"| 前端 | {counts['frontend']} | 默认检查 |",
        f"| 可选离线/评估 | {counts['optional']} | 仅 `--include-optional` |",
    ]
    if counts["other"]:
        count_rows.append(f"| 其他 | {counts['other']} | 未归类，需补 scope |")
    count_rows.append(f"| 合计 | {len(inventory)} | — |")
    lines.extend(count_rows)
    lines.append("")

    for scope in (*SCOPE_ORDER, "other"):
        entries = grouped[scope]
        if not entries:
            continue
        lines.extend(
            [
                f"## {SCOPE_TITLES[scope]}",
                "",
                "| 包名 | 版本 | 许可证 | 来源 | 状态 | LICENSE 原文 / 获取方式 |",
                "| --- | --- | --- | --- | --- | --- |",
            ]
        )
        for entry in entries:
            lines.append(
                "| `{name}` | {version} | {license} | {source} | {status} | {archive} |".format(
                    name=_markdown_cell(entry.name),
                    version=_markdown_cell(entry.version),
                    license=_markdown_cell(entry.license),
                    source=_markdown_cell(entry.source),
                    status=_markdown_cell(entry.status),
                    archive=_markdown_cell(entry.archive),
                )
            )
        lines.append("")

    if unknown:
        lines.extend(
            [
                "## 待人工核实（UNKNOWN）",
                "",
                "这些包的许可证资料互相冲突或缺失，门禁按 UNKNOWN 处理；归档原文并核实前不要放行：",
                "",
            ]
        )
        for entry in sorted(unknown, key=lambda item: item.name.lower()):
            lines.append(f"- `{entry.name}`")
            lines.append(f"  - 结论：{entry.notes or '缺少许可证结论'}")
            lines.append(f"  - 获取方式：{entry.archive or 'TODO'}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def _print_report(report: Report) -> None:
    print(
        f"license gate: {len(report.dependencies)} dependencies checked"
        f" - inventory {report.inventory_path}"
    )
    for dependency in report.dependencies:
        requirement = dependency.requirement
        state = "ok  " if dependency.rule is None else "FAIL"
        print(
            f"  {state} {requirement.name:<28} {dependency.license:<14} {requirement.source}"
        )
    if report.ok:
        allowed = ", ".join(sorted(report.allowlist.allowed))
        print(f"PASS: all licenses within allowlist ({allowed})")
        return
    print(f"FAIL: {len(report.violations)} violation(s)")
    for violation in report.violations:
        print(f"  - {violation.message}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="scripts.license_check",
        description="Offline third-party license gate (deny-by-default).",
    )
    parser.add_argument("--json", action="store_true", help="emit a machine-readable JSON report")
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=REPO_ROOT,
        help="repository root containing backend/ and frontend/ (default: auto-detected)",
    )
    parser.add_argument(
        "--inventory",
        type=Path,
        default=None,
        help="inventory JSON path (default: docs/licenses/inventory.json, .md as fallback)",
    )
    parser.add_argument(
        "--allowlist",
        type=Path,
        default=None,
        help="allowlist JSON path (default: docs/licenses/allowlist.json)",
    )
    parser.add_argument(
        "--include-optional",
        action="store_true",
        help="also gate requirements-eval.txt / requirements-offline.txt",
    )
    parser.add_argument(
        "--render-md",
        action="store_true",
        help="render inventory.md from the JSON inventory and exit",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = Path(args.repo_root).resolve()

    try:
        if args.render_md:
            inventory_file = (
                Path(args.inventory)
                if args.inventory is not None
                else root / DEFAULT_INVENTORY_JSON
            )
            inventory = load_inventory(inventory_file)
            md_path = inventory_file.with_suffix(".md")
            md_path.write_text(
                render_inventory_markdown(inventory), encoding="utf-8", newline="\n"
            )
            print(f"wrote {md_path}")
            return 0
        report = check(
            root,
            inventory_path=args.inventory,
            allowlist_path=args.allowlist,
            include_optional=args.include_optional,
        )
    except LicenseGateError as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        else:
            print(f"license gate error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        _print_report(report)
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())