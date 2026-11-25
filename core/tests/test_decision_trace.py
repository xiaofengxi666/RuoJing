import asyncio
import copy
import hashlib
import json
import re

import pytest

from conftest import call, reply, role_of, tool_results
from test_plan_review import until
from ruojing.acceptance import contract_hash, normalize_contract
from ruojing.decision_trace import note_decision_id, trace_prompt
from ruojing.project_memory import memory_prompt
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, ToolFailure
from ruojing.storage import Storage
from ruojing.tools.builtin import NoteArgs, PlanArgs, ReadFileArgs, post_note, read_file, submit_plan


DECISION = "跳跃采用 2.8 米的短跳距离。"
LEVEL = "第一关断桥按 2.8 米旧跳距设置净宽，关卡师需复核落点。"
SCENE = "第一关断桥落点"
CRITERION = dict(id="bridge_jump", description="短跳能通过第一关断桥", method="playtest",
                 procedure="在断桥起点短跳，检查落点进入对岸平台")
ACCEPT = dict(goal="核对短跳和断桥规格", scope="asset", criteria=[CRITERION],
              web_coverage=dict(devices=["desktop"], areas=["progress"]))


@pytest.mark.parametrize("real_browser", [False, True], ids=["controlled", "browser"])
def test_two_team_runs_trace_old_jump_to_the_level_owner_and_recorded_scenario(services, monkeypatch, real_browser):
    from ruojing.engines.web import WebEngine
    from ruojing.tools import playtest

    async def browser(_browser, _root, output, scenario, **_kwargs):
        output.mkdir(parents=True, exist_ok=True)
        [step] = scenario.steps
        assert step.expect.criterion_id == "bridge_jump"
        return dict(name=scenario.name, device=scenario.device, ok=True, initial={}, steps=[], errors=[],
                    screenshots=[], blocked_requests=[], input_actions=["key"],
                    checks=[dict(area="progress", label=step.label, passed=True, criterion_id="bridge_jump")])

    if not real_browser:
        monkeypatch.setattr(WebEngine, "browser", lambda _: "fixture-browser")
        monkeypatch.setattr(playtest, "run_scenario", browser)
    change = "跳跃再轻快一点"
    followup = False
    decision = None
    producer_prompts = []

    def script(messages, tools):
        nonlocal decision
        role, done = role_of(messages), tool_results(messages)
        if role.startswith("制作人") and any(t["function"]["name"] == "submit_plan" for t in tools):
            producer_prompts.append(messages[0]["content"])
            tasks = [dict(id="motion", role="motion_designer", title="动作规格", instructions="制定短跳距离"),
                     dict(id="cliff", role="level_designer", title="第一关断桥", instructions="据动作规格布置断桥",
                          depends_on=["motion"]),
                     dict(id="check", role="qa", title="验收断桥", instructions="按固定清单试玩", depends_on=["cliff"])]
            if followup:
                tasks = [dict(id="cliff", role="level_designer", title="重核第一关断桥",
                              instructions="旧跳距决定了断桥净宽。复核对岸落点，重跑第一关断桥落点。",
                              decision_ids=[decision]), {**tasks[-1], "decision_ids": [decision]}]
            return reply("", call("submit_plan", summary="核对制作与试玩", tasks=tasks, acceptance=ACCEPT))
        if role.startswith("动作设计"):
            if not done:
                return reply("", call("write_file", path="motion.md", content=DECISION))
            if len(done) == 1:
                return reply("", call("post_note", kind="decision", text=DECISION, files=["motion.md"]))
            decision = re.search(r"mem_[a-f0-9]{20}", done[-1]).group()
            return reply("完成动作规格")
        if role.startswith("关卡设计"):
            if not done:
                return reply("", call("read_file", path="level.md") if followup else
                             call("write_file", path="level.md", content=LEVEL))
            if len(done) == 1:
                return reply("", call("post_note", kind="handoff", text="复核旧跳距影响的关卡落点。" if followup else LEVEL,
                                      decision_ids=[decision], files=["level.md"], criterion_ids=["bridge_jump"]))
            return reply("关卡已核对")
        if role.startswith("QA"):
            if not done:
                return reply("", call("play_game", name=SCENE, device="desktop", steps=[dict(action="key", key="Space",
                    label="短跳后检查断桥落点", expect=dict(area="progress", criterion_id="bridge_jump",
                                                     path="landing", value="far_bank"))]))
            return reply("", call("report_qa", passed=True, summary="断桥落点断言通过"))
        return reply("制作总结")

    svc = services(script)
    project = svc.storage.create_project("决定跨轮追踪", "web", "2d")
    pid = project["id"]
    if real_browser:
        if not svc.engine_for(project).browser():
            pytest.skip("需要已安装的 Chromium/Edge/Chrome")
        svc.storage.write_game_file(pid, "index.html", """<!doctype html><meta charset="utf-8">
<h1>第一关断桥</h1><p id="position">起点</p><script>
let landing = "start";
addEventListener("keydown", event => {
  if (event.code === "Space") {
    landing = "far_bank";
    document.querySelector("#position").textContent = "到达对岸";
  }
});
window.__ruojingInspect = () => ({landing});
</script>""")

    async def start(text):
        team = Team(svc)
        run = team.start(pid, text, quality="low", mode="team", review_plan=followup,
                         expert_roles=["motion_designer", "level_designer", "qa"], game_wiki_enabled=False)
        if followup:
            await until(lambda: run["status"] == "awaiting_approval")
            proposed = team.proposal_view(run)["tasks"][0]
            assert not run["tasks"] and proposed["decision_ids"] == [decision] and "断桥净宽" in proposed["instructions"]
            # The team has already seen v1. Editing the project memory must not relabel its adoption as v2.
            svc.storage.memory.update(pid, decision, text="跳距调整为 3.2 米", expected_revision=1)
            team.decide_plan(run["id"], "approve")
        await team.active[run["id"]]
        assert run["status"] == "completed", (run["error"], [(t["id"], t.get("error")) for t in run["tasks"]])
        return svc.storage.find_run(run["id"])

    first = asyncio.run(start("建立短跳与断桥规格并试玩"))
    source, adopted = svc.storage.memory.list(pid)[0]["decision_links"]
    assert (source["task_id"], source["role"], source["files"][0]["path"]) == ("motion", "motion_designer", "motion.md")
    assert (adopted["relation"], adopted["run_id"], adopted["role"], adopted["title"]) == (
        "adopted", first["id"], "level_designer", "第一关断桥")
    assert adopted["files"] == [dict(path="level.md", revision=hashlib.sha256(LEVEL.encode()).hexdigest())]
    [criterion] = adopted["criteria"]
    [scene] = criterion["scenarios"]
    assert (criterion["id"], scene["name"], scene["device"]) == ("bridge_jump", SCENE, "desktop")
    attempt = next(t for t in first["tasks"] if t["role"] == "qa")["playtests"][0]
    assert scene["id"] == attempt["id"] and scene["report_url"] == attempt["report_url"]
    report = svc.storage.project_dir(pid) / attempt["directory"] / "report.json"
    captured = json.loads(report.read_text("utf-8"))
    assert captured["scenario"]["name"] == SCENE
    if real_browser:
        assert captured["initial"]["state"]["landing"] == "start"
        assert captured["steps"][0]["observation"]["state"]["landing"] == "far_bank"
        assert captured["checks"][0]["passed"] and captured["input_actions"] == ["key"]
    followup = True
    second = asyncio.run(start(change))
    [memory] = second["context"]["project_memories"]
    assert memory["id"] == decision and memory["matches_request"] and memory["link_count"] == 2
    assert second["tasks"][0]["decision_ids"] == [decision]
    assert any(event["type"] == "decisions.recalled" for event in second["events"])
    assert all(s in producer_prompts[-1] for s in (decision, first["id"], "level.md", "level_designer",
                                                   "bridge_jump", SCENE, "desktop"))
    [stored] = svc.storage.memory.collect(second)
    assert [r["run_id"] for r in stored["decision_links"]] == [first["id"], first["id"], second["id"]]
    latest = stored["decision_links"][-1]
    assert stored["revision"] == 2 and (latest["decision_revision"], latest["decision_text"]) == (1, DECISION)
    assert "当时约定 " + DECISION in memory_prompt(svc.storage.memory.retrieve(pid, "断桥"))
    assert first["notes"][0]["decision_id"] == decision
    assert svc.storage.find_run(second["id"])["context"]["project_memories"] == [memory]


