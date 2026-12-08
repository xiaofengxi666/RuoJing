"""Exercise HTTP submission, the real SSE adapter, journals and recovery across Core restarts."""
import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from conftest import creator_client
from ruojing.llm import OpenAICompatible, tracked_chat


def frame(delta, finish=None):
    return "data: " + json.dumps({"choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}) + "\n\n"


def tool_frame(identity, name, arguments, *, complete=True, index=0):
    call = {"index": index, "id": identity, "type": "function", "function": {"name": name, "arguments": arguments}}
    return frame({"tool_calls": [call]}, "tool_calls" if complete else None)


@pytest.fixture(params=["truncated", "http520"])
def gateway(request):
    responses = [
        tool_frame("partial", "write_file", '{"path":"partial.js","content":', complete=False),
        tool_frame("write", "write_file", json.dumps({"path": "once.js", "content": "// once"})),
        tool_frame("validate", "engine_validate", "{}", complete=False)
        + tool_frame("play", "play_game", json.dumps({"name": "desktop", "device": "desktop",
                                                      "steps": [{"action": "inspect", "label": "inspect"}]}), index=1),
        frame({"content": "unfinished"}),
        frame({"content": "Finished"}, "stop"),
    ]
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            if self.path != "/v1/chat/completions" or len(requests) > len(responses):
                self.send_error(400)
                return
            if request.param == "http520" and len(requests) == 4:
                self.send_error(520, "upstream connection failed")
                return
            body = responses[len(requests) - 1].encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            # An advertised but missing tail makes httpx observe a real truncated stream.
            interrupted = len(requests) in {1, 4}
            self.send_header("Content-Length", str(len(body) + int(interrupted)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1", requests
        finally:
            server.shutdown()
            worker.join()


def settled(http, rid):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        response = http.get(f"/api/runs/{rid}")
        response.raise_for_status()
        run = response.json()
        if run["status"] in {"completed", "incomplete", "failed", "interrupted", "cancelled"}:
            return run
        time.sleep(0.04)
    pytest.fail(f"Run did not settle: {run['status']}")


def test_resume_real_gateway_after_partial_call_and_durable_write(tmp_path, monkeypatch, gateway, scripted_playtesting):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    url, requests = gateway
    with creator_client(monkeypatch) as http:
        http.put("/api/settings", json={"llm": {"base_url": url, "model": "fixture", "max_retries": 0,
                                                "max_stream_retries": 0}}).raise_for_status()
        project = http.post("/api/projects", json={"name": "gateway", "engine": "web", "dimension": "2d"}).json()
        pid = project["id"]
        start = http.post(f"/api/projects/{pid}/runs", json={"prompt": "Write once and inspect the game.",
                                                             "mode": "expert", "role": "web_engineer"})
        start.raise_for_status()
        rid = start.json()["id"]
        run = settled(http, rid)
        assert run.get("pause_reason") == "model_connection", run["error"]
        game = http.app.state.services.storage.game_dir(pid)
        assert not (game / "partial.js").exists() and not run["pending_calls"]
    with creator_client(monkeypatch) as http:
        assert len(requests) == 1
        http.post(f"/api/runs/{rid}/resume", json={}).raise_for_status()
        run = settled(http, rid)
        assert run.get("pause_reason") == "model_connection", run["error"]
        assert (game / "once.js").read_text("utf-8") == "// once"
        modified = (game / "once.js").stat().st_mtime_ns
        completed = {e["data"]["tool"]: e["data"] for e in http.app.state.services.storage.iter_run_events(pid, rid)
                     if e["type"] == "tool.completed"}
        for tool in ("engine_validate", "play_game"):
            assert completed[tool]["ok"], completed[tool]["output"]
        report_url = completed["play_game"]["artifacts"][0]
        report = http.get(report_url).json()
        assert report["ok"] and report["revision"] == http.app.state.services.storage.game_revision(pid)
        assert not http.get(f"/api/projects/{pid}/delivery").json()["accepted"]
    with creator_client(monkeypatch) as http:
        assert len(requests) == 4 and http.get(report_url).json() == report
        http.post(f"/api/runs/{rid}/resume", json={}).raise_for_status()
        run = settled(http, rid)
        assert run["status"] == "completed", run["error"]
        assert len(requests) == 5
        assert [m["tool_call_id"] for m in requests[-1]["messages"] if m["role"] == "tool"] == ["write", "validate", "play"]
        assert not (game / "partial.js").exists() and (game / "once.js").stat().st_mtime_ns == modified
        starts = [e["data"]["tool"] for e in http.app.state.services.storage.iter_run_events(pid, rid)
                  if e["type"] == "tool.started"]
        assert starts == ["write_file", "engine_validate", "play_game"]
        assert not http.get(f"/api/projects/{pid}/delivery").json()["accepted"]


def test_post_tool_heartbeat_expires_but_slow_reasoning_can_finish(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setattr("ruojing.llm.retry_delay", lambda *_: 0)
    submissions = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            submissions.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            retry = len(submissions) == 2
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(frame({"role": "assistant"}).encode())
            try:
                for _ in range(12):
                    self.wfile.write(frame({"reasoning_content": "thinking"}).encode() if retry else b": heartbeat\n\n")
                    self.wfile.flush()
                    time.sleep(.06)
                self.wfile.write(frame({"content": "done"}, "stop").encode())
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass  # The client closed the heartbeat-only attempt.

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        async def run():
            model = OpenAICompatible(lambda: dict(model="fixture", base_url=f"http://127.0.0.1:{server.server_port}/v1"),
                                     timeout=.4, retries=0, stream_retries=1)
            record = {}
            messages = [{"role": "assistant", "tool_calls": [{"id": "a", "type": "function",
                         "function": {"name": "write_file", "arguments": "{}"}}]},
                        {"role": "tool", "tool_call_id": "a", "content": "saved"}]
            try:
                result = await tracked_chat(record, model, messages)
            finally:
                await model.aclose()
            assert result.content == "done" and result.retries == 1
            assert [wait["first_event"] for wait in record["post_tool_waits"]] == [None, "reasoning_content"]
            assert record["post_tool_waits"][0]["wait_ms"] >= 350
            assert len(submissions) == 2 and submissions[0] == submissions[1]
        try:
            asyncio.run(run())
        finally:
            server.shutdown()
            thread.join()


def test_post_tool_wait_is_configured_or_calibrated_from_observed_first_events(monkeypatch):
    from ruojing import llm

    monkeypatch.setattr(llm, "_post_tool_latency", {})
    url, model = "http://fixture.invalid/v1/chat/completions", "fixture"
    assert llm.post_tool_wait({}, url, model, 300) == (300, "default")
    for wait_ms in (800, 1200, 900, 1500):
        llm.record_post_tool_latency(url, model, wait_ms)
    assert llm.post_tool_wait({}, url, model, 300) == (300, "default")  # 样本不足时不缩短
    llm.record_post_tool_latency(url, model, 1000)
    assert llm.post_tool_wait({}, url, model, 300) == (llm.POST_TOOL_MIN_WAIT, "calibrated")
    for _ in range(20):
        llm.record_post_tool_latency(url, model, 30_000)
    assert llm.post_tool_latency_profile(url, model)["p95_ms"] == 30_000
    assert llm.post_tool_wait({}, url, model, 300) == (90.0, "calibrated")
    assert llm.post_tool_wait({}, url, model, 60) == (60, "calibrated")
    assert llm.post_tool_wait({}, url, "other-model", 300) == (300, "default")
    assert llm.post_tool_wait({"post_tool_first_event_timeout": 45}, url, model, 300) == (45.0, "llm.post_tool_first_event_timeout")


def test_short_post_tool_wait_backs_off_so_slow_prefill_is_not_cut_twice(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setattr("ruojing.llm.retry_delay", lambda *_: 0)
    submissions = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            submissions.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            beats = 24 if len(submissions) == 1 else 10
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            try:
                self.wfile.write(frame({"role": "assistant"}).encode())
                for _ in range(beats):
                    self.wfile.write(b": heartbeat\n\n")
                    self.wfile.flush()
                    time.sleep(.05)
                self.wfile.write(frame({"content": "done"}, "stop").encode())
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass  # The client abandoned the heartbeat-only attempt.

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        async def run():
            config = dict(model="fixture", base_url=f"http://127.0.0.1:{server.server_port}/v1",
                          post_tool_first_event_timeout=.4)
            model = OpenAICompatible(lambda: config, timeout=5, retries=0, stream_retries=1)
            record = {}
            messages = [{"role": "assistant", "tool_calls": [{"id": "a", "type": "function",
                         "function": {"name": "write_file", "arguments": "{}"}}]},
                        {"role": "tool", "tool_call_id": "a", "content": "saved"}]
            try:
                result = await tracked_chat(record, model, messages)
            finally:
                await model.aclose()
            waits = record["post_tool_waits"]
            assert result.content == "done" and result.retries == 1
            assert [wait["first_event"] for wait in waits] == [None, "content"]
            assert [wait["limit_ms"] for wait in waits] == [400, 800]
            assert [wait["limit_source"] for wait in waits] == ["llm.post_tool_first_event_timeout",
                                                                 "llm.post_tool_first_event_timeout+backoff"]
            # 首次只等 0.4 秒就补发，远早于 5 秒的整体读超时。
            assert 350 <= waits[0]["wait_ms"] < 2000
            assert len(submissions) == 2 and submissions[0] == submissions[1]
        try:
            asyncio.run(run())
        finally:
            server.shutdown()
            thread.join()
