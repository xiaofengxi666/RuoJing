"""Exercise the maker handoff against real browser observations and archived reports."""
import asyncio
import json
import re
from copy import deepcopy

import pytest

from conftest import call, reply
from ruojing.benchmark import seed_game
from ruojing.delivery import current_delivery
from ruojing.runtime.candidate_review import verify_increment
from ruojing.runtime.team import Team

RENAME = '只把首页按钮“开始”改为“出发”，其他别动。'


def execute(svc, prompt, *, stage="refine", controls=None, prepare=None, **kwargs):
    project = svc.storage.create_project("星格", "web", "2d")
    if not svc.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    seed_game(svc.storage.game_dir(project["id"]), "base")

    if prepare:
        prepare(svc, project["id"])

    async def play():
        team = Team(svc)
        run = team.start(project["id"], prompt, mode="agent", creation_stage=stage, quality="high",
                         game_wiki_enabled=False, knowledge_enabled=False, **kwargs)
        if controls is not None:
            controls.update(id=run["id"], pid=project["id"], team=team)
        await team.active[run["id"]]
        return run

    return asyncio.run(play())


def edit(old, new, path="index.html"):
    return reply("", call("edit_file", path=path, edits=[dict(old=old, new=new)]))


def start_route(expected="playing"):
    return reply("", call("play_game", name="实测开局", device="desktop", steps=[
        dict(action="click", selector="[data-action=start]", label="开始", capture=True,
             expect=dict(area="start", value=expected))]))


def test_label_only_uses_core_tools_and_actual_capture(services):
    calls = []

    def script(messages, tools):
        calls.append(({t["function"]["name"] for t in tools}, messages[0]["content"]))
        if len(calls) == 1:
            return reply("", call("read_file", path="index.html"))
        if len(calls) == 2:
            return edit(">开始</button>", ">出发</button>")
        return reply("首页按钮已修改。")

    svc = services(script)
    run = execute(svc, RENAME)
    task, = run["tasks"]
    assert run["status"] == "completed", (run.get("error"), task["diagnostics"])
    assert run["maker_plan"]["scope"] == "edit"
    names, system = calls[0]
    assert {"read_file", "edit_file", "discover_tools", "play_game"} <= names
    assert not {"review_playtest", "engine_run", "generate_image", "record_video"} & names
    assert "Three.js" not in system and "GLB" not in system
    assert len(calls) == 3
    checks = [c["tool"] for c in task["diagnostics"]["free_checks"]]
    assert checks[:2] == ["engine_validate", "engine_run"]
    assert set(checks[2:]) == {"play_game"} and 2 <= len(checks[2:]) <= 4
    candidate, = task["diagnostics"]["candidates"]
    reports = task["experience"]["evidence"]
    assert candidate["evidence"] == [r["id"] for r in reports]
    assert all(candidate["revision"] == r["revision"] for r in reports)
    actions = [r for r in reports if r["input_actions"]]
    assert [(r["device"], r["input_actions"]) for r in actions] == [("desktop", ["click"]), ("mobile", ["touch"])]
    assert all(r["checks"][0]["previous"] == "menu" and r["checks"][0]["actual"] == "playing" for r in actions)
    assert candidate["status"] == "completed" and not candidate["findings"]
    pid = run["project_id"]
    assert current_delivery(svc.storage, pid)["accepted"]
    altered = deepcopy(task)
    altered["playtests"] = []
    assert verify_increment(svc.storage, run, altered)[0] == "incomplete"
    report = actions[-1]
    folder = svc.storage.project_dir(pid) / report["directory"]
    (folder / report["screenshots"][0]["file"]).write_bytes(b"replaced")
    assert not current_delivery(svc.storage, pid)["accepted"]
    assert verify_increment(svc.storage, run, task)[0] == "incomplete"


