"""Configuration and tool-execution contracts (project book 7.7 / 7.8)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Protocol, runtime_checkable
from uuid import UUID

from app.kernel.contracts.context import RequestContext


@runtime_checkable
class ConfigRegistryProtocol(Protocol):
    """Read-only contract for stage/config differences; never branch on stage."""

    def get(
        self,
        space_id: UUID | str | None,
        section: str,
        default: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Return the merged section for a space; never mutate the returned dict."""

    def get_version(self) -> int:
        """Return the current config version (1 second TTL semantics)."""

    def register_listener(self, fn: Callable[[int], None]) -> None:
        """Register a callback invoked after the observed version changes."""


class KillSwitchLevel(str, Enum):
    TOOL = "tool"
    AGENT = "agent"
    SPACE = "space"
    GLOBAL = "global"


def kill_switch_key(level: KillSwitchLevel, target: str | None = None) -> str:
    """Build one of the four kill-switch keys defined in project book 7.8."""

    if level is KillSwitchLevel.GLOBAL:
        return "killswitch.all_writes"
    if not target:
        raise ValueError(f"{level.value} kill switch 需要 target")
    if level is KillSwitchLevel.TOOL:
        return f"killswitch.tool.{target}"
    if level is KillSwitchLevel.AGENT:
        return f"killswitch.agent.{target}"
    return f"killswitch.space.{target}"


@dataclass(frozen=True, slots=True)
class ToolPolicy:
    """Policy row; ``space_id=None`` means the global default."""

    tool_name: str
    allowed_roles: tuple[str, ...]
    idempotency_key_template: str
    space_id: UUID | None = None
    requires_approval: bool = True
    budget_max_calls: int | None = None
    budget_max_tokens: int | None = None
    sandbox_required: bool = False
    external_api: bool = False
    max_cost_per_call: float | None = None
    enabled: bool = True

    def __post_init__(self) -> None:
        if self.external_api and (
            self.max_cost_per_call is None or self.max_cost_per_call <= 0
        ):
            raise ValueError(
                f"工具 {self.tool_name} 声明 external_api=True 时必须设置 max_cost_per_call"
            )


@dataclass(frozen=True, slots=True)
class ToolCallRequest:
    """An untrusted agent request; permission is decided by ToolExecutor."""

    tool_name: str
    intent: str
    args: dict[str, Any]
    agent_name: str
    workflow_id: UUID
    node_id: str
    deterministic_target_id: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ToolResult:
    allowed: bool
    requires_approval: bool
    idempotency_key: str
    result: Any = None
    error_code: str | None = None
    error_message: str | None = None
    approval_ticket_id: UUID | None = None
    from_cache: bool = False


class ToolExecutor(ABC):
    """The only write gate for agents; checks kill switches on every invoke."""

    @abstractmethod
    async def invoke(
        self,
        ctx: RequestContext,
        call: ToolCallRequest,
    ) -> ToolResult:
        """Check policy, approval, budget, idempotency and kill switches, then run."""