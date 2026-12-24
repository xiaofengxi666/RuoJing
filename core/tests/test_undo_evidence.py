"""An undo must restore an earlier observed position, not merely return to a new game."""
from copy import deepcopy

import pytest

from ruojing.runtime.maker_scope import brief, increment_contract, revised_acceptance
from ruojing.runtime.review_findings import Findings, collect_findings
from ruojing.runtime.target_evidence import target_report
from test_target_evidence import plan_for, press, route


REQUEST = ("增加键盘 Z 和 #undo 按钮，允许撤回一步，精确恢复原来的邮票、计数和得分。"
           "连续撤回、已结算时撤回和重开后撤回均无效。请验证桌面和手机。")


def test_plan_names_the_behavior_separately_from_restart():
    plan = plan_for(REQUEST, "deliver")
    assert plan == plan_for(REQUEST) and plan["scope"] == "iteration"
    assert plan["goals"] == ["restart", "undo"] and plan["undo_key"] == "KeyZ"
    assert plan["undo_button"] == "undo"
    assert plan["undo_guards"] == ["repeat", "ending", "restart"]
    assert set(plan["undo_fields"]) == {"count", "score", "item"}
    contract = increment_contract(plan, REQUEST)
    undo, = [r for r in contract["criteria"] if r["id"] == "undo"]
    assert undo["required"] and undo["method"] == "playtest" and not undo["regression"]
    assert "连续第二次" in undo["procedure"] and "KeyZ" in brief(plan)
    assert "expect.criterion_id=undo" in undo["procedure"]
    assert contract["web_coverage"] == dict(devices=["desktop", "mobile"], areas=["restart", "progress"])


@pytest.mark.parametrize("prompt", ["新增撤销操作", "修复悔棋功能", "Add undo for the last move"])
def test_generic_undo_does_not_impose_one_step_or_end_of_game_limits(prompt):
    plan = plan_for(prompt)
    assert plan["goals"] == ["undo"] and not plan["undo_guards"]


@pytest.mark.parametrize("prompt", ["按 A 盖章，按 U 键撤回", "用 U 键悔棋", "新增撤销快捷键为 U", "Add undo using U"])
def test_undo_key_belongs_to_the_requested_action(prompt):
    plan = plan_for(prompt)
    assert plan["undo_key"] == "KeyU"
    report = play()
    assert not assess(report, prompt=prompt)[0]
    report["steps"][3]["action"]["key"] = "KeyU"
    assert assess(report, prompt=prompt)[0] is report


@pytest.mark.parametrize("prompt", [
    "修改标题「撤销」为「返回」", "调整撤回按钮颜色", "撤销上次的代码修改", "修改布局，无需新增撤销",
    "修改标题\n项目背景：支持撤回", "Change the Undo button color", "Undo the previous edit",
    "调整悔棋按钮字体", "删掉撤回按钮", "不要撤销功能",
])
def test_copy_or_reverting_source_edits_does_not_require_undo(prompt):
    plan = plan_for(prompt)
    assert not plan or "undo" not in plan["goals"] + plan["preserve"]


def test_preserve_undo_and_new_steering_are_bound_to_the_contract():
    prompt = "修改标题，保留手机悔棋功能。"
    plan = plan_for(prompt)
    assert plan["scope"] == "edit" and plan["preserve"] == ["undo"] and plan["devices"] == ["mobile"]
    assert increment_contract(plan, prompt)["criteria"][-1]["regression"]
    first = "修改标题"
    run = dict(prompt=first, maker_plan=plan_for(first), steering=[dict(seq=1, text="再增加撤回功能")])
    assert revised_acceptance(run, 1)["criteria"][-1]["id"] == "undo"
    assert run["maker_plan"]["scope"] == "iteration"


def play(device="desktop"):
    report = route(device)
    report.update(name="实测撤回", report_url="report.json", revision="rev", run_id="run")

    def act(key, area, count, phase="playing", *, undo=False, control=False):
        before = (report["steps"][-1]["observation"] if report["steps"] else report["initial"])["state"]
        state = dict(phase=phase, count=count, score=count, caption=f"第{count}枚", canUndo=control)
        path = "phase" if area in {"start", "ending", "restart"} and not undo else "count"
        step = press(report, area, path, before.get(path), state[path], state, key=key)
        if device == "mobile":
            step["action"]["selector"] = "#undo" if undo else "#play"
            step["input_point"] = [60, 40] if undo else [100, 100]
            step["observation"]["controls"] = [dict(id="undo", text="撤回", x=10, y=15, width=80, height=50,
                visible=phase != "done", enabled=control, interactable=control)]

    act("Enter", "start", 0)
    act("KeyA", "progress", 1, control=True)
    act("KeyS", "progress", 2, control=True)
    act("KeyZ", "progress", 1, undo=True)
    if device == "desktop":
        act("KeyZ", "progress", 1, undo=True)
    act("KeyA", "ending", 2, "done")
    if device == "desktop":
        act("KeyZ", "ending", 2, "done", undo=True)
    act("KeyR", "restart", 0)
    if device == "desktop":
        act("KeyZ", "restart", 0, undo=True)
    for shot in report["screenshots"]:
        shot["file"] = f'frame-{shot["step_index"]}.png'
    return report


