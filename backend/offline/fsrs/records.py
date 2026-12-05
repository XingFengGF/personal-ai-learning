"""离线 FSRS PoC 的纯数据结构（无第三方依赖，可独立单测）。

设计要点：

* ``AttemptRow`` 是 ``attempt_events`` 的**只读投影**，字段名与生产表一致，
  允许外部 CSV/JSONL 直接灌入。
* ``ReviewRecord`` 是 FSRS 需要的最小单元 ``(card_id, rating, review_time)``
  加上溯源字段（attempt_id / evidence_type / is_retest），便于回查。
* ``Observation`` 是一次"预测 vs 实际"的观测：预测保持率、实际是否通过、
  真实间隔天数。校准曲线与基线对比都吃同一种观测，保证同一批行可比。
* 所有时间一律转成 **UTC aware** ``datetime``：混用 naive/aware 排序会在
  跨时区数据上静默出错，这里在边界处一次修好。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Final

__all__ = [
    "AttemptRow",
    "Observation",
    "RatingMappingError",
    "RATING_LABELS",
    "RatedAttempt",
    "ReviewRecord",
    "ReviewSequence",
    "SequenceBuildResult",
    "UTC",
    "VALID_RATINGS",
    "elapsed_days",
    "ensure_utc",
    "parse_timestamp",
    "validate_rating",
]

UTC: Final = timezone.utc

#: FSRS 的 rating 只有 4 档（1..4）。
VALID_RATINGS: Final[tuple[int, ...]] = (1, 2, 3, 4)
RATING_LABELS: Final[dict[int, str]] = {
    1: "Again",
    2: "Hard",
    3: "Good",
    4: "Easy",
}


class RatingMappingError(ValueError):
    """rating 无法从作答事件推出，或外部数据里的 rating 非法。"""


def validate_rating(value: Any, *, where: str = "rating") -> int:
    """把 ``value`` 规范化成 ``1..4`` 的 ``int``，否则抛 ``RatingMappingError``。

    ``bool`` 是 ``int`` 的子类，必须显式拒绝（``True`` 会被当成 1）；
    浮点只接受整数值（``2.0`` 可以，``2.5`` 不行），避免静默截断。
    """

    if isinstance(value, bool):
        raise RatingMappingError(f"{where} 不能是布尔值：{value!r}（只允许 1–4）")
    if isinstance(value, float):
        if not value.is_integer():
            raise RatingMappingError(f"{where} 必须是整数 1–4，收到 {value!r}")
        rating = int(value)
    elif isinstance(value, int):
        rating = value
    elif isinstance(value, str):
        text = value.strip()
        try:
            rating = int(text)
        except ValueError as exc:
            raise RatingMappingError(
                f"{where} 必须是整数 1–4，收到 {value!r}"
            ) from exc
    else:
        raise RatingMappingError(f"{where} 类型不支持：{type(value).__name__} {value!r}")
    if rating not in VALID_RATINGS:
        raise RatingMappingError(
            f"{where} 必须是 1–4（Again/Hard/Good/Easy），收到 {value!r}"
        )
    return rating


def parse_timestamp(value: Any, *, where: str = "review_time") -> datetime:
    """解析 ISO-8601 字符串 / ``datetime``，返回 UTC aware ``datetime``。

    无时区信息的时间**按 UTC 解释**（项目书 8.x 全链路 UTC 存储；外部 CSV
    若来自本地时区，导出时就必须带偏移量，这里不猜）。
    """

    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        # Unix 秒 / 毫秒：>= 1e11 视为毫秒。
        seconds = float(value)
        if seconds > 1e11:
            seconds /= 1000.0
        moment = datetime.fromtimestamp(seconds, tz=UTC)
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            raise RatingMappingError(f"{where} 为空，无法解析时间")
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            moment = datetime.fromisoformat(text)
        except ValueError as exc:
            raise RatingMappingError(
                f"{where} 不是合法的 ISO-8601 时间：{value!r}"
            ) from exc
    else:
        raise RatingMappingError(f"{where} 类型不支持：{type(value).__name__}")

    return ensure_utc(moment)


def ensure_utc(moment: datetime) -> datetime:
    """naive → 视为 UTC；aware → 换算到 UTC。"""

    if moment.tzinfo is None:
        return moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


def elapsed_days(earlier: datetime, later: datetime) -> float:
    """两次复习的间隔天数（负数按 0 处理，避免时间乱序数据污染模型）。"""

    delta = later - earlier
    if not isinstance(delta, timedelta):  # pragma: no cover - 类型防御
        raise RatingMappingError("elapsed_days 需要两个 datetime")
    return max(delta.total_seconds() / 86400.0, 0.0)


@dataclass(frozen=True, slots=True)
class AttemptRow:
    """``attempt_events`` 的一行（只读投影）。"""

    attempt_id: str
    user_id: str
    question_id: str
    created_at: datetime
    is_correct: bool
    evidence_type: str
    knowledge_point_id: str | None = None
    space_id: str | None = None
    hint_level_used: str = "L0"
    is_retest: bool = False
    duration_ms: int | None = None
    viewed_solution_before_answer: bool = False
    weight_source: str | None = None
    estimator_version: str | None = None

    def __post_init__(self) -> None:
        if not str(self.attempt_id).strip():
            raise RatingMappingError("attempt_id 不能为空")
        if not str(self.user_id).strip():
            raise RatingMappingError(f"attempt_id={self.attempt_id!r} 缺少 user_id")
        if not str(self.question_id).strip():
            raise RatingMappingError(f"attempt_id={self.attempt_id!r} 缺少 question_id")

    @property
    def evidence(self) -> str:
        """规范化的证据类型（``E1``..``E6``），非法值抛错。"""

        text = str(self.evidence_type).strip().upper()
        if text not in ("E1", "E2", "E3", "E4", "E5", "E6"):
            raise RatingMappingError(
                f"attempt_id={self.attempt_id!r} 的 evidence_type={self.evidence_type!r} "
                "不是 E1–E6"
            )
        return text


@dataclass(frozen=True, slots=True)
class RatedAttempt:
    """一次作答的映射结果（rating + 可读理由，便于审计映射表）。"""

    attempt: AttemptRow
    rating: int
    reason: str

    def __post_init__(self) -> None:
        if self.rating not in VALID_RATINGS:  # pragma: no cover - 构造期防御
            raise RatingMappingError(f"RatedAttempt.rating 非法：{self.rating!r}")

    @property
    def label(self) -> str:
        return RATING_LABELS[self.rating]


@dataclass(frozen=True, slots=True)
class ReviewRecord:
    """FSRS 需要的一条复习记录 ``(card_id, rating, review_time)`` + 溯源。"""

    card_id: str
    rating: int
    review_time: datetime
    attempt_id: str = ""
    evidence_type: str = ""
    user_id: str = ""
    question_id: str = ""
    knowledge_point_id: str | None = None
    is_correct: bool = True
    is_retest: bool = False
    merged_count: int = 1

    def __post_init__(self) -> None:
        if not str(self.card_id).strip():
            raise RatingMappingError("card_id 不能为空")
        if not isinstance(self.review_time, datetime):
            raise RatingMappingError(
                f"card_id={self.card_id!r} 的 review_time 必须是 datetime，"
                f"收到 {type(self.review_time).__name__}"
            )
        # 就地规范化（frozen dataclass 用 object.__setattr__）。
        object.__setattr__(self, "review_time", ensure_utc(self.review_time))
        object.__setattr__(self, "rating", validate_rating(self.rating))

    @property
    def outcome(self) -> int:
        """二分类实际结果：通过（rating >= 2）为 1，失败（Again）为 0。"""

        return 1 if self.rating >= 2 else 0

    @property
    def sort_key(self) -> tuple[datetime, str, str]:
        return (self.review_time, self.attempt_id, self.card_id)


@dataclass(frozen=True, slots=True)
class ReviewSequence:
    """一张卡（一个 user×kp 或 user×question）按时间升序的复习序列。"""

    card_id: str
    records: tuple[ReviewRecord, ...]

    def __post_init__(self) -> None:
        if not self.records:
            raise RatingMappingError(f"card_id={self.card_id!r} 的序列为空")

    def __len__(self) -> int:
        return len(self.records)

    def __iter__(self):
        return iter(self.records)

    @property
    def span_days(self) -> float:
        if len(self.records) < 2:
            return 0.0
        return elapsed_days(self.records[0].review_time, self.records[-1].review_time)


@dataclass(frozen=True, slots=True)
class SequenceBuildResult:
    """序列构造的产物 + 可审计的统计（去重/合并各丢了多少条）。"""

    sequences: tuple[ReviewSequence, ...]
    stats: dict[str, int]

    def __len__(self) -> int:
        return len(self.sequences)

    @property
    def review_count(self) -> int:
        return sum(len(sequence) for sequence in self.sequences)


@dataclass(frozen=True, slots=True)
class Observation:
    """一次"预测 vs 实际"观测，校准与基线对比的统一输入。

    ``elapsed_days`` 是这条记录距同卡上一条记录的真实天数；第一条记录没有
    前序，不产生观测（拿不到预测，也拿不到间隔）。
    """

    predicted: float
    actual: int
    rating: int
    elapsed_days: float
    card_id: str = ""
    review_time: datetime | None = None

    def __post_init__(self) -> None:
        if self.actual not in (0, 1):
            raise RatingMappingError(f"Observation.actual 必须是 0/1，收到 {self.actual!r}")
        value = float(self.predicted)
        if value != value:  # NaN
            raise RatingMappingError("Observation.predicted 不能是 NaN")
        object.__setattr__(self, "predicted", min(max(value, 0.0), 1.0))