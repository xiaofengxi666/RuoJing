"""Test the real scheduler, integration, evidence and publication boundaries with deterministic makers."""
import asyncio
import json
from pathlib import Path

import pytest

from ruojing import run_staging, web_navigation
from ruojing.acceptance import contract_hash
from ruojing.delivery import current_delivery
from ruojing.game_tuning import read_tuning
from ruojing.playtesting import Expectation, PlayScenario, PlayStep
from ruojing.runtime.team import Team
from ruojing.runtime.tuning_integration import check_contract
from ruojing.storage import FileConflictError
from ruojing.tuning_impact import TuningImpactRequest, tuning_impact
from ruojing.world.evidence import world_reports
from test_plan_review import until
from test_tuning_impact import STUDIO, change


def game(services):
    svc = services(lambda *_: pytest.fail("unexpected model request"))
    if not web_navigation._runtime(svc.settings) or not svc.engines["web"].node():
        pytest.skip("requires Node.js and TypeScript")
    store = svc.storage
    pid = store.create_project("弧光", "web", "2d", creation_stage="prototype")["id"]
    for path in STUDIO.iterdir():
        store.write_game_bytes(pid, path.name, path.read_bytes())
    store.write_game_bytes(pid, "sky.png", b"a" * 70000)
    version = store.history.capture(pid, kind="example", label="原型")
    store.baselines.install_template(pid, version, [PlayScenario(name="初次跳跃", seed=0, steps=[
        PlayStep(action="key", key="Space", duration_ms=300, label="空格蓄力",
                 expect=Expectation(area="ending", path="phase", value="lost"))])])
    return svc, pid


async def exercise(svc, pid, *, target=400, fault="", fixes=1):
    store = svc.storage
    team = Team(svc)
    before = change(store, pid, value=target)
    impact = await tuning_impact(svc, pid, TuningImpactRequest(**before))
    events = []
    plan = dict(summary="仅改跳跃", tasks=[
        dict(id="value", role="web_engineer", title="改配表", instructions="仅改初速度", owned_files=["tuning.json"]),
        dict(id="code", role="web_engineer", title="核对判定", instructions="检查脚本", owned_files=["index.html"])],
        acceptance=dict(scope="increment", goal="跳跃初速度按计划更新", criteria=[
            dict(id="check", description="检查工程语法", method="engine_validate", procedure="执行 Web 校验")]))
    async def fixed_plan(*args, **kwargs):
        return plan

    async def worker(run, task):
        root = store.game_dir(pid)
        assert root != store.published_game_dir(pid)
        events.append(task["id"])
        task.update(status="completed", result="完成")
        if task["id"] == "value" or task.get("budget_phase") == "repair":
            doc, _, _ = read_tuning(store, pid)
            data = doc.with_values({"jump_speed": target}).model_dump()
            if task["id"] == "value":
                if fault == "wrong":
                    data["parameters"][0]["value"] = 600
                if fault == "unit":
                    data["parameters"][0]["unit"] = "m/s"
                if fault == "step":
                    data["parameters"][0]["value"] = 403
                if fault == "other":
                    data["parameters"][1]["value"] = 710
                if fault == "extra":
                    (root / "sky.png").write_bytes(b"b" * 70000)
                if fault == "external":
                    (store.published_game_dir(pid) / "index.html").write_text("external", encoding="utf-8")
                if fault == "node":
                    svc.engines["web"].node = lambda: None
            store.write_game_file(pid, "tuning.json", json.dumps(data))
        elif task["id"] == "code":
            await asyncio.sleep(0.02)
            page = (root / "index.html").read_text("utf-8")
            if fault == "syntax":
                page += "<script>let = ;</script>"
            if fault == "resource":
                page += '<img src="missing.png">'
            if fault == "event":
                page = page.replace("result: phase", "status: phase")
            if fault in {"syntax", "resource", "event"}:
                store.write_game_file(pid, "index.html", page)
        elif task["role"] in {"playtester", "qa"}:
            assert run["tuning_checks"][-1]["status"] == "passed"
            revision = store.game_revision(pid)
            verdict = dict(passed=True, summary="检查通过", revision=revision, contract_hash=contract_hash(run["acceptance"]),
                           checks={name: dict(ok=True, revision=revision) for name in ("validate", "run")},
                           acceptance_results=[dict(id="check", status="passed", revision=revision)])
            if task["role"] == "qa" and fault == "qa" and not task.get("recovery_round"):
                verdict.update(passed=False, issues=[dict(severity="major", owner="web_engineer", detail="重验数值")])
            task["experience" if task["role"] == "playtester" else "qa"] = verdict
            if fault == "late":
                (root / "index.html").write_text("late", encoding="utf-8")
    team._work = worker
    team._plan = fixed_plan
    if fault == "report":
        original_summary = team._summarize
        async def tamper(run, project):
            result, = run["baseline_results"].values()
            folder = store.project_dir(pid) / "runtime/playtests" / result["evidence_id"]
            (folder / "report.json").write_text("{}", encoding="utf-8")
            return await original_summary(run, project)
        team._summarize = tamper
    run = team.start(pid, "调整跳跃并保留体验锁", mode="team", review_plan=True,
                     tuning_review=before | dict(snapshot=impact.snapshot))
    rid = run["id"]
    run["production"].update(max_fix_rounds=fixes, polish=False)
    await until(lambda: run["status"] in {"awaiting_approval", "failed", "incomplete"}, timeout=18)
    assert run["status"] == "awaiting_approval", run.get("error")
    proposal = team.proposal_view(run)
    frozen = proposal["tuning_contract"]
    assert frozen["target"] == target and frozen["baseline_count"] == impact.baseline_count
    assert ["index.html", "event", "ruojing:outcome", ["result"]] in frozen["bindings"]
    assert frozen["owners"]["tuning.json"] == "web_engineer"
    assert not events and not run["tasks"]
    team.decide_plan(rid, "approve", review_hash=proposal["review_hash"])
    await team.active[rid]
    assert run["tuning_contract"] == frozen
    return run, team, events


