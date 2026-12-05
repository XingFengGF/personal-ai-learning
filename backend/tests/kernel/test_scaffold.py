"""The template scaffolder must produce a self-consistent module folder."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from scripts.new_module import scaffold

BACKEND_ROOT = Path(__file__).resolve().parents[2]


def _temp_backend_with_template(tmp_path: Path) -> Path:
    backend = tmp_path / "backend"
    target = backend / "app" / "modules" / "_template"
    target.parent.mkdir(parents=True)
    shutil.copytree(BACKEND_ROOT / "app" / "modules" / "_template", target)
    return backend


def test_scaffold_replaces_placeholder_and_keeps_template_private(tmp_path: Path) -> None:
    backend = _temp_backend_with_template(tmp_path)
    created = scaffold("demo_module", backend_root=backend)

    assert created == backend / "app" / "modules" / "demo_module"
    module_text = (created / "module.py").read_text(encoding="utf-8")
    api_text = (created / "api.py").read_text(encoding="utf-8")
    readme_text = (created / "README.md").read_text(encoding="utf-8")
    assert 'name = "demo_module"' in module_text
    assert "app.modules.demo_module.api" in module_text
    assert "__MODULE_NAME__" not in module_text
    assert "__MODULE_NAME__" not in api_text
    assert "__MODULE_NAME__" not in readme_text
    assert "/api/v1/demo_module" in readme_text


def test_scaffold_rejects_bad_or_existing_names(tmp_path: Path) -> None:
    backend = _temp_backend_with_template(tmp_path)
    with pytest.raises(ValueError):
        scaffold("Bad-Name", backend_root=backend)
    with pytest.raises(ValueError):
        scaffold("_private", backend_root=backend)

    scaffold("demo_module", backend_root=backend)
    with pytest.raises(FileExistsError):
        scaffold("demo_module", backend_root=backend)