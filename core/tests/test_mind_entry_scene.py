"""Creation-only handling of read loops, action-panel evidence, and false endings."""
import json
from types import SimpleNamespace

import pytest

from conftest import call, reply, tool_results
from ruojing.mind_endings import passive_problem
from ruojing.mind_playthrough import Playthrough
from ruojing.mind_scene import scene_reading, scene_frames
from ruojing.runtime.opening_progress import focus_entry, observe_batch, quarter_used
from ruojing.runtime.starter_context import _opening_view
from ruojing.runtime.tools import ToolOutput
from ruojing.runtime.web_creation import SCAFFOLD
from test_mind_delivery import create, example


@pytest.mark.parametrize("raw,used,reached", [(0, 24, False), (0, 25, True), (100, 1, True), (99, 24, False)])
def test_fraction_uses_consistent_units(raw, used, reached):
    assert quarter_used(dict(limit=100, used=used, raw_limit=400, raw_used=raw)) == reached
    assert not quarter_used(dict(limit=0, used=400))


@pytest.mark.parametrize("case", ["budget", "normal", "conflict", "changed", "steering", "write", "done", "permission"])
def test_entry_limits_only_reading_on_known_unmodified_starter(case):
    names = ["write_file", "read_file", "edit_file", "play_game", "discover_tools"]
    if case == "permission":
        names.remove("write_file")
    specs = [{"function": {"name": name}} for name in names]
    ctx = SimpleNamespace(state={}, project_id="p", budget_phase="build", verification_revision=None,
                          services=SimpleNamespace(storage=SimpleNamespace(game_revision=lambda _: "new" if case=="changed" else "v")),
                          token_budget=SimpleNamespace(snapshot=lambda:dict(limit=100,used=25 if case!="normal" else 10)),
                          emit=lambda *_:None)
    state = dict(step=4, opening_watch="v", failures=[], steering_seen=case=="steering", mind_draft_done=case=="done")
    agent = SimpleNamespace(ctx=ctx, execution=state, result=SimpleNamespace(diagnostics={}), _history=[],
                            _has_steering=lambda **_:False)
    for names_in_batch in (["read_file", "read_project"], ["discover_tools"], ["lookup_api"]):
        observe_batch(agent, [SimpleNamespace(name=n) for n in names_in_batch])
    assert state.get("opening_reads", 0) == (0 if case == "steering" else 3)
    if case == "conflict":
        state["failures"] = ["stale"]
        observe_batch(agent, [SimpleNamespace(name="edit_file")])
    if case == "write":
        ctx.state["file_changes"] = [dict(path="index.html", size=32)]
    actual = focus_entry(agent,specs)
    if case == "budget":
        assert {s["function"]["name"] for s in actual} == {"write_file", "edit_file", "play_game"}
    else:
        assert actual == specs
    focus_entry(agent,specs)
    assert len(agent._history) == int(case in {"budget", "normal"})


