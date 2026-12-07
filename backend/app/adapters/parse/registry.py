"""Provider resolution from ``config_registry.parse_providers``.

Key invariant: a channel whose configuration is missing or ``enabled=false`` is
never instantiated. That is what makes "provider disabled → no network request"
a structural property rather than a code-review promise.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable
from typing import Any, Protocol
from uuid import UUID

from app.adapters.parse.base import (
    ParseProvider,
    ProviderDisabled,
)
from app.adapters.parse.http_json import HttpJsonParseProvider
from app.adapters.parse.local_document import (
    LOCAL_DOCUMENT_CHANNEL,
    LocalDocumentProvider,
)
from app.adapters.parse.text_passthrough import TextPassthroughProvider

LOCAL_TEXT_CHANNEL = "text_passthrough"
LOCAL_TEXT_ADAPTER = "adapters.parse.text"
LOCAL_DOCUMENT_ADAPTER = "adapters.parse.local_document"

#: Default adapters shipped with the repo. All four logical channels from
#: ``parse_routing`` resolve to the same harmless placeholder until a real
#: adapter module is registered; adding a channel is config + adapter only.
_PLACEHOLDER_ADAPTERS = frozenset(
    {
        "adapters.parse.edu",
        "adapters.parse.cn",
        "adapters.parse.vision",
        "adapters.parse.latex",
    }
)

ProviderFactory = Callable[[str, dict[str, Any]], ParseProvider]


class ConfigReader(Protocol):
    def get(
        self,
        space_id: UUID | str | None,
        section: str,
        default: dict[str, Any] | None = None,
    ) -> dict[str, Any]: ...


class ParseProviderRegistry:
    """Resolve a logical channel name to a provider instance.

    ``http_provider_factory`` is injectable so a test can assert that a disabled
    channel never reaches the network layer (the factory would explode).
    """

    def __init__(
        self,
        config: ConfigReader,
        *,
        http_provider_factory: ProviderFactory | None = None,
        local_provider: ParseProvider | None = None,
        local_document_provider: ParseProvider | None = None,
        adapter_loader: Callable[[str, str, dict[str, Any]], ParseProvider] | None = None,
    ) -> None:
        self._config = config
        self._http_factory: ProviderFactory = http_provider_factory or (
            lambda channel, conf: HttpJsonParseProvider(channel, conf)
        )
        self._local = local_provider or TextPassthroughProvider()
        self._local_document = local_document_provider or LocalDocumentProvider()
        self._adapter_loader = adapter_loader
        self._instances: dict[tuple[str, ...], ParseProvider] = {}

    @property
    def local_provider(self) -> ParseProvider:
        return self._local

    @property
    def local_document_provider(self) -> ParseProvider:
        return self._local_document

    def section(self, space_id: UUID | str | None) -> dict[str, Any]:
        section = self._config.get(space_id, "parse_providers", {})
        return section if isinstance(section, dict) else {}

    def resolve(self, space_id: UUID | str | None, channel: str) -> ParseProvider:
        if channel == LOCAL_TEXT_CHANNEL:
            return self._local
        if channel == LOCAL_DOCUMENT_CHANNEL:
            # Built-in, never disableable: it is the local-first path and makes
            # "binary upload works without any cloud key" a structural property.
            return self._local_document
        conf = self.section(space_id).get(channel)
        if not isinstance(conf, dict):
            raise ProviderDisabled(channel, "not_configured")
        if not conf.get("enabled", False):
            raise ProviderDisabled(channel, "disabled")
        adapter = str(conf.get("adapter") or "")
        if not adapter:
            raise ProviderDisabled(channel, "missing_adapter")
        cache_key = (
            str(space_id or ""),
            channel,
            adapter,
            # ``poll`` has no fresh-conf argument in the provider protocol, so a
            # ``live`` / ``base_url`` hot update must invalidate the cached
            # instance: otherwise flipping the kill switch (live=false) or
            # enabling a channel would keep talking to the stale adapter.
            str(bool(conf.get("live", False))),
            str(conf.get("base_url") or conf.get("endpoint") or ""),
        )
        cached = self._instances.get(cache_key)
        if cached is not None:
            return cached
        provider = self._build(channel, adapter, conf)
        self._instances[cache_key] = provider
        return provider

    def is_available(self, space_id: UUID | str | None, channel: str) -> bool:
        try:
            self.resolve(space_id, channel)
        except ProviderDisabled:
            return False
        return True

    def close(self) -> None:
        """Close any provider holding network resources (placeholder clients)."""

        for provider in list(self._instances.values()):
            close = getattr(provider, "close", None)
            if callable(close):
                close()
        self._instances.clear()

    def _build(self, channel: str, adapter: str, conf: dict[str, Any]) -> ParseProvider:
        if adapter in _PLACEHOLDER_ADAPTERS:
            return self._http_factory(channel, conf)
        if self._adapter_loader is not None:
            return self._adapter_loader(channel, adapter, conf)
        return _load_adapter(channel, adapter, conf)


def _load_adapter(channel: str, adapter: str, conf: dict[str, Any]) -> ParseProvider:
    """Load a custom adapter module by dotted path.

    Supported shapes: ``create_provider(channel, conf)`` or a ``Provider`` class.
    """

    module_path = adapter if adapter.startswith("app.") else f"app.{adapter}"
    try:
        module = importlib.import_module(module_path)
    except ImportError as exc:
        raise ProviderDisabled(
            channel,
            "adapter_not_found",
            details={"adapter": adapter, "error": str(exc)},
        ) from exc
    factory = getattr(module, "create_provider", None)
    if callable(factory):
        return factory(channel, conf)
    provider_cls = getattr(module, "Provider", None)
    if isinstance(provider_cls, type):
        return provider_cls(channel, conf)  # type: ignore[call-arg]
    raise ProviderDisabled(
        channel,
        "adapter_contract_missing",
        details={"adapter": adapter, "expected": "create_provider() 或 Provider 类"},
    )