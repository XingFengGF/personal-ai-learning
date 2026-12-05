"""Page-level classification: ``text / scan / photo / mixed`` (P0-11 / K-20).

Project book 7.2 step ``[0]`` classifies a source locally before routing. The
book's suggested implementation (PyMuPDF text-layer density) conflicts with
appendix D, which forbids local PDF/OCR libraries inside business modules, so
this classifier is **pure metadata + magic bytes + configuration**, no new
dependency:

1. an explicit ``metadata.page_type`` wins (caller override / operator fix);
2. an explicit multi-page hint (``metadata.page_types``) collapses to ``mixed``;
3. text sources (``text/*``, markdown, json, …) are ``text``;
4. the file header decides the container (``%PDF`` / ``\\x89PNG`` / ``\\xff\\xd8\\xff``);
5. configured filename hints refine the guess (``scan`` / ``photo`` / ``digital``);
6. configured mime defaults per format, then the rules' ``default``.

Every mapping lives in ``config_registry.parse_page_type`` (defaults in
``defaults.json``); the code only knows the four page-type tokens and the magic
signatures — which is what makes the routing table configurable per space.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from app.adapters.parse import is_text_source
from app.modules.ingestion.options import merged_section

PAGE_TYPE_TEXT = "text"
PAGE_TYPE_SCAN = "scan"
PAGE_TYPE_PHOTO = "photo"
PAGE_TYPE_MIXED = "mixed"

PAGE_TYPES: tuple[str, ...] = (
    PAGE_TYPE_TEXT,
    PAGE_TYPE_SCAN,
    PAGE_TYPE_PHOTO,
    PAGE_TYPE_MIXED,
)

#: Container signatures. Kept short and dependency-free: enough to catch a
#: mislabelled upload (a PNG announced as ``application/pdf``) before egress.
MAGIC_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"%PDF", "pdf"),
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"\xff\xd8\xff", "jpeg"),
)

_MAGIC_HEAD_BYTES = 16

DEFAULT_PAGE_TYPE_RULES: dict[str, Any] = {
    "default": PAGE_TYPE_MIXED,
    "allowed": list(PAGE_TYPES),
    "mime_defaults": {
        "application/pdf": PAGE_TYPE_SCAN,
        "image/png": PAGE_TYPE_PHOTO,
        "image/jpeg": PAGE_TYPE_PHOTO,
        "image/jpg": PAGE_TYPE_PHOTO,
    },
    "mime_prefix_defaults": {"text/": PAGE_TYPE_TEXT, "image/": PAGE_TYPE_PHOTO},
    "format_defaults": {"pdf": PAGE_TYPE_SCAN, "png": PAGE_TYPE_PHOTO, "jpeg": PAGE_TYPE_PHOTO},
    "filename_hints": {
        "scan": PAGE_TYPE_SCAN,
        "扫描": PAGE_TYPE_SCAN,
        "ocr": PAGE_TYPE_SCAN,
        "拍照": PAGE_TYPE_PHOTO,
        "手机": PAGE_TYPE_PHOTO,
        "photo": PAGE_TYPE_PHOTO,
        "screenshot": PAGE_TYPE_PHOTO,
        "截图": PAGE_TYPE_PHOTO,
        "digital": PAGE_TYPE_TEXT,
        "电子": PAGE_TYPE_TEXT,
        "文字版": PAGE_TYPE_TEXT,
    },
}


def page_type_rules(config: Any, space_id: UUID | str | None) -> dict[str, Any]:
    """Effective ``parse_page_type`` rules (defaults merged with space override)."""

    rules = merged_section(config, space_id, "parse_page_type", DEFAULT_PAGE_TYPE_RULES)
    allowed = rules.get("allowed")
    if not isinstance(allowed, (list, tuple)) or not allowed:
        rules["allowed"] = list(PAGE_TYPES)
    for key in ("mime_defaults", "mime_prefix_defaults", "format_defaults", "filename_hints"):
        value = rules.get(key)
        if not isinstance(value, dict):
            rules[key] = dict(DEFAULT_PAGE_TYPE_RULES[key])
    if not isinstance(rules.get("default"), str) or not rules["default"]:
        rules["default"] = PAGE_TYPE_MIXED
    return rules


def detect_format(head: bytes | bytearray | memoryview | None) -> str | None:
    """Return ``pdf`` / ``png`` / ``jpeg`` from the first bytes, else ``None``."""

    if not head:
        return None
    prefix = bytes(head[:_MAGIC_HEAD_BYTES])
    for signature, name in MAGIC_SIGNATURES:
        if prefix.startswith(signature):
            return name
    return None


def _allowed(rules: dict[str, Any]) -> set[str]:
    return {str(item) for item in rules.get("allowed") or PAGE_TYPES}


def _mime_default(mime: str, rules: dict[str, Any]) -> str | None:
    normalized = str(mime or "").strip().lower().split(";", 1)[0].strip()
    if not normalized:
        return None
    exact = rules.get("mime_defaults") or {}
    if isinstance(exact, dict) and isinstance(exact.get(normalized), str):
        return exact[normalized]
    prefixes = rules.get("mime_prefix_defaults") or {}
    if isinstance(prefixes, dict):
        for prefix, page_type in prefixes.items():
            if isinstance(prefix, str) and normalized.startswith(prefix.lower()):
                if isinstance(page_type, str) and page_type:
                    return page_type
    return None


def _filename_hint(name: str, rules: dict[str, Any]) -> str | None:
    lowered = str(name or "").lower()
    if not lowered:
        return None
    hints = rules.get("filename_hints") or {}
    if not isinstance(hints, dict):
        return None
    for needle, page_type in hints.items():
        if isinstance(needle, str) and needle and needle.lower() in lowered:
            if isinstance(page_type, str) and page_type:
                return page_type
    return None


def classify_page_type(
    *,
    mime: str = "",
    name: str = "",
    head: bytes | bytearray | memoryview | None = None,
    metadata: dict[str, Any] | None = None,
    rules: dict[str, Any] | None = None,
) -> str:
    """Classify one source into a configured page type (never raises)."""

    active = rules if isinstance(rules, dict) else DEFAULT_PAGE_TYPE_RULES
    allowed = _allowed(active)
    meta = metadata if isinstance(metadata, dict) else {}

    explicit = meta.get("page_type")
    if isinstance(explicit, str) and explicit in allowed:
        return explicit

    declared = meta.get("page_types")
    if isinstance(declared, (list, tuple, set)):
        distinct = {str(item) for item in declared if str(item) in allowed}
        if len(distinct) > 1:
            return PAGE_TYPE_MIXED
        if len(distinct) == 1:
            return next(iter(distinct))

    if is_text_source(mime, name):
        return PAGE_TYPE_TEXT

    hint = _filename_hint(name, active)
    if hint in allowed:
        return hint

    detected = detect_format(head)
    if detected is not None:
        format_defaults = active.get("format_defaults") or {}
        value = format_defaults.get(detected) if isinstance(format_defaults, dict) else None
        if isinstance(value, str) and value in allowed:
            return value

    mime_default = _mime_default(mime, active)
    if mime_default in allowed:
        return mime_default

    fallback = active.get("default")
    return fallback if isinstance(fallback, str) and fallback in allowed else PAGE_TYPE_MIXED


__all__ = [
    "DEFAULT_PAGE_TYPE_RULES",
    "MAGIC_SIGNATURES",
    "PAGE_TYPES",
    "PAGE_TYPE_MIXED",
    "PAGE_TYPE_PHOTO",
    "PAGE_TYPE_SCAN",
    "PAGE_TYPE_TEXT",
    "classify_page_type",
    "detect_format",
    "page_type_rules",
]