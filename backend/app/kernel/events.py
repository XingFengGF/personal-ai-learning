"""In-process asynchronous pub/sub.

Handlers are isolated: one failing subscriber never fails the publisher or other
subscribers. Cross-process/durable delivery is intentionally out of scope for the
V1 kernel.
"""

from __future__ import annotations

import inspect
import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable
from typing import Any

logger = logging.getLogger(__name__)

EventHandler = Callable[[Any], Awaitable[None] | None]


class Events:
    """Event name constants. Add new names here to make them discoverable."""

    ATTEMPT_RECORDED = "attempt.recorded"
    ATTEMPT_CORRECTED = "attempt.corrected"
    MODULE_STARTED = "module.started"
    MODULE_STOPPED = "module.stopped"
    CONFIG_CHANGED = "config.changed"
    REVIEW_SCHEDULED = "review.scheduled"


# Convenience aliases for modules that prefer plain imports.
ATTEMPT_RECORDED = Events.ATTEMPT_RECORDED
ATTEMPT_CORRECTED = Events.ATTEMPT_CORRECTED
CONFIG_CHANGED = Events.CONFIG_CHANGED


class EventBus:
    """A minimal async topic bus."""

    def __init__(self) -> None:
        self._handlers: dict[str, list[EventHandler]] = defaultdict(list)

    def subscribe(self, topic: str, handler: EventHandler) -> Callable[[], None]:
        """Subscribe ``handler`` and return an unsubscribe callback."""

        if not callable(handler):
            raise TypeError("event handler 必须可调用")
        self._handlers[topic].append(handler)

        def unsubscribe() -> None:
            self.unsubscribe(topic, handler)

        return unsubscribe

    def unsubscribe(self, topic: str, handler: EventHandler) -> None:
        handlers = self._handlers.get(topic)
        if not handlers:
            return
        try:
            handlers.remove(handler)
        except ValueError:
            return
        if not handlers:
            self._handlers.pop(topic, None)

    def subscriber_count(self, topic: str) -> int:
        return len(self._handlers.get(topic, ()))

    async def publish(self, topic: str, payload: Any = None) -> int:
        """Publish to a snapshot of subscribers; return delivery attempt count."""

        handlers = tuple(self._handlers.get(topic, ()))
        for handler in handlers:
            try:
                result = handler(payload)
                if inspect.isawaitable(result):
                    await result
            except Exception:  # noqa: BLE001 - subscriber failures are isolated
                logger.exception("事件订阅者执行失败: topic=%s handler=%r", topic, handler)
        return len(handlers)