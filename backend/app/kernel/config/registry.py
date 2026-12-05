"""In-memory ConfigRegistry with space overrides and 1-second version TTL.

The production adapter can replace ``_version_source`` with a query against
``config_versions`` and ``_overrides`` with a DB-backed loader; the public
contract stays unchanged.
"""

from __future__ import annotations

import copy
import inspect
import json
import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from uuid import UUID

logger = logging.getLogger(__name__)

DEFAULT_TTL_SECONDS = 1.0

#: Sentinel telling "no override stored" apart from falsy JSON values (``[]``,
#: ``""``, ``0``, ``False``, ``None``).
_MISSING: Any = object()


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge ``override`` into a copy of ``base``."""

    result = copy.deepcopy(base)
    for key, value in override.items():
        if (
            key in result
            and isinstance(result[key], dict)
            and isinstance(value, dict)
        ):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


class ConfigRegistry:
    """Defaults + per-space section overrides.

    Version reads are cached for ``ttl_seconds`` (default 1s). When a new version
    is observed, listeners are invoked synchronously; a listener exception is
    logged and never blocks config reads.
    """

    def __init__(
        self,
        defaults_path: Path | str | None = None,
        *,
        ttl_seconds: float = DEFAULT_TTL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        version_source: Callable[[], int] | None = None,
    ) -> None:
        path = Path(defaults_path) if defaults_path else Path(__file__).with_name(
            "defaults.json"
        )
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError(f"配置默认值必须是 JSON object: {path}")
        self._defaults: dict[str, Any] = raw
        self._overrides: dict[str, dict[str, Any]] = {}
        self._ttl_seconds = max(0.0, float(ttl_seconds))
        self._clock = clock
        self._version = 1
        self._notified_version = 1
        self._version_checked_at = clock() - self._ttl_seconds - 1.0
        self._version_source: Callable[[], int] = version_source or (
            lambda: self._version
        )
        self._listeners: list[Callable[[int], None]] = []
        self._lock = threading.RLock()

    @property
    def defaults(self) -> dict[str, Any]:
        """Return a defensive copy of the loaded defaults."""

        with self._lock:
            return copy.deepcopy(self._defaults)

    def get(
        self,
        space_id: UUID | str | None,
        section: str,
        default: Any | None = None,
    ) -> Any:
        """Return the merged section value for ``space_id``.

        Sections may hold any JSON value (``dict``/``list``/``str``/``int``/
        ``bool``/``None``). Dict sections are deep-merged with the space
        override; a non-dict override replaces the default wholesale. A missing
        section returns ``default`` (or ``{}``). Unknown space ids use the
        defaults. Results are deep copies, so callers cannot corrupt the
        registry by accident.
        """

        with self._lock:
            self._get_version_locked()
            if section not in self._defaults:
                return copy.deepcopy(default) if default is not None else {}
            value = copy.deepcopy(self._defaults[section])
            saved_override = self._overrides.get(self._space_key(space_id), {}).get(
                section, _MISSING
            )
            if saved_override is not _MISSING:
                if isinstance(value, dict) and isinstance(saved_override, dict):
                    value = deep_merge(value, saved_override)
                else:
                    value = copy.deepcopy(saved_override)
            return value

    def snapshot(self, space_id: UUID | str | None = None) -> dict[str, Any]:
        """Return all merged sections for a space."""

        with self._lock:
            self._get_version_locked()
            snapshot = copy.deepcopy(self._defaults)
            for section, override in self._overrides.get(
                self._space_key(space_id), {}
            ).items():
                if isinstance(snapshot.get(section), dict) and isinstance(
                    override, dict
                ):
                    snapshot[section] = deep_merge(snapshot[section], override)
                else:
                    snapshot[section] = copy.deepcopy(override)
            return snapshot

    def get_version(self) -> int:
        """Return the current config version, refreshing at most once per TTL."""

        with self._lock:
            return self._get_version_locked()

    def register_listener(self, fn: Callable[[int], None]) -> None:
        """Register a listener called with the new version after a change."""

        with self._lock:
            self._listeners.append(fn)

    def set_override(
        self,
        space_id: UUID | str | None,
        section: str,
        values: Any,
    ) -> int:
        """Merge (dict) or replace (non-dict JSON value) a space section override.

        Dict overrides are deep-merged with the previous dict override; any
        other JSON value (list/str/int/bool/None) replaces the previous override
        wholesale. Every call bumps the version and notifies listeners.
        """

        key = self._space_key(space_id)
        with self._lock:
            sections = self._overrides.setdefault(key, {})
            previous = sections.get(section, _MISSING)
            if isinstance(previous, dict) and isinstance(values, dict):
                sections[section] = deep_merge(previous, values)
            else:
                sections[section] = copy.deepcopy(values)
            self._version += 1
            self._version_checked_at = self._clock()
            self._notify_if_changed_locked()
            return self._version

    def replace_override(
        self,
        space_id: UUID | str | None,
        section: str,
        values: Any,
    ) -> int:
        """Replace (not merge) one space section with any JSON value."""

        key = self._space_key(space_id)
        with self._lock:
            self._overrides.setdefault(key, {})[section] = copy.deepcopy(values)
            self._version += 1
            self._version_checked_at = self._clock()
            self._notify_if_changed_locked()
            return self._version

    def clear_override(self, space_id: UUID | str | None, section: str) -> None:
        """Remove one space override."""

        key = self._space_key(space_id)
        with self._lock:
            sections = self._overrides.get(key)
            if sections and section in sections:
                del sections[section]
                self._version += 1
                self._version_checked_at = self._clock()
                self._notify_if_changed_locked()

    def _get_version_locked(self) -> int:
        now = self._clock()
        if now - self._version_checked_at >= self._ttl_seconds:
            source_version = int(self._version_source())
            self._version_checked_at = now
            if source_version != self._version:
                self._version = source_version
            self._notify_if_changed_locked()
        return self._version

    def _notify_if_changed_locked(self) -> None:
        if self._version == self._notified_version:
            return
        self._notified_version = self._version
        for listener in tuple(self._listeners):
            try:
                self._invoke_listener(listener)
            except Exception:  # noqa: BLE001 - listener failures are isolated
                logger.exception("ConfigRegistry listener 执行失败")

    def _invoke_listener(self, listener: Callable[..., None]) -> None:
        """Support both ``fn(version)`` and zero-argument listeners."""

        try:
            signature = inspect.signature(listener)
        except (TypeError, ValueError):
            listener(self._version)
            return
        accepts_version = any(
            parameter.kind is inspect.Parameter.VAR_POSITIONAL
            for parameter in signature.parameters.values()
        ) or any(
            parameter.kind
            in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
            for parameter in signature.parameters.values()
        )
        if accepts_version:
            listener(self._version)
        else:
            listener()

    @staticmethod
    def _space_key(space_id: UUID | str | None) -> str:
        return "" if space_id is None else str(space_id)