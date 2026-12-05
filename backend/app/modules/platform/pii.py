"""PII scrubbing gate (12.4 / CONTRACTS §13).

Hard rule: any body that leaves the machine goes through :meth:`scrub` first and
the caller asserts ``pii_found`` handling before egress. The persisted mapping
table keeps only ``sha256(type:value)`` plus a placeholder — never plaintext.
"""

from __future__ import annotations

import hashlib
import logging
import re
from typing import Any
from uuid import UUID

from app.kernel.contracts.context import RequestContext
from app.kernel.db.database import Database
from app.modules.platform.contracts import PiiScrubber, ScrubResult
from app.modules.platform.models import PiiMapping

logger = logging.getLogger(__name__)

# 规则表与 tutor / ingestion 共用同一份（app/adapters/pii/rules.py）。
# 2026-12-05 复核发现这里原本与 tutor 各有一套、且两边互缺规则；现在只保留
# 共享实现，避免「同一条文本走不同链路脱敏结果不一致」。
from app.adapters.pii.rules import (  # noqa: E402 - 放在常量区便于阅读
    DETECTORS,
    EMAIL_RE,
    ID_CARD_RE,
    NAME_RE,
    PHONE_RE,
    is_false_positive,
)

ENTITY_TYPES = tuple(dict.fromkeys(item[0] for item in DETECTORS))


def _entity_hash(entity_type: str, value: str) -> str:
    return hashlib.sha256(f"{entity_type}:{value}".encode("utf-8")).hexdigest()


class RegexPiiScrubber(PiiScrubber):
    """Stable-placeholder scrubber with an optional DB mapping mirror.

    Placeholders are assigned per ``(space, entity_hash)`` so the same phone
    number becomes the same ``[[PHONE_n]]`` across calls, which keeps LLM prompts
    coherent. The plaintext side of the mapping lives only in this process.
    """

    def __init__(self, db: Database | None = None) -> None:
        self._db = db
        self._placeholder_by_hash: dict[tuple[str, str], str] = {}
        self._plaintext_by_placeholder: dict[tuple[str, str], str] = {}
        self._counters: dict[tuple[str, str], int] = {}
        self._pending_rows: dict[tuple[str, str, str], dict[str, Any]] = {}

    # -- contract ---------------------------------------------------------
    def scrub(self, ctx: RequestContext, text: str) -> ScrubResult:
        if not text:
            return ScrubResult(text=text, pii_found=False, mapping_count=0)
        space_key = self._space_key(ctx.space_id)
        pii_found = False
        used: set[str] = set()
        scrubbed = text
        for entity_type, pattern, group in DETECTORS:
            def _replace(match: re.Match[str], _type: str = entity_type) -> str:
                nonlocal pii_found
                raw = match.group(group)
                if not raw or is_false_positive(_type, raw):
                    return match.group(0)
                pii_found = True
                placeholder = self._placeholder_for(
                    space_key,
                    ctx.space_id,
                    _type,
                    raw,
                )
                used.add(placeholder)
                if group == 0:
                    return placeholder
                start = match.start(group) - match.start(0)
                end = match.end(group) - match.start(0)
                whole = match.group(0)
                return f"{whole[:start]}{placeholder}{whole[end:]}"

            scrubbed = pattern.sub(_replace, scrubbed)
        return ScrubResult(
            text=scrubbed,
            pii_found=pii_found,
            mapping_count=len(used),
        )

    def restore(self, ctx: RequestContext, text: str) -> str:
        if not text:
            return text
        space_key = self._space_key(ctx.space_id)
        restored = text
        for (key, placeholder), plaintext in self._plaintext_by_placeholder.items():
            if key != space_key:
                continue
            restored = restored.replace(placeholder, plaintext)
        return restored

    # -- persistence ------------------------------------------------------
    async def flush(self, ctx: RequestContext) -> int:
        """Persist queued hashed mappings; returns the number of inserted rows.

        Called from the ``/pii/scrub`` route and after tool invocations. The sync
        :meth:`scrub` contract cannot await, so inserts are queued and drained
        here (no DB context ⇒ nothing to persist).
        """

        if self._db is None or not self._pending_rows:
            return 0
        queued = list(self._pending_rows.values())
        self._pending_rows.clear()
        inserted = 0
        async with self._db.session() as session:
            for row in queued:
                existing = await session.scalar(
                    _select_mapping(
                        row["space_id"],
                        row["entity_hash"],
                        row["placeholder"],
                    )
                )
                if existing is not None:
                    continue
                session.add(
                    PiiMapping(
                        space_id=row["space_id"],
                        entity_hash=row["entity_hash"],
                        entity_type=row["entity_type"],
                        placeholder=row["placeholder"],
                    )
                )
                inserted += 1
        return inserted

    def drain_placeholder_rows(self, space_id: UUID | None = None) -> list[dict[str, Any]]:
        """Test/debug helper: rows queued for persistence (no plaintext)."""

        rows = list(self._pending_rows.values())
        if space_id is not None:
            rows = [row for row in rows if row["space_id"] == space_id]
        return rows

    # -- internals --------------------------------------------------------
    def _placeholder_for(
        self,
        space_key: str,
        space_id: UUID | None,
        entity_type: str,
        raw: str,
    ) -> str:
        digest = _entity_hash(entity_type, raw)
        memory_key = (space_key, digest)
        existing = self._placeholder_by_hash.get(memory_key)
        if existing is not None:
            return existing
        counter_key = (space_key, entity_type)
        counter = self._counters.get(counter_key, 0) + 1
        self._counters[counter_key] = counter
        placeholder = f"[[{entity_type}_{counter}]]"
        self._placeholder_by_hash[memory_key] = placeholder
        self._plaintext_by_placeholder[(space_key, placeholder)] = raw
        self._pending_rows[(space_key, digest, placeholder)] = {
            "space_id": space_id,
            "entity_hash": digest,
            "entity_type": entity_type,
            "placeholder": placeholder,
        }
        return placeholder

    @staticmethod
    def _space_key(space_id: UUID | None) -> str:
        return "" if space_id is None else str(space_id)


def _select_mapping(space_id: UUID | None, entity_hash: str, placeholder: str) -> Any:
    """Build a lightweight existence probe (avoids importing select at module top)."""

    from sqlalchemy import select

    statement = select(PiiMapping.id).where(
        PiiMapping.entity_hash == entity_hash,
        PiiMapping.placeholder == placeholder,
    )
    if space_id is None:
        return statement.where(PiiMapping.space_id.is_(None))
    return statement.where(PiiMapping.space_id == space_id)


__all__ = [
    "DETECTORS",
    "ENTITY_TYPES",
    "ID_CARD_RE",
    "EMAIL_RE",
    "NAME_RE",
    "PHONE_RE",
    "RegexPiiScrubber",
    "_entity_hash",
]