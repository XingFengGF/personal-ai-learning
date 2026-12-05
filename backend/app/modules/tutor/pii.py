"""PII scrubbing for outbound LLM payloads (CONTRACTS §13, 项目书 14.3).

Hard rule: ``pii_scrubbed=FALSE`` must never leave the machine. The tutor module
prefers ``platform.PiiScrubber``; when that module is not loaded yet it falls
back to a deliberately **conservative** regex scrubber (phone / national ID /
email / bank card) and logs a warning. Either way the caller marks
``pii_scrubbed=True`` only after the scrubber actually ran, and the assertion
below refuses to send otherwise.

The fallback does not pretend to be a complete DLP solution: it covers the
direct identifiers that appear in Chinese study material; names and addresses
need the platform mapping table (V1 gap, tracked in the module README).
"""

from __future__ import annotations

import importlib
import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from app.adapters.pii.rules import RULES, scrub_with_labels
from app.kernel.contracts.context import RequestContext

logger = logging.getLogger(__name__)

_WARNED_FALLBACK = False


@dataclass(frozen=True, slots=True)
class ScrubOutcome:
    text: str
    pii_found: bool
    mapping_count: int


class ConservativePiiScrubber:
    """Built-in fallback implementing the platform ``PiiScrubber`` shape.

    规则来自 ``app/adapters/pii/rules.py`` 的共享规则表（与 platform 的
    ``RegexPiiScrubber`` 同源），因此两条链路对「什么算 PII」的判断一致；
    区别只在于占位符形态：这里用 ``[PII:TYPE]``，platform 用可还原的
    ``[[TYPE_n]]``。
    """

    #: 兼容旧接口：只关心「有哪些规则」的调用方仍可读。
    PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
        (entity_type, pattern) for entity_type, pattern, _group in RULES
    )

    def scrub(self, ctx: RequestContext, text: str) -> ScrubOutcome:
        if not text:
            return ScrubOutcome(text=text, pii_found=False, mapping_count=0)
        scrubbed, hits = scrub_with_labels(text)
        count = sum(hits.values())
        return ScrubOutcome(
            text=scrubbed,
            pii_found=count > 0,
            mapping_count=count,
        )

    def restore(self, ctx: RequestContext, text: str) -> str:
        """No reversible mapping is kept in-process; restore is a no-op."""

        return text


def load_platform_scrubber_contract() -> type | None:
    """Return ``platform.contracts.PiiScrubber`` when that module exists."""

    try:
        module = importlib.import_module("app.modules.platform.contracts")
    except Exception:  # noqa: BLE001 - module not built yet / import cycle
        return None
    contract = getattr(module, "PiiScrubber", None)
    return contract if isinstance(contract, type) else None


def resolve_scrubber(services: Any | None) -> Any:
    """Prefer the platform service; otherwise return the conservative fallback."""

    global _WARNED_FALLBACK
    contract = load_platform_scrubber_contract()
    if contract is not None and services is not None:
        try:
            return services.get(contract, requester="tutor")
        except Exception:  # noqa: BLE001 - ServiceNotFound and friends
            pass
    if not _WARNED_FALLBACK:
        logger.warning(
            "platform.PiiScrubber 未注册：tutor 使用内置保守脱敏（手机号/身份证/邮箱/银行卡），"
            "姓名与地址需 platform 脱敏表补齐"
        )
        _WARNED_FALLBACK = True
    return ConservativePiiScrubber()


def apply_scrubber(scrubber: Any, ctx: RequestContext, text: str) -> ScrubOutcome:
    """Run any PiiScrubber-shaped object and normalize its result."""

    if scrubber is None:
        scrubber = ConservativePiiScrubber()
    result = scrubber.scrub(ctx, text)
    if isinstance(result, ScrubOutcome):
        return result
    return ScrubOutcome(
        text=str(getattr(result, "text", text)),
        pii_found=bool(getattr(result, "pii_found", False)),
        mapping_count=int(getattr(result, "mapping_count", 0) or 0),
    )


def enforce_pii_policy(
    *,
    policy: Mapping[str, Any] | None,
    scrubbed: bool,
) -> bool:
    """Raise when policy requires scrubbing but the flag is false.

    ``scrubbed`` is only ever ``True`` after :func:`apply_scrubber` returned.
    """

    policy = policy or {}
    required = bool(policy.get("scrub_required", True)) or not bool(
        policy.get("allow_external_raw", False)
    )
    if required and not scrubbed:
        from app.kernel.errors import AppError

        raise AppError(
            code="pii_not_scrubbed",
            message="外发请求未通过 PII 脱敏，拒绝发送",
            status_code=403,
            details={"policy": dict(policy)},
        )
    return scrubbed


__all__ = [
    "ConservativePiiScrubber",
    "ScrubOutcome",
    "apply_scrubber",
    "enforce_pii_policy",
    "load_platform_scrubber_contract",
    "resolve_scrubber",
]