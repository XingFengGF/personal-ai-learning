"""Vendored third-party source gate (project book 13.1 / 17.2).

Usage:
    uv run python -m scripts.vendored_check
    uv run python -m scripts.vendored_check --json

Why this gate exists
--------------------
``scripts/license_check.py`` only reads ``backend/pyproject.toml`` and
``frontend/package.json``: it answers "is this *dependency* allowed?".  Copying
an upstream source file into the repository never touches either manifest, so
the dependency gate stays green while the license obligation is real.  This
gate closes that hole.  It is deny-by-default and fully offline; it never reads
or copies upstream license text.

Three checks, all reported, never auto-fixed:

1. **Registry integrity** -- every entry of ``docs/licenses/vendored.json`` must
   carry ``repo`` / ``commit`` / ``spdx`` / ``files`` / ``license_file``; its
   ``spdx`` must not be in ``denied_license_types`` of
   ``docs/licenses/denied.json``; every listed file and the archived
   ``license_file`` must exist in the repository.
2. **Header obligation** -- the first ``HEADER_LINES`` lines of every registered
   file must contain both ``SPDX-License-Identifier:`` and ``Copyright``, i.e.
   the attribution the upstream license requires (MIT: copyright notice +
   license text; Apache-2.0: additionally a "modified" statement).
3. **Reverse scan** -- ``backend/app/**``, ``frontend/src/**`` and
   ``backend/offline/**`` (``.py`` / ``.ts`` / ``.tsx`` / ``.js``) must not
   contain an ``SPDX-License-Identifier:`` header unless the file is registered
   in ``vendored.json``, and must not name any repository listed in
   ``denied_repos`` (those have no LICENSE file = all rights reserved).
   ``docs/`` is deliberately out of scope: it legitimately *quotes* these
   names while auditing them.

A violation prints as ``path:line: RULE: message`` and exits with code 1.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

#: Repository root: backend/scripts/vendored_check.py -> backend/scripts -> backend.
REPO_ROOT = Path(__file__).resolve().parents[2]

DOCS_LICENSES = Path("docs") / "licenses"
DEFAULT_VENDORED = DOCS_LICENSES / "vendored.json"
DEFAULT_DENIED = DOCS_LICENSES / "denied.json"

#: Directories scanned by the reverse check (relative to the repo root).
SCAN_ROOTS = ("backend/app", "frontend/src", "backend/offline")
#: Extensions that may carry copied source.
SCAN_SUFFIXES = frozenset({".py", ".ts", ".tsx", ".js"})
#: Directories never walked: build output and caches, not our source.
EXCLUDE_DIRS = frozenset({"__pycache__", "node_modules", "dist", "build", ".venv"})

#: How many leading lines are searched for the attribution header.
HEADER_LINES = 15
SPDX_MARKER = "SPDX-License-Identifier:"
COPYRIGHT_MARKER = "Copyright"

REQUIRED_FIELDS = ("repo", "commit", "spdx", "files", "license_file")


class VendoredGateError(RuntimeError):
    """The gate itself is misconfigured (unreadable/invalid JSON)."""


@dataclass(frozen=True, slots=True)
class Violation:
    path: str
    line: int
    rule: str
    message: str

    def render(self) -> str:
        return f"{self.path}:{self.line}: {self.rule}: {self.message}"

    def to_dict(self) -> dict[str, object]:
        return {
            "path": self.path,
            "line": self.line,
            "rule": self.rule,
            "message": self.message,
        }


@dataclass(frozen=True, slots=True)
class VendoredEntry:
    """One registered upstream copy (a mapping of ``vendored.json``)."""

    repo: str
    commit: str
    spdx: str
    license_file: str
    files: tuple[str, ...]
    modified: bool
    notice: str
    raw: dict[str, object] = field(default_factory=dict, compare=False)


@dataclass(frozen=True, slots=True)
class DeniedPolicy:
    denied_repos: tuple[str, ...]
    denied_license_types: frozenset[str]
    #: ``owner/repo`` and the bare repo name, all lower-case, for the scan.
    repo_names: frozenset[str]

    def is_denied_license(self, spdx: str) -> bool:
        return spdx.strip().upper() in self.denied_license_types


@dataclass(frozen=True, slots=True)
class Report:
    entries: tuple[VendoredEntry, ...]
    violations: tuple[Violation, ...]
    scanned_files: int
    vendored_path: str
    denied_path: str

    @property
    def ok(self) -> bool:
        return not self.violations

    def to_dict(self) -> dict[str, object]:
        return {
            "ok": self.ok,
            "vendored": self.vendored_path,
            "denied": self.denied_path,
            "vendored_entries": len(self.entries),
            "vendored_files": sum(len(entry.files) for entry in self.entries),
            "scanned_files": self.scanned_files,
            "violations": [violation.to_dict() for violation in self.violations],
        }


def _read_json(path: Path, what: str) -> object:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise VendoredGateError(f"cannot read {what} {path}: {exc}") from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise VendoredGateError(f"invalid JSON in {what} {path}: {exc}") from exc


def _display_path(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def load_denied(path: Path) -> DeniedPolicy:
    """Load the denied-repository / denied-license policy."""
    data = _read_json(path, "denied policy")
    if not isinstance(data, dict):
        raise VendoredGateError(f"{path} must contain a JSON object")

    raw_repos = data.get("denied_repos") or []
    if not isinstance(raw_repos, list):
        raise VendoredGateError(f"{path}: 'denied_repos' must be a list")
    repos: list[str] = []
    for item in raw_repos:
        if isinstance(item, dict):
            name = str(item.get("repo") or "").strip()
        else:
            name = str(item).strip()
        if name:
            repos.append(name)

    raw_types = data.get("denied_license_types") or []
    if not isinstance(raw_types, list):
        raise VendoredGateError(f"{path}: 'denied_license_types' must be a list")
    types = frozenset(str(item).strip().upper() for item in raw_types if str(item).strip())

    names: set[str] = set()
    for repo in repos:
        names.add(repo.lower())
        names.add(repo.rsplit("/", 1)[-1].lower())
    return DeniedPolicy(
        denied_repos=tuple(repos),
        denied_license_types=types,
        repo_names=frozenset(names),
    )


def _normalize_repo_path(value: object) -> str:
    """Repo-relative POSIX path for a registered file (``./a/b`` -> ``a/b``)."""
    text = str(value or "").strip().replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return PurePosixPath(text).as_posix().lstrip("/")


def load_vendored(path: Path) -> list[dict[str, object]]:
    """Return the raw registry entries (validation happens in :func:`check`)."""
    data = _read_json(path, "vendored registry")
    if isinstance(data, list):
        entries = data
    elif isinstance(data, dict):
        entries = data.get("vendored")
        if entries is None:
            raise VendoredGateError(f"{path}: missing 'vendored' list")
    else:
        raise VendoredGateError(f"{path} must contain a JSON object or list")
    if not isinstance(entries, list):
        raise VendoredGateError(f"{path}: 'vendored' must be a list")
    return [item for item in entries]


def _entry_violations(
    raw: dict[str, object],
    index: int,
    policy: DeniedPolicy,
    registry: str,
) -> tuple[VendoredEntry | None, list[Violation]]:
    """Validate one registry entry; returns the entry (if shaped) + violations."""
    violations: list[Violation] = []
    where = f"{registry}#/vendored/{index}"

    if not isinstance(raw, dict):
        return None, [
            Violation(
                where,
                0,
                "invalid-entry",
                f"条目必须是 JSON 对象，实际是 {type(raw).__name__}",
            )
        ]

    missing = [
        name
        for name in REQUIRED_FIELDS
        if not (raw.get(name) or (name == "files" and raw.get(name) == []))
    ]
    if missing:
        violations.append(
            Violation(
                where,
                0,
                "missing-field",
                f"缺少必填字段 {', '.join(missing)}；登记 vendored 代码必须写明 repo/commit/spdx/files/license_file",
            )
        )

    files_raw = raw.get("files")
    files: tuple[str, ...] = ()
    if isinstance(files_raw, list):
        files = tuple(
            name
            for name in (_normalize_repo_path(item) for item in files_raw)
            if name
        )
    elif files_raw is not None:
        violations.append(
            Violation(where, 0, "invalid-entry", "'files' 必须是字符串数组")
        )

    spdx = str(raw.get("spdx") or "").strip()
    if spdx and policy.is_denied_license(spdx):
        violations.append(
            Violation(
                where,
                0,
                "denied-license",
                f"spdx={spdx} 属于 denied_license_types（AGPL 第 13 条网络服务即触发源码提供义务）；"
                "不允许以复制源码的方式引入",
            )
        )

    repo = str(raw.get("repo") or "").strip()
    if repo and repo.lower() in policy.repo_names:
        violations.append(
            Violation(
                where,
                0,
                "denied-repo",
                f"repo={repo} 在 denied_repos 中（无 LICENSE 文件 = 保留所有权利）；一行都不能抄",
            )
        )

    entry = VendoredEntry(
        repo=repo,
        commit=str(raw.get("commit") or "").strip(),
        spdx=spdx,
        license_file=_normalize_repo_path(raw.get("license_file")),
        files=files,
        modified=bool(raw.get("modified")),
        notice=str(raw.get("notice") or "").strip(),
        raw=dict(raw),
    )
    return entry, violations


def _scan_candidates(root: Path) -> list[Path]:
    """Every scannable source file under :data:`SCAN_ROOTS`, sorted."""
    found: list[Path] = []
    for relative in SCAN_ROOTS:
        base = root / relative
        if not base.is_dir():
            continue
        for path in base.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in SCAN_SUFFIXES:
                continue
            parts = set(path.relative_to(root).parts)
            if parts & EXCLUDE_DIRS:
                continue
            found.append(path)
    return sorted(found)


def _first_marker_line(lines: Sequence[str], needle: str) -> int:
    lowered = needle.lower()
    for number, line in enumerate(lines, start=1):
        if lowered in line.lower():
            return number
    return 0


def check(
    repo_root: Path | str = REPO_ROOT,
    *,
    vendored_path: Path | str | None = None,
    denied_path: Path | str | None = None,
) -> Report:
    """Run all three checks and return a structured report (never exits)."""
    root = Path(repo_root)
    registry_file = (
        Path(vendored_path) if vendored_path is not None else root / DEFAULT_VENDORED
    )
    policy_file = (
        Path(denied_path) if denied_path is not None else root / DEFAULT_DENIED
    )
    registry_display = _display_path(registry_file, root)
    policy = load_denied(policy_file)
    raw_entries = load_vendored(registry_file)

    violations: list[Violation] = []
    entries: list[VendoredEntry] = []
    registered: dict[str, str] = {}  # repo-relative path -> repo label

    # --- 1. registry integrity ---------------------------------------------
    for index, raw in enumerate(raw_entries):
        entry, entry_violations = _entry_violations(
            raw, index, policy, registry_display
        )
        violations.extend(entry_violations)
        if entry is None:
            continue
        entries.append(entry)
        if entry.license_file and not (root / entry.license_file).is_file():
            violations.append(
                Violation(
                    registry_display,
                    0,
                    "license-file-missing",
                    f"{entry.repo}: license_file {entry.license_file!r} 不存在；"
                    "先归档上游 LICENSE 原文再登记",
                )
            )
        for name in entry.files:
            if name in registered and registered[name] != entry.repo:
                violations.append(
                    Violation(
                        registry_display,
                        0,
                        "duplicate-file",
                        f"{name!r} 同时登记在 {registered[name]} 与 {entry.repo} 下",
                    )
                )
            registered.setdefault(name, entry.repo)
            if not (root / name).is_file():
                violations.append(
                    Violation(
                        registry_display,
                        0,
                        "file-missing",
                        f"{entry.repo}: 登记的文件 {name!r} 不存在；"
                        "删除后请同步从 vendored.json 移除",
                    )
                )

    # --- 2. attribution header on every registered file ---------------------
    for name, repo in registered.items():
        path = root / name
        if not path.is_file():
            continue  # already reported as file-missing
        try:
            lines = path.read_text(encoding="utf-8").splitlines()[:HEADER_LINES]
        except (UnicodeDecodeError, OSError) as exc:
            violations.append(
                Violation(name, 1, "unreadable-file", f"无法按 UTF-8 读取: {exc}")
            )
            continue
        head = "\n".join(lines)
        missing_markers = [
            marker
            for marker in (SPDX_MARKER, COPYRIGHT_MARKER)
            if marker.lower() not in head.lower()
        ]
        if missing_markers:
            violations.append(
                Violation(
                    name,
                    1,
                    "missing-attribution-header",
                    f"{repo}: 前 {HEADER_LINES} 行缺少 {', '.join(missing_markers)}；"
                    f"复制 MIT/Apache 代码必须保留版权声明与 SPDX 标识（见 docs/licenses/README.md）",
                )
            )

    # --- 3. reverse scan: unregistered SPDX headers / denied repo names -----
    candidates = _scan_candidates(root)
    for path in candidates:
        relative = _display_path(path, root)
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue  # binary-ish or unreadable: not source we can judge
        lines = text.splitlines()

        if relative not in registered:
            line = _first_marker_line(lines, SPDX_MARKER)
            if line:
                violations.append(
                    Violation(
                        relative,
                        line,
                        "unregistered-vendored-file",
                        "含 SPDX-License-Identifier 但未在 "
                        f"{registry_display} 登记；复制进来的第三方源码必须登记 repo/commit/spdx/files/license_file",
                    )
                )

        lowered = text.lower()
        for denied in policy.denied_repos:
            needle = denied.lower()
            if needle not in lowered:
                continue
            line = _first_marker_line(lines, needle) or 1
            violations.append(
                Violation(
                    relative,
                    line,
                    "denied-repo-reference",
                    f"代码中出现被拒绝的仓库 {denied!r}（无 LICENSE 文件 = 保留所有权利）；"
                    "不复制、不 import、不翻译，只读 README 了解思路",
                )
            )

    violations.sort(key=lambda item: (item.path, item.line, item.rule, item.message))
    return Report(
        entries=tuple(entries),
        violations=tuple(violations),
        scanned_files=len(candidates),
        vendored_path=registry_display,
        denied_path=_display_path(policy_file, root),
    )


def _print_report(report: Report) -> None:
    files = sum(len(entry.files) for entry in report.entries)
    print(
        f"vendored gate: {len(report.entries)} entr(y/ies), {files} registered file(s),"
        f" {report.scanned_files} source file(s) scanned - registry {report.vendored_path}"
    )
    for entry in report.entries:
        print(f"  ok   {entry.repo}@{entry.commit}  {entry.spdx}  {len(entry.files)} file(s)")
    if report.ok:
        print("PASS: no unregistered vendored source, no denied repository reference")
        return
    print(f"FAIL: {len(report.violations)} violation(s)")
    for violation in report.violations:
        print(f"  - {violation.render()}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="scripts.vendored_check",
        description="Vendored third-party source gate (deny-by-default).",
    )
    parser.add_argument("--json", action="store_true", help="emit a machine-readable JSON report")
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=REPO_ROOT,
        help="repository root containing backend/ and frontend/ (default: auto-detected)",
    )
    parser.add_argument(
        "--vendored",
        type=Path,
        default=None,
        help="vendored registry JSON path (default: docs/licenses/vendored.json)",
    )
    parser.add_argument(
        "--denied",
        type=Path,
        default=None,
        help="denied policy JSON path (default: docs/licenses/denied.json)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = Path(args.repo_root).resolve()

    try:
        report = check(root, vendored_path=args.vendored, denied_path=args.denied)
    except VendoredGateError as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        else:
            print(f"vendored gate error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        _print_report(report)
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())