def test_failed_operation_returns_to_same_maker_and_only_new_version_is_accepted(services):
    turns = []

    def script(messages, tools):
        turns.append(messages)
        match len(turns):
            case 1:
                return reply("", call("read_file", path="src/main.js"))
            case 2:
                return edit("phase = 'playing'", "phase = 'broken'", "src/main.js")
            case 3 | 6:
                return start_route()
            case 5:
                return edit("phase = 'broken'", "phase = 'playing'", "src/main.js")
            case _:
                return reply("检查完了")

    svc = services(script)
    svc.settings.update({"llm": {"vision_model": ""}})
    run = execute(svc, "修复开始游戏的操作逻辑")
    task, = run["tasks"]
    assert run["status"] == "completed", (run.get("error"), task["diagnostics"])
    first, second = task["diagnostics"]["candidates"]
    assert first["revision"] != second["revision"]
    assert first["findings"][0]["level"] == "P0" and first["evidence"][0] in str(turns[4])
    assert "实际 broken" in str(turns[4])
    assert second["status"] == "completed" and not second["findings"]
    assert task["experience"]["evidence_ids"] == second["evidence"]
    assert "未获独立视觉复核" in run["summary"]


def test_mobile_review_only_receives_evidence_and_suggestions_do_not_block(services):
    actions = iter([reply("", call("read_file", path="index.html")), edit(">开始</button>", ">出发</button>")])
    reviews = []

    def script(messages, tools):
        if tools:
            return next(actions, reply("主创自评完美"))
        reviews.append(messages)
        return reply(json.dumps(dict(observations="按钮可见。", limitations="未检查声音。",
                     assessments=[dict(criterion_id="visual", status="passed", detail="按钮完整可见")],
                     issues=[dict(kind="suggestion", severity="minor", detail="偏好蓝色", frame="frame-00.png")])))

    svc = services(script)
    run = execute(svc, "修改手机按钮布局", stage="deliver", require_visual_review=True)
    task, = run["tasks"]
    assert run["status"] == "completed", (run.get("error"), task["diagnostics"])
    assert run["maker_plan"]["devices"] == ["mobile"]
    assert len(reviews) == 1 and "data:image/" in str(reviews[0]) and "主创自评完美" not in str(reviews[0])
    assert "偏好蓝色" in str(task["experience"]["suggestions"])
    assert task["diagnostics"]["candidates"][0]["findings"][0]["level"] == "P2"


def test_maker_directed_review_cannot_replace_independent_review(services):
    actions = iter([reply("", call("read_file", path="index.html")),
                    edit(">开始</button>", ">出发</button>"),
                    reply("", call("engine_validate"), call("engine_run")),
                    start_route()])
    reviews = []
    asked = False

    def script(messages, tools):
        nonlocal asked
        if not tools:
            reviews.append(messages)
            return reply(json.dumps(dict(observations="按钮可见。", limitations="仅核对画面。", issues=[],
                         assessments=[dict(criterion_id="visual", status="passed", detail="文字可见")])))
        if request := next(actions, None):
            return request
        if not asked:
            asked = True
            identity = re.search(r"pt_[0-9a-f]{32}", str(messages))[0]
            return reply("", call("review_playtest", evidence_id=identity, focus="主创只关注颜色"))
        return reply("交稿")

    svc = services(script)
    run = execute(svc, RENAME.replace("首页", "桌面首页"), stage="deliver", require_visual_review=True)
    assert run["status"] == "completed", run.get("error")
    assert len(reviews) == 2
    assert "主创只关注颜色" in str(reviews[0]) and "主创只关注颜色" not in str(reviews[1])
    report, = run["tasks"][0]["experience"]["evidence"]
    assert report["visual_review"]["review_context"]["independent"]
    checkpoints = run["champion"]["checkpoints"]
    directed, = [c for c in checkpoints if "review_playtest" in c["label"]]
    assert directed["metrics"]["coverage"]["criteria"]["visual"] == "unverified"
    assert checkpoints[-1]["metrics"]["coverage"]["criteria"]["visual"] == "passed"


