"""``/api/v1/assessment`` 路由（P1-5 能力测评 + P2-4 模拟套卷 + 报告）。

七条路由（创建 / 列表 / 详情 / 开始 / 作答 / 交卷 / 报告）全部走
:class:`AssessmentService` 契约；本路由**不**触碰 ``attempt_events``——证据由
服务层经 kernel ``EvidenceEventStore`` 写入。

身份边界：``user_id`` / ``space_id`` 只从 ``RequestContext`` 取；跨 space 的
测评内容不返回（``403 assessment_space_mismatch``），同 space 非本人
``403 assessment_forbidden``。
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from app.kernel.contracts.context import RequestContext
from app.kernel.errors import ServiceNotFound, Unauthorized
from app.kernel.http.security import space_guard
from app.modules.assessment.contracts import AssessmentService
from app.modules.assessment.schemas import (
    AssessmentAnswerIn,
    AssessmentCreateIn,
    AssessmentDetailOut,
    AssessmentListOut,
    AssessmentOut,
    AssessmentReportOut,
    assessment_detail_out,
    assessment_out,
    report_out,
)

router = APIRouter()


async def require_user(ctx: RequestContext = Depends(space_guard)) -> RequestContext:
    """``space_guard`` + 用户身份：测评的一切读写都属于某个账号。"""

    if ctx.user_id is None:
        raise Unauthorized("user_required", "该接口需要用户身份")
    return ctx


def _service(request: Request) -> AssessmentService:
    module_ctx = request.app.state.ctx.with_module("assessment")
    service = module_ctx.get_service(AssessmentService)
    if not isinstance(service, AssessmentService):
        raise ServiceNotFound(
            "assessment_service_unavailable", "AssessmentService 实现不可用"
        )
    return service


async def _detail(
    request: Request,
    ctx: RequestContext,
    assessment_id: UUID,
) -> AssessmentDetailOut:
    """详情投影：已交卷时附带报告（报告读接口仍可单独调用）。"""

    service = _service(request)
    view = await service.get(ctx, assessment_id)
    report = None
    if view.status in ("submitted", "graded"):
        report = await service.report(ctx, assessment_id)
    return assessment_detail_out(view, report)


# ---------------------------------------------------------------------------
# 创建 / 列表
# ---------------------------------------------------------------------------
@router.post("/", response_model=AssessmentDetailOut, status_code=201)
@router.post(
    "",
    response_model=AssessmentDetailOut,
    status_code=201,
    include_in_schema=False,
)
async def create_assessment(
    payload: AssessmentCreateIn,
    request: Request,
    ctx: RequestContext = Depends(require_user),
) -> AssessmentDetailOut:
    """创建测评：capability 按知识点选 10 题；mock_exam 按学段/学科选 20 题。"""

    service = _service(request)
    view = await service.create(ctx, payload.to_command())
    return assessment_detail_out(view)


@router.get("/", response_model=AssessmentListOut)
@router.get("", response_model=AssessmentListOut, include_in_schema=False)
async def list_assessments(
    request: Request,
    ctx: RequestContext = Depends(require_user),
    kind: str | None = Query(None, description="capability / mock_exam"),
    status: str | None = Query(None, description="draft/active/submitted/graded"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> AssessmentListOut:
    """本人 + 本 space 的测评列表。"""

    service = _service(request)
    views, total = await service.list_assessments(
        ctx, kind=kind, status=status, limit=limit, offset=offset
    )
    return AssessmentListOut(
        items=[assessment_out(view) for view in views],
        total=total,
        limit=limit,
        offset=offset,
    )


# ---------------------------------------------------------------------------
# 详情 / 生命周期
# ---------------------------------------------------------------------------
@router.get("/{assessment_id}", response_model=AssessmentDetailOut)
async def get_assessment(
    assessment_id: UUID,
    request: Request,
    ctx: RequestContext = Depends(require_user),
) -> AssessmentDetailOut:
    """测评详情（含题目预览与判分状态）。"""

    return await _detail(request, ctx, assessment_id)


@router.post("/{assessment_id}/start", response_model=AssessmentDetailOut)
async def start_assessment(
    assessment_id: UUID,
    request: Request,
    ctx: RequestContext = Depends(require_user),
) -> AssessmentDetailOut:
    """draft → active；重复开始幂等（不重置开始时间/截止时间）。"""

    service = _service(request)
    view = await service.start(ctx, assessment_id)
    return assessment_detail_out(view)


@router.post("/{assessment_id}/answer", response_model=AssessmentDetailOut)
async def answer_question(
    assessment_id: UUID,
    payload: AssessmentAnswerIn,
    request: Request,
    ctx: RequestContext = Depends(require_user),
) -> AssessmentDetailOut:
    """记录一题作答；判分统一在交卷时进行（作答阶段不回传正确性）。"""

    service = _service(request)
    view = await service.answer(
        ctx,
        assessment_id,
        question_id=payload.question_id,
        answer=payload.answer,
        duration_ms=payload.duration_ms,
    )
    return assessment_detail_out(view)


@router.post("/{assessment_id}/submit", response_model=AssessmentDetailOut)
async def submit_assessment(
    assessment_id: UUID,
    request: Request,
    ctx: RequestContext = Depends(require_user),
    force: bool = Query(
        False,
        description="超过时限时仍强制交卷（默认 409 time_limit_exceeded）",
    ),
) -> AssessmentDetailOut:
    """交卷：自动判分 + 写证据 + 生成报告 + 写 capability_results（幂等）。"""

    service = _service(request)
    view = await service.submit(ctx, assessment_id, force=force)
    report = None
    if view.status in ("submitted", "graded"):
        report = await service.report(ctx, assessment_id)
    return assessment_detail_out(view, report)


@router.get("/{assessment_id}/report", response_model=AssessmentReportOut)
async def get_report(
    assessment_id: UUID,
    request: Request,
    ctx: RequestContext = Depends(require_user),
) -> AssessmentReportOut:
    """报告：总分/正确率/知识点掌握变化/能力雷达/薄弱点（provisional）。"""

    service = _service(request)
    return report_out(await service.report(ctx, assessment_id))


__all__ = ["router"]