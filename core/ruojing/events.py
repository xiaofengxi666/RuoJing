"""In-process event bus: every agent step, tool call and asset is published once and fanned out to
WebSocket subscribers; a bounded per-run history lets late clients catch up."""
import asyncio
from copy import deepcopy
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import uuid4

from typing_extensions import TypedDict


class _EventFields(TypedDict):
    seq: int
    ts: str
    run_id: str | None
    task_id: str | None
    agent: str | None
    data: dict[str, Any]


class EventFrame(_EventFields):
    type: str
    project_id: str


class ResyncFrame(_EventFields):
    type: Literal["connection.resync"]
    project_id: str | None


class ConnectionReady(TypedDict):
    type: Literal["connection.ready"]
    instance: str
    cursor: int
    refresh: Literal["initial", "instance_changed", "cursor_expired"] | None


class Ping(TypedDict):
    type: Literal["ping"]


class Pong(TypedDict):
    type: Literal["pong"]


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class EventBus:
    def __init__(self, history: int = 500, queue_size: int = 2000, replay_size: int = 2000):
        self._seq = 0
        self._instance = uuid4().hex
        self._frames: deque[EventFrame] = deque(maxlen=max(1, replay_size))
        self._expired = 0
        self._subscribers: set[tuple[asyncio.Queue, str | None]] = set()
        self._history: dict[str, deque] = defaultdict(lambda: deque(maxlen=history))
        self._queue_size = queue_size

    def publish(self, type: str, project_id: str, data: dict[str, Any] | None = None, *, run_id: str | None = None,
                task_id: str | None = None, agent: str | None = None) -> EventFrame:
        self._seq += 1
        event = EventFrame(seq=self._seq, ts=now(), project_id=project_id, run_id=run_id, task_id=task_id,
                           agent=agent, type=type, data=deepcopy(data or {}))
        if len(self._frames) == self._frames.maxlen:
            self._expired = max(self._expired, self._frames[0]["seq"])
        self._frames.append(event)
        if run_id and type != "agent.delta":
            self._history[run_id].append(event)
        for queue, project in list(self._subscribers):
            if project in (None, project_id):
                try:
                    queue.put_nowait(event)
                except asyncio.QueueFull:
                    # Replace the stale backlog with a transport-only refresh marker.
                    # Repeated overflows replace the marker too, so a slow client always
                    # learns it missed events once it starts consuming again.
                    while not queue.empty():
                        queue.get_nowait()
                    queue.put_nowait(ResyncFrame(seq=event["seq"], ts=event["ts"], project_id=project,
                                                run_id=None, task_id=None, agent=None, type="connection.resync",
                                                data={"reason": "subscriber_overflow"}))
        return event

    def history(self, run_id: str) -> list[dict]:
        return list(self._history.get(run_id, ()))

    def resume_frames(self, project_id: str | None, instance: str | None, after: int | None
                      ) -> tuple[ConnectionReady, list[EventFrame]]:
        """Capture the handshake and backlog immediately after subscribing, before the first await."""
        reason = None
        if instance != self._instance:
            reason = "instance_changed" if instance else "initial"
        elif after is None or after < self._expired or after > self._seq:
            reason = "cursor_expired"
        frames = [] if reason else [event for event in self._frames if event["seq"] > after
                                    and (project_id is None or event["project_id"] == project_id)]
        # A pending backlog starts at the client's cursor so a second disconnect
        # cannot skip unread frames. An empty backlog can advance to the live edge.
        hello = ConnectionReady(type="connection.ready", instance=self._instance,
                                cursor=self._seq if reason or not frames else after, refresh=reason)
        return hello, frames

    def forget(self, run_id: str) -> None:
        """Release a persisted run's cache without resetting transport sequence IDs."""
        self._history.pop(run_id, None)

    def forget_project(self, project_id: str) -> None:
        removed = [event["seq"] for event in self._frames if event["project_id"] == project_id]
        if removed:
            self._expired = max(self._expired, removed[-1])
            self._frames = deque((event for event in self._frames if event["project_id"] != project_id),
                                 maxlen=self._frames.maxlen)
        for rid, events in list(self._history.items()):
            if any(event["project_id"] == project_id for event in events):
                self.forget(rid)

    def advance(self, seq: int) -> None:
        """Reserve persisted sequence IDs without loading finished runs into memory."""
        self._seq = max(self._seq, seq)

    def restore(self, run_id: str, events: list[dict]) -> None:
        """Import saved history before publishing, so reconnecting clients see fresh sequence IDs."""
        known = {e["seq"] for e in self._history[run_id]}
        for event in events:
            self._seq = max(self._seq, event["seq"])
            if event.get("run_id") == run_id and event["seq"] not in known:
                self._history[run_id].append(deepcopy(event))
                known.add(event["seq"])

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
