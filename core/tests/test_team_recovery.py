"""Delivery and recovery boundaries shared by initial, replacement and repair graphs."""
import asyncio
from copy import deepcopy

import pytest

from conftest import reply, role_of
from ruojing.acceptance import contract_hash
from ruojing.llm import LLMError
from ruojing.runtime import repair_plan, team_delivery, team_recovery
from ruojing.runtime.plan_tasks import new_task, planned_task, retry_plan
from ruojing.runtime.scheduler import PlanError
from ruojing.runtime.team import Team


def test_fallback_retry_keeps_task_scope_and_needs_its_own_approval(services):
    attempts = []

    def script(messages, tools):
        if role_of(messages).startswith("游戏策划"):
            attempts.append(1)
            if len(attempts) == 1:
                raise LLMError("临时故障")
            return reply("风格说明已完成")
        return reply("沿用计划")

    svc = services(script)
    pid = svc.storage.create_project("重试审批", "web", "2d")["id"]
    source = dict(id="style", role="designer", title="确认风格", instructions="确定配色",
                  canvas_node_ids=["node_style"], skill_ids=["palette"], tools=[], model="chosen-model",
                  retries=0, approval=True)

    async def scenario():
        team = Team(svc)
        run = team.start(pid, "确定配色", expert_roles=["designer"],
                         canvas_plan=dict(summary="选择风格", tasks=[source]))
        await team.active[run["id"]]
        for task_id in ("style", "r1_style"):
            assert run["status"] == "interrupted", run["error"]
            pending, = run["pending_calls"]
            assert pending["session_id"] == f"approval:{task_id}"
            if task_id == "r1_style":
                assert len(attempts) == 1
                ctx = team._ctx(run, task_id, "designer")
                assert ctx.state["task_tools"] == []
                assert ctx.state["task_skill_ids"] == {"palette"}
                assert ctx.state["model_override"] == "chosen-model"
                assert run["tasks"][0]["superseded"] and run["tasks"][1]["approval"]
            run = team.resume(run["id"], [dict(session_id=pending["session_id"], key=pending["key"], decision="retry")])
            await team.active[run["id"]]
        assert run["status"] == "completed", run["error"]
        assert len(attempts) == 2 and run["recovery"]["replans"] == 1

    asyncio.run(scenario())


def test_retry_copies_declarations_only_and_rebinds_peer_review():
    done = new_task("done", "artist", "参考图", "")
    done["status"] = "completed"
    occupied = dict(done, id="r1_make")
    options = dict(required_artifacts=["main.js"], owned_files=["main.js"], optional=True,
                   requires_capabilities=["image"], fallback="使用占位图", decision_ids=["color"],
                   canvas_node_ids=["node"], skill_ids=["style"], tools=["read_file"], retries=0,
                   model="chosen", approval=True, review_after=False, max_stage_tokens=0)
    maker = planned_task(dict(id="make", title="制作", role="web_engineer", instructions="完成入口",
                              depends_on=["done"], **options), "web", {})
    maker.update(status="failed", error="未完成", result="旧结果", artifacts=["old.js"], started_at="then",
                 diagnostics={"progress_calls": 8}, changes=[{"path": "old.js"}], session_resumes=2,
                 engine_checks={"run": {"ok": True}}, codex_thread_id="old", failure_ids=["previous"])
    review = new_task("review", "architect", "交叉复核", "", ["make"])
    review.update(status="skipped", peer_review=dict(author_task_id="make", policy={"paths": ["main.js"]}),
                  peer_review_budget_stage="done", peer_review_report={"passed": True})
    run = dict(tasks=[done, occupied, maker, review])
    previous = deepcopy(run["tasks"])
    plan = retry_plan(run, [maker, review], 1)
    new, peer, qa = team_recovery.prepare_replan(run, plan, [maker, review], 1, roles={}, engine="web")
    assert new["id"] == "r1_make_1" and new["depends_on"] == ["done"]
    assert {key: new[key] for key in options} == options
    assert new["status"] == "pending" and new["result"] == new["error"] == ""
    assert new["started_at"] is None and not new["artifacts"]
    assert not {"diagnostics", "changes", "session_resumes", "engine_checks", "codex_thread_id"} & new.keys()
    assert peer["depends_on"] == [new["id"]] and peer["peer_review"]["author_task_id"] == new["id"]
    assert peer["peer_review_budget_stage"] == "done" and "peer_review_report" not in peer
    assert "tools" not in peer and qa["id"] == run["final_qa_id"]
    assert all("previous" in task["failure_ids"] and task["recovery_round"] == "replan:1" for task in (new, peer, qa))
    plan["tasks"][0]["tools"].append("write_file")
    new["owned_files"].clear()
    peer["peer_review"]["policy"]["paths"].clear()
    assert new["tools"] == ["read_file"]
    assert run["tasks"] == [*previous[:2], *(dict(task, superseded=True) for task in previous[2:])]


