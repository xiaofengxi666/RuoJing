"""In-process event bus: every agent step, tool call and asset is published once and fanned out to
WebSocket subscribers; a bounded per-run history lets late clients catch up."""
import asyncio
import itertools
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import Any


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class EventBus:
    def __init__(self, history: int = 500, queue_size: int = 2000):
        self._seq = itertools.count(1)
        self._subscribers: set[tuple[asyncio.Queue, str | None]] = set()
        self._history: dict[str, deque] = defaultdict(lambda: deque(maxlen=history))
        self._queue_size = queue_size

    def publish(self, type: str, project_id: str, data: dict[str, Any] | None = None, *, run_id: str | None = None,
                task_id: str | None = None, agent: str | None = None) -> dict:
        event = dict(seq=next(self._seq), ts=now(), project_id=project_id, run_id=run_id, task_id=task_id,
                     agent=agent, type=type, data=data or {})
        if run_id and type != "agent.delta":
            self._history[run_id].append(event)
        for queue, project in list(self._subscribers):
            if project in (None, project_id):
                try:
                    queue.put_nowait(event)
                except asyncio.QueueFull:
                    pass  # A stalled client drops events rather than blocking producers.
        return event

    def history(self, run_id: str) -> list[dict]:
        return list(self._history.get(run_id, ()))

    def subscribe(self, project_id: str | None = None):
        bus = self

        class Subscription:
            def __init__(self):
                self.queue: asyncio.Queue = asyncio.Queue(bus._queue_size)
                self.key = (self.queue, project_id)

            def __enter__(self):
                bus._subscribers.add(self.key)
                return self.queue

            def __exit__(self, *exc):
                bus._subscribers.discard(self.key)

        return Subscription()
