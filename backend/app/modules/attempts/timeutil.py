"""UTC 时间工具。

全系统时间一律 UTC 存储、UTC 计算：SQLite 的 ``DateTime(timezone=True)`` 会
丢掉 tzinfo，读回来是 naive，因此统一用 :func:`as_utc` 归一（naive 视为 UTC），
写入前统一 :func:`normalize` 到 UTC。
"""

from __future__ import annotations

from datetime import datetime, timezone


def utcnow() -> datetime:
    """当前 UTC 时间（aware）。"""

    return datetime.now(timezone.utc)


def as_utc(value: datetime) -> datetime:
    """把任意 datetime 归一为 UTC aware；naive 视为已经是 UTC。"""

    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def normalize(value: datetime | None) -> datetime | None:
    """归一化可空时间；写入数据库前调用，避免把 +08:00 的墙上时间当 UTC 存。"""

    return None if value is None else as_utc(value)


def days_between(later: datetime, earlier: datetime) -> float:
    """``later - earlier`` 的天数（负数归零），用于衰减计算。"""

    delta = as_utc(later) - as_utc(earlier)
    return max(0.0, delta.total_seconds() / 86400.0)


__all__ = ["as_utc", "days_between", "normalize", "utcnow"]