def test_bad_build_never_launches_review_and_stops_after_two_repairs(services):
    calls = []
    reviews = []

    def script(messages, tools):
        if not tools:
            reviews.append(messages)
        calls.append(messages)
        if len(calls) == 1:
            return reply("", call("read_file", path="src/main.js"))
        if len(calls) % 2 == 0:
            return reply("", call("write_file", path="src/main.js", content=f"const broken{len(calls)} = ;"))
        return reply("已完成")

    svc = services(script)
    run = execute(svc, "修复手机操作逻辑", stage="deliver", require_visual_review=True)
    task, = run["tasks"]
    assert run["status"] == "incomplete" and not reviews
    assert task["termination_reason"] == "candidate_limit", (task.get("error"), task["diagnostics"])
    assert [c["tool"] for c in task["diagnostics"]["free_checks"]] == ["engine_validate"] * 3
    assert all(c["findings"][0]["level"] == "P0" for c in task["diagnostics"]["candidates"])
    assert not current_delivery(svc.storage, run["project_id"])["accepted"]


@pytest.mark.parametrize("stage,require_visual", [("deliver", True), ("prototype", False)])
def test_absent_required_review_or_missing_input_cannot_pass(services, stage, require_visual):
    actions = iter([reply("", call("read_file", path="index.html")), edit(">开始</button>", ">出发</button>"),
                    reply("", call("play_game", name="只看首屏", device="desktop",
                                   steps=[dict(action="inspect", label="画面", capture=True)]))])
    svc = services(lambda *_: next(actions, reply("完成")))
    svc.settings.update({"llm": {"vision_model": ""}})
    run = execute(svc, RENAME, stage=stage, require_visual_review=require_visual)
    task, = run["tasks"]
    assert run["status"] == "incomplete", run.get("error")
    candidate, = task["diagnostics"]["candidates"]
    assert candidate["findings"][0]["level"] == "unverified"
    assert ("评审" if require_visual else "输入") in candidate["detail"]
    assert not current_delivery(svc.storage, run["project_id"])["accepted"]


@pytest.mark.parametrize("check_again", [False, True])
def test_extra_edit_is_rejected_even_when_button_text_matches(services, check_again):
    controls = {}
    actions = [reply("", call("read_file", path="index.html")),
               edit(">开始</button>", ">出发</button>"),
               edit(">重开</button>", ">重新开始</button>")]

    def maker(messages, tools):
        if actions:
            return actions.pop(0)
        if check_again and not controls.get("checked"):
            controls["team"].steer(controls["id"], "再核对手机端能否开局。", "change")
            controls["checked"] = True
        return reply("只改了一个按钮")

    svc = services(maker)
    prompt = "只修改按钮『开始』为『出发』，其他别动。" if check_again else RENAME
    run = execute(svc, prompt, controls=controls)
    task, = run["tasks"]
    assert run["status"] == "incomplete", run["error"]
    assert run["maker_plan"]["replace_only"] == "开始"
    if check_again:
        assert "再核对手机端能否开局" in run["acceptance"]["goal"]
    candidate, = task["diagnostics"]["candidates"]
    assert candidate["findings"][0]["level"] == "P1"
    assert "指定文字替换以外" in task["error"] and "index.html" in task["error"]
    assert "只改了一个按钮" not in run["summary"]


