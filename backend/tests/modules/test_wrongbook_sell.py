"""错题本（wrongbook）自动收录 / E4·E5 销号 / 统计口径 测试。

覆盖两层：

* **服务层**（``WrongBookService`` + 内存 SQLite + 真 ``EventBus``）：
  答错收录、重复不重复、E4/E5 销号、E1 通过不销号、重复通过只发一次事件、
  错误 payload 被忽略、跨用户隔离、统计口径（现存 / 销号 / 销号率 / 按天曲线）、
  被更正作废的事件不计销号。
* **装配层**：``questions.module.startup`` 真的订阅 ``attempt.recorded`` 并在
  shutdown 释放；HTTP ``GET /questions/wrongbook/stats`` 走完整模块栈；
  ``POST /attempts``（答错）→ 错题本 +1 → ``POST /attempts``（E4 通过）→
  错题本 -1 且 ``wrongbook.sold`` 只发布一次（真实事件链）。

统计口径见 ``app/modules/questions/wrongbook.py`` 的
``WrongBookService.stats``：``sold`` 由 ``attempt_events`` 里的 E4/E5 通过事件
推断，所以服务层用例用 :func:`deliver` 同时写事件行 + 广播 payload，模拟
``SqlEvidenceEventStore.record`` 的真实顺序（先落库，再 publish）。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.kernel.config.registry import ConfigRegistry
from app.kernel.config.settings import Settings
from app.kernel.context import ModuleContext, ServiceRegistry
from app.kernel.contracts.context import RequestContext
from app.kernel.db.database import Database
from app.kernel.errors import Unauthorized
from app.kernel.events import EventBus, Events
from app.modules.attempts import models as attempt_models
from app.modules.identity.models import Space, SpaceMembership, User
from app.modules.questions.models import Question, UserQuestionSetItem
from app.modules.questions.module import module as questions_module
from app.modules.questions.wrongbook import (
    SELLING_EVIDENCE_TYPES,
    WRONGBOOK_SOLD,
    WRONG_KIND,
    WrongBookService,
    evidence_code,
)

BASE = "/api/v1/questions"
ATTEMPTS = "/api/v1/attempts"

#: 固定时钟，避免「今天」在跨零点时抖动。
TODAY = datetime(2026, 5, 20, 9, 30, tzinfo=UTC)


# --------------------------------------------------------------------- helpers
def _run(coro):  # noqa: ANN001 - sync helper for the async service calls
    return asyncio.run(coro)


def _ctx(user_id: UUID, space_id: UUID | None = None) -> RequestContext:
    return RequestContext(
        user_id=user_id,
        space_id=space_id or uuid4(),
        role="student",
        request_id="test-request",
        trace_id="test-trace",
    )


class FakeClock:
    def __init__(self, now: datetime = TODAY) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: float) -> datetime:
        self.now = self.now + timedelta(**kwargs)
        return self.now


@dataclass
class Rig:
    db: Database
    bus: EventBus
    service: WrongBookService
    clock: FakeClock
    sold: list[dict[str, Any]]


def build_rig(
    database: Database,
    *,
    clock: FakeClock | None = None,
    bus: EventBus | None = None,
) -> Rig:
    """``WrongBookService`` + 真 EventBus；订阅方式与 ``module.startup`` 一致。"""

    moment = clock or FakeClock()
    event_bus = bus or EventBus()
    sold: list[dict[str, Any]] = []
    event_bus.subscribe(WRONGBOOK_SOLD, lambda payload: sold.append(dict(payload)))
    service = WrongBookService(database, clock=moment)
    service.bind(events=event_bus)
    event_bus.subscribe(Events.ATTEMPT_RECORDED, service.on_attempt_recorded)
    return Rig(db=database, bus=event_bus, service=service, clock=moment, sold=sold)


def attempt_payload(
    *,
    user_id: UUID,
    question_id: UUID,
    evidence_type: str = "E1",
    is_correct: bool = False,
    attempt_id: UUID | None = None,
    space_id: UUID | None = None,
) -> dict[str, Any]:
    """与 ``attempts._event_payload`` 字段齐备的最小 payload。"""

    return {
        "attempt_id": str(attempt_id or uuid4()),
        "space_id": str(space_id or uuid4()),
        "user_id": str(user_id),
        "question_id": str(question_id),
        "knowledge_point_id": None,
        "knowledge_point_ids": [],
        "evidence_type": evidence_type,
        "is_correct": is_correct,
        "is_retest": evidence_type in {"E4", "E5"},
        "occurred_at": datetime.now(UTC).isoformat(),
        "corrects_attempt_id": None,
        "requires_variant_retest": evidence_type == "E3",
        "knowledge_state_changes": [],
        "corrected": False,
    }


async def seed_question(database: Database, *, owner_user_id: UUID | None = None) -> UUID:
    question_id = uuid4()
    async with database.session() as session:
        session.add(
            Question(
                id=question_id,
                scope="personal",
                owner_user_id=owner_user_id or uuid4(),
                stage_tag="stage-a",
                question_type="choice",
                stem="1 + 1 = ?",
                answer={"value": "2"},
                knowledge_point_ids=[],
                version=1,
                status="published",
            )
        )
    return question_id


async def add_wrong_item(
    database: Database,
    *,
    user_id: UUID,
    question_id: UUID,
    created_at: datetime | None = None,
) -> UUID:
    item_id = uuid4()
    moment = created_at or TODAY
    async with database.session() as session:
        session.add(
            UserQuestionSetItem(
                id=item_id,
                user_id=user_id,
                question_id=question_id,
                kind=WRONG_KIND,
                note=None,
                source_attempt_id=None,
                created_at=moment,
                updated_at=moment,
            )
        )
    return item_id


async def add_attempt_event(
    database: Database,
    *,
    user_id: UUID,
    question_id: UUID,
    evidence_type: str = "E4",
    is_correct: bool = True,
    created_at: datetime | None = None,
    corrects_attempt_id: UUID | None = None,
    attempt_id: UUID | None = None,
    space_id: UUID | None = None,
) -> UUID:
    event_id = attempt_id or uuid4()
    moment = created_at or TODAY
    async with database.session() as session:
        session.add(
            attempt_models.AttemptEvent(
                attempt_id=event_id,
                space_id=space_id or uuid4(),
                user_id=user_id,
                question_id=question_id,
                question_version=1,
                stage_tag="stage-a",
                evidence_type=evidence_type,
                hint_level_used="L0",
                is_correct=is_correct,
                evidence_weight=0.9,
                weight_source="v1_prior",
                client_attempt_id=uuid4(),
                corrects_attempt_id=corrects_attempt_id,
                knowledge_point_id=None,
                knowledge_point_ids=None,
                created_at=moment,
            )
        )
    return event_id


async def deliver(
    rig: Rig,
    *,
    user_id: UUID,
    question_id: UUID,
    evidence_type: str = "E1",
    is_correct: bool = False,
    created_at: datetime | None = None,
    attempt_id: UUID | None = None,
) -> dict[str, Any]:
    """模拟一次作答：先写 ``attempt_events``（attempts 的事务），再广播事件。"""

    moment = created_at or rig.clock.now
    event_id = await add_attempt_event(
        rig.db,
        user_id=user_id,
        question_id=question_id,
        evidence_type=evidence_type,
        is_correct=is_correct,
        created_at=moment,
        attempt_id=attempt_id,
    )
    payload = attempt_payload(
        user_id=user_id,
        question_id=question_id,
        evidence_type=evidence_type,
        is_correct=is_correct,
        attempt_id=event_id,
    )
    await rig.bus.publish(Events.ATTEMPT_RECORDED, payload)
    return payload


async def wrong_rows(database: Database, user_id: UUID) -> list[UserQuestionSetItem]:
    async with database.session() as session:
        return list(
            (
                await session.execute(
                    select(UserQuestionSetItem)
                    .where(
                        UserQuestionSetItem.user_id == user_id,
                        UserQuestionSetItem.kind == WRONG_KIND,
                    )
                    .order_by(UserQuestionSetItem.created_at)
                )
            )
            .scalars()
            .all()
        )


async def count_rows(database: Database) -> int:
    async with database.session() as session:
        return int(
            (
                await session.scalar(
                    select(func.count()).select_from(UserQuestionSetItem)
                )
            )
            or 0
        )


@pytest_asyncio.fixture
async def database() -> Database:
    db = Database("sqlite+aiosqlite:///:memory:")
    await db.create_all()
    try:
        yield db
    finally:
        await db.dispose()


# --------------------------------------------------------------- 1. 自动收录
async def test_wrong_answer_is_collected(database: Database) -> None:
    rig = build_rig(database)
    user_id = uuid4()
    question_id = await seed_question(database)

    payload = await deliver(rig, user_id=user_id, question_id=question_id)

    rows = await wrong_rows(database, user_id)
    assert len(rows) == 1
    assert rows[0].question_id == question_id
    assert rows[0].kind == WRONG_KIND
    assert rows[0].note is None
    assert rows[0].source_attempt_id == UUID(payload["attempt_id"])


async def test_repeat_wrong_answer_does_not_duplicate(database: Database) -> None:
    rig = build_rig(database)
    user_id = uuid4()
    question_id = await seed_question(database)

    first = await deliver(rig, user_id=user_id, question_id=question_id)
    await deliver(rig, user_id=user_id, question_id=question_id)

    rows = await wrong_rows(database, user_id)
    assert len(rows) == 1
    # 保留第一次触发收录的事件 id，不被后来的错答覆盖。
    assert rows[0].source_attempt_id == UUID(first["attempt_id"])
    assert rig.sold == []


async def test_two_users_collect_the_same_question_independently(
    database: Database,
) -> None:
    rig = build_rig(database)
    question_id = await seed_question(database)
    alice, bob = uuid4(), uuid4()

    await deliver(rig, user_id=alice, question_id=question_id)
    await deliver(rig, user_id=bob, question_id=question_id)

    assert len(await wrong_rows(database, alice)) == 1
    assert len(await wrong_rows(database, bob)) == 1


# ------------------------------------------------------------------- 2. 销号
async def test_e4_pass_sells_wrongbook_entry(database: Database) -> None:
    rig = build_rig(database)
    user_id = uuid4()
    question_id = await seed_question(database)
    await deliver(rig, user_id=user_id, question_id=question_id)
    assert len(await wrong_rows(database, user_id)) == 1

    passed = await deliver(
        rig, user_id=user_id, question_id=question_id, evidence_type="E4", is_correct=True
    )

    assert await wrong_rows(database, user_id) == []
    assert len(rig.sold) == 1
    assert rig.sold[0]["question_id"] == str(question_id)
    assert rig.sold[0]["evidence_type"] == "E4"
    assert rig.sold[0]["attempt_id"] == passed["attempt_id"]
    assert rig.sold[0]["sold_count"] == 1
    assert rig.sold[0]["user_id"] == str(user_id)


async def test_e5_pass_sells_wrongbook_entry(database: Database) -> None:
    rig = build_rig(database)
    user_id = uuid4()
    question_id = await seed_question(database)
    await deliver(rig, user_id=user_id, question_id=question_id)

    await deliver(
        rig, user_id=user_id, question_id=question_id, evidence_type="E5", is_correct=True
    )

    assert await wrong_rows(database, user_id) == []
    assert [event["evidence_type"] for event in rig.sold] == ["E5"]


@pytest.mark.parametrize("evidence_type", ["E1", "E2", "E3", "E6"])
async def test_non_selling_evidence_pass_keeps_wrongbook_entry(
    database: Database, evidence_type: str
) -> None:
    """只有 E4/E5 通过才销号；其它证据通过（含 E1 独立答对）都不销号。"""

    rig = build_rig(database)
    user_id = uuid4()
    question_id = await seed_question(database)
    await deliver(rig, user_id=user_id, question_id=question_id)

    await deliver(
        rig,
        user_id=user_id,
        question_id=question_id,
        evidence_type=evidence_type,
        is_correct=True,
    )

    assert len(await wrong_rows(database, user_id)) == 1
    assert rig.sold == []


async def test_sell_without_collected_row_is_noop(database: Database) -> None:
    """本来就不在错题本时，E4 通过不产生 sold 事件（事件层幂等）。"""

    rig = build_rig(database)
    user_id = uuid4()
    question_id = await seed_question(database)

    await deliver(
        rig, user_id=user_id, question_id=question_id, evidence_type="E4", is_correct=True
    )

    assert await wrong_rows(database, user_id) == []
    assert rig.sold == []


async def test_sold_event_is_published_once_per_removal(database: Database) -> None:
    rig = build_rig(database)
    user_id = uuid4()
    question_id = await seed_question(database)
    await deliver(rig, user_id=user_id, question_id=question_id)

    for _ in range(3):
        await deliver(
            rig,
            user_id=user_id,
            question_id=question_id,
            evidence_type="E4",
            is_correct=True,
        )

    assert await wrong_rows(database, user_id) == []
    assert len(rig.sold) == 1


async def test_sell_only_touches_the_same_user(database: Database) -> None:
    """跨用户隔离：别人的销号不会删掉我的错题。"""

    rig = build_rig(database)
    question_id = await seed_question(database)
    alice, bob = uuid4(), uuid4()
    await deliver(rig, user_id=alice, question_id=question_id)
    await deliver(rig, user_id=bob, question_id=question_id)

    await deliver(
        rig, user_id=alice, question_id=question_id, evidence_type="E4", is_correct=True
    )

    assert await wrong_rows(database, alice) == []
    assert len(await wrong_rows(database, bob)) == 1
    assert [event["user_id"] for event in rig.sold] == [str(alice)]


# ------------------------------------------------------------------- 3. 统计
async def test_stats_collected_sold_and_rate(database: Database) -> None:
    rig = build_rig(database)
    user_id = uuid4()
    kept = await seed_question(database)
    sold_question = await seed_question(database)

    await deliver(rig, user_id=user_id, question_id=kept)
    await deliver(rig, user_id=user_id, question_id=sold_question)
    await deliver(
        rig,
        user_id=user_id,
        question_id=sold_question,
        evidence_type="E4",
        is_correct=True,
    )

    stats = await rig.service.stats(_ctx(user_id), days=30)

    assert stats["days"] == 30
    assert stats["collected"] == 1  # 只数仍然在册的
    assert stats["collected_total"] == 1
    assert stats["sold"] == 1
    assert stats["sold_rate"] == pytest.approx(0.5)  # 1 / (1 + 1)
    today = stats["as_of"].date().isoformat()
    assert stats["daily"][-1]["date"] == today
    assert stats["daily"][-1]["collected"] == 1
    assert stats["daily"][-1]["sold"] == 1
    assert len(stats["daily"]) == 30


async def test_stats_window_excludes_old_rows_but_keeps_total(
    database: Database,
) -> None:
    rig = build_rig(database)
    user_id = uuid4()
    question_id = await seed_question(database)
    await add_wrong_item(
        database,
        user_id=user_id,
        question_id=question_id,
        created_at=TODAY - timedelta(days=40),
    )

    stats = await rig.service.stats(_ctx(user_id), days=30)

    assert stats["collected"] == 0  # 窗口外
    assert stats["collected_total"] == 1  # 仍在错题本
    assert all(point["collected"] == 0 for point in stats["daily"])


async def test_stats_daily_curve_is_contiguous_and_consistent(
    database: Database,
) -> None:
    rig = build_rig(database)
    user_id = uuid4()
    kept_today = await seed_question(database)
    kept_later = await seed_question(database)
    sold_later = await seed_question(database)

    await deliver(rig, user_id=user_id, question_id=kept_today)
    rig.clock.advance(days=3)
    await deliver(rig, user_id=user_id, question_id=kept_later)
    await deliver(rig, user_id=user_id, question_id=sold_later)
    await deliver(
        rig,
        user_id=user_id,
        question_id=sold_later,
        evidence_type="E5",
        is_correct=True,
    )

    stats = await rig.service.stats(_ctx(user_id), days=7)

    assert len(stats["daily"]) == 7
    dates = [point["date"] for point in stats["daily"]]
    assert dates == sorted(dates)
    assert dates[-1] == stats["as_of"].date().isoformat()
    assert dates[0] == (stats["as_of"].date() - timedelta(days=6)).isoformat()
    assert sum(point["collected"] for point in stats["daily"]) == stats["collected"]
    assert sum(point["sold"] for point in stats["daily"]) == stats["sold"]

    by_day = {point["date"]: point for point in stats["daily"]}
    today = TODAY.date().isoformat()
    later = (TODAY + timedelta(days=3)).date().isoformat()
    # 首日的收录落在首日桶；三天后的收录与销号落在最后一天桶。
    assert by_day[today]["collected"] == 1
    assert by_day[today]["sold"] == 0
    assert by_day[later]["collected"] == 1
    assert by_day[later]["sold"] == 1
    # 现存 2 条（最早那条从未销号），销号 1 条 → 销号率 1/(2+1)。
    assert stats["collected"] == 2
    assert stats["sold"] == 1
    assert stats["sold_rate"] == pytest.approx(1 / 3, rel=1e-6)


async def test_stats_is_user_scoped(database: Database) -> None:
    rig = build_rig(database)
    question_id = await seed_question(database)
    alice, bob = uuid4(), uuid4()
    await add_wrong_item(database, user_id=alice, question_id=question_id)
    await add_attempt_event(
        database, user_id=alice, question_id=question_id, evidence_type="E4"
    )
    await add_attempt_event(
        database, user_id=bob, question_id=question_id, evidence_type="E4"
    )

    alice_stats = await rig.service.stats(_ctx(alice), days=30)
    bob_stats = await rig.service.stats(_ctx(bob), days=30)

    assert alice_stats["collected"] == 1
    assert alice_stats["sold"] == 1
    assert bob_stats["collected"] == 0
    assert bob_stats["sold"] == 1  # 只统计 bob 自己的事件
    assert bob_stats["collected_total"] == 0


async def test_stats_ignores_voided_pass_events(database: Database) -> None:
    """被更正事件作废的 E4 通过不再计为销号。"""

    rig = build_rig(database)
    user_id = uuid4()
    question_id = await seed_question(database)
    original = await add_attempt_event(
        database, user_id=user_id, question_id=question_id, evidence_type="E4"
    )
    # 更正事件把上面那次通过作废（corrects_attempt_id 指向它）。
    await add_attempt_event(
        database,
        user_id=user_id,
        question_id=question_id,
        evidence_type="E4",
        is_correct=False,
        corrects_attempt_id=original,
    )

    stats = await rig.service.stats(_ctx(user_id), days=30)

    assert stats["sold"] == 0


async def test_stats_requires_user_context(database: Database) -> None:
    rig = build_rig(database)
    ctx = RequestContext(
        user_id=None,
        space_id=uuid4(),
        role="student",
        request_id="r",
        trace_id="t",
    )
    with pytest.raises(Unauthorized) as excinfo:
        await rig.service.stats(ctx, days=7)
    assert excinfo.value.code == "user_required"


async def test_stats_days_is_clamped(database: Database) -> None:
    rig = build_rig(database)
    stats = await rig.service.stats(_ctx(uuid4()), days=10_000)
    assert stats["days"] == 365
    assert len(stats["daily"]) == 365


# ------------------------------------------------------- 4. 防御式 payload
async def test_invalid_payload_does_not_raise_or_write(database: Database) -> None:
    rig = build_rig(database)
    good_question = await seed_question(database)
    user_id = uuid4()

    bad_payloads: list[Any] = [
        None,
        {},
        "not-a-mapping",
        42,
        ["list", "payload"],
        {  # 缺 attempt_id
            "user_id": str(user_id),
            "question_id": str(good_question),
            "evidence_type": "E1",
            "is_correct": False,
        },
        {  # UUID 非法
            "attempt_id": "not-a-uuid",
            "user_id": str(user_id),
            "question_id": str(good_question),
            "evidence_type": "E1",
            "is_correct": False,
        },
        {  # evidence_type 非法
            "attempt_id": str(uuid4()),
            "user_id": str(user_id),
            "question_id": str(good_question),
            "evidence_type": "",
            "is_correct": False,
        },
        {  # is_correct 非法
            "attempt_id": str(uuid4()),
            "user_id": str(user_id),
            "question_id": str(good_question),
            "evidence_type": "E1",
            "is_correct": "maybe",
        },
    ]

    for payload in bad_payloads:
        await rig.service.on_attempt_recorded(payload)  # 不得抛异常

    assert await count_rows(database) == 0
    assert rig.sold == []


async def test_handler_failure_does_not_break_the_attempt_chain(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """错题本内部故障时，EventBus 隔离 → 其它订阅者仍收到事件、不建错题行。"""

    bus = EventBus()
    rig = build_rig(database, bus=bus)
    received: list[Any] = []
    bus.subscribe(Events.ATTEMPT_RECORDED, lambda payload: received.append(payload))

    async def _boom(self, event):  # noqa: ANN001 - 模拟错题本故障
        raise RuntimeError("wrongbook down")

    monkeypatch.setattr(WrongBookService, "_collect", _boom)

    user_id = uuid4()
    question_id = await seed_question(database)
    await bus.publish(
        Events.ATTEMPT_RECORDED,
        attempt_payload(user_id=user_id, question_id=question_id),
    )

    assert len(received) == 1
    assert await wrong_rows(database, user_id) == []
    assert rig.sold == []


async def test_enum_style_evidence_type_is_accepted(database: Database) -> None:
    """payload 里传 EvidenceType 枚举（或小写代码）也能正确识别。"""

    from app.kernel.contracts.evidence import EvidenceType

    assert evidence_code(EvidenceType.E5) == "E5"
    assert evidence_code("e4") == "E4"
    assert evidence_code(object()) == ""
    assert SELLING_EVIDENCE_TYPES == frozenset({"E4", "E5"})

    rig = build_rig(database)
    user_id = uuid4()
    question_id = await seed_question(database)
    payload = attempt_payload(user_id=user_id, question_id=question_id)
    await rig.service.on_attempt_recorded(payload)
    await rig.service.on_attempt_recorded(
        {**payload, "attempt_id": str(uuid4()), "evidence_type": "e4", "is_correct": True}
    )
    assert await wrong_rows(database, user_id) == []
    assert len(rig.sold) == 1


# ------------------------------------------------------------ 5. 装配 / HTTP
async def test_module_startup_subscribes_and_releases(database: Database) -> None:
    settings = Settings(
        env="test",
        database_url="sqlite+aiosqlite://",
        jwt_secret="test-only-secret-that-is-at-least-32-bytes",
        dev_auth_enabled=True,
        cors_origins=[],
    )
    bus = EventBus()
    sold: list[dict[str, Any]] = []
    bus.subscribe(WRONGBOOK_SOLD, lambda payload: sold.append(dict(payload)))
    services = ServiceRegistry()
    ctx = ModuleContext(
        settings=settings,
        db=database,
        config=ConfigRegistry(),
        events=bus,
        services=services,
        module_name="questions",
    )
    user_id = uuid4()
    question_id = await seed_question(database)

    await questions_module.startup(ctx)
    try:
        assert bus.subscriber_count(Events.ATTEMPT_RECORDED) == 1
        assert services.has(WrongBookService)

        await bus.publish(
            Events.ATTEMPT_RECORDED,
            attempt_payload(user_id=user_id, question_id=question_id),
        )
        assert len(await wrong_rows(database, user_id)) == 1

        await bus.publish(
            Events.ATTEMPT_RECORDED,
            attempt_payload(
                user_id=user_id,
                question_id=question_id,
                evidence_type="E4",
                is_correct=True,
            ),
        )
        assert await wrong_rows(database, user_id) == []
        assert len(sold) == 1
    finally:
        await questions_module.shutdown()

    assert bus.subscriber_count(Events.ATTEMPT_RECORDED) == 0


def _headers(user_id: UUID, space_id: UUID, role: str = "student") -> dict[str, str]:
    return {
        "X-User-Id": str(user_id),
        "X-Space-Id": str(space_id),
        "X-Role": role,
    }


def test_stats_endpoint_via_http(app, client: TestClient) -> None:
    user_id, space_id = uuid4(), uuid4()
    headers = _headers(user_id, space_id)
    question_id = uuid4()
    moment = datetime.now(UTC)

    async def _seed() -> None:
        async with app.state.db.session() as session:
            session.add(
                Question(
                    id=question_id,
                    scope="personal",
                    owner_user_id=user_id,
                    stage_tag="stage-a",
                    question_type="choice",
                    stem="HTTP 统计用的题",
                    answer={"value": "2"},
                    knowledge_point_ids=[],
                    version=1,
                    status="published",
                )
            )
            session.add(
                UserQuestionSetItem(
                    id=uuid4(),
                    user_id=user_id,
                    question_id=question_id,
                    kind=WRONG_KIND,
                    note=None,
                    source_attempt_id=None,
                    created_at=moment,
                    updated_at=moment,
                )
            )

    _run(_seed())

    response = client.get(f"{BASE}/wrongbook/stats?days=7", headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["days"] == 7
    assert body["collected"] == 1
    assert body["collected_total"] == 1
    assert body["sold"] == 0
    assert body["sold_rate"] == pytest.approx(0.0)
    assert len(body["daily"]) == 7
    assert body["daily"][-1]["date"] == datetime.now(UTC).date().isoformat()

    # 参数校验：days 超出范围 → 422（不是默默接受超大窗口）。
    assert (
        client.get(f"{BASE}/wrongbook/stats?days=0", headers=headers).status_code == 422
    )
    # 无用户上下文 → 401（统计只对登录用户开放）。
    space_only = {"X-Space-Id": str(space_id)}
    assert client.get(f"{BASE}/wrongbook/stats", headers=space_only).status_code == 401
    # 静态前缀路由不影响单题路由。
    assert client.get(f"{BASE}/{question_id}", headers=headers).status_code == 200


def test_attempt_api_wrong_then_e4_pass_sells(app, client: TestClient) -> None:
    """端到端：POST /attempts 答错 → 错题本 +1；E4 通过 → 销号 + 事件。"""

    user_id, space_id, question_id, kp_id = uuid4(), uuid4(), uuid4(), uuid4()

    async def _seed() -> None:
        async with app.state.db.session() as session:
            session.add(
                User(
                    id=user_id,
                    email=f"{user_id}@wrongbook.test",
                    password_hash="x",
                    is_active=True,
                )
            )
            session.add(
                Space(
                    id=space_id,
                    name="错题本空间",
                    stage_tag="middle",
                    kind="individual",
                    owner_user_id=user_id,
                    status="active",
                )
            )
            session.add(
                SpaceMembership(
                    space_id=space_id,
                    user_id=user_id,
                    role="owner",
                    status="active",
                    joined_at=datetime.now(UTC),
                )
            )
            session.add(
                Question(
                    id=question_id,
                    scope="personal",
                    owner_user_id=user_id,
                    stage_tag="middle",
                    question_type="choice",
                    stem="1 + 1 = ?",
                    answer={"value": "2"},
                    knowledge_point_ids=[str(kp_id)],
                    version=1,
                    status="published",
                )
            )

    _run(_seed())

    headers = _headers(user_id, space_id, role="owner")
    sold: list[dict[str, Any]] = []
    app.state.events.subscribe(WRONGBOOK_SOLD, lambda payload: sold.append(dict(payload)))

    def _attempt(evidence_type: str, is_correct: bool) -> dict[str, Any]:
        response = client.post(
            ATTEMPTS,
            headers=headers,
            json={
                "question_id": str(question_id),
                "question_version": 1,
                "evidence_type": evidence_type,
                "hint_level_used": "L0",
                "client_attempt_id": str(uuid4()),
                "is_correct": is_correct,
            },
        )
        assert response.status_code == 200, response.text
        return response.json()

    async def _rows() -> list[UserQuestionSetItem]:
        async with app.state.db.session() as session:
            return list(
                (
                    await session.execute(
                        select(UserQuestionSetItem).where(
                            UserQuestionSetItem.user_id == user_id,
                            UserQuestionSetItem.kind == WRONG_KIND,
                        )
                    )
                )
                .scalars()
                .all()
            )

    wrong = _attempt("E1", False)
    rows = _run(_rows())
    assert len(rows) == 1
    assert rows[0].source_attempt_id == UUID(wrong["attempt_id"])
    assert sold == []

    passed = _attempt("E4", True)
    assert _run(_rows()) == []
    assert len(sold) == 1
    assert sold[0]["question_id"] == str(question_id)
    assert sold[0]["attempt_id"] == passed["attempt_id"]
    assert sold[0]["sold_count"] == 1

    stats = client.get(f"{BASE}/wrongbook/stats?days=30", headers=headers)
    assert stats.status_code == 200, stats.text
    body = stats.json()
    assert body["collected"] == 0
    assert body["collected_total"] == 0
    assert body["sold"] == 1
    assert body["daily"][-1]["sold"] == 1