"""Exercise HTTP submission, the real SSE adapter, journals and recovery across Core restarts."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from conftest import creator_client


def frame(delta, finish=None):
    return "data: " + json.dumps({"choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}) + "\n\n"


def tool_frame(identity, name, arguments, *, complete=True):
    call = {"index": 0, "id": identity, "type": "function", "function": {"name": name, "arguments": arguments}}
    return frame({"tool_calls": [call]}, "tool_calls" if complete else None)


@pytest.fixture
def gateway():
    responses = [
        tool_frame("partial", "write_file", '{"path":"partial.js","content":', complete=False),
        tool_frame("write", "write_file", json.dumps({"path": "once.js", "content": "// once"})),
        tool_frame("play", "play_game", json.dumps({"name": "desktop", "device": "desktop",
                                                    "steps": [{"action": "inspect", "label": "inspect"}]})),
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
        if run["status"] in {"completed", "failed", "interrupted", "cancelled"}:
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
        completed = next(e["data"] for e in http.app.state.services.storage.iter_run_events(pid, rid)
                         if e["type"] == "tool.completed" and e["data"]["tool"] == "play_game")
        assert completed["ok"], completed["output"]
        report_url = completed["artifacts"][0]
        report = http.get(report_url).json()
        assert report["ok"] and report["revision"] == http.app.state.services.storage.game_revision(pid)
        assert not http.get(f"/api/projects/{pid}/delivery").json()["accepted"]
    with creator_client(monkeypatch) as http:
        assert len(requests) == 4 and http.get(report_url).json() == report
        http.post(f"/api/runs/{rid}/resume", json={}).raise_for_status()
        run = settled(http, rid)
        assert run["status"] == "completed", run["error"]
        assert len(requests) == 5
        assert [m["tool_call_id"] for m in requests[-1]["messages"] if m["role"] == "tool"] == ["write", "play"]
        assert not (game / "partial.js").exists() and (game / "once.js").stat().st_mtime_ns == modified
        starts = [e["data"]["tool"] for e in http.app.state.services.storage.iter_run_events(pid, rid)
                  if e["type"] == "tool.started"]
        assert starts == ["write_file", "play_game"]
        assert not http.get(f"/api/projects/{pid}/delivery").json()["accepted"]