@pytest.mark.parametrize("fault, code", [("unit", "tuning"), ("step", "tuning"), ("other", "tuning"),
    ("resource", "web"), ("syntax", "web"), ("event", "event"), ("node", "unverified"),
    ("external", "unverified"), ("extra", "scope")])
def test_failed_gate_preserves_live_game_and_stops_reviewers(services, fault, code):
    svc, pid = game(services)
    run, _, events = asyncio.run(exercise(svc, pid, fault=fault, fixes=0))
    assert run["status"] == "incomplete", run["error"]
    assert set(events) == {"value", "code"}
    row, = run["tuning_checks"]
    assert code in [issue["code"] for issue in row["issues"]], row
    assert not run.get("baseline_results") and not run.get("version_id")
    assert not any(item.get("run_id") == run["id"] for item in svc.storage.memory.list(pid))
    assert Path(run["staged_candidate"]).is_dir()
    assert read_tuning(svc.storage, pid)[0].parameters[0].value == 450
    assert (svc.storage.game_dir(pid) / "sky.png").read_bytes() == b"a" * 70000
    if fault == "external":
        assert (svc.storage.game_dir(pid) / "index.html").read_bytes() == b"external"


@pytest.fixture
def jump_replay(monkeypatch, scripted_playtesting):
    from ruojing.tools import playtest

    async def browser(executable, root, output, scenario, **kwargs):
        record = await scripted_playtesting(executable, root, output, scenario, **kwargs)
        if scenario.name != "初次跳跃":
            return record
        record["checks"] = [dict(label="空格蓄力", area="ending", path="phase", operator="equals",
                                 value="lost", actual="lost", passed=True)]
        return record

    monkeypatch.setattr(playtest, "run_scenario", browser)


