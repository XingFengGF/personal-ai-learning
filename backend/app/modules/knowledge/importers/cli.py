"""CLI for the knowledge-graph taxonomy importer.

Examples (run from ``backend/``)::

    # look at the flags
    uv run python -m app.modules.knowledge.importers.cli --help

    # validate + count, write nothing
    uv run python -m app.modules.knowledge.importers.cli \
        --path ../data/cn-math-taxonomy.json --format auto \
        --stage-tag middle --subject math --dry-run

    # real import, provenance recorded on every row
    uv run python -m app.modules.knowledge.importers.cli \
        --path ../data/cn-math-taxonomy.json \
        --stage-tag middle --subject math \
        --source-ref "cn-math-taxonomy@v2025.01.01" \
        --graph-version "middle-math-2025.01" \
        --license-ref "upstream data licence archived at docs/integrations/"

Exit codes: ``0`` success (including ``--dry-run``), ``2`` bad input
(parse/mapping/validation), ``1`` unexpected failure (database down, ...).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys

from app.kernel.config.settings import Settings
from app.kernel.db.database import Database
from app.modules.knowledge.importers.mapping import MappingError, load_preset
from app.modules.knowledge.importers.taxonomy import (
    DEFAULT_CHUNK_SIZE,
    FORMATS,
    ImportReport,
    TaxonomyError,
    import_taxonomy,
)

logger = logging.getLogger("knowledge.import_taxonomy")

PROG = "python -m app.modules.knowledge.importers.cli"

EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_BAD_INPUT = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=PROG,
        description=(
            "把外部知识图谱（cn-math-taxonomy 等）导入 knowledge_nodes / "
            "knowledge_edges。上游数据需自行获取并核对许可证，本仓库不内置。"
        ),
    )
    parser.add_argument(
        "--path",
        required=True,
        help="输入文件（.json / .jsonl / .csv / .tsv；'-' 读 stdin）",
    )
    parser.add_argument(
        "--format",
        default="auto",
        choices=list(FORMATS),
        help="输入格式，默认按后缀与内容自动识别",
    )
    parser.add_argument(
        "--mapping",
        default=None,
        help=(
            "字段映射 JSON，例如 "
            '{"node_id":"id","node_name":"name","parent_id":"parent"}'
        ),
    )
    parser.add_argument(
        "--preset",
        default=None,
        metavar="NAME",
        help=(
            "使用内置字段映射预设（见 importers/presets/，例如 cn_math_taxonomy）；"
            "与 --mapping 同时给出时 --mapping 优先"
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="只解析、校验并统计，不写数据库",
    )
    parser.add_argument(
        "--stage-tag",
        default=None,
        metavar="STAGE",
        help="学段标签（如 middle）；会覆盖文件内的 stage_tag",
    )
    parser.add_argument(
        "--subject",
        default=None,
        metavar="SUBJECT",
        help="学科（如 math）；文件内有 subject 时以本参数为准",
    )
    parser.add_argument(
        "--graph-version",
        default=None,
        metavar="VERSION",
        help="图谱版本，写入每一行（8.4 规则 3）",
    )
    parser.add_argument(
        "--source-ref",
        default=None,
        metavar="REF",
        help="来源标识，如 cn-math-taxonomy@v2025.01.01（8.4 规则 3）",
    )
    parser.add_argument(
        "--license-ref",
        default=None,
        metavar="REF",
        help="数据许可证归档说明（8.4 规则 4）；缺省时导入成功但会警告",
    )
    parser.add_argument(
        "--chunk-size",
        type=int,
        default=DEFAULT_CHUNK_SIZE,
        metavar="N",
        help=f"每批处理行数，默认 {DEFAULT_CHUNK_SIZE}（只影响进度与分批粒度）",
    )
    parser.add_argument(
        "--commit-every",
        type=int,
        default=0,
        metavar="N",
        help=(
            "每 N 行提交一个事务（默认 0 = 整批一个事务，失败整体回滚）；"
            "大批量导入时用，但失败只回滚最后一批"
        ),
    )
    parser.add_argument(
        "--database-url",
        default=None,
        metavar="URL",
        help="覆盖 settings.database_url（默认读环境/配置）",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="以 JSON 输出统计结果（便于脚本消费）",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="不打印分批进度",
    )
    return parser


def _print_report(report: ImportReport, *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2))
        return
    header = "dry-run（未写库）" if report.dry_run else "导入完成"
    print(f"taxonomy import {header}")
    print(f"  format={report.format} source={report.source}")
    print(
        "  nodes: "
        f"created={report.nodes_created} updated={report.nodes_updated} "
        f"total={report.total_nodes}"
    )
    print(
        "  edges: "
        f"created={report.edges_created} updated={report.edges_updated} "
        f"skipped={report.edges_skipped} "
        f"ignored={report.ignored_edges} total={report.total_edges}"
    )
    print(
        f"  stage_tag={report.stage_tag or '-'} "
        f"subject={report.subject or '-'} "
        f"cycles={report.cycles}"
    )
    print(
        f"  graph_version={report.graph_version or '-'} "
        f"source_ref={report.source_ref or '-'} "
        f"license_ref={report.license_ref or '-'}"
    )
    if report.warnings:
        print(f"  warnings={len(report.warnings)}")
        for warning in report.warnings:
            print(f"    - {warning}")
    else:
        print("  warnings=0")
    if report.dry_run:
        print("提示：--dry-run 只统计，数据库没有任何写入。")


def _resolve_mapping(args: argparse.Namespace) -> Any:
    """Explicit ``--mapping`` wins over a named ``--preset``."""

    if getattr(args, "mapping", None):
        return args.mapping
    preset = getattr(args, "preset", None)
    if preset:
        return load_preset(preset)
    return None


async def _run(args: argparse.Namespace) -> ImportReport:
    settings = Settings()
    database_url = args.database_url or settings.database_url
    database = Database(database_url)
    progress = None if args.quiet else (lambda line: print(f"  · {line}", flush=True))
    try:
        return await import_taxonomy(
            database,
            args.path,
            fmt=args.format,
            mapping=_resolve_mapping(args),
            dry_run=args.dry_run,
            graph_version=args.graph_version,
            source_ref=args.source_ref,
            license_ref=args.license_ref,
            stage_tag=args.stage_tag,
            subject=args.subject,
            chunk_size=max(1, args.commit_every or args.chunk_size),
            atomic=args.commit_every <= 0,
            on_progress=None if args.dry_run else progress,
        )
    finally:
        await database.dispose()


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")

    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        report = asyncio.run(_run(args))
    except MappingError as exc:
        print(f"字段映射失败：{exc}", file=sys.stderr)
        return EXIT_BAD_INPUT
    except TaxonomyError as exc:
        print(f"导入失败[{exc.code}]：{exc.message}", file=sys.stderr)
        if exc.detail:
            print(f"  详情：{json.dumps(exc.detail, ensure_ascii=False)}", file=sys.stderr)
        return EXIT_BAD_INPUT
    except FileNotFoundError as exc:
        print(f"文件不存在：{exc}", file=sys.stderr)
        return EXIT_BAD_INPUT
    except (ValueError, UnicodeDecodeError) as exc:
        print(f"输入无法处理：{exc}", file=sys.stderr)
        return EXIT_BAD_INPUT
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        logger.exception("taxonomy import 异常退出")
        print(f"导入异常：{type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_FAILURE
    _print_report(report, as_json=args.json)
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())