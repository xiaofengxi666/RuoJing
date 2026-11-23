from ruojing.events import EventBus
from test_api import client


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


def test_reconnect_stream_replays_in_order_and_then_switches_to_live(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        bus = http.app.state.services.bus
        url = '/api/ws?project=one&replay=true'
        headers = {'Origin': 'http://testserver'}
        with http.websocket_connect(url, headers=headers) as ws:
            hello = ws.receive_json()
            assert hello["refresh"] == "initial"
        bus.publish("asset.created", "two", {"name": "unrelated"})
        approval = bus.publish("run.status", "one", {"status": "awaiting_approval"}, run_id="run_one")
        delta = bus.publish("agent.delta", "one", {"text": "在等待确认"}, run_id="run_one")
        asset = bus.publish("asset.created", "one", {"name": "新封面"})
        resume = url + '&instance=' + hello["instance"] + '&after='
        with http.websocket_connect(resume + str(hello["cursor"]), headers=headers) as ws:
            assert ws.receive_json()["refresh"] is None
            assert ws.receive_json() == approval
            # Drop the socket halfway through replay, before the client receives the other frames.
        with http.websocket_connect(resume + str(approval["seq"]), headers=headers) as ws:
            assert ws.receive_json()["cursor"] == approval["seq"]
            assert ws.receive_json() == delta
            assert ws.receive_json() == asset
            ws.send_json({"type": "ping"})
            assert ws.receive_json() == {"type": "pong"}
            live = http.portal.call(lambda: bus.publish("run.status", "one", {"status": "completed"}, run_id="run_one"))
            assert ws.receive_json() == live


def test_invalid_or_expired_cursor_requests_one_snapshot_and_excludes_old_frames():
    bus = EventBus(replay_size=2)
    instance = bus.resume_frames("one", None, None)[0]["instance"]
    for index in range(3):
        bus.publish("run.status", "one", {"index": index})
    for worker, cursor, reason in [(instance, 0, "cursor_expired"), (instance, 4, "cursor_expired"),
                                   ("previous-instance", 3, "instance_changed")]:
        hello, frames = bus.resume_frames("one", worker, cursor)
        assert (hello["refresh"], hello["cursor"], frames) == (reason, 3, [])
    hello, frames = bus.resume_frames("one", instance, 1)
    assert hello["refresh"] is None and [event["seq"] for event in frames] == [2, 3]
    bus.forget_project("one")
    assert bus.resume_frames(None, instance, 2)[0]["refresh"] == "cursor_expired"
