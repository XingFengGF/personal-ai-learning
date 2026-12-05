"""``experiments`` 模块服务实现（HTTP 层唯一写入口）。

分层与 ``projects`` 一致：

* API 只做参数校验与投影，身份一律取 ``RequestContext``；
* 本文件负责 space 隔离、实验生命周期、确定性分臂与一次性写入；
* 持久化用 SQLAlchemy 2.0 async session，每次操作一个短事务。

分臂规则（2.1-B 预注册口径，**必须可复现**）：

    臂 = EXPERIMENT_ARMS[sha256(f"{experiment_id}:{user_id}:{block_key}") % 2]

即 ``capped_L1`` 落在偶数、``adaptive_L0L3`` 落在奇数。三元组一旦落库就不再
重算：重复请求返回原行（``created=False``），没有任何改写接口。

状态口径：

* ``draft`` / ``stopped`` 拒绝**新**分配（409 ``experiment_not_running``）；
* 已存在的分配在实验停止后仍可读、可幂等重放（凭证不因停止而失效）；
* ``draft → running`` 打 ``started_at``，``running → stopped`` 打 ``stopped_at``；
  ``stopped`` 是终态（不能重启，只能新建实验）。
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.kernel.context import ServiceRegistry
from app.kernel.contracts.context import RequestContext
from app.kernel.db.database import Database
from app.kernel.errors import (
    Conflict,
    Forbidden,
    NotFound,
    ServiceNotFound,
    Unauthorized,
    ValidationFailed,
)
from app.modules.experiments.contracts import AssignmentView, ExperimentService
from app.modules.experiments.models import (
    EXPERIMENT_ARMS,
    EXPERIMENT_STATUSES,
    ExperimentAssignment,
    StrategyExperiment,
)

#: ``block_key`` 上限与 ``experiment_assignments.block_key`` 列宽一致。
MAX_BLOCK_KEY_LENGTH = 64

#: 实验生命周期里唯一允许「重新开始」的来源；``stopped`` 是终态。
STARTABLE_STATUSES: tuple[str, ...] = ("draft",)
STOPPABLE_STATUSES: tuple[str, ...] = ("running",)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def deterministic_arm(experiment_id: UUID, user_id: UUID, block_key: str) -> str:
    """按预注册口径返回实验臂（纯函数，测试与审计可独立复算）。"""

    payload = f"{experiment_id}:{user_id}:{block_key}".encode()
    digest = hashlib.sha256(payload).hexdigest()
    return EXPERIMENT_ARMS[int(digest, 16) % len(EXPERIMENT_ARMS)]


def normalize_block_key(block_key: str) -> str:
    """Trim 且校验块键；空/超长一律 422（避免把自由文本写进维度键）。"""

    text = (block_key or "").strip()
    if not text:
        raise ValidationFailed("invalid_block_key", "block_key 不能为空")
    if len(text) > MAX_BLOCK_KEY_LENGTH:
        raise ValidationFailed(
            "invalid_block_key",
            f"block_key 不能超过 {MAX_BLOCK_KEY_LENGTH} 个字符",
            details={"max_length": MAX_BLOCK_KEY_LENGTH},
        )
    return text


def _identity_contract() -> type[Any] | None:
    """Lazily import the identity contract (软依赖，不写进 ``depends_on``)."""

    try:
        from app.modules.identity.contracts import IdentityService
    except ImportError:  # pragma: no cover - identity 模块未安装时的降级
        return None
    return IdentityService


class SqlExperimentService(ExperimentService):
    """SQLAlchemy 实现；进程内单例，由 ``module.startup`` 注册。"""

    def __init__(self, db: Database) -> None:
        self._db = db
        self._services: ServiceRegistry | None = None

    # ------------------------------------------------------------------ wiring
    def bind(self, *, services: ServiceRegistry) -> None:
        self._services = services

    def _identity(self) -> Any | None:
        contract = _identity_contract()
        if contract is None or self._services is None:
            return None
        try:
            return self._services.get(contract, requester="experiments")
        except ServiceNotFound:  # pragma: no cover - 启动顺序保证
            return None

    # -------------------------------------------------------------- permission
    @staticmethod
    def _require_identity(ctx: RequestContext) -> tuple[UUID, UUID]:
        if ctx.space_id is None:
            raise Unauthorized("space_required", "该接口需要 space_id")
        if ctx.user_id is None:
            raise Unauthorized("user_required", "该接口需要用户身份")
        return ctx.space_id, ctx.user_id

    async def is_manager(self, ctx: RequestContext) -> bool:
        """实验管理者：平台管理员或 space 的 owner/admin（identity 缺失时降级）。

        实验是 space 级治理对象，学生无权创建/启停；分臂（assign）则人人可用。
        """

        if ctx.user_id is None:
            return False
        if ctx.role in ("admin", "owner"):
            return True
        identity = self._identity()
        if identity is None:  # pragma: no cover - identity 未安装的降级
            return False
        try:
            user = await identity.get_user(ctx, ctx.user_id)
        except NotFound:
            return False
        except NotImplementedError:  # pragma: no cover - identity stub
            return ctx.role == "admin"
        if getattr(user, "platform_role", "") == "admin":
            return True
        try:
            await identity.ensure_member(ctx, roles=("owner", "admin"))
        except Forbidden:
            return False
        except NotImplementedError:  # pragma: no cover - identity stub
            return False
        return True

    async def _require_manager(self, ctx: RequestContext) -> None:
        if not await self.is_manager(ctx):
            raise Forbidden("experiment_forbidden", "只有空间管理员可以管理实验")

    # ------------------------------------------------------------------ lookup
    async def _load_experiment(
        self,
        session: AsyncSession,
        ctx: RequestContext,
        experiment_id: UUID,
    ) -> StrategyExperiment:
        """按 space 加载实验；跨 space / 不存在统一 404（不泄露存在性）。"""

        space_id, _ = self._require_identity(ctx)
        experiment = await session.get(StrategyExperiment, experiment_id)
        if experiment is None or experiment.space_id != space_id:
            raise NotFound("experiment_not_found", "实验不存在")
        return experiment

    # ------------------------------------------------------------- experiments
    async def create_experiment(
        self,
        ctx: RequestContext,
        *,
        name: str,
        config: dict[str, Any] | None = None,
    ) -> StrategyExperiment:
        space_id, _ = self._require_identity(ctx)
        await self._require_manager(ctx)
        experiment = StrategyExperiment(
            name=name,
            space_id=space_id,
            status="draft",
            config=dict(config or {}),
        )
        async with self._db.session() as session:
            session.add(experiment)
            await session.flush()
            await session.refresh(experiment)
        return experiment

    async def list_experiments(
        self,
        ctx: RequestContext,
        *,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[StrategyExperiment], int]:
        space_id, _ = self._require_identity(ctx)
        if status is not None and status not in EXPERIMENT_STATUSES:
            raise ValidationFailed(
                "invalid_status",
                f"status 必须是 {EXPERIMENT_STATUSES} 之一",
                details={"allowed": list(EXPERIMENT_STATUSES)},
            )
        conditions = [StrategyExperiment.space_id == space_id]
        if status is not None:
            conditions.append(StrategyExperiment.status == status)
        async with self._db.session() as session:
            total = (
                await session.execute(
                    select(func.count())
                    .select_from(StrategyExperiment)
                    .where(*conditions)
                )
            ).scalar_one()
            rows = (
                (
                    await session.execute(
                        select(StrategyExperiment)
                        .where(*conditions)
                        .order_by(
                            StrategyExperiment.created_at.desc(),
                            StrategyExperiment.id.desc(),
                        )
                        .limit(max(1, min(int(limit), 200)))
                        .offset(max(0, int(offset)))
                    )
                )
                .scalars()
                .all()
            )
        return list(rows), int(total)

    async def get_experiment(
        self,
        ctx: RequestContext,
        experiment_id: UUID,
    ) -> StrategyExperiment:
        async with self._db.session() as session:
            return await self._load_experiment(session, ctx, experiment_id)

    async def start_experiment(
        self,
        ctx: RequestContext,
        experiment_id: UUID,
    ) -> StrategyExperiment:
        """``draft → running``；已在 running 幂等返回，stopped 是终态（409）。"""

        await self._require_manager(ctx)
        async with self._db.session() as session:
            experiment = await self._load_experiment(session, ctx, experiment_id)
            if experiment.status == "running":
                return experiment
            if experiment.status not in STARTABLE_STATUSES:
                raise Conflict(
                    "experiment_stopped",
                    "已停止的实验不能重新启动，请新建实验",
                    details={"status": experiment.status},
                )
            experiment.status = "running"
            experiment.started_at = experiment.started_at or _utcnow()
            await session.flush()
            await session.refresh(experiment)
        return experiment

    async def stop_experiment(
        self,
        ctx: RequestContext,
        experiment_id: UUID,
    ) -> StrategyExperiment:
        """``running → stopped``；已 stopped 幂等返回，draft 无法停止（409）。"""

        await self._require_manager(ctx)
        async with self._db.session() as session:
            experiment = await self._load_experiment(session, ctx, experiment_id)
            if experiment.status == "stopped":
                return experiment
            if experiment.status not in STOPPABLE_STATUSES:
                raise Conflict(
                    "experiment_not_running",
                    "实验尚未启动，无法停止",
                    details={"status": experiment.status},
                )
            experiment.status = "stopped"
            experiment.stopped_at = experiment.stopped_at or _utcnow()
            await session.flush()
            await session.refresh(experiment)
        return experiment

    # ------------------------------------------------------------- assignments
    async def assign(
        self,
        ctx: RequestContext,
        experiment_id: UUID,
        block_key: str,
    ) -> tuple[ExperimentAssignment, bool]:
        """返回 ``(assignment, created)``；重复三元组只回原行，臂永不改写。"""

        _, user_id = self._require_identity(ctx)
        block = normalize_block_key(block_key)
        async with self._db.session() as session:
            experiment = await self._load_experiment(session, ctx, experiment_id)
            existing = await self._find_assignment(
                session, experiment_id, user_id, block
            )
            if existing is not None:
                # 写入后不可改：重放只读原凭证（实验停止也不失效）。
                return existing, False
            if experiment.status != "running":
                raise Conflict(
                    "experiment_not_running",
                    "实验未在运行，拒绝新的分臂",
                    details={"status": experiment.status},
                )
            assignment = ExperimentAssignment(
                experiment_id=experiment_id,
                user_id=user_id,
                block_key=block,
                arm=deterministic_arm(experiment_id, user_id, block),
            )
            try:
                # 并发同三元组：唯一键兜底，失败方回读赢家（同一臂）。
                async with session.begin_nested():
                    session.add(assignment)
                    await session.flush()
            except IntegrityError:
                winner = await self._find_assignment(
                    session, experiment_id, user_id, block
                )
                if winner is None:  # pragma: no cover - 唯一键冲突必有一行胜出
                    raise Conflict(
                        "assignment_conflict", "分臂写入冲突，请重试"
                    ) from None
                return winner, False
            await session.refresh(assignment)
        return assignment, True

    async def get_assignment(
        self,
        ctx: RequestContext,
        experiment_id: UUID,
        block_key: str,
    ) -> ExperimentAssignment | None:
        _, user_id = self._require_identity(ctx)
        block = normalize_block_key(block_key)
        async with self._db.session() as session:
            await self._load_experiment(session, ctx, experiment_id)
            return await self._find_assignment(
                session, experiment_id, user_id, block
            )

    async def get_assignment_view(
        self,
        ctx: RequestContext,
        experiment_id: UUID,
        block_key: str,
    ) -> AssignmentView | None:
        """契约实现：跨模块只读（不可见 → ``None``，不抛 404）。"""

        try:
            assignment = await self.get_assignment(ctx, experiment_id, block_key)
        except (NotFound, ValidationFailed):
            return None
        if assignment is None:
            return None
        return AssignmentView(
            experiment_id=assignment.experiment_id,
            user_id=assignment.user_id,
            block_key=assignment.block_key,
            arm=assignment.arm,
            assigned_at=assignment.assigned_at,
        )

    @staticmethod
    async def _find_assignment(
        session: AsyncSession,
        experiment_id: UUID,
        user_id: UUID,
        block_key: str,
    ) -> ExperimentAssignment | None:
        return (
            await session.execute(
                select(ExperimentAssignment).where(
                    ExperimentAssignment.experiment_id == experiment_id,
                    ExperimentAssignment.user_id == user_id,
                    ExperimentAssignment.block_key == block_key,
                )
            )
        ).scalar_one_or_none()


__all__ = [
    "MAX_BLOCK_KEY_LENGTH",
    "SqlExperimentService",
    "deterministic_arm",
    "normalize_block_key",
]