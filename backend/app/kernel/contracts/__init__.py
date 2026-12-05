"""Stable cross-module contracts.

Business modules may import ``app.modules.<other>.contracts`` but never another
module's internal ``api``/``models``/``service``/``schemas`` packages. Everything
shared globally lives here and is implemented by exactly one owner module.
"""

from app.kernel.contracts.auth import TokenClaims, TokenDecoder
from app.kernel.contracts.config import (
    ConfigRegistryProtocol,
    KillSwitchLevel,
    ToolCallRequest,
    ToolExecutor,
    ToolPolicy,
    ToolResult,
    kill_switch_key,
)
from app.kernel.contracts.context import (
    RequestContext,
    current_context,
    get_context,
    get_optional_context,
    reset_context,
    set_context,
)
from app.kernel.contracts.document import (
    DocumentParser,
    DocNode,
    ParsedDocument,
    SourceRef,
)
from app.kernel.contracts.estimator import (
    CognitiveStateEstimator,
    MasteryLevel,
    UserKnowledgeState,
)
from app.kernel.contracts.evidence import (
    E6_SUBJECTIVE_WEIGHT,
    EVIDENCE_WEIGHTS,
    EVIDENCE_WEIGHTS_BY_CODE,
    INDEPENDENT_EVIDENCE_TYPES,
    AttemptEventIn,
    AttemptEventOut,
    EvidenceEventStore,
    EvidenceType,
    HintLevel,
    WeightSource,
    evidence_weight_for,
)
from app.kernel.contracts.llm import (
    CachePolicy,
    CostClass,
    EmbedPurpose,
    LLMClient,
    LLMResponse,
    Message,
    TaskType,
)
from app.kernel.contracts.retrieval import (
    RetrievalFilters,
    RetrievalScope,
    RetrievalService,
    RetrievedChunk,
)
from app.kernel.contracts.scheduler import (
    CapacityLedgerEntry,
    DailyCapacity,
    ReviewCandidate,
    ReviewSchedule,
    ReviewScheduler,
    SchedulerKernel,
)
from app.kernel.contracts.selector import (
    QuestionCandidate,
    QuestionSelector,
    SelectedQuestion,
    SelectionLimits,
)

__all__ = [
    "AttemptEventIn",
    "AttemptEventOut",
    "CachePolicy",
    "CapacityLedgerEntry",
    "CognitiveStateEstimator",
    "ConfigRegistryProtocol",
    "CostClass",
    "DailyCapacity",
    "DocNode",
    "DocumentParser",
    "E6_SUBJECTIVE_WEIGHT",
    "EVIDENCE_WEIGHTS",
    "EVIDENCE_WEIGHTS_BY_CODE",
    "EmbedPurpose",
    "EvidenceEventStore",
    "EvidenceType",
    "HintLevel",
    "INDEPENDENT_EVIDENCE_TYPES",
    "KillSwitchLevel",
    "LLMClient",
    "LLMResponse",
    "MasteryLevel",
    "Message",
    "ParsedDocument",
    "QuestionCandidate",
    "QuestionSelector",
    "RequestContext",
    "RetrievalFilters",
    "RetrievalScope",
    "RetrievalService",
    "RetrievedChunk",
    "ReviewCandidate",
    "ReviewSchedule",
    "ReviewScheduler",
    "SchedulerKernel",
    "SelectedQuestion",
    "SelectionLimits",
    "SourceRef",
    "TaskType",
    "TokenClaims",
    "TokenDecoder",
    "ToolCallRequest",
    "ToolExecutor",
    "ToolPolicy",
    "ToolResult",
    "UserKnowledgeState",
    "WeightSource",
    "current_context",
    "evidence_weight_for",
    "get_context",
    "get_optional_context",
    "kill_switch_key",
    "reset_context",
    "set_context",
]