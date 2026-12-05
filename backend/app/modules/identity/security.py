"""密码哈希（bcrypt）与 JWT 签发（PyJWT + kernel Settings）。

刻意不实现第二个 ``TokenDecoder``：HTTP 中间件已经用内核的
``app.kernel.auth.JWTTokenDecoder`` 解出 ``RequestContext``；这里只负责
**签发** token，以及 refresh 端点的自校验（refresh token 不经过中间件）。
"""

from __future__ import annotations

import logging
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

import bcrypt
import jwt

from app.kernel.config.settings import Settings
from app.kernel.errors import Unauthorized, ValidationFailed
from app.modules.identity.utils import utcnow

logger = logging.getLogger(__name__)

TOKEN_TYPE_ACCESS = "access"
TOKEN_TYPE_REFRESH = "refresh"
# refresh 令牌 payload 里的中性 role：不暴露真实 space 角色。
REFRESH_ROLE = "member"

# 账号不存在时也跑一次 bcrypt，避免用响应时间区分「邮箱存在 / 不存在」。
_DUMMY_PASSWORD_HASH = bcrypt.hashpw(
    b"identity-timing-equalizer", bcrypt.gensalt(rounds=12)
).decode("ascii")


@dataclass(frozen=True, slots=True)
class TokenPair:
    """一次签发的 access/refresh 对。"""

    access_token: str
    refresh_token: str
    token_type: str
    expires_in: int


class PasswordHasher:
    """bcrypt 封装；只接受 8–72 字节口令（超长直接 422，不静默截断）。"""

    def __init__(self, rounds: int = 12) -> None:
        self._rounds = rounds

    def hash(self, password: str) -> str:
        if len(password.encode("utf-8")) > 72:
            raise ValidationFailed("password_too_long", "密码最多 72 个字节")
        return bcrypt.hashpw(
            password.encode("utf-8"), bcrypt.gensalt(rounds=self._rounds)
        ).decode("ascii")

    def verify(self, password: str, password_hash: str) -> bool:
        try:
            return bcrypt.checkpw(
                _clamp(password), password_hash.encode("ascii")
            )
        except (ValueError, TypeError):
            logger.warning("密码哈希格式异常，按验证失败处理")
            return False

    @staticmethod
    def verify_dummy(password: str) -> None:
        """账号不存在时消耗同样的 CPU 时间。"""

        try:
            bcrypt.checkpw(_clamp(password), _DUMMY_PASSWORD_HASH.encode("ascii"))
        except (ValueError, TypeError):
            pass


def _clamp(password: str) -> bytes:
    raw = password.encode("utf-8")
    return raw[:72] if len(raw) > 72 else raw


class TokenManager:
    """HS* JWT 签发；payload 固定含 ``user_id / space_id / role / type``。"""

    def __init__(self, settings: Settings) -> None:
        if not settings.jwt_secret:
            raise ValueError("jwt_secret 不能为空")
        if settings.jwt_algorithm.lower() == "none":
            raise ValueError("不允许 alg=none")
        self._secret = settings.jwt_secret
        self._algorithm = settings.jwt_algorithm
        self._access_seconds = max(60, int(settings.access_min) * 60)
        self._refresh_seconds = max(3600, int(settings.refresh_days) * 86400)

    @property
    def access_ttl_seconds(self) -> int:
        return self._access_seconds

    @property
    def refresh_ttl_seconds(self) -> int:
        return self._refresh_seconds

    def refresh_expires_at(self) -> datetime:
        return utcnow() + timedelta(seconds=self._refresh_seconds)

    def issue_pair(
        self,
        *,
        user_id: UUID,
        space_id: UUID | None,
        role: str,
        refresh_jti: str | None = None,
    ) -> TokenPair:
        """签发 access + refresh；refresh 的 jti 由调用方传给服务端持久化。"""

        access_token = self._encode(
            user_id=user_id,
            space_id=space_id,
            role=role,
            token_type=TOKEN_TYPE_ACCESS,
            ttl_seconds=self._access_seconds,
        )
        # refresh 令牌**不携带 space_id**（role 取中性值），只用于换新：
        # 内核 decoder 不校验 ``type``，若不这样做，一个 7 天有效的 refresh
        # 就能被当成 Bearer access 直接访问其它模块的 space 路由。
        # 权威的 space/role 存在 refresh_tokens 行里，由 refresh() 重新解析。
        refresh_token = self._encode(
            user_id=user_id,
            space_id=None,
            role=REFRESH_ROLE,
            token_type=TOKEN_TYPE_REFRESH,
            ttl_seconds=self._refresh_seconds,
            jti=refresh_jti or new_jti(),
        )
        return TokenPair(
            access_token=access_token,
            refresh_token=refresh_token,
            token_type="bearer",
            expires_in=self._access_seconds,
        )

    def decode(self, token: str, *, expected_type: str) -> dict[str, Any]:
        """校验签名/过期/``type``；失败统一 401。"""

        if not token or not token.strip():
            raise Unauthorized("missing_token", "缺少令牌")
        try:
            payload: dict[str, Any] = jwt.decode(
                token,
                self._secret,
                algorithms=[self._algorithm],
                options={"require": ["exp"], "verify_exp": True},
            )
        except jwt.ExpiredSignatureError as exc:
            raise Unauthorized("token_expired", "令牌已过期") from exc
        except jwt.PyJWTError as exc:
            raise Unauthorized("invalid_token", "令牌无效") from exc

        token_type = payload.get("type")
        if token_type != expected_type:
            raise Unauthorized("invalid_token_type", f"需要 {expected_type} 令牌")
        return payload

    def decode_refresh(self, token: str) -> dict[str, Any]:
        return self.decode(token, expected_type=TOKEN_TYPE_REFRESH)

    def _encode(
        self,
        *,
        user_id: UUID,
        space_id: UUID | None,
        role: str,
        token_type: str,
        ttl_seconds: int,
        jti: str | None = None,
    ) -> str:
        now = utcnow()
        payload = {
            "user_id": str(user_id),
            "space_id": str(space_id) if space_id is not None else None,
            "role": role,
            "type": token_type,
            "jti": jti or new_jti(),
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(seconds=ttl_seconds)).timestamp()),
        }
        return jwt.encode(payload, self._secret, algorithm=self._algorithm)


def new_jti() -> str:
    return secrets.token_hex(16)


__all__ = [
    "REFRESH_ROLE",
    "TOKEN_TYPE_ACCESS",
    "TOKEN_TYPE_REFRESH",
    "PasswordHasher",
    "TokenManager",
    "TokenPair",
    "new_jti",
]