@pytest.mark.parametrize("fault", ["wrong", "qa"])
def test_repair_rejoins_and_replays_with_new_evidence(services, jump_replay, fault):
    svc, pid = game(services)
    run, _, events = asyncio.run(exercise(svc, pid, fault=fault))
    assert run["status"] == "completed", run["error"]
    first, second = run["tuning_checks"]
    assert first["status"] == ("failed" if fault == "wrong" else "passed")
    assert first["task_id"] != second["task_id"] and second["status"] == "passed"
    assert events.count("fix1_web_engineer") == 1 and events[-1] == run["final_qa_id"]
    assert run["recovery"] == {"replans": 0, "fixes": 1}
    result, = run["baseline_results"].values()
    assert result["integration_id"] == second["task_id"]
    assert result["contract_hash"] == run["tuning_contract"]["acceptance_hash"]
    if fault == "qa":
        old, = first["baseline_results"].values()
        assert old["evidence_id"] != result["evidence_id"] and old["revision"] == result["revision"]
    assert run["tuning_publication"]["sync"] == "completed"
    assert run_staging.published_revision(svc.storage, pid) == second["manifest"]
    assert svc.storage.history.get(pid, run["version_id"])["accepted"]
    assert current_delivery(svc.storage, pid)["accepted"]
    folder = svc.storage.project_dir(pid) / "runtime/playtests" / result["evidence_id"]
    (folder / "report.json").write_text("{}", encoding="utf-8")
    assert not current_delivery(svc.storage, pid)["accepted"]
    assert read_tuning(svc.storage, pid)[0].parameters[0].value == 400
    assert "staged_candidate" not in run


@pytest.mark.parametrize("fault", ["late", "report"])
def test_change_after_integration_or_corrupt_evidence_blocks_publication(services, jump_replay, fault):
    svc, pid = game(services)
    run, _, _ = asyncio.run(exercise(svc, pid, fault=fault))
    assert run["status"] != "completed" and not run.get("staged_publication")
    assert ("候选发生变化" if fault == "late" else "原始报告") in run["error"]
    assert read_tuning(svc.storage, pid)[0].parameters[0].value == 450


def test_publication_recovers_once_after_memory_error(services, monkeypatch, jump_replay):
    svc, pid = game(services)
    store = svc.storage
    collect = store.memory.collect
    def interrupted(run):
        collect(run)
        raise OSError("test interrupted after memory update")
    async def main():
        monkeypatch.setattr(store.memory, "collect", interrupted)
        run, _, _ = await exercise(svc, pid)
        assert run["status"] == "interrupted", run["error"]
        assert run["tuning_publication"]["sync"] == "pending"
        monkeypatch.setattr(store.memory, "collect", collect)
        team = Team(svc)
        resumed = team.resume(run["id"])
        await team.active[run["id"]]
        assert resumed["status"] == "completed", resumed["error"]
        assert resumed["tuning_publication"]["sync"] == "completed"
        assert len([v for v in store.history.list(pid) if v.get("run_id") == run["id"]]) == 1
        assert len([m for m in store.memory.list(pid) if m.get("run_id") == run["id"]]) == 1
    asyncio.run(main())


