"""Parse adapters: protocol, text passthrough and cloud placeholders.

Business modules import only this package (``app.adapters.parse``); vendor SDKs
never appear outside ``app/adapters/``.
"""

from app.adapters.parse.base import (
    ParsePollResult,
    ParsePollStatus,
    ParseProvider,
    ParseSource,
    ProviderDisabled,
    is_text_source,
)
from app.adapters.parse.http_json import HttpJsonParseProvider
from app.adapters.parse.registry import (
    LOCAL_TEXT_ADAPTER,
    LOCAL_TEXT_CHANNEL,
    ParseProviderRegistry,
)
from app.adapters.parse.text_passthrough import TextPassthroughProvider

__all__ = [
    "LOCAL_TEXT_ADAPTER",
    "LOCAL_TEXT_CHANNEL",
    "HttpJsonParseProvider",
    "ParsePollResult",
    "ParsePollStatus",
    "ParseProvider",
    "ParseProviderRegistry",
    "ParseSource",
    "ProviderDisabled",
    "TextPassthroughProvider",
    "is_text_source",
]