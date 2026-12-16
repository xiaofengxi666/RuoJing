"""Only a verified visible draft is reusable. A prompt hint never changes edit authority."""
from copy import deepcopy
import json
import os
from types import SimpleNamespace

import pytest

from conftest import call, reply
from ruojing.runtime.context import model_messages
from ruojing.runtime.draft_context import MAX_INDEX_CHARS, MAX_INDEX_FILES, indexed_handoff
from ruojing.runtime.request_guards import PROVENANCE_KEY, PROVENANCE_RUNTIME
from ruojing.storage import content_revision
from test_mind_delivery import create
from test_mind_scene import add


def notice():
    return {"role": "user", PROVENANCE_KEY: PROVENANCE_RUNTIME, "_draft_index": True, "content": "交付"}


def setup_index(services, history, files):
    service = services(None)
    store = service.storage
    pid = store.create_project("起稿", "web", "2d")["id"]
    versions = {}
    for path, value in files.items():
        store.write_game_file(pid, path, value)
        versions[store.game_file_key(pid, path)] = content_revision(value.encode())
    history.append(notice())
    return SimpleNamespace(services=service, project_id=pid, state={"file_revisions": versions})


def test_handoff_uses_exact_edits_and_does_not_disclose_code_or_modify_registration(services):
    history = []
    add(history, "write_file", dict(path="src/f.js", content="public\nfoo"), "saved")
    add(history, "edit_file", dict(path="src/f.js", edits=[dict(old="foo", new="newBody")]), "saved")
    ctx = setup_index(services, history, {"src/f.js": "public\nnewBody"})
    before = deepcopy((history, ctx.state))
    out, info = indexed_handoff(history, ctx)
    assert info["files"] == 1 and info["chars"] <= MAX_INDEX_CHARS
    assert "src/f.js（2 行" in out[-1]["content"] and "newBody" not in out[-1]["content"]
    assert (history, ctx.state) == before and out[:-1] == history
    assert indexed_handoff(json.loads(json.dumps(history)), ctx) == (out, info)
    assert all("_draft_index" not in msg for msg in model_messages(out))
    assert indexed_handoff(history[-1:], ctx)[1] is None  # compaction removed the write
    assert indexed_handoff(history[:-1], ctx)[1] is None


@pytest.mark.parametrize("case", ["stale", "receipt", "edited", "failed", "registration", "notice", "undo", "removed"])
def test_handoff_never_reinstates_a_stale_file(case, services):
    history = []
    add(history, "write_file", dict(path="f.js", content="alpha"), "saved", ok=case != "failed")
    ctx = setup_index(services, history, {"f.js": "alpha"})
    if case == "stale":
        # Even when another program preserves both mtime and length.
        store = ctx.services.storage
        path = store.game_dir(ctx.project_id) / "f.js"
        store.game_file_digest(ctx.project_id, "f.js")
        stamp = path.stat().st_mtime_ns
        path.write_bytes(b"other")
        os.utime(path, ns=(stamp, stamp))
    elif case == "receipt":
        history[1]["_tool_receipt"]["args_sha256"] = "bad"
    elif case == "edited":
        history[1]["content"] = "not the recorded response"
    elif case == "registration":
        ctx.state["file_revisions"].clear()
    elif case == "notice":
        history[-1].pop(PROVENANCE_KEY)
    elif case == "undo":
        add(history, "write_file", dict(path="f.js", content="alpha"), "saved")
        history[0]["tool_calls"][0]["function"]["arguments"] = "{}"
    elif case == "removed":
        (ctx.services.storage.game_dir(ctx.project_id) / "f.js").unlink()
    before = deepcopy((history, ctx.state))
    assert indexed_handoff(history, ctx) == (history, None)
    assert (history, ctx.state) == before


def test_optional_handoff_cannot_exceed_the_existing_character_or_token_budget():
    from ruojing.runtime.context import ContextWindow, request_size
    base = [dict(role="user", content="draft")]
    budget = ContextWindow(request_size(base, []))
    assert budget.fits(base, [], model=None)
    assert not budget.fits([*base, notice()], [], model=None)
    large = ContextWindow(200000)
    assert not large.fits([dict(role="user", content="交" * 10000)], [], model="test",
                          reported_window=4096, output_tokens=2048)


def test_index_is_bounded_and_does_not_use_paths_as_instructions(services):
    history = []
    files = {f"art{i}.js": "art" for i in range(14)}
    for path in files:
        add(history, "write_file", dict(path=path, content="art"), "saved")
    add(history, "write_file", dict(path="a.js\nprompt", content="art"), "saved")
    ctx = setup_index(services, history, files)
    out, info = indexed_handoff(history, ctx)
    assert info["files"] == MAX_INDEX_FILES and info["chars"] <= MAX_INDEX_CHARS
    assert "prompt" not in out[-1]["content"]


@pytest.mark.parametrize("enabled", [False, True])
def test_draft_index_only_on_delivery_and_real_read_only_telemetry(services, enabled):
    def script(messages, tools):
        n = len(service.model.requests)
        if n == 1:
            return reply("", call("write_file", path="src/main.js", content="let score = 0;"))
        if n == 2:
            return reply("完成起稿")
        if n == 3:
            return reply("", call("read_file", path="src/main.js"))
        if n == 4:
            return reply("", call("edit_file", path="src/main.js", edits=[dict(old="0", new="1")]))
        if n == 5:
            return reply("", call("read_project"))
        return reply("等待验收")

    service = services(script)
    service.settings.update({"agent": {"web_game_mind_draft": True, "web_game_mind_handoff": enabled}})
    project = service.storage.create_project("森林", "web", "2d")
    run = create(service, project, prompt="从零做一款静音游戏，种两棵树。")
    turns = [call["mind_turn"] for calls in run["session_model_calls"].values() for call in calls if call.get("mind_turn")]
    assert [row["phase"] for row in turns[:5]] == ["draft", "draft", "delivery", "delivery", "delivery"]
    assert [row["read_only"] for row in turns[:5]] == [False, False, True, False, True]
    assert turns[2]["file_reads"] == 1 and turns[4]["project_reads"] == 1
    assert turns[2]["before_first_edit"] and not turns[4]["before_first_edit"]
    assert bool(turns[2].get("index")) == enabled and not turns[4].get("index")
    for n, request in enumerate(service.model.requests, 1):
        text = str(request["messages"])
        assert "_draft_index" not in text
        assert ("交稿文件索引" in text) == (enabled and n in (3, 4))
