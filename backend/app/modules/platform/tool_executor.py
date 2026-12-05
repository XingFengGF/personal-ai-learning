"""The only write gate for agents: policy → budget → approval → idempotency.

Fixed check order (CONTRACTS §8 / DOMAIN_MAP §8.4):

1. kill switch — ``tool`` → ``agent`` → ``space`` → ``global``; read **directly**
   on every invoke (optional Redis mirror → memory mirror → ``ConfigRegistry.get``),
   never cached.
2. ``tool_policies`` row exists.
3. ``enabled``.
4. role allowed.
5. ``external_api`` must declare ``max_cost_per_call`` (also enforced by
   :class:`~app.kernel.contracts.config.ToolPolicy.__post_init__`).
6. per-day call budget.
7. per-day token budget (14.3 预算③) — the day's token total is aggregated from
   ``agent_tasks`` (see :mod:`app.modules.platform.tokens`).
8. approval — when required, no execution happens and a ticket is returned.
   A retry whose ticket is already **accepted** in ``pending_confirmations``
   resumes execution instead of pausing again (this is what makes
   ``POST /workflows/{id}/resume`` idempotent).
9. idempotency key rendered from the policy template; a completed duplicate
   returns the stored result with ``from_cache=True``.
10. execute the registered tool function, audit it with the deterministic
    :class:`~app.modules.platform.auditor.Auditor`, then write
    ``agent_tasks`` / ``audit_logs``. A failed verdict marks the task
    ``audit_failed`` and refuses the result (``error_code="audit_failed"``).
"""

from __future__ import annotations

import hashlib
import inspect
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Callable
from uuid import UUID

from sqlalchemy import func, select

from app.adapters.redis_store import KV, RedisUnavailable, decode_bool, encode_bool
from app.kernel.contracts.config import (
    KillSwitchLevel,
    ToolCallRequest,
    ToolExecutor,
    ToolPolicy,
    ToolResult,
    kill_switch_key,
)
from app.kernel.contracts.context import RequestContext
from app.kernel.db.database import Database
from app.kernel.errors import ValidationFailed
from app.modules.platform.audit import SqlAuditService
from app.modules.platform.auditor import AuditVerdict, Auditor
from app.modules.platform.confirmations import SqlPendingConfirmationService
from app.modules.platform.contracts import PiiScrubber, ToolCatalog
from app.modules.platform.models import AgentTask, ConfigEntry, ToolPolicyRow
from app.modules.platform.tokens import extract_tokens, sum_today_tokens

logger = logging.getLogger(__name__)

DEFAULT_IDEMPOTENCY_TEMPLATE = (
    "{workflow_id}:{node_id}:{tool_name}:{deterministic_target_id}"
)
KILLSWITCH_SECTION = "killswitch"
GLOBAL_SCOPE = "global"

# Levels in the documented evaluation order.
_LEVEL_ORDER: tuple[KillSwitchLevel, ...] = (
    KillSwitchLevel.TOOL,
    KillSwitchLevel.AGENT,
    KillSwitchLevel.SPACE,
    KillSwitchLevel.GLOBAL,
)


@dataclass(frozen=True, slots=True)
class _RegisteredTool:
    name: str
    fn: Callable[[RequestContext, dict[str, Any]], Any]
    description: str = ""


def _uuid_or_none(value: Any) -> UUID | None:
    """Coerce an optional UUID-ish value; ``None`` when absent/unparsable."""

    if value is None or value == "":
        return None
    if isinstance(value, UUID):
        return value
    try:
        return UUID(str(value))
    except (TypeError, ValueError):
        return None


