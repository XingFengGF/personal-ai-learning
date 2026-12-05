"""Local text passthrough provider.

This is not AI parsing: UTF-8 text / Markdown is split into paragraphs so the
rest of the pipeline (chunking, retrieval) can be exercised end-to-end without
any cloud dependency. It is the default/test channel and the only provider that
is allowed to read a source without a PII scrub gate, because it never leaves
the machine (``external = False``).

It also doubles as the reference implementation of :class:`ParseProvider`.
"""

from __future__ import annotations

import hashlib
import re
from collections import OrderedDict
from typing import Any

from app.adapters.parse.base import (
    ParsePollResult,
    ParseProvider,
    ParseSource,
    ProviderDisabled,
)

_MAX_BUFFERED_SOURCES = 256
_PAGE_BREAK = "\f"
_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+")


class TextPassthroughProvider(ParseProvider):
    """Split plain text into paragraph nodes with page numbers.

    The in-memory buffer only maps an external id back to the submitted source
    for the synchronous submit→poll window. A worker restart re-submits a queued
    task, so durability does not depend on this buffer (the database is the only
    source of truth, per project book 7.2).
    """

    channel = "text_passthrough"
    external = False

    def __init__(self) -> None:
        self._buffered: OrderedDict[str, ParseSource] = OrderedDict()

    # ------------------------------------------------------------------ budget
    def estimate_credits(self, source: ParseSource, channel_conf: dict[str, Any]) -> float:
        return 0.0

    # ------------------------------------------------------------------ submit
    def submit(self, source: ParseSource, channel_conf: dict[str, Any]) -> str:
        if source.text is None:
            raise ProviderDisabled(
                self.channel,
                "text_passthrough 只接受文本来源；二进制文件请配置云解析通道",
            )
        external_task_id = "txt-" + hashlib.sha256(
            f"{source.source_id}:{source.sha256}:{len(source.text)}".encode("utf-8")
        ).hexdigest()[:32]
        self._buffered[external_task_id] = source
        self._buffered.move_to_end(external_task_id)
        while len(self._buffered) > _MAX_BUFFERED_SOURCES:
            self._buffered.popitem(last=False)
        return external_task_id

    # -------------------------------------------------------------------- poll
    def poll(self, external_task_id: str) -> ParsePollResult:
        source = self._buffered.get(external_task_id)
        if source is None:
            # Unknown id after a restart: report a retryable failure so the
            # pipeline re-submits instead of hanging forever.
            return ParsePollResult(
                status="failed",
                error="unknown_text_task: 本地通道缓冲已失效，需要重新提交",
            )
        payload = self.parse_text(source)
        return ParsePollResult(
            status="succeeded",
            payload=payload,
            confidence=1.0,
            cost_credits=0.0,
        )

    # ------------------------------------------------------------------ helper
    def parse_text(self, source: ParseSource) -> dict[str, Any]:
        """Split ``source.text`` into nodes; exposed for unit testing."""

        text = (source.text or "").replace("\r\n", "\n").replace("\r", "\n")
        pages = text.split(_PAGE_BREAK)
        nodes: list[dict[str, Any]] = []
        page_bboxes: list[dict[str, Any]] = []
        block_index = 0
        for page_index, page_text in enumerate(pages, start=1):
            blocks = _split_blocks(page_text)
            if not blocks:
                continue
            page_bboxes.append({"page": page_index})
            for block in blocks:
                node_type = "text"
                content = block.strip("\n")
                heading = _HEADING_RE.match(content)
                if heading:
                    node_type = "heading"
                    content = _HEADING_RE.sub("", content, count=1).strip()
                elif content.lstrip().startswith("```"):
                    node_type = "code"
                elif _looks_like_math(content):
                    node_type = "latex_heavy"
                if not content.strip():
                    continue
                node_id = hashlib.sha256(
                    f"{page_index}:{block_index}:{content}".encode("utf-8")
                ).hexdigest()[:24]
                nodes.append(
                    {
                        "node_id": node_id,
                        "node_type": node_type,
                        "content": content,
                        "page_no": page_index,
                        "source_page": page_index,
                        "source_bbox": None,
                        "metadata": {"block_index": block_index},
                    }
                )
                block_index += 1
        return {"nodes": nodes, "page_bboxes": page_bboxes, "page_count": len(pages)}


def _split_blocks(page_text: str) -> list[str]:
    """Split one page into blocks on blank lines, keeping code fences intact."""

    if not page_text.strip():
        return []
    blocks: list[str] = []
    current: list[str] = []
    in_fence = False
    for line in page_text.split("\n"):
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        if not in_fence and not line.strip() and current:
            blocks.append("\n".join(current))
            current = []
            continue
        current.append(line)
    if current:
        blocks.append("\n".join(current))
    return [block for block in blocks if block.strip()]


def _looks_like_math(content: str) -> bool:
    """Cheap heuristic used only for chunk typing, never for routing."""

    math_markers = ("$$", "\\frac", "\\sqrt", "\\begin{", "\\(\\")
    if any(marker in content for marker in math_markers):
        return True
    return content.count("$") >= 2