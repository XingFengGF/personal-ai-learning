"""LLM gateway contract (project book 7.1).

Only ``app/adapters`` may import a vendor SDK. Every business module calls this
contract through ``ctx.get_service(LLMClient)``.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import Any

from app.kernel.contracts.context import RequestContext


class TaskType(str, Enum):
    TUTOR_MAIN = "tutor_main"
    TUTOR_ECONOMY = "tutor_economy"
    TUTOR_QUALITY = "tutor_quality"
    QUESTION_GEN = "question_gen"
    QUESTION_VALIDATE = "question_validate"
    CLASSIFY = "classify"
    SUMMARIZE = "summarize"
    EMBED = "embed"


class CachePolicy(str, Enum):
    NONE = "none"
    EXACT = "exact"
    SEMANTIC = "semantic"


class CostClass(str, Enum):
    TEXT = "text"
    VISION = "vision"
    EMBEDDING = "embedding"
    PARSE = "parse"


class EmbedPurpose(str, Enum):
    DOCUMENT = "document"
    QUERY = "query"


@dataclass(frozen=True, slots=True)
class Message:
    role: str
    content: str


@dataclass(frozen=True, slots=True)
class LLMResponse:
    """Normalized gateway response, including cost and fallback provenance."""

    content: str
    model: str
    provider: str | None
    input_tokens: int
    output_tokens: int
    latency_ms: int
    finish_reason: str
    cached: bool = False
    cost_credits: float | None = None
    fallback_from: str | None = None


class LLMClient(ABC):
    """全局唯一 LLM 调用出口，禁止业务模块直连供应商。"""

    @abstractmethod
    async def chat(
        self,
        ctx: RequestContext,
        messages: list[Message],
        *,
        task_type: TaskType,
        temperature: float | None = None,
        max_tokens: int | None = None,
        json_schema: dict[str, Any] | None = None,
        cache_policy: CachePolicy = CachePolicy.NONE,
        cost_class: CostClass = CostClass.TEXT,
    ) -> LLMResponse:
        """Call the gateway chat endpoint; cache keys must include space_id."""

    @abstractmethod
    async def embed(
        self,
        ctx: RequestContext,
        texts: list[str],
        *,
        purpose: EmbedPurpose,
    ) -> list[list[float]]:
        """Call the cloud embedding endpoint in batches of at most 100 texts."""