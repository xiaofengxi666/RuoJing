"""First play hints should be usable after a small edit as well as a full rewrite."""
from copy import deepcopy

import pytest

from ruojing.runtime.draft_context import compact_verification
from ruojing.runtime.play_hints import candidates
from ruojing.tools.builtin import numbered_page
from test_verify_context import _versioned_context, exchange


PAGE = """<!doctype html>
<meta charset="utf-8"><title>记数</title>
<button id="begin">开始</button><button id="mark">计数</button><button id="undo">撤回</button>
<output id="number">0</output>
<script>
const KEYS = {Enter:'begin', 'KeyA':'mark', KeyZ:'undo'};
let count=0, phase='ready';
function show(){document.getElementById('number').textContent = count}
document.getElementById('begin').onclick=()=>{phase='playing';count=0;show()};
document.getElementById('mark').onclick=()=>{count++;show()};
document.getElementById('undo').onclick=()=>{count=0;show()};
function handle(event){
  const id = KEYS[event.code];
  if(id) document.getElementById(id).click();
}
window.addEventListener('keydown',handle);
window.__ruojingInspect=()=>({phase,count,score:count});
</script>"""
EDIT = dict(old="()=>{count=0;show()}", new="()=>{count=Math.max(0,count-1);show()}")
UPDATED = PAGE.replace(EDIT["old"], EDIT["new"])


@pytest.mark.parametrize("handler", ["handle", "(event) => { act(KEYS[event.code]); }",
                                     "event => { act(KEYS[event.code]); }"])
def test_code_lookup_matches_a_registered_handler_and_real_button_ids(handler):
    result = candidates(PAGE.replace("'keydown',handle", "'keydown'," + handler))
    assert result.keys == ["Enter", "KeyA", "KeyZ"]
    assert result.bindings == ("Enter→#begin", "KeyA→#mark", "KeyZ→#undo")
    assert result.fields == ["phase", "count", "score"]
    assert "KeyZ→#undo" in result.text() and "不能作验收结论" in result.text()


@pytest.mark.parametrize("change", [
    ("KEYS[event.code]", "KEYS[other.code]"),
    ("KEYS[event.code]", "KEYS[event.key]"),
    ("KEYS[event.code]", "'KEYS[event.code]'"),
    ("KEYS[event.code]", "foo.KEYS[event.code]"),
    ("KEYS[event.code]", "null /* KEYS[event.code] */"),
    ("const KEYS", "const KEYS = {}; const KEYS"),
    ("KeyZ:'undo'", "KeyZ:'undo', KeyZ:'begin'"),
    ("KeyZ:'undo'", "KeyZ:'undo', ...other"),
    ("KeyZ:'undo'", "KeyZ:'ignored prose'"),
    ("'keydown'", "'keyup'"),
])
def test_indirect_unused_and_ambiguous_maps_do_not_supply_keys(change):
    result = candidates(PAGE.replace(*change))
    assert not result.keys and not result.bindings


def test_binding_requires_an_observed_button_id():
    result = candidates(PAGE.replace("KeyZ:'undo'", "KeyZ:'missing'"))
    assert result.keys == ["Enter", "KeyA"] and "missing" not in result.text()


@pytest.mark.parametrize("case", ["linked", "other_script", "comment", "different_version", "unregistered", "bad_receipt"])
def test_cross_file_binding_uses_only_the_verified_entry_and_its_script(services, case):
    html, _, script = PAGE.partition("<script>")
    script = script.removesuffix("</script>")
    entry = html + '<script type="module" src="./src/main.js"></script>' + "<!--layout-->" * 30
    if case == "other_script":
        entry = entry.replace("src/main.js", "src/other.js")
    elif case == "comment":
        entry = entry.replace("<script", "<!-- <script").replace("</script>", "</script> -->")
    ctx = _versioned_context(services, script)
    ctx.services.storage.write_game_bytes(ctx.project_id, "index.html",
                                          (entry + ("!" if case == "different_version" else "")).encode())
    msgs = exchange("write_file", dict(path="index.html", content=entry), "已写入口", ok=case != "bad_receipt")
    if case == "unregistered":
        msgs.clear()
    msgs += exchange("write_file", dict(path="src/main.js", content=script), "已写脚本")
    lines = script.splitlines()
    msgs += exchange("read_file", dict(path="src/main.js"), numbered_page(lines, 0, len(lines)))
    tools = [dict(function=dict(name=name)) for name in ("read_file", "play_game")]
    out, _, _ = compact_verification(msgs, tools, ctx, {}, focus="play_game")
    assert ("KeyZ→#undo" in out[-3]["content"]) == (case == "linked")