def test_new_requirement_inside_review_needs_a_fresh_capture_on_same_revision(services):
    controls, reviews = {}, []
    actions = iter([reply("", call("read_file", path="index.html")), edit(">开始</button>", ">出发</button>")])

    def script(messages, tools):
        if tools:
            return next(actions, reply("交稿"))
        reviews.append(messages)
        if len(reviews) == 1:
            controls["team"].steer(controls["id"], "再核对手机按钮是否完整可见", "change")
        return reply(json.dumps(dict(observations="按钮完整。", issues=[], limitations="仅检查截图。")))

    svc = services(script)
    run = execute(svc, "修改手机按钮布局", controls=controls)
    task, = run["tasks"]
    assert run["status"] == "completed", run.get("error")
    assert len(reviews) == 2 and "再核对手机按钮" in str(reviews[-1])
    first, second = task["diagnostics"]["candidates"]
    assert first["revision"] == second["revision"] and first["contract_hash"] != second["contract_hash"]
    assert [first["status"], second["status"]] == ["superseded", "completed"]
    assert second["round"] == 1
    evidence, = task["experience"]["evidence"]
    assert evidence["contract_hash"] == second["contract_hash"]
    assert len(task["playtests"]) == 2


def test_parallel_baseline_and_independent_review_both_gate_delivery(services, monkeypatch):
    from ruojing.playtesting import PlayScenario
    from ruojing import project_baselines

    review_started = asyncio.Event()
    observed = []
    original = project_baselines.replay_baseline

    async def replay(ctx, baseline):
        assert ctx.verification_revision == ctx.services.storage.game_revision(ctx.project_id)
        await asyncio.wait_for(review_started.wait(), timeout=12)
        observed.append(ctx.verification_revision)
        return await original(ctx, baseline)

    def prepare(svc, pid):
        svc.storage.write_game_file(pid, "GDD.md", "主创笔记不应泄漏")
        version = svc.storage.history.capture(pid, kind="run_end", label="开始")
        scenario = PlayScenario(name="开始", device="mobile", steps=[dict(
            action="touch", selector="[data-action=start]", label="开始", expect=dict(area="start", value="playing"))])
        svc.storage.baselines.install_template(pid, version, [scenario])

    monkeypatch.setattr(project_baselines, "replay_baseline", replay)
    actions = iter([reply("", call("read_file", path="index.html")), edit(">开始</button>", ">出发</button>")])
    reviews = []

    def script(messages, tools):
        if tools:
            return next(actions, reply("提交本版"))
        reviews.append(messages)
        review_started.set()
        return reply(json.dumps(dict(observations="手机界面文字清楚。", limitations="不能核对声音。", issues=[])))

    svc = services(script)
    run = execute(svc, "修改手机界面布局", prepare=prepare)
    assert run["status"] == "completed", run["error"]
    assert len(reviews) == 1 and "主创笔记不应泄漏" not in str(reviews[0])
    candidate, = run["tasks"][0]["diagnostics"]["candidates"]
    assert observed == [candidate["revision"]]
    baseline, = run["baseline_results"].values()
    assert baseline["status"] == "passed" and baseline["revision"] == candidate["revision"]
    assert baseline["contract_hash"] == candidate["contract_hash"]
    pid = run["project_id"]
    assert current_delivery(svc.storage, pid)["accepted"]
    report = svc.storage.project_dir(pid) / "runtime" / "playtests" / baseline["evidence_id"] / "report.json"
    report.write_text("{}", encoding="utf-8")
    assert not current_delivery(svc.storage, pid)["accepted"]
    assert verify_increment(svc.storage, run, run["tasks"][0])[0] == "incomplete"