def assess(*reports, prompt=REQUEST):
    findings = Findings()
    result = target_report(plan_for(prompt), reports[0]["device"], reports, findings=findings)
    return result, findings


@pytest.mark.parametrize("device", ["desktop", "mobile"])
def test_undo_keeps_progress_and_checks_all_requested_lockouts(device):
    report = play(device)
    assert assess(report)[0] is report


def test_a_key_does_not_prove_the_requested_button_works():
    result, findings = assess(play(), prompt="增加桌面 #undo 按钮，允许撤回。")
    assert result is None and findings.criterion({"undo"})[0] == "unverified"


def test_undo_availability_alone_is_not_earlier_game_progress():
    report = play()
    report["steps"][1]["check"].update(path="canUndo", previous=False, actual=True, value=True)
    result, findings = assess(report)
    assert result is None and findings.criterion({"undo"})[0] == "unverified"


@pytest.mark.parametrize("missing", ["x", "y"])
def test_requested_position_requires_a_full_coordinate_pair(missing):
    report = play()
    for step in report["steps"]:
        pos = dict(x=step["observation"]["state"]["count"], y=0)
        del pos[missing]
        step["observation"]["state"].update(pos)
    result, findings = assess(report, prompt="增加撤回并恢复位置和计数。")
    assert result is None and findings.criterion({"undo"})[0] == "unverified"


@pytest.mark.parametrize("key,wrong", [("score", 2), ("caption", "其他邮票"), ("count", 0), ("phase", "ready")])
def test_partial_reset_blocks_even_if_a_later_route_passed(key, wrong):
    report = play()
    later = deepcopy(report)
    later["id"] = "pt_again"
    report["steps"][3]["observation"]["state"][key] = wrong
    result, findings = assess(report, later)
    assert result is None and findings.criterion({"target"})[0] == "passed"
    status, defects = findings.criterion({"undo"})
    assert status == "failed" and key in defects[0]["detail"] and defects[0]["evidence"] == ["pt_route"]


def test_missing_item_does_not_mask_an_observed_score_failure():
    report = play()
    del report["steps"][1]["observation"]["state"]["caption"]
    report["steps"][3]["observation"]["state"]["score"] = 2
    result, findings = assess(report)
    status, defects = findings.criterion({"undo"})
    assert result is None and status == "failed" and "score" in defects[0]["detail"]


@pytest.mark.parametrize("case", [
    "label", "passive", "first", "missing_field", "no_capture", "no_assertion", "reload", "blocked",
    "repeat", "ending", "restart", "wrong_button", "wrong_id", "covered", "preview", "missing_input",
])
def test_missing_or_unrelated_inputs_cannot_substitute_for_undo(case):
    report = play("mobile" if case in {"wrong_button", "wrong_id", "covered"} else "desktop")
    steps = report["steps"]
    undo = steps[3]
    if case == "label":
        undo["action"].update(key="KeyR", label="撤回", purpose="core")
    elif case == "passive":
        undo["action"]["action"] = "inspect"
    elif case == "first":
        steps[1]["check"]["area"] = "start"
    elif case == "missing_field":
        del steps[1]["observation"]["state"]["caption"]
    elif case == "no_capture":
        report["screenshots"] = [s for s in report["screenshots"] if s["step_index"] != 3]
    elif case == "no_assertion":
        undo.pop("check")
    elif case == "reload":
        undo["reloaded"] = True
    elif case == "blocked":
        undo["blocked_input"] = dict(enabled=False)
    elif case in {"repeat", "ending", "restart"}:
        steps[{"repeat": 4, "ending": 6, "restart": 8}[case]]["action"]["action"] = "inspect"
    elif case == "wrong_button":
        undo["input_point"] = [101, 101]
    elif case == "wrong_id":
        undo["action"]["selector"] = "#other"
        for step in steps:
            step["observation"]["controls"][0]["id"] = "other"
    elif case == "covered":
        undo["observation"]["controls"][0].update(enabled=True, visible=True, interactable=False)
    elif case == "preview":
        report["evidence_scope"] = "preview"
    else:
        report["input_actions"] = []
    result, findings = assess(report)
    assert result is None and findings.criterion({"undo"})[0] == "unverified"


@pytest.mark.parametrize("index", [4, 6, 8])
def test_illegal_undo_must_not_change_score_even_if_the_asserted_counter_stays_equal(index):
    report = play()
    report["steps"][index]["observation"]["state"]["score"] += 1
    result, findings = assess(report)
    assert result is None and findings.criterion({"undo"})[0] == "failed"