@pytest.mark.parametrize("mind", [False, True])
@pytest.mark.parametrize("prompt", [
    "从零做一个种树游戏。",
    "做种树游戏，提供只读的 window.__ruojingInspect() 返回当前局面。",
], ids=["create", "readonly-observer"])
def test_verified_opening_keeps_reads_then_focuses_one_turn_and_restores_tools(services, mind, prompt):
    specs = []

    def script(messages, tools):
        n = len(service.model.requests)
        specs.append({s["function"]["name"]: s["function"] for s in tools})
        if tools and n == 1:
            return reply("", call("read_file", path="src/main.js"), call("read_file", path="style.css"))
        if tools and n == 2:
            return reply("", call("read_project"))
        if tools and n == 3:
            return reply("", call("write_file", path="src/main.js", content="document.title='OK'"))
        return reply("试验结束")

    service = services(script)
    project = service.storage.create_project("测读", "web", "2d")
    data = create(service, project, mind=mind, prompt=prompt)["tasks"][0]
    requests = service.model.requests
    assert len(requests) >= 4
    first = tool_results(requests[0]["messages"])
    overview = json.loads(first[0])
    assert len(first) == 4 and 'id="game"' in first[1] and "#10131a" in first[2]
    assert "src/main.js" in first[3] and "bindMovementKeyboard" not in first[3]
    assert set(overview["files"]) == {"src/main.js", "index.html", "style.css"}
    assert "creation_state" not in overview
    if mind:
        assert overview["game_mind"]["check"]
    else:
        assert overview["acceptance"]["goal"] == prompt
        assert overview["acceptance"]["criteria"] and overview["production"]["gates"]
    assert "开始工作前先调用" not in specs[0]["read_project"]["description"]
    assert specs[0]["read_file"]["parameters"]["properties"]["source"]["enum"] == ["game", "quality"]
    assert "template" in specs[3]["read_file"]["parameters"]["properties"]["source"]["enum"]
    assert first == tool_results(requests[1]["messages"])[:4]
    assert requests[0]["tools"][0] == "write_file"
    assert "bindMovementKeyboard" in tool_results(requests[1]["messages"])[4]
    assert "creation_state" in json.loads(tool_results(requests[2]["messages"])[-1])
    assert {"read_file", "read_project", "discover_tools", "ask_user", "play_game"} <= specs[0].keys()
    assert specs[0].keys() <= specs[1].keys()
    assert set(specs[2]) == {"write_file", "edit_file", "play_game", "ask_user"}
    assert specs[0].keys() <= specs[3].keys()
    assert service.storage.read_game_file(project["id"], "src/main.js") == "document.title='OK'"
    assert data["diagnostics"]["opening_progress"]["reads"] == dict(step=3, read_turns=2)
    if not mind:
        steps = [s["play_game"]["parameters"]["properties"]["steps"]["items"]["properties"] for s in specs[:4]]
        assert "expect" not in steps[0] and all("expect" in row for row in steps[1:])


@pytest.mark.parametrize("args", [dict(path=".", source="template"), dict(path="src/main.js", offset=-1)])
@pytest.mark.parametrize("mind", [True, False])
def test_invalid_lookup_does_not_disable_opening_watch(services, mind, args):
    def script(messages, tools):
        n = len(service.model.requests)
        if n == 1:
            return reply("", call("read_project"), call("read_file", **args))
        if n == 2:
            assert "错误" in tool_results(messages)[-1]
            return reply("", call("read_file", path="src/main.js"))
        if n == 3:
            return reply("", call("write_file", path="src/main.js", content="document.title='ready'"))
        return reply("结束")

    service = services(script)
    project = service.storage.create_project("风闸", "web", "2d")
    task = create(service, project, mind=mind, prompt="从零做一个邮机放行游戏。")["tasks"][0]
    assert task["diagnostics"]["opening_progress"]["reads"] == dict(step=3, read_turns=2)
    assert "read_file" not in service.model.requests[2]["tools"]
    assert service.storage.read_game_file(project["id"], "src/main.js") == "document.title='ready'"
    assert any(row["tool"] == "read_file" for row in task["tool_errors"])


@pytest.mark.parametrize("case", ["missing_code", "bad_receipt", "wrong_call", "missing_file", "write", "steer", "changed"])
def test_failed_lookup_recovery_requires_an_intact_read_only_batch(case):
    from ruojing.runtime.tool_receipts import TOOL_RECEIPT_KEY

    calls = [call("write_file" if case == "write" else "read_project"), call("read_file", path=".")]
    state = dict(opening_watch="v", light_opening=True, successes=1, failures=["lookup"], steering_seen=case == "steer")
    history = []
    for item, status in zip(calls, ("success", "error")):
        receipt = dict(tool_call_id=item.id, tool_name=item.name, status=status)
        history.append({"role": "tool", "tool_call_id": item.id, TOOL_RECEIPT_KEY: receipt})
    if case != "missing_code":
        receipt["error_code"] = "FILE_NOT_FOUND" if case == "missing_file" else "INVALID_ARGUMENTS"
    if case == "bad_receipt":
        history[-1][TOOL_RECEIPT_KEY] = "incomplete"
    if case == "wrong_call":
        history[-1]["tool_call_id"] = calls[0].id
    ctx = SimpleNamespace(state=dict(file_changes=[{"path": "style.css"}] if case == "changed" else []))
    observe_batch(SimpleNamespace(ctx=ctx, execution=state, _history=history), calls)
    assert "opening_watch" not in state


