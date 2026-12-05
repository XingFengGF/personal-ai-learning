"""离线评估命令行（**不发任何网络请求**）。

用法::

    cd backend
    uv run python -m app.modules.evaluation.cli --help
    uv run python -m app.modules.evaluation.cli \
        --dataset db --space-id <uuid> --models rule_beta,majority \
        --out report.json
    uv run python -m app.modules.evaluation.cli \
        --dataset tests/fixtures/eval_cold_start.json \
        --models rule_beta,majority,pybkt --out /tmp/eval.json

退出码：``0`` 成功（报告已写出），``1`` 任何失败（数据集为空、文件不存在、
未知模型、数据库不可达……）。失败信息只打 stderr 一行可读原因，不输出堆栈，
避免在 CI 日志里泄露路径细节。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Sequence

from app.modules.evaluation.contracts import (
    COLD_START_SPLITS,
    SUPPORTED_MODELS,
    ColdStartSplit,
    DatasetSource,
    EvaluationReport,
    EvaluationRequest,
)
from app.modules.evaluation.runner import OfflineEvaluationRunner

_KNOWN_SUFFIXES = {".jsonl", ".ndjson", ".json", ".csv"}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.modules.evaluation.cli",
        description=(
            "离线评估：规则贝叶斯 / 多数类基线 + 可选 pyBKT / py-irt / PyEdmine。"
            "只读、离线、无网络请求；报告写到 --out。"
        ),
        epilog=(
            "冷启动三档：seqEnd5（用户前 5 次交互）/ queNum5（训练集低频题目）"
            " / double_cold（双冷）。口径定义见 "
            "docs/integrations/offline_evaluation.md。"
        ),
    )
    parser.add_argument(
        "--dataset",
        default=None,
        metavar="<path|db>",
        help="数据集：'db'（从 attempt_events 只读导出）或 .jsonl / .json / .csv 文件",
    )
    parser.add_argument(
        "--models",
        default="rule_beta,majority",
        help=f"逗号分隔的候选模型，可选：{', '.join(SUPPORTED_MODELS)}",
    )
    parser.add_argument(
        "--out",
        default=None,
        metavar="<report.json>",
        help="报告输出路径；省略时只打印摘要（不写文件）",
    )
    parser.add_argument(
        "--cold-start-splits",
        default=",".join(split.value for split in COLD_START_SPLITS),
        help="逗号分隔的冷启动档位，默认三档全跑",
    )
    parser.add_argument("--space-id", default=None, help="仅 db 数据源：按 space 过滤")
    parser.add_argument("--user-id", default=None, help="仅 db 数据源：只看单个用户")
    parser.add_argument("--max-records", type=int, default=20000, help="db 导出行数上限")
    parser.add_argument("--min-samples", type=int, default=1, help="总样本硬门槛")
    parser.add_argument(
        "--min-samples-per-user", type=int, default=1, help="按用户最小样本过滤"
    )
    parser.add_argument(
        "--min-samples-per-item", type=int, default=1, help="按题目最小样本过滤"
    )
    parser.add_argument(
        "--train-fraction",
        type=float,
        default=0.7,
        help="时间切分比例，默认 0.7；传 0 表示不切分（全量滚动评估）",
    )
    parser.add_argument(
        "--split-at",
        default=None,
        help="按截止时刻切分（ISO8601，如 2026-04-01T00:00:00Z）",
    )
    parser.add_argument("--ece-bins", type=int, default=10, help="ECE 分箱数")
    parser.add_argument(
        "--bootstrap-resamples", type=int, default=500, help="bootstrap 重采样次数"
    )
    parser.add_argument("--bootstrap-seed", type=int, default=20260101, help="bootstrap 种子")
    parser.add_argument("--half-life-days", type=float, default=45.0, help="Beta 衰减半衰期")
    parser.add_argument(
        "--check-backends",
        action="store_true",
        help="只打印可选后端可用性后退出（0=至少所需依赖在/不在都算正常）",
    )
    parser.add_argument("--quiet", action="store_true", help="只输出错误与报告路径")
    return parser


def _dataset_source(dataset: str) -> tuple[DatasetSource, str | None]:
    if dataset.strip().lower() == "db":
        return DatasetSource.DB, None
    path = Path(dataset)
    suffix = path.suffix.lower()
    if suffix not in _KNOWN_SUFFIXES:
        raise ValueError(
            f"不支持的数据集格式 {suffix or '(无后缀)'}；"
            "只支持 .jsonl / .json / .csv，或传 'db'"
        )
    if not path.is_file():
        raise FileNotFoundError(f"数据集文件不存在：{path}")
    return DatasetSource(suffix.lstrip(".").replace("ndjson", "jsonl")), str(path)


def _parse_moment(raw: str | None) -> datetime | None:
    if not raw:
        return None
    text = raw.strip()
    if text.endswith(("Z", "z")):
        text = f"{text[:-1]}+00:00"
    try:
        return datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"--split-at 不是合法 ISO8601 时间：{raw!r}") from exc


def build_request(args: argparse.Namespace) -> EvaluationRequest:
    source, path = _dataset_source(args.dataset)
    models = tuple(item.strip() for item in args.models.split(",") if item.strip())
    if not models:
        raise ValueError("--models 不能为空")
    unknown = [name for name in models if name not in SUPPORTED_MODELS]
    if unknown:
        raise ValueError(
            f"不支持的模型 {unknown}；可选：{', '.join(SUPPORTED_MODELS)}"
        )
    splits: list[ColdStartSplit] = []
    for raw in args.cold_start_splits.split(","):
        value = raw.strip()
        if not value:
            continue
        try:
            splits.append(ColdStartSplit(value))
        except ValueError as exc:
            raise ValueError(
                f"不支持的冷启动口径 {value!r}；可选："
                f"{', '.join(split.value for split in COLD_START_SPLITS)}"
            ) from exc
    if not splits:
        raise ValueError("至少选择一档冷启动口径")

    train_fraction = args.train_fraction if args.train_fraction > 0 else None
    return EvaluationRequest(
        dataset_source=source,
        dataset_path=path,
        dataset_name=None,
        models=models,
        cold_start_splits=tuple(splits),
        min_samples=args.min_samples,
        min_samples_per_user=args.min_samples_per_user,
        min_samples_per_item=args.min_samples_per_item,
        max_records=args.max_records,
        space_id=args.space_id,
        user_id=args.user_id,
        train_fraction=train_fraction,
        split_at=_parse_moment(args.split_at),
        ece_bins=args.ece_bins,
        bootstrap_resamples=args.bootstrap_resamples,
        bootstrap_seed=args.bootstrap_seed,
        half_life_days=args.half_life_days,
    )


async def _run_async(request: EvaluationRequest, database_url: str | None):
    from app.kernel.db.database import Database  # 延迟导入：--help 不建引擎

    database = Database(database_url) if database_url else None
    try:
        runner = OfflineEvaluationRunner(database)
        return await runner.run(request)
    finally:
        if database is not None:
            await database.dispose()


def _print_summary(report: EvaluationReport) -> None:
    print(
        f"dataset={report.dataset_name} source={report.dataset_source} "
        f"samples={report.sample_count} train={report.train_count} "
        f"test={report.test_count} elapsed={report.duration_ms:.1f}ms"
    )
    for result in report.models:
        if result.status != "ok":
            print(f"  {result.model_name:<10} skipped  {result.reason}")
            continue
        metrics = result.metrics
        print(
            "  {name:<10} ok  n={n}  auc={auc}  ece={ece}  "
            "coverage={coverage}  brier={brier}  monotonic={mono}".format(
                name=result.model_name,
                n=result.sample_count,
                auc=_fmt(metrics.get("auc")),
                ece=_fmt(metrics.get("ece")),
                coverage=_fmt(metrics.get("posterior_coverage")),
                brier=_fmt(metrics.get("brier")),
                mono=_fmt(metrics.get("calibration_monotonic")),
            )
        )
        for split, values in result.cold_start.items():
            print(
                f"      {split:<12} n={int(values.get('sample_size') or 0)} "
                f"auc={_fmt(values.get('auc'))} ece={_fmt(values.get('ece'))}"
            )
    for warning in report.warnings:
        print(f"  warning: {warning}")


def _fmt(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.4f}"


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.check_backends:
        from app.modules.evaluation.adapters import describe_backends

        payload = describe_backends()
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    if not args.dataset:
        parser.error("--dataset 必填（传 'db' 或 .jsonl/.json/.csv 文件路径）")

    try:
        request = build_request(args)
    except (ValueError, FileNotFoundError) as exc:
        print(f"参数错误：{exc}", file=sys.stderr)
        return 1

    database_url: str | None = None
    if request.dataset_source is DatasetSource.DB:
        from app.kernel.config.settings import Settings

        database_url = Settings().database_url

    try:
        report = asyncio.run(_run_async(request, database_url))
    except Exception as exc:  # noqa: BLE001 - CLI 只输出一行可读原因
        message = getattr(exc, "message", None)
        if not message:
            # 驱动/SQLAlchemy 的 str() 会带上 SQL 与参数，只取第一行，避免刷屏。
            first_line = (str(exc) or type(exc).__name__).splitlines()[0]
            message = first_line.strip()
        print(f"评估失败：{message}", file=sys.stderr)
        return 1

    if not args.quiet:
        _print_summary(report)

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(report.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"报告已写入 {out_path}")
    return 0


if __name__ == "__main__":  # pragma: no cover - 入口
    raise SystemExit(main())