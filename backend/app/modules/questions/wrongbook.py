"""错题本（wrongbook）：作答事件驱动的自动收录 / E4·E5 销号 / 统计口径。

本文件是 ``questions`` 模块内错题本的**唯一写入口**（``user_question_set_items``
里 ``kind="wrong"`` 的行）：

* **自动收录**：订阅 ``attempt.recorded``，``is_correct=False`` 且该
  ``(user, question)`` 还没有 wrong 行 → 插入一行
  ``user_question_set_items(kind="wrong", source_attempt_id=事件 id, note=None)``。
  唯一约束 ``uq_user_question_set_items_user_question_kind`` 兜底幂等，重复作答
  错题不会产生第二行（并发下靠 IntegrityError 收敛）。
* **销号**：同一次订阅里，``evidence_type ∈ {E4, E5}`` 且 ``is_correct=True``
  → 删除该 ``(user, question)`` 的 wrong 行，并发布 ``wrongbook.sold``。
  只有**真的删到行**才发布（重复通过 / 本来就不在错题本 → 不发布）。
* **统计**：``GET /questions/wrongbook/stats?days=N``，口径见
  :meth:`WrongBookService.stats` 的 docstring。

数据边界（``scripts/check_boundaries.py``）：

* ``user_question_set_items`` 归 questions 模块，账号级（无 space_id），本文件
  直接 ORM 读写；
* ``attempt_events`` 归 attempts 模块，本文件**只读**。跨模块只能 import 对方的
  ``contracts``，而 ``attempts.contracts`` 没有暴露事件读取接口，因此沿用
  ``evaluation.dataset`` 的既有做法：用一张独立的只读镜像 ``Table`` 描述需要的
  列（独立 ``MetaData``，不参与 ``create_all``、不产生任何迁移），只发
  ``SELECT``，永不写。

事件 payload 由 ``attempts`` 的 ``_event_payload`` 提供（已含
``attempt_id / space_id / user_id / question_id / evidence_type / is_correct``），
本模块对 payload 做**防御式解析**：字段缺失或类型非法时只记日志并忽略该事件，
绝不影响作答链路的返回。
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, time as dt_time, timedelta
from typing import Any, Callable
from uuid import UUID, uuid4

from pydantic import BaseModel, Field
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    MetaData,
    String,
    Table,
    Uuid,
    delete,
    func,
    select,
)
from sqlalchemy.exc import IntegrityError

from app.kernel.contracts.context import RequestContext
from app.kernel.db.database import Database
from app.kernel.errors import Unauthorized
from app.kernel.events import EventBus
from app.modules.questions.models import UserQuestionSetItem

logger = logging.getLogger(__name__)

#: ``user_question_set_items.kind`` 的错题取值（与 models.SET_KINDS 一致）。
WRONG_KIND = "wrong"

#: 销号事件主题。kernel 的 ``Events`` 常量表不新增条目（本任务禁改 kernel），
#: 这里用模块常量声明，订阅方按字符串订阅即可。
WRONGBOOK_SOLD = "wrongbook.sold"

#: 触发销号的证据类型：延迟复测（E4）与变式/迁移作答（E5）通过。
SELLING_EVIDENCE_TYPES: frozenset[str] = frozenset({"E4", "E5"})

#: 统计窗口：默认 30 天，最长 365 天（避免单请求扫全表）。
DEFAULT_WINDOW_DAYS = 30
MAX_WINDOW_DAYS = 365

#: ``attempt.recorded`` payload 里本模块必需的最小字段（``space_id`` 是可选
#: 的：它只用于 ``wrongbook.sold`` 的溯源，缺失时不影响收录 / 销号判定）。
REQUIRED_PAYLOAD_FIELDS: tuple[str, ...] = (
    "attempt_id",
    "user_id",
    "question_id",
    "evidence_type",
    "is_correct",
)

#: 只读镜像：与 ``attempts.models.AttemptEvent`` 的列名一一对应，只取统计需要的
#: 列。独立 MetaData ⇒ 不参与 ``create_all``、不与真实表定义冲突。
READ_METADATA = MetaData()
ATTEMPT_EVENTS_READ = Table(
    "attempt_events",
    READ_METADATA,
    Column("attempt_id", Uuid(as_uuid=True), primary_key=True),
    Column("user_id", Uuid(as_uuid=True)),
    Column("question_id", Uuid(as_uuid=True)),
    Column("evidence_type", String(2)),
    Column("is_correct", Boolean),
    Column("created_at", DateTime(timezone=True)),
    Column("corrects_attempt_id", Uuid(as_uuid=True)),
)


def as_utc(value: datetime | None) -> datetime | None:
    """Normalise a DB/serialized datetime to aware UTC.

    SQLite 的 ``DateTime(timezone=True)`` 读回来是 naive（存储格式不含偏移），
    统一按 UTC 解释；``None`` 原样返回。
    """

    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def evidence_code(value: Any) -> str:
    """Normalise an evidence type to ``"E1".."E6"``; ``""`` when unrecognisable."""

    if isinstance(value, str):
        return value.strip().upper()
    code = getattr(value, "value", None)
    if isinstance(code, str):
        return code.strip().upper()
    return ""


def _as_uuid(value: Any) -> UUID | None:
    if isinstance(value, UUID):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return UUID(value.strip())
        except ValueError:
            return None
    return None


def _as_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in {"true", "1", "yes", "y", "t"}:
            return True
        if text in {"false", "0", "no", "n", "f"}:
            return False
    return None


@dataclass(frozen=True, slots=True)
class AttemptPayload:
    """``attempt.recorded`` 中错题本最小可用投影（解析后）。"""

    attempt_id: UUID
    user_id: UUID
    question_id: UUID
    evidence_type: str
    is_correct: bool
    space_id: UUID | None = None


# ---------------------------------------------------------------------------
# HTTP 输出模型（schemas.py 不在本次改动范围内，模型就近定义在所属模块里）
# ---------------------------------------------------------------------------
class WrongBookDailyPoint(BaseModel):
    """按天曲线的单点（UTC 自然日）。"""

    date: str = Field(description="UTC 自然日，YYYY-MM-DD")
    collected: int = Field(ge=0, description="当天收录进错题本的条数（现存）")
    sold: int = Field(ge=0, description="当天由 E4/E5 通过推断出的销号条数")


class WrongBookStatsOut(BaseModel):
    """错题本收录 / 销号统计（账号级，只统计调用者自己）。"""

    days: int = Field(ge=1, description="统计窗口天数")
    since: datetime = Field(description="窗口起点（UTC，当天 00:00）")
    as_of: datetime = Field(description="统计时刻（UTC）")
    collected: int = Field(ge=0, description="窗口内仍收录的错题数")
    collected_total: int = Field(ge=0, description="当前错题本总条数（不限窗口）")
    sold: int = Field(ge=0, description="窗口内销号数（E4/E5 通过推断）")
    sold_rate: float = Field(ge=0.0, le=1.0, description="销号率 = 销号 /（现存 + 销号）")
    daily: list[WrongBookDailyPoint] = Field(
        default_factory=list, description="按天曲线，窗口内每天一个点"
    )


# ---------------------------------------------------------------------------
# 服务
# ---------------------------------------------------------------------------
class WrongBookService:
    """错题本：事件订阅 + 账号级统计。

    实例本身只持有 ``db`` / ``events`` / ``clock``，没有请求级状态，因此
    ``startup`` 里给订阅用的实例与 HTTP 依赖里构造的实例可以并存。
    """

    def __init__(
        self,
        db: Database,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._db = db
        self._events: EventBus | None = None
        self._clock = clock or (lambda: datetime.now(UTC))

    # ------------------------------------------------------------------ wiring
    def bind(self, *, events: EventBus | None = None) -> None:
        """Attach the event bus (only needed when this instance must publish)."""

        if events is not None:
            self._events = events

    def _now(self) -> datetime:
        moment = self._clock()
        normalised = as_utc(moment)
        return normalised if normalised is not None else datetime.now(UTC)

    async def on_attempt_recorded(self, payload: Any) -> None:
        """``attempt.recorded`` 订阅者：收录 / 销号。

        这是**订阅者**，任何异常都必须在这里被吞掉（EventBus 也会隔离一次），
        题目的作答响应不因为错题本故障而变化。
        """

        event = self._parse_payload(payload)
        if event is None:
            return
        try:
            if event.is_correct:
                await self._sell(event)
            else:
                await self._collect(event)
        except Exception:  # noqa: BLE001 - 错题本故障不能影响作答
            logger.exception(
                "wrongbook 处理 attempt.recorded 失败：attempt=%s user=%s",
                event.attempt_id,
                event.user_id,
            )

    # ------------------------------------------------------------- 解析（纯函数）
    @staticmethod
    def _parse_payload(payload: Any) -> AttemptPayload | None:
        if not isinstance(payload, Mapping):
            logger.warning(
                "wrongbook 忽略非映射 payload：type=%s", type(payload).__name__
            )
            return None
        missing = [key for key in REQUIRED_PAYLOAD_FIELDS if payload.get(key) is None]
        if missing:
            logger.warning(
                "wrongbook 忽略缺少字段的 payload：missing=%s attempt=%s",
                missing,
                payload.get("attempt_id"),
            )
            return None
        attempt_id = _as_uuid(payload.get("attempt_id"))
        user_id = _as_uuid(payload.get("user_id"))
        question_id = _as_uuid(payload.get("question_id"))
        if attempt_id is None or user_id is None or question_id is None:
            logger.warning(
                "wrongbook 忽略 UUID 非法的 payload：attempt=%s user=%s question=%s",
                payload.get("attempt_id"),
                payload.get("user_id"),
                payload.get("question_id"),
            )
            return None
        code = evidence_code(payload.get("evidence_type"))
        if not code:
            logger.warning(
                "wrongbook 忽略 evidence_type 非法的 payload：attempt=%s",
                payload.get("attempt_id"),
            )
            return None
        correct = _as_bool(payload.get("is_correct"))
        if correct is None:
            logger.warning(
                "wrongbook 忽略 is_correct 非法的 payload：attempt=%s",
                payload.get("attempt_id"),
            )
            return None
        return AttemptPayload(
            attempt_id=attempt_id,
            user_id=user_id,
            question_id=question_id,
            evidence_type=code,
            is_correct=correct,
            space_id=_as_uuid(payload.get("space_id")),
        )

    # ------------------------------------------------------------------ 收录
    async def _collect(self, event: AttemptPayload) -> bool:
        """答错收录；已存在则什么都不做（预查 + 唯一约束双重幂等）。"""

        try:
            async with self._db.session() as session:
                existing = (
                    await session.execute(
                        select(UserQuestionSetItem.id).where(
                            UserQuestionSetItem.user_id == event.user_id,
                            UserQuestionSetItem.question_id == event.question_id,
                            UserQuestionSetItem.kind == WRONG_KIND,
                        )
                    )
                ).scalars().first()
                if existing is not None:
                    return False
                # 时间戳统一取本服务的时钟：统计窗口按 ``created_at`` 分桶，若这里
                # 退回列默认值（真实系统时间），与 ``stats()`` 的 ``as_of`` 就不是
                # 同一个时间轴，注入时钟的测试和回放都会错位。
                moment = self._now()
                session.add(
                    UserQuestionSetItem(
                        id=uuid4(),
                        user_id=event.user_id,
                        question_id=event.question_id,
                        kind=WRONG_KIND,
                        note=None,
                        source_attempt_id=event.attempt_id,
                        created_at=moment,
                        updated_at=moment,
                    )
                )
        except IntegrityError:
            # 并发下两笔错答同时通过预查：唯一约束
            # uq_user_question_set_items_user_question_kind 兜底，静默丢弃。
            logger.debug(
                "错题本并发重复收录已被唯一约束拦下：user=%s question=%s",
                event.user_id,
                event.question_id,
            )
            return False
        logger.info(
            "错题本自动收录：user=%s question=%s attempt=%s evidence=%s",
            event.user_id,
            event.question_id,
            event.attempt_id,
            event.evidence_type,
        )
        return True

    # ------------------------------------------------------------------ 销号
    async def _sell(self, event: AttemptPayload) -> int:
        """E4/E5 通过销号；返回实际删除的行数（0 表示本来就不在错题本）。"""

        if event.evidence_type not in SELLING_EVIDENCE_TYPES:
            return 0
        async with self._db.session() as session:
            result = await session.execute(
                delete(UserQuestionSetItem).where(
                    UserQuestionSetItem.user_id == event.user_id,
                    UserQuestionSetItem.question_id == event.question_id,
                    UserQuestionSetItem.kind == WRONG_KIND,
                )
            )
            removed = int(result.rowcount or 0)
        if removed <= 0:
            return 0
        logger.info(
            "错题本销号：user=%s question=%s attempt=%s evidence=%s",
            event.user_id,
            event.question_id,
            event.attempt_id,
            event.evidence_type,
        )
        await self._publish_sold(event, removed)
        return removed

    async def _publish_sold(self, event: AttemptPayload, removed: int) -> None:
        payload = {
            "user_id": str(event.user_id),
            "space_id": str(event.space_id) if event.space_id else None,
            "question_id": str(event.question_id),
            "attempt_id": str(event.attempt_id),
            "evidence_type": event.evidence_type,
            "sold_count": removed,
            "sold_at": self._now().isoformat(),
        }
        if self._events is None:
            logger.debug("wrongbook 未绑定 EventBus，跳过 %s 发布", WRONGBOOK_SOLD)
            return
        try:
            await self._events.publish(WRONGBOOK_SOLD, payload)
        except Exception:  # noqa: BLE001 - 发布失败不影响已提交的销号
            logger.exception("发布 %s 失败：user=%s", WRONGBOOK_SOLD, event.user_id)

    # ------------------------------------------------------------------ 统计
    async def stats(
        self,
        ctx: RequestContext,
        *,
        days: int = DEFAULT_WINDOW_DAYS,
    ) -> dict[str, Any]:
        """账号级错题本统计（只统计 ``ctx.user_id`` 自己的数据）。

        口径（UTC 自然日，窗口 = ``days`` 天，含今天；起点为
        ``today - (days-1)`` 的 00:00）：

        * ``collected``：窗口内创建、且**现在仍在**错题本里的 wrong 条数
          （``user_question_set_items.created_at``）。
        * ``collected_total``：错题本当前总条数（不限窗口）。
        * ``sold``：窗口内 ``attempt_events`` 中 ``evidence_type ∈ {E4, E5}`` 且
          ``is_correct = true`` 的作答，去重到 ``(题目, 日)`` 的条数——一次通过即
          视为一次销号动作；被更正事件（``corrects_attempt_id`` 指向它）作废的
          事件不计。行被删掉后无法再数删除记录，所以这里用事件推断。
        * ``sold_rate``：``sold / (collected + sold)``，即分母是「窗口内曾进过
          错题本的规模估计」（现存 + 已销号），无数据时为 0。
        * ``daily``：窗口内每天的 ``collected`` / ``sold``，日期升序，恰好
          ``days`` 个点。
        """

        user_id = self._require_user(ctx)
        window = max(1, min(int(days or DEFAULT_WINDOW_DAYS), MAX_WINDOW_DAYS))
        now = self._now()
        start_day = now.date() - timedelta(days=window - 1)
        since = datetime.combine(start_day, dt_time.min, tzinfo=UTC)

        collected_days: Counter[str] = Counter()
        sold_days: Counter[str] = Counter()
        collected = 0
        collected_total = 0
        sold = 0

        async with self._db.session() as session:
            collected_total = int(
                (
                    await session.scalar(
                        select(func.count())
                        .select_from(UserQuestionSetItem)
                        .where(
                            UserQuestionSetItem.user_id == user_id,
                            UserQuestionSetItem.kind == WRONG_KIND,
                        )
                    )
                )
                or 0
            )
            created_rows = (
                (
                    await session.execute(
                        select(UserQuestionSetItem.created_at).where(
                            UserQuestionSetItem.user_id == user_id,
                            UserQuestionSetItem.kind == WRONG_KIND,
                            UserQuestionSetItem.created_at >= since,
                        )
                    )
                )
                .scalars()
                .all()
            )
            passes = (
                await session.execute(
                    select(
                        ATTEMPT_EVENTS_READ.c.attempt_id,
                        ATTEMPT_EVENTS_READ.c.question_id,
                        ATTEMPT_EVENTS_READ.c.created_at,
                    ).where(
                        ATTEMPT_EVENTS_READ.c.user_id == user_id,
                        ATTEMPT_EVENTS_READ.c.evidence_type.in_(
                            tuple(sorted(SELLING_EVIDENCE_TYPES))
                        ),
                        ATTEMPT_EVENTS_READ.c.is_correct.is_(True),
                        ATTEMPT_EVENTS_READ.c.created_at >= since,
                    )
                )
            ).all()
            corrected = (
                (
                    await session.execute(
                        select(ATTEMPT_EVENTS_READ.c.corrects_attempt_id).where(
                            ATTEMPT_EVENTS_READ.c.user_id == user_id,
                            ATTEMPT_EVENTS_READ.c.corrects_attempt_id.is_not(None),
                            ATTEMPT_EVENTS_READ.c.created_at >= since,
                        )
                    )
                )
                .scalars()
                .all()
            )

        for created_at in created_rows:
            moment = as_utc(created_at)
            if moment is None:
                continue
            collected += 1
            collected_days[moment.date().isoformat()] += 1

        voided = {str(item) for item in corrected if item is not None}
        sold_pairs: set[tuple[str, str]] = set()
        for attempt_id, question_id, created_at in passes:
            if str(attempt_id) in voided:
                continue
            moment = as_utc(created_at)
            if moment is None:
                continue
            sold_pairs.add((moment.date().isoformat(), str(question_id)))
        for day, _question_id in sold_pairs:
            sold_days[day] += 1
            sold += 1

        denominator = collected + sold
        sold_rate = round(sold / denominator, 6) if denominator else 0.0

        # 返回纯 dict：HTTP 层用 ``WrongBookStatsOut(**stats)`` 统一转 Pydantic，
        # 服务层调用方（测试 / 未来其它模块）拿到的就是可直接比较的数据。
        daily: list[dict[str, Any]] = []
        cursor = start_day
        end_day = now.date()
        while cursor <= end_day:
            key = cursor.isoformat()
            daily.append(
                {
                    "date": key,
                    "collected": collected_days.get(key, 0),
                    "sold": sold_days.get(key, 0),
                }
            )
            cursor += timedelta(days=1)

        return {
            "days": window,
            "since": since,
            "as_of": now,
            "collected": collected,
            "collected_total": collected_total,
            "sold": sold,
            "sold_rate": sold_rate,
            "daily": daily,
        }

    # ---------------------------------------------------------------- internals
    @staticmethod
    def _require_user(ctx: RequestContext) -> UUID:
        if ctx.user_id is None:
            raise Unauthorized(
                code="user_required", message="错题本统计需要登录用户上下文"
            )
        return ctx.user_id


__all__ = [
    "ATTEMPT_EVENTS_READ",
    "AttemptPayload",
    "DEFAULT_WINDOW_DAYS",
    "MAX_WINDOW_DAYS",
    "REQUIRED_PAYLOAD_FIELDS",
    "SELLING_EVIDENCE_TYPES",
    "WRONGBOOK_SOLD",
    "WRONG_KIND",
    "WrongBookDailyPoint",
    "WrongBookService",
    "WrongBookStatsOut",
    "as_utc",
    "evidence_code",
]