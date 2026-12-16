"""Independent review may corroborate a fact, never change its measured outcome."""
import json
from copy import deepcopy

import pytest

from conftest import call, reply
from ruojing.acceptance import contract_hash
from ruojing.delivery import current_delivery
from ruojing.playtesting import PlayScenario
from ruojing.runtime.review_findings import baseline_findings, collect_findings
from ruojing.visual import issue_origin
from test_candidate_review import execute, start_route


def report():
    action = dict(action="key", key="Space", at_ms=750, label="再次起跳")
    check = dict(step=0, area="controls", source="state", path="grounded", operator="equals",
                 actual=True, value=False, passed=False, label="再次起跳")
    item = dict(id="pt_1", device="desktop", run_id="run_1", revision="v1", contract_hash="abc",
                entry="index.html", ok=False, name="起跳", input_actions=["key"], errors=[], checks=[check],
                steps=[dict(index=0, action=action, observation=dict(state=dict(grounded=True)), check=check)],
                scenario=dict(name="起跳", seed=1, steps=[action]), screenshots=[dict(file="a.png", step_index=0)],
                input_timing=[dict(step=0, target_ms=750, actual_ms=751, late_ms=1)])
    defect = dict(kind="defect", severity="major", frame="a.png", review_id="vr_1",
                  detail="角色仍停留在地面。", corroborates_step=0)
    defect["origin"] = issue_origin(item, defect, "abc")
    item["visual_review"] = dict(id="vr_1", issues=[defect], review_context=dict(independent=True))
    return item


def findings(*reports):
    checks = {key: dict(ok=True, revision="v1") for key in ("validate", "run")}
    return collect_findings(checks, reports, [], "v1").ordered()


def test_confirmed_defect_returns_one_repair_with_both_sources_and_dispatch():
    first = report()
    result, = findings(first)
    assert result["areas"] == ["target", "visual"] and result["level"] == "P0"
    assert result["evidence"] == ["pt_1", "pt_1/a.png"]
    assert result["input"]["key"] == "Space" and result["expected"] is False and result["actual"] is True
    assert result["input"]["actual_ms"] == 751 and result["input"]["late_ms"] == 1
    assert "751ms" in result["detail"] and "地面" in result["corroboration"]
    another = deepcopy(first)
    another["id"] = another["visual_review"]["issues"][0]["origin"]["evidence_id"] = "pt_2"
    item, = findings(first, another)
    assert len(item["evidence"]) == 4


def test_click_reproduction_preserves_coordinates_without_the_default_keyboard_key():
    row = report()
    row.pop("visual_review")
    row.update(input_actions=["click"], input_timing=[])
    row["steps"][0]["action"].update(action="click", key="Enter", x=32, y=0, selector="")
    issue, = findings(row)
    assert issue["input"]["x"] == 32 and issue["input"]["y"] == 0
    assert "key" not in issue["input"] and "(32, 0)" in issue["detail"]


@pytest.mark.parametrize("field", ["revision", "contract_hash", "device", "route", "step", "unlinked",
                                   "frame", "origin_frame", "digest", "another_review", "directed", "suggestion"])
def test_different_observation_or_preference_stays_separate(field):
    row = report()
    issue = row["visual_review"]["issues"][0]
    if field in {"revision", "contract_hash", "device"}:
        issue["origin"][field] = "other"
    elif field == "route":
        issue["origin"]["scenario"] = {**row["scenario"], "seed": 2}
    elif field == "step":
        issue["corroborates_step"] = 1
    elif field == "unlinked":
        issue.pop("corroborates_step")
    elif field == "frame":
        issue["frame"] = "b.png"
    elif field == "origin_frame":
        issue["origin"]["frame"] = "other.png"
    elif field == "digest":
        issue["origin"]["sha256"] = "other"
    elif field == "another_review":
        issue["review_id"] = "vr_0"
    elif field == "directed":
        row["visual_review"]["review_context"]["independent"] = False
    else:
        issue.update(kind="suggestion", detail="增加粒子效果")
    first, second = findings(row)
    assert first["area"] == "target" and first["level"] == "P0"
    assert second["area"] == "visual" and second["level"] == ("P2" if field == "suggestion" else "P1")


