"""Synthetic local runtime records and controlled models; no provider calls."""
import copy
import json

from conftest import reply
from ruojing.runtime.failures import MAX_ISSUES, brief, ids_for_tasks, issue_identity, refresh
from ruojing.runtime.team import Team


def task(identity, role="web_engineer", **fields):
    item = Team._task(identity, role, identity, "检查重开状态后修复")
    item.update(status="completed")
    item.update(fields)
    return item


def issue(detail="重开没有清零", owner="web_engineer"):
    return dict(severity="major", owner=owner, detail=detail)


def test_issue_identity_survives_rounds_and_owner_changes_without_merging_distinct_paths():
    finding = issue()
    assert issue_identity(finding) == issue_identity(issue(" 重开没有清零\n", "designer"))
    assert issue_identity(issue("src/a.js 未更新")) != issue_identity(issue("src/b.js 未更新"))
    run = dict(id="run-fixture", tasks=[
        task("qa0", "qa", qa=dict(passed=False, issues=[finding], revision="v0")),
        task("fix1", failure_ids=[issue_identity(finding)], recovery_round="fix:1",
             result="修复了旧计步器", changes=[dict(path="src/main.js", edits=2, deleted=False)]),
        task("qa1", "qa", recovery_round="fix:1", failure_ids=[issue_identity(finding)],
             qa=dict(passed=False, issues=[issue(owner="designer")], revision="v1",
                     checks={"run": {"ok": False, "revision": "v1"}})),
    ])
    evidence = refresh(run)
    assert len(evidence["issues"]) == 1
    item = evidence["issues"][0]
    assert item["round_count"] == 2 and evidence["repeated_across_rounds"] == 1
    assert item["attempt_count"] == 1  # QA is an observation, not a repair attempt.
    assert item["attempts"][0]["changes"] == [dict(path="src/main.js", edits=2, deleted=False)]
    assert item["observations"][-1]["revision"] == "v1"
    assert item["observations"][-1]["checks"] == {"run": {"ok": False, "revision": "v1"}}
    text = brief(run, dict(failure_ids=[item["id"]]))
    assert "src/main.js" in text and "修复了旧计步器" in text and "task:qa1" in text


def test_superseded_and_nonconsecutive_failures_are_preserved_on_restore():
    original = task("old", status="failed", superseded=True, error="资源导入未完成",
                    tool_errors=[dict(tool="import_asset", call_id="old-call", error="资产缺少贴图")])
    run = dict(id="run-fixture", tasks=[original, task("unrelated", "designer"),
        task("later", recovery_round="replan:1",
             tool_errors=[dict(tool="import_asset", call_id="new-call", error="资产缺少贴图")])])
    original_tasks = copy.deepcopy(run["tasks"])
    evidence = refresh(run)
    errors = [item for item in evidence["issues"] if item["kind"] == "tool"]
    assert errors[0]["round_count"] == 2 and errors[0]["occurrences"] == 2
    assert errors[0]["observations"][0]["call_id"] == "old-call"
    assert ids_for_tasks(run, [original])
    restored = json.loads(json.dumps(run))
    assert refresh(restored) == evidence
    assert run["tasks"] == original_tasks


def test_later_passing_report_does_not_invent_resolution_or_change_acceptance():
    finding = issue()
    run = dict(id="run-fixture", tasks=[
        task("qa0", "qa", qa=dict(passed=False, issues=[finding])),
        task("qa1", "qa", recovery_round="fix:1", qa=dict(passed=True, issues=[])),
    ])
    evidence = refresh(run)
    assert evidence["issues"][0]["occurrences"] == 1
    assert "resolved" not in evidence["issues"][0]
    assert run["tasks"][-1]["qa"]["passed"] is True
    assert brief(run, dict(failure_ids=[])) == ""


