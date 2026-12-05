"""Token decoding contract used by the HTTP middleware."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID


@dataclass(frozen=True, slots=True)
class TokenClaims:
    user_id: UUID | None
    space_id: UUID | None
    role: str
    payload: dict[str, Any] = field(default_factory=dict)


class TokenDecoder(ABC):
    """Decode a bearer token into identity claims without touching the DB."""

    @abstractmethod
    def decode(self, token: str) -> TokenClaims:
        """Decode and validate the token, raising ``Unauthorized`` on failure."""