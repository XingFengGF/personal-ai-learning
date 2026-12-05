"""Pydantic 请求/响应模型（``/api/v1/projects``）。

响应统一用 ``metadata`` 字段（ORM 属性叫 ``project_metadata``），对外契约与
项目书保持一致；写接口不接受 ``user_id`` / ``space_id``，身份只来自
:class:`~app.kernel.contracts.context.RequestContext`。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

ProjectStatus = Literal["active", "completed", "archived"]
MilestoneStatus = Literal["pending", "completed"]
EvidenceType = Literal["E6"]

#: 完成里程碑时允许的 E6 证据类型；V1 只支持项目/实践成果。
ALLOWED_EVIDENCE_TYPES: tuple[str, ...] = ("E6",)


def _check_url(value: str | None) -> str | None:
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    if len(text) > 500:
        raise ValueError("github_url 最长 500 字符")
    if not text.startswith(("http://", "https://", "git@", "ssh://")):
        raise ValueError("github_url 必须是 http(s)/git@/ssh:// 开头的地址")
    return text


class ProjectCreateIn(BaseModel):
    """创建项目；``status`` 只允许 ``active`` 作为初始态。"""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=8000)
    status: Literal["active"] = "active"
    project_type: str = Field(default="other", max_length=48)
    github_url: str | None = None
    started_at: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("github_url")
    @classmethod
    def _validate_url(cls, value: str | None) -> str | None:
        return _check_url(value)

    @field_validator("title")
    @classmethod
    def _strip_title(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("title 不能为空")
        return text


class ProjectPatchIn(BaseModel):
    """局部更新；``status`` 迁移由 service 的状态机校验。"""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=8000)
    status: ProjectStatus | None = None
    project_type: str | None = Field(default=None, max_length=48)
    github_url: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    metadata: dict[str, Any] | None = None
    clear_github_url: bool = False
    clear_started_at: bool = False
    clear_completed_at: bool = False

    @field_validator("github_url")
    @classmethod
    def _validate_url(cls, value: str | None) -> str | None:
        return _check_url(value)


class ProjectOut(BaseModel):
    """项目投影（列表/详情/写回同一形状）。"""

    id: UUID
    space_id: UUID
    user_id: UUID
    title: str
    description: str | None
    status: str
    project_type: str
    github_url: str | None
    started_at: datetime | None
    completed_at: datetime | None
    metadata: dict[str, Any]
    milestones_total: int = 0
    milestones_completed: int = 0
    progress: float = 0.0
    created_at: datetime
    updated_at: datetime


class MilestoneCreateIn(BaseModel):
    """新建里程碑；``order`` 省略时追加到末尾。"""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=8000)
    target_date: datetime | None = None
    order: int | None = Field(default=None, ge=0)

    @field_validator("title")
    @classmethod
    def _strip_title(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("title 不能为空")
        return text


class MilestonePatchIn(BaseModel):
    """里程碑局部更新；**不允许**直接把状态改成 completed。"""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=8000)
    target_date: datetime | None = None
    order: int | None = Field(default=None, ge=0)
    clear_target_date: bool = False


class MilestoneCompleteIn(BaseModel):
    """完成里程碑并落 E6 证据。

    ``evidence_type`` 只接受 ``E6``（项目/实践成果）；``step_records`` 是
    客观判分记录（例如沙箱用例通过数、提交哈希、评分细则），``objective``
    标记该 E6 是否走客观判分（对应 kernel 的 ``E6`` 0.85 / 0.60 两档口径）。
    """

    model_config = ConfigDict(extra="forbid")

    evidence_type: EvidenceType = "E6"
    step_records: dict[str, Any] = Field(default_factory=dict)
    objective: bool = True
    evidence: dict[str, Any] = Field(default_factory=dict)
    note: str | None = Field(default=None, max_length=2000)


class MilestoneOut(BaseModel):
    id: UUID
    project_id: UUID
    title: str
    description: str | None
    status: str
    target_date: datetime | None
    completed_at: datetime | None
    evidence: dict[str, Any]
    order: int
    created_at: datetime
    updated_at: datetime


class NextMilestoneOut(BaseModel):
    """概览里的「下一个待办里程碑」轻量投影。"""

    id: UUID
    title: str
    status: str
    target_date: datetime | None
    order: int


class ProjectSummaryOut(BaseModel):
    """项目概览：里程碑进度 + E6 证据计数 + 时间线。"""

    project_id: UUID
    space_id: UUID
    user_id: UUID
    title: str
    status: str
    project_type: str
    github_url: str | None
    milestones_total: int
    milestones_completed: int
    milestones_pending: int
    progress: float
    evidence_counts: dict[str, int]
    started_at: datetime | None
    completed_at: datetime | None
    last_milestone_completed_at: datetime | None
    next_milestone: NextMilestoneOut | None
    created_at: datetime
    updated_at: datetime


class ProjectListOut(BaseModel):
    items: list[ProjectOut]
    total: int
    limit: int
    offset: int


class DeleteOut(BaseModel):
    deleted: bool = True
    id: UUID