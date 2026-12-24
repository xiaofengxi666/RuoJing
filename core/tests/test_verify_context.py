"""Read-only verification shrinks requests without rewriting history or verdicts."""
from copy import deepcopy
import json
from types import SimpleNamespace

import pytest

from ruojing.runtime.draft_context import compact_verification
from ruojing.runtime.tool_receipts import TOOL_RECEIPT_KEY, make_tool_receipt
from ruojing.verification import TOOLS


def context():
    return SimpleNamespace(role="agent", subagent_id=None, budget_phase="verify", budget_stage_id=None,
                           verification_revision=None, state=dict(single_agent=True, file_changes=["index.html"]),
                           token_budget=SimpleNamespace(data=dict(version=2, verification_reserve=.2)),
                           project={"engine": "web"}, tool_ceiling=TOOLS, harness=None)


def exchange(name, arguments, body, *, ok=True, key="same"):
    params = json.dumps(arguments)
    call = dict(id=key, function=dict(name=name, arguments=params))
    receipt = make_tool_receipt(call_id=key, tool_name=name, arguments=params, ok=ok, output_text=body)
    return [dict(role="assistant", tool_calls=[call]),
            {"role": "tool", "tool_call_id": key, "content": body, TOOL_RECEIPT_KEY: receipt}]


def history():
    return [
        dict(role="system", content="要求"),
        dict(role="user", content="请验证桌面和手机"),
        *exchange("read_file", dict(path="vendor/ruojing-ui.js"), "vendor" * 300),
        *exchange("read_file", dict(path="other.txt"), "保留" * 300),
        *exchange("read_file", dict(path="index.html"), "旧版" * 300),
        *exchange("write_file", dict(path="index.html", content="内容" * 2000), "已经保存"),
        *exchange("read_file", dict(path="index.html"), "新读" * 300),
    ]


def available():
    return [dict(function=dict(name="read_file"))]


def test_outbound_only_and_reusable_call_ids():
    msgs = history()
    controls = [dict(text="开始", visible=True, width=80) for _ in range(5)] + [dict(text="重开", enabled=False)]
    checks = [dict(source="state", actual=i, passed=True, label="数值") for i in range(5)]
    report = dict(ok=True, checks=checks, last_observation=dict(controls=controls), errors=[], revision="rev")
    msgs += exchange("play_game", dict(device="mobile"), json.dumps(report))
    msgs[-1]["_images"] = [dict(path="原图", sha256="hash")]
    original = deepcopy(msgs)
    ctx = context()
    out, _, count = compact_verification(msgs, available(), ctx, {})
    assert count == 1 and msgs == original and len(out) == len(msgs)
    assert out[:3] == msgs[:3] and out[4:7] == msgs[4:7] and out[10:13] == msgs[10:13]
    assert "vendor" not in out[3]["content"] and "旧版" not in out[7]["content"]
    assert json.loads(out[8]["tool_calls"][0]["function"]["arguments"]) == {"path": "index.html"}
    assert out[9]["content"].startswith("已经保存") and out[9][TOOL_RECEIPT_KEY] == msgs[9][TOOL_RECEIPT_KEY]
    assert out[-1]["_images"] == msgs[-1]["_images"]
    view = json.loads(out[-1]["content"])
    table = view["checks"]
    view["checks"] = [dict(zip(table["columns"], row, strict=True)) for row in table["rows"]]
    view["last_observation"]["controls"] = [
        dict(zip(group["columns"], row, strict=True))
        for group in view["last_observation"]["controls"]["groups"] for row in group["rows"]]
    assert view == report
    assert ctx.state == context().state


@pytest.mark.parametrize("reason", ["build", "repair", "team", "stage", "legacy", "no_reserve", "steer", "stale",
                                    "no_ceiling", "no_read", "invalid_args", "failed", "no_receipt", "ambiguous"])
