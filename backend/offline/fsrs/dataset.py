"""输入数据：CSV / JSONL 载入 + 复习序列构造（排序、去重、会话合并）。

输入两种形态，自动识别：

1. **attempt 形态**（``attempt_events`` 导出，首选）
   必需列：``attempt_id``, ``user_id``, ``question_id``, ``created_at``,
   ``is_correct``, ``evidence_type``；可选：``knowledge_point_id``,
   ``space_id``, ``hint_level_used``, ``is_retest``, ``duration_ms``,
   ``viewed_solution_before_answer``, ``weight_source``, ``estimator_version``。
2. **review-log 形态**（外部数据，已经是 FSRS 口径）
   必需列：``card_id``, ``rating``, ``review_time``。rating 由
   ``records.validate_rating`` 校验，非 1–4 直接报错。

列名大小写不敏感，常见别名可用（``timestamp`` / ``correct`` / ``kp`` …），
见 ``_ALIASES``。

序列口径（写进文档，避免 V2 接入时口径漂移）：

* **card 粒度**默认按知识点（``kp:{user_id}:{knowledge_point_id}``），因为
  生产侧 ``user_knowledge_states.next_review_at`` / ``sched_step`` 是**按考点**
  存的；缺 kp 的事件退回题目粒度 ``q:{user_id}:{question_id}``（计数可见）。
* **排序**：全局按 ``(review_time, attempt_id, card_id)`` 全序（``ReviewRecord.sort_key``），
  再按 ``card_id`` 分桶，因此同一张卡内部等价于 ``(review_time, attempt_id)``；
  时间相同用 attempt_id 兜底，保证同一份输入多次运行结果完全一致（无随机、无时区漂移）。
* **去重**：同一张卡上 ``review_time`` 完全相同的事件只保留第一条
  （``dropped_duplicates``）。
* **会话合并**：同一张卡上连续两条事件间隔 ``<= session_window_seconds``
  （默认 600 秒）视为同一次复习会话（"答错 → 立刻重做"），只保留**首条**
  的 rating 并把后者的条数累加到 ``merged_count``（``merged_sessions``）。
  保留首条而不是"最好的一条"，是为了不把失败后的重做答对粉饰成一次成功回忆。
"""

from __future__ import annotations

import csv
import json
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any, Final, Iterable, Mapping, Sequence

from .rating import (
    SLOW_RATIO_DEFAULT,
    map_attempts,
    slow_profile_for,
)
from .records import (
    AttemptRow,
    RatingMappingError,
    RatedAttempt,
    ReviewRecord,
    ReviewSequence,
    SequenceBuildResult,
    parse_timestamp,
)

__all__ = [
    "ATTEMPT_REQUIRED_COLUMNS",
    "CARD_UNITS",
    "REVIEW_LOG_REQUIRED_COLUMNS",
    "build_sequences",
    "build_sequences_from_review_log",
    "card_id_for",
    "detect_input_kind",
    "load_attempts",
    "load_input",
    "load_review_log",
    "to_fsrs_triples",
    "write_sequences_csv",
]

CARD_UNITS: Final[tuple[str, ...]] = ("kp", "question")

ATTEMPT_REQUIRED_COLUMNS: Final[tuple[str, ...]] = (
    "attempt_id",
    "user_id",
    "question_id",
    "created_at",
    "is_correct",
    "evidence_type",
)
REVIEW_LOG_REQUIRED_COLUMNS: Final[tuple[str, ...]] = (
    "card_id",
    "rating",
    "review_time",
)

#: 列名别名 → 规范列名（全部小写比较）。
_ALIASES: Final[dict[str, str]] = {
    "attempt": "attempt_id",
    "id": "attempt_id",
    "user": "user_id",
    "question": "question_id",
    "kp": "knowledge_point_id",
    "kp_id": "knowledge_point_id",
    "knowledge_point": "knowledge_point_id",
    "time": "created_at",
    "timestamp": "created_at",
    "reviewed_at": "created_at",
    "review_time": "created_at",
    "correct": "is_correct",
    "is_correct": "is_correct",
    "evidence": "evidence_type",
    "hint": "hint_level_used",
    "hint_level": "hint_level_used",
    "retest": "is_retest",
    "duration": "duration_ms",
    "viewed_solution": "viewed_solution_before_answer",
    "card": "card_id",
}

#: review-log 形态里 ``review_time`` 不能被别名成 ``created_at``。
_REVIEW_LOG_ALIASES: Final[dict[str, str]] = {
    **_ALIASES,
    "review_time": "review_time",
    "reviewed_at": "review_time",
    "time": "review_time",
    "timestamp": "review_time",
}

