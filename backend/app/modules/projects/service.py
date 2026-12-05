"""``projects`` 模块服务实现（HTTP 层唯一写入口）。

分层：

* API 只做参数校验与投影，身份一律取 ``RequestContext``；
* 本文件负责 space 隔离、owner/admin 权限、项目状态机、里程碑顺序与 E6 证据；
* 持久化用 SQLAlchemy 2.0 async session，每次操作一个短事务。

权限口径（与 questions/attempts 一致）：

* 可见性：``space_id`` 必须等于请求上下文；非平台管理员只能看到自己创建的
  项目（``user_id == ctx.user_id``）。跨 space 一律 404，不泄露存在性。
* 写权限：项目 owner 或平台管理员。
* 成员校验：identity 契约可用时调用 ``ensure_member``；identity 未安装
  （``depends_on=()`` 的降级路径）时依赖令牌里的 space_id。
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.kernel.context import ServiceRegistry
from app.kernel.contracts.context import RequestContext
from app.kernel.contracts.evidence import EvidenceType, evidence_weight_for
from app.kernel.db.database import Database
from app.kernel.errors import (
    Conflict,
    Forbidden,
    NotFound,
    ServiceNotFound,
    Unauthorized,
    ValidationFailed,
)
from app.modules.projects.contracts import (
    MilestoneView,
    ProjectSummaryView,
    ProjectsService,
)
from app.modules.projects.models import (
    MILESTONE_STATUSES,
    PROJECT_STATUSES,
    PROJECT_TRANSITIONS,
    Project,
    ProjectMilestone,
)

#: 项目证据的合法类型：V1 只有 E6（项目/实践成果）。
ALLOWED_EVIDENCE_TYPES: tuple[str, ...] = ("E6",)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _identity_contract() -> type[Any] | None:
    """Lazily import the identity contract (软依赖，不写进 ``depends_on``)."""

    try:
        from app.modules.identity.contracts import IdentityService
    except ImportError:  # pragma: no cover - identity 模块未安装时的降级
        return None
    return IdentityService


@dataclass(frozen=True, slots=True)
class ProjectWithStats:
    """列表/详情投影：项目行 + 派生里程碑统计。"""

    project: Project
    milestones_total: int
    milestones_completed: int

    @property
    def progress(self) -> float:
        if self.milestones_total <= 0:
            return 0.0
        return round(self.milestones_completed / self.milestones_total, 4)


class SqlProjectsService(ProjectsService):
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
            return self._services.get(contract, requester="projects")
        except ServiceNotFound:  # pragma: no cover - 启动顺序保证
            return None

    # -------------------------------------------------------------- permission
    async def is_admin(self, ctx: RequestContext) -> bool:
        """平台管理员判定：identity 的 ``platform_role``，缺失时降级到开发头。"""

        if ctx.user_id is None:
            return False
        identity = self._identity()
        if identity is not None:
            try:
                user = await identity.get_user(ctx, ctx.user_id)
            except NotFound:
                return False
            except NotImplementedError:  # pragma: no cover - identity stub
                return ctx.role == "admin"
            return getattr(user, "platform_role", "") == "admin"
        return ctx.role == "admin"

    async def _ensure_member(self, ctx: RequestContext) -> None:
        identity = self._identity()
        if identity is None or ctx.space_id is None:
            return
        try:
            await identity.ensure_member(ctx, ctx.space_id)
        except NotImplementedError:  # pragma: no cover - identity stub
            return

    @staticmethod
    def _require_identity(ctx: RequestContext) -> tuple[UUID, UUID]:
        if ctx.space_id is None:
            raise Unauthorized("space_required", "该接口需要 space_id")
        if ctx.user_id is None:
            raise Unauthorized("user_required", "该接口需要用户身份")
        return ctx.space_id, ctx.user_id

    async def _load_project(
        self,
        session: AsyncSession,
        ctx: RequestContext,
        project_id: UUID,
        *,
        require_owner: bool = False,
    ) -> Project:
        """按 space + 可见性加载项目；不可见统一 404（不泄露存在性）。"""

        space_id, user_id = self._require_identity(ctx)
        project = await session.get(Project, project_id)
        if project is None or project.space_id != space_id:
            raise NotFound("project_not_found", "项目不存在")
        if project.user_id != user_id and not await self.is_admin(ctx):
            raise NotFound("project_not_found", "项目不存在")
        if require_owner and project.user_id != user_id and not await self.is_admin(
            ctx
        ):
            raise Forbidden("project_forbidden", "只有项目创建者可以执行该操作")
        return project

    # ----------------------------------------------------------------- projects
    async def create_project(
        self,
        ctx: RequestContext,
        *,
        title: str,
        description: str | None = None,
        project_type: str = "other",
        github_url: str | None = None,
        started_at: datetime | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> ProjectWithStats:
        space_id, user_id = self._require_identity(ctx)
        await self._ensure_member(ctx)
        now = _utcnow()
        project = Project(
            space_id=space_id,
            user_id=user_id,
            title=title.strip(),
            description=description,
            status="active",
            project_type=(project_type or "other").strip() or "other",
            github_url=github_url,
            started_at=started_at or now,
            completed_at=None,
            project_metadata=dict(metadata or {}),
        )
        async with self._db.session() as session:
            session.add(project)
            await session.flush()
            await session.refresh(project)
        return ProjectWithStats(project=project, milestones_total=0, milestones_completed=0)

    async def list_projects(
        self,
        ctx: RequestContext,
        *,
        status: str | None = None,
        project_type: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[ProjectWithStats], int]:
        space_id, user_id = self._require_identity(ctx)
        if status is not None and status not in PROJECT_STATUSES:
            raise ValidationFailed(
                "invalid_status",
                f"status 必须是 {PROJECT_STATUSES} 之一",
                details={"allowed": list(PROJECT_STATUSES)},
            )
        admin = await self.is_admin(ctx)
        conditions = [Project.space_id == space_id]
        if not admin:
            conditions.append(Project.user_id == user_id)
        if status is not None:
            conditions.append(Project.status == status)
        if project_type is not None:
            conditions.append(Project.project_type == project_type)

        async with self._db.session() as session:
            total = (
                await session.execute(
                    select(func.count()).select_from(Project).where(*conditions)
                )
            ).scalar_one()
            rows = (
                (
                    await session.execute(
                        select(Project)
                        .where(*conditions)
                        .order_by(Project.created_at.desc(), Project.id.desc())
                        .limit(max(1, min(int(limit), 200)))
                        .offset(max(0, int(offset)))
                    )
                )
                .scalars()
                .all()
            )
            stats = await self._milestone_stats(session, [row.id for row in rows])
        return (
            [
                ProjectWithStats(
                    project=row,
                    milestones_total=stats[row.id][0],
                    milestones_completed=stats[row.id][1],
                )
                for row in rows
            ],
            int(total),
        )

    async def get_project(
        self,
        ctx: RequestContext,
        project_id: UUID,
    ) -> ProjectWithStats:
        async with self._db.session() as session:
            project = await self._load_project(session, ctx, project_id)
            stats = await self._milestone_stats(session, [project.id])
        total, completed = stats.get(project.id, (0, 0))
        return ProjectWithStats(
            project=project,
            milestones_total=total,
            milestones_completed=completed,
        )

    async def update_project(
        self,
        ctx: RequestContext,
        project_id: UUID,
        changes: dict[str, Any],
    ) -> ProjectWithStats:
        async with self._db.session() as session:
            project = await self._load_project(
                session, ctx, project_id, require_owner=True
            )
            self._apply_project_changes(project, changes)
            await session.flush()
            # ``updated_at`` 是 onupdate 服务端默认值，flush 后属性被标记过期；
            # 显式 refresh 才能在关闭 session 后安全读回投影。
            await session.refresh(project)
            stats = await self._milestone_stats(session, [project.id])
        total, completed = stats.get(project.id, (0, 0))
        return ProjectWithStats(
            project=project,
            milestones_total=total,
            milestones_completed=completed,
        )

    def _apply_project_changes(
        self,
        project: Project,
        changes: dict[str, Any],
    ) -> None:
        target_status = changes.get("status")
        if target_status is not None:
            if target_status not in PROJECT_STATUSES:
                raise ValidationFailed(
                    "invalid_status",
                    f"status 必须是 {PROJECT_STATUSES} 之一",
                    details={"allowed": list(PROJECT_STATUSES)},
                )
            if target_status != project.status:
                allowed = PROJECT_TRANSITIONS.get(project.status, ())
                if target_status not in allowed:
                    raise Conflict(
                        "invalid_status_transition",
                        f"项目状态不能从 {project.status!r} 迁移到 {target_status!r}",
                        details={
                            "current": project.status,
                            "requested": target_status,
                            "allowed": list(allowed),
                        },
                    )
                project.status = target_status
                if target_status == "completed":
                    project.completed_at = (
                        changes.get("completed_at") or _utcnow()
                    )
                elif target_status == "active":
                    project.completed_at = None

        if changes.get("title") is not None:
            project.title = str(changes["title"]).strip()
        if "description" in changes:
            project.description = changes["description"]
        if changes.get("project_type") is not None:
            project.project_type = str(changes["project_type"]).strip() or "other"
        if changes.get("github_url") is not None:
            project.github_url = changes["github_url"]
        elif changes.get("clear_github_url"):
            project.github_url = None
        if changes.get("started_at") is not None:
            project.started_at = changes["started_at"]
        elif changes.get("clear_started_at"):
            project.started_at = None
        if (
            target_status is None
            and changes.get("completed_at") is not None
            and project.status != "completed"
        ):
            # 只允许 completed 状态携带 completed_at；否则视为非法请求。
            raise ValidationFailed(
                "completed_at_requires_completed_status",
                "只有 status=completed 时才能设置 completed_at",
            )
        if target_status is None and changes.get("completed_at") is not None:
            project.completed_at = changes["completed_at"]
        if changes.get("clear_completed_at"):
            project.completed_at = None
        if changes.get("metadata") is not None:
            metadata = changes["metadata"]
            if not isinstance(metadata, dict):
                raise ValidationFailed("invalid_metadata", "metadata 必须是对象")
            project.project_metadata = dict(metadata)

    async def delete_project(self, ctx: RequestContext, project_id: UUID) -> None:
        async with self._db.session() as session:
            project = await self._load_project(
                session, ctx, project_id, require_owner=True
            )
            milestones = (
                (
                    await session.execute(
                        select(ProjectMilestone).where(
                            ProjectMilestone.project_id == project.id
                        )
                    )
                )
                .scalars()
                .all()
            )
            for milestone in milestones:
                await session.delete(milestone)
            await session.delete(project)

    # --------------------------------------------------------------- milestones
    async def create_milestone(
        self,
        ctx: RequestContext,
        project_id: UUID,
        *,
        title: str,
        description: str | None = None,
        target_date: datetime | None = None,
        order: int | None = None,
    ) -> ProjectMilestone:
        async with self._db.session() as session:
            project = await self._load_project(
                session, ctx, project_id, require_owner=True
            )
            if order is None:
                current_max = (
                    await session.execute(
                        select(func.max(ProjectMilestone.order_index)).where(
                            ProjectMilestone.project_id == project.id
                        )
                    )
                ).scalar_one()
                order = 0 if current_max is None else int(current_max) + 1
            milestone = ProjectMilestone(
                project_id=project.id,
                title=title.strip(),
                description=description,
                status="pending",
                target_date=target_date,
                evidence={},
                order_index=int(order),
            )
            session.add(milestone)
            try:
                await session.flush()
            except IntegrityError as exc:  # pragma: no cover - 并发/显式 order 冲突
                raise Conflict(
                    "milestone_order_conflict",
                    "同一项目的里程碑 order 必须唯一",
                    details={"order": int(order)},
                ) from exc
            await session.refresh(milestone)
        return milestone

    async def list_milestones(
        self,
        ctx: RequestContext,
        project_id: UUID,
    ) -> list[ProjectMilestone]:
        async with self._db.session() as session:
            project = await self._load_project(session, ctx, project_id)
            rows = (
                (
                    await session.execute(
                        select(ProjectMilestone)
                        .where(ProjectMilestone.project_id == project.id)
                        .order_by(
                            ProjectMilestone.order_index.asc(),
                            ProjectMilestone.created_at.asc(),
                        )
                    )
                )
                .scalars()
                .all()
            )
        return list(rows)

    async def update_milestone(
        self,
        ctx: RequestContext,
        project_id: UUID,
        milestone_id: UUID,
        changes: dict[str, Any],
    ) -> ProjectMilestone:
        async with self._db.session() as session:
            project = await self._load_project(
                session, ctx, project_id, require_owner=True
            )
            milestone = await self._load_milestone(session, project, milestone_id)
            if changes.get("title") is not None:
                milestone.title = str(changes["title"]).strip()
            if "description" in changes:
                milestone.description = changes["description"]
            if changes.get("target_date") is not None:
                milestone.target_date = changes["target_date"]
            elif changes.get("clear_target_date"):
                milestone.target_date = None
            if changes.get("order") is not None:
                new_order = int(changes["order"])
                if new_order != milestone.order_index:
                    milestone.order_index = new_order
                    try:
                        await session.flush()
                    except IntegrityError as exc:  # pragma: no cover
                        raise Conflict(
                            "milestone_order_conflict",
                            "同一项目的里程碑 order 必须唯一",
                            details={"order": new_order},
                        ) from exc
            await session.refresh(milestone)
        return milestone

    async def delete_milestone(
        self,
        ctx: RequestContext,
        project_id: UUID,
        milestone_id: UUID,
    ) -> None:
        async with self._db.session() as session:
            project = await self._load_project(
                session, ctx, project_id, require_owner=True
            )
            milestone = await self._load_milestone(session, project, milestone_id)
            await session.delete(milestone)

    async def _load_milestone(
        self,
        session: AsyncSession,
        project: Project,
        milestone_id: UUID,
    ) -> ProjectMilestone:
        milestone = await session.get(ProjectMilestone, milestone_id)
        if milestone is None or milestone.project_id != project.id:
            raise NotFound("milestone_not_found", "里程碑不存在")
        return milestone

    async def complete_milestone(
        self,
        ctx: RequestContext,
        project_id: UUID,
        milestone_id: UUID,
        *,
        evidence_type: str = "E6",
        step_records: dict[str, Any] | None = None,
        objective: bool = True,
        evidence: dict[str, Any] | None = None,
        note: str | None = None,
    ) -> ProjectMilestone:
        """完成里程碑并落 E6 证据（只写 ``project_milestones.evidence``）。

        kernel 的 ``AttemptEventStore`` 契约要求 ``question_id`` /
        ``question_version``，且实现会调用 ``QuestionBankService`` 校验题目
        可见性；项目证据没有对应题目，因此**无法**构造合法的作答事件。这里
        按任务书允许的降级路径只落 JSONB，并显式标出
        ``kernel_evidence_store="not_supported:no_question"``，方便 V2 统一
        迁移时回溯。权重仍取 kernel 常量，不写死。
        """

        if evidence_type not in ALLOWED_EVIDENCE_TYPES:
            raise ValidationFailed(
                "invalid_evidence_type",
                "项目里程碑只支持 E6（项目/实践成果）证据",
                details={"allowed": list(ALLOWED_EVIDENCE_TYPES)},
            )
        async with self._db.session() as session:
            project = await self._load_project(
                session, ctx, project_id, require_owner=True
            )
            milestone = await self._load_milestone(session, project, milestone_id)
            if milestone.status == "completed":
                # 幂等：重复完成不覆盖首次证据与时间戳。
                return milestone
            now = _utcnow()
            weight = evidence_weight_for(EvidenceType.E6, objective=bool(objective))
            payload = {
                "evidence_type": evidence_type,
                "objective": bool(objective),
                "evidence_weight": weight,
                "step_records": dict(step_records or {}),
                "recorded_via": "project_milestone.evidence",
                "attempt_event_id": None,
                "kernel_evidence_store": "not_supported:no_question",
                "note": note,
                "completed_at": now.isoformat(),
                "completed_by": str(ctx.user_id),
                "extra": dict(evidence or {}),
            }
            milestone.evidence = payload
            milestone.status = "completed"
            milestone.completed_at = now
            await session.flush()
            await session.refresh(milestone)
        return milestone

    # ------------------------------------------------------------------ summary
    async def get_summary(
        self,
        ctx: RequestContext,
        project_id: UUID,
    ) -> ProjectSummaryView | None:
        async with self._db.session() as session:
            try:
                project = await self._load_project(session, ctx, project_id)
            except NotFound:
                return None
            milestones = (
                (
                    await session.execute(
                        select(ProjectMilestone)
                        .where(ProjectMilestone.project_id == project.id)
                        .order_by(
                            ProjectMilestone.order_index.asc(),
                            ProjectMilestone.created_at.asc(),
                        )
                    )
                )
                .scalars()
                .all()
            )
        return self._build_summary(project, list(milestones))

    @staticmethod
    def _build_summary(
        project: Project,
        milestones: list[ProjectMilestone],
    ) -> ProjectSummaryView:
        total = len(milestones)
        completed = [item for item in milestones if item.status == "completed"]
        completed_count = len(completed)
        evidence_counts: defaultdict[str, int] = defaultdict(int)
        for item in completed:
            code = str(item.evidence.get("evidence_type") or "unknown")
            evidence_counts[code] += 1
        last_completed = max(
            (item.completed_at for item in completed if item.completed_at is not None),
            default=None,
        )
        next_milestone = next(
            (item for item in milestones if item.status != "completed"),
            None,
        )
        return ProjectSummaryView(
            project_id=project.id,
            space_id=project.space_id,
            user_id=project.user_id,
            title=project.title,
            status=project.status,
            project_type=project.project_type,
            github_url=project.github_url,
            milestones_total=total,
            milestones_completed=completed_count,
            progress=(
                round(completed_count / total, 4) if total else 0.0
            ),
            evidence_counts=dict(evidence_counts),
            started_at=project.started_at,
            completed_at=project.completed_at,
            last_milestone_completed_at=last_completed,
            next_milestone=(
                MilestoneView(
                    milestone_id=next_milestone.id,
                    title=next_milestone.title,
                    status=next_milestone.status,
                    target_date=next_milestone.target_date,
                    order=next_milestone.order_index,
                )
                if next_milestone is not None
                else None
            ),
            created_at=project.created_at,
            updated_at=project.updated_at,
        )

    # ------------------------------------------------------------------ helpers
    async def _milestone_stats(
        self,
        session: AsyncSession,
        project_ids: list[UUID],
    ) -> dict[UUID, tuple[int, int]]:
        if not project_ids:
            return {}
        rows = (
            await session.execute(
                select(
                    ProjectMilestone.project_id,
                    ProjectMilestone.status,
                ).where(ProjectMilestone.project_id.in_(project_ids))
            )
        ).all()
        stats: dict[UUID, list[int]] = {pid: [0, 0] for pid in project_ids}
        for project_id, status in rows:
            entry = stats.setdefault(project_id, [0, 0])
            entry[0] += 1
            if status == "completed":
                entry[1] += 1
        return {pid: (value[0], value[1]) for pid, value in stats.items()}


__all__ = [
    "ALLOWED_EVIDENCE_TYPES",
    "MILESTONE_STATUSES",
    "PROJECT_STATUSES",
    "ProjectWithStats",
    "SqlProjectsService",
]