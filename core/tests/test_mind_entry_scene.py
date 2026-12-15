"""Creation-only handling of read loops, action-panel evidence, and false endings."""
from types import SimpleNamespace

import pytest

from conftest import call, reply, tool_results
from ruojing.mind_endings import passive_problem
from ruojing.mind_playthrough import Playthrough
from ruojing.mind_scene import scene_reading, scene_frames
from ruojing.runtime.opening_progress import focus_entry, observe_batch, quarter_used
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


def test_third_read_reaches_maker_once_without_changing_tools(services):
    def script(messages, tools):
        n = len(service.model.requests)
        if tools and n <= 3:
            return reply("", call("read_file", path=("index.html","src/main.js","style.css")[n-1]))
        if tools and n == 4:
            return reply("", call("write_file", path="src/main.js", content="document.title='OK'"))
        return reply("试验结束")

    service = services(script)
    project = service.storage.create_project("测读", "web", "2d")
    data = create(service, project)["tasks"][0]
    requests = service.model.requests
    assert len(requests) >= 4
    assert all("已连续三轮" not in str(r["messages"]) for r in requests[:3])
    assert "已连续三轮" in str(requests[3]["messages"])
    assert requests[2]["tools"] == requests[3]["tools"]
    assert data["diagnostics"]["opening_progress"]["reads"] == dict(step=4,read_turns=3)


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
