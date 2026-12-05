"""Redis key-value adapter with a process-local fallback (项目书 7.4 / 12.3).

Why this module exists
----------------------
V1 的可运行形态必须能在**没有 Redis、甚至没装 ``redis`` 包**的机器上启动（本仓
默认开发环境即如此）。因此这里只暴露一个极小的 KV 接口，并提供两个实现：

* :class:`RedisKV` —— ``redis.asyncio`` 的薄封装，**惰性连接**：构造时不发起任
  何网络 I/O，第一次真正操作（``get`` / ``set`` / ``health`` …）时才建立连接池。
  连不上时抛 :class:`RedisUnavailable`，由业务层决定降级，绝不把异常泄漏成启动
  失败。
* :class:`InMemoryKV` —— 同接口的进程内实现（测试、无 Redis 部署、``build_kv``
  探测失败后的回落）。语义与 Redis 对齐：``set(ex=)`` 过期、``incr`` 原子、流水线
  按入队顺序执行。

:func:`build_kv` 是唯一给应用层用的工厂：``settings.redis_url`` 为空直接返回
:class:`InMemoryKV`；有值则构造 :class:`RedisKV` 并 **探测一次** ``health()``，
探测失败记 ``logger.warning`` 后降级为内存实现，**不阻断启动**。

接线点（谁在用它）
------------------
``app/modules/platform/tool_executor.py`` 的可选 kill-switch Redis 镜像。它是
「跨进程可见」的加速层，不是事实来源：Redis 不可用时读取自动回落到进程内存 +
``config_registry``，行为与未接线时完全一致。

本模块刻意不 import ``redis`` 顶层：缺少依赖时 ``import app.adapters.redis_store``
仍然成功，只有真正尝试连接时才抛 :class:`RedisUnavailable`。
"""

from __future__ import annotations

import asyncio
import importlib
import logging
import time
from collections.abc import Callable
from typing import Any, Protocol, runtime_checkable
from urllib.parse import urlsplit, urlunsplit

logger = logging.getLogger(__name__)

#: ``set(key, "1"/"0")`` 是 kill-switch 镜像的编码；解析时接受常见布尔文本。
TRUE_TOKENS = frozenset({"1", "true", "yes", "on"})
FALSE_TOKENS = frozenset({"0", "false", "no", "off"})


class RedisUnavailable(RuntimeError):
    """Redis 不可达 / 客户端未安装 / 操作失败时抛出。

    调用方（业务层）应捕获它并回落到 ``InMemoryKV`` 或数据库语义；它是
    ``RuntimeError`` 而不是 ``ConnectionError``，因为这些失败里也包含「依赖
    未安装」这种配置问题。
    """


def encode_bool(value: bool) -> str:
    """Encode a boolean for the string-only KV interface."""

    return "1" if value else "0"


def decode_bool(raw: Any) -> bool | None:
    """Decode a KV value into ``True`` / ``False`` / ``None`` (unknown/absent).

    ``None`` 表示「Redis 没有给出确定答案」，调用方应继续回落内存/DB。
    """

    if raw is None:
        return None
    if isinstance(raw, (bytes, bytearray)):
        try:
            raw = raw.decode("utf-8")
        except UnicodeDecodeError:
            return None
    text = str(raw).strip().lower()
    if text in TRUE_TOKENS:
        return True
    if text in FALSE_TOKENS:
        return False
    return None


def _as_text(value: Any) -> str | None:
    """Normalise a client reply to ``str`` (``decode_responses`` is best effort)."""

    if value is None:
        return None
    if isinstance(value, (bytes, bytearray)):
        return value.decode("utf-8", "replace")
    return str(value)


def safe_url(url: str | None) -> str:
    """Return ``url`` with the password masked, for logs."""

    if not url:
        return ""
    try:
        parts = urlsplit(url)
    except ValueError:  # pragma: no cover - malformed URL
        return "<invalid redis url>"
    if parts.password is None:
        return url
    netloc = parts.netloc.replace(f":{parts.password}@", ":***@", 1)
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


