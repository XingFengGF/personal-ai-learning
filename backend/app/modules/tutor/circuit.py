"""Provider-level circuit breaker (CONTRACTS §1.3, 项目书 1231–1258).

The gateway already fails over internally; this layer exists to stop the
application from repeatedly picking *the same broken provider*.

State machine (exactly the project-book table)::

    Closed --(3 consecutive 5xx/timeout, or >=20 samples in 5 min with
              >=50% failures per task_type)--> Open (30 min)
    Open   --(cooldown elapsed)--> HalfOpen (1 probe, non-interactive first)
    HalfOpen --(probe ok)--> Closed
    HalfOpen --(probe failed)--> Open, cooling 60 min, doubling to a 4 h cap

* Latency never trips the breaker (``slow_call`` is a metric, not a failure).
* A 4xx response is *our* bug, not the provider's: it is reported as success to
  the breaker (the provider is reachable) and never increases the failure count.
* State is written to an in-process cache **and** to :class:`CircuitStore`.
  With ``settings.redis_url`` the store is Redis, so a restart does not reset the
  breaker; without it the store is in-process and a restart starts from Closed
  (documented limitation).
"""

from __future__ import annotations

import importlib
import json
import logging
import threading
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

logger = logging.getLogger(__name__)


class CircuitState(str, Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class ProbePermission(str, Enum):
    ALLOW = "allow"
    PROBE = "probe"
    DENY = "deny"


@dataclass(frozen=True, slots=True)
class CircuitDecision:
    allowed: bool
    probe: bool
    state: str
    key: str
    reason: str = ""


@dataclass
class CircuitSnapshot:
    """Persistable breaker state for one provider/alias key."""

    key: str
    state: str = CircuitState.CLOSED.value
    consecutive_failures: int = 0
    opened_at: float | None = None
    open_until: float | None = None
    backoff_minutes: int = 60
    probe_failures: int = 0
    half_open_in_flight: bool = False
    # task_type -> [[timestamp, ok_as_int], ...]
    windows: dict[str, list[list[float]]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "state": self.state,
            "consecutive_failures": self.consecutive_failures,
            "opened_at": self.opened_at,
            "open_until": self.open_until,
            "backoff_minutes": self.backoff_minutes,
            "probe_failures": self.probe_failures,
            "half_open_in_flight": self.half_open_in_flight,
            "windows": {name: [[float(ts), float(ok)] for ts, ok in samples] for name, samples in self.windows.items()},
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "CircuitSnapshot":
        windows: dict[str, list[list[float]]] = {}
        raw_windows = payload.get("windows")
        if isinstance(raw_windows, dict):
            for name, samples in raw_windows.items():
                if isinstance(samples, list):
                    windows[str(name)] = [
                        [float(pair[0]), float(pair[1])]
                        for pair in samples
                        if isinstance(pair, (list, tuple)) and len(pair) == 2
                    ]
        return cls(
            key=str(payload.get("key", "")),
            state=str(payload.get("state", CircuitState.CLOSED.value)),
            consecutive_failures=int(payload.get("consecutive_failures", 0) or 0),
            opened_at=_optional_float(payload.get("opened_at")),
            open_until=_optional_float(payload.get("open_until")),
            backoff_minutes=int(payload.get("backoff_minutes", 60) or 60),
            probe_failures=int(payload.get("probe_failures", 0) or 0),
            half_open_in_flight=bool(payload.get("half_open_in_flight", False)),
            windows=windows,
        )


def _optional_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------- stores
class CircuitStore(ABC):
    """Persistence seam; ``MemoryCircuitStore`` is the offline default."""

    @abstractmethod
    async def load(self, key: str) -> dict[str, Any] | None:
        ...

    @abstractmethod
    async def save(self, key: str, payload: dict[str, Any]) -> None:
        ...

    @abstractmethod
    async def load_all(self) -> dict[str, dict[str, Any]]:
        ...


class MemoryCircuitStore(CircuitStore):
    """Process-local store; the breaker also keeps its own hot cache."""

    def __init__(self) -> None:
        self._data: dict[str, dict[str, Any]] = {}
        self._lock = threading.RLock()

    async def load(self, key: str) -> dict[str, Any] | None:
        with self._lock:
            payload = self._data.get(key)
            return json.loads(json.dumps(payload)) if payload is not None else None

    async def save(self, key: str, payload: dict[str, Any]) -> None:
        with self._lock:
            self._data[key] = json.loads(json.dumps(payload))

    async def load_all(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return json.loads(json.dumps(self._data))


class RedisCircuitStore(CircuitStore):
    """Redis-backed store so several workers share one breaker state.

    The client is injected (``redis.asyncio.Redis`` shape: ``get``/``set``/
    ``scan_iter``). Every failure degrades to memory semantics with a warning —
    a broken Redis must never take the tutor down.
    """

    def __init__(
        self,
        client: Any,
        *,
        prefix: str = "tutor:llm:circuit:",
        ttl_seconds: int = 7 * 24 * 3600,
    ) -> None:
        self._client = client
        self._prefix = prefix
        self._ttl = ttl_seconds

    def _key(self, key: str) -> str:
        return f"{self._prefix}{key}"

    async def load(self, key: str) -> dict[str, Any] | None:
        try:
            raw = await self._client.get(self._key(key))
        except Exception:  # noqa: BLE001 - Redis is best effort
            logger.warning("Redis 熔断状态读取失败 key=%s", key, exc_info=True)
            return None
        if not raw:
            return None
        try:
            payload = json.loads(raw)
        except (TypeError, ValueError):
            return None
        return payload if isinstance(payload, dict) else None

    async def save(self, key: str, payload: dict[str, Any]) -> None:
        try:
            await self._client.set(
                self._key(key),
                json.dumps(payload, ensure_ascii=False),
                ex=self._ttl,
            )
        except Exception:  # noqa: BLE001
            logger.warning("Redis 熔断状态写入失败 key=%s", key, exc_info=True)

    async def load_all(self) -> dict[str, dict[str, Any]]:
        result: dict[str, dict[str, Any]] = {}
        try:
            keys = [key async for key in self._client.scan_iter(match=f"{self._prefix}*")]
        except Exception:  # noqa: BLE001
            logger.warning("Redis 熔断状态枚举失败", exc_info=True)
            return result
        for full_key in keys:
            key = str(full_key)
            if key.startswith(self._prefix):
                key = key[len(self._prefix):]
            payload = await self.load(key)
            if payload:
                result[key] = payload
        return result


def try_redis_store(redis_url: str | None) -> CircuitStore | None:
    """Build a Redis store when ``redis`` is installed; else ``None``."""

    if not redis_url:
        return None
    try:
        module = importlib.import_module("redis.asyncio")
        from_url = getattr(module, "from_url")
        client = from_url(redis_url, decode_responses=True)
    except Exception:  # noqa: BLE001 - optional dependency
        logger.warning(
            "settings.redis_url 已配置但 redis 客户端不可用；熔断状态退回进程内（重启清零）"
        )
        return None
    return RedisCircuitStore(client)


def build_circuit_store(settings: Any | None) -> CircuitStore:
    redis_url = getattr(settings, "redis_url", None) if settings is not None else None
    store = try_redis_store(redis_url)
    if store is not None:
        logger.info("熔断状态：进程内 + Redis 双写（%s）", redis_url)
        return store
    if redis_url:
        # try_redis_store already warned.
        return MemoryCircuitStore()
    logger.info("熔断状态：仅进程内（未配置 redis_url，重启清零）")
    return MemoryCircuitStore()


# -------------------------------------------------------------------- breaker
class CircuitBreakerManager:
    """Per-key breaker with the project-book thresholds."""

    def __init__(
        self,
        store: CircuitStore | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
        consecutive_threshold: int = 3,
        window_seconds: float = 300.0,
        min_samples: int = 20,
        failure_rate_threshold: float = 0.5,
        open_minutes: int = 30,
        backoff_base_minutes: int = 60,
        backoff_cap_minutes: int = 240,
    ) -> None:
        self.store = store or MemoryCircuitStore()
        self.clock = clock
        self.consecutive_threshold = max(1, consecutive_threshold)
        self.window_seconds = max(1.0, window_seconds)
        self.min_samples = max(1, min_samples)
        self.failure_rate_threshold = min(1.0, max(0.0, failure_rate_threshold))
        self.open_minutes = max(1, open_minutes)
        self.backoff_base_minutes = max(1, backoff_base_minutes)
        self.backoff_cap_minutes = max(self.backoff_base_minutes, backoff_cap_minutes)
        self._cache: dict[str, CircuitSnapshot] = {}
        self._lock = threading.RLock()

    # ------------------------------------------------------------- internals
    async def _load(self, key: str) -> CircuitSnapshot:
        with self._lock:
            cached = self._cache.get(key)
        if cached is not None:
            return cached
        payload = await self.store.load(key)
        snapshot = CircuitSnapshot.from_dict(payload) if payload else CircuitSnapshot(key=key)
        snapshot.key = key
        with self._lock:
            self._cache[key] = snapshot
        return snapshot

    async def _save(self, snapshot: CircuitSnapshot) -> None:
        with self._lock:
            self._cache[snapshot.key] = snapshot
        await self.store.save(snapshot.key, snapshot.to_dict())

    def _append_sample(self, snapshot: CircuitSnapshot, task_type: str, *, ok: bool, now: float) -> list[list[float]]:
        samples = snapshot.windows.setdefault(task_type, [])
        samples.append([now, 1.0 if ok else 0.0])
        cutoff = now - self.window_seconds
        snapshot.windows[task_type] = [pair for pair in samples if pair[0] >= cutoff]
        return snapshot.windows[task_type]

    def _open(self, snapshot: CircuitSnapshot, *, now: float, minutes: int) -> None:
        snapshot.state = CircuitState.OPEN.value
        snapshot.opened_at = now
        snapshot.open_until = now + minutes * 60
        snapshot.backoff_minutes = minutes
        snapshot.half_open_in_flight = False

    def failure_rate(self, snapshot: CircuitSnapshot, task_type: str) -> tuple[int, float]:
        samples = snapshot.windows.get(task_type, [])
        if not samples:
            return 0, 0.0
        failures = sum(1 for pair in samples if pair[1] < 0.5)
        return len(samples), failures / len(samples)

    # ------------------------------------------------------------------- API
    async def acquire(self, key: str, task_type: str) -> CircuitDecision:
        """Decide whether this call may go out, and whether it is the probe."""

        snapshot = await self._load(key)
        now = self.clock()
        state = snapshot.state

        if state == CircuitState.OPEN.value:
            if snapshot.open_until is not None and now < snapshot.open_until:
                return CircuitDecision(
                    allowed=False,
                    probe=False,
                    state=CircuitState.OPEN.value,
                    key=key,
                    reason="cooldown",
                )
            snapshot.state = CircuitState.HALF_OPEN.value
            snapshot.half_open_in_flight = True
            await self._save(snapshot)
            return CircuitDecision(
                allowed=True,
                probe=True,
                state=CircuitState.HALF_OPEN.value,
                key=key,
                reason="probe",
            )

        if state == CircuitState.HALF_OPEN.value:
            if snapshot.half_open_in_flight:
                return CircuitDecision(
                    allowed=False,
                    probe=False,
                    state=CircuitState.HALF_OPEN.value,
                    key=key,
                    reason="probe_in_flight",
                )
            snapshot.half_open_in_flight = True
            await self._save(snapshot)
            return CircuitDecision(
                allowed=True,
                probe=True,
                state=CircuitState.HALF_OPEN.value,
                key=key,
                reason="probe",
            )

        return CircuitDecision(
            allowed=True,
            probe=False,
            state=CircuitState.CLOSED.value,
            key=key,
        )

    async def record_success(self, key: str, task_type: str) -> CircuitSnapshot:
        snapshot = await self._load(key)
        now = self.clock()
        self._append_sample(snapshot, task_type, ok=True, now=now)
        snapshot.consecutive_failures = 0
        snapshot.half_open_in_flight = False
        if snapshot.state in (CircuitState.OPEN.value, CircuitState.HALF_OPEN.value):
            snapshot.state = CircuitState.CLOSED.value
            snapshot.opened_at = None
            snapshot.open_until = None
            snapshot.probe_failures = 0
            snapshot.backoff_minutes = self.backoff_base_minutes
            logger.info("熔断恢复：provider=%s → closed", key)
        await self._save(snapshot)
        return snapshot

    async def record_failure(self, key: str, task_type: str) -> CircuitSnapshot:
        snapshot = await self._load(key)
        now = self.clock()
        samples = self._append_sample(snapshot, task_type, ok=False, now=now)
        snapshot.consecutive_failures += 1
        snapshot.half_open_in_flight = False

        if snapshot.state == CircuitState.HALF_OPEN.value:
            snapshot.probe_failures += 1
            minutes = min(
                self.backoff_base_minutes * (2 ** (snapshot.probe_failures - 1)),
                self.backoff_cap_minutes,
            )
            self._open(snapshot, now=now, minutes=minutes)
            logger.warning(
                "熔断探测失败：provider=%s 再冷却 %s 分钟（第 %s 次）",
                key,
                minutes,
                snapshot.probe_failures,
            )
            await self._save(snapshot)
            return snapshot

        if snapshot.state == CircuitState.CLOSED.value:
            consecutive_hit = snapshot.consecutive_failures >= self.consecutive_threshold
            sample_count = len(samples)
            failures = sum(1 for pair in samples if pair[1] < 0.5)
            rate = failures / sample_count if sample_count else 0.0
            window_hit = (
                sample_count >= self.min_samples
                and rate >= self.failure_rate_threshold
            )
            if consecutive_hit or window_hit:
                self._open(snapshot, now=now, minutes=self.open_minutes)
                logger.warning(
                    "熔断打开：provider=%s consecutive=%s samples=%s rate=%.2f 冷却 %s 分钟",
                    key,
                    snapshot.consecutive_failures,
                    sample_count,
                    rate,
                    self.open_minutes,
                )
        await self._save(snapshot)
        return snapshot

    async def snapshot(self, key: str) -> CircuitSnapshot:
        return await self._load(key)

    async def states(self) -> dict[str, dict[str, Any]]:
        """Full read model for ``GET /llm/health`` (never raises)."""

        payload = await self.store.load_all()
        with self._lock:
            merged: dict[str, Any] = {**payload, **{k: v.to_dict() for k, v in self._cache.items()}}
        now = self.clock()
        result: dict[str, dict[str, Any]] = {}
        for key, raw in merged.items():
            snapshot = CircuitSnapshot.from_dict(raw)
            samples, rate = self.failure_rate(snapshot, next(iter(snapshot.windows), ""))
            state = snapshot.state
            retry_after = 0.0
            if state == CircuitState.OPEN.value:
                retry_after = max(0.0, (snapshot.open_until or now) - now)
                if retry_after <= 0:
                    state = CircuitState.HALF_OPEN.value
            result[key] = {
                "state": state,
                "consecutive_failures": snapshot.consecutive_failures,
                "probe_failures": snapshot.probe_failures,
                "retry_after_seconds": int(retry_after),
                "backoff_minutes": snapshot.backoff_minutes,
                "window_samples": samples,
                "window_failure_rate": round(rate, 4),
            }
        return result


__all__ = [
    "CircuitBreakerManager",
    "CircuitDecision",
    "CircuitSnapshot",
    "CircuitState",
    "CircuitStore",
    "MemoryCircuitStore",
    "ProbePermission",
    "RedisCircuitStore",
    "build_circuit_store",
    "try_redis_store",
]