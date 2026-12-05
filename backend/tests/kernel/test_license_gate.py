"""License gate: real repo passes, unregistered/GPL/UNKNOWN fail, aliases, JSON.

The fixture builds a throw-away repository (manifests + inventory + allowlist)
so every rule is exercised without touching the real dependency set.
"""

from __future__ import annotations

import json
from pathlib import Path

from scripts.license_check import (
    check,
    load_inventory,
    main,
    normalize_license,
    render_inventory_markdown,
)

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent

BACKEND_DEPENDENCIES = (
    "fastapi>=0.115,<1.0",
    "sqlalchemy[asyncio]>=2.0.30,<2.1",
)
DEV_DEPENDENCIES = ("pytest>=8.2,<9.0",)
FRONTEND_DEPENDENCIES = {"react": "^18.3.1"}
FRONTEND_DEV_DEPENDENCIES = {"vite": "^6.0.7"}
REGISTERED_NAMES = {"fastapi", "sqlalchemy", "pytest", "react", "vite"}


def _entry(name: str, license: str = "MIT", **overrides: object) -> dict[str, object]:
    entry: dict[str, object] = {
        "name": name,
        "version": "1.0.0",
        "license": license,
        "source": "backend/pyproject.toml",
        "scope": "backend",
        "status": "已登记",
        "archive": "TODO",
    }
    entry.update(overrides)
    return entry


def _registered_packages() -> list[dict[str, object]]:
    return [
        _entry("fastapi"),
        _entry("sqlalchemy"),
        _entry("pytest"),
        _entry("react", source="frontend/package.json", scope="frontend"),
        _entry("vite", source="frontend/package.json", scope="frontend"),
    ]


