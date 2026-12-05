"""HTTP 路由，自动挂载于 ``/api/v1/projects``。

路由清单：

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | ``/projects`` | 列表（space 内；非管理员只看自己的） |
| POST | ``/projects`` | 新建（初始状态只能是 ``active``） |
| GET | ``/projects/{id}`` | 详情 |
| PATCH | ``/projects/{id}`` | 局部更新 + 状态机 |
| DELETE | ``/projects/{id}`` | 删除（级联删除里程碑） |
| GET | ``/projects/{id}/milestones`` | 里程碑列表 |
| POST | ``/projects/{id}/milestones`` | 新建里程碑 |
| PATCH | ``/projects/{id}/milestones/{mid}`` | 更新里程碑 |
| DELETE | ``/projects/{id}/milestones/{mid}`` | 删除里程碑 |
| POST | ``/projects/{id}/milestones/{mid}/complete`` | 完成 + 落 E6 证据 |
| GET | ``/projects/{id}/summary`` | 项目概览 |

身份只来自 :class:`~app.kernel.contracts.context.RequestContext`：写路径用
``require_user``（space + user 都要有），读路径用 ``space_guard``。
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status

from app.kernel.contracts.context import RequestContext
from app.kernel.errors import NotFound, ServiceNotFound
from app.kernel.http.security import require_user, space_guard
from app.modules.projects.contracts import ProjectSummaryView, ProjectsService
from app.modules.projects.models import ProjectMilestone
from app.modules.projects.schemas import (
    DeleteOut,
    MilestoneCompleteIn,
    MilestoneCreateIn,
    MilestoneOut,
    MilestonePatchIn,
    NextMilestoneOut,
    ProjectCreateIn,
    ProjectListOut,
    ProjectOut,
    ProjectPatchIn,
    ProjectSummaryOut,
)
from app.modules.projects.service import ProjectWithStats, SqlProjectsService

router = APIRouter()


# --------------------------------------------------------------------- helpers
def _service(request: Request) -> SqlProjectsService:
    module_ctx = request.app.state.ctx.with_module("projects")
    service = module_ctx.get_service(ProjectsService)
    if not isinstance(service, SqlProjectsService):
        raise ServiceNotFound(
            "projects_service_unavailable", "SqlProjectsService 实现未注册"
        )
    return service


def _project_out(item: ProjectWithStats) -> ProjectOut:
    project = item.project
    return ProjectOut(
        id=project.id,
        space_id=project.space_id,
        user_id=project.user_id,
        title=project.title,
        description=project.description,
        status=project.status,
        project_type=project.project_type,
        github_url=project.github_url,
        started_at=project.started_at,
        completed_at=project.completed_at,
        metadata=dict(project.project_metadata or {}),
        milestones_total=item.milestones_total,
        milestones_completed=item.milestones_completed,
        progress=item.progress,
        created_at=project.created_at,
        updated_at=project.updated_at,
    )


def _milestone_out(milestone: ProjectMilestone) -> MilestoneOut:
    return MilestoneOut(
        id=milestone.id,
        project_id=milestone.project_id,
        title=milestone.title,
        description=milestone.description,
        status=milestone.status,
        target_date=milestone.target_date,
        completed_at=milestone.completed_at,
        evidence=dict(milestone.evidence or {}),
        order=milestone.order_index,
        created_at=milestone.created_at,
        updated_at=milestone.updated_at,
    )


def _summary_out(view: ProjectSummaryView) -> ProjectSummaryOut:
    return ProjectSummaryOut(
        project_id=view.project_id,
        space_id=view.space_id,
        user_id=view.user_id,
        title=view.title,
        status=view.status,
        project_type=view.project_type,
        github_url=view.github_url,
        milestones_total=view.milestones_total,
        milestones_completed=view.milestones_completed,
        milestones_pending=max(view.milestones_total - view.milestones_completed, 0),
        progress=view.progress,
        evidence_counts=dict(view.evidence_counts),
        started_at=view.started_at,
        completed_at=view.completed_at,
        last_milestone_completed_at=view.last_milestone_completed_at,
        next_milestone=(
            _milestone_view_out(view.next_milestone)
            if view.next_milestone is not None
            else None
        ),
        created_at=view.created_at,
        updated_at=view.updated_at,
    )


def _milestone_view_out(view) -> NextMilestoneOut:  # noqa: ANN001 - contract view
    """概览里的 ``next_milestone`` 只带轻量字段。"""

    return NextMilestoneOut(
        id=view.milestone_id,
        title=view.title,
        status=view.status,
        target_date=view.target_date,
        order=view.order,
    )


# -------------------------------------------------------------------- projects
@router.get("", response_model=ProjectListOut)
async def list_projects(
    request: Request,
    ctx: RequestContext = Depends(space_guard),
    status_filter: str | None = Query(default=None, alias="status"),
    project_type: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> ProjectListOut:
    items, total = await _service(request).list_projects(
        ctx,
        status=status_filter,
        project_type=project_type,
        limit=limit,
        offset=offset,
    )
    return ProjectListOut(
        items=[_project_out(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
async def create_project(
    payload: ProjectCreateIn,
    request: Request,
    ctx: RequestContext = Depends(require_user),
) -> ProjectOut:
    item = await _service(request).create_project(
        ctx,
        title=payload.title,
        description=payload.description,
        project_type=payload.project_type,
        github_url=payload.github_url,
        started_at=payload.started_at,
        metadata=payload.metadata,
    )
    return _project_out(item)


@router.get("/{project_id}", response_model=ProjectOut)
async def get_project(
    project_id: UUID,
    request: Request,
    ctx: RequestContext = Depends(space_guard),
) -> ProjectOut:
    item = await _service(request).get_project(ctx, project_id)
    return _project_out(item)


@router.patch("/{project_id}", response_model=ProjectOut)
async def update_project(
    project_id: UUID,
    payload: ProjectPatchIn,
    request: Request,
    ctx: RequestContext = Depends(require_user),
) -> ProjectOut:
    changes = payload.model_dump(exclude_unset=True)
    item = await _service(request).update_project(ctx, project_id, changes)
    return _project_out(item)


@router.delete("/{project_id}", response_model=DeleteOut)
async def delete_project(
    project_id: UUID,
    request: Request,
    ctx: RequestContext = Depends(require_user),
) -> DeleteOut:
    await _service(request).delete_project(ctx, project_id)
    return DeleteOut(deleted=True, id=project_id)


# ------------------------------------------------------------------ milestones
@router.get("/{project_id}/milestones", response_model=list[MilestoneOut])
async def list_milestones(
    project_id: UUID,
    request: Request,
    ctx: RequestContext = Depends(space_guard),
) -> list[MilestoneOut]:
    rows = await _service(request).list_milestones(ctx, project_id)
    return [_milestone_out(row) for row in rows]


@router.post(
    "/{project_id}/milestones",
    response_model=MilestoneOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_milestone(
    project_id: UUID,
    payload: MilestoneCreateIn,
    request: Request,
    ctx: RequestContext = Depends(require_user),
) -> MilestoneOut:
    milestone = await _service(request).create_milestone(
        ctx,
        project_id,
        title=payload.title,
        description=payload.description,
        target_date=payload.target_date,
        order=payload.order,
    )
    return _milestone_out(milestone)


@router.patch(
    "/{project_id}/milestones/{milestone_id}",
    response_model=MilestoneOut,
)
async def update_milestone(
    project_id: UUID,
    milestone_id: UUID,
    payload: MilestonePatchIn,
    request: Request,
    ctx: RequestContext = Depends(require_user),
) -> MilestoneOut:
    changes = payload.model_dump(exclude_unset=True)
    milestone = await _service(request).update_milestone(
        ctx, project_id, milestone_id, changes
    )
    return _milestone_out(milestone)


@router.delete(
    "/{project_id}/milestones/{milestone_id}",
    response_model=DeleteOut,
)
async def delete_milestone(
    project_id: UUID,
    milestone_id: UUID,
    request: Request,
    ctx: RequestContext = Depends(require_user),
) -> DeleteOut:
    await _service(request).delete_milestone(ctx, project_id, milestone_id)
    return DeleteOut(deleted=True, id=milestone_id)


@router.post(
    "/{project_id}/milestones/{milestone_id}/complete",
    response_model=MilestoneOut,
)
async def complete_milestone(
    project_id: UUID,
    milestone_id: UUID,
    payload: MilestoneCompleteIn,
    request: Request,
    ctx: RequestContext = Depends(require_user),
) -> MilestoneOut:
    """完成里程碑并落 E6 证据（只写 ``milestone.evidence`` JSONB）。"""

    milestone = await _service(request).complete_milestone(
        ctx,
        project_id,
        milestone_id,
        evidence_type=payload.evidence_type,
        step_records=payload.step_records,
        objective=payload.objective,
        evidence=payload.evidence,
        note=payload.note,
    )
    return _milestone_out(milestone)


# --------------------------------------------------------------------- summary
@router.get("/{project_id}/summary", response_model=ProjectSummaryOut)
async def project_summary(
    project_id: UUID,
    request: Request,
    ctx: RequestContext = Depends(space_guard),
) -> ProjectSummaryOut:
    view = await _service(request).get_summary(ctx, project_id)
    if view is None:
        raise NotFound("project_not_found", "项目不存在")
    return _summary_out(view)