# ---------------------------------------------------------------------------
# interface
# ---------------------------------------------------------------------------
@runtime_checkable
class KVPipeline(Protocol):
    """Minimal pipeline surface: queue commands, then ``await execute()``."""

    def get(self, key: str) -> KVPipeline: ...

    def set(
        self,
        key: str,
        value: str | int,
        *,
        ex: int | None = None,
    ) -> KVPipeline: ...

    def delete(self, *keys: str) -> KVPipeline: ...

    def incr(self, key: str, amount: int = 1) -> KVPipeline: ...

    def expire(self, key: str, seconds: int) -> KVPipeline: ...

    async def execute(self) -> list[Any]: ...


@runtime_checkable
class KV(Protocol):
    """The only Redis surface business code may depend on."""

    async def get(self, key: str) -> str | None: ...

    async def set(
        self,
        key: str,
        value: str | int,
        *,
        ex: int | None = None,
    ) -> bool: ...

    async def delete(self, *keys: str) -> int: ...

    async def incr(self, key: str, amount: int = 1) -> int: ...

    async def expire(self, key: str, seconds: int) -> bool: ...

    def pipeline(self) -> KVPipeline: ...

    async def health(self) -> bool: ...

    async def aclose(self) -> None: ...


# ---------------------------------------------------------------------------
# in-process implementation
# ---------------------------------------------------------------------------
class _InMemoryPipeline:
    """Buffers commands and applies them in order under the KV lock."""

    def __init__(self, kv: InMemoryKV) -> None:
        self._kv = kv
        self._queue: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []

    def get(self, key: str) -> _InMemoryPipeline:
        self._queue.append(("get", (key,), {}))
        return self

    def set(
        self,
        key: str,
        value: str | int,
        *,
        ex: int | None = None,
    ) -> _InMemoryPipeline:
        self._queue.append(("set", (key, value), {"ex": ex}))
        return self

    def delete(self, *keys: str) -> _InMemoryPipeline:
        self._queue.append(("delete", tuple(keys), {}))
        return self

    def incr(self, key: str, amount: int = 1) -> _InMemoryPipeline:
        self._queue.append(("incr", (key, amount), {}))
        return self

    def expire(self, key: str, seconds: int) -> _InMemoryPipeline:
        self._queue.append(("expire", (key, seconds), {}))
        return self

    async def execute(self) -> list[Any]:
        results: list[Any] = []
        async with self._kv._lock:  # noqa: SLF001 - same module, atomic apply
            for name, args, kwargs in self._queue:
                results.append(self._kv._apply_locked(name, args, kwargs))
            self._queue.clear()
        return results

    async def __aenter__(self) -> _InMemoryPipeline:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        # Redis semantics: leaving the context does not execute queued commands.
        self._queue.clear()


