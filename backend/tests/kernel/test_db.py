"""SQLite schema creation and mixin behavior."""

from __future__ import annotations

from uuid import uuid4

from sqlalchemy import select

from app.modules.example.models import ExampleNote


async def test_create_all_and_example_table(db) -> None:
    assert await db.ping() is True
    columns = {column.name for column in ExampleNote.__table__.columns}
    assert {
        "note_id",
        "content",
        "payload",
        "space_id",
        "schema_version",
        "created_at",
        "updated_at",
    } <= columns

    space_id = uuid4()
    async with db.session() as session:
        note = ExampleNote(
            space_id=space_id,
            content="kernel smoke",
            payload={"nested": {"ok": True}},
        )
        session.add(note)
        await session.flush()
        note_id = note.note_id
        assert note.schema_version == 1
        assert note.created_at is not None
        assert note.updated_at is not None

    async with db.session() as session:
        loaded = (
            await session.execute(
                select(ExampleNote).where(ExampleNote.note_id == note_id)
            )
        ).scalar_one()
        assert loaded.space_id == space_id
        assert loaded.payload == {"nested": {"ok": True}}


async def test_space_id_is_not_nullable_and_indexed() -> None:
    space_column = ExampleNote.__table__.c.space_id
    assert space_column.nullable is False
    assert any(
        "space_id" in {column.name for column in index.columns}
        for index in ExampleNote.__table__.indexes
    )