@pytest.mark.parametrize("with_locks", [True, False])
def test_scripted_team_uses_real_tools_and_approved_contract(services, monkeypatch, jump_replay, with_locks):
    from conftest import call, reply, role_of, tool_results
    from test_verification import contract, passing_build, qa_model

    svc, pid = game(services)
    store = svc.storage
    if not with_locks:
        store.baselines.path(pid).write_text("[]", encoding="utf-8")
    target = read_tuning(store, pid)[0].with_values({"jump_speed": 400}).model_dump_json()

    def script(messages, tools):
        role = role_of(messages)
        done = tool_results(messages)
        if role.startswith("制作人"):
            return reply("", call("submit_plan", summary="调整跳跃并复测", acceptance=contract(),
                                  tasks=[dict(id="value", role="web_engineer", title="改配表",
                                              instructions="调整初速度", owned_files=["tuning.json"])]))
        if role.startswith("QA"):
            return qa_model(messages, tools)
        if not done:
            return reply("", call("read_file", path="tuning.json"))
        if len(done) == 1:
            return reply("", call("write_file", path="tuning.json", content=target))
        if len(done) == 2:
            return reply("", call("engine_validate"), call("engine_run"))
        return reply("已调整")

    # Each service owns its fake model. ObservedModel forwards assignment to it,
    # but pytest would try to delete the attribute on the wrapper at teardown.
    svc.model.script = script
    monkeypatch.setattr(svc, "build", passing_build)

    async def execute():
        team = Team(svc)
        change_request = change(store, pid, value=400)
        report = await tuning_impact(svc, pid, TuningImpactRequest(**change_request))
        run = team.start(pid, "把跳跃速度调到 400", mode="team", review_plan=True,
                         tuning_review=change_request | dict(snapshot=report.snapshot))
        run["production"].update(max_fix_rounds=0, polish=False)
        await until(lambda: run["status"] in {"awaiting_approval", "failed"}, timeout=15)
        assert run["status"] == "awaiting_approval", run["error"]
        team.decide_plan(run["id"], "approve", review_hash=team.proposal_view(run)["review_hash"])
        await team.active[run["id"]]
        assert run["status"] == "completed", (run["error"], run["summary"])
        assert run["tasks"][0]["changes"][0]["path"] == "tuning.json"
        assert run["staged_publication"]["files"] == ["tuning.json"]
        assert current_delivery(store, pid)["accepted"]
        run["tasks"][0]["owned_files"].append("index.html")
        with pytest.raises(FileConflictError, match="分工"):
            check_contract(run)
    asyncio.run(execute())


def test_rejected_candidate_cannot_replace_a_verified_delivery(services, jump_replay):
    svc, pid = game(services)
    accepted, _, _ = asyncio.run(exercise(svc, pid))
    assert accepted["status"] == "completed"
    live = current_delivery(svc.storage, pid)
    assert live["accepted"] and live["run_id"] == accepted["id"]
    rejected, _, _ = asyncio.run(exercise(svc, pid, target=500, fault="wrong", fixes=0))
    assert rejected["status"] == "incomplete"
    assert current_delivery(svc.storage, pid) == live


def test_no_lock_and_no_actual_input_cannot_be_published(services):
    svc, pid = game(services)
    svc.storage.baselines.path(pid).write_text("[]", encoding="utf-8")
    run, _, _ = asyncio.run(exercise(svc, pid, fault="no_lock"))
    assert run["status"] == "incomplete" and "实际输入" in run["error"]
    assert not run.get("tuning_publication")


@pytest.mark.parametrize("target, expected", [(400, "completed"), (500, "incomplete")])
def test_real_jump_replay_uses_candidate_and_preserves_conflicting_lock(services, target, expected):
    svc, pid = game(services)
    if not svc.engines["web"].browser():
        pytest.skip("requires Chromium")
    baseline = svc.storage.baselines.list(pid)
    run, _, _ = asyncio.run(exercise(svc, pid, target=target, fixes=0 if target == 500 else 1))
    assert run["status"] == expected, run["error"]
    assert svc.storage.baselines.list(pid) == baseline
    result, = run["baseline_results"].values()
    assert result["status"] == ("passed" if target == 400 else "failed"), result
    assert run["recovery"]["fixes"] == 0
    if target == 500:
        assert "复审" in run["error"] and "won" in result["detail"]
        assert svc.storage.run_index.latest_delivery(pid) is None
    else:
        reports = world_reports(svc.storage, pid, svc.storage.game_revision(pid), baseline, [])
        assert [r["id"] for _, r in reports] == [result["evidence_id"]]
    assert read_tuning(svc.storage, pid)[0].parameters[0].value == (400 if target == 400 else 450)
