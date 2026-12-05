"""Module auto-discovery, validation, stable topological ordering and mounting."""

from __future__ import annotations

import heapq
import importlib
import logging
import pkgutil
import re
import sys
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from types import ModuleType
from typing import Any

from fastapi import APIRouter, FastAPI

from app.kernel.context import ModuleContext
from app.kernel.errors import ModuleLoadError
from app.kernel.module import ModuleSpec

logger = logging.getLogger(__name__)

MODULE_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")


@dataclass
class _Record:
    name: str
    spec: ModuleSpec | None = None
    loaded: bool = False
    started: bool = False
    error: str | None = None
    prefix: str | None = None


def _deps(spec: ModuleSpec) -> tuple[str, ...]:
    depends_on = getattr(spec, "depends_on", ())
    if isinstance(depends_on, str) or not isinstance(
        depends_on, (tuple, list, frozenset, set)
    ):
        raise ModuleLoadError(
            "depends_on 必须是 tuple[str, ...]",
            module=getattr(spec, "name", "?"),
        )
    deps = tuple(depends_on)
    if any(not isinstance(dep, str) or not dep for dep in deps):
        raise ModuleLoadError(
            "depends_on 只能包含非空字符串",
            module=getattr(spec, "name", "?"),
        )
    return deps


def resolve_order(specs: Sequence[ModuleSpec]) -> list[ModuleSpec]:
    """Validate module specs and return a stable dependency-first order.

    This pure function is deliberately importable/testable without importing the
    application. Name mismatch, duplicate names, self dependency, missing
    dependency and cycles all raise :class:`ModuleLoadError` naming the offender.
    """

    items = list(specs)
    by_name: dict[str, ModuleSpec] = {}
    index_by_name: dict[str, int] = {}
    for index, spec in enumerate(items):
        name = getattr(spec, "name", None)
        if not isinstance(name, str) or not MODULE_NAME_RE.match(name):
            raise ModuleLoadError(
                f"非法模块名 {name!r}，必须匹配 {MODULE_NAME_RE.pattern}",
                module=str(name) if name else "?",
            )
        if name in by_name:
            raise ModuleLoadError(f"模块名重复：{name}", module=name)
        by_name[name] = spec
        index_by_name[name] = index

    indegree: dict[str, int] = {name: 0 for name in by_name}
    dependents: dict[str, list[str]] = {name: [] for name in by_name}
    for name, spec in by_name.items():
        deps = _deps(spec)
        if name in deps:
            raise ModuleLoadError(f"模块不能依赖自身：{name}", module=name)
        missing = [dep for dep in deps if dep not in by_name]
        if missing:
            raise ModuleLoadError(
                f"依赖模块不存在：{', '.join(missing)}",
                module=name,
                details={"missing": missing},
            )
        for dep in dict.fromkeys(deps):
            indegree[name] += 1
            dependents[dep].append(name)

    ready: list[tuple[int, str]] = [
        (index_by_name[name], name) for name, degree in indegree.items() if degree == 0
    ]
    heapq.heapify(ready)
    ordered: list[ModuleSpec] = []
    while ready:
        _, name = heapq.heappop(ready)
        ordered.append(by_name[name])
        for dependent in dependents[name]:
            indegree[dependent] -= 1
            if indegree[dependent] == 0:
                heapq.heappush(ready, (index_by_name[dependent], dependent))

    if len(ordered) != len(items):
        remaining = {name for name, degree in indegree.items() if degree > 0}
        cycle = _find_cycle(by_name, remaining)
        raise ModuleLoadError(
            f"检测到模块依赖环：{' -> '.join(cycle)}",
            module=cycle[0] if cycle else next(iter(remaining)),
            details={"cycle": cycle},
        )
    return ordered


def _find_cycle(
    by_name: dict[str, ModuleSpec],
    remaining: set[str],
) -> list[str]:
    state: dict[str, int] = {}
    stack: list[str] = []

    def visit(name: str) -> list[str] | None:
        state[name] = 1
        stack.append(name)
        for dep in _deps(by_name[name]):
            if dep not in remaining:
                continue
            dep_state = state.get(dep, 0)
            if dep_state == 1:
                start = stack.index(dep)
                return [*stack[start:], dep]
            if dep_state == 0:
                found = visit(dep)
                if found:
                    return found
        stack.pop()
        state[name] = 2
        return None

    for name in sorted(remaining):
        if state.get(name, 0) == 0:
            found = visit(name)
            if found:
                return found
    return sorted(remaining)


