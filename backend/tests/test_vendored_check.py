"""Vendored source gate: registry integrity, attribution headers, reverse scan.

Every case builds a throw-away repository under ``tmp_path`` (registry +
policy + fake source tree), so no rule depends on the real repo contents.  The
last two tests pin the real repository: it must stay green, and ``denied.json``
must keep the four no-LICENSE repositories from the reuse audit.
"""

from __future__ import annotations

import json
from pathlib import Path

from scripts.vendored_check import HEADER_LINES, check, main

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
DENIED_JSON = REPO_ROOT / "docs" / "licenses" / "denied.json"

DENIED_REPOS = (
    "omnijk/dsh-learn-expert",
    "duncan-buildroom/freeskills",
    "princ3kr/Notebook-LM-Mini",
    "shreeya-g10/concept-dependency-learning-path",
)

VENDORED_FILE = "backend/app/_vendored/demo.py"
LICENSE_FILE = "docs/licenses/MIT-example-authors.txt"

GOOD_HEADER = """# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Example Authors
# Vendored from example/authors@0123456789abcdef (unmodified).
"""


def _entry(**overrides: object) -> dict[str, object]:
    entry: dict[str, object] = {
        "repo": "example/authors",
        "commit": "0123456789abcdef0123456789abcdef01234567",
        "spdx": "MIT",
        "license_file": LICENSE_FILE,
        "files": [VENDORED_FILE],
        "modified": False,
        "notice": "原样复制，未修改",
    }
    entry.update(overrides)
    return entry


def _default_files() -> dict[str, str]:
    return {
        LICENSE_FILE: "MIT License\n\nCopyright (c) 2026 Example Authors\n",
        VENDORED_FILE: GOOD_HEADER + "\nVALUE = 1\n",
    }


