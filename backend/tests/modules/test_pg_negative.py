"""PostgreSQL-only negative tests for the database depth constraints (P0-13/24).

Everything in ``backend/migrations/sql`` is a **PostgreSQL** asset: composite
foreign keys and plpgsql triggers are no-ops on SQLite, which is why the normal
test suite cannot prove them. These three cases are the CI gate the project book
16.3 asks for ("触发器拦截率 100%"):

1. ``attempt_events`` insert whose ``(space_id, user_id)`` has no *active*
   membership → ``trg_attempt_membership`` (SQLSTATE 23514);
2. an answer recorded in space B for a question that belongs to space A →
   ``trg_attempt_question_scope`` (23514);
3. writing a public question (identity-column update / DELETE) →
   ``trg_public_questions_guard`` (SQLSTATE 42501).

Each case is paired with a **positive control** that must succeed: without it a
disabled trigger would also "pass" the negative assertion. The suite only runs
when ``PG_TEST_URL`` is set (CI's ``pg-smoke`` job), and it never creates
schema — ``alembic upgrade head`` has already applied the triggers.
"""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass, field
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

PG_TEST_URL = os.environ.get("PG_TEST_URL", "").strip()

pytestmark = pytest.mark.skipif(
    not PG_TEST_URL,
    reason="PG_TEST_URL 未设置（SQLite 本地无法验证触发器，CI 的 pg-smoke 会跑）",
)

#: Both triggers raise ``check_violation``; the guard raises ``insufficient_privilege``.
TRIGGER_SQLSTATES = {"23514"}
GUARD_SQLSTATES = {"42501"}


@dataclass
class Seed:
    """Rows created once per test, removed afterwards."""

    engine: AsyncEngine
    space_a: uuid.UUID = field(default_factory=uuid.uuid4)
    space_b: uuid.UUID = field(default_factory=uuid.uuid4)
    user_a: uuid.UUID = field(default_factory=uuid.uuid4)
    user_b: uuid.UUID = field(default_factory=uuid.uuid4)
    public_question: uuid.UUID = field(default_factory=uuid.uuid4)
    space_a_question: uuid.UUID = field(default_factory=uuid.uuid4)


def _sqlstate(exc: BaseException) -> str:
    """Dig the PostgreSQL SQLSTATE out of a SQLAlchemy/DBAPI exception chain."""

    current: BaseException | None = exc
    seen = 0
    while current is not None and seen < 10:
        for candidate in (
            getattr(current, "sqlstate", None),
            getattr(getattr(current, "orig", None), "sqlstate", None),
        ):
            if isinstance(candidate, str) and candidate:
                return candidate
        current = current.__cause__ or current.__context__
        seen += 1
    return ""


async def _exec(engine: AsyncEngine, sql: str, params: dict[str, Any] | None = None) -> None:
    async with engine.begin() as connection:
        await connection.execute(text(sql), params or {})


async def _scalar(engine: AsyncEngine, sql: str, params: dict[str, Any] | None = None) -> Any:
    async with engine.begin() as connection:
        return (await connection.execute(text(sql), params or {})).scalar()