def test_only_known_decisions_current_files_and_contract_items_can_be_cited(services):
    svc = services(lambda *_: reply())
    pid = svc.storage.create_project("决定引用校验", "web", "2d")["id"]
    ctx = ToolContext(svc, pid, run_id="run_links", role="level_designer", task_id="level")
    ctx.state.update(team_notes=[], acceptance=normalize_contract(ACCEPT, "web"))
    svc.storage.write_game_file(pid, "level.md", LEVEL)

    def note(kind, **kwargs):
        return asyncio.run(post_note(ctx, NoteArgs(kind=kind, text=DECISION, **kwargs)))

    note("decision")
    identity = ctx.state["team_notes"][0]["decision_id"]
    with pytest.raises(ToolFailure, match="决定编号"):
        note("handoff", decision_ids=["unseen"])
    with pytest.raises(ToolFailure, match="验收清单"):
        note("handoff", decision_ids=[identity], criterion_ids=["other"])
    with pytest.raises(ToolFailure, match="read_file"):
        note("handoff", decision_ids=[identity], files=["level.md"])
    asyncio.run(read_file(ctx, ReadFileArgs(path="level.md")))
    args = dict(decision_ids=[identity], files=["level.md"], criterion_ids=["bridge_jump"])
    note("handoff", **args)
    note("handoff", **args)
    assert len(ctx.state["team_notes"]) == 2
    svc.storage.write_game_file(pid, "level.md", "不同版本")
    with pytest.raises(ToolFailure, match="当前版本"):
        note("handoff", **args)
    assert len(ctx.state["team_notes"]) == 2
    with pytest.raises(ToolFailure, match="决定编号"):
        asyncio.run(submit_plan(ctx, PlanArgs(summary="关卡调整", tasks=[dict(id="level", role="level_designer",
            title="关卡", instructions="核对", decision_ids=["another_project"])])))


