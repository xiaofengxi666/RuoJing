import asyncio
from dataclasses import replace

import pytest
from pydantic import BaseModel

from conftest import creator_client, reply
from ruojing.runtime.tools import ToolContext, ToolRegistry
from ruojing.storage import FileConflictError, content_revision
from ruojing.task_changes import capture, log_path, make_change, net_changes, read_changes, record_change


def setup(services):
    svc = services(lambda *_: reply("done"))
    pid = svc.storage.create_project("line diffs", "web", "2d")["id"]
    return svc, pid, ToolContext(svc, pid, run_id="diffs", task_id="one", role="worker", active_tool="write")


def captured(ctx):
    return capture(lambda *args: record_change(ctx, *args))


def test_interleaved_tasks_capture_only_their_actual_writes_even_in_threads(services):
    svc, pid, first = setup(services)
    second = replace(first, task_id="two", state={})
    local = ToolRegistry()

    class Args(BaseModel):
        text: str

    @local.register("write", "test write", Args)
    async def write(ctx, args):
        await asyncio.to_thread(svc.storage.write_game_file, pid, "a.txt", args.text)
        return "saved"

    async def main():
        a, b = asyncio.Event(), asyncio.Event()

        async def one():
            await local.call(first, "write", '{"text":"first\\n"}', ["write"])
            a.set()
            await b.wait()
            await local.call(first, "write", '{"text":"third\\n"}', ["write"])

        async def two():
            await a.wait()
            await local.call(second, "write", '{"text":"second\\n"}', ["write"])
            b.set()

        await asyncio.gather(one(), two())

    asyncio.run(main())
    one = read_changes(svc.storage, pid, "diffs", "one")["changes"]
    two = read_changes(svc.storage, pid, "diffs", "two")["changes"]
    assert len(one) == 2 and len(two) == 1
    assert one[0]["status"] == "added" and "+first\n" in one[0]["diff"]
    assert "-second\n+third\n" in one[1]["diff"]
    assert "-first\n+second\n" in two[0]["diff"]
    assert one[0]["after_revision"] == two[0]["before_revision"]
    assert one[1]["before_revision"] == two[0]["after_revision"]
    assert [row["task_id"] for row in one + two] == ["one", "one", "two"]
    assert net_changes(read_changes(svc.storage, pid, "diffs", "one")) == [
        dict(path="a.txt", status="needs_review", operations=2)]
    assert net_changes(read_changes(svc.storage, pid, "diffs", "two")) == [
        dict(path="a.txt", status="modified", operations=1)]


def test_net_changes_distinguish_restoration_and_temporary_files(services):
    svc, pid, ctx = setup(services)
    store = svc.storage
    store.write_game_file(pid, "speed.txt", "8")
    store.write_game_file(pid, "old.txt", "old")
    with captured(ctx):
        store.write_game_file(pid, "speed.txt", "10")
        store.write_game_file(pid, "temp.txt", "")
        store.write_game_file(pid, "speed.txt", "8")
        store.delete_game_file(pid, "temp.txt", expected_revision=content_revision(b""))
        store.write_game_bytes(pid, "pixel.png", b"\0\xff")
        store.delete_game_file(pid, "old.txt", expected_revision=content_revision(b"old"))
    saved = read_changes(store, pid, "diffs", "one")
    assert [(r["path"], r["status"], r["operations"]) for r in net_changes(saved)] == [
        ("speed.txt", "restored", 2), ("temp.txt", "temporary", 2), ("pixel.png", "added", 1), ("old.txt", "deleted", 1)]
    saved["changes"][0]["truncated"] = True
    del saved["changes"][1]["before_revision"]
    assert [r["status"] for r in net_changes(saved)] == ["needs_review", "needs_review", "added", "deleted"]


def test_noops_conflicts_and_rolled_back_batches_do_not_claim_changes(services, monkeypatch):
    import ruojing.storage as module
    svc, pid, ctx = setup(services)
    svc.storage.write_game_file(pid, "a.txt", "before")
    original = module._atomic_write

    def fail(path, content):
        if path.name == "b.txt":
            raise OSError("disk error")
        return original(path, content)

    monkeypatch.setattr(module, "_atomic_write", fail)
    with captured(ctx):
        svc.storage.write_game_file(pid, "a.txt", "before")
        with pytest.raises(FileConflictError):
            svc.storage.write_game_file(pid, "a.txt", "conflict", expected_revision="wrong")
        with pytest.raises(OSError):
            svc.storage.apply_game_changes(pid, [("a.txt", b"after", content_revision(b"before")),
                                                 ("b.txt", b"new", None)], [])
    assert (svc.storage.game_dir(pid) / "a.txt").read_bytes() == b"before"
    assert read_changes(svc.storage, pid, "diffs", "one")["changes"] == []
    with captured(ctx):
        svc.storage.delete_game_file(pid, "a.txt", expected_revision=content_revision(b"before"))
    [row] = read_changes(svc.storage, pid, "diffs", "one")["changes"]
    assert row["status"] == "deleted" and "-before\n\\ No newline" in row["diff"]