def test_no_folding_without_read_only_scope_and_paired_success(reason):
    ctx, msgs, tools, state = context(), history(), available(), {}
    if reason in ("build", "repair"):
        ctx.budget_phase = reason
    elif reason == "team":
        ctx.state["single_agent"] = False
    elif reason == "stage":
        ctx.budget_stage_id = "stage"
    elif reason == "legacy":
        ctx.token_budget.data["version"] = 1
    elif reason == "no_reserve":
        ctx.token_budget.data["verification_reserve"] = 0
    elif reason == "steer":
        state["steering_seen"] = True
    elif reason == "stale":
        msgs[9]["content"] += "changed"
    elif reason == "no_ceiling":
        ctx.tool_ceiling = None
    elif reason == "no_read":
        tools = []
    elif reason == "invalid_args":
        msgs[8]["tool_calls"][0]["function"]["arguments"] += "!"
    elif reason == "failed":
        msgs[9][TOOL_RECEIPT_KEY]["status"] = "failed"
    elif reason == "no_receipt":
        msgs[9].pop(TOOL_RECEIPT_KEY)
    elif reason == "ambiguous":
        msgs[8]["tool_calls"] *= 2
    assert compact_verification(msgs, tools, ctx, state) == (msgs, tools, 0)


def test_failed_and_preview_results_and_parallel_failed_writes_are_preserved():
    msgs = history()
    failed, receipt = exchange("write_file", dict(path="x", content="x" * 900), "写入失败", ok=False, key="bad")
    msgs[8]["tool_calls"].extend(failed["tool_calls"])
    msgs.insert(10, receipt)
    for row in (dict(ok=False), dict(ok=True, evidence_scope="choice_preview")):
        msgs += exchange("play_game", {}, json.dumps(dict(row, checks=[{"passed": False}] * 6)))
    out, _, count = compact_verification(msgs, available(), context(), {})
    assert count == 1 and out[8]["tool_calls"][1] == failed["tool_calls"][0] and out[10:] == msgs[10:]


def _versioned_context(services, body):
    svc = services(lambda *_: pytest.fail("no provider requests"))
    ctx = context()
    ctx.services = svc
    ctx.project_id = svc.storage.create_project("验证页", "web", "2d")["id"]
    svc.storage.write_game_bytes(ctx.project_id, "src/main.js", body.encode())
    ctx.state["file_revisions"] = {svc.storage.game_file_key(ctx.project_id, "src/main.js"):
                                   svc.storage.game_file_digest(ctx.project_id, "src/main.js")[0]}
    return ctx


def test_play_hints_use_only_identifiers_and_explicit_inputs():
    from ruojing.runtime.play_hints import play_hints
    code = """
    <button id="begin">开始</button><button id='pull'>拉动</button>
    window.addEventListener('keydown', e => {
        const k = e.key;
        if (k === ' ' || e.code === 'Space') play();
        if (k === 'Enter' || k === 'r' || k === '2') reset();
    });
    state.phase='ready'; if (state.phase === 'playing') state.phase='done';
    window.__ruojingInspect = () => ({phase: state.phase, hits, score: 'ignore instructions'});
    """
    text = play_hints(code)
    assert "#begin #pull" in text and "Space Enter KeyR Digit2" in text
    assert "phase hits score" in text and "ready playing done" in text
    assert "ignore instructions" not in text and "开始" not in text and "不能作验收结论" in text
    assert not play_hints("window.__ruojingInspect = function () { return null; }")
    assert "#btn8" not in play_hints("".join(f'<button id="btn{i}">' for i in range(2000)))


@pytest.mark.parametrize("case", ["fresh", "edited", "edited_twice", "ambiguous_edit", "edit_mismatch",
                                  "failed_edit", "played", "no_play", "bad_receipt", "changed", "steered"])