class ModuleRegistry:
    """Loads ``app.modules.<name>.module`` and owns the module lifecycle."""

    def __init__(
        self,
        specs: Iterable[ModuleSpec] | None = None,
        *,
        package: str = "app.modules",
        strict: bool = True,
        mount_prefix: str = "/api/v1",
    ) -> None:
        self.package = package
        self.strict = strict
        self.mount_prefix = mount_prefix
        self._loaded_records: list[_Record] = []
        self._failed_records: list[_Record] = []
        self._ordered_records: list[_Record] = []
        self._ctx: ModuleContext | None = None
        self._startup_error: str | None = None
        if specs is None:
            self._discover()
        else:
            for spec in specs:
                self._validate_spec(spec, getattr(spec, "name", "?"))
                self._loaded_records.append(
                    _Record(name=spec.name, spec=spec, loaded=True)
                )
        self._resolve()

    @property
    def modules(self) -> tuple[ModuleSpec, ...]:
        """Loaded modules in stable dependency-first order."""

        return tuple(
            record.spec for record in self._ordered_records if record.spec is not None
        )

    @property
    def load_errors(self) -> list[str]:
        return [record.error for record in self._failed_records if record.error]

    @property
    def startup_error(self) -> str | None:
        return self._startup_error

    def __iter__(self) -> Iterator[ModuleSpec]:
        return iter(self.modules)

    def __len__(self) -> int:
        return len(self.modules)

    def __contains__(self, name: object) -> bool:
        return any(spec.name == name for spec in self.modules)

    def get(self, name: str) -> ModuleSpec:
        """Return a loaded module by name; raise ``KeyError`` if absent."""

        for spec in self.modules:
            if spec.name == name:
                return spec
        raise KeyError(f"模块未加载: {name}")

    @staticmethod
    def resolve_order(specs: Sequence[ModuleSpec]) -> list[ModuleSpec]:
        """Expose the pure ordering helper as a registry method as well."""

        return resolve_order(specs)

    def mount(self, app: FastAPI, prefix: str | None = None) -> None:
        """Mount every module router under ``<prefix>/<module.name>``."""

        if prefix is not None:
            self.mount_prefix = prefix
        normalized = self.mount_prefix.rstrip("/")
        for record in self._ordered_records:
            spec = record.spec
            if spec is None:
                continue
            route_prefix = f"{normalized}/{spec.name}" if normalized else f"/{spec.name}"
            record.prefix = route_prefix
            if spec.router is not None:
                app.include_router(spec.router, prefix=route_prefix, tags=[spec.name])

    async def startup(self, ctx: ModuleContext) -> None:
        """Start modules in dependency order; roll back already-started modules."""

        self._ctx = ctx
        self._startup_error = None
        for record in self._ordered_records:
            spec = record.spec
            if spec is None:
                continue
            try:
                await spec.startup(ctx.with_module(spec.name))
                record.started = True
                await ctx.events.publish(
                    "module.started",
                    {"name": spec.name, "version": spec.version},
                )
            except Exception as exc:  # noqa: BLE001 - converted to ModuleLoadError
                record.error = str(exc)
                self._startup_error = str(exc)
                logger.exception("模块启动失败: %s", spec.name)
                await self._shutdown_started()
                raise ModuleLoadError(
                    f"startup 失败：{exc}",
                    module=spec.name,
                ) from exc

    async def shutdown(self) -> None:
        """Shut down all started modules in reverse dependency order."""

        await self._shutdown_started()
        self._ctx = None

    async def _shutdown_started(self) -> None:
        for record in reversed(self._ordered_records):
            if not record.started or record.spec is None:
                continue
            try:
                await record.spec.shutdown()
                await self._publish_stopped(record.spec)
            except Exception:  # noqa: BLE001 - shutdown must not block the rest
                logger.exception("模块关闭失败: %s", record.spec.name)
            finally:
                record.started = False

    async def _publish_stopped(self, spec: ModuleSpec) -> None:
        if self._ctx is None:
            return
        await self._ctx.events.publish(
            "module.stopped",
            {"name": spec.name, "version": spec.version},
        )

    def summary(self) -> list[dict[str, Any]]:
        """Return ``_meta/modules`` rows in dependency order, failures last."""

        rows: list[dict[str, Any]] = []
        for record in [*self._ordered_records, *self._failed_records]:
            spec = record.spec
            prefix = record.prefix
            if prefix is None and record.loaded:
                normalized = self.mount_prefix.rstrip("/")
                prefix = (
                    f"{normalized}/{record.name}" if normalized else f"/{record.name}"
                )
            rows.append(
                {
                    "name": record.name,
                    "version": getattr(spec, "version", None) if spec else None,
                    "depends_on": list(getattr(spec, "depends_on", ()))
                    if spec
                    else [],
                    "prefix": prefix,
                    "loaded": record.loaded and spec is not None,
                    "started": record.started,
                    "error": record.error,
                }
            )
        return rows

    def _discover(self) -> None:
        try:
            package_module: ModuleType = importlib.import_module(self.package)
        except Exception as exc:  # noqa: BLE001
            raise ModuleLoadError(
                f"无法导入模块包 {self.package}: {exc}",
                module=self.package,
            ) from exc
        paths = getattr(package_module, "__path__", None)
        if paths is None:
            raise ModuleLoadError(f"{self.package} 不是 package", module=self.package)

        infos = sorted(
            pkgutil.iter_modules(paths, prefix=f"{self.package}."),
            key=lambda info: info.name,
        )
        for info in infos:
            directory_name = info.name.rsplit(".", 1)[-1]
            if directory_name.startswith("_"):
                # ``_template`` and other private helper packages are scaffold
                # only; they never participate in auto-discovery.
                continue
            try:
                spec = self._import_and_validate(directory_name)
            except ModuleLoadError as exc:
                logger.error("模块加载失败: %s", exc)
                record = _Record(
                    name=directory_name,
                    spec=None,
                    loaded=False,
                    error=exc.message,
                )
                self._failed_records.append(record)
                if self.strict:
                    raise
            else:
                self._loaded_records.append(
                    _Record(name=directory_name, spec=spec, loaded=True)
                )

    def _import_and_validate(self, directory_name: str) -> ModuleSpec:
        module_path = f"{self.package}.{directory_name}.module"
        try:
            module = importlib.import_module(module_path)
        except Exception as exc:  # noqa: BLE001
            sys.modules.pop(module_path, None)
            raise ModuleLoadError(
                f"导入 {module_path} 失败：{exc}",
                module=directory_name,
            ) from exc

        spec = getattr(module, "module", None)
        if spec is None:
            factory = getattr(module, "get_module", None)
            if callable(factory):
                try:
                    spec = factory()
                except Exception as exc:  # noqa: BLE001
                    raise ModuleLoadError(
                        f"get_module() 调用失败：{exc}",
                        module=directory_name,
                    ) from exc
        if spec is None:
            raise ModuleLoadError(
                "module.py 必须导出名为 module 的对象（或 get_module() 工厂）",
                module=directory_name,
            )
        self._validate_spec(spec, directory_name)
        return spec

    @staticmethod
    def _validate_spec(spec: ModuleSpec, directory_name: str) -> None:
        name = getattr(spec, "name", None)
        if not isinstance(name, str) or not name:
            raise ModuleLoadError("缺少 name", module=directory_name)
        if name != directory_name:
            raise ModuleLoadError(
                f"name={name!r} 与目录名 {directory_name!r} 不一致",
                module=directory_name,
            )
        if not MODULE_NAME_RE.match(name):
            raise ModuleLoadError(
                f"非法模块名 {name!r}，必须匹配 {MODULE_NAME_RE.pattern}",
                module=name,
            )
        version = getattr(spec, "version", None)
        if not isinstance(version, str) or not version:
            raise ModuleLoadError("version 必须是非空字符串", module=name)
        _deps(spec)
        router = getattr(spec, "router", None)
        if router is not None and not isinstance(router, APIRouter):
            raise ModuleLoadError(
                "router 必须是 APIRouter 或 None", module=name
            )
        if not callable(getattr(spec, "startup", None)):
            raise ModuleLoadError("缺少可调用的 async startup()", module=name)
        if not callable(getattr(spec, "shutdown", None)):
            raise ModuleLoadError("缺少可调用的 async shutdown()", module=name)

    def _resolve(self) -> None:
        records_by_name = {record.name: record for record in self._loaded_records}
        ordered_specs = resolve_order([record.spec for record in self._loaded_records if record.spec])
        self._ordered_records = [records_by_name[spec.name] for spec in ordered_specs]