"""ASGI factory smoke test matching the acceptance command."""

from __future__ import annotations

from app.main import create_app


def test_create_app_exposes_registry_summary() -> None:
    application = create_app()
    names = [module["name"] for module in application.state.registry.summary()]
    assert "example" in names
    assert "_template" not in names
    assert application.state.registry.get("example").version == "0.1.0"