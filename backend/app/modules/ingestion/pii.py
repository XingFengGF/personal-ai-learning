"""PII hard gate in front of every external parse call.

The platform module provides the ``PiiScrubber`` implementation (local regex +
NER); ingestion resolves it lazily so the module still imports when platform is
absent (isolated unit tests). The gate is fail-closed:

* external egress without a scrubber is refused unless the space explicitly set
  ``pii_policy.allow_external_raw=true`` (default false);
* a scrub result that explicitly says ``pii_scrubbed=False`` is refused;
* the text handed to an adapter is always the scrubbed text when raw egress is
  not allowed — a ``ProviderDisabled``/exception path never falls back to raw.

Only counts are logged (``pii_scrub_logs``); never plaintext or mappings.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Protocol

from app.kernel.contracts.context import RequestContext
from app.modules.ingestion.state import PiiScrubRequired

logger = logging.getLogger(__name__)


class ScrubberLike(Protocol):
    def scrub(self, ctx: RequestContext, text: str) -> Any: ...

    def restore(self, ctx: RequestContext, text: str) -> str: ...


@dataclass(frozen=True, slots=True)
class ScrubOutcome:
    text: str
    scrubbed: bool
    pii_found: bool
    entity_count: int
    policy: str
    #: True only when configuration explicitly allowed raw external egress.
    raw_allowed: bool = False
    note: str | None = None


class PiiGate:
    """Resolve and apply the platform scrubber for one parse submission."""

    def __init__(
        self,
        *,
        scrubber: ScrubberLike | None = None,
        resolver: Any = None,
    ) -> None:
        self._scrubber = scrubber
        self._resolver = resolver

    def _get_scrubber(self) -> ScrubberLike | None:
        if self._scrubber is not None:
            return self._scrubber
        if self._resolver is not None:
            try:
                return self._resolver()
            except Exception:  # noqa: BLE001 - missing service degrades to fail-closed
                logger.warning("PiiScrubber 解析失败，按缺失处理", exc_info=True)
                return None
        return None

    def scrub(
        self,
        ctx: RequestContext,
        text: str,
        *,
        allow_external_raw: bool,
        policy_name: str,
    ) -> ScrubOutcome:
        """Return the text that may be sent out; raise when scrubbing failed."""

        if not text:
            return ScrubOutcome(
                text=text,
                scrubbed=False,
                pii_found=False,
                entity_count=0,
                policy=policy_name,
            )

        scrubber = self._get_scrubber()
        if scrubber is None:
            if allow_external_raw:
                return ScrubOutcome(
                    text=text,
                    scrubbed=False,
                    pii_found=False,
                    entity_count=0,
                    policy="allow_external_raw",
                    raw_allowed=True,
                    note="scrubber_unavailable_explicit_raw_exception",
                )
            raise PiiScrubRequired(
                "pii_scrub_required",
                "外发前必须完成 PII 脱敏：PiiScrubber 未注册，已拒绝外发",
                details={"policy": policy_name},
            )

        try:
            result = scrubber.scrub(ctx, text)
        except Exception as exc:  # noqa: BLE001 - fail closed, never send raw
            raise PiiScrubRequired(
                "pii_scrub_failed",
                "PII 脱敏执行失败，已拒绝外发",
                details={"policy": policy_name, "error": str(exc)[:200]},
            ) from exc

        scrubbed_text = _result_text(result, text)
        pii_found = bool(getattr(result, "pii_found", False))
        explicit_flag = getattr(result, "pii_scrubbed", None)
        mapping_count = getattr(result, "mapping_count", None)
        if mapping_count is None:
            mapping_count = getattr(result, "entity_count", None)
        try:
            entity_count = int(mapping_count or 0)
        except (TypeError, ValueError):
            entity_count = 0
        if entity_count == 0 and pii_found:
            entity_count = 1
        scrubbed = True if explicit_flag is None else bool(explicit_flag)
        if explicit_flag is None and pii_found and scrubbed_text == text:
            # A scrubber that reports PII but returns the original text cannot be
            # trusted to have masked it; fail closed instead of egressing raw.
            scrubbed = False

        if not scrubbed and not allow_external_raw:
            raise PiiScrubRequired(
                "pii_scrubbed_required",
                "PII 脱敏结果标记为未脱敏，已拒绝外发",
                details={"policy": policy_name, "entity_count": entity_count},
            )

        if allow_external_raw and not scrubbed:
            return ScrubOutcome(
                text=scrubbed_text,
                scrubbed=False,
                pii_found=pii_found,
                entity_count=entity_count,
                policy="allow_external_raw",
                raw_allowed=True,
            )

        return ScrubOutcome(
            text=scrubbed_text,
            scrubbed=scrubbed,
            pii_found=pii_found,
            entity_count=entity_count,
            policy=policy_name,
        )

    def restore(self, ctx: RequestContext, text: str) -> str:
        """Best-effort restore before persisting; never fail the parse on it."""

        scrubber = self._get_scrubber()
        if scrubber is None or not text:
            return text
        try:
            restored = scrubber.restore(ctx, text)
        except Exception:  # noqa: BLE001 - persistence keeps the parsed text
            logger.warning("PII 还原失败，保留解析文本", exc_info=True)
            return text
        return restored if isinstance(restored, str) else text


def _result_text(result: Any, fallback: str) -> str:
    for attribute in ("text", "scrubbed_text", "content"):
        value = getattr(result, attribute, None)
        if isinstance(value, str):
            return value
    if isinstance(result, str):
        return result
    return fallback