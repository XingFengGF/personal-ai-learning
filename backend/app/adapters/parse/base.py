"""Parse provider protocol and shared value objects.

Cloud document parsing is asynchronous: a provider accepts a source, returns an
external task id, and is polled until a terminal result is available. The kernel
contract (``app.kernel.contracts.document``) only sees normalized ``DocNode``
objects, so providers exchange a small JSON-friendly payload here.

Providers live under ``app/adapters/`` on purpose: business modules must never
import a vendor SDK. The only network client allowed here is ``httpx`` (imported
lazily), and a disabled provider is never instantiated at all.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable

BBox = tuple[float, float, float, float]

#: Terminal / intermediate states reported by an external parse task.
ParsePollStatus = Literal["pending", "succeeded", "failed", "cancelled"]


class ProviderDisabled(RuntimeError):
    """Raised when a channel has no enabled/configured provider.

    The pipeline turns this into a terminal ``provider_disabled`` task failure
    instead of attempting any network call.
    """

    def __init__(self, channel: str, reason: str, *, details: dict[str, Any] | None = None) -> None:
        self.channel = channel
        self.reason = reason
        self.details = details or {}
        super().__init__(f"解析通道 {channel!r} 不可用：{reason}")


@dataclass(frozen=True, slots=True)
class ParseSource:
    """Everything a provider needs about one immutable source object.

    ``text`` is the *already scrubbed* text for external providers. It is
    ``None`` for binary sources; providers that only support text must reject
    those explicitly.
    """

    source_type: str
    source_id: str
    name: str
    mime: str
    size_bytes: int
    sha256: str
    uri: str | None = None
    text: str | None = None
    page_count: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)
    #: Original bytes, only populated for *local* providers (they run in-process
    #: and never leave the machine). External providers receive ``text`` (already
    #: scrubbed) or the object-storage ``uri`` — never raw content.
    content: bytes | None = None


@dataclass(frozen=True, slots=True)
class ParsePollResult:
    """One poll result. Payload nodes use the normalized-adjacent shape below.

    ``payload["nodes"]`` entries accept::

        {"node_id"?, "node_type"?, "content", "page_no"?, "source_page"?,
         "source_bbox"?: [x0, y0, x1, y1], "metadata"?}
    """

    status: ParsePollStatus
    payload: dict[str, Any] = field(default_factory=dict)
    confidence: float | None = None
    cost_credits: float | None = None
    error: str | None = None
    retry_after_seconds: float | None = None


@runtime_checkable
class ParseProvider(Protocol):
    """A logical parse channel implementation.

    ``channel`` is the logical name from ``parse_routing`` (for example
    ``edu_mark_agent``); the concrete vendor mapping stays in configuration.
    ``external`` marks whether calling the provider leaves the machine and thus
    requires the PII hard gate.
    """

    channel: str
    external: bool

    def estimate_credits(self, source: ParseSource, channel_conf: dict[str, Any]) -> float:
        """Return a conservative pre-submit cost estimate (0 when unknown)."""

    def submit(self, source: ParseSource, channel_conf: dict[str, Any]) -> str:
        """Submit the source and return an external task id."""

    def poll(self, external_task_id: str) -> ParsePollResult:
        """Return the current state of an external task."""


def is_text_source(mime: str, name: str) -> bool:
    """Heuristic (non-AI) check for sources the local passthrough can read."""

    lowered_mime = (mime or "").lower()
    if lowered_mime.startswith("text/"):
        return True
    if lowered_mime in {
        "application/json",
        "application/xml",
        "application/x-yaml",
        "application/yaml",
        "application/markdown",
    }:
        return True
    lowered_name = (name or "").lower()
    return lowered_name.endswith(
        (".txt", ".md", ".markdown", ".rst", ".csv", ".json", ".yaml", ".yml", ".tex", ".log")
    )