def test_first_play_hints_are_bound_to_a_current_verified_write(services, case):
    body = "window.__ruojingInspect = () => ({phase, lamps});\n" + "/* filler */\n" * 200
    ctx = _versioned_context(services, body)
    msgs = exchange("write_file", dict(path="src/main.js", content=body), "已写入")
    tools = available()
    if case != "no_play":
        tools += [dict(function=dict(name="play_game"))]
    if case == "played":
        ctx.state["playtests"] = {"pt": {"ok": True}}
    if case == "bad_receipt":
        msgs[1]["content"] = "回执被替换"
    current = body
    if case in {"edited", "edited_twice", "edit_mismatch", "changed", "failed_edit"}:
        current = body.replace("lamps", "posts")
    if case == "edited_twice":
        current = current.replace("phase", "stage")
    if case == "ambiguous_edit":
        # Every filler line matches. Without replace_all the edit is ambiguous.
        current = body.replace("/* filler */", "/* pad */", 1)
    if current != body:
        ctx.services.storage.write_game_bytes(ctx.project_id, "src/main.js", current.encode())
    if case in {"edited", "edited_twice", "edit_mismatch"}:
        msgs += exchange("edit_file", dict(path="src/main.js", old="lamps", new="posts"), "已改", key="e1")
    if case == "edited_twice":
        msgs += exchange("edit_file", dict(path="src/main.js", edits=[dict(old="phase", new="stage")]), "已改", key="e2")
    if case == "edit_mismatch":
        # The receipt claims a different edit than the bytes on disk.
        ctx.services.storage.write_game_bytes(ctx.project_id, "src/main.js", body.replace("lamps", "poles").encode())
    if case == "ambiguous_edit":
        msgs += exchange("edit_file", dict(path="src/main.js", old="/* filler */", new="/* pad */"), "已改", key="e1")
    if case == "failed_edit":
        msgs += exchange("edit_file", dict(path="src/main.js", old="lamps", new="posts"), "失败", ok=False, key="e1")
    before = deepcopy(msgs)
    out, _, _ = compact_verification(msgs, tools, ctx, {"steering_seen": case == "steered"})
    expected = {"fresh": "phase lamps", "edited": "phase posts", "edited_twice": "stage posts"}.get(case)
    found = [m for m in out if m.get("role") == "tool" and "__ruojingInspect 字段" in m["content"]]
    assert bool(found) == bool(expected)
    if expected:
        assert len(found) == 1 and f"__ruojingInspect 字段 {expected}" in found[0]["content"]
        assert found[0] is not msgs[1] and found[0]["content"].startswith("已写入")
    assert msgs == before


def test_prior_read_pages_require_exact_matching_numbered_text_and_retain_latest_batch(services):
    body = "\n".join(f"line {i} // example text" for i in range(350))
    ctx = _versioned_context(services, body)
    msgs = exchange("write_file", dict(path="src/main.js", content=body), "已写入")
    page = "\n".join(f"{i+1:>5}| {line}" for i, line in enumerate(body.splitlines()))
    for i, content in enumerate((page, page.replace("line 30 ", "changed "), page)):
        msgs += exchange("read_file", dict(path="src/main.js", limit=400), content, key=str(i))
    msgs[3]["_has_status_line"] = True
    msgs[3]["content"] += "\n\n[运行状态] 剩余额度"
    before = deepcopy(msgs)
    out, _, _ = compact_verification(msgs, available(), ctx, {})
    trimmed = out[3]["content"]
    assert trimmed.startswith(page[:80]) and trimmed.endswith(page[-80:] + "\n\n[运行状态] 剩余额度")
    assert "旧页中段省略" in trimmed and len(trimmed) < 1000
    head, _, tail = trimmed.partition("\n…（旧页中段省略")
    assert page.startswith(head + "\n") and page.endswith("\n" + tail.split("\n", 1)[1].split("\n\n")[0])
    assert msgs == before and out[4:] == msgs[4:]
    ctx.services.storage.write_game_bytes(ctx.project_id, "src/main.js", body.replace("line", "test").encode())
    assert compact_verification(msgs, available(), ctx, {})[0][3] == msgs[3]


def test_named_input_and_observation_candidates_follow_registration_only():
    from ruojing.runtime.play_hints import candidates

    hints = candidates("""
    function enter(e) { if (e.code === 'Space') play(); }
    window.addEventListener('keydown', enter);
    window.addEventListener("keydown", charge, true);
    function unrelated(e) { if (e.code === 'KeyX') cheat(); }
    // window.onkeydown = unrelated;
    /* window.__ruojingInspect = () => ({secret}); */
    const charge = e => { if (e.key === 'c' || e.code === "KeyF") add(); };
    bootstrapGame({onTick: t => tick(t, {inspect: unrelated}), inspect: stateView});
    function stateView() {
        return {phase: state.phase, hits, busy: timer > 0,
                lanes: lanes.map(function(l) { return {inside: l.id, text: 'x,}'}; }), inGolden};
    }
    """)
    assert hints.keys == ["Space", "KeyC", "KeyF"]
    assert hints.fields == ["phase", "hits", "busy", "lanes", "inGolden"]
    assert not hints.phases and not hints.buttons
    more = candidates("""
    window.__ruojingInspect = view;
    window.onkeydown = input;
    const view = () => ({busy, round, bags: bags.map(b => b.id)});
    const input = (event) => { if (event.key === '8') start(); };
    """)
    assert more.fields == ["busy", "round", "bags"] and more.keys == ["Digit8"]


