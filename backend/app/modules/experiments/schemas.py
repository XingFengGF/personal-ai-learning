"""Pydantic 请求/响应模型（``/api/v1/experiments``）。

`space_id` / `user_id` / `arm` 永远来自服务端：请求体不接受任何身份或分臂
字段（``extra="forbid"``），客户端只能提供实验内容与块键。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ExperimentCreateIn(BaseModel):
    """创建一次实验（初始状态固定 ``draft``，启停走专门接口）。"""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    config: dict[str, Any] = Field(default_factory=dict)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("name 不能为空")
        return text


class ExperimentOut(BaseModel):
    id: UUID
    name: str
    space_id: UUID
    status: str
    config: dict[str, Any]
    started_at: datetime | None
    stopped_at: datetime | None
    schema_version: int
    created_at: datetime
    updated_at: datetime


class ExperimentListOut(BaseModel):
    items: list[ExperimentOut]
    total: int
    limit: int
    offset: int


class AssignmentCreateIn(BaseModel):
    """申请某个知识块的分臂；``arm`` 由服务端确定性计算，不可指定。"""

    model_config = ConfigDict(extra="forbid")

    block_key: str = Field(min_length=1, max_length=64)

    @field_validator("block_key")
    @classmethod
    def _strip_block_key(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("block_key 不能为空")
        return text


class AssignmentOut(BaseModel):
    experiment_id: UUID
    user_id: UUID
    block_key: str
    arm: str
    assigned_at: datetime