@pytest.mark.parametrize("mismatch", ["late", "landed_later", "different_value", "disconnect", "none"])
def test_only_matching_timed_failure_can_supply_an_independent_frame(mismatch):
    from ruojing.playtest_evidence import playtest_status
    from ruojing.playtesting import _join_timed_pages

    attempt = report()
    attempt.update(screenshots=[], input_timing=[dict(step=0, target_ms=750, actual_ms=751, late_ms=1)])
    attempt.pop("visual_review")
    attempt["steps"][0]["input_state"] = dict(grounded=True, frame=17, lastLandingFrame=17)
    capture = deepcopy(attempt)
    capture["screenshots"] = [dict(step_index=0, file="frame.png")]
    if mismatch == "late":
        capture["input_timing"][0].update(actual_ms=907, late_ms=157)
    elif mismatch == "landed_later":
        capture["steps"][0]["input_state"]["frame"] += 1
    elif mismatch == "different_value":
        capture["checks"][0].update(actual=False, passed=True)
        capture["ok"] = True
    elif mismatch == "disconnect":
        capture["errors"] = ["试玩浏览器连接中断"]
    _join_timed_pages(attempt, capture)
    assert not attempt["errors"] and playtest_status(attempt) == "failed"
    assert attempt["capture_trial"]["aligned"] is (mismatch == "none")
    assert bool(attempt["screenshots"]) is (mismatch == "none")


def test_measured_takeoff_with_different_landing_in_capture_needs_a_replay():
    from ruojing.playtest_evidence import failure_kind, playtest_status
    from ruojing.playtesting import _join_timed_pages

    attempt = report()
    attempt.pop("visual_review")
    attempt.update(ok=True, screenshots=[])
    attempt["checks"][0].update(passed=True, actual=False)
    attempt["steps"][0]["observation"]["state"]["grounded"] = False
    attempt["steps"][0]["input_state"] = dict(grounded=True, frame=17, lastLandingFrame=17)
    capture = deepcopy(attempt)
    capture["steps"][0]["input_state"]["frame"] += 1
    capture["screenshots"] = [dict(step_index=0, file="frame.png")]
    _join_timed_pages(attempt, capture)
    assert not attempt["screenshots"] and not attempt["capture_trial"]["aligned"]
    assert failure_kind(attempt) == "capture" and playtest_status(attempt) == "unverified"


def test_distinct_routes_are_not_merged_by_identical_failure_text():
    first, second = report(), report()
    second["scenario"]["seed"] = 777
    assert len(findings(first, second)) == 2


def test_uncaptured_assertion_keeps_its_own_reproduction_beside_a_reviewed_failure():
    row = report()
    row["scenario"]["steps"].append(dict(action="key", key="ArrowRight"))
    row["checks"].append(dict(row["checks"][0], step=1, label="右移", path="x", actual=0, value=1))
    linked, other = findings(row)
    assert linked["areas"] == ["target", "visual"]
    assert other["area"] == "target" and other["step"] == 1 and other["level"] == "P0"
    assert other["input"]["key"] == "ArrowRight" and other["expected"] == 1 and other["actual"] == 0