@pytest.mark.parametrize("problem", ["blank", "major", "unverified", "failed", "drift"])
def test_review_cannot_approve_broken_incomplete_or_changed_builds(services, problem):
    controls = {}
    actions = iter([reply("", call("read_file", path="index.html")),
                    edit("</body>", "<style>body{display:none}</style></body>") if problem == "blank"
                    else edit(">开始</button>", ">出发</button>")])
    reviews = []

    def script(messages, tools):
        if tools:
            return next(actions, reply("我认为可以交付"))
        reviews.append(messages)
        issues = []
        if problem == "major":
            issues.append(dict(severity="major", kind="defect", frame="frame-00.png", detail="按钮被标题遮住"))
        if problem == "drift":
            svc.storage.write_game_file(controls["pid"], "style.css", "body { color: red }")
        status = problem if problem in {"unverified", "failed"} else "passed"
        return reply(json.dumps(dict(observations="按钮可见。", limitations="仅检查截图。", issues=issues,
                     assessments=[dict(criterion_id="visual", status=status, detail="核对可见性")])))

    svc = services(script)
    run = execute(svc, "修改手机按钮布局", stage="deliver", controls=controls, require_visual_review=True)
    task, = run["tasks"]
    assert run["status"] == "incomplete", (run.get("error"), task["diagnostics"])
    assert not current_delivery(svc.storage, run["project_id"])["accepted"]
    assert "我认为可以交付" not in run["summary"]
    candidate, = task["diagnostics"]["candidates"]
    if problem == "drift":
        assert candidate["status"] == "stale"
    else:
        assert candidate["findings"][0]["level"] == dict(blank="P0", major="P1", failed="P1", unverified="unverified")[problem]
        final = run["champion"]["checkpoints"][-1]["metrics"]
        visual = next(row for row in task["qa"]["acceptance_results"] if row["id"] == "visual")
        assert final["coverage"]["criteria"]["visual"] == visual["status"]
    if problem == "major":
        assert "frame-00.png" in candidate["detail"] and "遮住" in candidate["detail"]
    if problem == "blank":
        assert not reviews and "纯色" in candidate["detail"]
    else:
        assert len(reviews) == 1


def test_specialist_routes_and_explicit_skills_are_preserved():
    from ruojing.runtime.maker_scope import select_plan
    from ruojing.runtime.web_creation import filter_auto_skills

    project = dict(engine="web", dimension="2d")
    run = dict(prompt=RENAME, creation_stage="refine", runtime="native", mode="agent",
               harness_id="default", production_route="engine")
    for change in (dict(mode="team"), dict(mode="expert"), dict(runtime="codex_cli"), dict(purpose="verification"),
                   dict(harness_id="custom"), dict(prompt="优化 GLB 资产"), dict(prompt="只修改 README"),
                   dict(prompt="不要运行，只改按钮文案"), dict(prompt="分析首页布局，不修改工程")):
        assert select_plan(project, {**run, **change}) is None
    assert select_plan(project, {**run, "prompt": "调整移动速度"})["scope"] == "iteration"
    assert select_plan(project, {**run, "prompt": "修改移动端布局"})["devices"] == ["mobile"]
    assert select_plan(project, {**run, "prompt": "调整双端操作"})["devices"] == ["desktop", "mobile"]
    snapshot = dict(skills=[dict(id="game-modeling", builtin=True), dict(id="game-qa", builtin=True),
                            dict(id="project-styles", builtin=False)])
    filtered = filter_auto_skills(snapshot, run, dict(skill_ids=["game-qa"]))
    assert [s["id"] for s in filtered["skills"]] == ["game-qa", "project-styles"]
    assert len(snapshot["skills"]) == 3


def test_route_uses_requested_change_and_keeps_regression_requirements_separate():
    from ruojing.benchmark import suite
    from ruojing.runtime.maker_scope import select_plan

    spec = suite()
    run = dict(creation_stage="refine", runtime="native", mode="agent", harness_id="default", production_route="engine")
    plans = {case["id"]: select_plan(dict(engine="web", dimension="2d"),
             dict(run, prompt=case["prompt"] + "\n固定验收规格：\n" + spec["contract"])) for case in spec["cases"]}
    assert plans["fix-mobile-layout"]["scope"] == "edit"
    assert plans["fix-mobile-layout"]["devices"] == ["mobile"]
    assert plans["fix-restart"]["area"] == "restart"
    assert plans["add-pause"]["scope"] == "iteration" and not plans["add-pause"]["area"]


