"""Registry discovery, stable ordering, failure modes and lifecycle."""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from fastapi import APIRouter

from app.kernel.config.registry import ConfigRegistry
from app.kernel.config.settings import Settings
from app.kernel.context import ModuleContext, ServiceRegistry
from app.kernel.db.database import Database
from app.kernel.errors import ModuleLoadError
from app.kernel.events import EventBus
from app.kernel.registry import ModuleRegistry, resolve_order


@dataclass
class DummyModule:
    name: str
    version: str = "1.0.0"
    depends_on: tuple[str, ...] = ()
    router: APIRouter | None = None
    started: bool = False
    log: list[str] = field(default_factory=list)

    async def startup(self, ctx: ModuleContext) -> None:
        self.started = True
        self.log.append(f"start:{self.name}")

    async def shutdown(self) -> None:
        self.started = False
        self.log.append(f"stop:{self.name}")


def test_discovery_loads_example_and_skips_private_template() -> None:
    registry = ModuleRegistry()
    modules = list(registry.modules)
    names = [module.name for module in modules]
    # 模块数量随业务模块接入持续增长，这里只断言发现规则与拓扑语义，不硬编码
    # “全仓库只有 example”，也不假设字母序（注册器返回的是依赖优先的拓扑序）。
    assert "example" in names
    assert "_template" not in names
    assert len(names) == len(set(names))
    index = {name: position for position, name in enumerate(names)}
    for module in modules:
        for dependency in getattr(module, "depends_on", ()):
            assert dependency in index, f"{module.name} 依赖的 {dependency} 未加载"
            assert index[dependency] < index[module.name], (
                f"拓扑序错误：依赖 {dependency}({index[dependency]}) 必须排在 "
                f"{module.name}({index[module.name]}) 之前"
            )
    assert registry.get("example").version == "0.1.0"


def test_resolve_order_is_dependency_first_and_stable() -> None:
    specs = [
        DummyModule("c", depends_on=("a",)),
        DummyModule("a"),
        DummyModule("b", depends_on=("a",)),
    ]
    ordered = resolve_order(specs)
    assert [item.name for item in ordered] == ["a", "c", "b"]
    assert ModuleRegistry.resolve_order(specs) == ordered


def test_missing_dependency_names_the_module() -> None:
    with pytest.raises(ModuleLoadError) as exc_info:
        resolve_order([DummyModule("b", depends_on=("missing",))])
    message = str(exc_info.value)
    assert "module=b" in message
    assert "missing" in message


def test_self_dependency_is_rejected() -> None:
    with pytest.raises(ModuleLoadError) as exc_info:
        resolve_order([DummyModule("a", depends_on=("a",))])
    assert "module=a" in str(exc_info.value)


def test_cycle_is_rejected_with_chain() -> None:
    with pytest.raises(ModuleLoadError) as exc_info:
        resolve_order(
            [
                DummyModule("a", depends_on=("b",)),
                DummyModule("b", depends_on=("c",)),
                DummyModule("c", depends_on=("a",)),
            ]
        )
    message = str(exc_info.value)
    assert "依赖环" in message
    assert "a -> b -> c -> a" in message


def test_duplicate_module_names_are_rejected() -> None:
    with pytest.raises(ModuleLoadError):
        resolve_order([DummyModule("a"), DummyModule("a")])


def test_discovery_enforces_directory_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    package = tmp_path / "fakemods"
    bad = package / "wrong"
    bad.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (bad / "__init__.py").write_text("", encoding="utf-8")
    (bad / "module.py").write_text(
        "\n".join(
            [
                "class Wrong:",
                "    name = 'not_the_directory'",
                "    version = '1.0.0'",
                "    depends_on = ()",
                "    router = None",
                "    async def startup(self, ctx): return None",
                "    async def shutdown(self): return None",
                "module = Wrong()",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    try:
        with pytest.raises(ModuleLoadError) as exc_info:
            ModuleRegistry(package="fakemods")
        assert "not_the_directory" in str(exc_info.value)
        assert "wrong" in str(exc_info.value)
    finally:
        for name in list(sys.modules):
            if name.startswith("fakemods"):
                sys.modules.pop(name, None)


async def _context(tmp_path: Path) -> tuple[ModuleContext, Database]:
    database = Database(f"sqlite+aiosqlite:///{tmp_path / 'ctx.db'}")
    ctx = ModuleContext(
        settings=Settings(env="test"),
        db=database,
        config=ConfigRegistry(),
        events=EventBus(),
        services=ServiceRegistry(),
        module_name="kernel",
    )
    return ctx, database


async def test_startup_and_shutdown_use_forward_and_reverse_order(tmp_path: Path) -> None:
    order: list[str] = []

    @dataclass
    class OrderedModule:
        name: str
        depends_on: tuple[str, ...] = ()
        version: str = "1.0.0"
        router: APIRouter | None = None

        async def startup(self, ctx: ModuleContext) -> None:
            order.append(self.name)

        async def shutdown(self) -> None:
            order.append(f"-{self.name}")

    registry = ModuleRegistry(
        [
            OrderedModule("api", depends_on=("db",)),
            OrderedModule("db"),
            OrderedModule("cache", depends_on=("db",)),
        ]
    )
    ctx, database = await _context(tmp_path)
    try:
        await registry.startup(ctx)
        assert order == ["db", "api", "cache"]
        assert all(module["started"] for module in registry.summary())
        await registry.shutdown()
        assert order == ["db", "api", "cache", "-cache", "-api", "-db"]
        assert not any(module["started"] for module in registry.summary())
    finally:
        await database.dispose()


async def test_service_registry_and_context_module_name(tmp_path: Path) -> None:
    ctx, database = await _context(tmp_path)
    try:
        class Contract:
            pass

        class Impl(Contract):
            pass

        ctx.register_service(Contract, Impl())
        scoped = ctx.with_module("consumer")
        assert isinstance(scoped.get_service(Contract), Impl)
        assert ctx.services.owner(Contract) == "kernel"

        class Missing:
            pass

        with pytest.raises(Exception) as exc_info:
            scoped.get_service(Missing)
        assert "consumer" in str(exc_info.value)
    finally:
        await database.dispose()


def test_summary_contains_required_meta_fields() -> None:
    registry = ModuleRegistry()
    row = next(item for item in registry.summary() if item["name"] == "example")
    assert set(row) == {
        "name",
        "version",
        "depends_on",
        "prefix",
        "loaded",
        "started",
        "error",
    }
    assert row["loaded"] is True
    assert row["prefix"] == "/api/v1/example"


def test_modules_are_ordered_tuple() -> None:
    registry = ModuleRegistry()
    assert isinstance(registry.modules, tuple)
    assert tuple(module.name for module in registry) == tuple(
        module.name for module in registry.modules
    )