class InMemoryKV:
    """Same interface as :class:`RedisKV`, backed by one process's memory.

    Deliberately not shared across workers: it is the documented fallback for
    single-process dev/test and for a failed Redis probe.
    """

    def __init__(self) -> None:
        self._data: dict[str, str] = {}
        self._expires: dict[str, float] = {}
        self._lock = asyncio.Lock()

    # -- expiry helpers ---------------------------------------------------
    def _purge(self, key: str) -> None:
        deadline = self._expires.get(key)
        if deadline is not None and deadline <= time.monotonic():
            self._data.pop(key, None)
            self._expires.pop(key, None)

    # -- operations (locked variants used by the pipeline too) ------------
    def _get_locked(self, key: str) -> str | None:
        self._purge(key)
        return self._data.get(key)

    def _set_locked(self, key: str, value: str | int, ex: int | None) -> bool:
        self._data[key] = str(value)
        if ex is not None:
            if ex <= 0:
                self._data.pop(key, None)
                self._expires.pop(key, None)
            else:
                self._expires[key] = time.monotonic() + ex
        else:
            self._expires.pop(key, None)
        return True

    def _delete_locked(self, keys: tuple[str, ...]) -> int:
        removed = 0
        for key in keys:
            if key in self._data:
                removed += 1
                self._data.pop(key, None)
            self._expires.pop(key, None)
        return removed

    def _incr_locked(self, key: str, amount: int) -> int:
        self._purge(key)
        current = self._data.get(key, "0")
        try:
            value = int(current) + int(amount)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"value at {key!r} is not an integer") from exc
        self._data[key] = str(value)
        return value

    def _expire_locked(self, key: str, seconds: int) -> bool:
        self._purge(key)
        if key not in self._data:
            return False
        if seconds <= 0:
            self._data.pop(key, None)
            self._expires.pop(key, None)
            return True
        self._expires[key] = time.monotonic() + seconds
        return True

    def _apply_locked(
        self,
        name: str,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
    ) -> Any:
        if name == "get":
            return self._get_locked(*args)
        if name == "set":
            return self._set_locked(args[0], args[1], kwargs.get("ex"))
        if name == "delete":
            return self._delete_locked(args)
        if name == "incr":
            return self._incr_locked(*args)
        if name == "expire":
            return self._expire_locked(*args)
        raise ValueError(f"unsupported pipeline command {name!r}")

    async def get(self, key: str) -> str | None:
        async with self._lock:
            return self._get_locked(key)

    async def set(
        self,
        key: str,
        value: str | int,
        *,
        ex: int | None = None,
    ) -> bool:
        async with self._lock:
            return self._set_locked(key, value, ex)

    async def delete(self, *keys: str) -> int:
        async with self._lock:
            return self._delete_locked(tuple(keys))

    async def incr(self, key: str, amount: int = 1) -> int:
        async with self._lock:
            return self._incr_locked(key, amount)

    async def expire(self, key: str, seconds: int) -> bool:
        async with self._lock:
            return self._expire_locked(key, seconds)

    def pipeline(self) -> _InMemoryPipeline:
        return _InMemoryPipeline(self)

    async def health(self) -> bool:
        return True

    async def aclose(self) -> None:
        async with self._lock:
            self._data.clear()
            self._expires.clear()

    # -- test helpers -----------------------------------------------------
    def snapshot(self) -> dict[str, str]:
        """Return a copy of live keys (used by tests and diagnostics)."""

        for key in list(self._expires):
            self._purge(key)
        return dict(self._data)


# ---------------------------------------------------------------------------
# Redis implementation
# ---------------------------------------------------------------------------
class _RedisPipeline:
    """Deferred pipeline: connects on ``execute()``, keeps command order."""

    def __init__(self, kv: RedisKV) -> None:
        self._kv = kv
        self._queue: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []

    def get(self, key: str) -> _RedisPipeline:
        self._queue.append(("get", (key,), {}))
        return self

    def set(
        self,
        key: str,
        value: str | int,
        *,
        ex: int | None = None,
    ) -> _RedisPipeline:
        self._queue.append(("set", (key, value), {"ex": ex}))
        return self

    def delete(self, *keys: str) -> _RedisPipeline:
        self._queue.append(("delete", tuple(keys), {}))
        return self

    def incr(self, key: str, amount: int = 1) -> _RedisPipeline:
        self._queue.append(("incr", (key, amount), {}))
        return self

    def expire(self, key: str, seconds: int) -> _RedisPipeline:
        self._queue.append(("expire", (key, seconds), {}))
        return self

    async def execute(self) -> list[Any]:
        client = await self._kv._connection()  # noqa: SLF001 - same module
        try:
            pipe = client.pipeline()
            for name, args, kwargs in self._queue:
                getattr(pipe, name)(*args, **kwargs)
            results = await pipe.execute()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - normalised for callers
            raise RedisUnavailable(
                f"Redis pipeline 执行失败: {type(exc).__name__}: {exc}"
            ) from exc
        self._queue.clear()
        return list(results)

    async def __aenter__(self) -> _RedisPipeline:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        self._queue.clear()


