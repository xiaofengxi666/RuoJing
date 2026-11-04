from ruojing.events import EventBus


def test_slow_subscriber_gets_resync_while_history_and_fast_subscriber_keep_progress():
    bus = EventBus(queue_size=2)
    with bus.subscribe("one") as slow, bus.subscribe("one") as fast, bus.subscribe("two") as other:
        for status in ("queued", "planning", "completed"):
            event = bus.publish("run.status", "one", {"status": status}, run_id="run_one")
            assert fast.get_nowait() == event
        marker = slow.get_nowait()
        assert marker["type"] == "connection.resync"
        assert marker["project_id"] == "one" and marker["run_id"] is None
        assert marker["data"] == {"reason": "subscriber_overflow"}
        assert other.empty()
        assert bus.history("run_one")[-1]["data"]["status"] == "completed"
        assert all(e["type"] != "connection.resync" for e in bus.history("run_one"))


def test_repeated_overflow_retains_refresh_signal_even_with_one_slot():
    bus = EventBus(queue_size=1)
    with bus.subscribe() as queue:
        for index in range(20):
            bus.publish("agent.delta", "one" if index % 2 else "two", {"text": "chunk"})
        marker = queue.get_nowait()
        assert marker["type"] == "connection.resync" and marker["project_id"] is None
        event = bus.publish("run.status", "one", {"status": "completed"}, run_id="run_one")
        assert queue.get_nowait() == event
