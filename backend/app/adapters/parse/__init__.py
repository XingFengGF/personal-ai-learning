"""Parse adapters: protocol, local parsers and cloud placeholders.

Business modules import only this package (``app.adapters.parse``); vendor SDKs
never appear outside ``app/adapters/``.

Local-first layering:

* :class:`TextPassthroughProvider` — plain text / Markdown (``text_passthrough``)
* :class:`LocalDocumentProvider` — PDF / DOCX, in-process (``local_document``)
* :class:`HttpJsonParseProvider` — configured cloud channels (disabled by default)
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
from app.adapters.parse.local_document import (
    LOCAL_DOCUMENT_CHANNEL,
    SUPPORTED_MIMES,
    LocalDocumentProvider,
    parse_docx_bytes,
    parse_pdf_bytes,
    supported_document_mime,
)
from app.adapters.parse.registry import (
    LOCAL_DOCUMENT_ADAPTER,
    LOCAL_TEXT_ADAPTER,
    LOCAL_TEXT_CHANNEL,
    ParseProviderRegistry,
)
from app.adapters.parse.text_passthrough import TextPassthroughProvider

__all__ = [
    "LOCAL_DOCUMENT_ADAPTER",
    "LOCAL_DOCUMENT_CHANNEL",
    "LOCAL_TEXT_ADAPTER",
    "LOCAL_TEXT_CHANNEL",
    "SUPPORTED_MIMES",
    "HttpJsonParseProvider",
    "LocalDocumentProvider",
    "ParsePollResult",
    "ParsePollStatus",
    "ParseProvider",
    "ParseProviderRegistry",
    "ParseSource",
    "ProviderDisabled",
    "TextPassthroughProvider",
    "is_text_source",
    "parse_docx_bytes",
    "parse_pdf_bytes",
    "supported_document_mime",
]