def test_evidence_ids_alone_do_not_renew_a_repair():
    from ruojing.runtime.review_findings import Findings
    from ruojing.runtime.candidate_review import blocker_signature

    findings = Findings()
    findings.add("visual", "P2", "文字被遮住", "frame-1")
    findings.add("visual", "P1", "文字被遮住", "frame-2")
    assert findings.ordered() == [dict(area="visual", level="P1", detail="文字被遮住", evidence=["frame-1", "frame-2"])]
    before = blocker_signature(dict(findings=findings.ordered()), "")
    findings.add("visual", "P1", "文字被遮住", "frame-3")
    assert blocker_signature(dict(findings=findings.ordered()), "") == before


def test_restart_needs_an_actual_restart_check_but_retest_can_use_same_snapshot(services):
    turns = []

    def script(messages, tools):
        turns.append(messages)
        if len(turns) == 1:
            return start_route()
        if len(turns) == 3:
            return reply("", call("play_game", name="计步后重开", device="desktop", steps=[
                dict(action="click", selector="[data-action=start]", label="开局"),
                dict(action="key", key="ArrowRight", label="移动", expect=dict(area="controls", path="moves", value=1)),
                dict(action="click", selector="[data-action=restart]", label="重开", capture=True,
                     expect=dict(area="restart", path="moves", value=0))]))
        return reply("核对完成")

    svc = services(script)
    svc.settings.update({"llm": {"vision_model": ""}})
    run = execute(svc, "修复重开时步数未归零的问题")
    task, = run["tasks"]
    assert run["status"] == "completed", (run["error"], task["diagnostics"])
    assert "expect.area=restart" in str(turns[2])
    candidate, = task["diagnostics"]["candidates"]
    assert len(candidate["evidence"]) == 2 and candidate["round"] == 1
    assert [c["tool"] for c in task["diagnostics"]["free_checks"]] == ["engine_validate", "engine_run"]


def test_prototype_requires_an_observable_change_after_input(services):
    turns = []

    def script(messages, tools):
        turns.append(messages)
        if len(turns) == 1:
            return reply("", call("play_game", name="计数不变", device="desktop", steps=[
                dict(action="click", selector="[data-action=start]", label="开局", capture=True,
                     expect=dict(area="start", path="moves", value=0))]))
        if len(turns) == 3:
            return start_route()
        return reply("交稿")

    svc = services(script)
    svc.settings.update({"llm": {"vision_model": ""}})
    run = execute(svc, "制作开局原型", stage="prototype")
    assert run["status"] == "completed", run.get("error")
    assert "状态变化" in str(turns[2])
    first, second = run["tasks"][0]["playtests"]
    assert first["ok"] and second["ok"]
    assert first["checks"][0]["previous"] == first["checks"][0]["actual"] == 0


def test_empty_claim_does_not_create_a_delivery(services):
    svc = services(lambda *_: reply("已经改好了"))
    run = execute(svc, RENAME)
    assert run["status"] == "incomplete"
    assert "已经改好了" not in run["summary"]
    assert not current_delivery(svc.storage, run["project_id"])["accepted"]


@pytest.mark.parametrize("on_demand", [False, True])
def test_advanced_play_parameters_load_on_demand_and_do_not_modify_registry(services, on_demand):
    from ruojing.runtime.tools import registry

    schemas = []

    def script(messages, tools):
        schemas.append(next(t["function"]["parameters"] for t in tools if t["function"]["name"] == "play_game"))
        if len(schemas) == 1:
            return reply("", call("discover_tools", query="play_game"))
        return reply("尚未修改")

    svc = services(script)
    svc.settings.update({"agent": {"on_demand_tools": on_demand}})
    original = registry.specs(["play_game"])
    execute(svc, RENAME)
    first, full = schemas
    assert {"name", "device", "steps", "seed"} <= set(first["properties"])
    assert "at_ms" in first["properties"]["steps"]["items"]["properties"]
    assert set(full["properties"]) - set(first["properties"]) == {"audio_check", "record", "visual_setup", "standalone"}
    assert registry.specs(["play_game"]) == original
