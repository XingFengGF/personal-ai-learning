"""参数 JSON 的结构定义、校验与原子写（**不落数据库**）。

为什么写文件而不是建表：

* 项目书 13.3 的正式接入形态是 ``fsrs_params(space_id, user_id, params,
  trained_on_count, trained_at)``，属于 **V2 迁移**；PoC 阶段建表会和正在
  并行的迁移/模块开发抢 ``alembic`` 版本号，属于典型的"PoC 拖累生产"。
* 离线脚本只写一个自带版本号的 JSON，V2 建表后提供一个 30 行的导入脚本即可
  回填，迁移风险为零。

结构（``schema_version = 1``）::

    {
      "schema_version": 1,
      "generated_at": "2026-12-04T13:00:00+00:00",
      "algorithm": "fsrs-4.5",
      "source": "builtin-coordinate-descent",
      "fitted": true,
      "params": [17 个浮点],
      "param_names": [17 个权重名，顺序与 params 对齐],
      "desired_retention": {"value": 0.9, "source": "cli", "note": "..."},
      "training": {"cards": 12, "reviews": 96, "train_cards": 9, "test_cards": 3,
                   "observations_train": 78, "observations_test": 12,
                   "observations_e1_e4": 70, "dropped_duplicates": 0,
                   "merged_sessions": 0},
      "fit_detail": {"reason": "...", "loss_after": 0.5, ...},
      "evaluation": {"observations": 12, "mean_predicted": 0.9, "mean_actual": 0.83,
                     "log_loss": 0.53, "brier": 0.19, "ece": 0.04, "mce": 0.12,
                     "bins": [...], "bin_monotonic": {...},
                     "rating_monotonic": {...}, "rating_pass_rates": {"1": {...}},
                     "mean_elapsed_days": 3.2, "verdict": "insufficient_data",
                     "verdict_reason": "..."},
      "baseline": {"constant": {"reference": false, "fit": {...}, "metrics": {...}},
                   "interval_bucket": {"reference": true, "fit": {...}, "metrics": {...}}},
      "comparison": {"interval_bucket": {"log_loss": {"fsrs": 0.5, "baseline": 0.6,
                      "relative_improvement": 0.16}, ...},
                     "criteria": {"reference_baseline": "interval_bucket",
                                  "ece_relative_improvement_min": 0.15,
                                  "ece_absolute_max": 0.05,
                                  "ece_relative_ok": true, "ece_absolute_ok": true,
                                  "passes": true}},
      "guardrails": {"min_events_for_personal_fit": 400, "reviews": 96,
                     "observations": 12, "e1_e4_observations": 0,
                     "enough_data": false, "dry_run": false,
                     "writes_database": false, "note": "..."},
      "rating_mapping": [{"evidence": "E1", "condition": "wrong", "rating": 1, ...}],
      "notes": ["..."]
    }

校验器是**发布门**：V2 导入脚本、影子运行对比、CI 都用它，所以宁可挑剔。
``rating_mapping`` 与 ``param_names`` 也在校验范围内——它们让报告能自证
"代码里的映射就是这个 JSON 里的映射"，不能被手工改坏。
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Final, Mapping, Sequence

from .builtin import (
    DEFAULT_PARAMS,
    PARAM_COUNT,
    PARAM_NAMES,
)
from .rating import rating_table

__all__ = [
    "DEFAULT_OUT_DIR",
    "DEFAULT_PARAMS_FILENAME",
    "PARAMS_SCHEMA_VERSION",
    "ParamsSchemaError",
    "build_payload",
    "default_params_path",
    "load_payload",
    "validate_payload",
    "write_payload",
]

PARAMS_SCHEMA_VERSION: Final[int] = 1
DEFAULT_PARAMS_FILENAME: Final[str] = "fsrs_params.json"

#: 默认输出目录：``backend/offline/fsrs/out/``（与 cwd 无关）。
DEFAULT_OUT_DIR: Final[Path] = Path(__file__).resolve().parent / "out"

_REQUIRED_TOP_LEVEL: Final[tuple[str, ...]] = (
    "schema_version",
    "generated_at",
    "algorithm",
    "source",
    "fitted",
    "params",
    "param_names",
    "desired_retention",
    "training",
    "evaluation",
    "baseline",
    "comparison",
    "guardrails",
    "rating_mapping",
    "notes",
)

_EVALUATION_METRICS: Final[tuple[str, ...]] = ("ece", "log_loss", "brier", "mce")


class ParamsSchemaError(ValueError):
    """参数 JSON 不符合 ``schema_version`` 约定。"""


def default_params_path(out_dir: str | Path | None = None) -> Path:
    base = Path(out_dir) if out_dir is not None else DEFAULT_OUT_DIR
    return base / DEFAULT_PARAMS_FILENAME


def _iso(moment: datetime | None) -> str:
    value = moment or datetime.now(tz=timezone.utc)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def build_payload(
    *,
    params: Sequence[float],
    source: str,
    fitted: bool,
    desired_retention: float,
    training: Mapping[str, Any],
    evaluation: Mapping[str, Any],
    baseline: Mapping[str, Any],
    guardrails: Mapping[str, Any],
    notes: Sequence[str],
    detail: Mapping[str, Any] | None = None,
    comparison: Mapping[str, Any] | None = None,
    desired_retention_source: str = "cli",
    algorithm: str = "fsrs-4.5",
    generated_at: datetime | None = None,
) -> dict[str, Any]:
    """组装 payload；不做校验（由 ``validate_payload`` 统一把关）。"""

    values = [round(float(value), 6) for value in params]
    payload: dict[str, Any] = {
        "schema_version": PARAMS_SCHEMA_VERSION,
        "generated_at": _iso(generated_at),
        "algorithm": algorithm,
        "source": source,
        "fitted": bool(fitted),
        "params": values,
        "param_names": list(PARAM_NAMES),
        "desired_retention": {
            "value": round(float(desired_retention), 6),
            "source": desired_retention_source,
            "note": (
                "V1 生产应从 spaces.settings.scheduler_poc.desired_retention 读取"
                "（初中 0.85 / 大学 0.92）；FSRS 内部不得硬编码"
            ),
        },
        "training": dict(training),
        "fit_detail": dict(detail or {}),
        "evaluation": dict(evaluation),
        "baseline": dict(baseline),
        "comparison": dict(comparison or {}),
        "guardrails": dict(guardrails),
        "rating_mapping": rating_table(),
        "notes": list(notes),
    }
    return payload


def _require_mapping(payload: Mapping[str, Any], key: str) -> Mapping[str, Any]:
    value = payload.get(key)
    if not isinstance(value, Mapping):
        raise ParamsSchemaError(f"字段 {key!r} 必须是对象，收到 {type(value).__name__}")
    return value


def _require_number(value: Any, key: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ParamsSchemaError(f"字段 {key!r} 必须是数字，收到 {value!r}")
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")):
        raise ParamsSchemaError(f"字段 {key!r} 必须是有限数，收到 {value!r}")
    return number


def _require_int(value: Any, key: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ParamsSchemaError(f"字段 {key!r} 必须是整数，收到 {value!r}")
    return value


def _validate_evaluation(evaluation: Mapping[str, Any]) -> None:
    for metric in _EVALUATION_METRICS:
        value = _require_number(evaluation.get(metric), f"evaluation.{metric}")
        if value < 0:
            raise ParamsSchemaError(f"字段 'evaluation.{metric}' 不能为负：{value}")
    if "bins" not in evaluation or not isinstance(evaluation.get("bins"), list):
        raise ParamsSchemaError("字段 'evaluation.bins' 必须是列表")
    for index, bin_ in enumerate(evaluation["bins"]):
        if not isinstance(bin_, Mapping):
            raise ParamsSchemaError(f"'evaluation.bins[{index}]' 必须是对象")
        _require_int(bin_.get("count"), f"evaluation.bins[{index}].count")
        predicted = bin_.get("mean_predicted")
        actual = bin_.get("mean_actual")
        if predicted is not None:
            _require_number(predicted, f"evaluation.bins[{index}].mean_predicted")
        if actual is not None:
            _require_number(actual, f"evaluation.bins[{index}].mean_actual")
    for key in ("bin_monotonic", "rating_monotonic"):
        block = _require_mapping(evaluation, key)
        if not isinstance(block.get("ok"), bool):
            raise ParamsSchemaError(f"字段 'evaluation.{key}.ok' 必须是布尔值")


def _validate_baseline(baseline: Mapping[str, Any]) -> None:
    for name in ("constant", "interval_bucket"):
        block = _require_mapping(baseline, name)
        metrics = _require_mapping(block, "metrics")
        for metric in ("log_loss", "brier"):
            value = _require_number(metrics.get(metric), f"baseline.{name}.metrics.{metric}")
            if value < 0:
                raise ParamsSchemaError(
                    f"字段 'baseline.{name}.metrics.{metric}' 不能为负：{value}"
                )


def validate_payload(payload: Mapping[str, Any]) -> Mapping[str, Any]:
    """校验 payload；通过则原样返回，失败抛 ``ParamsSchemaError``。"""

    if not isinstance(payload, Mapping):
        raise ParamsSchemaError(f"payload 必须是对象，收到 {type(payload).__name__}")
    missing = [key for key in _REQUIRED_TOP_LEVEL if key not in payload]
    if missing:
        raise ParamsSchemaError(f"缺少必需字段 {missing}")

    version = _require_int(payload.get("schema_version"), "schema_version")
    if version != PARAMS_SCHEMA_VERSION:
        raise ParamsSchemaError(
            f"schema_version 必须是 {PARAMS_SCHEMA_VERSION}，收到 {version}"
        )

    try:
        datetime.fromisoformat(str(payload.get("generated_at")))
    except ValueError as exc:
        raise ParamsSchemaError(
            f"字段 'generated_at' 不是 ISO-8601：{payload.get('generated_at')!r}"
        ) from exc

    for key in ("algorithm", "source"):
        value = payload.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ParamsSchemaError(f"字段 {key!r} 必须是非空字符串，收到 {value!r}")

    if not isinstance(payload.get("fitted"), bool):
        raise ParamsSchemaError(f"字段 'fitted' 必须是布尔值，收到 {payload.get('fitted')!r}")

    params = payload.get("params")
    if not isinstance(params, (list, tuple)):
        raise ParamsSchemaError(f"字段 'params' 必须是列表，收到 {type(params).__name__}")
    if len(params) != PARAM_COUNT:
        raise ParamsSchemaError(
            f"字段 'params' 必须有 {PARAM_COUNT} 个权重（FSRS-4.5），收到 {len(params)} 个"
        )
    for index, value in enumerate(params):
        _require_number(value, f"params[{index}]")

    names = payload.get("param_names")
    if not isinstance(names, (list, tuple)) or list(names) != list(PARAM_NAMES):
        raise ParamsSchemaError(
            "字段 'param_names' 必须与 FSRS-4.5 的 17 个权重名逐项一致（顺序不可换）"
        )

    rating_mapping = payload.get("rating_mapping")
    if not isinstance(rating_mapping, list) or not rating_mapping:
        raise ParamsSchemaError("字段 'rating_mapping' 必须是非空列表")
    for index, row in enumerate(rating_mapping):
        if not isinstance(row, Mapping):
            raise ParamsSchemaError(f"'rating_mapping[{index}]' 必须是对象")
        if not isinstance(row.get("evidence"), str) or not row["evidence"].strip():
            raise ParamsSchemaError(f"'rating_mapping[{index}].evidence' 必须是非空字符串")
        if not isinstance(row.get("reason"), str) or not row["reason"].strip():
            raise ParamsSchemaError(f"'rating_mapping[{index}].reason' 必须是非空字符串")
        rating = row.get("rating")
        if rating is not None and (
            isinstance(rating, bool) or not isinstance(rating, int)
            or rating not in (1, 2, 3, 4)
        ):
            raise ParamsSchemaError(
                f"'rating_mapping[{index}].rating' 只能是 1–4 或 null，收到 {rating!r}"
            )

    retention = _require_mapping(payload, "desired_retention")
    value = _require_number(retention.get("value"), "desired_retention.value")
    if not 0.0 < value < 1.0:
        raise ParamsSchemaError(f"字段 'desired_retention.value' 必须在 (0,1)，收到 {value}")
    if not isinstance(retention.get("source"), str):
        raise ParamsSchemaError("字段 'desired_retention.source' 必须是字符串")

    training = _require_mapping(payload, "training")
    for key in ("cards", "reviews"):
        count = _require_int(training.get(key), f"training.{key}")
        if count < 0:
            raise ParamsSchemaError(f"字段 'training.{key}' 不能为负：{count}")

    _validate_evaluation(_require_mapping(payload, "evaluation"))
    _validate_baseline(_require_mapping(payload, "baseline"))

    comparison = _require_mapping(payload, "comparison")
    criteria = _require_mapping(comparison, "criteria")
    if not isinstance(criteria.get("passes"), bool):
        raise ParamsSchemaError("字段 'comparison.criteria.passes' 必须是布尔值")
    for key in ("ece_relative_ok", "ece_absolute_ok"):
        if not isinstance(criteria.get(key), bool):
            raise ParamsSchemaError(f"字段 'comparison.criteria.{key}' 必须是布尔值")
    for key in ("ece_relative_improvement_min", "ece_absolute_max"):
        _require_number(criteria.get(key), f"comparison.criteria.{key}")

    guardrails = _require_mapping(payload, "guardrails")
    _require_int(guardrails.get("min_events_for_personal_fit"), "guardrails.min_events_for_personal_fit")
    if not isinstance(guardrails.get("enough_data"), bool):
        raise ParamsSchemaError("字段 'guardrails.enough_data' 必须是布尔值")

    notes = payload.get("notes")
    if not isinstance(notes, list) or any(not isinstance(item, str) for item in notes):
        raise ParamsSchemaError("字段 'notes' 必须是字符串列表")

    return payload


def write_payload(payload: Mapping[str, Any], path: str | Path) -> Path:
    """校验后原子写（临时文件 + ``os.replace``），避免半截 JSON。"""

    validate_payload(payload)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=False) + "\n"
    handle = tempfile.NamedTemporaryFile(
        "w",
        encoding="utf-8",
        dir=str(target.parent),
        prefix=target.name + ".",
        suffix=".tmp",
        delete=False,
    )
    try:
        with handle as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(handle.name, target)
    except BaseException:  # pragma: no cover - 清理临时文件
        Path(handle.name).unlink(missing_ok=True)
        raise
    return target


def load_payload(path: str | Path) -> dict[str, Any]:
    """读并校验一个参数 JSON。"""

    target = Path(path)
    if not target.is_file():
        raise FileNotFoundError(f"参数文件不存在：{target}")
    with target.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    return dict(validate_payload(payload))


def default_desired_retention_note() -> str:
    """给报告用的一句话（保持文档与默认值一致）。"""

    return (
        f"默认使用 FSRS 中性值 0.9；V1 生产读数来自 spaces.settings."
        f"scheduler_poc.desired_retention。当前 params 长度 {len(DEFAULT_PARAMS)}。"
    )