@pytest.mark.parametrize("late", [False, True])
def test_failed_undo_assertion_is_attributed_only_when_measured(late):
    report = play()
    report.update(ok=False, input_timing=[dict(step=3, late_ms=200 if late else 0)])
    report["checks"][3].update(passed=False, actual=2, criterion_id="undo")
    findings = collect_findings({}, [report], [], report["revision"])
    assert target_report(plan_for(REQUEST), "desktop", [report], findings=findings) is None
    assert findings.criterion({"target"})[0] == "unverified"
    status, defects = findings.criterion({"undo"})
    assert status == ("unverified" if late else "failed")
    if not late:
        defect, = defects
        assert defect["step"] == 3 and defect["actual"] == 2 and defect["expected"] == 1
        assert defect["evidence"] == [report["id"]]


@pytest.mark.parametrize("failure", ["wrong_score", "bound_check", "missing"])
def test_submission_and_checkpoint_agree_on_undo(services, monkeypatch, failure):
    from ruojing.runtime import candidate_review, evolution

    svc = services(lambda *args: pytest.fail("no model calls"))
    pid = svc.storage.create_project("撤回", "web", "2d")["id"]
    revision = svc.storage.game_revision(pid)
    plan = dict(plan_for(REQUEST), devices=["desktop"])
    run = dict(id="run", project_id=pid, maker_plan=plan, acceptance=increment_contract(plan, REQUEST))
    report = dict(play(), revision=revision)
    reports = [report]
    if failure == "wrong_score":
        report["steps"][3]["observation"]["state"]["score"] = 2
    elif failure == "bound_check":
        failed = deepcopy(report)
        failed.update(id="pt_failure", ok=False)
        failed["checks"][3].update(passed=False, actual=2, criterion_id="undo")
        reports.insert(0, failed)
    else:
        report["steps"][3]["action"]["key"] = "KeyX"
    checks = {action: dict(revision=revision, ok=True) for action in ("validate", "run")}
    task = dict(id="task", playtests=reports, engine_checks=checks)
    monkeypatch.setattr(candidate_review, "_reports", lambda *args: (reports, reports, []))
    monkeypatch.setattr(evolution, "_production_reports", lambda *args, **kwargs: reports)
    decision, _ = candidate_review.verdict(svc.storage, run, task, revision)
    assert decision[0] == "incomplete" and not task["experience"]["passed"]
    statuses = {row["id"]: row["status"] for row in task["qa"]["acceptance_results"]}
    assert statuses["target"] == "passed"
    assert statuses["undo"] == ("unverified" if failure == "missing" else "failed")
    metrics = evolution.evaluate_single_agent_checkpoint(run, svc.storage, pid, task=task)
    assert metrics["coverage"]["criteria"] == statuses
    assert metrics["playtest_failed_count"] == int(failure != "missing")


def test_mobile_grid_catches_stale_position_and_accepts_the_repair(services):
    """Drive real play_game, archived captures, candidate feedback, and publication."""
    from conftest import call, reply
    from ruojing.delivery import current_delivery
    from test_candidate_review import edit, execute

    def prepare(svc, pid):
        page = svc.storage.read_game_file(pid, "index.html")
        svc.storage.write_game_file(pid, "index.html", page.replace(
            '</main>', '<button id="undo">撤回</button></main>'))
        script = svc.storage.read_game_file(pid, "src/main.js")
        svc.storage.write_game_file(pid, "src/main.js", "let last;\n" + script.replace(
            "x = nx;", "last = { x, y, moves }; x = nx;").replace(
            "phase = 'playing';", "last = null; phase = 'playing';"))

    def touch(selector, path, value, area="progress"):
        return dict(action="touch", selector=selector, label=selector, capture=selector == "#undo",
                    expect=dict(area=area, path=path, value=value,
                                criterion_id="undo" if selector == "#undo" else "target"))

    def route_call():
        return reply("", call("play_game", device="mobile", name="右移两次再退一步", steps=[
            touch("[data-action=start]", "phase", "playing", "start"),
            touch("[data-action=right]", "moves", 1), touch("[data-action=right]", "moves", 2),
            touch("#undo", "moves", 1)]))

    path = "src/main.js"
    before = "window.__ruojingInspect"
    handler = ("document.querySelector('#undo').onclick = () => { if (last) { "
               "moves = last.moves; last = null; render(); } };\n")
    actions = iter([reply("", call("read_file", path=path)), edit(before, handler + before, path),
                    route_call(), reply("已核对步数。"),
                    edit("moves = last.moves;", "({ x, y, moves } = last);", path),
                    route_call(), reply("已复测位置和步数。")])
    svc = services(lambda *_: next(actions, reply("提交复测结果。")))
    svc.settings.update({"llm": {"vision_model": ""}})
    run = execute(svc, "增加手机端 #undo 按钮的撤回功能，恢复原来的位置和步数。", prepare=prepare)
    task, = run["tasks"]
    assert run["status"] == "completed", (run.get("error"), task["diagnostics"])
    first, fixed = task["diagnostics"]["candidates"]
    issue = first["findings"][0]
    assert (issue["area"], issue["level"]) == ("undo", "P0")
    assert "x 不符，实际 2，预期 1" in issue["detail"]
    assert first["revision"] != fixed["revision"] and fixed["delivery_eligible"]
    assert current_delivery(svc.storage, run["project_id"])["accepted"]