@pytest_asyncio.fixture
async def seed() -> Any:
    engine = create_async_engine(PG_TEST_URL, pool_pre_ping=True)
    data = Seed(engine=engine)
    try:
        await _exec(
            engine,
            "INSERT INTO users (id, email, password_hash, is_active, platform_role) "
            "VALUES (:id, :email, 'x', true, 'student')",
            {"id": data.user_a, "email": f"pg-a-{data.user_a}@example.test"},
        )
        await _exec(
            engine,
            "INSERT INTO users (id, email, password_hash, is_active, platform_role) "
            "VALUES (:id, :email, 'x', true, 'student')",
            {"id": data.user_b, "email": f"pg-b-{data.user_b}@example.test"},
        )
        for space_id, owner in ((data.space_a, data.user_a), (data.space_b, data.user_b)):
            await _exec(
                engine,
                "INSERT INTO spaces (id, name, stage_tag, kind, owner_user_id, settings, status) "
                "VALUES (:id, :name, 'middle', 'individual', :owner, '{}'::jsonb, 'active')",
                {"id": space_id, "name": f"pg-space-{space_id}", "owner": owner},
            )
        # user_a only belongs to space_a; user_b only to space_b.
        await _exec(
            engine,
            "INSERT INTO space_memberships (space_id, user_id, role, status) "
            "VALUES (:space, :user, 'owner', 'active')",
            {"space": data.space_a, "user": data.user_a},
        )
        await _exec(
            engine,
            "INSERT INTO space_memberships (space_id, user_id, role, status) "
            "VALUES (:space, :user, 'owner', 'active')",
            {"space": data.space_b, "user": data.user_b},
        )
        await _exec(
            engine,
            "INSERT INTO questions (id, scope, space_id, owner_user_id, stage_tag, subject, "
            "question_type, stem, answer, solution_steps, error_taxonomy, "
            "knowledge_point_ids, quality_grade, status, version, source) "
            "VALUES (:id, 'public', NULL, NULL, 'middle', 'general', 'single_choice', "
            "'公共题', '{}'::jsonb, '[]'::jsonb, '[]'::jsonb, '[]'::jsonb, "
            "'A', 'published', 1, 'manual')",
            {"id": data.public_question},
        )
        await _exec(
            engine,
            "INSERT INTO questions (id, scope, space_id, owner_user_id, stage_tag, subject, "
            "question_type, stem, answer, solution_steps, error_taxonomy, "
            "knowledge_point_ids, quality_grade, status, version, source) "
            "VALUES (:id, 'space', :space, NULL, 'middle', 'general', 'single_choice', "
            "'A 空间的题', '{}'::jsonb, '[]'::jsonb, '[]'::jsonb, '[]'::jsonb, "
            "'A', 'published', 1, 'manual')",
            {"id": data.space_a_question, "space": data.space_a},
        )
        yield data
    finally:
        await _cleanup(engine, data)
        await engine.dispose()


async def _cleanup(engine: AsyncEngine, data: Seed) -> None:
    """Remove every row this suite created (order matters: FKs first)."""

    async with engine.begin() as connection:
        # The public-question guard blocks DELETE; the documented escape hatch is
        # transaction-local, so cleanup stays honest about using it.
        await connection.execute(text("SET LOCAL app.allow_public_question_admin = 'on'"))
        for sql, params in (
            (
                "DELETE FROM attempt_events WHERE user_id IN (:user_a, :user_b)",
                {"user_a": data.user_a, "user_b": data.user_b},
            ),
            ("DELETE FROM questions WHERE id = :id", {"id": data.public_question}),
            ("DELETE FROM questions WHERE id = :id", {"id": data.space_a_question}),
            (
                "DELETE FROM space_memberships WHERE user_id IN (:user_a, :user_b)",
                {"user_a": data.user_a, "user_b": data.user_b},
            ),
            (
                "DELETE FROM spaces WHERE id IN (:space_a, :space_b)",
                {"space_a": data.space_a, "space_b": data.space_b},
            ),
            (
                "DELETE FROM users WHERE id IN (:user_a, :user_b)",
                {"user_a": data.user_a, "user_b": data.user_b},
            ),
        ):
            await connection.execute(text(sql), params)


def _attempt(
    *,
    space_id: uuid.UUID,
    user_id: uuid.UUID,
    question_id: uuid.UUID,
    stage_tag: str | None = "middle",
) -> dict[str, Any]:
    return {
        "attempt_id": uuid.uuid4(),
        "space_id": space_id,
        "user_id": user_id,
        "question_id": question_id,
        "question_version": 1,
        "stage_tag": stage_tag,
        "evidence_type": "E1",
        "hint_level_used": "L0",
        "is_correct": True,
        "evidence_weight": 0.5,
        "weight_source": "v1_prior",
        "client_attempt_id": uuid.uuid4(),
    }


INSERT_ATTEMPT = text(
    """
    INSERT INTO attempt_events (
        attempt_id, space_id, user_id, question_id, question_version, stage_tag,
        evidence_type, hint_level_used, is_correct, evidence_weight,
        weight_source, client_attempt_id
    ) VALUES (
        :attempt_id, :space_id, :user_id, :question_id, :question_version, :stage_tag,
        :evidence_type, :hint_level_used, :is_correct, :evidence_weight,
        :weight_source, :client_attempt_id
    )
    """
)


async def _insert_attempt(engine: AsyncEngine, values: dict[str, Any]) -> uuid.UUID:
    async with engine.begin() as connection:
        await connection.execute(INSERT_ATTEMPT, values)
    return values["attempt_id"]


# ---------------------------------------------------------------------------
# 0. the triggers really are installed (gate sanity)
# ---------------------------------------------------------------------------
async def test_triggers_are_installed(seed: Seed) -> None:
    triggers = await _scalar(
        seed.engine,
        "SELECT count(*) FROM pg_trigger "
        "WHERE tgname IN ('trg_attempt_membership', 'trg_attempt_question_scope', "
        "'trg_public_questions_guard', 'trg_public_questions_no_delete') "
        "AND NOT tgisinternal",
    )
    assert int(triggers) == 4