class RedisKV:
    """Thin ``redis.asyncio`` wrapper with lazy connect + typed failures.

    ``client_factory`` exists so tests can inject a fake without any socket; the
    default factory imports ``redis.asyncio`` and calls ``from_url`` — neither
    performs I/O, so constructing :class:`RedisKV` is always side-effect free.
    """

    def __init__(
        self,
        url: str,
        *,
        client_factory: Callable[[], Any] | None = None,
    ) -> None:
        if not url:
            raise ValueError("RedisKV 需要非空 redis_url")
        self._url = url
        self._client_factory = client_factory
        self._client: Any | None = None
        self._connect_lock = asyncio.Lock()

    @property
    def url(self) -> str:
        return self._url

    # -- connection -------------------------------------------------------
    def _default_factory(self) -> Any:
        try:
            module = importlib.import_module("redis.asyncio")
            from_url = getattr(module, "from_url")
        except Exception as exc:  # noqa: BLE001 - optional dependency
            raise RedisUnavailable(
                "redis 客户端未安装（pip install 'redis>=5,<7'）"
            ) from exc
        try:
            return from_url(self._url, decode_responses=True)
        except Exception as exc:  # noqa: BLE001 - malformed URL
            raise RedisUnavailable(f"无法创建 Redis 客户端: {exc}") from exc

    async def _connection(self) -> Any:
        client = self._client
        if client is not None:
            return client
        async with self._connect_lock:
            if self._client is None:
                factory = self._client_factory or self._default_factory
                try:
                    self._client = factory()
                except RedisUnavailable:
                    raise
                except Exception as exc:  # noqa: BLE001
                    raise RedisUnavailable(
                        f"Redis 客户端初始化失败: {type(exc).__name__}: {exc}"
                    ) from exc
            return self._client

    async def _call(self, method: str, *args: Any, **kwargs: Any) -> Any:
        client = await self._connection()
        try:
            return await getattr(client, method)(*args, **kwargs)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - normalised for callers
            raise RedisUnavailable(
                f"Redis {method} 失败: {type(exc).__name__}: {exc}"
            ) from exc

    # -- operations -------------------------------------------------------
    async def get(self, key: str) -> str | None:
        return _as_text(await self._call("get", key))

    async def set(
        self,
        key: str,
        value: str | int,
        *,
        ex: int | None = None,
    ) -> bool:
        result = await self._call("set", key, str(value), ex=ex)
        return bool(result)

    async def delete(self, *keys: str) -> int:
        if not keys:
            return 0
        return int(await self._call("delete", *keys) or 0)

    async def incr(self, key: str, amount: int = 1) -> int:
        return int(await self._call("incrby", key, int(amount)) or 0)

    async def expire(self, key: str, seconds: int) -> bool:
        return bool(await self._call("expire", key, int(seconds)))

    def pipeline(self) -> _RedisPipeline:
        return _RedisPipeline(self)

    async def health(self) -> bool:
        """One ``PING``; never raises (``False`` means "degrade")."""

        try:
            client = await self._connection()
            pong = await client.ping()
        except RedisUnavailable:
            return False
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - health is a bool probe
            logger.debug("Redis health 探测异常", exc_info=True)
            return False
        return bool(pong)

    async def aclose(self) -> None:
        client, self._client = self._client, None
        if client is None:
            return
        try:
            await client.aclose()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - shutdown is best effort
            logger.debug("关闭 Redis 客户端失败", exc_info=True)


# ---------------------------------------------------------------------------
# factory used by application startup
# ---------------------------------------------------------------------------
async def build_kv(
    settings: Any | None,
    *,
    client_factory: Callable[[], Any] | None = None,
) -> KV:
    """Build the KV for this process, degrading to memory on any Redis problem.

    ``settings.redis_url`` empty/absent → :class:`InMemoryKV` (no network at all).
    Otherwise a :class:`RedisKV` is probed once with ``health()``; a failed probe
    logs ``logger.warning`` and returns :class:`InMemoryKV` so startup proceeds.
    """

    url = getattr(settings, "redis_url", None) if settings is not None else None
    if not url:
        logger.info("Redis 未配置（APP_REDIS_URL 为空），使用进程内 KV（重启清零）")
        return InMemoryKV()

    kv = RedisKV(str(url), client_factory=client_factory)
    if await kv.health():
        logger.info("Redis 已连接：%s", safe_url(str(url)))
        return kv

    logger.warning(
        "Redis 不可用（%s），已降级为进程内 KV；启动不受影响",
        safe_url(str(url)),
    )
    return InMemoryKV()


async def close_kv(kv: KV | None) -> None:
    """Close a KV if it owns a client; never raises."""

    if kv is None:
        return
    try:
        await kv.aclose()
    except Exception:  # noqa: BLE001 - shutdown must not fail
        logger.warning("关闭 KV 失败", exc_info=True)


__all__ = [
    "FALSE_TOKENS",
    "TRUE_TOKENS",
    "InMemoryKV",
    "KV",
    "KVPipeline",
    "RedisKV",
    "RedisUnavailable",
    "build_kv",
    "close_kv",
    "decode_bool",
    "encode_bool",
    "safe_url",
]