def test_old_criteria_and_unrelated_scenarios_do_not_become_retest_evidence(services):
    svc = services(lambda *_: reply())
    pid = svc.storage.create_project("验收项版本", "web", "2d")["id"]
    ctx = ToolContext(svc, pid, run_id="run_trace", role="motion_designer", task_id="source")
    contract = {**ACCEPT, "criteria": [CRITERION, dict(CRITERION, id="landing_view", method="visual_review")]}
    ctx.state.update(team_notes=[], acceptance=normalize_contract(contract, "web"))
    asyncio.run(post_note(ctx, NoteArgs(kind="decision", text=DECISION, criterion_ids=["bridge_jump", "landing_view"])))
    key = contract_hash(ctx.state["acceptance"])
    good = dict(id="pt_" + "a" * 32, run_id=ctx.run_id, scenario=dict(name=SCENE), revision="r", device="desktop",
                contract_hash=key, checks=[dict(criterion_id="bridge_jump", passed=False)],
                report_url=f"/files/{pid}/runtime/playtests/pt_{'b' * 32}/report.json")
    visual = dict(contract_hash=key, revision="r", assessments=[dict(criterion_id="landing_view", status="passed")])
    cases = [good, dict(good, id="other-contract", contract_hash="old"), dict(good, id="other-run", run_id="previous"),
             dict(good, id="other-check", checks=[dict(criterion_id="unrelated", passed=True)]),
             dict(good, id="no-result", checks=[dict(criterion_id="bridge_jump")]),
             dict(good, id="other-method", checks=[], visual_review=dict(visual, assessments=[dict(criterion_id="bridge_jump", status="passed")])),
             dict(good, id="old-review", checks=[], visual_review=dict(visual, contract_hash="old")),
             dict(good, id="wrong-revision", checks=[], visual_review=dict(visual, revision="older")),
             dict(good, id="unverified", checks=[], visual_review=dict(visual, assessments=[dict(criterion_id="landing_view", status="unverified")])),
             dict(good, id="controlled", scenario=dict(name=SCENE, visual_setup={"state": "preview"}), visual_review=visual)]
    run = dict(id=ctx.run_id, project_id=pid, status="completed", notes=ctx.state["team_notes"],
               tasks=[dict(id="source", role=ctx.role, title="确定跳距", playtests=cases, experience=dict(evidence=[good]))])
    [first] = svc.storage.memory.collect(run)
    gameplay, appearance = first["decision_links"][0]["criteria"]
    assert [s["id"] for s in gameplay["scenarios"]] == [good["id"]]
    assert "report_url" not in gameplay["scenarios"][0]
    assert [s["id"] for s in appearance["scenarios"]] == ["controlled"]
    frozen = svc.storage.memory.retrieve(pid, "断桥")
    svc.storage.memory.update(pid, first["id"], text="跳距修订为 3.2 米", expected_revision=1)
    [edited] = svc.storage.memory.collect(run)
    assert edited["revision"] == 2 and edited["decision_links"] == first["decision_links"]
    assert "2.8 米" in memory_prompt(frozen) and frozen[0]["revision"] == 1
    assert "决定来源 v1" in memory_prompt(svc.storage.memory.retrieve(pid, "断桥"))
    svc.storage.memory.toggle(pid, first["id"], False)
    assert svc.storage.memory.retrieve(pid, "短跳断桥") == []
    other = svc.storage.create_project("独立工程", "web", "2d")["id"]
    assert svc.storage.memory.retrieve(other, "短跳断桥") == []