def test_mismatched_edit_read_never_supplies_buttons_to_another_script(services):
    html, _, script = PAGE.partition("<script>")
    entry = html + '<script src="src/main.js"></script>' + "<!--layout-->" * 30
    ctx = _versioned_context(services, script)
    store, pid = ctx.services.storage, ctx.project_id
    store.write_game_bytes(pid, "index.html", entry.encode())
    ctx.state["file_revisions"][store.game_file_key(pid, "index.html")] = store.game_file_digest(pid, "index.html")[0]
    ctx.state["maker_plan"] = dict(scope="iteration")
    messages = exchange("write_file", dict(path="src/main.js", content=script), "已写脚本")
    messages += exchange("edit_file", dict(path="index.html", old="旧标题", new="记数"), "已修改入口")
    messages += exchange("read_file", dict(path="index.html"), "过期的入口内容" * 100)
    tools = [dict(function=dict(name=name)) for name in ("read_file", "play_game")]
    out, shown, _ = compact_verification(messages, tools, ctx, {}, focus="play_game")
    assert shown == tools and "KeyZ→#undo" not in str(out)


@pytest.mark.parametrize("case", [
    "complete", "crlf", "old_play", "old_read", "old_revision", "missing_revision", "partial",
    "failed_edit", "wrong_file", "missing_edit", "read_first", "wrong_receipt", "wrong_mode", "no_focus",
])
def test_first_play_after_verified_incremental_edit(services, case):
    path = "src/main.js"
    ctx = _versioned_context(services, UPDATED.replace("\n", "\r\n") if case == "crlf" else UPDATED)
    ctx.state["maker_plan"] = dict(scope="edit" if case == "wrong_mode" else "iteration")
    if case == "old_play":
        ctx.state["playtests"] = {"pt": dict(revision="before")}
    if case == "missing_revision":
        ctx.state["file_revisions"].clear()
    if case == "old_revision":
        ctx.services.storage.write_game_bytes(ctx.project_id, path, PAGE.encode())
    lines = (PAGE if case == "old_read" else UPDATED).splitlines()
    limit = 12 if case == "partial" else 200
    edit = exchange("edit_file", dict(EDIT, path="other.js" if case == "wrong_file" else path),
                    "已修改", ok=case != "failed_edit")
    read = exchange("read_file", dict(path=path, limit=limit), numbered_page(lines[:limit], 0, len(lines)))
    if case == "wrong_receipt":
        read[1]["content"] += "!"
    messages = read + edit if case == "read_first" else ([] if case == "missing_edit" else edit) + read
    original = deepcopy(messages)
    tools = [dict(function=dict(name=name)) for name in ("read_file", "play_game", "read_tool_output")]
    focus = None if case == "no_focus" else "play_game"
    out, shown, folded = compact_verification(messages, tools, ctx, {}, focus=focus)
    assert original == messages and folded == 0
    if case in {"complete", "crlf", "old_play"}:
        assert shown == [tools[1]] and "KeyZ→#undo" in out[1]["content"]
        assert out[0] == edit[0] and out[2:] == read
    else:
        assert shown == tools and out == messages


def test_first_check_after_an_edit_uses_real_inputs_and_the_undo_contract(services):
    from conftest import call, reply
    from test_candidate_review import edit, execute

    def prepare(service, pid):
        service.storage.write_game_file(pid, "index.html", PAGE)

    def press(key, area, path, value):
        return dict(action="key", key=key, label=key, capture=True,
                    expect=dict(area=area, path=path, value=value, criterion_id="undo" if key == "KeyZ" else "target"))

    turns = []

    def script(messages, tools):
        names = {t["function"]["name"] for t in tools or ()}
        turns.append(names)
        if len(turns) == 1:
            return reply("", call("read_file", path="index.html"))
        if len(turns) == 2:
            change = edit(**EDIT)
            change.usage = dict(prompt_tokens=4800, completion_tokens=125000)
            return change
        if len(turns) == 3:
            assert "write_file" not in names and "read_file" in names
            return reply("", call("engine_validate"), call("engine_run"), call("read_file", path="index.html"))
        if len(turns) == 4:
            assert names == {"play_game"}
            assert any("KeyZ→#undo" in m.get("content", "") for m in messages if m["role"] == "tool")
            assert "expect.criterion_id=undo" in messages[-1]["content"]
            return reply("", call("play_game", device="desktop", name="两次操作后撤回", steps=[
                press("Enter", "start", "phase", "playing"), press("KeyA", "progress", "count", 1),
                press("KeyA", "progress", "count", 2), press("KeyZ", "progress", "count", 1)]))
        assert "read_file" in names
        return reply("已复测桌面撤回。")

    service = services(script)
    service.settings.update(dict(llm=dict(model="deepseek-flash", vision_model="", max_tokens=131072),
                                 agent=dict(budget_cost_weighted=False)))
    run = execute(service, "修复桌面按 Z 撤回，恢复计数和分数。", prepare=prepare, max_run_tokens=200000)
    task, = run["tasks"]
    assert run["status"] == "completed", (turns, task.get("error"), run.get("error"))
    assert task["diagnostics"]["first_play_focus"] == dict(step=4, tools=["play_game"])
    assert not task["diagnostics"].get("verification_files_folded")
    report, = task["experience"]["evidence"]
    assert report["ok"] and report["checks"][-1]["criterion_id"] == "undo"
    assert report["checks"][-1]["actual"] == 1 and run["token_budget"]["phase_used"]["repair"] == 0