def test_text_binary_and_size_limits_are_explicit():
    assert "\\ No newline at end of file" in make_change("a.txt", b"one", b"two")["diff"]
    assert make_change("a.png", None, b"PNG")["binary"]
    assert make_change("a.txt", b"\xff", b"utf8")["reason"] == "encoding"
    assert make_change("a.txt", b"\0", b"utf8")["reason"] == "binary"
    assert make_change("a.txt", b"x" * 128001, b"small")["reason"] == "file_limit"
    assert make_change("a.txt", None, b"a\n" * 4001)["reason"] == "line_limit"
    big = make_change("a.txt", b"a" * 13000, b"b" * 13000)
    assert big["reason"] == "diff_limit" and len(big["diff"]) <= 24000


def test_log_caps_and_corruption_are_visible_without_retrying_mutations(services, monkeypatch):
    svc, pid, ctx = setup(services)
    monkeypatch.setattr("ruojing.task_changes.MAX_RECORDS", 1)
    with captured(ctx):
        svc.storage.write_game_file(pid, "a.txt", "one")
        svc.storage.write_game_file(pid, "a.txt", "two")
        svc.storage.write_game_file(pid, "a.txt", "three")
    saved = read_changes(svc.storage, pid, "diffs", "one")
    assert saved["limited"] and len(saved["changes"]) == 1
    assert net_changes(saved) == [dict(path="a.txt", status="needs_review", operations=1)]
    path = log_path(svc.storage, pid, "diffs", "one")
    with path.open("ab") as stream:
        stream.write(b'{"torn":')
    damaged = read_changes(svc.storage, pid, "diffs", "one")
    assert damaged["incomplete"] and net_changes(damaged)[0]["status"] == "needs_review"
    assert (svc.storage.game_dir(pid) / "a.txt").read_text() == "three"


def test_recording_failure_never_turns_a_completed_write_into_a_retry(services, monkeypatch):
    svc, pid, ctx = setup(services)

    def fail(*args):
        raise OSError("cannot open diff log")

    monkeypatch.setattr("ruojing.task_changes.log_path", fail)
    with captured(ctx):
        svc.storage.write_game_file(pid, "a.txt", "kept")
    assert (svc.storage.game_dir(pid) / "a.txt").read_bytes() == b"kept"
    assert any("任务差异未能保存" in e["data"].get("message", "") for e in svc.bus.history("diffs"))


def test_malformed_or_foreign_records_are_not_forwarded_to_the_viewer(services):
    import json
    svc, pid, ctx = setup(services)
    with captured(ctx):
        svc.storage.write_game_file(pid, "a.txt", "kept")
    path = log_path(svc.storage, pid, "diffs", "one")
    row = read_changes(svc.storage, pid, "diffs", "one")["changes"][0]
    with path.open("ab") as stream:
        for bad in ({**row, "index": 2, "diff": 3}, {**row, "index": 3, "task_id": "other"}, []):
            stream.write((json.dumps(bad) + "\n").encode())
    result = read_changes(svc.storage, pid, "diffs", "one")
    assert result["incomplete"] and result["changes"] == [row]


def test_read_api_requires_creator_auth_and_persisted_task_membership(services, monkeypatch):
    from ruojing.services import Services
    svc, pid, ctx = setup(services)
    ctx = replace(ctx, run_id="run_diffs")
    svc.storage.save_run(dict(id="run_diffs", project_id=pid, status="completed", prompt="work",
                              created_at="2026-10-23T00:00:00Z", tasks=[dict(id="one")]))
    with captured(ctx):
        svc.storage.write_game_file(pid, "a.txt", "<script>untrusted</script>")
    monkeypatch.setattr(Services, "create", lambda: svc)
    with creator_client(monkeypatch) as client:
        endpoint = "/api/runs/run_diffs/tasks/one/changes"
        result = client.get(endpoint)
        assert result.status_code == 200 and len(result.json()["changes"]) == 1
        assert result.json()["net_changes"] == [dict(path="a.txt", status="added", operations=1)]
        hunk_summary = result.json()["hunk_summary"]
        assert hunk_summary["agent_hunks"] == 1 and hunk_summary["files_touched"] == 1
        assert hunk_summary["externally_modified_paths"] == []
        svc.storage.write_game_file(pid, "a.txt", "externally edited\n")
        assert client.get(endpoint).json()["hunk_summary"]["externally_modified_paths"] == ["a.txt"]
        assert client.get(endpoint, headers={"Authorization": ""}).status_code == 401
        assert client.get("/api/runs/run_diffs/tasks/foreign/changes").status_code == 404
        assert client.get("/api/runs/foreign/tasks/one/changes").status_code == 404