def test_summary_and_saved_index_are_bounded_with_original_tasks_intact():
    run = dict(id="run-fixture", tasks=[task(f"qa{i}", "qa", qa=dict(passed=False,
        issues=[issue(f"问题 {i} " + "细节" * 2000)])) for i in range(MAX_ISSUES + 20)])
    evidence = refresh(run)
    assert len(evidence["issues"]) == MAX_ISSUES and evidence["omitted_issues"] == 20
    assert all(len(item["detail"]) <= 1000 for item in evidence["issues"])
    text = brief(run, budget=700)
    assert len(text) <= 700 and "截断" in text
    assert len(run["tasks"][0]["qa"]["issues"][0]["detail"]) > 1000


def test_verbose_verdict_does_not_crowd_actual_repair_out_of_the_handoff():
    finding = issue("很长的验收问题" * 150)
    failed_check = dict(id="restart", status="failed", detail="详细复验说明" * 100)
    run = dict(id="run-fixture", tasks=[
        task("qa0", "qa", qa=dict(passed=False, issues=[finding], acceptance_results=[failed_check] * 8)),
        task("fix1", failure_ids=[issue_identity(finding)], recovery_round="fix:1", result="REPAIR_RESULT_MARKER",
             instructions="很长的修复要求" * 200, changes=[dict(path="src/state.js", edits=1)]),
        task("qa1", "qa", recovery_round="fix:1", qa=dict(passed=False, issues=[finding],
             acceptance_results=[failed_check] * 8, checks={"run": {"ok": False, "revision": "v2"}})),
    ])
    refresh(run)
    text = brief(run)
    assert "REPAIR_RESULT_MARKER" in text and "src/state.js" in text
    assert "task:qa1" in text and "run=False@v2" in text and len(text) <= 5000


def test_replanned_repairs_inherit_original_failure_ids():
    finding = issue()
    run = dict(id="run-fixture", tasks=[task("qa0", "qa", qa=dict(passed=False, issues=[finding])),
        task("fix1", status="incomplete", failure_ids=[issue_identity(finding)], error="达到步数上限")])
    ids = ids_for_tasks(run, [run["tasks"][1]])
    assert issue_identity(finding) in ids and len(ids) == 2


def test_fix_round_handoff_contains_actual_prior_attempt_and_recheck(services):
    svc = services(lambda messages, tools: reply("unused"))
    project = svc.storage.create_project("受控证据测试", "web", "2d")
    team = Team(svc)
    finding = issue()
    run = dict(id="run-fixture", project_id=project["id"], prompt="修复重开", plan_summary="受控计划",
               mode="team", final_qa_id="qa0", tasks=[task("qa0", "qa", qa=dict(passed=False, issues=[finding]))])
    assert team._fix_round(run, project, 1)
    first = next(item for item in run["tasks"] if item["id"] == "fix1_web_engineer")
    assert first["failure_ids"] == [issue_identity(finding)]
    first.update(status="completed", result="清除了旧实例的 moves", changes=[dict(path="src/state.js", edits=1)])
    recheck = next(item for item in run["tasks"] if item["id"] == "qa1")
    recheck.update(status="completed", qa=dict(passed=False, issues=[finding], revision="after-first-fix"))
    assert team._fix_round(run, project, 2)
    second = next(item for item in run["tasks"] if item["id"] == "fix2_web_engineer")
    handoff = team._brief(run, second)
    assert "清除了旧实例的 moves" in handoff and "src/state.js" in handoff
    assert "after-first-fix" in handoff and "跨轮修复证据" in handoff
    assert "2 个轮次" in handoff


def test_replan_brief_includes_superseded_observations_and_previous_repairs(services):
    svc = services(lambda messages, tools: reply("unused"))
    project = svc.storage.create_project("受控重新规划", "web", "2d")
    team = Team(svc)
    finding = issue()
    run = dict(id="run-fixture", project_id=project["id"], prompt="修复重开", plan_summary="受控计划",
        tasks=[task("qa0", "qa", superseded=True, qa=dict(passed=False, issues=[finding])),
               task("fix1", status="failed", error="制作中断", result="已改计步器，还未复验",
                    failure_ids=[issue_identity(finding)], changes=[dict(path="src/main.js", edits=1)])])
    text = team._replan_brief(run, project, [])
    assert "重开没有清零" in text and "已改计步器，还未复验" in text
    assert "task:qa0" in text and "src/main.js" in text