def test_dream_keeps_original_adoptions_separate_on_undo_and_freezes_prior_snapshots(tmp_path):
    store = Storage(tmp_path)
    pid = store.create_project("整理决定", "web", "2d")["id"]
    memory = store.memory
    for number in (1, 2):
        run_id, level = f"run_{number}", f"level_{number}"
        origin = dict(kind="decision", task_id="motion", role="motion_designer", text=DECISION)
        ref = dict(id=note_decision_id(run_id, origin), revision=1)
        use = dict(kind="handoff", task_id=level, role="level_designer", text=f"{level} 采用旧跳距", decisions=[ref],
                   contract_hash="contract", criteria=[CRITERION])
        memory.collect(dict(id=run_id, project_id=pid, status="completed", tasks=[], notes=[origin, use]))
    before = memory.retrieve(pid, "跳距")
    assert {entry["run_id"] for entry in before} == {"run_1", "run_2"}
    batch = memory.dream(pid)
    [change] = batch["changes"]
    original, keeper = change["memory_id"], change["merged_into"]
    [merged] = memory.retrieve(pid, "跳距")
    by_id = {m["id"]: m for m in memory.list(pid, include_merged_links=True)}
    assert merged["id"] == keeper and merged["decision_links"] == by_id[keeper]["decision_links"]
    assert [link for link in merged["decision_links"] if link.get("merged_from") == original] == [
        dict(link, merged_from=original) for link in by_id[original]["decision_links"]]
    assert merged["link_count"] == 4 and original in memory_prompt([merged])
    # A second merge can place the survivor under a new, manually pinned decision.
    manual = memory.add(pid, DECISION)
    pinned = memory.dream(pid)
    [latest] = memory.retrieve(pid, "跳距")
    assert latest["id"] == manual["id"]
    assert {link["merged_from"] for link in latest["decision_links"]} == {original, keeper}
    assert len(latest["decision_links"]) == 4 and all(link["decision_revision"] == 1 for link in latest["decision_links"])
    memory.undo_dream(pid, pinned["id"])
    memory.undo_dream(pid, batch["id"])
    restored = {m["id"]: m for m in memory.retrieve(pid, "跳距")}
    assert all(m["decision_links"] == restored[m["id"]]["decision_links"] for m in before)
    assert all(m["revision"] == 1 for m in before) and restored[original]["revision"] > 1
    assert not restored[manual["id"]].get("decision_links") and merged["link_count"] == 4
    assert "merged_from" not in memory.path(pid).read_text("utf-8")


def test_long_evidence_keeps_each_task_and_criterion_in_the_producer_prompt():
    link = dict(relation="adopted", role="level_designer", title="核对旧跳距", reason=LEVEL * 20,
                run_id="run_motion", task_id="bridge", decision_revision=2, files=[],
                criteria=[dict(CRITERION, scenarios=[dict(id=f"pt_{i}", name=SCENE * 8, device="desktop")
                                                       for i in range(12)])])
    second = copy.deepcopy(link)
    second.update(task_id="canyon", title="峡谷关卡")
    second["criteria"][0]["id"] = "canyon_jump"
    prompt = trace_prompt({"decision_links": [link, second]}, budget=500)
    assert all(text in prompt for text in ("run_motion/bridge", "run_motion/canyon", "bridge_jump", "canyon_jump"))
    assert len(prompt) <= 500