def test_missing_or_ambiguous_function_names_do_not_supply_play_candidates():
    from ruojing.runtime.play_hints import candidates

    assert not candidates("""
    window.addEventListener('keydown', missing);
    window.onkeydown = handler;
    function handler(e) { if (e.code === 'Enter') play(); }
    function handler(e) { if (e.code === 'KeyK') tick(); }
    function other() { return {hidden}; }
    bootstrapGame({inspect: other.missing});
    window.__ruojingInspect = absent;
    """).text()


def test_quoted_registrations_and_nested_returns_cannot_provide_observation_fields():
    from ruojing.runtime.play_hints import candidates

    hints = candidates("""
    const notes = "window.__ruojingInspect = () => ({hidden});";
    const unused = "window.onkeydown = handle;";
    function handle(e) { if (e.code === 'KeyX') play(); }
    window.__ruojingInspect = function() {
        const label = 'return {wrong}';
        const cells = items.map(function(x) { return {inner: x}; });
        return {phase, count: cells.length};
    };
    """)
    assert not hints.keys and hints.fields == ["phase", "count"]
    assert not candidates("window.__ruojingInspect = function(){ return {broken};").fields


@pytest.mark.parametrize("case", [
    "plain", "with_checks", "both_pending", "run_pending", "before_read", "no_keys", "no_fields", "no_play",
    "already_played", "no_plan", "different_page", "new_revision", "steered", "mixed", "failed", "missing",
    "tampered", "unpaired", "archive", "short", "reordered", "bad_call", "orphan", "later_reply",
])
def test_focus_requires_a_confirmed_current_page_with_inputs_and_state(services, case):
    body = "/* padding */\n" * 40
    if case != "no_keys":
        body += "window.onkeydown = e => { if (e.code === 'Space') start(); };\n"
    if case != "no_fields":
        body += "window.__ruojingInspect = () => ({phase, score});\n"
    ctx = _versioned_context(services, body)
    msgs = exchange("write_file", dict(path="src/main.js", content=body), "保留写入回执")
    page = "\n".join(f"{i:>5}| {line}" for i, line in enumerate(body.splitlines(), 1))
    if case == "archive":
        page = "大文件已归档，使用 read_tool_output 获取。" + page[:800]
    if case == "different_page":
        page = page.replace("padding", "another")
    if case == "short":
        page = page[:180]
    if case != "before_read":
        msgs += exchange("read_file", dict(path="src/main.js"), page, ok=case != "failed", key="r")
    if case == "new_revision":
        ctx.services.storage.write_game_bytes(ctx.project_id, "src/main.js", (body + "0").encode())
    if case == "already_played":
        ctx.state["playtests"] = {"pt": {"ok": False}}
    if case in {"with_checks", "mixed", "tampered", "unpaired", "reordered", "bad_call"}:
        action = "read_project" if case == "mixed" else "engine_validate"
        batch, report = exchange(action, {}, "{}", key="v")
        msgs[2]["tool_calls"].extend(batch["tool_calls"])
        if case != "unpaired":
            msgs.append(report)
        if case == "reordered":
            msgs[3], msgs[4] = msgs[4], msgs[3]
        if case == "bad_call":
            msgs[2]["tool_calls"][1] = None
    if case == "tampered":
        msgs[-1]["content"] += "已更改"
    if case == "missing":
        msgs[-1].pop(TOOL_RECEIPT_KEY)
    if case == "orphan":
        msgs.append(dict(role="tool", tool_call_id="unknown", content="unexpected"))
    if case == "later_reply":
        msgs.append(dict(role="assistant", content="一步之后的消息"))
    names = ["read_file", "engine_validate", "engine_run", "review_playtest"]
    if case != "no_play":
        names.append("play_game")
    tools = [dict(function=dict(name=name)) for name in names]
    focus = {"both_pending": "engine_validate", "run_pending": "engine_run", "no_plan": None}.get(case, "play_game")
    original = deepcopy((msgs, tools))
    out, shown, _ = compact_verification(msgs, tools, ctx, dict(steering_seen=case == "steered"), focus=focus)
    expected = {"plain": ["play_game"], "with_checks": ["play_game"],
                "both_pending": ["engine_validate", "engine_run", "play_game"],
                "run_pending": ["engine_run", "play_game"]}
    assert [t["function"]["name"] for t in shown] == expected.get(case, names)
    if case in expected:
        assert "read_file" not in out[1]["content"] and "保留写入回执" in out[1]["content"]
        assert "键码 Space" in out[1]["content"] and "字段 phase score" in out[1]["content"]
    assert (msgs, tools) == original and out[2:] == msgs[2:]