def test_unavailable_quality_reference_is_a_recoverable_lookup(services):
    import asyncio
    from ruojing.runtime.tool_receipts import TOOL_RECEIPT_KEY, make_tool_receipt
    from ruojing.runtime.tools import ToolContext, registry

    svc = services(lambda *_: pytest.fail("unexpected provider call"))
    project = svc.storage.create_project("无参考", "web", "2d")
    ctx = ToolContext(svc, project["id"], role="agent")
    item = call("read_file", path=".", source="quality")
    ok, result = asyncio.run(registry.call(ctx, item.name, item.arguments, [item.name]))
    assert not ok and result.error_code == "REFERENCE_UNAVAILABLE"
    receipt = make_tool_receipt(call_id=item.id, tool_name=item.name, arguments=item.arguments, ok=ok,
                                output_text=result.text, error_code=result.error_code)
    history = [{"role": "tool", "tool_call_id": item.id, TOOL_RECEIPT_KEY: receipt}]
    state = dict(opening_watch="v", light_opening=True, successes=0, failures=[result.text])
    observe_batch(SimpleNamespace(ctx=ctx, execution=state, _history=history), [item])
    assert state["opening_watch"] == "v" and state["opening_reads"] == 1


def test_reference_sources_follow_available_material_on_preload():
    from ruojing.runtime.tools import registry
    from ruojing.runtime.web_creation import preloaded_tools

    for template, quality in [(True, False), (False, True), (True, True), (False, False)]:
        ctx = SimpleNamespace(project=dict(template_source=dict(reference_archive=template)),
                              state=dict(production=dict(reference=quality)))
        tools = preloaded_tools(registry.specs(["read_file"]), ctx, first=True)
        fields = tools[0]["function"]["parameters"]["properties"]
        assert ("source" in fields) == (template or quality)
        assert fields.get("source", {}).get("enum", ["game"]) == (
            ["game"] + ["template"] * template + ["quality"] * quality)
    assert "quality" in registry.specs(["read_file"])[0]["function"]["parameters"]["properties"]["source"]["enum"]


@pytest.mark.parametrize("case", ["stale", "discovery", "error", "requested", "changed"])
def test_opening_only_focuses_clean_reads_without_pending_work(services, case):
    def script(messages, tools):
        n = len(service.model.requests)
        if tools and n == 1:
            return reply("", call("read_file", path="missing.js" if case == "error" else "index.html"))
        if tools and n == 2:
            if case == "stale":
                service.storage.write_game_bytes(project["id"], "src/main.js", b"// external edit")
            if case == "discovery":
                return reply("", call("discover_tools", query="lookup_api"))
            if case == "changed":
                return reply("", call("write_file", path="style.css", content="canvas{display:block}"))
            return reply("", call("read_file", path="style.css"))
        if tools and n == 3 and case == "discovery":
            return reply("", call("lookup_api", query="web"))
        return reply("结束")

    service = services(script)
    project = service.storage.create_project("查阅", "web", "2d")
    prompt = "请先阅读运行库源码，再做一个跳跃游戏，提供只读的观测函数。" if case == "requested" else "做一个跳跃游戏。"
    task = create(service, project, mind=False, prompt=prompt)["tasks"][0]
    first, _, third = service.model.requests[:3]
    assert {"read_file", "discover_tools"} <= set(third["tools"])
    if case == "discovery":
        assert "lookup_api" in third["tools"]
        assert task["diagnostics"]["opening_progress"]["reads"] == dict(step=4, read_turns=3)
    else:
        assert "reads" not in task["diagnostics"].get("opening_progress", {})
    if case == "requested":
        assert "bindMovementKeyboard" in str(tool_results(first["messages"]))
    if case == "stale":
        assert third["tools"][0] == "read_project"


