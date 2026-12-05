"""Per-module kernel context and the cross-module service registry."""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from typing import TypeVar, cast

from app.kernel.config.registry import ConfigRegistry
from app.kernel.config.settings import Settings
from app.kernel.contracts.config import ConfigRegistryProtocol
from app.kernel.db.database import Database
from app.kernel.errors import ServiceAlreadyRegistered, ServiceNotFound
from app.kernel.events import EventBus

logger = logging.getLogger(__name__)

T = TypeVar("T")


class ServiceRegistry:
    """A process-local map from contract type to implementation singleton."""

    def __init__(self) -> None:
        self._services: dict[type[object], tuple[object, str | None]] = {}

    def register(
        self,
        proto: type[T],
        impl: T,
        *,
        owner: str | None = None,
    ) -> None:
        if proto in self._services:
            existing_owner = self._services[proto][1]
            raise ServiceAlreadyRegistered(
                message=f"服务契约 {proto!r} 已被模块 {existing_owner or '?'} 注册",
                details={"protocol": getattr(proto, "__qualname__", repr(proto))},
            )
        if isinstance(proto, type):
            try:
                compatible = isinstance(impl, proto)
            except TypeError:
                compatible = True
            if not compatible:
                raise TypeError(f"{impl!r} 未实现服务契约 {proto!r}")
        self._services[proto] = (impl, owner)

    def get(self, proto: type[T], *, requester: str) -> T:
        item = self._services.get(proto)
        if item is None:
            raise ServiceNotFound(
                message=(
                    f"模块 {requester} 请求的服务契约 "
                    f"{getattr(proto, '__qualname__', repr(proto))} 未注册"
                ),
                details={
                    "module": requester,
                    "protocol": getattr(proto, "__qualname__", repr(proto)),
                },
            )
        return cast(T, item[0])

    def has(self, proto: type[object]) -> bool:
        return proto in self._services

    def owner(self, proto: type[object]) -> str | None:
        item = self._services.get(proto)
        return item[1] if item else None

    def clear(self) -> None:
        self._services.clear()


@dataclass(frozen=True, slots=True)
class ModuleContext:
    """Stable capabilities handed to one module during startup.

    Modules collaborate only through kernel contracts or
    ``ctx.get_service(other_contract)``. Importing another module's internals is
    rejected by ``scripts/check_boundaries.py``.
    """

    settings: Settings
    db: Database
    config: ConfigRegistryProtocol
    events: EventBus
    services: ServiceRegistry
    module_name: str = "kernel"

    def with_module(self, module_name: str) -> "ModuleContext":
        """Return a shallow copy tagged with the requesting module name."""

        return replace(self, module_name=module_name)

    def register_service(self, proto: type[T], impl: T) -> None:
        """Register ``impl`` as the singleton implementation of ``proto``."""

        self.services.register(proto, impl, owner=self.module_name)

    def get_service(self, proto: type[T]) -> T:
        """Resolve a contract; failures identify the requesting module."""

        return self.services.get(proto, requester=self.module_name)

    @property
    def config_registry(self) -> ConfigRegistry:
        """Typed convenience accessor used by the default in-memory adapter."""

        if isinstance(self.config, ConfigRegistry):
            return self.config
        raise TypeError("当前 config 适配器不是 ConfigRegistry")