def _write_repo(
    tmp_path: Path,
    packages: list[dict[str, object]],
    *,
    optional_requirements: dict[str, str] | None = None,
) -> Path:
    root = tmp_path / "repo"
    (root / "backend").mkdir(parents=True)
    (root / "frontend").mkdir(parents=True)
    (root / "docs" / "licenses").mkdir(parents=True)

    pyproject_lines = [
        "[project]",
        'name = "license-gate-fixture"',
        'version = "0.1.0"',
        "dependencies = [",
        *[f'    "{item}",' for item in BACKEND_DEPENDENCIES],
        "]",
        "",
        "[dependency-groups]",
        "dev = [",
        *[f'    "{item}",' for item in DEV_DEPENDENCIES],
        "]",
        "",
    ]
    (root / "backend" / "pyproject.toml").write_text(
        "\n".join(pyproject_lines), encoding="utf-8"
    )
    (root / "frontend" / "package.json").write_text(
        json.dumps(
            {
                "name": "license-gate-fixture",
                "private": True,
                "dependencies": FRONTEND_DEPENDENCIES,
                "devDependencies": FRONTEND_DEV_DEPENDENCIES,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    for filename, text in (optional_requirements or {}).items():
        (root / "backend" / filename).write_text(text, encoding="utf-8")

    (root / "docs" / "licenses" / "inventory.json").write_text(
        json.dumps({"packages": packages}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (root / "docs" / "licenses" / "allowlist.json").write_text(
        (REPO_ROOT / "docs" / "licenses" / "allowlist.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    return root


# --- 1. the real repository is green ---------------------------------------


def test_current_repository_passes() -> None:
    report = check(REPO_ROOT)

    assert report.ok, [violation.message for violation in report.violations]
    assert len(report.dependencies) >= 22
    assert {dependency.requirement.source for dependency in report.dependencies} == {
        "backend/pyproject.toml",
        "frontend/package.json",
    }
    assert report.inventory_path == "docs/licenses/inventory.json"


def test_registered_dependencies_pass(tmp_path: Path) -> None:
    report = check(_write_repo(tmp_path, _registered_packages()))

    assert report.ok
    assert len(report.dependencies) == 5
    assert {dependency.requirement.canonical for dependency in report.dependencies} == (
        REGISTERED_NAMES
    )


# --- 2. unregistered / denied / unknown fail -------------------------------


def test_unregistered_dependency_fails(tmp_path: Path) -> None:
    packages = [item for item in _registered_packages() if item["name"] != "fastapi"]

    report = check(_write_repo(tmp_path, packages))

    assert not report.ok
    violation = next(item for item in report.violations if item.name == "fastapi")
    assert violation.rule == "unregistered"
    assert violation.license == "UNREGISTERED"
    assert "inventory" in violation.message


def test_gpl_dependency_fails(tmp_path: Path) -> None:
    packages = _registered_packages()
    packages[0]["license"] = "GPL-3.0"

    report = check(_write_repo(tmp_path, packages))

    assert not report.ok
    violation = report.violations[0]
    assert violation.name == "fastapi"
    assert violation.rule == "denied-license"
    assert "GPL" in violation.message


def test_agpl_dependency_fails(tmp_path: Path) -> None:
    packages = _registered_packages()
    packages[0]["license"] = "AGPL-3.0"

    report = check(_write_repo(tmp_path, packages))

    assert not report.ok
    assert report.violations[0].rule == "denied-license"


def test_unknown_license_fails(tmp_path: Path) -> None:
    packages = _registered_packages()
    packages[0]["license"] = "UNKNOWN"

    report = check(_write_repo(tmp_path, packages))

    assert not report.ok
    assert report.violations[0].rule == "unknown-license"


# --- 3. allowlist normalization -------------------------------------------


def test_license_aliases_and_case_are_normalized(tmp_path: Path) -> None:
    assert normalize_license("mit") == "MIT"
    assert normalize_license("MIT License") == "MIT"
    assert normalize_license("Apache License, Version 2.0") == "Apache-2.0"
    assert normalize_license("BSD 3-Clause") == "BSD-3-Clause"
    assert normalize_license("PSF-2.0") == "PSF"
    assert normalize_license("GNU General Public License v3.0") == "GPL-3.0"
    assert normalize_license(None) == "UNKNOWN"

    packages = _registered_packages()
    aliases = ["mit", "APACHE-2.0", "BSD 3-Clause", "ISC", "MIT-0"]
    for entry, alias in zip(packages, aliases):
        entry["license"] = alias

    report = check(_write_repo(tmp_path, packages))

    assert report.ok, [violation.message for violation in report.violations]


# --- 4. machine-readable output -------------------------------------------


def test_json_output_structure(tmp_path: Path, capsys) -> None:
    root = _write_repo(tmp_path, _registered_packages())

    assert main(["--json", "--repo-root", str(root)]) == 0
    payload = json.loads(capsys.readouterr().out)

    assert payload["ok"] is True
    assert payload["checked"] == 5
    assert payload["inventory"] == "docs/licenses/inventory.json"
    assert payload["allowlist"] == [
        "Apache-2.0",
        "BSD-2-Clause",
        "BSD-3-Clause",
        "ISC",
        "MIT",
        "MIT-0",
        "PSF",
    ]
    assert payload["denied"] == ["AGPL-3.0", "GPL-2.0", "GPL-3.0", "LGPL-3.0"]
    assert payload["violations"] == []
    assert {item["name"] for item in payload["dependencies"]} == REGISTERED_NAMES
    assert {item["status"] for item in payload["dependencies"]} == {"ok"}


def test_json_output_lists_violation_fields(tmp_path: Path, capsys) -> None:
    packages = [item for item in _registered_packages() if item["name"] != "vite"]
    packages[0]["license"] = "UNKNOWN"

    root = _write_repo(tmp_path, packages)

    assert main(["--json", "--repo-root", str(root)]) == 1
    payload = json.loads(capsys.readouterr().out)

    assert payload["ok"] is False
    assert {violation["rule"] for violation in payload["violations"]} == {
        "unregistered",
        "unknown-license",
    }
    for violation in payload["violations"]:
        assert set(violation) == {
            "name",
            "specifier",
            "source",
            "license",
            "rule",
            "message",
        }


# --- 5. inventory.md stays in sync and is a valid fallback -----------------


def test_inventory_markdown_matches_json() -> None:
    inventory = load_inventory(REPO_ROOT / "docs" / "licenses" / "inventory.json")
    rendered = render_inventory_markdown(inventory)
    checked_in = (REPO_ROOT / "docs" / "licenses" / "inventory.md").read_text(encoding="utf-8")

    assert checked_in == rendered, "inventory.md 过期：跑 --render-md 重新生成"


def test_markdown_inventory_is_accepted_as_fallback(tmp_path: Path) -> None:
    root = _write_repo(tmp_path, _registered_packages())
    json_path = root / "docs" / "licenses" / "inventory.json"
    md_path = root / "docs" / "licenses" / "inventory.md"
    md_path.write_text(
        render_inventory_markdown(load_inventory(json_path)), encoding="utf-8", newline="\n"
    )
    json_path.unlink()

    report = check(root)

    assert report.ok, [violation.message for violation in report.violations]
    assert report.inventory_path == "docs/licenses/inventory.md"


# --- 6. optional offline requirements --------------------------------------


def test_optional_requirements_are_gated_only_when_requested(tmp_path: Path) -> None:
    packages = [
        *_registered_packages(),
        _entry(
            "pybkt",
            license="UNKNOWN",
            source="backend/requirements-eval.txt",
            scope="optional",
        ),
    ]
    root = _write_repo(
        tmp_path,
        packages,
        optional_requirements={"requirements-eval.txt": "pybkt>=1.5,<2\n"},
    )

    default_report = check(root)
    assert default_report.ok
    assert len(default_report.dependencies) == 5

    optional_report = check(root, include_optional=True)
    assert not optional_report.ok
    assert optional_report.violations[0].name == "pybkt"
    assert optional_report.violations[0].rule == "unknown-license"


def test_render_md_cli_writes_inventory(tmp_path: Path) -> None:
    root = _write_repo(tmp_path, _registered_packages())

    assert main(["--render-md", "--repo-root", str(root)]) == 0

    md_path = root / "docs" / "licenses" / "inventory.md"
    assert md_path.is_file()
    assert "fastapi" in md_path.read_text(encoding="utf-8")