def test_opening_preserves_project_material_and_unrecognized_overviews():
    policy = dict(free_creation=True)
    creation = dict(actions=[], model_imports=[], scene_sources=[], recovery=[],
                    model_delivery=dict(status="not_configured", configured=False, models=[]))
    project = dict(files=[*SCAFFOLD, "vendor/ruojing-bootstrap.js"], file_count=4, assets=[], creation_state=creation,
                   project=dict(description="请保留  两个空格"), acceptance=dict(goal="自定任务"))

    def output(**changes):
        return ToolOutput(json.dumps({**project, **changes}))

    result = json.loads(_opening_view(policy, output())["read_project"])
    assert result["project"] == project["project"] and result["acceptance"] == project["acceptance"]
    for overview in (ToolOutput("输出不全"), ToolOutput("null"), output(file_count=None),
                     output(design_doc="用户方案"), output(assets=[{"name": "boat.png"}]),
                     output(files=[*project["files"], "user.js"], file_count=5), output(creation_state=dict(creation, model_delivery=None)),
                     output(creation_state=dict(creation, actions=[{"available": False, "reason": "needs setup"}])),
                     output(creation_state=dict(creation, recovery=[{"target": "user.png"}])),
                     output(creation_state=dict(creation, metadata="custom"))):
        assert not _opening_view(policy, overview)
    for extra in (dict(component_plan={"revision": "custom"}), dict(game_mind_draft=True),
                  dict(free_creation=False)):
        assert not _opening_view(dict(policy, **extra), output())


def test_read_focus_is_repeatable_on_resume_but_expires_after_one_step():
    names = ["write_file", "read_file", "edit_file", "play_game", "discover_tools"]
    specs = [{"function": {"name": name, "description": "自定义说明"}} for name in names]
    ctx = SimpleNamespace(state={}, project_id="p", budget_phase="build", verification_revision=None,
                          services=SimpleNamespace(storage=SimpleNamespace(game_revision=lambda _: "v")),
                          token_budget=None, emit=lambda *_: None)
    state = dict(step=3, opening_watch="v", light_opening=True, opening_reads=2, failures=[])
    agent = SimpleNamespace(ctx=ctx, execution=state, result=SimpleNamespace(diagnostics={}), _history=[],
                            _has_steering=lambda **_: False)
    for _ in range(2):
        current = focus_entry(agent, specs)
        assert [s["function"]["name"] for s in current] == ["write_file", "edit_file", "play_game"]
        assert all(s["function"]["description"] == "自定义说明" for s in current)
        agent.execution = json.loads(json.dumps(agent.execution))
    agent.execution["step"] += 1
    assert focus_entry(agent, specs) == specs
    assert len(agent._history) == 1
    agent.execution["successes"] = 1
    observe_batch(agent, [call("read_file", path="style.css"), call("read_file", path="index.html")])
    assert "opening_watch" not in agent.execution


def test_read_focus_does_not_override_an_edit_arriving_during_the_write(services):
    def script(messages, tools):
        n = len(service.model.requests)
        if tools and n <= 2:
            return reply("", call("read_file", path=("index.html", "style.css")[n-1]))
        if tools and n == 3:
            service.storage.write_game_bytes(project["id"], "src/main.js", b"// user change")
            return reply("", call("write_file", path="src/main.js", content="// stale write"))
        if tools and n == 4:
            return reply("", call("read_file", path="src/main.js"))
        return reply("保留外部改动")

    service = services(script)
    project = service.storage.create_project("并发", "web", "2d")
    create(service, project, mind=False)
    third, fourth, fifth = service.model.requests[2:5]
    assert "read_file" not in third["tools"]
    assert {"read_file", "discover_tools"} <= set(fourth["tools"])
    assert "版本冲突" in tool_results(fourth["messages"])[-1]
    assert "// user change" in tool_results(fifth["messages"])[-1]
    assert service.storage.read_game_file(project["id"], "src/main.js") == "// user change"


