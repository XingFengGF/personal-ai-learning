"""HTTP 边界模型（只服务 ``/api/v1/evaluation``，不是领域模型）。"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from app.kernel.contracts.context import RequestContext
from app.kernel.errors import ValidationFailed
from app.modules.evaluation.contracts import (
    COLD_START_SPLITS,
    METRICS_VERSION,
    RUNNER_VERSION,
    SUPPORTED_MODELS,
    ColdStartSplit,
    DatasetSource,
    EvaluationRequest,
)


class EvaluationRecordIn(BaseModel):
    """一条评估记录；字段名同时接受 snake_case 与 camelCase。"""

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    user_id: str = Field(
        validation_alias=AliasChoices("user_id", "userId", "user", "uid"),
        min_length=1,
        max_length=128,
    )
    question_id: str = Field(
        validation_alias=AliasChoices(
            "question_id", "questionId", "question", "item_id", "itemId"
        ),
        min_length=1,
        max_length=128,
    )
    knowledge_point_id: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "knowledge_point_id", "knowledgePointId", "kp_id", "kpId"
        ),
        max_length=128,
    )
    evidence_type: str = Field(
        default="E1",
        validation_alias=AliasChoices("evidence_type", "evidenceType", "type"),
        max_length=2,
    )
    is_correct: bool = Field(
        validation_alias=AliasChoices("is_correct", "isCorrect", "correct", "label")
    )
    created_at: datetime | None = Field(
        default=None,
        validation_alias=AliasChoices("created_at", "createdAt", "timestamp"),
    )
    order: int | None = Field(
        default=None,
        validation_alias=AliasChoices("order", "seq", "sequence", "index"),
    )
    space_id: str | None = Field(
        default=None,
        validation_alias=AliasChoices("space_id", "spaceId"),
        max_length=64,
    )

    def to_mapping(self) -> dict[str, Any]:
        return {
            "user_id": self.user_id,
            "question_id": self.question_id,
            "knowledge_point_id": self.knowledge_point_id,
            "evidence_type": self.evidence_type,
            "is_correct": self.is_correct,
            "created_at": self.created_at,
            "order": self.order,
            "space_id": self.space_id,
        }


class EvaluationRequestIn(BaseModel):
    """``POST /run`` 的请求体。

    刻意**只允许** ``db`` 与 ``inline`` 两种来源：HTTP 接口不接受本地文件
    路径，避免把「读服务器任意文件」变成 admin 能力。文件来源走离线 CLI。
    """

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    dataset_source: Literal["db", "inline"] = "db"
    dataset_path: str | None = Field(default=None, max_length=512)
    dataset_name: str | None = Field(default=None, max_length=128)
    records: list[EvaluationRecordIn] | None = Field(default=None, max_length=5000)

    models: list[str] = Field(
        default_factory=lambda: ["rule_beta", "majority"],
        max_length=len(SUPPORTED_MODELS),
    )
    cold_start_splits: list[str] = Field(
        default_factory=lambda: [split.value for split in COLD_START_SPLITS],
        max_length=len(COLD_START_SPLITS),
    )

    min_samples: int = Field(default=1, ge=0, le=200000)
    min_samples_per_user: int = Field(default=1, ge=0, le=200000)
    min_samples_per_item: int = Field(default=1, ge=0, le=200000)
    max_records: int = Field(default=20000, ge=1, le=200000)

    train_fraction: float | None = Field(default=0.7, gt=0.0, lt=1.0)
    split_at: datetime | None = None

    ece_bins: int = Field(default=10, ge=2, le=50)
    bootstrap_resamples: int = Field(default=500, ge=0, le=5000)
    bootstrap_seed: int = 20260101
    half_life_days: float = Field(default=45.0, gt=0.0, le=3650.0)

    def to_domain(self, ctx: RequestContext) -> EvaluationRequest:
        """转成领域请求；路径/模型/口径的非法组合在这里变成 422。"""

        if self.dataset_path is not None:
            raise ValidationFailed(
                "file_source_not_allowed",
                "HTTP 接口不接受本地文件路径：请使用离线 CLI "
                "`python -m app.modules.evaluation.cli --dataset <path>`，"
                "或改用 dataset_source=db / inline",
                details={"dataset_path": self.dataset_path},
            )
        if not self.models:
            raise ValidationFailed(
                "models_required", "至少选择一个候选模型"
            )
        unknown = [name for name in self.models if name not in SUPPORTED_MODELS]
        if unknown:
            raise ValidationFailed(
                "unsupported_model",
                f"不支持的模型 {unknown}；可选：{', '.join(SUPPORTED_MODELS)}",
                details={"unknown": unknown, "supported": list(SUPPORTED_MODELS)},
            )

        splits: list[ColdStartSplit] = []
        for raw in self.cold_start_splits:
            try:
                splits.append(ColdStartSplit(raw))
            except ValueError as exc:
                raise ValidationFailed(
                    "unsupported_cold_start_split",
                    f"不支持的冷启动口径 {raw!r}；可选："
                    f"{', '.join(split.value for split in COLD_START_SPLITS)}",
                    details={"supported": [s.value for s in COLD_START_SPLITS]},
                ) from exc
        if not splits:
            raise ValidationFailed(
                "cold_start_splits_required", "至少选择一档冷启动口径"
            )

        source = DatasetSource(self.dataset_source)
        records: tuple[dict[str, Any], ...] = ()
        if source is DatasetSource.INLINE:
            records = tuple(
                record.to_mapping() for record in (self.records or [])
            )

        return EvaluationRequest(
            dataset_source=source,
            dataset_name=self.dataset_name,
            records=records,
            models=tuple(self.models),
            cold_start_splits=tuple(splits),
            min_samples=self.min_samples,
            min_samples_per_user=self.min_samples_per_user,
            min_samples_per_item=self.min_samples_per_item,
            max_records=self.max_records,
            space_id=str(ctx.space_id) if ctx.space_id else None,
            train_fraction=self.train_fraction,
            split_at=self.split_at,
            ece_bins=self.ece_bins,
            bootstrap_resamples=self.bootstrap_resamples,
            bootstrap_seed=self.bootstrap_seed,
            half_life_days=self.half_life_days,
        )


class ModelResultOut(BaseModel):
    model_name: str
    status: str
    reason: str | None = None
    sample_count: int
    metrics: dict[str, float | None]
    cold_start: dict[str, dict[str, float | None]]
    warnings: list[str]


class EvaluationReportOut(BaseModel):
    dataset_name: str
    dataset_source: str
    sample_count: int
    train_count: int
    test_count: int
    models: list[ModelResultOut]
    cold_start_splits: list[str]
    metrics_version: str
    runner_version: str
    duration_ms: float
    generated_at: datetime
    warnings: list[str]
    notes: dict[str, Any]


class BackendInfoOut(BaseModel):
    name: str
    import_name: str
    available: bool
    status: str
    model_implementation: str
    data_format: str
    license: str
    upstream: str
    requirement: str | None
    install_hint: str
    note: str


class BaselinesOut(BaseModel):
    module: str = "evaluation"
    mode: str = "offline"
    metrics_version: str = METRICS_VERSION
    runner_version: str = RUNNER_VERSION
    cold_start_splits: list[str] = Field(
        default_factory=lambda: [split.value for split in COLD_START_SPLITS]
    )
    local_models: list[str] = Field(default_factory=lambda: ["rule_beta", "majority"])
    backends: list[BackendInfoOut]


__all__ = [
    "BackendInfoOut",
    "BaselinesOut",
    "EvaluationRecordIn",
    "EvaluationReportOut",
    "EvaluationRequestIn",
    "ModelResultOut",
]