@pytest.mark.parametrize("task_id,deps", [("old", []), ("new", ["missing"]), ("new", ["new"])])
def test_invalid_replan_preserves_existing_graph_and_final_reviewers(task_id, deps):
    old = dict(new_task("old", "designer", "原稿", ""), status="failed")
    run = dict(tasks=[old], playtest_version=1, final_playtest_id="pt", final_qa_id="qa")
    before = deepcopy(run)
    plan = {"tasks": [new_task(task_id, "designer", "补救", "", deps)]}
    with pytest.raises(PlanError):
        team_recovery.prepare_replan(run, plan, [old], 1, roles={}, engine="web")
    assert run == before


def test_build_reserve_only_permits_verified_repairs(services, monkeypatch):
    svc = services(lambda *_: pytest.fail("不能继续制作或重新规划"))
    team = Team(svc)
    build = dict(new_task("make", "web_engineer", "制作", ""), status="incomplete", termination_reason="build_budget")
    qa = dict(new_task("qa", "qa", "验收", "", ["make"]), status="completed",
              qa=dict(passed=False, issues=[dict(owner="web_engineer", severity="major", detail="按钮未响应")]))
    run = dict(tasks=[build, qa], final_qa_id="qa", plan_summary="修复", runtime_settings=dict(max_fix_rounds=1))
    monkeypatch.setattr(team, "_emit", lambda *args: None)
    monkeypatch.setattr(team, "_save", lambda *_: None)
    monkeypatch.setattr(team, "_resume_sessions", lambda *_: pytest.fail("制作预算已用尽"))

    async def execute_round(current):
        fix, check = current["tasks"][2:]
        assert fix["budget_phase"] == "repair" and check["depends_on"] == [fix["id"]]
        fix["status"] = "completed"
        check.update(status="completed", qa=qa["qa"])

    monkeypatch.setattr(team, "_run_tasks", execute_round)
    asyncio.run(team._recover(run, {"engine": "web"}))
    assert run["recovery"] == {"fixes": 1, "replans": 0}
    assert team_recovery.recovery_path([build, dict(build, diagnostics={"loop_capped": True})]) == "stalled"


def test_delivery_rechecks_final_evidence_in_order(services):
    svc = services(lambda *_: pytest.fail("交付检查不应调用模型"))
    team = Team(svc)
    pid = svc.storage.create_project("复查交付", "web", "2d")["id"]
    maker = dict(new_task("make", "web_engineer", "制作", "", required_artifacts=["output.txt"]), status="failed")
    play = dict(new_task("pt", "playtester", "试玩", ""), status="completed")
    qa = dict(new_task("qa", "qa", "验收", ""), status="completed")
    run = dict(project_id=pid, mode="team", tasks=[maker, play, qa], playtest_version=1,
               final_playtest_id="pt", final_qa_id="qa")
    assert team._delivery_state(run)[0] == "failed"
    maker.update(status="completed")
    assert team._delivery_state(run) == ("incomplete", "缺少必要产出：output.txt")
    svc.storage.write_game_file(pid, "output.txt", "v1")
    assert "未提交体验报告" in team._delivery_state(run)[1]
    revision = svc.storage.game_revision(pid)
    play.update(experience=dict(passed=True, revision=revision))
    assert "未提交测试报告" in team._delivery_state(run)[1]
    qa.update(qa=dict(passed=True, checks={key: dict(ok=True, revision=revision) for key in ("validate", "run")}))
    assert team._delivery_state(run) == ("completed", "")
    svc.storage.write_game_file(pid, "output.txt", "v2")
    assert "重新试玩" in team._delivery_state(run)[1]
    play["experience"]["revision"] = svc.storage.game_revision(pid)
    assert "请重新验收" in team._delivery_state(run)[1]


