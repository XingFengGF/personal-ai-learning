"""6.3 任务再协商 / 6.6 负荷保护 / 6.6 督促事件 / 6.3 目标用途轴 的测试。

纯服务逻辑用共享的隔离 SQLite ``db`` fixture；HTTP 层用 ``client`` fixture。
覆盖验收清单：三选项各自的状态与审计、连续 3 天低完成降载与恢复、阈值边界
（0.6 恰好）、督促列表过滤、usage 筛选、权限、跨 space 隔离、无数据不降载。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.kernel.config.registry import ConfigRegistry
from app.kernel.contracts.context import RequestContext
from app.kernel.errors import Conflict, NotFound, ValidationFailed
from app.kernel.events import EventBus
from app.modules.planning.domain import ensure_utc
from app.modules.planning.models import AccountabilityEvent, CapacityLedger, Task
from app.modules.planning.scheduler import PlanningScheduler
from app.modules.planning.tasks import (
    ACCOUNTABILITY_KINDS,
    LOAD_ADJUSTED_TOPIC,
    RENEGOTIATE_CHOICES,
    PlanningService,
)

NOW = datetime(2026, 3, 6, 12, 0, tzinfo=UTC)  # Friday
HTTP = "/api/v1/planning"


# ------------------------------------------------------------------ fixtures
@pytest.fixture
def config() -> ConfigRegistry:
    return ConfigRegistry()


@pytest.fixture
def space_id() -> UUID:
    return uuid4()


@pytest.fixture
def user_id() -> UUID:
    return uuid4()


@pytest.fixture
def ctx(space_id: UUID, user_id: UUID) -> RequestContext:
    return RequestContext(
        user_id=user_id,
        space_id=space_id,
        role="member",
        request_id="test-load-request",
        trace_id="test-load-trace",
    )


@pytest.fixture
def events() -> EventBus:
    return EventBus()


@pytest.fixture
def scheduler(
    db: Any, config: ConfigRegistry, events: EventBus
) -> PlanningScheduler:
    return PlanningScheduler(config=config, db=db, events=events)


@pytest.fixture
def service(
    db: Any,
    config: ConfigRegistry,
    events: EventBus,
    scheduler: PlanningScheduler,
) -> PlanningService:
    return PlanningService(
        db=db, config=config, events=events, scheduler=scheduler
    )


# ------------------------------------------------------------------- helpers
async def add_task(
    db: Any,
    *,
    space_id: UUID,
    user_id: UUID,
    due_at: datetime | None = None,
    status: str = "pending",
    payload: dict | None = None,
    defer_reason: str | None = None,
    task_type: str = "review",
    title: str = "task",
) -> Task:
    task = Task(
        id=uuid4(),
        space_id=space_id,
        user_id=user_id,
        task_type=task_type,
        title=title,
        due_at=due_at,
        status=status,
        payload=payload or {},
        defer_reason=defer_reason,
        schema_version=1,
    )
    async with db.session() as session:
        session.add(task)
        await session.flush()
    return task


async def seed_day(
    db: Any,
    *,
    space_id: UUID,
    user_id: UUID,
    day: Any,
    done: int,
    total: int,
) -> None:
    """Create ``total`` tasks due on ``day``, ``done`` of them completed."""

    async with db.session() as session:
        for index in range(total):
            session.add(
                Task(
                    id=uuid4(),
                    space_id=space_id,
                    user_id=user_id,
                    task_type="review",
                    title=f"seed-{day}-{index}",
                    due_at=datetime(day.year, day.month, day.day, 9, 0, tzinfo=UTC),
                    status="done" if index < done else "pending",
                    payload={},
                    schema_version=1,
                )
            )
        await session.flush()


async def list_events(db: Any, *, user_id: UUID) -> list[AccountabilityEvent]:
    async with db.session() as session:
        return list(
            await session.scalars(
                select(AccountabilityEvent)
                .where(AccountabilityEvent.user_id == user_id)
                .order_by(AccountabilityEvent.created_at.asc())
            )
        )


async def ledger_rows(db: Any, *, user_id: UUID) -> list[CapacityLedger]:
    async with db.session() as session:
        return list(
            await session.scalars(
                select(CapacityLedger)
                .where(CapacityLedger.user_id == user_id)
                .order_by(CapacityLedger.day.asc())
            )
        )


# --------------------------------------------------- 1. 三选项：状态与审计
def test_renegotiate_choices_are_the_three_declared_options() -> None:
    assert RENEGOTIATE_CHOICES == ("postpone", "reduce", "drop")
    assert set(ACCOUNTABILITY_KINDS) == {
        "deferred",
        "dropped",
        "low_completion",
        "nudge",
    }


@pytest.mark.asyncio
async def test_renegotiate_postpone_reuses_deferral_rules_and_audits(
    db: Any,
    ctx: RequestContext,
    service: PlanningService,
    space_id: UUID,
    user_id: UUID,
) -> None:
    task = await add_task(
        db,
        space_id=space_id,
        user_id=user_id,
        due_at=datetime(2026, 3, 5, 9, 0, tzinfo=UTC),
    )
    outcome = await service.renegotiate_task(
        ctx, task.id, choice="postpone", note="临时有事", now=NOW
    )
    assert outcome.task.status == "postponed"
    # 复用 6.6 顺延规则：晚 <= 2 天 → 「次日」分支
    assert outcome.task.due_at == datetime(2026, 3, 7, 9, 0, tzinfo=UTC)
    assert outcome.task.payload["postponed_branch"] == "next_day"
    assert outcome.postponed_count == 1
    assert outcome.event_kind == "deferred"
    assert outcome.event_id is not None
    assert outcome.load_renegotiation_required is False

    events = await list_events(db, user_id=user_id)
    assert [event.kind for event in events] == ["deferred"]
    assert events[0].payload["choice"] == "postpone"
    assert events[0].payload["note"] == "临时有事"
    assert events[0].payload["target_due_at"].startswith("2026-03-07")

    # 兼容旧入口：postpone_task 仍返回 (task, needs_renegotiation)
    other = await add_task(
        db,
        space_id=space_id,
        user_id=user_id,
        due_at=datetime(2026, 3, 5, 9, 0, tzinfo=UTC),
    )
    info, needs = await service.postpone_task(ctx, other.id, now=NOW)
    assert info.payload["postponed_count"] == 1
    assert needs is False


@pytest.mark.asyncio
async def test_renegotiate_reduce_halves_target_count_without_new_table(
    db: Any,
    ctx: RequestContext,
    service: PlanningService,
    space_id: UUID,
    user_id: UUID,
) -> None:
    task = await add_task(
        db,
        space_id=space_id,
        user_id=user_id,
        due_at=datetime(2026, 3, 10, 9, 0, tzinfo=UTC),
        payload={"target_count": 10, "question_ids": [str(uuid4()) for _ in range(10)]},
    )
    outcome = await service.renegotiate_task(
        ctx, task.id, choice="reduce", note="时间不够", now=NOW
    )
    assert outcome.task.status == "pending"  # 减量不改状态
    assert outcome.target_count == 5
    assert outcome.task.due_at == datetime(2026, 3, 10, 9, 0, tzinfo=UTC)
    assert outcome.task.payload["target_count"] == 5
    assert outcome.task.payload["target_count_before"] == 10
    assert outcome.task.payload["renegotiated"] is True
    assert outcome.task.payload["renegotiation_note"] == "时间不够"

    async with db.session() as session:
        row = await session.get(Task, task.id)
    assert row is not None
    assert row.defer_reason == "reduced_by_user"
    assert row.payload["target_count"] == 5

    events = await list_events(db, user_id=user_id)
    assert [(event.kind, event.payload["action"]) for event in events] == [
        ("deferred", "reduce")
    ]
    assert events[0].payload["target_count_before"] == 10
    assert events[0].payload["target_count"] == 5


@pytest.mark.asyncio
async def test_renegotiate_reduce_rejects_a_single_item_task(
    db: Any,
    ctx: RequestContext,
    service: PlanningService,
    space_id: UUID,
    user_id: UUID,
) -> None:
    task = await add_task(
        db, space_id=space_id, user_id=user_id, due_at=NOW, payload={}
    )
    with pytest.raises(ValidationFailed) as excinfo:
        await service.renegotiate_task(ctx, task.id, choice="reduce", now=NOW)
    assert excinfo.value.code == "target_count_too_small"
    assert await list_events(db, user_id=user_id) == []


@pytest.mark.asyncio
async def test_renegotiate_drop_cancels_and_marks_reason(
    db: Any,
    ctx: RequestContext,
    service: PlanningService,
    space_id: UUID,
    user_id: UUID,
) -> None:
    task = await add_task(
        db,
        space_id=space_id,
        user_id=user_id,
        due_at=datetime(2026, 3, 4, 9, 0, tzinfo=UTC),
    )
    outcome = await service.renegotiate_task(
        ctx, task.id, choice="drop", note="不学了", now=NOW
    )
    assert outcome.task.status == "cancelled"
    assert outcome.event_kind == "dropped"
    async with db.session() as session:
        row = await session.get(Task, task.id)
    assert row is not None
    assert row.status == "cancelled"
    assert row.defer_reason == "dropped_by_user"
    assert row.payload["dropped_by_user"] is True
    assert row.payload["drop_note"] == "不学了"
    assert row.completed_at is None

    events = await list_events(db, user_id=user_id)
    assert [(event.kind, event.payload["action"]) for event in events] == [
        ("dropped", "drop")
    ]
    # 终态不可重复放弃
    with pytest.raises(Conflict) as excinfo:
        await service.renegotiate_task(ctx, task.id, choice="drop", now=NOW)
    assert excinfo.value.code == "task_cancelled"


@pytest.mark.asyncio
async def test_renegotiate_rejects_done_tasks_for_every_choice(
    db: Any,
    ctx: RequestContext,
    service: PlanningService,
    space_id: UUID,
    user_id: UUID,
) -> None:
    task = await add_task(
        db,
        space_id=space_id,
        user_id=user_id,
        due_at=datetime(2026, 3, 5, 9, 0, tzinfo=UTC),
        status="done",
        payload={"target_count": 4},
    )
    for choice in RENEGOTIATE_CHOICES:
        with pytest.raises(Conflict):
            await service.renegotiate_task(ctx, task.id, choice=choice, now=NOW)
    assert await list_events(db, user_id=user_id) == []


@pytest.mark.asyncio
async def test_renegotiate_rejects_unknown_choice(
    db: Any,
    ctx: RequestContext,
    service: PlanningService,
    space_id: UUID,
    user_id: UUID,
) -> None:
    task = await add_task(db, space_id=space_id, user_id=user_id, due_at=NOW)
    with pytest.raises(ValidationFailed) as excinfo:
        await service.renegotiate_task(ctx, task.id, choice="explode", now=NOW)
    assert excinfo.value.code == "invalid_enum"


# ------------------------------------------- 2. 负荷保护：降载 / 恢复 / 边界
@pytest.mark.asyncio
async def test_three_low_completion_days_reduce_daily_minutes(
    db: Any,
    config: ConfigRegistry,
    ctx: RequestContext,
    service: PlanningService,
    space_id: UUID,
    user_id: UUID,
) -> None:
    for offset in (1, 2, 3):
        await seed_day(
            db,
            space_id=space_id,
            user_id=user_id,
            day=NOW.date() - timedelta(days=offset),
            done=2,
            total=10,
        )
    status = await service.load_status(ctx, now=NOW)
    assert status["consecutive_low_days"] == 3
    assert status["is_reduced"] is True
    assert status["action"] == "reduced"
    assert status["reason"] == "low_completion"
    assert status["daily_minutes"] == 54  # 60 * 0.9
    assert status["base_daily_minutes"] == 60
    assert status["threshold"] == pytest.approx(0.6)

    rows = await ledger_rows(db, user_id=user_id)
    assert len(rows) == 1
    assert rows[0].day == NOW.date()
    assert rows[0].daily_minutes == 54
    assert rows[0].payload["auto_reduced"] is True
    assert rows[0].payload["reduce_steps"] == 1

    events = await list_events(db, user_id=user_id)
    assert [(event.kind, event.payload["action"]) for event in events] == [
        ("low_completion", "reduced")
    ]

    # 账本列被 6.2.3 的时间账本读取 → 当日容量立刻体现降载
    snapshot = await service.capacity_today(ctx, now=NOW)
    assert snapshot.time_ledger.daily_minutes == 54


@pytest.mark.asyncio
async def test_threshold_boundary_exactly_sixty_percent_is_not_low(
    db: Any,
    ctx: RequestContext,
    service: PlanningService,
    space_id: UUID,
    user_id: UUID,
) -> None:
    for offset in (1, 2, 3):
        await seed_day(
            db,
            space_id=space_id,
            user_id=user_id,
            day=NOW.date() - timedelta(days=offset),
            done=3,
            total=5,  # 0.6 恰好等于阈值 → 不算低完成
        )
    status = await service.load_status(ctx, now=NOW)
    assert status["days"][0]["rate"] == pytest.approx(0.6)
    assert status["days"][0]["low"] is False
    assert status["consecutive_low_days"] == 0
    assert status["consecutive_high_days"] == 3
    assert status["action"] == "none"
    assert status["reason"] == "not_reduced"
    assert status["is_reduced"] is False
    assert status["daily_minutes"] == 60
    assert await ledger_rows(db, user_id=user_id) == []
    assert await list_events(db, user_id=user_id) == []


@pytest.mark.asyncio
async def test_three_high_completion_days_restore_the_reduced_quota(
    db: Any,
    ctx: RequestContext,
    service: PlanningService,
    space_id: UUID,
    user_id: UUID,
    events: EventBus,
) -> None:
    published: list[dict[str, Any]] = []
    events.subscribe(LOAD_ADJUSTED_TOPIC, published.append)

    for offset in (1, 2, 3):
        await seed_day(
            db,
            space_id=space_id,
            user_id=user_id,
            day=NOW.date() - timedelta(days=offset),
            done=1,
            total=10,
        )
    reduced = await service.load_status(ctx, now=NOW)
    assert reduced["is_reduced"] is True
    assert reduced["daily_minutes"] == 54

    # 之后连续 3 天达标（距离降载日 >= 3 天）
    later = NOW + timedelta(days=4)
    for offset in (1, 2, 3):
        await seed_day(
            db,
            space_id=space_id,
            user_id=user_id,
            day=later.date() - timedelta(days=offset),
            done=9,
            total=10,
        )
    restored = await service.load_status(ctx, now=later)
    assert restored["consecutive_high_days"] == 3
    assert restored["action"] == "restored"
    assert restored["reason"] == "recovered"
    assert restored["reduce_steps"] == 0
    assert restored["is_reduced"] is False
    assert restored["daily_minutes"] == 60

    rows = await ledger_rows(db, user_id=user_id)
    assert [(row.day, row.daily_minutes) for row in rows] == [
        (NOW.date(), 54),
        (later.date(), 60),
    ]
    assert rows[-1].payload["auto_reduced"] is False

    assert [item["direction"] for item in published] == ["down", "up"]
    assert [item["daily_minutes"] for item in published] == [54, 60]


@pytest.mark.asyncio
async def test_no_completion_data_never_reduces_the_load(
    db: Any,
    ctx: RequestContext,
    service: PlanningService,
    user_id: UUID,
) -> None:
    status = await service.load_status(ctx, now=NOW)
    assert status["consecutive_low_days"] == 0
    assert status["consecutive_high_days"] == 0
    assert status["action"] == "none"
    assert status["is_reduced"] is False
    assert status["daily_minutes"] == 60
    assert all(item["has_data"] is False for item in status["days"])
    assert await ledger_rows(db, user_id=user_id) == []
    assert await list_events(db, user_id=user_id) == []


@pytest.mark.asyncio
async def test_load_reduction_is_floored_at_thirty_minutes(
    db: Any,
    config: ConfigRegistry,
    ctx: RequestContext,
    service: PlanningService,
    space_id: UUID,
    user_id: UUID,
) -> None:
    config.set_override(space_id, "capacity", {"daily_minutes": 30})
    for offset in (1, 2, 3):
        await seed_day(
            db,
            space_id=space_id,
            user_id=user_id,
            day=NOW.date() - timedelta(days=offset),
            done=0,
            total=4,
        )
    status = await service.load_status(ctx, now=NOW)
    assert status["base_daily_minutes"] == 30
    assert status["min_daily_minutes"] == 30
    assert status["action"] == "none"
    assert status["reason"] == "at_floor"
    assert status["is_reduced"] is False
    assert status["daily_minutes"] == 30
    assert await ledger_rows(db, user_id=user_id) == []
    assert await list_events(db, user_id=user_id) == []


@pytest.mark.asyncio
async def test_low_completion_reduction_is_idempotent_within_the_day(
    db: Any,
    ctx: RequestContext,
    service: PlanningService,
    space_id: UUID,
    user_id: UUID,
) -> None:
    for offset in (1, 2, 3):
        await seed_day(
            db,
            space_id=space_id,
            user_id=user_id,
            day=NOW.date() - timedelta(days=offset),
            done=1,
            total=5,
        )
    first = await service.load_status(ctx, now=NOW)
    second = await service.load_status(ctx, now=NOW)
    assert first["action"] == "reduced"
    assert second["action"] == "none"
    assert second["reason"] == "reduction_already_applied"
    assert second["is_reduced"] is True
    assert second["daily_minutes"] == 54
    assert len(await ledger_rows(db, user_id=user_id)) == 1
    assert len(await list_events(db, user_id=user_id)) == 1


# ------------------------------------------------------ 3. 督促事件与过滤
@pytest.mark.asyncio
async def test_accountability_list_filters_by_kind_and_days(
    db: Any,
    ctx: RequestContext,
    service: PlanningService,
    space_id: UUID,
    user_id: UUID,
) -> None:
    deferred_task = await add_task(
        db,
        space_id=space_id,
        user_id=user_id,
        due_at=datetime(2026, 3, 5, 9, 0, tzinfo=UTC),
    )
    await service.renegotiate_task(
        ctx, deferred_task.id, choice="postpone", now=NOW
    )
    dropped_task = await add_task(
        db, space_id=space_id, user_id=user_id, due_at=datetime(2026, 3, 5, 9, 0, tzinfo=UTC)
    )
    await service.renegotiate_task(ctx, dropped_task.id, choice="drop", now=NOW)
    for offset in (1, 2, 3):
        await seed_day(
            db,
            space_id=space_id,
            user_id=user_id,
            day=NOW.date() - timedelta(days=offset),
            done=0,
            total=4,
        )
    await service.load_status(ctx, now=NOW)

    everything = await service.list_accountability(ctx, days=7, now=NOW)
    assert sorted(event.kind for event in everything) == [
        "deferred",
        "dropped",
        "low_completion",
    ]
    only_dropped = await service.list_accountability(
        ctx, days=7, kind="dropped", now=NOW
    )
    assert [event.kind for event in only_dropped] == ["dropped"]

    # 时间窗过滤：20 天前的事件在 days=7 之外，days=30 之内
    old = await add_task(
        db, space_id=space_id, user_id=user_id, due_at=datetime(2026, 2, 10, 9, 0, tzinfo=UTC)
    )
    await service.renegotiate_task(
        ctx, old.id, choice="drop", now=NOW - timedelta(days=20)
    )
    recent = await service.list_accountability(ctx, days=7, now=NOW)
    assert "dropped" in [event.kind for event in recent]
    assert all(
        ensure_utc(event.created_at) >= NOW - timedelta(days=7) for event in recent
    )
    widened = await service.list_accountability(ctx, days=30, now=NOW)
    assert len(widened) == len(recent) + 1

    with pytest.raises(ValidationFailed):
        await service.list_accountability(ctx, kind="nope", now=NOW)


@pytest.mark.asyncio
async def test_accountability_is_isolated_per_space_and_user(
    db: Any,
    ctx: RequestContext,
    service: PlanningService,
    space_id: UUID,
    user_id: UUID,
) -> None:
    task = await add_task(
        db, space_id=space_id, user_id=user_id, due_at=datetime(2026, 3, 5, 9, 0, tzinfo=UTC)
    )
    await service.renegotiate_task(ctx, task.id, choice="drop", now=NOW)

    other_space = RequestContext(
        user_id, uuid4(), "member", "test-request", "test-trace"
    )
    other_user = RequestContext(
        uuid4(), space_id, "member", "test-request", "test-trace"
    )
    assert await service.list_accountability(other_space, now=NOW) == []
    assert await service.list_accountability(other_user, now=NOW) == []
    assert len(await service.list_accountability(ctx, now=NOW)) == 1

    # 跨 space 也不能对别人的任务做再协商
    with pytest.raises(NotFound) as excinfo:
        await service.renegotiate_task(
            other_space, task.id, choice="drop", now=NOW
        )
    assert excinfo.value.code == "task_not_found"


# ------------------------------------------------- 4. HTTP：端到端与权限
def test_load_status_http_end_to_end(client: Any) -> None:
    headers = {"X-User-Id": str(uuid4()), "X-Space-Id": str(uuid4())}
    today = datetime.now(UTC).date()
    for offset in (1, 2, 3):
        day = today - timedelta(days=offset)
        due = datetime(day.year, day.month, day.day, 9, 0, tzinfo=UTC).isoformat()
        ids: list[str] = []
        for index in range(5):
            created = client.post(
                f"{HTTP}/tasks",
                headers=headers,
                json={
                    "title": f"t{offset}-{index}",
                    "task_type": "review",
                    "due_at": due,
                },
            )
            assert created.status_code == 201, created.text
            ids.append(created.json()["task_id"])
        # 只完成 1/5 = 0.2 < 0.6
        done = client.patch(
            f"{HTTP}/tasks/{ids[0]}", headers=headers, json={"status": "done"}
        )
        assert done.status_code == 200, done.text

    status = client.get(f"{HTTP}/load/status", headers=headers)
    assert status.status_code == 200, status.text
    body = status.json()
    assert body["consecutive_low_days"] == 3
    assert body["is_reduced"] is True
    assert body["action"] == "reduced"
    assert body["daily_minutes"] == 54
    assert body["base_daily_minutes"] == 60
    assert len(body["days"]) >= 3

    capacity = client.get(f"{HTTP}/capacity/today", headers=headers)
    assert capacity.status_code == 200
    assert capacity.json()["daily_minutes"] == 54

    accountability = client.get(f"{HTTP}/accountability?days=7", headers=headers)
    assert accountability.status_code == 200
    kinds = [item["kind"] for item in accountability.json()]
    assert "low_completion" in kinds


def test_renegotiate_http_three_choices_and_permissions(client: Any) -> None:
    owner = {"X-User-Id": str(uuid4()), "X-Space-Id": str(uuid4())}
    stranger = {"X-User-Id": str(uuid4()), "X-Space-Id": str(uuid4())}
    due = (datetime.now(UTC) - timedelta(days=1)).replace(
        microsecond=0
    ).isoformat()

    def new_task(**payload: Any) -> str:
        created = client.post(
            f"{HTTP}/tasks",
            headers=owner,
            json={"title": "再协商", "task_type": "review", "due_at": due, **payload},
        )
        assert created.status_code == 201, created.text
        return created.json()["task_id"]

    postpone_id = new_task()
    responded = client.post(
        f"{HTTP}/tasks/{postpone_id}/renegotiate",
        headers=owner,
        json={"choice": "postpone", "note": "今天加班"},
    )
    assert responded.status_code == 200, responded.text
    body = responded.json()
    assert body["choice"] == "postpone"
    assert body["task"]["status"] == "postponed"
    assert body["accountability_event_id"]

    reduce_id = new_task(payload={"target_count": 8})
    reduced = client.post(
        f"{HTTP}/tasks/{reduce_id}/renegotiate",
        headers=owner,
        json={"choice": "reduce"},
    )
    assert reduced.status_code == 200, reduced.text
    assert reduced.json()["target_count"] == 4
    assert reduced.json()["task"]["payload"]["target_count"] == 4

    drop_id = new_task()
    dropped = client.post(
        f"{HTTP}/tasks/{drop_id}/renegotiate",
        headers=owner,
        json={"choice": "drop"},
    )
    assert dropped.status_code == 200, dropped.text
    assert dropped.json()["task"]["status"] == "cancelled"

    # 其他 space/用户看不到也改不了
    denied = client.post(
        f"{HTTP}/tasks/{drop_id}/renegotiate",
        headers=stranger,
        json={"choice": "drop"},
    )
    assert denied.status_code == 404
    unauthenticated = client.post(
        f"{HTTP}/tasks/{drop_id}/renegotiate", json={"choice": "drop"}
    )
    assert unauthenticated.status_code == 401
    # 非法选项 → 422
    invalid = client.post(
        f"{HTTP}/tasks/{reduce_id}/renegotiate",
        headers=owner,
        json={"choice": "explode"},
    )
    assert invalid.status_code == 422

    listed = client.get(f"{HTTP}/accountability?days=7", headers=owner)
    assert listed.status_code == 200
    assert sorted(item["kind"] for item in listed.json()) == [
        "deferred",
        "deferred",
        "dropped",
    ]
    only_dropped = client.get(
        f"{HTTP}/accountability?days=7&kind=dropped", headers=owner
    )
    assert [item["kind"] for item in only_dropped.json()] == ["dropped"]


# -------------------------------------------------- 5. 目标用途轴（usage）
def test_goal_usage_axis_create_patch_and_filter(client: Any) -> None:
    headers = {"X-User-Id": str(uuid4()), "X-Space-Id": str(uuid4())}

    default_goal = client.post(f"{HTTP}/goals", headers=headers, json={"title": "默认"})
    assert default_goal.status_code == 201, default_goal.text
    assert default_goal.json()["usage"] == "study"

    exam_goal = client.post(
        f"{HTTP}/goals",
        headers=headers,
        json={"title": "期末冲刺", "usage": "exam"},
    )
    assert exam_goal.status_code == 201, exam_goal.text
    assert exam_goal.json()["usage"] == "exam"

    project_goal = client.post(
        f"{HTTP}/goals",
        headers=headers,
        json={"title": "毕业项目", "usage": "project"},
    )
    assert project_goal.json()["usage"] == "project"

    filtered = client.get(f"{HTTP}/goals?usage=exam", headers=headers)
    assert filtered.status_code == 200
    assert [item["id"] for item in filtered.json()] == [exam_goal.json()["id"]]

    patched = client.patch(
        f"{HTTP}/goals/{default_goal.json()['id']}",
        headers=headers,
        json={"usage": "ability"},
    )
    assert patched.status_code == 200
    assert patched.json()["usage"] == "ability"
    ability = client.get(f"{HTTP}/goals?usage=ability", headers=headers)
    assert [item["id"] for item in ability.json()] == [default_goal.json()["id"]]

    invalid = client.post(
        f"{HTTP}/goals", headers=headers, json={"title": "x", "usage": "hobby"}
    )
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "invalid_enum"