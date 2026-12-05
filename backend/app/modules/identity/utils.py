"""identity 模块内的小工具：时间、邮箱、摘要与深合并。

不放进 contracts（其他模块不该依赖这些实现细节），也不改内核。
"""

from __future__ import annotations

import copy
import hashlib
import re
from datetime import UTC, datetime
from typing import Any

from app.kernel.errors import ValidationFailed

EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s.]+(\.[^@\s.]+)+$")
STAGE_TAG_RE = re.compile(r"^[a-z][a-z0-9_]{1,31}$")
MIN_PASSWORD_BYTES = 8
MAX_PASSWORD_BYTES = 72


def utcnow() -> datetime:
    """唯一的时间来源：UTC aware（SQLite 读回来是 naive，见 ``as_aware``）。"""

    return datetime.now(UTC)


def as_aware(value: datetime | None) -> datetime | None:
    """把 SQLite 读出的 naive datetime 补成 UTC aware，其他原样返回。"""

    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def normalize_email(email: str) -> str:
    """邮箱统一小写去空白；格式非法抛 ``ValidationFailed``（422）。"""

    normalized = (email or "").strip().lower()
    if not normalized or len(normalized) > 320 or not EMAIL_RE.match(normalized):
        raise ValidationFailed("invalid_email", "邮箱格式不合法")
    return normalized


def validate_password_strength(password: str) -> None:
    """bcrypt 只处理前 72 字节，因此拒绝超长口令而不是静默截断。"""

    if password is None or len(password.encode("utf-8")) < MIN_PASSWORD_BYTES:
        raise ValidationFailed(
            "weak_password", f"密码至少 {MIN_PASSWORD_BYTES} 个字节"
        )
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise ValidationFailed(
            "password_too_long", f"密码最多 {MAX_PASSWORD_BYTES} 个字节"
        )


def validate_stage_tag(stage_tag: str) -> str:
    """只校验「是机器可读的 tag」，具体学段差异一律读配置，不写分支。"""

    tag = (stage_tag or "").strip()
    if not STAGE_TAG_RE.match(tag):
        raise ValidationFailed(
            "invalid_stage_tag", "stage_tag 必须是蛇形小写标签，如 middle/college"
        )
    return tag


def validate_space_name(name: str) -> str:
    cleaned = (name or "").strip()
    if not cleaned:
        raise ValidationFailed("invalid_space_name", "空间名称不能为空")
    if len(cleaned) > 120:
        raise ValidationFailed("invalid_space_name", "空间名称最长 120 个字符")
    return cleaned


def sha256_hex(raw: str) -> str:
    """邀请 token 落库前只保留摘要。"""

    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def deep_merge(base: dict[str, Any] | None, override: dict[str, Any] | None) -> dict[str, Any]:
    """递归合并两份配置，返回新 dict（避免共享引用污染默认配置）。"""

    result: dict[str, Any] = copy.deepcopy(base or {})
    for key, value in (override or {}).items():
        if (
            key in result
            and isinstance(result[key], dict)
            and isinstance(value, dict)
        ):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def ensure_mapping(value: Any, *, field: str) -> dict[str, Any]:
    """settings 必须是 JSON object，否则 422。"""

    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValidationFailed(f"invalid_{field}", f"{field} 必须是 JSON object")
    return copy.deepcopy(value)


__all__ = [
    "MAX_PASSWORD_BYTES",
    "MIN_PASSWORD_BYTES",
    "as_aware",
    "deep_merge",
    "ensure_mapping",
    "normalize_email",
    "sha256_hex",
    "utcnow",
    "validate_password_strength",
    "validate_space_name",
    "validate_stage_tag",
]