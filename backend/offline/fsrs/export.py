r"""``attempt_events`` → CSV/JSONL 导出（**只读**，绝不写库）。

生产库是 PostgreSQL，但 PoC 机器上现成的是 SQLite dev 库，所以这里用标准库
``sqlite3`` + ``mode=ro`` URI 打开数据库：**连接层就禁止写**，不依赖调用方
自觉，也不会因为误写触发 ``attempt_events`` 的写入口边界规则。

PostgreSQL 导出（生产数据）走一键 SQL，不引额外驱动：

.. code-block:: sql

    psql "$APP_DATABASE_URL" -c "\copy (
        SELECT attempt_id, space_id, user_id, question_id, knowledge_point_id,
               created_at, is_correct, evidence_type, hint_level_used, is_retest,
               duration_ms, viewed_solution_before_answer, weight_source,
               estimator_version
        FROM attempt_events
        WHERE space_id = '<space-uuid>'
        ORDER BY created_at, attempt_id
    ) TO 'attempts.csv' WITH (FORMAT csv, HEADER true)"

导出的 CSV 直接喂 ``python -m offline.fsrs.cli --input attempts.csv``。
"""

from __future__ import annotations

import argparse
import csv
import sqlite3
import sys
from pathlib import Path
from typing import Any, Final, Sequence

from .records import AttemptRow, parse_timestamp

__all__ = [
    "EXPORT_COLUMNS",
    "export_attempts_from_sqlite",
    "write_attempts_csv",
]

#: 导出列 = ``AttemptRow`` 的字段（顺序固定，便于 diff）。
EXPORT_COLUMNS: Final[tuple[str, ...]] = (
    "attempt_id",
    "space_id",
    "user_id",
    "question_id",
    "knowledge_point_id",
    "created_at",
    "is_correct",
    "evidence_type",
    "hint_level_used",
    "is_retest",
    "duration_ms",
    "viewed_solution_before_answer",
    "weight_source",
    "estimator_version",
)


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    if isinstance(value, (int, float)):
        return bool(int(value))
    text = str(value).strip().lower()
    return text in ("1", "true", "t", "yes", "y")


def _as_optional_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    return int(float(value))


def _optional_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def export_attempts_from_sqlite(
    db_path: str | Path,
    *,
    space_id: str | None = None,
    user_id: str | None = None,
    limit: int | None = None,
) -> list[AttemptRow]:
    """只读导出一份 SQLite 库里的 ``attempt_events``。"""

    target = Path(db_path)
    if not target.is_file():
        raise FileNotFoundError(f"SQLite 库不存在：{target}")
    if limit is not None and limit <= 0:
        raise ValueError(f"limit 必须 > 0，收到 {limit!r}")

    uri = f"file:{target.as_posix()}?mode=ro"
    try:
        connection = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as exc:  # pragma: no cover - 权限/损坏
        raise RuntimeError(f"无法只读打开 {target}：{exc}") from exc

    where: list[str] = []
    params: list[Any] = []
    # SQLAlchemy 的 ``Uuid(as_uuid=True)`` 在 SQLite 上存 32 位无横线小写 hex，
    # 直接传带横线的 UUID 会一条都匹配不上，这里统一规范化。
    if space_id:
        where.append("space_id = ?")
        params.append(space_id.replace("-", "").lower())
    if user_id:
        where.append("user_id = ?")
        params.append(user_id.replace("-", "").lower())

    sql = f"SELECT {', '.join(EXPORT_COLUMNS)} FROM attempt_events"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY created_at ASC, attempt_id ASC"
    if limit is not None:
        sql += " LIMIT ?"
        params.append(int(limit))

    try:
        cursor = connection.execute(sql, params)
        rows = cursor.fetchall()
    except sqlite3.OperationalError as exc:
        raise RuntimeError(
            f"读取 attempt_events 失败：{exc}；"
            "该库可能不是本项目的库，或尚未执行 alembic upgrade head"
        ) from exc
    finally:
        connection.close()

    attempts: list[AttemptRow] = []
    for raw in rows:
        record = dict(zip(EXPORT_COLUMNS, raw))
        attempts.append(
            AttemptRow(
                attempt_id=str(record["attempt_id"]),
                user_id=str(record["user_id"]),
                question_id=str(record["question_id"]),
                created_at=parse_timestamp(record["created_at"], where="created_at"),
                is_correct=_as_bool(record["is_correct"]),
                evidence_type=str(record["evidence_type"]),
                knowledge_point_id=_optional_str(record["knowledge_point_id"]),
                space_id=_optional_str(record["space_id"]),
                hint_level_used=_optional_str(record["hint_level_used"]) or "L0",
                is_retest=_as_bool(record["is_retest"]),
                duration_ms=_as_optional_int(record["duration_ms"]),
                viewed_solution_before_answer=_as_bool(
                    record["viewed_solution_before_answer"]
                ),
                weight_source=_optional_str(record["weight_source"]),
                estimator_version=_optional_str(record["estimator_version"]),
            )
        )
    return attempts


def write_attempts_csv(rows: Sequence[AttemptRow], path: str | Path) -> Path:
    """把导出的行写成 attempt 形态 CSV（可直接回灌 ``--input``）。"""

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(EXPORT_COLUMNS))
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    "attempt_id": row.attempt_id,
                    "space_id": row.space_id or "",
                    "user_id": row.user_id,
                    "question_id": row.question_id,
                    "knowledge_point_id": row.knowledge_point_id or "",
                    "created_at": row.created_at.isoformat(),
                    "is_correct": int(row.is_correct),
                    "evidence_type": row.evidence_type,
                    "hint_level_used": row.hint_level_used,
                    "is_retest": int(row.is_retest),
                    "duration_ms": "" if row.duration_ms is None else row.duration_ms,
                    "viewed_solution_before_answer": int(row.viewed_solution_before_answer),
                    "weight_source": row.weight_source or "",
                    "estimator_version": row.estimator_version or "",
                }
            )
    return target


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m offline.fsrs.export",
        description="从 SQLite 的 attempt_events 只读导出复习事件 CSV（离线 PoC 用）",
    )
    parser.add_argument("--sqlite", required=True, help="SQLite 数据库文件路径")
    parser.add_argument("--out", required=True, help="输出 CSV 路径")
    parser.add_argument("--space-id", default=None, help="只导出某个 space")
    parser.add_argument("--user-id", default=None, help="只导出某个用户")
    parser.add_argument("--limit", type=int, default=None, help="最多导出多少条")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        rows = export_attempts_from_sqlite(
            args.sqlite,
            space_id=args.space_id,
            user_id=args.user_id,
            limit=args.limit,
        )
    except (FileNotFoundError, RuntimeError, ValueError) as exc:
        print(f"[offline-fsrs] 导出失败：{exc}", file=sys.stderr)
        return 2
    target = write_attempts_csv(rows, args.out)
    print(f"[offline-fsrs] 导出 {len(rows)} 条 attempt_events -> {target}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())