def _write_repo(
    tmp_path: Path,
    entries: list[dict[str, object]] | None = None,
    *,
    files: dict[str, str] | None = None,
    denied: dict[str, object] | None = None,
) -> Path:
    root = tmp_path / "repo"
    for relative in ("docs/licenses", "backend/app", "frontend/src", "backend/offline"):
        (root / relative).mkdir(parents=True, exist_ok=True)

    (root / "docs" / "licenses" / "vendored.json").write_text(
        json.dumps(
            {
                "$schema_note": "登记被复制进本仓库的第三方源码。",
                "vendored": entries or [],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    policy = denied if denied is not None else json.loads(DENIED_JSON.read_text(encoding="utf-8"))
    (root / "docs" / "licenses" / "denied.json").write_text(
        json.dumps(policy, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    for name, text in (files or {}).items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def _rules(report) -> list[str]:
    return [violation.rule for violation in report.violations]


# --- 1. the happy paths ----------------------------------------------------


def test_empty_registry_passes(tmp_path: Path) -> None:
    report = check(_write_repo(tmp_path, []))

    assert report.ok, [violation.message for violation in report.violations]
    assert report.entries == ()
    assert report.vendored_path == "docs/licenses/vendored.json"


def test_registered_entry_passes(tmp_path: Path) -> None:
    report = check(_write_repo(tmp_path, [_entry()], files=_default_files()))

    assert report.ok, [violation.message for violation in report.violations]
    assert len(report.entries) == 1
    assert report.entries[0].repo == "example/authors"
    assert report.entries[0].files == (VENDORED_FILE,)


def test_clean_tree_without_any_spdx_header_passes(tmp_path: Path) -> None:
    files = {
        "backend/app/modules/attempts/service.py": "VALUE = 1\n",
        "frontend/src/App.tsx": "export const App = () => null;\n",
        "backend/offline/fsrs/scheduler.py": "VALUE = 2\n",
    }
    report = check(_write_repo(tmp_path, [], files=files))

    assert report.ok
    assert report.scanned_files == 3


# --- 2. registry integrity -------------------------------------------------


def test_missing_commit_fails(tmp_path: Path) -> None:
    entry = _entry()
    del entry["commit"]

    report = check(_write_repo(tmp_path, [entry], files=_default_files()))

    assert not report.ok
    assert "missing-field" in _rules(report)
    violation = next(item for item in report.violations if item.rule == "missing-field")
    assert "commit" in violation.message


def test_agpl_spdx_fails(tmp_path: Path) -> None:
    report = check(
        _write_repo(tmp_path, [_entry(spdx="AGPL-3.0")], files=_default_files())
    )

    assert not report.ok
    assert "denied-license" in _rules(report)
    violation = next(item for item in report.violations if item.rule == "denied-license")
    assert "AGPL-3.0" in violation.message


def test_sspl_and_busl_spdx_fail(tmp_path: Path) -> None:
    for index, spdx in enumerate(("SSPL-1.0", "BUSL-1.1", "cc-by-nc-4.0")):
        root = _write_repo(
            tmp_path / f"case{index}", [_entry(spdx=spdx)], files=_default_files()
        )
        report = check(root)

        assert not report.ok, spdx
        assert "denied-license" in _rules(report), spdx


def test_denied_repo_in_registry_fails(tmp_path: Path) -> None:
    report = check(
        _write_repo(
            tmp_path,
            [_entry(repo="omnijk/dsh-learn-expert")],
            files=_default_files(),
        )
    )

    assert not report.ok
    assert "denied-repo" in _rules(report)


def test_missing_license_file_fails(tmp_path: Path) -> None:
    files = _default_files()
    del files[LICENSE_FILE]

    report = check(_write_repo(tmp_path, [_entry()], files=files))

    assert not report.ok
    assert "license-file-missing" in _rules(report)


def test_missing_registered_source_file_fails(tmp_path: Path) -> None:
    files = _default_files()
    del files[VENDORED_FILE]

    report = check(_write_repo(tmp_path, [_entry()], files=files))

    assert not report.ok
    assert "file-missing" in _rules(report)


# --- 3. attribution header -------------------------------------------------


def test_registered_file_without_spdx_header_fails(tmp_path: Path) -> None:
    files = _default_files()
    files[VENDORED_FILE] = "# Copyright (c) 2026 Example Authors\nVALUE = 1\n"

    report = check(_write_repo(tmp_path, [_entry()], files=files))

    assert not report.ok
    assert "missing-attribution-header" in _rules(report)
    violation = next(
        item for item in report.violations if item.rule == "missing-attribution-header"
    )
    assert "SPDX-License-Identifier:" in violation.message


def test_registered_file_without_copyright_fails(tmp_path: Path) -> None:
    files = _default_files()
    files[VENDORED_FILE] = "# SPDX-License-Identifier: MIT\nVALUE = 1\n"

    report = check(_write_repo(tmp_path, [_entry()], files=files))

    assert not report.ok
    violation = next(
        item for item in report.violations if item.rule == "missing-attribution-header"
    )
    assert "Copyright" in violation.message


def test_header_outside_first_15_lines_fails(tmp_path: Path) -> None:
    padding = "".join(f"# padding line {index}\n" for index in range(HEADER_LINES))
    files = _default_files()
    files[VENDORED_FILE] = padding + GOOD_HEADER

    report = check(_write_repo(tmp_path, [_entry()], files=files))

    assert not report.ok
    assert "missing-attribution-header" in _rules(report)


# --- 4. reverse scan -------------------------------------------------------


def test_unregistered_spdx_header_fails(tmp_path: Path) -> None:
    files = {
        "backend/app/modules/attempts/service.py": (
            "# SPDX-License-Identifier: MIT\n# Copyright (c) 2026 Somebody\nVALUE = 1\n"
        )
    }

    report = check(_write_repo(tmp_path, [], files=files))

    assert not report.ok
    violation = next(
        item for item in report.violations if item.rule == "unregistered-vendored-file"
    )
    assert violation.path == "backend/app/modules/attempts/service.py"
    assert violation.line == 1
    assert "vendored.json" in violation.message


def test_registered_file_is_not_reported_by_reverse_scan(tmp_path: Path) -> None:
    report = check(_write_repo(tmp_path, [_entry()], files=_default_files()))

    assert "unregistered-vendored-file" not in _rules(report)


def test_denied_repo_name_in_code_fails(tmp_path: Path) -> None:
    files = {
        "backend/app/modules/attempts/service.py": (
            '"""Ported from omnijk/dsh-learn-expert."""\n\nVALUE = 1\n'
        ),
        "frontend/src/lib/legacy.ts": "// copied out of princ3kr/Notebook-LM-Mini\nexport const x = 1;\n",
    }

    report = check(_write_repo(tmp_path, [], files=files))

    assert not report.ok
    denied = [item for item in report.violations if item.rule == "denied-repo-reference"]
    assert {item.path for item in denied} == {
        "backend/app/modules/attempts/service.py",
        "frontend/src/lib/legacy.ts",
    }
    assert denied[0].line == 1


def test_all_four_denied_repos_are_detected(tmp_path: Path) -> None:
    files = {
        f"backend/app/modules/m{index}.py": f"# source: {repo}\n"
        for index, repo in enumerate(DENIED_REPOS)
    }

    report = check(_write_repo(tmp_path, [], files=files))

    hits = [item for item in report.violations if item.rule == "denied-repo-reference"]
    assert len(hits) == 4
    assert {Path(item.path).stem for item in hits} == {"m0", "m1", "m2", "m3"}


def test_docs_are_out_of_scope(tmp_path: Path) -> None:
    files = {
        "docs/research/code-reuse-license.md": "排除 omnijk/dsh-learn-expert\n",
        "backend/app/modules/attempts/service.py": "VALUE = 1\n",
    }

    report = check(_write_repo(tmp_path, [], files=files))

    assert report.ok, [violation.message for violation in report.violations]
    assert report.scanned_files == 1


def test_excluded_directories_are_not_scanned(tmp_path: Path) -> None:
    header = "# SPDX-License-Identifier: MIT\n# Copyright (c) 2026 Somebody\n"
    files = {
        "backend/app/node_modules/pkg/index.js": header,
        "frontend/src/dist/bundle.js": header,
        "frontend/src/build/out.ts": header,
        "backend/app/__pycache__/cached.py": header,
        "backend/app/modules/attempts/ok.py": "VALUE = 1\n",
    }

    report = check(_write_repo(tmp_path, [], files=files))

    assert report.ok, [violation.message for violation in report.violations]
    assert report.scanned_files == 1


# --- 5. machine-readable output -------------------------------------------


def test_json_output_structure(tmp_path: Path, capsys) -> None:
    root = _write_repo(tmp_path, [_entry()], files=_default_files())

    assert main(["--json", "--repo-root", str(root)]) == 0
    payload = json.loads(capsys.readouterr().out)

    assert payload["ok"] is True
    assert payload["vendored_entries"] == 1
    assert payload["vendored_files"] == 1
    assert payload["scanned_files"] == 1
    assert payload["violations"] == []
    assert payload["vendored"] == "docs/licenses/vendored.json"


def test_json_output_reports_violations_and_exit_code(tmp_path: Path, capsys) -> None:
    files = {
        "backend/app/modules/attempts/service.py": (
            "# SPDX-License-Identifier: MIT\n# Copyright (c) 2026 Somebody\n"
        )
    }
    root = _write_repo(tmp_path, [], files=files)

    assert main(["--json", "--repo-root", str(root)]) == 1
    payload = json.loads(capsys.readouterr().out)

    assert payload["ok"] is False
    assert payload["violations"][0]["rule"] == "unregistered-vendored-file"
    assert payload["violations"][0]["line"] == 1


def test_missing_registry_is_a_gate_error(tmp_path: Path, capsys) -> None:
    root = tmp_path / "empty-repo"
    root.mkdir()

    assert main(["--json", "--repo-root", str(root)]) == 1
    payload = json.loads(capsys.readouterr().out)

    assert payload["ok"] is False
    assert "error" in payload


# --- 6. the real repository ------------------------------------------------


def test_real_repository_passes() -> None:
    report = check(REPO_ROOT)

    assert report.ok, [violation.message for violation in report.violations]
    assert report.entries == ()
    assert report.scanned_files >= 300


def test_real_denied_policy_matches_the_audit() -> None:
    data = json.loads(DENIED_JSON.read_text(encoding="utf-8"))

    repos = [item["repo"] for item in data["denied_repos"]]
    assert repos == list(DENIED_REPOS)
    assert all("无 LICENSE 文件" in item["reason"] for item in data["denied_repos"])
    assert set(data["denied_license_types"]) == {
        "AGPL-3.0",
        "AGPL-3.0-only",
        "AGPL-3.0-or-later",
        "SSPL-1.0",
        "BUSL-1.1",
        "CC-BY-NC-4.0",
        "CC-BY-NC-SA-4.0",
    }
    assert any("第 13 条" in note or "第13条" in note for note in data["notes"])


def test_real_vendored_registry_is_empty() -> None:
    data = json.loads(
        (REPO_ROOT / "docs" / "licenses" / "vendored.json").read_text(encoding="utf-8")
    )

    assert data["vendored"] == []
    assert "空数组" in data["$schema_note"]