# ---------------------------------------------------------------------------
# 1. 缺 space_id（没有 active membership）→ 成员触发器拒绝
# ---------------------------------------------------------------------------
async def test_insert_without_active_membership_is_rejected(seed: Seed) -> None:
    # Positive control: a legitimate answer in space_a by its owner succeeds.
    ok_attempt = _attempt(
        space_id=seed.space_a,
        user_id=seed.user_a,
        question_id=seed.space_a_question,
    )
    await _insert_attempt(seed.engine, ok_attempt)

    # Negative: user_b is *not* a member of space_a → 23514 from the trigger.
    forbidden = _attempt(
        space_id=seed.space_a,
        user_id=seed.user_b,
        question_id=seed.space_a_question,
    )
    with pytest.raises((IntegrityError, DBAPIError)) as excinfo:
        await _insert_attempt(seed.engine, forbidden)
    assert _sqlstate(excinfo.value) in TRIGGER_SQLSTATES, str(excinfo.value)

    stored = await _scalar(
        seed.engine,
        "SELECT count(*) FROM attempt_events WHERE attempt_id = :id",
        {"id": forbidden["attempt_id"]},
    )
    assert int(stored) == 0


# ---------------------------------------------------------------------------
# 2. 跨 space 题目作答 → 题目作用域触发器拒绝
# ---------------------------------------------------------------------------
async def test_cross_space_question_is_rejected(seed: Seed) -> None:
    # user_b answers space_a's question *inside space_b* (membership is fine).
    forbidden = _attempt(
        space_id=seed.space_b,
        user_id=seed.user_b,
        question_id=seed.space_a_question,
    )
    with pytest.raises((IntegrityError, DBAPIError)) as excinfo:
        await _insert_attempt(seed.engine, forbidden)
    assert _sqlstate(excinfo.value) in TRIGGER_SQLSTATES, str(excinfo.value)

    # Positive control: the same question answered inside space_a is accepted.
    accepted = _attempt(
        space_id=seed.space_a,
        user_id=seed.user_a,
        question_id=seed.space_a_question,
    )
    await _insert_attempt(seed.engine, accepted)


async def test_public_question_requires_matching_stage(seed: Seed) -> None:
    # Positive control: published public question + matching stage tag.
    await _insert_attempt(
        seed.engine,
        _attempt(
            space_id=seed.space_a,
            user_id=seed.user_a,
            question_id=seed.public_question,
            stage_tag="middle",
        ),
    )
    # Negative: a public question answered with no stage tag is refused.
    with pytest.raises((IntegrityError, DBAPIError)) as excinfo:
        await _insert_attempt(
            seed.engine,
            _attempt(
                space_id=seed.space_a,
                user_id=seed.user_a,
                question_id=seed.public_question,
                stage_tag=None,
            ),
        )
    assert _sqlstate(excinfo.value) in TRIGGER_SQLSTATES, str(excinfo.value)


# ---------------------------------------------------------------------------
# 3. 公共题写保护（身份列冻结 + 禁删）
# ---------------------------------------------------------------------------
async def test_public_question_identity_update_is_rejected(seed: Seed) -> None:
    with pytest.raises((IntegrityError, DBAPIError)) as excinfo:
        await _exec(
            seed.engine,
            "UPDATE questions SET space_id = :space WHERE id = :id",
            {"space": seed.space_a, "id": seed.public_question},
        )
    assert _sqlstate(excinfo.value) in GUARD_SQLSTATES, str(excinfo.value)


async def test_public_question_delete_is_rejected(seed: Seed) -> None:
    with pytest.raises((IntegrityError, DBAPIError)) as excinfo:
        await _exec(
            seed.engine,
            "DELETE FROM questions WHERE id = :id",
            {"id": seed.public_question},
        )
    assert _sqlstate(excinfo.value) in GUARD_SQLSTATES, str(excinfo.value)


async def test_public_question_content_update_is_allowed(seed: Seed) -> None:
    """The guard must not freeze editorial maintenance (publish / fix stem)."""

    await _exec(
        seed.engine,
        "UPDATE questions SET stem = '修订后的题干', status = 'archived' WHERE id = :id",
        {"id": seed.public_question},
    )
    stem = await _scalar(
        seed.engine,
        "SELECT stem FROM questions WHERE id = :id",
        {"id": seed.public_question},
    )
    assert stem == "修订后的题干"