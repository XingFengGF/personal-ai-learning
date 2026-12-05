"""登录失败限流（进程内滑动窗口，零三方依赖）。

设计要点
--------
* **只记失败**：成功登录会清空该邮箱的计数；登录是低频动作，滑动窗口
  足够且行为可解释。
* **不区分账号是否存在**：不存在的邮箱同样计数，避免通过 429 时序反推
  「这个邮箱存在」。
* **双维度**：邮箱维度（默认 5 次 / 15 分钟 → 锁 15 分钟）与 IP 维度
  （默认 20 次 / 15 分钟 → 退避），任一超限都拒绝。
* **降级**：Redis 未配置时用进程内 ``dict``；多 worker 下每个进程各有一份
  计数（N 个 worker 等价于放宽 N 倍），这是刻意取舍——见
  ``docs/RELEASE_CHECKLIST.md`` 阶段 2 的「多 worker 一致性」。

窗口与阈值全部来自 ``ConfigRegistry`` 的 ``auth`` 段，可在 space 级覆盖：

``auth.login_max_failures`` / ``auth.login_window_seconds`` /
``auth.lockout_seconds`` / ``auth.ip_max_failures`` /
``auth.ip_window_seconds``
"""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from app.kernel.errors import TooManyRequests

# ---- 默认值（与 defaults.json 的 auth 段保持一致） ------------------------
DEFAULT_LOGIN_MAX_FAILURES = 5
DEFAULT_LOGIN_WINDOW_SECONDS = 900
DEFAULT_LOCKOUT_SECONDS = 900
DEFAULT_IP_MAX_FAILURES = 20
DEFAULT_IP_WINDOW_SECONDS = 900


@dataclass
class _Window:
    """一个键的失败时间戳窗口 + 可选的锁定截止时间。"""

    hits: deque[float] = field(default_factory=deque)
    locked_until: float = 0.0

    def prune(self, now: float, window: float) -> None:
        cutoff = now - window
        while self.hits and self.hits[0] < cutoff:
            self.hits.popleft()


class LoginThrottle:
    """邮箱 + IP 双维度失败限流。线程安全，可在 async 代码里直接调用。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._by_email: dict[str, _Window] = {}
        self._by_ip: dict[str, _Window] = {}
        self._last_sweep = 0.0

    # ------------------------------------------------------------------ config

    @staticmethod
    def _cfg(config: Any, space_id: Any, key: str, default: int) -> int:
        """从 ``auth`` 段读一个整数；读不到就用默认值。"""

        if config is None:
            return default
        try:
            section = config.get(space_id, "auth", {}) or {}
        except Exception:  # pragma: no cover - 自定义适配器可能不支持
            return default
        if not isinstance(section, dict):
            return default
        try:
            value = int(section.get(key, default))
        except (TypeError, ValueError):
            return default
        return value if value > 0 else default

    def thresholds(self, config: Any, space_id: Any) -> dict[str, int]:
        return {
            "login_max_failures": self._cfg(
                config, space_id, "login_max_failures", DEFAULT_LOGIN_MAX_FAILURES
            ),
            "login_window_seconds": self._cfg(
                config,
                space_id,
                "login_window_seconds",
                DEFAULT_LOGIN_WINDOW_SECONDS,
            ),
            "lockout_seconds": self._cfg(
                config, space_id, "lockout_seconds", DEFAULT_LOCKOUT_SECONDS
            ),
            "ip_max_failures": self._cfg(
                config, space_id, "ip_max_failures", DEFAULT_IP_MAX_FAILURES
            ),
            "ip_window_seconds": self._cfg(
                config,
                space_id,
                "ip_window_seconds",
                DEFAULT_IP_WINDOW_SECONDS,
            ),
        }

    # ------------------------------------------------------------------- check

    def check(
        self,
        *,
        email: str,
        ip: str | None,
        config: Any = None,
        space_id: Any = None,
    ) -> None:
        """登录前调用；已锁定或超限则抛 :class:`TooManyRequests`。"""

        limits = self.thresholds(config, space_id)
        now = time.monotonic()
        with self._lock:
            email_window = self._by_email.get(email)
            if email_window is not None:
                if email_window.locked_until > now:
                    raise TooManyRequests(
                        "too_many_attempts",
                        "尝试次数过多，请稍后再试",
                        retry_after=int(email_window.locked_until - now) + 1,
                    )
                email_window.prune(now, limits["login_window_seconds"])
            if ip:
                ip_window = self._by_ip.get(ip)
                if ip_window is not None:
                    ip_window.prune(now, limits["ip_window_seconds"])
                    if len(ip_window.hits) >= limits["ip_max_failures"]:
                        oldest = ip_window.hits[0]
                        retry = int(oldest + limits["ip_window_seconds"] - now) + 1
                        raise TooManyRequests(
                            "too_many_attempts",
                            "该来源尝试次数过多，请稍后再试",
                            retry_after=max(1, retry),
                        )

    # ------------------------------------------------------------------ record

    def record_failure(
        self,
        *,
        email: str,
        ip: str | None,
        config: Any = None,
        space_id: Any = None,
    ) -> None:
        """记一次失败；达到邮箱阈值则进入锁定窗口。"""

        limits = self.thresholds(config, space_id)
        now = time.monotonic()
        with self._lock:
            self._sweep(now, limits)

            email_window = self._by_email.setdefault(email, _Window())
            email_window.prune(now, limits["login_window_seconds"])
            email_window.hits.append(now)
            if len(email_window.hits) >= limits["login_max_failures"]:
                email_window.locked_until = now + limits["lockout_seconds"]

            if ip:
                ip_window = self._by_ip.setdefault(ip, _Window())
                ip_window.prune(now, limits["ip_window_seconds"])
                ip_window.hits.append(now)

    def record_success(self, *, email: str) -> None:
        """登录成功：清空该邮箱的失败计数与锁定。"""

        with self._lock:
            self._by_email.pop(email, None)

    # ------------------------------------------------------------------- utils

    def _sweep(self, now: float, limits: dict[str, int]) -> None:
        """每 5 分钟清一次过期键，避免内存无界增长。"""

        if now - self._last_sweep < 300:
            return
        self._last_sweep = now
        email_window = limits["login_window_seconds"]
        ip_window = limits["ip_window_seconds"]
        for key in list(self._by_email):
            item = self._by_email[key]
            if item.locked_until > now:
                continue
            item.prune(now, email_window)
            if not item.hits:
                self._by_email.pop(key, None)
        for key in list(self._by_ip):
            item = self._by_ip[key]
            item.prune(now, ip_window)
            if not item.hits:
                self._by_ip.pop(key, None)

    def reset(self) -> None:
        """测试用：清空全部状态。"""

        with self._lock:
            self._by_email.clear()
            self._by_ip.clear()
            self._last_sweep = 0.0


# 进程级单例：``identity`` 模块的 service 与测试共享同一份计数。
login_throttle = LoginThrottle()
