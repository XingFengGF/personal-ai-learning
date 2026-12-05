"""Default PyJWT token decoder implementing the kernel TokenDecoder contract."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import jwt

from app.kernel.contracts.auth import TokenClaims, TokenDecoder
from app.kernel.errors import Unauthorized


class JWTTokenDecoder(TokenDecoder):
    """Decode HS*/RS* JWTs with mandatory expiry.

    The payload keys are ``user_id`` (falling back to ``sub``), ``space_id`` and
    ``role``, matching project book 8.6.
    """

    def __init__(
        self,
        secret: str,
        algorithm: str = "HS256",
        *,
        leeway_seconds: int = 0,
    ) -> None:
        if not secret:
            raise ValueError("jwt_secret 不能为空")
        if algorithm.lower() == "none":
            raise ValueError("不允许 alg=none")
        self._secret = secret
        self._algorithm = algorithm
        self._leeway_seconds = max(0, leeway_seconds)

    def decode(self, token: str) -> TokenClaims:
        if not token or not token.strip():
            raise Unauthorized("missing_token", "缺少访问令牌")
        try:
            payload: dict[str, Any] = jwt.decode(
                token,
                self._secret,
                algorithms=[self._algorithm],
                options={"require": ["exp"], "verify_exp": True},
                leeway=self._leeway_seconds,
            )
        except jwt.ExpiredSignatureError as exc:
            raise Unauthorized("token_expired", "访问令牌已过期") from exc
        except jwt.PyJWTError as exc:
            raise Unauthorized("invalid_token", "访问令牌无效") from exc

        user_id = self._as_uuid(payload.get("user_id") or payload.get("sub"))
        space_id = self._as_uuid(payload.get("space_id"))
        role = payload.get("role") or "member"
        if not isinstance(role, str) or not role:
            raise Unauthorized("invalid_token", "访问令牌角色字段无效")
        return TokenClaims(
            user_id=user_id,
            space_id=space_id,
            role=role,
            payload=payload,
        )

    @staticmethod
    def _as_uuid(value: Any) -> UUID | None:
        if value is None or value == "":
            return None
        try:
            return UUID(str(value))
        except (ValueError, TypeError, AttributeError) as exc:
            raise Unauthorized("invalid_token", "访问令牌中的 UUID 无效") from exc