def test_mixed_baselines_keep_confirmed_failures_and_do_not_reuse_a_superseded_contract():
    baselines = [dict(id=name, evidence_id="source", revision=1, scenario=dict(name=name, device="mobile"))
                 for name in ("重开", "开始", "移动")]
    contract = dict(goal="原始要求")
    common = dict(revision="v1", baseline_revision=1, run_id="run", contract_hash=contract_hash(contract))
    results = {b["id"]: dict(**common, status=status, evidence_id=b["id"] + "_pt", report_url="report.json")
               for b, status in zip(baselines, ["failed", "unverified", "passed"])}
    run = dict(id="run", acceptance=contract, project_baselines=baselines, baseline_results=results)
    failed, missing = baseline_findings(run, "v1")
    assert failed["level"] == "P0" and failed["evidence"] == ["重开_pt"]
    assert missing["level"] == "unverified" and missing["evidence"] == ["开始_pt"]
    run["acceptance"] = dict(goal="增加触摸要求")
    stale = list(baseline_findings(run, "v1"))
    assert len(stale) == 3 and all(f["level"] == "unverified" for f in stale)
    assert [f["evidence"] for f in stale] == [["重开"], ["开始"], ["移动"]]


def test_runtime_correlates_failed_action_and_reviewed_frame_in_one_maker_message(services):
    user_turns, reviews = [], []

    def script(messages, tools):
        if tools:
            user_turns.append(messages)
            if len(user_turns) == 1:
                return start_route(expected="won")
            return reply("提交。")
        reviews.append(messages)
        return reply(json.dumps(dict(observations="点击后没有胜利提示。", limitations="只观察操作结果。",
                     issues=[dict(kind="defect", severity="major", detail="未出现胜利提示", frame="frame-01.png",
                                  corroborates_step=0),
                             dict(kind="suggestion", severity="minor", detail="可以增加粒子", frame="frame-01.png")])))

    svc = services(script)
    run = execute(svc, "修复点击后未进入胜利界面的操作逻辑")
    assert run["status"] == "incomplete" and len(reviews) == 1, run.get("error")
    task, = run["tasks"]
    criterion = next(r for r in task["qa"]["acceptance_results"] if r["id"] == "target")
    assert criterion["status"] == "failed"
    defect, preference = task["diagnostics"]["candidates"][-1]["findings"]
    assert defect["level"] == "P0" and defect["areas"] == ["target", "visual"]
    assert len(defect["evidence"]) == 2 and preference["level"] == "P2"
    assert len(task["qa"]["issues"]) == 1 and len(task["experience"]["suggestions"]) == 1
    assert "画面观察" in str(user_turns[-1]) and "增加粒子" not in str(user_turns[-1])


@pytest.mark.parametrize("same_route", [True, False])
def test_baseline_and_target_share_only_the_same_failed_input(services, same_route):
    route = PlayScenario(name="进入指定关卡", seed=4, device="desktop", steps=[dict(
        action="click", selector="[data-action=start]", label="开始", capture=True,
        expect=dict(area="start", path="phase", value="won"))])

    def prepare(svc, pid):
        version = svc.storage.history.capture(pid, kind="run_end", label="固定路线")
        baseline = route if same_route else route.model_copy(update={"seed": 8})
        svc.storage.baselines.install_template(pid, version, [baseline])

    turns = [reply("", call("play_game", **route.model_dump()))]

    def script(messages, tools):
        if tools:
            return turns.pop(0) if turns else reply("提交本版")
        return reply(json.dumps(dict(observations="开局后显示的是游戏中。", limitations="只核对截图。",
            issues=[dict(kind="defect", severity="major", detail="未出现胜利提示",
                         frame="frame-01.png", corroborates_step=0)])))

    svc = services(script)
    run = execute(svc, "修复点击后未进入胜利界面的操作逻辑", prepare=prepare)
    task, = run["tasks"]
    items = task["qa"]["findings"]
    baseline, = run["baseline_results"].values()
    assert baseline["status"] == "failed" and run["status"] == "incomplete"
    assert len(items) == (1 if same_route else 2)
    assert set(items[0]["areas"]) == ({"target", "visual", "baseline"} if same_route else {"target", "visual"})
    assert baseline["evidence_id"] in items[-1]["evidence"]
    assert len(current_delivery(svc.storage, run["project_id"])["issues"]) == len(items)