@pytest.mark.parametrize("missing_template", [False, True])
def test_read_focus_can_reach_verified_delivery_on_desktop_and_mobile(services, missing_template):
    from test_free_delivery import GAME, route, run_game

    def script(messages, tools):
        n = len(service.model.requests)
        if n == 1:
            if missing_template:
                return reply("", call("read_project"), call("read_file", path=".", source="template"))
            return reply("", call("discover_tools", query="list_files"))
        if n == 2:
            if missing_template:
                return reply("", call("read_file", path="src/main.js"))
            return reply("", call("list_files"))
        if n == 3:
            return reply("", call("write_file", path="src/main.js", content=GAME),
                         call("write_file", path="style.css", content="button{margin:30px;padding:25px}"))
        if n == 4:
            return reply("", route("desktop"), route("mobile"))
        return reply("已实测点灯和重开。")

    service = services(script)
    service.settings.update(dict(llm=dict(model="deepseek-flash", vision_model="")))
    run = run_game(service, generation_options={"image": False, "model3d": False})
    task = run["tasks"][0]
    assert task["diagnostics"]["opening_progress"]["reads"] == dict(step=3, read_turns=2)
    if missing_template:
        assert any(row["tool"] == "read_file" for row in task["tool_errors"])
        assert "read_file" not in service.model.requests[2]["tools"]
    else:
        assert ["list_files" in r["tools"] for r in service.model.requests[:4]] == [False, True, False, True]
    assert run["status"] == "completed" and task["termination_reason"] == "verified_delivery"
    assert {p["device"] for p in task["playtests"]} == {"desktop", "mobile"}
    for trial in task["playtests"]:
        assert trial["ok"] and len(trial["checks"]) == 5 and all(c["passed"] for c in trial["checks"])
        assert {c["area"] for c in trial["checks"]} == {"start", "controls", "progress", "ending", "restart"}


def test_preview_evidence_and_specific_advice_reach_next_real_agent_turn(services):
    def script(messages, tools):
        if tools and len(service.model.requests) == 1:
            return reply("",call("write_file",path="index.html",content="""
                <!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
                <button id="s" onclick="this.hidden=true;box.hidden=false">开始</button>
                <section hidden id="box" style="position:fixed;bottom:20px;left:10px;background:white">
                <p id="pair">当前 7，稍后 12</p><div>
                <button id="act" onclick="pair.innerHTML='当前 12，稍后 6'">采取行动</button>
                <button>留到以后</button></div></section>"""))
        if tools and len(service.model.requests) == 2:
            return reply("",call("play_game", name="手机",device="mobile",
                steps=[dict(label="开场",action="touch",selector="#s"),
                       dict(label="选择",action="touch",selector="#act")]))
        return reply("交稿")
    service = services(script)
    service.settings.update({"agent": {"web_game_mind_draft":True}})
    project = service.storage.create_project("换班", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    task = create(service,project)["tasks"][0]
    req = service.model.requests[2]
    assert "先看刚才这版" in str(req["messages"])
    assert "scene_reading" in str(tool_results(req["messages"]))
    assert task["diagnostics"]["mind_draft"]["scene_prompt_step"] == 3
    assert not task.get("playtests")


@pytest.mark.parametrize("case", ["ok", "blocked", "wrong", "same", "wait", "hidden", "error", "stale", "partial"])
def test_adjacent_real_action_pair_is_required(case):
    def row(x,y):
        return dict(runtime=dict(choice_strip=dict(values=[x,y], top_percent=76,controls=2)))
    r = dict(ok=True, steps=[row(2,5),row(5,3)], scenario=dict(steps=[dict(action="touch"),dict(action="touch")]))
    if case=="blocked":
        r["blocked_inputs"] = [{}]
    if case=="wrong":
        r["steps"][1] = row(8,3)
    if case=="same":
        r["steps"][1] = row(2,5)
    if case=="wait":
        r["scenario"]["steps"][1]["action"] = "wait"
    if case=="hidden":
        r["steps"][1] = {}
    if case=="error":
        r["ok"] = False
    if case=="stale":
        r["steps"][0]["runtime"]["choice_strip"]["top_percent"] = 11
    value = scene_reading(r)
    if case not in {"ok","partial"}:
        assert not value
        return
    r.update(scene_reading=value)
    assert value["values"] == [[2,5],[5,3]]
    frames = [dict(file="a",step_index=0),dict(file="b",step_index=1)]
    assert bool(scene_frames(r,frames[:1] if case=="partial" else frames)) == (case == "ok")


@pytest.mark.parametrize("phase", ["won","WIN","胜利", "Victory", "success"])
def test_zero_reward_cannot_claim_a_win(phase):
    with pytest.raises(ValueError,match="idle_phase"):
        Playthrough.model_validate(dict(example(),idle_ms=3200,idle_phase=phase))
    assert passive_problem(dict(phase=phase))
    assert passive_problem(dict(phase="ended",result=phase))
    assert not passive_problem(dict(phase="done",won=False))