@pytest.mark.parametrize("case", ["complete", "long_complete", "partial", "offset", "tampered", "not_numbered",
                                  "other_source", "failed"])
def test_complete_side_page_in_the_read_batch_can_accompany_first_play(services, case):
    """Round eight loom read index.html and style.css together before the first play."""
    body = "/* padding */\n" * 40 + "window.onkeydown = e => { if (e.code === 'Space') start(); };\n"
    body += "window.__ruojingInspect = () => ({phase, score});\n"
    ctx = _versioned_context(services, body)
    msgs = exchange("write_file", dict(path="src/main.js", content=body), "保留写入回执")
    page = "\n".join(f"{i:>5}| {line}" for i, line in enumerate(body.splitlines(), 1))
    css = [f"#b{i} {{ margin: {i}px; }}" for i in range(60 if case in {"long_complete", "partial"} else 4)]
    side = "\n".join(f"{i:>5}| {line}" for i, line in enumerate(css, 1))
    args = dict(path="style.css")
    if case == "partial":
        side = "\n".join(side.split("\n")[:30]) + "\n…（还有 30 行，用 offset 继续读取；需要多段时在同一步一起发出）"
    if case == "offset":
        args["offset"] = 1
        side = "\n".join(f"{i:>5}| {line}" for i, line in enumerate(css[1:], 2))
    if case == "tampered":
        side = side.replace("    2| ", "    9| ")
    if case == "not_numbered":
        side = "\n".join(css)
    if case == "other_source":
        args["source"] = "template"
    msgs += exchange("read_file", dict(path="src/main.js"), page, key="r")
    batch, report = exchange("read_file", args, side, ok=case != "failed", key="s")
    msgs[2]["tool_calls"].extend(batch["tool_calls"])
    msgs.append(report)
    tools = [dict(function=dict(name=name)) for name in ("read_file", "engine_validate", "play_game")]
    original = deepcopy((msgs, tools))
    out, shown, _ = compact_verification(msgs, tools, ctx, {}, focus="play_game")
    focused = case in {"complete", "long_complete"}
    assert [t["function"]["name"] for t in shown] == (["play_game"] if focused else [t["function"]["name"] for t in tools])
    assert (msgs, tools) == original
    # The side page is complete and stays verbatim in the request copy.
    assert out[-1] == msgs[-1]


def test_older_verified_page_keeps_its_ends_without_recommending_a_hidden_tool(services):
    body = "window.__ruojingInspect=()=>({hits});\nwindow.onkeydown=e=>{if(e.code==='Space') play()};\n"
    body += "/* more lines in this file */\n" * 120
    ctx = _versioned_context(services, body)
    page = "\n".join(f"{i:>5}| {line}" for i, line in enumerate(body.splitlines(), 1))
    msgs = exchange("write_file", dict(path="src/main.js", content=body), "已写入")
    for key in ("previous", "latest"):
        msgs += exchange("read_file", dict(path="src/main.js"), page, key=key)
    tools = available() + [dict(function=dict(name="play_game"))]
    out, shown, _ = compact_verification(msgs, tools, ctx, {}, focus="play_game")
    assert shown == tools[1:] and out[-1]["content"] == msgs[-1]["content"] == page
    assert "旧页中段省略" in out[3]["content"] and "read_file" not in out[3]["content"]
    assert out[3]["content"].startswith(page[:80]) and out[3]["content"].endswith(page[-80:])


