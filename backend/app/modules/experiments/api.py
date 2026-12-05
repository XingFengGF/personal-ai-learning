"""HTTP 路由，自动挂载于 ``/api/v1/experiments``。

路由清单：

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | ``/experiments/ping`` | 冒烟：证明模块已挂载 + space guard 生效 |
| GET | ``/experiments`` | 列表（space 内，可按 status 过滤） |
| POST | ``/experiments`` | 新建实验（初始 ``draft``；仅空间管理员） |
| GET | ``/experiments/{id}`` | 详情（跨 space 404） |
| POST | ``/experiments/{id}/start`` | ``draft → running``（仅管理员） |
| POST | ``/experiments/{id}/stop`` | ``running → stopped``（仅管理员） |
| POST | ``/experiments/{id}/assignments`` | 申请分臂（确定性 + 一次性） |
| GET | ``/experiments/{id}/assignments/me`` | 查自己的分臂 |

身份只来自 :class:`~app.kernel.contracts.context.RequestContext`：除冒烟路由外
都走 ``require_user``（space + user 都要有），`space_id` 是唯一隔离键。
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status

from app.kernel.contracts.context import RequestContext
from app.kernel.errors import NotFound, ServiceNotFound
from app.kernel.http.security import require_user, space_guard
from app.modules.experiments.contracts import ExperimentService
from app.modules.experiments.models import ExperimentAssignment, StrategyExperiment
from app.modules.experiments.schemas import (
    AssignmentCreateIn,
    AssignmentOut,
    ExperimentCreateIn,
    ExperimentListOut,
    ExperimentOut,
)
from app.modules.experiments.service import SqlExperimentService

router = APIRouter()


def _service(request: Request) -> SqlExperimentService:
    module_ctx = request.app.state.ctx.with_module("experiments")
    service = module_ctx.get_service(ExperimentService)
    if not isinstance(service, SqlExperimentService):
        raise ServiceNotFound(
            "experiments_service_unavailable", "SqlExperimentService 实现未注册"
        )
    return service


def _experiment_out(experiment: StrategyExperiment) -> ExperimentOut:
    return ExperimentOut(
        id=experiment.id,
        name=experiment.name,
        space_id=experiment.space_id,
        status=experiment.status,
        config=dict(experiment.config or {}),
        started_at=experiment.started_at,
        stopped_at=experiment.stopped_at,
        schema_version=int(experiment.schema_version or 1),
        created_at=experiment.created_at,
        updated_at=experiment.updated_at,
    )


def _assignment_out(assignment: ExperimentAssignment) -> AssignmentOut:
    return AssignmentOut(
        experiment_id=assignment.experiment_id,
        user_id=assignment.user_id,
        block_key=assignment.block_key,
        arm=assignment.arm,
        assigned_at=assignment.assigned_at,
    )


@router.get("/ping")
async def ping(
    ctx: RequestContext = Depends(space_guard),
) -> dict[str, str | None]:
    """Smoke route proving the module is mounted and the space guard works."""

    return {
        "module": "experiments",
        "status": "ok",
        "space_id": str(ctx.space_id) if ctx.space_id else None,
    }


@router.get("", response_model=ExperimentListOut)
async def list_experiments(
    request: Request,
    ctx: RequestContext = Depends(require_user),
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> ExperimentListOut:
    rows, total = await _service(request).list_experiments(
        ctx,
        status=status_filter,
        limit=limit,
        offset=offset,
    )
    return ExperimentListOut(
        items=[_experiment_out(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "",
    response_model=ExperimentOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_experiment(
    payload: ExperimentCreateIn,
    request: Request,
    ctx: RequestContext = Depends(require_user),
) -> ExperimentOut:
    experiment = await _service(request).create_experiment(
        ctx,
        name=payload.name,
        config=payload.config,
    )
    return _experiment_out(experiment)


@router.get("/{experiment_id}", response_model=ExperimentOut)
async def get_experiment(
    experiment_id: UUID,
    request: Request,
    ctx: RequestContext = Depends(require_user),
) -> ExperimentOut:
    experiment = await _service(request).get_experiment(ctx, experiment_id)
    return _experiment_out(experiment)


@router.post("/{experiment_id}/start", response_model=ExperimentOut)
async def start_experiment(
    experiment_id: UUID,
    request: Request,
    ctx: RequestContext = Depends(require_user),
) -> ExperimentOut:
    experiment = await _service(request).start_experiment(ctx, experiment_id)
    return _experiment_out(experiment)


@router.post("/{experiment_id}/stop", response_model=ExperimentOut)
async def stop_experiment(
    experiment_id: UUID,
    request: Request,
    ctx: RequestContext = Depends(require_user),
) -> ExperimentOut:
    experiment = await _service(request).stop_experiment(ctx, experiment_id)
    return _experiment_out(experiment)


@router.post(
    "/{experiment_id}/assignments",
    response_model=AssignmentOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_assignment(
    experiment_id: UUID,
    payload: AssignmentCreateIn,
    request: Request,
    response: Response,
    ctx: RequestContext = Depends(require_user),
) -> AssignmentOut:
    """申请分臂；同一三元组重放返回原臂（200），实验停止后新分配 409。"""

    assignment, created = await _service(request).assign(
        ctx,
        experiment_id,
        payload.block_key,
    )
    if not created:
        # 幂等重放：凭证不变，只把状态码降为 200。
        response.status_code = status.HTTP_200_OK
    return _assignment_out(assignment)


@router.get(
    "/{experiment_id}/assignments/me",
    response_model=AssignmentOut,
)
async def get_my_assignment(
    experiment_id: UUID,
    request: Request,
    ctx: RequestContext = Depends(require_user),
    block_key: str = Query(min_length=1, max_length=64),
) -> AssignmentOut:
    assignment = await _service(request).get_assignment(
        ctx,
        experiment_id,
        block_key,
    )
    if assignment is None:
        raise NotFound("assignment_not_found", "该知识块还没有分臂记录")
    return _assignment_out(assignment)