class DefaultToolExecutor(ToolExecutor, ToolCatalog):
    """Policy-enforcing executor with a process-local tool registry.

    ``space_id`` on a policy means "override for that space"; ``None`` is the
    global default. Lookup prefers the space row, then the global row.
    """

    def __init__(
        self,
        *,
        db: Database,
        config: Any,
        scrubber: PiiScrubber,
        audit: SqlAuditService,
        confirmations: SqlPendingConfirmationService,
        policies: list[ToolPolicy] | None = None,
        kv: KV | None = None,
        auditor: Auditor | None = None,
    ) -> None:
        self._db = db
        self._config = config
        self._scrubber = scrubber
        self._audit = audit
        self._confirmations = confirmations
        self._policies: dict[tuple[str, str], ToolPolicy] = {}
        self._tools: dict[str, _RegisteredTool] = {}
        # Deterministic post-execution validator (14.2). ``None`` means "audit
        # disabled" so existing tests/decoders keep the pre-auditor behaviour.
        self._auditor = auditor
        # Process-local kill-switch mirror, keyed like ``killswitch.tool.x``.
        self._killswitches: dict[str, bool] = {}
        # Optional cross-process mirror (Redis, or InMemoryKV in dev/test). When
        # ``None`` the executor behaves exactly like the pre-Redis implementation.
        self._kv = kv
        self._redis_killswitches: dict[str, bool] = {}
        for policy in policies or []:
            self.register_policy(policy)

    # -- catalog ----------------------------------------------------------
    def register_tool(
        self,
        name: str,
        fn: Callable[[RequestContext, dict[str, Any]], Any],
        *,
        description: str = "",
    ) -> None:
        if not name:
            raise ValidationFailed("invalid_tool_name", "工具名不能为空")
        if not callable(fn):
            raise ValidationFailed("invalid_tool", "工具实现必须可调用")
        self._tools[name] = _RegisteredTool(name=name, fn=fn, description=description)

    def registered_tools(self) -> tuple[str, ...]:
        return tuple(sorted(self._tools))

    def describe_tool(self, name: str) -> dict[str, Any]:
        """Return the registry metadata of one tool (``{}`` when unknown)."""

        tool = self._tools.get(name)
        if tool is None:
            return {}
        return {"name": tool.name, "description": tool.description}

    def effective_policies(self, space_id: UUID | None = None) -> dict[str, ToolPolicy]:
        """Return the effective policy per registered tool (space row wins)."""

        policies: dict[str, ToolPolicy] = {}
        for name in self.registered_tools():
            policy = self._resolve_policy(name, space_id)
            if policy is not None:
                policies[name] = policy
        return policies

    def declared_cost(self, tool_name: str, space_id: UUID | None = None) -> float:
        """Declared per-call cost ceiling for the workflow budget.

        Only ``external_api`` tools carry a real ceiling; a local tool with
        ``max_cost_per_call=0`` returns 0.0 and never consumes the budget.
        """

        policy = self._resolve_policy(tool_name, space_id)
        if policy is None or not policy.external_api:
            return 0.0
        if policy.max_cost_per_call is None:
            return 0.0
        return max(0.0, float(policy.max_cost_per_call))

    def register_policy(self, policy: ToolPolicy) -> None:
        self._policies[(policy.tool_name, self._space_key(policy.space_id))] = policy

    # -- auditor ----------------------------------------------------------
    @property
    def auditor(self) -> Auditor | None:
        return self._auditor

    def set_auditor(self, auditor: Auditor | None) -> None:
        """Install/replace the deterministic result validator (14.2)."""

        self._auditor = auditor

    async def load_policies(self) -> int:
        """Load ``tool_policies`` rows into the in-memory policy matrix."""

        try:
            async with self._db.session() as session:
                rows = (await session.scalars(select(ToolPolicyRow))).all()
        except Exception:  # noqa: BLE001 - boot must survive a fresh DB
            logger.warning("tool_policies 载入跳过：读取失败", exc_info=True)
            return 0
        for row in rows:
            try:
                policy = ToolPolicy(
                    tool_name=row.tool_name,
                    space_id=row.space_id,
                    allowed_roles=tuple(row.allowed_roles or ()),
                    requires_approval=bool(row.requires_approval),
                    budget_max_calls=row.budget_max_calls,
                    budget_max_tokens=row.budget_max_tokens,
                    idempotency_key_template=row.idempotency_key_template
                    or DEFAULT_IDEMPOTENCY_TEMPLATE,
                    sandbox_required=bool(row.sandbox_required),
                    external_api=bool(row.external_api),
                    max_cost_per_call=row.max_cost_per_call,
                    enabled=bool(row.enabled),
                )
            except ValueError:
                logger.warning(
                    "tool_policies 行无效，已跳过: %s (space=%s)",
                    row.tool_name,
                    row.space_id,
                    exc_info=True,
                )
                continue
            self.register_policy(policy)
        return len(rows)

    # -- kill switch ------------------------------------------------------
    def _killswitch_candidates(
        self,
        ctx: RequestContext,
        call: ToolCallRequest,
    ) -> tuple[str, ...]:
        """Keys the next :meth:`is_killed` may consult, most specific first."""

        keys = [kill_switch_key(KillSwitchLevel.GLOBAL, None)]
        if ctx.space_id is not None:
            keys.append(kill_switch_key(KillSwitchLevel.SPACE, str(ctx.space_id)))
        if call.tool_name:
            keys.append(kill_switch_key(KillSwitchLevel.TOOL, call.tool_name))
        if call.agent_name:
            keys.append(kill_switch_key(KillSwitchLevel.AGENT, call.agent_name))
        return tuple(dict.fromkeys(keys))

    async def _prefetch_redis_killswitches(self, keys: tuple[str, ...]) -> None:
        """Pull the optional Redis mirror into memory before a direct read.

        Never raises: a broken Redis leaves the local mirror untouched and the
        four-level evaluation falls back to memory + ``config_registry``.
        """

        kv = self._kv
        if kv is None or not keys:
            return
        try:
            pipe = kv.pipeline()
            for key in keys:
                pipe.get(key)
            values = await pipe.execute()
        except RedisUnavailable as exc:
            logger.warning("killswitch Redis 镜像读取失败，回落内存/DB：%s", exc)
            return
        except Exception:  # noqa: BLE001 - mirror is best effort
            logger.warning("killswitch Redis 镜像读取异常，回落内存/DB", exc_info=True)
            return
        for key, raw in zip(keys, values, strict=False):
            tripped = decode_bool(raw)
            if tripped is None:
                # Absent/unreadable in Redis: fall back to the other sources.
                self._redis_killswitches.pop(key, None)
            else:
                self._redis_killswitches[key] = tripped

    async def _mirror_killswitch(self, full_key: str, enabled: bool) -> None:
        """Best-effort write of one switch to the optional Redis mirror."""

        kv = self._kv
        if kv is None:
            return
        try:
            await kv.set(full_key, encode_bool(enabled))
        except RedisUnavailable as exc:
            logger.warning("killswitch Redis 镜像写入失败（不阻断）：%s", exc)
            return
        except Exception:  # noqa: BLE001 - mirror is best effort
            logger.warning("killswitch Redis 镜像写入异常（不阻断）", exc_info=True)
            return
        self._redis_killswitches[full_key] = bool(enabled)

    async def refresh_killswitches(self, ctx: RequestContext, call: ToolCallRequest) -> None:
        """Public entry point for callers that read switch state asynchronously."""

        await self._prefetch_redis_killswitches(self._killswitch_candidates(ctx, call))

    async def aclose(self) -> None:
        """Release the optional Redis connection pool (shutdown path)."""

        kv, self._kv = self._kv, None
        if kv is None:
            return
        try:
            await kv.aclose()
        except Exception:  # noqa: BLE001 - shutdown must not raise
            logger.warning("关闭 killswitch Redis 镜像失败", exc_info=True)

    async def set_killswitch(
        self,
        ctx: RequestContext,
        level: KillSwitchLevel | str,
        target: str | None,
        enabled: bool,
    ) -> dict[str, Any]:
        """Flip one level and mirror it to memory + optional Redis + ``config_registry``."""

        try:
            parsed = (
                level
                if isinstance(level, KillSwitchLevel)
                else KillSwitchLevel(str(level))
            )
        except ValueError as exc:
            raise ValidationFailed("invalid_killswitch_level", f"非法级别 {level!r}") from exc
        if parsed is not KillSwitchLevel.GLOBAL and not target:
            raise ValidationFailed("killswitch_target_required", f"{parsed.value} 级别需要 target")
        full_key = kill_switch_key(parsed, target)
        self._killswitches[full_key] = bool(enabled)
        # Optional cross-process mirror; a failure here is logged, never raised.
        await self._mirror_killswitch(full_key, bool(enabled))
        flag_key = "all_writes" if parsed is KillSwitchLevel.GLOBAL else f"{parsed.value}.{target}"
        payload: dict[str, Any] = {}
        async with self._db.session() as session:
            row = await session.scalar(
                select(ConfigEntry).where(
                    ConfigEntry.scope == GLOBAL_SCOPE,
                    ConfigEntry.space_id.is_(None),
                    ConfigEntry.section == KILLSWITCH_SECTION,
                )
            )
            if row is None:
                payload = {flag_key: bool(enabled)}
                session.add(
                    ConfigEntry(
                        key=f"{GLOBAL_SCOPE}:{KILLSWITCH_SECTION}",
                        scope=GLOBAL_SCOPE,
                        space_id=None,
                        section=KILLSWITCH_SECTION,
                        value=payload,
                        version=1,
                        is_active=True,
                        updated_by=ctx.user_id,
                    )
                )
            else:
                payload = dict(row.value or {})
                payload[flag_key] = bool(enabled)
                row.value = payload
                row.version = int(row.version or 0) + 1
                row.updated_by = ctx.user_id
            await session.flush()
        # Mirror into the in-memory registry (global scope), never replacing it.
        self._config.set_override(None, KILLSWITCH_SECTION, payload)
        await self._audit.log(
            ctx,
            action="killswitch.changed",
            target_type="killswitch",
            target_id=full_key,
            detail={"level": parsed.value, "target": target, "enabled": bool(enabled)},
        )
        return {
            "key": full_key,
            "level": parsed.value,
            "target": target,
            "enabled": bool(enabled),
            "memory": dict(self._killswitches),
            "config": self.killswitch_state(ctx.space_id),
        }

    def killswitch_state(self, space_id: UUID | None = None) -> dict[str, Any]:
        """Return the currently effective kill-switch view (direct read).

        ``redis_enabled`` means "a mirror was injected" (a real ``RedisKV`` or
        the ``InMemoryKV`` that ``build_kv`` degrades to); ``redis_mirror`` is
        the last value pulled from that mirror. Neither field is authoritative:
        ``is_killed`` still evaluates memory + ``config_registry``.
        """

        payload = self._merged_killswitch_payload(space_id)
        return {
            "global_all_writes": bool(payload.get("all_writes")),
            "memory_overrides": dict(self._killswitches),
            "redis_mirror": dict(self._redis_killswitches),
            "redis_enabled": self._kv is not None,
            "config": payload,
        }

    def is_killed(self, ctx: RequestContext, call: ToolCallRequest) -> str | None:
        """Return the tripped kill-switch key, or ``None``. Never cached."""

        if ctx.space_id is None:
            return None
        payload = self._merged_killswitch_payload(ctx.space_id)
        for level in _LEVEL_ORDER:
            target = self._level_target(level, ctx, call)
            full_key = kill_switch_key(level, target)
            # Redis mirror wins when it has a definite answer (another worker
            # may have flipped the switch); otherwise memory, then DB/config.
            if self._redis_killswitches.get(full_key) is True:
                return full_key
            if self._killswitches.get(full_key):
                return full_key
            if self._payload_flag(payload, level, target):
                return full_key
        return None

    def _merged_killswitch_payload(self, space_id: UUID | None) -> dict[str, Any]:
        """Merge global + space payloads; ``True`` always wins over ``False``."""

        space_payload = self._config.get(space_id, KILLSWITCH_SECTION) or {}
        global_payload = self._config.get(None, KILLSWITCH_SECTION) or {}
        merged: dict[str, Any] = {}
        for source in (global_payload, space_payload):
            if not isinstance(source, dict):
                continue
            for key, value in source.items():
                if isinstance(value, dict):
                    nested = merged.setdefault(key, {})
                    if isinstance(nested, dict):
                        for child_key, child_value in value.items():
                            nested[child_key] = bool(child_value) or bool(
                                nested.get(child_key)
                            )
                else:
                    merged[key] = bool(value) or bool(merged.get(key))
        return merged

    @staticmethod
    def _payload_flag(
        payload: dict[str, Any],
        level: KillSwitchLevel,
        target: str | None,
    ) -> bool:
        if level is KillSwitchLevel.GLOBAL:
            return bool(payload.get("all_writes") or payload.get("killswitch.all_writes"))
        assert target is not None  # other levels always carry a target
        full_key = kill_switch_key(level, target)
        if payload.get(full_key) is True:
            return True
        if payload.get(f"{level.value}.{target}") is True:
            return True
        nested = payload.get(level.value)
        if isinstance(nested, dict) and nested.get(target) is True:
            return True
        return False

    @staticmethod
    def _level_target(
        level: KillSwitchLevel,
        ctx: RequestContext,
        call: ToolCallRequest,
    ) -> str | None:
        if level is KillSwitchLevel.TOOL:
            return call.tool_name
        if level is KillSwitchLevel.AGENT:
            return call.agent_name
        if level is KillSwitchLevel.SPACE:
            return str(ctx.space_id) if ctx.space_id else None
        return None

    # -- invoke -----------------------------------------------------------
    async def invoke(self, ctx: RequestContext, call: ToolCallRequest) -> ToolResult:
        if ctx.space_id is None:
            raise ValidationFailed("space_required", "ToolExecutor 调用必须带 space_id")

        base_key = self._render_idempotency_key(DEFAULT_IDEMPOTENCY_TEMPLATE, ctx, call)

        # 1. kill switch (direct read, four levels, tool first). The optional
        # Redis mirror is refreshed immediately before the read; it can only
        # *add* a tripped switch (see ``is_killed``), never hide one.
        await self._prefetch_redis_killswitches(self._killswitch_candidates(ctx, call))
        tripped = self.is_killed(ctx, call)
        if tripped is not None:
            await self._audit.log(
                ctx,
                action="tool.denied",
                target_type="tool",
                target_id=call.tool_name,
                detail={"reason": "killswitch", "key": tripped, "intent": call.intent},
            )
            return ToolResult(
                allowed=False,
                requires_approval=False,
                idempotency_key=base_key,
                error_code="killswitch",
                error_message=f"kill switch 生效: {tripped}",
            )

        # 2. policy must exist and be enabled.
        policy = self._resolve_policy(call.tool_name, ctx.space_id)
        if policy is None:
            await self._audit.log(
                ctx,
                action="tool.denied",
                target_type="tool",
                target_id=call.tool_name,
                detail={"reason": "policy_not_found"},
            )
            return ToolResult(
                allowed=False,
                requires_approval=False,
                idempotency_key=base_key,
                error_code="policy_not_found",
                error_message=f"工具 {call.tool_name} 没有 tool_policies 记录",
            )
        if not policy.enabled:
            return ToolResult(
                allowed=False,
                requires_approval=False,
                idempotency_key=base_key,
                error_code="tool_disabled",
                error_message=f"工具 {call.tool_name} 已禁用",
            )

        # 3. role gate (executor side, never inside the agent).
        if not self._role_allowed(policy, ctx):
            await self._audit.log(
                ctx,
                action="tool.denied",
                target_type="tool",
                target_id=call.tool_name,
                detail={"reason": "role_not_allowed", "role": ctx.role},
            )
            return ToolResult(
                allowed=False,
                requires_approval=False,
                idempotency_key=base_key,
                error_code="role_not_allowed",
                error_message=f"角色 {ctx.role} 不允许调用 {call.tool_name}",
            )

        # 4. external API must declare a per-call cost ceiling.
        if policy.external_api and (
            policy.max_cost_per_call is None or policy.max_cost_per_call <= 0
        ):
            return ToolResult(
                allowed=False,
                requires_approval=False,
                idempotency_key=base_key,
                error_code="max_cost_missing",
                error_message="external_api 工具必须声明 max_cost_per_call",
            )

        idempotency_key = self._render_idempotency_key(
            policy.idempotency_key_template or DEFAULT_IDEMPOTENCY_TEMPLATE,
            ctx,
            call,
        )

        # 5. daily call budget.
        if policy.budget_max_calls is not None:
            used = await self._count_today_calls(ctx.space_id, call.tool_name)
            if used >= int(policy.budget_max_calls):
                await self._audit.log(
                    ctx,
                    action="tool.denied",
                    target_type="tool",
                    target_id=call.tool_name,
                    detail={
                        "reason": "budget_exceeded",
                        "used": used,
                        "budget_max_calls": policy.budget_max_calls,
                    },
                )
                return ToolResult(
                    allowed=False,
                    requires_approval=False,
                    idempotency_key=idempotency_key,
                    error_code="budget_exceeded",
                    error_message=(
                        f"工具 {call.tool_name} 今日调用 {used} 次，"
                        f"超出预算 {policy.budget_max_calls}"
                    ),
                )

        # 6. daily token budget (14.3 预算③). Aggregated from ``agent_tasks``
        # rows of the same space *today*; the check is a hard refusal, not a
        # warning, so a runaway agent cannot keep spending.
        if policy.budget_max_tokens is not None:
            used_tokens = await self._today_tokens(ctx.space_id)
            if used_tokens >= int(policy.budget_max_tokens):
                await self._audit.log(
                    ctx,
                    action="tool.denied",
                    target_type="tool",
                    target_id=call.tool_name,
                    detail={
                        "reason": "budget_tokens_exceeded",
                        "used_tokens": used_tokens,
                        "budget_max_tokens": policy.budget_max_tokens,
                    },
                )
                return ToolResult(
                    allowed=False,
                    requires_approval=False,
                    idempotency_key=idempotency_key,
                    error_code="budget_tokens_exceeded",
                    error_message=(
                        f"工具 {call.tool_name} 今日已用 {used_tokens} token，"
                        f"达到预算上限 {policy.budget_max_tokens}"
                    ),
                )

        # 7. approval: no write happens before the interrupt.
        if policy.requires_approval:
            cached_awaiting = await self._find_task(idempotency_key)
            if cached_awaiting is not None and cached_awaiting.status == "awaiting_approval":
                ticket = await self._accepted_ticket(ctx, cached_awaiting)
                if ticket is None:
                    return ToolResult(
                        allowed=True,
                        requires_approval=True,
                        idempotency_key=idempotency_key,
                        approval_ticket_id=cached_awaiting.approval_ticket_id,
                    )
                # Approval granted: resume the paused call instead of pausing
                # again (7.8 / 14.1 pause → accept → resume).
                await self._audit.log(
                    ctx,
                    action="tool.approval_granted",
                    target_type="agent_task",
                    target_id=str(cached_awaiting.id),
                    detail={
                        "tool_name": call.tool_name,
                        "ticket_id": str(ticket.get("id") or ""),
                        "resolved_by": ticket.get("resolved_by"),
                    },
                )
                return await self._execute(
                    ctx,
                    call,
                    policy,
                    idempotency_key,
                    approval_user_id=_uuid_or_none(ticket.get("resolved_by")),
                )
            return await self._request_approval(ctx, call, policy, idempotency_key)

        # 8. idempotency: a completed duplicate replays its stored result.
        cached = await self._find_task(idempotency_key)
        if cached is not None and cached.status == "completed":
            return ToolResult(
                allowed=True,
                requires_approval=False,
                idempotency_key=idempotency_key,
                result=cached.result,
                from_cache=True,
            )
        if cached is not None and cached.status == "awaiting_approval":
            return ToolResult(
                allowed=True,
                requires_approval=True,
                idempotency_key=idempotency_key,
                approval_ticket_id=cached.approval_ticket_id,
            )

        # 9. execute + audit triple.
        return await self._execute(ctx, call, policy, idempotency_key)

    # -- execution helpers ------------------------------------------------
    async def _request_approval(
        self,
        ctx: RequestContext,
        call: ToolCallRequest,
        policy: ToolPolicy,
        idempotency_key: str,
    ) -> ToolResult:
        existing = await self._find_task(idempotency_key)
        if existing is not None:
            if existing.status == "completed":
                return ToolResult(
                    allowed=True,
                    requires_approval=False,
                    idempotency_key=idempotency_key,
                    result=existing.result,
                    from_cache=True,
                )
            return ToolResult(
                allowed=True,
                requires_approval=True,
                idempotency_key=idempotency_key,
                approval_ticket_id=existing.approval_ticket_id,
            )

        input_redacted = self._redact_obj(ctx, call.args)
        ticket_id = await self._confirmations.create(
            ctx,
            kind="other",
            payload={
                "tool_name": call.tool_name,
                "intent": call.intent,
                "agent_name": call.agent_name,
                "deterministic_target_id": call.deterministic_target_id,
                "args_redacted": input_redacted,
                "requires_approval": True,
            },
            dedupe_key=idempotency_key,
        )
        async with self._db.session() as session:
            session.add(
                AgentTask(
                    space_id=ctx.space_id,
                    user_id=ctx.user_id,
                    agent_name=call.agent_name,
                    workflow_id=call.workflow_id,
                    node_id=call.node_id,
                    status="awaiting_approval",
                    intent=call.intent,
                    tool_name=call.tool_name,
                    idempotency_key=idempotency_key,
                    input_redacted=input_redacted,
                    output_redacted={},
                    prompt_redacted=self._scrub_text(ctx, call.intent),
                    config_version_snapshot=self._config_version(),
                    approval_ticket_id=ticket_id,
                )
            )
        await self._audit.log(
            ctx,
            action="tool.approval_required",
            target_type="agent_task",
            target_id=idempotency_key,
            detail={"tool_name": call.tool_name, "ticket_id": str(ticket_id)},
        )
        return ToolResult(
            allowed=True,
            requires_approval=True,
            idempotency_key=idempotency_key,
            approval_ticket_id=ticket_id,
        )

    async def _execute(
        self,
        ctx: RequestContext,
        call: ToolCallRequest,
        policy: ToolPolicy,
        idempotency_key: str,
        *,
        approval_user_id: UUID | None = None,
    ) -> ToolResult:
        tool = self._tools.get(call.tool_name)
        if tool is None:
            await self._audit.log(
                ctx,
                action="tool.denied",
                target_type="tool",
                target_id=call.tool_name,
                detail={"reason": "tool_not_registered"},
            )
            return ToolResult(
                allowed=False,
                requires_approval=False,
                idempotency_key=idempotency_key,
                error_code="tool_not_registered",
                error_message=f"工具 {call.tool_name} 未注册实现",
            )

        input_redacted = self._redact_obj(ctx, call.args)
        snapshot_before = call.metadata.get("state_snapshot_before") or {
            "args_redacted": input_redacted
        }
        # One row per idempotency key: a resumed (approved) call reuses the
        # ``awaiting_approval`` row created by ``_request_approval`` instead of
        # inserting a duplicate.
        try:
            async with self._db.session() as session:
                task_id, created = await self._upsert_running_task(
                    session,
                    ctx=ctx,
                    call=call,
                    policy=policy,
                    idempotency_key=idempotency_key,
                    input_redacted=input_redacted,
                    snapshot_before=snapshot_before,
                    approval_user_id=approval_user_id,
                )
            outcome = tool.fn(ctx, dict(call.args))
            if inspect.isawaitable(outcome):
                outcome = await outcome
        except Exception as exc:  # noqa: BLE001 - converted to a typed result
            logger.exception("工具执行失败: %s", call.tool_name)
            async with self._db.session() as session:
                failed = await session.scalar(
                    select(AgentTask).where(AgentTask.idempotency_key == idempotency_key)
                )
                if failed is not None:
                    failed.status = "failed"
                    failed.finished_at = datetime.now(UTC)
                    failed.rollback_reason = str(exc)[:500]
            await self._audit.log(
                ctx,
                action="tool.failed",
                target_type="agent_task",
                target_id=idempotency_key,
                detail={"tool_name": call.tool_name, "error": str(exc)[:500]},
            )
            return ToolResult(
                allowed=False,
                requires_approval=False,
                idempotency_key=idempotency_key,
                error_code="tool_error",
                error_message=str(exc),
            )

        jsonable = self._jsonable(outcome)
        verdict = self._audit_verdict(call.tool_name, outcome)
        output_redacted: Any = self._redact_obj(ctx, outcome)
        tokens = extract_tokens(outcome)
        if verdict is not None or tokens:
            envelope = (
                dict(output_redacted) if isinstance(output_redacted, dict) else {}
            )
            if verdict is not None:
                envelope["audit"] = verdict.to_dict()
            if tokens:
                envelope["tokens"] = tokens
            output_redacted = envelope

        audit_failed = verdict is not None and verdict.failed
        async with self._db.session() as session:
            stored = await session.scalar(
                select(AgentTask).where(AgentTask.idempotency_key == idempotency_key)
            )
            if stored is not None:
                stored.result = jsonable
                stored.output_redacted = output_redacted
                stored.response_redacted = self._scrub_text(
                    ctx,
                    json.dumps(jsonable, ensure_ascii=False)[:4000],
                )
                stored.finished_at = datetime.now(UTC)
                if audit_failed:
                    stored.status = "audit_failed"
                    stored.rollback_reason = verdict.summary[:500]
                else:
                    stored.status = "completed"
                    stored.state_snapshot_after = call.metadata.get(
                        "state_snapshot_after"
                    ) or {"status": "completed"}
        await self._flush_scrubber(ctx)

        if audit_failed:
            await self._audit.log(
                ctx,
                action="tool.audit_failed",
                target_type="agent_task",
                target_id=task_id,
                detail={
                    "tool_name": call.tool_name,
                    "audit": verdict.to_dict(),
                },
            )
            return ToolResult(
                allowed=False,
                requires_approval=False,
                idempotency_key=idempotency_key,
                error_code="audit_failed",
                error_message=verdict.summary,
            )

        await self._audit.log(
            ctx,
            action="tool.executed",
            target_type="agent_task",
            target_id=task_id,
            detail={
                "tool_name": call.tool_name,
                "intent": call.intent,
                "idempotency_key": idempotency_key,
                "audit_ok": None if verdict is None else True,
            },
        )
        return ToolResult(
            allowed=True,
            requires_approval=False,
            idempotency_key=idempotency_key,
            result=jsonable,
        )

    async def _upsert_running_task(
        self,
        session: Any,
        *,
        ctx: RequestContext,
        call: ToolCallRequest,
        policy: ToolPolicy,
        idempotency_key: str,
        input_redacted: Any,
        snapshot_before: Any,
        approval_user_id: UUID | None,
    ) -> tuple[str, bool]:
        """Insert the task row, or flip an existing one back to ``running``."""

        existing = await session.scalar(
            select(AgentTask).where(AgentTask.idempotency_key == idempotency_key)
        )
        if existing is not None:
            existing.status = "running"
            existing.finished_at = None
            existing.rollback_reason = None
            existing.space_id = ctx.space_id
            if approval_user_id is not None:
                existing.approval_user_id = approval_user_id
            return str(existing.id), False
        task = AgentTask(
            space_id=ctx.space_id,
            user_id=ctx.user_id,
            agent_name=call.agent_name,
            workflow_id=call.workflow_id,
            node_id=call.node_id,
            status="running",
            intent=call.intent,
            tool_name=call.tool_name,
            idempotency_key=idempotency_key,
            input_redacted=input_redacted,
            output_redacted={},
            prompt_redacted=self._scrub_text(ctx, call.intent),
            state_snapshot_before=snapshot_before,
            config_version_snapshot=self._config_version(),
            cost_credits=policy.max_cost_per_call if policy.external_api else None,
            approval_user_id=approval_user_id,
        )
        session.add(task)
        await session.flush()
        return str(task.id), True

    def _audit_verdict(self, tool_name: str, outcome: Any) -> AuditVerdict | None:
        """Run the deterministic auditor; ``None`` when auditing is disabled."""

        if self._auditor is None:
            return None
        try:
            return self._auditor.check(tool_name, outcome)
        except Exception:  # noqa: BLE001 - an auditor bug must not 500 the gate
            logger.exception("auditor 执行异常，按不通过处理: %s", tool_name)
            return AuditVerdict(
                ok=False,
                tool_name=tool_name,
                code="audit_error",
                rule="audit",
                message="审计器内部异常",
            )

    # -- small helpers ----------------------------------------------------
    async def _find_task(self, idempotency_key: str) -> AgentTask | None:
        async with self._db.session() as session:
            return await session.scalar(
                select(AgentTask).where(AgentTask.idempotency_key == idempotency_key)
            )

    async def _count_today_calls(self, space_id: UUID, tool_name: str) -> int:
        now = datetime.now(UTC)
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        end = start + timedelta(days=1)
        async with self._db.session() as session:
            count = await session.scalar(
                select(func.count(AgentTask.id)).where(
                    AgentTask.space_id == space_id,
                    AgentTask.tool_name == tool_name,
                    AgentTask.created_at >= start,
                    AgentTask.created_at < end,
                )
            )
        return int(count or 0)

    async def _today_tokens(self, space_id: UUID) -> int:
        """Sum today's reported tokens for the space (14.3 预算③)."""

        try:
            return await sum_today_tokens(self._db, space_id)
        except Exception:  # noqa: BLE001 - a storage hiccup must not open the gate
            logger.warning("token 用量聚合失败，按已超限处理", exc_info=True)
            # Fail closed: an unreadable counter never silently unlocks spend.
            return 2**31 - 1

    async def _accepted_ticket(
        self,
        ctx: RequestContext,
        task: AgentTask,
    ) -> dict[str, Any] | None:
        """Return the accepted confirmation backing ``task``, else ``None``."""

        ticket_id = task.approval_ticket_id
        if ticket_id is None:
            return None
        finder = getattr(self._confirmations, "find_accepted", None)
        if finder is None:  # pragma: no cover - defensive adapter path
            return None
        try:
            return await finder(ctx, ticket_id)
        except Exception:  # noqa: BLE001 - unreadable ticket means "not approved"
            logger.warning("审批单读取失败，按未审批处理", exc_info=True)
            return None

    def _resolve_policy(self, tool_name: str, space_id: UUID | None) -> ToolPolicy | None:
        for key in ((tool_name, str(space_id)), (tool_name, "")):
            policy = self._policies.get(key)
            if policy is not None:
                return policy
        return None

    @staticmethod
    def _role_allowed(policy: ToolPolicy, ctx: RequestContext) -> bool:
        if ctx.role in policy.allowed_roles:
            return True
        # The admin platform role is a superset of a space owner by design.
        return ctx.role == "admin" and "owner" in policy.allowed_roles

    @staticmethod
    def _space_key(value: UUID | None) -> str:
        return "" if value is None else str(value)

    def _render_idempotency_key(
        self,
        template: str,
        ctx: RequestContext,
        call: ToolCallRequest,
    ) -> str:
        rendered = self._safe_format(
            template,
            {
                "workflow_id": str(call.workflow_id),
                "node_id": call.node_id,
                "tool_name": call.tool_name,
                "deterministic_target_id": call.deterministic_target_id,
                "agent_name": call.agent_name,
                "intent": call.intent,
                "space_id": str(ctx.space_id) if ctx.space_id else "",
                "user_id": str(ctx.user_id) if ctx.user_id else "",
            },
        )
        return hashlib.sha256(rendered.encode("utf-8")).hexdigest()

    @staticmethod
    def _safe_format(template: str, values: dict[str, str]) -> str:
        class _Keep(dict[str, str]):
            def __missing__(self, key: str) -> str:  # keep unknown placeholders
                return "{" + key + "}"

        try:
            return template.format_map(_Keep(values))
        except (ValueError, IndexError):
            return "|".join(values[key] for key in ("workflow_id", "node_id", "tool_name"))

    def _scrub_text(self, ctx: RequestContext, text: str | None) -> str | None:
        if not text:
            return None
        return self._scrubber.scrub(ctx, text).text

    def _redact_obj(self, ctx: RequestContext, value: Any) -> Any:
        """Recursively scrub every string before it is persisted for audit."""

        if isinstance(value, str):
            return self._scrubber.scrub(ctx, value).text
        if isinstance(value, dict):
            return {str(key): self._redact_obj(ctx, item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [self._redact_obj(ctx, item) for item in value]
        if isinstance(value, (int, float, bool)) or value is None:
            return value
        if isinstance(value, UUID):
            return str(value)
        return str(value)

    async def _flush_scrubber(self, ctx: RequestContext) -> None:
        flush = getattr(self._scrubber, "flush", None)
        if flush is None:
            return
        try:
            await flush(ctx)
        except Exception:  # noqa: BLE001 - mapping persistence is best effort
            logger.warning("PII 映射落库失败", exc_info=True)

    def _config_version(self) -> int | None:
        getter = getattr(self._config, "get_version", None)
        if getter is None:
            return None
        try:
            return int(getter())
        except Exception:  # noqa: BLE001
            return None

    @staticmethod
    def _jsonable(value: Any) -> Any:
        try:
            json.dumps(value, ensure_ascii=False)
            return value
        except (TypeError, ValueError):
            return json.loads(json.dumps(value, ensure_ascii=False, default=str))


__all__ = [
    "DEFAULT_IDEMPOTENCY_TEMPLATE",
    "DefaultToolExecutor",
    "GLOBAL_SCOPE",
    "KILLSWITCH_SECTION",
]