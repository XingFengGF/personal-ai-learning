"""Event bus isolation tests."""

from __future__ import annotations

from app.kernel.events import EventBus, Events


async def test_publish_isolates_handler_failures() -> None:
    bus = EventBus()
    seen: list[int] = []

    async def broken(_payload) -> None:
        raise RuntimeError("boom")

    async def healthy(payload) -> None:
        seen.append(payload)

    bus.subscribe(Events.ATTEMPT_RECORDED, broken)
    bus.subscribe(Events.ATTEMPT_RECORDED, healthy)
    delivered = await bus.publish(Events.ATTEMPT_RECORDED, 7)
    assert delivered == 2
    assert seen == [7]

    unsubscribe = bus.subscribe("other", healthy)
    assert bus.subscriber_count("other") == 1
    unsubscribe()
    assert bus.subscriber_count("other") == 0