def test_restored_verdict_drives_only_the_next_repair(services):
    svc = services(lambda *_: pytest.fail("只生成修复计划"))
    restored = dict(qa_id="old_qa", playtest_id="old_pt", checkpoint_id="best", reason="退化")
    old_qa = dict(id="old_qa", role="qa", qa=dict(passed=True))
    old_play = dict(id="old_pt", role="playtester", experience=dict(passed=False, issues=[
        dict(owner="human", severity="blocker", detail="等待确认"),
        dict(owner="web_engineer", severity="minor", detail="调整字号"),
        dict(owner="web_engineer", severity="major", detail="重开无响应", visual_issue_id="button"),
    ]))
    latest = dict(id="latest", role="qa", qa=dict(passed=True))
    run = dict(tasks=[old_qa, old_play, latest], final_qa_id="latest", playtest_version=1,
               champion=dict(pending_restored_verdict=restored), expert_roles=["web_engineer", "playtester"])
    request = repair_plan.repair_request(run, svc.storage, "web", 2)
    assert [issue["detail"] for issue in request.issues] == ["重开无响应"]
    assert repair_plan.repair_request(run, svc.storage, "web", 2) is None
    followup, owners = repair_plan.plan_repairs(run, "web", svc.roles, request, 2, 4)
    fix, play = followup
    assert owners == [fix] and fix["visual_issue_ids"] == ["button"] and "最佳检查点 best" in fix["instructions"]
    assert play["role"] == "playtester" and play["depends_on"] == [fix["id"]]
    assert run["final_playtest_id"] == play["id"] and "final_qa_id" not in run


def test_repeated_delivery_replaces_only_current_production_rows(services, monkeypatch):
    svc = services(lambda *_: pytest.fail("只复核本地证据"))
    pid = svc.storage.create_project("重复验收", "web", "2d")["id"]
    revision = svc.storage.game_revision(pid)
    contract = dict(scope="game", criteria=[dict(id="intro", required=True, description="有引导")])
    manual = dict(id="intro", status="passed", revision=revision)
    evidence = dict(id="live", run_id="r", revision=revision, contract_hash=contract_hash(contract))
    verdict = dict(passed=True, contract_hash=contract_hash(contract), acceptance_results=[manual],
                   checks={key: dict(ok=True, revision=revision) for key in ("validate", "run")})
    qa = dict(new_task("qa", "qa", "验收", ""), status="completed", qa=verdict,
              playtests=[evidence, dict(evidence, id="stale", revision="older"),
                         dict(evidence, id="other", run_id="other"), dict(evidence, id="changed", contract_hash="old")])
    run = dict(id="r", project_id=pid, mode="team", tasks=[qa], final_qa_id="qa", acceptance=contract,
               game_production=dict(gates=["assets"]))
    checked = []

    def verify(storage, project_id, entry):
        checked.append(entry["id"])
        return entry

    def results(root, policy, reports, revision):
        assert reports == [evidence]
        return [dict(id="production_assets", revision=revision, detail="素材未通过",
                     status="passed" if len(checked) == 1 else "failed")]

    monkeypatch.setattr("ruojing.tools.playtest.verify_playtest_files", verify)
    monkeypatch.setattr(team_delivery, "production_results", results)
    assert team_delivery.delivery_state(svc, run) == ("completed", "")
    assert team_delivery.delivery_state(svc, run) == ("incomplete", "素材未通过")
    assert checked == ["live", "live"]
    assert verdict["acceptance_results"] == [manual, *run["quality_results"]]
    assert len(run["quality_results"]) == 1 and run["quality_results"][0]["status"] == "failed"