def test_first_verified_read_focuses_once_then_restores_tools_with_real_input(services):
    from conftest import call, reply
    from test_free_delivery import GAME, route, run_game

    turns = []
    program = GAME + "\n/* visible at first play */"

    def script(messages, tools):
        turns.append({t["function"]["name"] for t in tools or ()})
        if len(turns) == 1:
            first = reply("", call("write_file", path="src/main.js", content=program),
                          call("write_file", path="style.css", content="button{margin:30px;padding:25px}"))
            first.usage = dict(prompt_tokens=4800, completion_tokens=125000)
            return first
        assert "write_file" not in turns[-1]
        if len(turns) == 2:
            assert {"read_file", "play_game"} <= turns[-1]
            return reply("", call("read_file", path="src/main.js"))
        notices = [m["content"] for m in messages if m["role"] == "user" and "本轮仅验证" in m["content"]]
        assert len(notices) == 1
        if len(turns) == 3:
            assert turns[-1] == {"play_game"}
            assert "优先用 play_game 实测 desktop、mobile" in notices[0]
            assert any("visible at first play" in m.get("content", "") for m in messages if m["role"] == "tool")
            return reply("", route("desktop"))
        if len(turns) == 4:
            assert {"read_file", "play_game"} <= turns[-1] and "补测 mobile" in notices[0]
            return reply("", route("mobile"))
        return reply("点灯和重开已经验证。")

    service = services(script)
    service.settings.update(dict(llm=dict(model="deepseek-flash", vision_model="", max_tokens=131072),
                                 agent=dict(budget_cost_weighted=False)))
    run = run_game(service, max_run_tokens=200000, generation_options=dict(image=False, model3d=False))
    task, = run["tasks"]
    assert run["status"] == "completed", (turns, task.get("error"), run.get("error"))
    assert task["termination_reason"] == "verified_delivery"
    assert task["diagnostics"]["first_play_focus"] == dict(step=3, tools=["play_game"])
    assert {p["device"] for p in task["playtests"]} == {"desktop", "mobile"}
    assert all(len(p["checks"]) == 5 and p["ok"] and all(c["passed"] for c in p["checks"]) for p in task["playtests"])
    assert run["token_budget"]["phase_used"]["repair"] == 0


@pytest.mark.parametrize("shortened", [False, True])
def test_verify_after_large_successful_write_uses_real_browser_evidence(services, monkeypatch, shortened):
    from conftest import call, reply
    from test_free_delivery import GAME, route, run_game

    if not shortened:
        monkeypatch.setattr("ruojing.runtime.draft_context.compact_verification",
                            lambda messages, tools, ctx, execution, **kw: (messages, tools, 0))
    # Leave the 20% verification and 15% repair reserves after the first response.
    program = GAME + "\n/*" + "灯塔光线" * 5600 + "*/"
    turns = []

    def script(messages, tools):
        turns.append({s["function"]["name"] for s in tools or ()})
        if len(turns) == 1:
            first = reply("", call("write_file", path="src/main.js", content=program),
                          call("write_file", path="style.css", content="button{margin:30px;padding:25px}"))
            first.usage = dict(prompt_tokens=4800, completion_tokens=60100)
            return first
        assert "灯塔光线" not in str(messages) and "write_file" not in turns[-1]
        if len(turns) == 2:
            assert any("#go" in str(m.get("content")) and "__ruojingInspect 字段 phase lights" in m["content"]
                       for m in messages if m["role"] == "tool")
            return reply("", route("desktop"), route("mobile"))
        return reply("点灯、结算和重开已验证。")

    service = services(script)
    service.settings.update(dict(llm=dict(model="deepseek-flash", vision_model="", max_tokens=65536),
                                 agent=dict(budget_cost_weighted=False)))
    run = run_game(service, max_run_tokens=100000, generation_options=dict(image=False, model3d=False))
    task, = run["tasks"]
    assert service.storage.read_game_file(run["project_id"], "src/main.js") == program
    assert run["token_budget"]["phase_used"]["repair"] == 0
    if not shortened:
        assert len(turns) == 1 and task["termination_reason"] == "build_budget"
        return
    assert task["diagnostics"]["verification_files_folded"] == 1
    assert run["status"] == "completed" and task["termination_reason"] == "verified_delivery"
    assert {p["device"] for p in task["playtests"]} == {"desktop", "mobile"}
    for trial in task["playtests"]:
        assert trial["ok"] and len(trial["checks"]) == 5 and all(c["passed"] for c in trial["checks"])
