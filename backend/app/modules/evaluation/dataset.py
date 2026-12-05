"""评估数据集的导出、解析与切分（项目书 7.6 / 16.2）。

数据来源有三类：

* **DB**：从 ``attempt_events`` 只读导出（``SELECT``，永不写）。本模块
  **不 import** ``attempts`` 的内部实现（边界门禁只允许对方 ``contracts``，
  而它没有暴露事件列表），所以用一张**独立的只读镜像 Table** 描述需要的列，
  放在自己的 ``MetaData`` 里，不参与 ``create_all``，也不影响任何迁移。
* **INLINE**：调用方直接给记录（HTTP ``POST /run``）。
* **JSONL / JSON / CSV**：本地文件，**只允许 CLI**（HTTP 不接受任意本地路径，
  避免把「读服务器任意文件」变成 admin 接口能力）。

记录字段（与任务书一致）：
``userId / questionId / knowledgePointId / evidenceType / isCorrect /
createdAt / order``。``order`` 是**该用户序列里的 1-based 交互序号**，由本
模块在加载时一次性计算；后续过滤与切分**绝不重算** ``order``，否则
``seqEnd5`` 口径会随切分漂移。
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence
from uuid import UUID

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    MetaData,
    String,
    Table,
    Uuid,
    select,
)

from app.kernel.contracts.evidence import EvidenceType
from app.kernel.db.database import Database
from app.kernel.errors import ValidationFailed
from app.modules.evaluation.contracts import (
    ColdStartSplit,
    DatasetSource,
    EvaluationRequest,
)

EVIDENCE_CODES: frozenset[str] = frozenset(item.value for item in EvidenceType)
_SUFFIX_KIND = {".jsonl": "jsonl", ".ndjson": "jsonl", ".json": "json", ".csv": "csv"}

_USER_KEYS = ("user_id", "userId", "user", "uid")
_QUESTION_KEYS = ("question_id", "questionId", "question", "item_id", "itemId")
_KP_KEYS = ("knowledge_point_id", "knowledgePointId", "kp_id", "kpId", "knowledge_point")
_EVIDENCE_KEYS = ("evidence_type", "evidenceType", "type")
_CORRECT_KEYS = ("is_correct", "isCorrect", "correct", "label")
_CREATED_KEYS = ("created_at", "createdAt", "timestamp", "time", "ts")
_ORDER_KEYS = ("order", "seq", "sequence", "index")
_SPACE_KEYS = ("space_id", "spaceId")

#: 只读镜像：与 ``attempts.models.AttemptEvent`` 的列名一一对应，
#: 只取评估需要的 8 列。独立 MetaData ⇒ 不参与建表、不触发冲突。
READ_METADATA = MetaData()
ATTEMPT_EVENTS_READ = Table(
    "attempt_events",
    READ_METADATA,
    Column("attempt_id", Uuid(as_uuid=True), primary_key=True),
    Column("space_id", Uuid(as_uuid=True)),
    Column("user_id", Uuid(as_uuid=True)),
    Column("question_id", Uuid(as_uuid=True)),
    Column("knowledge_point_id", Uuid(as_uuid=True)),
    Column("evidence_type", String(2)),
    Column("is_correct", Boolean),
    Column("created_at", DateTime(timezone=True)),
)


class DatasetError(ValidationFailed):
    """数据集为空 / 格式非法 / 切分后无样本；HTTP 映射为 422。

    只接一个位置参数（人类可读原因），``code`` 固定为 ``invalid_dataset``——
    调用方不要传 ``code=``，否则会不小心把消息写进 code。
    """

    code = "invalid_dataset"

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(
            code=type(self).code,
            message=message,
            details=details,
        )


# ---------------------------------------------------------------------------
# 记录
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class EvalRecord:
    """一条待评估的作答记录（已归一化）。"""

    user_id: str
    question_id: str
    knowledge_point_id: str | None
    evidence_type: str
    is_correct: bool
    created_at: datetime
    order: int
    space_id: str | None = None

    @property
    def label(self) -> int:
        return 1 if self.is_correct else 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "userId": self.user_id,
            "questionId": self.question_id,
            "knowledgePointId": self.knowledge_point_id,
            "evidenceType": self.evidence_type,
            "isCorrect": self.is_correct,
            "createdAt": self.created_at.isoformat(),
            "order": self.order,
            "spaceId": self.space_id,
        }


def as_utc(value: datetime) -> datetime:
    """naive 视为 UTC；aware 统一转 UTC（与 ``attempts.timeutil`` 同口径）。"""

    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def days_between(later: datetime, earlier: datetime) -> float:
    delta = as_utc(later) - as_utc(earlier)
    return max(0.0, delta.total_seconds() / 86400.0)


# ---------------------------------------------------------------------------
# 解析：CMapping → EvalRecord
# ---------------------------------------------------------------------------
def _pick(row: Mapping[str, Any], keys: Sequence[str]) -> tuple[bool, Any]:
    for key in keys:
        if key in row:
            value = row[key]
            if value is None:
                continue
            if isinstance(value, str) and not value.strip():
                continue
            return True, value
    return False, None


def _parse_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, float) and value in (0.0, 1.0):
        return bool(int(value))
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"true", "t", "1", "yes", "y"}:
            return True
        if lowered in {"false", "f", "0", "no", "n"}:
            return False
    return None


def _parse_timestamp(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return as_utc(value)
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(float(value), tz=timezone.utc)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith(("Z", "z")):
            text = f"{text[:-1]}+00:00"
        try:
            return as_utc(datetime.fromisoformat(text))
        except ValueError:
            return None
    return None


def _parse_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and float(value).is_integer():
        return int(value)
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value.strip())
    return None


def _as_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def records_from_mappings(
    rows: Iterable[Mapping[str, Any]],
    *,
    source: str = "inline",
    allow_missing_timestamps: bool = True,
) -> tuple[EvalRecord, ...]:
    """把原始行转成 :class:`EvalRecord`，校验后按用户重排并分配 ``order``。

    Raises:
        DatasetError: 缺关键字段 / 类型非法 / 时间戳部分缺失。
    """

    prepared: list[tuple[str, str, str | None, str, bool, datetime | None, int | None, str | None, int]] = []
    rows = list(rows)
    if not rows:
        return ()
    missing_timestamp_rows = 0
    for index, row in enumerate(rows):
        prefix = f"{source} 第 {index + 1} 行"
        has_user, raw_user = _pick(row, _USER_KEYS)
        user_id = _as_text(raw_user) if has_user else None
        if not user_id:
            raise DatasetError(f"{prefix}：缺少 userId（用户标识），无法用于离线评估")
        has_question, raw_question = _pick(row, _QUESTION_KEYS)
        question_id = _as_text(raw_question) if has_question else None
        if not question_id:
            raise DatasetError(f"{prefix}：缺少 questionId（题目标识）")
        _, raw_kp = _pick(row, _KP_KEYS)
        knowledge_point_id = _as_text(raw_kp)
        _, raw_evidence = _pick(row, _EVIDENCE_KEYS)
        evidence_type = (_as_text(raw_evidence) or "E1").upper()
        if evidence_type not in EVIDENCE_CODES:
            raise DatasetError(
                f"{prefix}：evidenceType={evidence_type!r} 非法，只能是 "
                f"{'/'.join(sorted(EVIDENCE_CODES))}"
            )
        has_correct, raw_correct = _pick(row, _CORRECT_KEYS)
        is_correct = _parse_bool(raw_correct) if has_correct else None
        if is_correct is None:
            raise DatasetError(
                f"{prefix}：isCorrect 必须是布尔值（true/false/1/0），收到 {raw_correct!r}"
            )
        _, raw_created = _pick(row, _CREATED_KEYS)
        created_at = _parse_timestamp(raw_created)
        if created_at is None:
            missing_timestamp_rows += 1
        _, raw_order = _pick(row, _ORDER_KEYS)
        explicit_order = _parse_int(raw_order)
        _, raw_space = _pick(row, _SPACE_KEYS)
        prepared.append(
            (
                user_id,
                question_id,
                knowledge_point_id,
                evidence_type,
                is_correct,
                created_at,
                explicit_order,
                _as_text(raw_space),
                index,
            )
        )

    if missing_timestamp_rows == len(prepared) and allow_missing_timestamps:
        # 完全没有时间列：用「序号秒」合成单调时间轴，保证顺序可复现。
        prepared = [
            (
                user,
                question,
                kp,
                evidence,
                correct,
                datetime(1970, 1, 1, tzinfo=timezone.utc)
                + timedelta(seconds=float(order if order is not None else index)),
                order,
                space,
                index,
            )
            for (
                user,
                question,
                kp,
                evidence,
                correct,
                _timestamp,
                order,
                space,
                index,
            ) in prepared
        ]
    elif 0 < missing_timestamp_rows < len(prepared):
        raise DatasetError(
            f"{source}：部分记录缺少 createdAt（{missing_timestamp_rows}/{len(prepared)}），"
            "请补齐时间戳或全部省略（全部省略时按序号合成时间轴）"
        )

    grouped: dict[str, list[tuple[Any, ...]]] = {}
    for item in prepared:
        grouped.setdefault(item[0], []).append(item)

    records: list[EvalRecord] = []
    for user_id, items in grouped.items():
        items.sort(
            key=lambda item: (
                item[5] or datetime(1970, 1, 1, tzinfo=timezone.utc),
                item[6] if item[6] is not None else 0,
                item[8],
            )
        )
        for position, item in enumerate(items, start=1):
            records.append(
                EvalRecord(
                    user_id=user_id,
                    question_id=item[1],
                    knowledge_point_id=item[2],
                    evidence_type=item[3],
                    is_correct=item[4],
                    created_at=item[5] or datetime(1970, 1, 1, tzinfo=timezone.utc),
                    order=position,
                    space_id=item[7],
                )
            )

    records.sort(key=lambda record: (record.created_at, record.user_id, record.order))
    return tuple(records)


# ---------------------------------------------------------------------------
# 文件加载（只给 CLI 用）
# ---------------------------------------------------------------------------
def load_records_from_jsonl(path: str | Path) -> tuple[EvalRecord, ...]:
    file_path = Path(path)
    rows: list[Mapping[str, Any]] = []
    # utf-8-sig：容忍 Windows / Excel 导出带的 BOM（第一行否则会解析失败）。
    with file_path.open("r", encoding="utf-8-sig") as handle:
        for line_number, line in enumerate(handle, start=1):
            text = line.strip()
            if not text:
                continue
            try:
                payload = json.loads(text)
            except json.JSONDecodeError as exc:
                raise DatasetError(
                    f"JSONL 第 {line_number} 行不是合法 JSON：{exc.msg}"
                ) from exc
            if not isinstance(payload, dict):
                raise DatasetError(f"JSONL 第 {line_number} 行必须是 JSON 对象")
            rows.append(payload)
    return records_from_mappings(rows, source=f"jsonl:{file_path.name}")


def load_records_from_json(path: str | Path) -> tuple[EvalRecord, ...]:
    file_path = Path(path)
    try:
        payload = json.loads(file_path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise DatasetError(f"JSON 解析失败：{exc.msg}") from exc
    if isinstance(payload, dict):
        inner = payload.get("records")
        if not isinstance(inner, list):
            raise DatasetError(
                "JSON 必须是记录数组，或含 'records' 数组的对象"
            )
        payload = inner
    if not isinstance(payload, list):
        raise DatasetError("JSON 顶层必须是数组")
    return records_from_mappings(
        [row for row in payload if isinstance(row, dict)],
        source=f"json:{file_path.name}",
    )


def load_records_from_csv(path: str | Path) -> tuple[EvalRecord, ...]:
    file_path = Path(path)
    with file_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        rows = [dict(row) for row in reader]
    if not rows:
        return ()
    return records_from_mappings(rows, source=f"csv:{file_path.name}")


def load_records_from_file(path: str | Path) -> tuple[EvalRecord, ...]:
    file_path = Path(path)
    if not file_path.is_file():
        raise DatasetError(f"数据集文件不存在：{file_path}")
    suffix = file_path.suffix.lower()
    kind = _SUFFIX_KIND.get(suffix)
    if kind == "jsonl":
        return load_records_from_jsonl(file_path)
    if kind == "json":
        return load_records_from_json(file_path)
    if kind == "csv":
        return load_records_from_csv(file_path)
    raise DatasetError(
        f"不支持的数据集格式 {suffix!r}；只支持 .jsonl / .json / .csv"
    )


# ---------------------------------------------------------------------------
# DB 导出（只读）
# ---------------------------------------------------------------------------
def _as_uuid(value: str | UUID, field: str) -> UUID:
    try:
        return value if isinstance(value, UUID) else UUID(str(value))
    except (ValueError, TypeError, AttributeError) as exc:
        raise DatasetError(f"{field}={value!r} 不是合法 UUID") from exc


async def load_records_from_db(
    db: Database,
    *,
    space_id: str | None = None,
    user_id: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = 20000,
) -> tuple[tuple[EvalRecord, ...], bool]:
    """从 ``attempt_events`` 只读导出；返回 ``(records, truncated)``。"""

    table = ATTEMPT_EVENTS_READ
    statement = select(
        table.c.space_id,
        table.c.user_id,
        table.c.question_id,
        table.c.knowledge_point_id,
        table.c.evidence_type,
        table.c.is_correct,
        table.c.created_at,
    ).order_by(table.c.created_at.asc(), table.c.attempt_id.asc())

    if space_id:
        statement = statement.where(table.c.space_id == _as_uuid(space_id, "space_id"))
    if user_id:
        statement = statement.where(table.c.user_id == _as_uuid(user_id, "user_id"))
    if since is not None:
        statement = statement.where(table.c.created_at >= as_utc(since))
    if until is not None:
        statement = statement.where(table.c.created_at <= as_utc(until))
    if limit and limit > 0:
        statement = statement.limit(int(limit) + 1)

    async with db.session() as session:
        result = await session.execute(statement)
        rows = result.all()

    truncated = bool(limit and limit > 0 and len(rows) > int(limit))
    if truncated:
        rows = rows[: int(limit)]

    mappings = [
        {
            "space_id": str(row[0]) if row[0] is not None else None,
            "user_id": str(row[1]),
            "question_id": str(row[2]),
            "knowledge_point_id": str(row[3]) if row[3] is not None else None,
            "evidence_type": str(row[4]),
            "is_correct": bool(row[5]),
            "created_at": row[6],
        }
        for row in rows
    ]
    return records_from_mappings(mappings, source="attempt_events"), truncated


# ---------------------------------------------------------------------------
# 数据集
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class EvalDataset:
    """不可变数据集；所有过滤/切分都返回新对象，``order`` 保持不变。"""

    name: str
    source: str
    records: tuple[EvalRecord, ...] = ()
    notes: tuple[str, ...] = ()
    truncated: bool = False
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __len__(self) -> int:
        return len(self.records)

    @property
    def empty(self) -> bool:
        return not self.records

    @property
    def users(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(record.user_id for record in self.records))

    @property
    def questions(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(record.question_id for record in self.records))

    def labels(self) -> list[int]:
        return [record.label for record in self.records]

    def item_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for record in self.records:
            counts[record.question_id] = counts.get(record.question_id, 0) + 1
        return counts

    def user_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for record in self.records:
            counts[record.user_id] = counts.get(record.user_id, 0) + 1
        return counts

    def with_records(
        self,
        records: Iterable[EvalRecord],
        *,
        name: str | None = None,
        note: str | None = None,
    ) -> "EvalDataset":
        notes = self.notes if note is None else (*self.notes, note)
        return replace(
            self,
            name=name or self.name,
            records=tuple(records),
            notes=notes,
        )

    # -- 过滤 ------------------------------------------------------------
    def filter_min_samples(
        self,
        *,
        min_samples: int = 1,
        min_samples_per_user: int = 1,
        min_samples_per_item: int = 1,
    ) -> "EvalDataset":
        """最小样本过滤。

        ``min_samples_per_user`` / ``min_samples_per_item`` 会**丢弃**人数/题数
        不足的分组；``min_samples`` 是硬门槛，低于它直接报可读错误（不要让
        用户拿 3 条样本去判断模型能不能切换流量）。
        """

        records = list(self.records)
        notes: list[str] = list(self.notes)

        if min_samples_per_user > 1:
            user_counts: dict[str, int] = {}
            for record in records:
                user_counts[record.user_id] = user_counts.get(record.user_id, 0) + 1
            dropped_users = [
                user for user, count in user_counts.items() if count < min_samples_per_user
            ]
            if dropped_users:
                records = [
                    record for record in records if record.user_id not in dropped_users
                ]
                notes.append(
                    f"按 min_samples_per_user={min_samples_per_user} 丢弃 "
                    f"{len(dropped_users)} 个用户的记录"
                )

        if min_samples_per_item > 1:
            item_counts: dict[str, int] = {}
            for record in records:
                item_counts[record.question_id] = (
                    item_counts.get(record.question_id, 0) + 1
                )
            dropped_items = [
                item for item, count in item_counts.items() if count < min_samples_per_item
            ]
            if dropped_items:
                records = [
                    record
                    for record in records
                    if record.question_id not in dropped_items
                ]
                notes.append(
                    f"按 min_samples_per_item={min_samples_per_item} 丢弃 "
                    f"{len(dropped_items)} 道题的记录"
                )

        if min_samples > 1 and len(records) < min_samples:
            raise DatasetError(
                f"过滤后样本数 {len(records)} 少于 min_samples={min_samples}；"
                "请放宽筛选条件或降低 min_samples"
            )

        return replace(self, records=tuple(records), notes=tuple(notes))

    # -- 时间切分 --------------------------------------------------------
    def time_split(
        self,
        *,
        fraction: float | None = 0.7,
        at: datetime | None = None,
    ) -> tuple["EvalDataset", "EvalDataset"]:
        """按时间切分 ``(train, test)``。

        * ``at`` 给了就按截止时刻切（``created_at < at`` 为训练集）；
        * 否则按 ``fraction`` 在全局时间轴上切；
        * ``fraction`` 与 ``at`` 都为 ``None``：不切分，训练集为空、
          测试集是全集（滚动评估，预测只看该条之前的事件，无前视泄漏）。
        """

        if at is not None:
            cutoff = as_utc(at)
            train_records = [
                record for record in self.records if record.created_at < cutoff
            ]
            test_records = [
                record for record in self.records if record.created_at >= cutoff
            ]
            note = f"时间切分：created_at < {cutoff.isoformat()} 为训练集"
        elif fraction is not None:
            if not 0.0 < fraction < 1.0:
                raise DatasetError("fraction 必须在 (0, 1)；不切分请传 None")
            ordered = sorted(
                self.records,
                key=lambda record: (record.created_at, record.user_id, record.order),
            )
            cutoff_index = int(len(ordered) * fraction)
            train_records = ordered[:cutoff_index]
            test_records = ordered[cutoff_index:]
            note = (
                f"时间切分：前 {cutoff_index}/{len(ordered)} 条（fraction={fraction}）"
                "为训练集"
            )
        else:
            train_records = []
            test_records = list(self.records)
            note = "未做时间切分：全量按时间顺序滚动评估"

        train = EvalDataset(
            name=f"{self.name}:train",
            source=self.source,
            records=tuple(train_records),
            notes=self.notes,
            truncated=self.truncated,
        )
        test = EvalDataset(
            name=f"{self.name}:test",
            source=self.source,
            records=tuple(test_records),
            notes=(*self.notes, note),
            truncated=self.truncated,
        )
        return train, test

    # -- 冷启动三档 ------------------------------------------------------
    def cold_start_subset(
        self,
        split: ColdStartSplit | str,
        *,
        train: "EvalDataset | None" = None,
        seq_length: int = 5,
        item_max: int = 5,
    ) -> "EvalDataset":
        """返回该档口径下的**评估子集**（``order`` 沿用加载时的值）。

        ``queNum5`` 的「出现次数」按 ``train`` 统计；没有训练集时按本数据集
        统计，并写一条 note 说明退化了（报告会把它变成告警）。
        """

        target = ColdStartSplit(split)
        user_cold = [record for record in self.records if record.order <= seq_length]

        if target is ColdStartSplit.SEQ_END_5:
            return self.with_records(
                user_cold,
                name=f"{self.name}:seqEnd5",
                note=f"seqEnd5：保留 order <= {seq_length} 的记录",
            )

        counting_set = train.records if train is not None and train.records else self.records
        counts: dict[str, int] = {}
        for record in counting_set:
            counts[record.question_id] = counts.get(record.question_id, 0) + 1
        cold_items = {
            question_id
            for question_id, count in counts.items()
            if count <= item_max
        }
        degraded = train is None or not train.records
        suffix = "（无训练集，按评估集计数）" if degraded else ""

        if target is ColdStartSplit.QUE_NUM_5:
            selected = [
                record for record in self.records if record.question_id in cold_items
            ]
            return self.with_records(
                selected,
                name=f"{self.name}:queNum5",
                note=(
                    f"queNum5：训练集中出现 <= {item_max} 次的题目"
                    f"（{len(cold_items)} 道）{suffix}"
                ),
            )

        selected_double = [
            record
            for record in user_cold
            if record.question_id in cold_items
        ]
        return self.with_records(
            selected_double,
            name=f"{self.name}:double_cold",
            note=(
                f"double_cold：order <= {seq_length} 且题目在训练集出现 <= {item_max} 次"
                f"{suffix}"
            ),
        )


# ---------------------------------------------------------------------------
# 统一入口：按 request 加载数据集
# ---------------------------------------------------------------------------
async def load_eval_dataset(
    db: Database | None,
    request: EvaluationRequest,
) -> EvalDataset:
    """按 ``request.dataset_source`` 加载数据集。"""

    source = request.dataset_source
    name = request.dataset_name or source.value

    if source is DatasetSource.DB:
        if db is None:
            raise DatasetError(
                "db 数据源需要数据库连接；离线 CLI 请确认 APP_DATABASE_URL 已配置"
            )
        if not request.space_id:
            # 离线评估按 space 隔离（项目书 16.3：跨 space 泄露必须为 0）。
            records, truncated = await load_records_from_db(
                db,
                user_id=request.user_id,
                since=request.since,
                until=request.until,
                limit=request.max_records,
            )
            notes = ("未指定 space_id：导出跨 space 事件（仅限离线排障）",)
        else:
            records, truncated = await load_records_from_db(
                db,
                space_id=request.space_id,
                user_id=request.user_id,
                since=request.since,
                until=request.until,
                limit=request.max_records,
            )
            notes = (f"space_id={request.space_id}（已按空间过滤）",)
        return EvalDataset(
            name=request.dataset_name or "attempt_events",
            source=source.value,
            records=records,
            notes=notes,
            truncated=truncated,
            metadata={"space_id": request.space_id, "limit": request.max_records},
        )

    if source is DatasetSource.INLINE:
        records = records_from_mappings(request.records, source="inline")
        if not records:
            raise DatasetError(
                "评估数据集为空：inline 记录为 0 条。请先导出 attempt_events，"
                "或检查 min_samples / 时间过滤条件。"
            )
        return EvalDataset(
            name=name,
            source=source.value,
            records=records,
            metadata={"space_id": request.space_id},
        )

    if not request.dataset_path:
        raise DatasetError(f"数据源 {source.value} 需要 dataset_path")

    records = load_records_from_file(request.dataset_path)
    if not records:
        raise DatasetError(
            f"评估数据集为空：{request.dataset_path} 里没有有效记录。"
        )
    return EvalDataset(
        name=request.dataset_name or Path(request.dataset_path).name,
        source=source.value,
        records=records,
        metadata={"path": str(request.dataset_path)},
    )


__all__ = [
    "ATTEMPT_EVENTS_READ",
    "DatasetError",
    "EVIDENCE_CODES",
    "EvalDataset",
    "EvalRecord",
    "as_utc",
    "days_between",
    "load_eval_dataset",
    "load_records_from_csv",
    "load_records_from_db",
    "load_records_from_file",
    "load_records_from_json",
    "load_records_from_jsonl",
    "records_from_mappings",
]