_TRUTHY: Final[frozenset[str]] = frozenset(
    {"1", "true", "t", "yes", "y", "是", "对", "correct"}
)
_FALSY: Final[frozenset[str]] = frozenset({"0", "false", "f", "no", "n", "否", "错"})


# --------------------------------------------------------------------------- io
def _canonical_columns(header: Sequence[str], aliases: Mapping[str, str]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for raw in header:
        key = str(raw).strip().lower()
        mapping[raw] = aliases.get(key, key)
    return mapping


def _read_table(path: Path) -> tuple[list[str], list[dict[str, Any]]]:
    suffix = path.suffix.lower()
    if suffix in (".jsonl", ".ndjson"):
        rows: list[dict[str, Any]] = []
        header: list[str] = []
        with path.open("r", encoding="utf-8-sig") as handle:
            for lineno, line in enumerate(handle, start=1):
                text = line.strip()
                if not text:
                    continue
                try:
                    payload = json.loads(text)
                except json.JSONDecodeError as exc:
                    raise RatingMappingError(
                        f"{path.name} 第 {lineno} 行不是合法 JSON：{exc.msg}"
                    ) from exc
                if not isinstance(payload, dict):
                    raise RatingMappingError(
                        f"{path.name} 第 {lineno} 行必须是 JSON 对象，收到 {type(payload).__name__}"
                    )
                rows.append(payload)
                for key in payload:
                    if key not in header:
                        header.append(key)
        if not rows:
            raise RatingMappingError(f"{path} 没有数据行")
        return header, rows

    if suffix == ".csv":
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames:
                raise RatingMappingError(f"{path} 缺少表头（CSV header）")
            header = [str(name) for name in reader.fieldnames]
            rows = [dict(row) for row in reader]
        if not rows:
            raise RatingMappingError(f"{path} 没有数据行")
        return header, rows

    raise RatingMappingError(
        f"不支持的输入后缀 {suffix!r}；只接受 .csv / .jsonl / .ndjson"
    )


def _as_bool(value: Any, *, where: str, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return bool(int(value))
    text = str(value).strip().lower()
    if not text:
        return default
    if text in _TRUTHY:
        return True
    if text in _FALSY:
        return False
    raise RatingMappingError(f"{where} 不是可识别的布尔值：{value!r}")


def _as_optional_int(value: Any) -> int | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return int(float(text))
    except ValueError as exc:
        raise RatingMappingError(f"duration_ms 不是数字：{value!r}") from exc


def _require(row: Mapping[str, Any], column: str, *, path: Path) -> Any:
    value = row.get(column)
    if value is None or (isinstance(value, str) and not value.strip()):
        raise RatingMappingError(f"{path.name} 缺少必需列 {column!r} 的值")
    return value


def load_attempts(path: str | Path) -> list[AttemptRow]:
    """读 CSV/JSONL，返回 ``AttemptRow`` 列表（未排序、未去重）。"""

    target = Path(path)
    if not target.is_file():
        raise FileNotFoundError(f"输入文件不存在：{target}")
    header, raw_rows = _read_table(target)
    columns = _canonical_columns(header, _ALIASES)
    canon = set(columns.values())
    missing = [name for name in ATTEMPT_REQUIRED_COLUMNS if name not in canon]
    if missing:
        raise RatingMappingError(
            f"{target.name} 缺少 attempt 形态必需列 {missing}；"
            f"现有列 {sorted(canon)}（review-log 形态需要 card_id/rating/review_time）"
        )

    attempts: list[AttemptRow] = []
    for index, raw in enumerate(raw_rows, start=2):
        row = {columns[key]: value for key, value in raw.items() if key in columns}
        where = f"{target.name} 第 {index} 行"
        attempts.append(
            AttemptRow(
                attempt_id=str(_require(row, "attempt_id", path=target)),
                user_id=str(_require(row, "user_id", path=target)),
                question_id=str(_require(row, "question_id", path=target)),
                created_at=parse_timestamp(
                    _require(row, "created_at", path=target), where=f"{where} created_at"
                ),
                is_correct=_as_bool(
                    _require(row, "is_correct", path=target), where=f"{where} is_correct"
                ),
                evidence_type=str(_require(row, "evidence_type", path=target)),
                knowledge_point_id=_text(row.get("knowledge_point_id")),
                space_id=_text(row.get("space_id")),
                hint_level_used=_text(row.get("hint_level_used")) or "L0",
                is_retest=_as_bool(row.get("is_retest"), where=f"{where} is_retest"),
                duration_ms=_as_optional_int(row.get("duration_ms")),
                viewed_solution_before_answer=_as_bool(
                    row.get("viewed_solution_before_answer"),
                    where=f"{where} viewed_solution_before_answer",
                ),
                weight_source=_text(row.get("weight_source")),
                estimator_version=_text(row.get("estimator_version")),
            )
        )
    return attempts


def _text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def load_review_log(path: str | Path) -> list[ReviewRecord]:
    """读已经是 FSRS 口径的外部数据（``card_id, rating, review_time``）。"""

    target = Path(path)
    if not target.is_file():
        raise FileNotFoundError(f"输入文件不存在：{target}")
    header, raw_rows = _read_table(target)
    columns = _canonical_columns(header, _REVIEW_LOG_ALIASES)
    canon = set(columns.values())
    missing = [name for name in REVIEW_LOG_REQUIRED_COLUMNS if name not in canon]
    if missing:
        raise RatingMappingError(
            f"{target.name} 缺少 review-log 必需列 {missing}；现有列 {sorted(canon)}"
        )

    records: list[ReviewRecord] = []
    for index, raw in enumerate(raw_rows, start=2):
        row = {columns[key]: value for key, value in raw.items() if key in columns}
        where = f"{target.name} 第 {index} 行"
        records.append(
            ReviewRecord(
                card_id=str(_require(row, "card_id", path=target)),
                rating=_require(row, "rating", path=target),
                review_time=parse_timestamp(
                    _require(row, "review_time", path=target), where=f"{where} review_time"
                ),
                attempt_id=_text(row.get("attempt_id")) or "",
                evidence_type=_text(row.get("evidence_type")) or "",
                user_id=_text(row.get("user_id")) or "",
                question_id=_text(row.get("question_id")) or "",
                knowledge_point_id=_text(row.get("knowledge_point_id")),
                is_correct=_as_bool(row.get("is_correct"), where=f"{where} is_correct", default=True),
                is_retest=_as_bool(row.get("is_retest"), where=f"{where} is_retest"),
            )
        )
    return records


def detect_input_kind(path: str | Path) -> str:
    """返回 ``"attempts"`` 或 ``"review_log"``；用于把输入路由到对应 loader。"""

    target = Path(path)
    header, _rows = _read_table(target)
    columns = _canonical_columns(header, _REVIEW_LOG_ALIASES)
    canon = set(columns.values())
    if {"card_id", "rating", "review_time"} <= canon:
        return "review_log"
    if "attempt_id" in canon and "evidence_type" in canon:
        return "attempts"
    raise RatingMappingError(
        f"{target.name} 既不是 attempt 形态（缺 attempt_id/evidence_type），"
        f"也不是 review-log 形态（缺 card_id/rating/review_time）；现有列 {sorted(canon)}"
    )


def load_input(path: str | Path) -> tuple[str, list[AttemptRow] | list[ReviewRecord]]:
    """自动识别形态并载入。"""

    kind = detect_input_kind(path)
    if kind == "review_log":
        return kind, load_review_log(path)
    return kind, load_attempts(path)


# ----------------------------------------------------------------- sequence
def card_id_for(attempt: AttemptRow, *, card_unit: str = "kp") -> str:
    """卡片标识：默认按知识点，缺 kp 时退回题目粒度。"""

    if card_unit not in CARD_UNITS:
        raise RatingMappingError(f"card_unit 只能是 {CARD_UNITS}，收到 {card_unit!r}")
    if card_unit == "kp":
        kp = (attempt.knowledge_point_id or "").strip()
        if kp:
            return f"kp:{attempt.user_id}:{kp}"
    return f"q:{attempt.user_id}:{attempt.question_id}"


def _finalize(
    records: Iterable[ReviewRecord],
    *,
    session_window_seconds: float,
) -> tuple[tuple[ReviewSequence, ...], dict[str, int]]:
    if session_window_seconds < 0:
        raise RatingMappingError(
            f"session_window_seconds 不能为负，收到 {session_window_seconds!r}"
        )

    ordered = sorted(records, key=lambda record: record.sort_key)
    stats = {
        "input_records": len(ordered),
        "kept_records": 0,
        "dropped_duplicates": 0,
        "merged_sessions": 0,
    }

    buckets: dict[str, list[ReviewRecord]] = {}
    for record in ordered:
        bucket = buckets.setdefault(record.card_id, [])
        if not bucket:
            bucket.append(record)
            continue
        last = bucket[-1]
        delta = (record.review_time - last.review_time).total_seconds()
        if delta == 0:
            stats["dropped_duplicates"] += 1
            continue
        if session_window_seconds > 0 and delta <= session_window_seconds:
            bucket[-1] = replace(
                last, merged_count=last.merged_count + record.merged_count
            )
            stats["merged_sessions"] += 1
            continue
        bucket.append(record)

    sequences = tuple(
        ReviewSequence(card_id=card_id, records=tuple(items))
        for card_id, items in sorted(buckets.items())
    )
    stats["kept_records"] = sum(len(sequence) for sequence in sequences)
    stats["cards"] = len(sequences)
    return sequences, stats


def build_sequences(
    attempts: Sequence[AttemptRow],
    *,
    card_unit: str = "kp",
    session_window_seconds: float = 600.0,
    slow_ratio: float = SLOW_RATIO_DEFAULT,
    e6_policy: str = "exclude",
) -> SequenceBuildResult:
    """attempt 形态：映射 rating → 构造序列（排序 / 去重 / 会话合并）。"""

    slow = slow_profile_for(attempts, ratio=slow_ratio)
    rated, rating_stats = map_attempts(attempts, slow=slow, e6_policy=e6_policy)

    records: list[ReviewRecord] = []
    kp_cards = 0
    question_cards = 0
    for decision in rated:
        record = _record_from_rating(decision, card_unit=card_unit)
        records.append(record)
        if record.card_id.startswith("kp:"):
            kp_cards += 1
        else:
            question_cards += 1

    sequences, seq_stats = _finalize(
        records, session_window_seconds=session_window_seconds
    )
    stats = {
        **rating_stats,
        **seq_stats,
        "rated_by_kp": kp_cards,
        "rated_by_question_fallback": question_cards,
        "slow_reference_samples": slow.sample_count,
    }
    return SequenceBuildResult(sequences=sequences, stats=stats)


def build_sequences_from_review_log(
    records: Sequence[ReviewRecord],
    *,
    session_window_seconds: float = 600.0,
) -> SequenceBuildResult:
    """review-log 形态：已有 rating，只做排序 / 去重 / 会话合并。"""

    sequences, seq_stats = _finalize(
        records, session_window_seconds=session_window_seconds
    )
    stats = {
        "input_rows": len(records),
        "rated_rows": len(records),
        "excluded_e6": 0,
        "retest_rows": sum(1 for record in records if record.is_retest),
        "slow_downgraded": 0,
        **seq_stats,
    }
    return SequenceBuildResult(sequences=sequences, stats=stats)


def _record_from_rating(decision: RatedAttempt, *, card_unit: str) -> ReviewRecord:
    attempt = decision.attempt
    return ReviewRecord(
        card_id=card_id_for(attempt, card_unit=card_unit),
        rating=decision.rating,
        review_time=attempt.created_at,
        attempt_id=attempt.attempt_id,
        evidence_type=attempt.evidence,
        user_id=attempt.user_id,
        question_id=attempt.question_id,
        knowledge_point_id=attempt.knowledge_point_id,
        is_correct=attempt.is_correct,
        is_retest=attempt.is_retest,
    )


def to_fsrs_triples(
    sequences: Sequence[ReviewSequence],
) -> list[tuple[str, int, datetime]]:
    """转成 FSRS 需要的 ``(card_id, rating, review_time)`` 列表。"""

    return [
        (record.card_id, record.rating, record.review_time)
        for sequence in sequences
        for record in sequence.records
    ]


def write_sequences_csv(sequences: Sequence[ReviewSequence], path: str | Path) -> Path:
    """把映射后的序列落成 CSV，便于审计"哪条事件被映射成了哪一档"。"""

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "card_id",
        "rating",
        "review_time",
        "attempt_id",
        "evidence_type",
        "is_correct",
        "is_retest",
        "merged_count",
        "user_id",
        "question_id",
        "knowledge_point_id",
    ]
    with target.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for sequence in sequences:
            for record in sequence.records:
                writer.writerow(
                    {
                        "card_id": record.card_id,
                        "rating": record.rating,
                        "review_time": record.review_time.isoformat(),
                        "attempt_id": record.attempt_id,
                        "evidence_type": record.evidence_type,
                        "is_correct": int(record.is_correct),
                        "is_retest": int(record.is_retest),
                        "merged_count": record.merged_count,
                        "user_id": record.user_id,
                        "question_id": record.question_id,
                        "knowledge_point_id": record.knowledge_point_id or "",
                    }
                )
    return target