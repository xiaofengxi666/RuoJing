import asyncio
import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import reply
from ruojing import web_quality_benchmark as benchmark
from ruojing.benchmark import save
from ruojing.playtest_assets import read_json
from ruojing.playtesting import PlayScenario
from ruojing.quality_routes import DEVICES, ROUTE_FILE, requested_routes, route_specs
from ruojing.runtime.agent_delivery import game_contract, route_findings, verify_agent_delivery
from ruojing.runtime.route_verification import check_saved_routes
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext
from ruojing.tools import playtest


CASES = read_json(benchmark.SUITE)["cases"]
DIRECTIONAL = [case for case in CASES if case["relation"] != "different"]


def test_public_contract_round_trips_all_cases():
    assert len(CASES) == 10 and len(DIRECTIONAL) == 6
    for case in CASES:
        requirement = requested_routes(benchmark.case_prompt(case, seed=442))
        assert requirement["seed"] == 442
        assert requirement["wait_turn"] == case.get("wait_turn", False)
        for field in ("metric", "relation", "delivery_routes"):
            assert requirement.get(field) == case.get(field)
    assert requested_routes('玩法验收契约: {"metric":"score.total"}\r\n')["relation"] == "different"


@pytest.mark.parametrize("declaration", [
    '{', '{}', '{"metric":"x","relation":"at_least"}', '{"metric":"x","seed":true}',
    '{"metric":"x","unknown":false}', '{"metric":"x","delivery_routes":{"A":"same","B":"same"}}',
    '{"metric":"x"}\n玩法验收契约：{"metric":"y"}',
])
def test_invalid_contract_never_falls_back_to_free_text(declaration):
    with pytest.raises(ValueError, match="玩法验收契约"):
        requested_routes("桌面手机 A/B 路线\n玩法验收契约：" + declaration)


def test_contract_is_bound_before_creation_and_survives_a_retry(services, monkeypatch):
    service = services(lambda *_: reply("完成"))
    team = Team(service)
    pid = service.storage.create_project("验收续接", "web", "2d")["id"]
    with pytest.raises(ValueError, match="玩法验收契约"):
        team.start(pid, "制作完整游戏\n玩法验收契约：{", mode="agent")
    assert not team.runs and service.storage.run_index.latest_delivery(pid) is None
    prompt = '制作一款完整游戏\n玩法验收契约：{"metric":"score","relation":"greater","seed":42}'

    async def missing_routes(agent, requirement, *, final):
        if final:
            return "incomplete", "缺少保存路线"

    async def create(request):
        run = team.start(pid, request, mode="agent", creation_stage="deliver", quality="low")
        await team.active[run["id"]]
        return run

    monkeypatch.setattr("ruojing.runtime.route_verification.check_saved_routes", missing_routes)
    original = asyncio.run(create(prompt))
    retry = asyncio.run(create("请继续制作。"))
    assert retry["acceptance"] == original["acceptance"]
    gameplay = next(item for item in retry["acceptance"]["criteria"] if item["id"] == "gameplay")
    assert "A > B" in gameplay["procedure"] and "seed=42" in gameplay["procedure"]
    assert retry["game_production"]["choice_routes"] == requested_routes(prompt)
    updated = asyncio.run(create('重新验收\n玩法验收契约：{"metric":"score","relation":"less"}'))
    gameplay = next(item for item in updated["acceptance"]["criteria"] if item["id"] == "gameplay")
    assert "A < B" in gameplay["procedure"] and "A > B" not in gameplay["procedure"]
    assert updated["game_production"]["choice_routes"]["relation"] == "less"


def manifest(metric, devices=DEVICES):
    def steps(device, branch):
        return [dict(action="click" if device == "desktop" else "touch", selector="#" + branch + area,
                     label="choice-result" if area == "progress" else area, capture=area == "progress",
                     expect=dict(area=area, path=metric if area == "progress" else "phase", operator="changed"))
                for area in ("start", "controls", "progress", "ending", "restart")]

    return {device: {branch: steps(device, branch) for branch in ("A", "B")} for device in devices}


def observation(scenario, value, *, route=None):
    checks, steps = [], []
    for index, step in enumerate(scenario.steps):
        actual = value if step.label == "choice-result" else step.label
        if route and step.label == "choice-result":
            actual = 1
        check = dict(**step.expect.model_dump(), step=index, label=step.label, passed=True, actual=actual)
        checks.append(check)
        state = dict(delivered=True, route=route, deliveryTime=value) if step.label == "ending" else {}
        steps.append(dict(index=index, action=step.model_dump(), observation=dict(state=state), check=check))
    return dict(name=scenario.name, device=scenario.device, entry="index.html", ok=True, errors=[],
                checks=checks, steps=steps, input_actions=[scenario.steps[0].action],
                screenshots=[dict(label="choice-result", step_index=2, file="frame.png")])


@pytest.mark.parametrize("case", DIRECTIONAL, ids=lambda case: case["id"])
def test_runtime_and_independent_replay_enforce_both_directions(tmp_path, monkeypatch, case):
    game = tmp_path / "game"
    game.mkdir()
    save(game / ROUTE_FILE, manifest(case["metric"]))
    requirement = requested_routes(benchmark.case_prompt(case))
    routes = route_specs(game, requirement, requirement["seed"])
    correct = (2, 1) if case["relation"] == "greater" else (1, 2)

    async def browser(_browser, _game, _target, scenario, **options):
        branch = scenario.name[-1]
        pair = mobile if scenario.device == "mobile" else correct
        return observation(scenario, pair[0 if branch == "A" else 1], route=case.get("delivery_routes", {}).get(branch))

    monkeypatch.setattr(benchmark, "run_scenario", browser)
    for index, mobile in enumerate((correct, correct[::-1], (1, 1), (True, 2))):
        folder = tmp_path / str(index)
        result = asyncio.run(benchmark.replay(game, folder, "fixture", case, 123))
        records = [read_json(folder / file) for file in result["evidence"].values()]
        choices, problems = route_findings(routes, records, requirement)
        assert result["gates"]["choice"] == (not problems) == (index == 0)
        assert [choices["desktop-A"], choices["desktop-B"]] == list(correct)
        if index:
            assert all("mobile" in problem for problem in problems)
        else:
            records[0]["screenshots"][0]["step_index"] = 1
            assert any("截图" in problem for problem in route_findings(routes, records, requirement)[1])


@pytest.fixture
def maker(services, scripted_playtesting, monkeypatch):
    service = services(lambda *_: pytest.fail("自动回放不应请求模型"))
    project = service.storage.create_project("送达证据", "web", "2d")
    pid = project["id"]
    service.ensure_scaffold(pid)
    case = next(item for item in CASES if item.get("delivery_routes"))
    prompt = benchmark.case_prompt(case)
    policy = dict(choice_routes=requested_routes(prompt), mode="agent", gates=[], silent=True, capabilities={})
    ctx = ToolContext(service, pid, run_id="run_routes", task_id="task_routes", state=dict(
        acceptance=game_contract(project, dict(mode="agent", prompt=prompt)), agent_game_gate=True,
        game_production=policy, engine_checks={}))
    agent = SimpleNamespace(ctx=ctx, execution=dict(step=1), result=SimpleNamespace(artifacts=[], diagnostics={}),
                            max_task_seconds=120, _elapsed=lambda: 0,
                            _history=[], _checkpoint=lambda: None, _has_steering=lambda **kwargs: False,
                            game=service.storage.game_dir(pid), calls=[], wrong_branch=False)

    async def browser(browser, game, folder, scenario, **options):
        result = await scripted_playtesting(browser, game, folder, scenario, **options)
        branch = scenario.name[-1]
        route = "safe" if agent.wrong_branch else case["delivery_routes"][branch]
        result.update(observation(scenario, 15 if branch == "A" else 18, route=route))
        return result

    async def execute(request, key):
        assert request.name == "play_game"
        scenario = PlayScenario.model_validate_json(request.arguments)
        agent.calls.append(scenario.name)
        return True, await playtest.play_game(replace(ctx, active_call_key=key), scenario)

    def check(final=False):
        revision = service.storage.game_revision(pid)
        ctx.state["engine_checks"] = {action: dict(ok=True, revision=revision) for action in ("validate", "run")}
        return asyncio.run(check_saved_routes(agent, policy["choice_routes"], final=final))

    monkeypatch.setattr(playtest, "run_scenario", browser)
    agent._call = execute
    agent.check = check
    save(agent.game / ROUTE_FILE, manifest(case["metric"]))
    return agent


def test_saved_climax_warns_early_and_cannot_be_replaced_by_an_extra_playtest(maker):
    from ruojing.game_production import production_results

    template = Path(__file__).resolve().parents[1] / "ruojing/game_starters/tpl_00000000100e/game"
    for filename in ("game-design.json", "tuning.json", "PLAN.md"):
        (maker.game / filename).write_bytes((template / filename).read_bytes())
    design = read_json(maker.game / "game-design.json")
    expected = design["climax_label"]
    policy = maker.ctx.state["game_production"]
    policy["gates"] = ["tuning", "design"]
    saved = manifest("deliveryTime")
    for device in DEVICES:
        saved[device]["A"][1].update(purpose="climax", label="收齐冲旗", capture=True)
        saved[device]["B"][1].update(purpose="climax", label=expected, capture=True)
    save(maker.game / ROUTE_FILE, saved)
    maker.check()
    feedback = maker._history[-1]["content"]
    assert "收齐冲旗" in feedback and expected in feedback and "另录试玩不能替代" in feedback
    assert len(maker.calls) == 4

    def report(scenario):
        record = observation(scenario, 15)
        record["scenario"] = scenario.model_dump()
        record["checks"].extend(dict(check_id=item["check_id"], passed=True) for item in design["failure_conditions"])
        record["screenshots"] = [dict(step_index=1, label=scenario.steps[1].label, blank_canvas=False)]
        return record

    routes = route_specs(maker.game, policy["choice_routes"], 123)
    extra = routes["desktop-B"].model_copy(update={"name": "desktop-A"})
    reports = [report(routes["desktop-A"]), report(routes["desktop-B"]), report(extra)]
    _, failed = production_results(maker.game, policy, reports, "r")
    assert failed["status"] == "failed" and "实测 climax 标签：收齐冲旗" in failed["detail"]
    _, ordinary = production_results(maker.game, dict(policy, choice_routes=None), reports, "r")
    assert ordinary["status"] == "passed"
    saved["desktop"]["A"][1]["label"] = expected
    save(maker.game / ROUTE_FILE, saved)
    fixed = route_specs(maker.game, policy["choice_routes"], 123)["desktop-A"]
    _, passed = production_results(maker.game, policy, [report(fixed)], "r")
    assert passed["status"] == "passed"


def test_delivery_reuses_verified_reports_and_replaces_only_invalid_evidence(maker):
    maker.ctx.state["used_playtest_pages"] = 4
    maker.check()
    assert maker.calls == ["desktop-A", "desktop-B"]
    assert "desktop-A=15" in maker._history[-1]["content"]
    assert maker._history[-1]["_provenance"] == "runtime"
    assert maker.check(final=True) == ("completed", "")
    log = maker.result.diagnostics["route_evidence"][-1]
    assert log["reused"] == ["desktop-A", "desktop-B"] and log["replayed"] == ["mobile-A", "mobile-B"]
    entries = list(maker.ctx.state["playtests"].values())
    assert all("steps" not in entry for entry in entries)
    project = maker.ctx.services.storage.project_dir(maker.ctx.project_id)
    (project / entries[0]["directory"] / "frame.png").write_bytes(b"changed")
    assert maker.check(final=True) == ("completed", "")
    assert maker.calls[4:] == ["desktop-A"]
    for entry, field in zip(entries[1:], ("run_id", "contract_hash", "revision")):
        entry[field] = "other"
    assert maker.check(final=True) == ("completed", "")
    assert maker.calls[5:] == ["desktop-B", "mobile-A", "mobile-B"]
    assert maker.ctx.state["used_playtest_pages"] == 12


def test_repaired_choice_gets_one_same_input_preview_before_delivery(maker):
    maker.wrong_branch = True
    maker.check()
    assert len(maker.calls) == 4 and "修正玩法规则" in maker._history[-1]["content"]
    maker.check()
    changed = manifest("deliveryTime")
    changed["desktop"]["A"][0]["selector"] = "#other"
    save(maker.game / ROUTE_FILE, changed)
    maker.check()
    assert len(maker.calls) == 4
    maker.wrong_branch = False
    (maker.game / "rules.js").write_text("const cost = 2;", encoding="utf-8")
    maker.check()
    assert len(maker.calls) == 4 and "跳过原路复验" in maker._history[-1]["content"]
    save(maker.game / ROUTE_FILE, manifest("deliveryTime"))
    maker.check()
    evidence = maker.result.diagnostics["route_evidence"]
    assert evidence[0]["first_failure"]["relation_failed"] is False
    assert evidence[-1]["recheck"]["previous"] == evidence[0]["revision"]
    assert evidence[-1]["recheck"]["status"] == "passed"
    assert maker.calls[4:] == ["desktop-A", "desktop-B"]
    maker.check()
    assert len(maker.calls) == 6 and maker.check(final=True) == ("completed", "")
    assert maker.calls[6:] == ["mobile-A", "mobile-B"]


def test_saved_asset_binding_warns_about_unmarked_choice_not_adjacent_core(maker):
    from ruojing.game_production import saved_asset_hint

    policy = maker.ctx.state["game_production"]
    policy["gates"] = ["assets"]
    slot = dict(id="skater", priority="P0", kind="image", path="skater.svg", source="original",
                license="original", check_id="cross", gameplay_label="controls")
    save(maker.game / "game-assets.json", dict(version=1, slots=[slot]))
    saved = manifest("deliveryTime")
    for pair in saved.values():
        pair["A"][1]["purpose"] = "core"
        pair["A"][2]["expect"]["check_id"] = "cross"
    save(maker.game / ROUTE_FILE, saved)
    maker.check()
    assert "skater 绑定的 A 路线步骤「choice-result」" in maker._history[-1]["content"]
    for pair in saved.values():
        pair["A"][2]["purpose"] = "peak"
    save(maker.game / ROUTE_FILE, saved)
    assert not saved_asset_hint(maker.game, route_specs(maker.game, policy["choice_routes"], 123))


@pytest.mark.parametrize("outcome", ["pass", "low", "short", "unknown", "missing", "denied"])
def test_final_visual_reviews_only_missing_current_primary_routes(maker, monkeypatch, outcome):
    from ruojing.game_production import RUBRIC

    ctx = maker.ctx
    ctx.state["game_production"]["gates"] = ["visual"]
    saved = manifest("deliveryTime")
    for pair in saved.values():
        pair["A"][2]["purpose"] = "core"
    save(maker.game / ROUTE_FILE, saved)
    reviews = []
    original = maker._call
    maker._call_scope = lambda: [] if outcome == "denied" else ["review_playtest"]

    async def vision(messages, **options):
        assert any(part["type"] == "image_url" for part in messages[0]["content"])
        scores = {name: dict(score=2, frame="frame.png", reason="角色及操作清晰") for name in RUBRIC}
        if outcome == "missing" and reviews[-1] == "mobile-A":
            return reply("{}")
        if outcome == "low" and reviews[-1] == "mobile-A":
            scores["assets"].update(score=0, region=dict(x=.1, y=.2, width=.2, height=.2))
        if outcome == "short" and reviews[-1] == "mobile-A":
            for key in ("layout", "assets", "feedback"):
                scores[key].update(score=1, region=dict(x=.1, y=.2, width=.2, height=.2))
        if outcome == "unknown" and reviews[-1] == "mobile-A":
            scores["layout"]["score"] = None
        return reply(json.dumps(dict(observations="双端成品", issues=[], limitations="静态截图",
                                     production_rubric=scores)))

    async def execute(request, key):
        if request.name != "review_playtest":
            return await original(request, key)
        args = playtest.VisualReviewArgs.model_validate_json(request.arguments)
        entry = ctx.state["playtests"][args.evidence_id]
        assert entry["revision"] == ctx.services.storage.game_revision(ctx.project_id)
        reviews.append(entry["name"])
        return True, await playtest.review_playtest(replace(ctx, active_call_key=key, active_tool=request.name), args)

    monkeypatch.setattr(ctx.services.model, "chat", vision)
    maker._call = execute
    maker.check()
    assert not reviews
    status, detail = maker.check(final=True)
    assert (status == "completed") == (outcome == "pass"), detail
    assert reviews == ([] if outcome == "denied" else ["desktop-A", "mobile-A"])
    if outcome == "low":
        assert "mobile 视觉 8/10" in detail and "assets（0/2）" in detail
    if outcome == "short":
        assert "mobile 视觉 7/10" in detail and "frame.png" in detail
    if outcome == "unknown":
        assert "mobile 视觉证据不足：layout" in detail
    if outcome == "missing":
        assert "mobile 缺少当前版本的局内视觉量表" in detail
    assert maker.check(final=True)[0] == status
    assert len(reviews) == (0 if outcome == "denied" else 2)
    if outcome == "pass":
        maker.execution.pop("route_visual_attempts")
        assert maker.check(final=True)[0] == "completed" and len(reviews) == 2
        (maker.game / "rules.js").write_text("const limit = 10;", "utf-8")
        assert maker.check(final=True)[0] == "completed" and len(reviews) == 4


def test_automatic_review_reuses_other_route_rubric_and_charges_only_verification(maker, monkeypatch, tmp_path):
    from ruojing.game_production import RUBRIC
    from ruojing.runtime.agent import Agent
    from ruojing.runtime.budget import RunTokenBudget
    from ruojing.runtime.roles import Role
    from ruojing.runtime.tools import registry

    ctx = maker.ctx
    ctx.state["game_production"]["gates"] = ["visual"]
    saved = manifest("deliveryTime")
    for pair in saved.values():
        pair["A"][2]["purpose"] = pair["B"][2]["purpose"] = "core"
    save(maker.game / ROUTE_FILE, saved)
    maker.check()
    desktop = next(row for row in ctx.state["playtests"].values() if row["name"] == "desktop-B")
    ctx.state["single_agent"] = True
    ctx.role = "agent"
    ctx.budget_phase = "repair"
    ctx.token_budget = RunTokenBudget(tmp_path, 100000, verification_reserve=.2, repair_reserve=.2)

    async def model(messages, tools=None, **kwargs):
        if not isinstance(messages[0]["content"], list):
            return reply("提交当前版本")
        rubric = {key: dict(score=2, frame="frame.png", reason="主体清晰") for key in RUBRIC}
        return reply(json.dumps(dict(observations="已复看", issues=[], limitations="静态截图", production_rubric=rubric)))

    async def deliver():
        await playtest.review_playtest(replace(ctx, active_tool="review_playtest", active_call_key="manual"),
                                       playtest.VisualReviewArgs(evidence_id=desktop["id"], focus="桌面局内画面"))
        agent = Agent(Role("agent", "制作", "制作", "", ["play_game", "review_playtest"]),
                      ctx.services.model, registry, ctx, system="验收当前版本")
        return await agent.run("收尾")

    monkeypatch.setattr(ctx.services.model, "chat", model)
    result = asyncio.run(deliver())
    assert result.status == "completed", result.text
    assert set(result.diagnostics["route_evidence"][-1]["visual_attempts"]) == {"mobile"}
    assert ctx.budget_phase == "repair"
    # The desktop review is manual and mobile is automatic. Only the maker reply spends repair.
    assert [row["phase"] for row in ctx.token_budget.data["entries"]] == ["verify", "repair", "verify"]
    assert ctx.token_budget.snapshot()["phase_used"] == dict(build=0, repair=15, verify=30)
    assert all(not row.get("verified_review") for row in ctx.token_budget.data["entries"])


@pytest.mark.parametrize("outcome", ["better", "tie", "regression", "failed_engine", "drift", "no_pages", "tokens",
                                    "permission", "invalid", "perfect", "unchanged", "outside", "baseline", "failed_baseline", "burst",
                                    "plain", "concurrent", "model_error", "clipped", "small_touch"])
def test_polish_after_delivery_uses_only_verified_isolated_improvements(maker, monkeypatch, tmp_path, outcome):
    from PIL import Image

    from ruojing.game_production import RUBRIC
    from ruojing.runtime.agent import Agent
    from ruojing.runtime.agent_delivery import verify_session_delivery
    from ruojing.runtime.budget import RunTokenBudget
    from ruojing.runtime.roles import Role
    from ruojing.runtime.tools import registry
    from ruojing.runtime.visual_polish import TOOLS, polish_delivery

    ctx = maker.ctx
    store = ctx.services.storage
    ctx.role = "agent"
    ctx.state["single_agent"] = True
    policy = ctx.state["game_production"]
    policy.update(gates=["visual"], playtest_polish=True, delivery_polish=True)
    saved = manifest("deliveryTime")
    for pair in saved.values():
        pair["A"][2]["purpose"] = "core"
    save(maker.game / ROUTE_FILE, saved)
    original = "#hud { font-size:13px; }"
    (maker.game / "style.css").write_text(original, "utf-8")
    initial_revision = store.game_revision(ctx.project_id)
    original_browser = playtest.run_scenario
    browser_calls, reviews, edits = [], [], []

    async def browser(engine, game, folder, scenario, **options):
        trial = game != maker.game
        browser_calls.append((scenario.name, trial))
        record = await original_browser(engine, game, folder, scenario, **options)
        if outcome == "outside":
            image = Image.new("RGB", (100, 100), "navy")
            if trial:
                image.putpixel((90, 90), (255, 255, 255))
            image.save(folder / "frame.png")
        elif trial and outcome != "unchanged":
            Image.new("RGB", (1, 1), "blue").save(folder / "frame.png")
        if outcome == "burst" and scenario.name.endswith("-A"):
            for index in range(8):
                name = "burst.png" if index == 7 else f"extra-{index}.png"
                Image.new("RGB", (1, 1), "gray").save(folder / name)
                record["screenshots"].append(dict(file=name, step_index=2, label=name,
                                                  sequence=[dict(file="extra-0.png")] if index == 7 else []))
        if scenario.name == "baseline-A" and outcome == "failed_baseline":
            record["ok"] = False
        record.update(initial=dict(state=dict(phase="menu")), capture_environment=dict(width=390, height=844, seed=scenario.seed))
        if scenario.device == "mobile":
            record["initial"]["controls"] = [dict(id="start", visible=True, interactable=True,
                                                width=32 if trial and outcome == "small_touch" else 48,
                                                height=48, clipped=trial and outcome == "clipped")]
        for step in record["steps"]:
            state = step["observation"]["state"]
            state["phase"] = step["action"]["label"]
            state.setdefault("deliveryTime", 1)
            if trial and outcome == "drift":
                state["phase"] = "changed"
        return record

    async def build(pid, action, *args, **kwargs):
        assert store.game_dir(pid) != maker.game
        assert (maker.game / "style.css").read_text("utf-8") == original
        return dict(ok=outcome != "failed_engine", action=action)

    async def model(messages, tools=None, **kwargs):
        content = messages[0]["content"]
        trial = store.game_dir(ctx.project_id) != maker.game
        if not isinstance(content, list):
            if not trial:
                return reply("交付当前作品")
            edits.append(content)
            assert "font-size:13px" in content and "layout" in content
            if outcome == "invalid":
                return reply("not-json")
            if outcome == "model_error":
                raise RuntimeError("精修模型不可用")
            return reply(json.dumps(dict(edits=[dict(old="font-size:13px", new="font-size:16px")])))
        device = "desktop" if len(reviews) % 2 == 0 else "mobile"
        reviews.append((device, trial))
        if outcome == "concurrent" and trial and device == "mobile":
            (maker.game / "style.css").write_text("#hud { font-size:20px; }", "utf-8")
        rubric = {key: dict(score=2, frame="frame.png", reason="主体清晰") for key in RUBRIC}
        weak = device == "mobile" and outcome != "perfect" and (not trial or outcome == "tie")
        if weak or device == "desktop" and trial and outcome == "regression":
            rubric["layout"].update(score=1, region=dict(x=.1, y=.2, width=.2, height=.2))
        return reply(json.dumps(dict(observations="实机", issues=[], limitations="截图", production_rubric=rubric)))

    monkeypatch.setattr(playtest, "run_scenario", browser)
    monkeypatch.setattr(ctx.services, "build", build)
    monkeypatch.setattr(ctx.services.model, "chat", model)
    maker.check()
    if outcome == "plain":
        policy.pop("choice_routes")
        for entry in ctx.state["playtests"].values():
            if entry["name"].endswith("-A"):
                args = playtest.VisualReviewArgs(evidence_id=entry["id"], focus="局内视觉")
                asyncio.run(playtest.review_playtest(ctx, args))
    if outcome == "concurrent":
        policy["delivery_polish"] = False
    published = {}
    if outcome in ("baseline", "failed_baseline"):
        async def check_original(revision, ready):
            assert revision == initial_revision and ready()

        ctx.check_baselines = check_original
        ctx.publish_baselines = published.update
        scenario = next(iter(ctx.state["playtests"].values()))["scenario"]
        ctx.state["project_baselines"] = [dict(id="original", revision=1, evidence_id="old",
                                               scenario={**scenario, "name": "baseline-A"})]
    if outcome == "no_pages":
        ctx.state["used_playtest_pages"] = 10
    ctx.token_budget = RunTokenBudget(tmp_path, 32000 if outcome == "tokens" else 150000)
    allowed = sorted(TOOLS - ({"edit_file"} if outcome == "permission" else set()))
    agent = Agent(Role("agent", "制作", "制作", "", allowed), ctx.services.model, registry, ctx, system="交付当前版本")
    result = asyncio.run(agent.run("交付"))
    assert result.status == "completed", result.text
    if outcome == "concurrent":
        assert "visual_polish" not in result.diagnostics
        policy["delivery_polish"] = True
        asyncio.run(polish_delivery(agent))
        assert result.diagnostics["visual_polish"]["reason"] == "superseded"
        assert (maker.game / "style.css").read_text("utf-8") == "#hud { font-size:20px; }"
        assert len(ctx.state["playtests"]) == 4 and agent._budget_delivery(final=True)[0] == "incomplete"
        return
    diag = result.diagnostics["visual_polish"]
    assert diag["revision"] == initial_revision
    skipped = {"no_pages": "page_budget", "tokens": "token_budget", "permission": "tool_scope", "perfect": "no_weak_item"}
    if outcome in skipped:
        assert diag["reason"] == skipped[outcome] and not edits, diag
    else:
        assert len(edits) == 1, diag
    if outcome in {"better", "tie", "regression"}:
        assert len(reviews) == 4 and len(browser_calls) == 8, diag
        assert diag["pages_used"] == 4 and playtest.used_playtest_pages(ctx.state) == 8
    if outcome in {"unchanged", "outside"}:
        assert diag["reason"] == "unverified_change"
        assert diag["skipped_reviews"] == 2 and len(reviews) == 2
        assert not any(trial for _, trial in reviews) and diag["pages_used"] == 4
    if outcome == "model_error":
        assert diag["reason"] == "RuntimeError" and diag["pages_used"] == 0
    if outcome in {"clipped", "small_touch"}:
        assert diag["reason"] == "route_or_layout_changed" and len(reviews) == 2
    if outcome == "failed_baseline":
        assert diag["reason"] == "baseline_failed" and not published and len(reviews) == 2
    if outcome == "baseline":
        assert published["original"]["revision"] == diag["candidate"] and diag["pages_used"] == 5
    adopted = outcome in ("better", "baseline", "burst", "plain")
    assert (diag["status"] == "adopted") == adopted, diag
    assert ("font-size:16px" in (maker.game / "style.css").read_text("utf-8")) == adopted
    assert (store.game_revision(ctx.project_id) != initial_revision) == adopted
    assert len(ctx.state["playtests"]) == (8 if adopted else 4)
    run = dict(id=ctx.run_id, project_id=ctx.project_id, game_production=policy, acceptance=ctx.state["acceptance"])
    assert verify_session_delivery(ctx, run)[0] == "completed"
    calls = len(reviews), len(edits), len(browser_calls)
    asyncio.run(polish_delivery(agent))
    assert calls == (len(reviews), len(edits), len(browser_calls))


def test_no_automatic_review_without_usable_routes_or_gameplay_frames(maker):
    maker.ctx.state["game_production"]["gates"] = ["visual"]
    maker._call_scope = lambda: ["review_playtest"]
    status, detail = maker.check(final=True)
    assert status == "incomplete" and "局内截图" in detail
    saved = manifest("deliveryTime")
    for pair in saved.values():
        pair["A"][2]["purpose"] = "core"
    save(maker.game / ROUTE_FILE, saved)
    maker.wrong_branch = True
    status, detail = maker.check(final=True)
    assert status == "incomplete" and "实际送达路线" in detail
    assert not maker.execution.get("route_visual_attempts")


@pytest.mark.parametrize("mode", ["eligible", "retake", "no_tag", "blocked", "no_recovery", "zero", "low", "unknown"])
def test_missing_feedback_uses_only_new_current_gameplay_frames(maker, monkeypatch, mode):
    from ruojing.game_production import RUBRIC

    ctx = maker.ctx
    ctx.state["game_production"]["gates"] = ["visual"]
    saved = manifest("deliveryTime")
    for device, pair in saved.items():
        pair["A"][2]["purpose"] = "core"
        if mode not in {"no_tag", "retake"}:
            pair["B"][2]["purpose"] = "core"
        pair["B"].insert(3, dict(action="touch" if device == "mobile" else "click", selector="#wall", label="受阻",
                                 capture=True, expect=dict(area="feedback", path="turn", operator="unchanged")))
        pair["B"][4]["capture"] = True
    save(maker.game / ROUTE_FILE, saved)
    original = maker._call
    browser = playtest.run_scenario
    reviews = []

    async def measured(engine, game, folder, scenario, **options):
        result = await browser(engine, game, folder, scenario, **options)
        if scenario.name.endswith("-B"):
            result["steps"][3]["check"].update(previous=2, actual=2)
            result["steps"][4]["check"].update(previous="ending" if mode == "no_recovery" else "playing")
            if mode == "blocked":
                result["steps"][3]["blocked_input"] = {"reason": "disabled"}
            for index, file in enumerate(("attempt.png", "recovery.png"), 3):
                (folder / file).write_bytes((folder / "frame.png").read_bytes())
                result["screenshots"].append(dict(file=file, label=scenario.steps[index].label, step_index=index))
        return result

    async def vision(messages, **options):
        scores = {name: dict(score=2, frame="frame.png", reason="截图清晰") for name in RUBRIC}
        if reviews[-1] == "mobile-A":
            scores["feedback"]["score"] = None
            if mode == "unknown":
                scores["layout"]["score"] = None
            if mode in {"zero", "low"}:
                for key in (["layout"] if mode == "zero" else ["assets", "layout", "readability"]):
                    scores[key].update(score=0 if mode == "zero" else 1, region=dict(x=.1, y=.1, width=.2, height=.2))
        return reply(json.dumps(dict(observations="实拍", issues=[], limitations="仅截图", production_rubric=scores)))

    async def execute(request, key):
        if request.name != "review_playtest":
            return await original(request, key)
        args = playtest.VisualReviewArgs.model_validate_json(request.arguments)
        reviews.append(ctx.state["playtests"][args.evidence_id]["name"])
        if reviews[-1].endswith("-B"):
            assert "attempt.png" in args.focus and "recovery.png" in args.focus
        return True, await playtest.review_playtest(replace(ctx, active_call_key=key, active_tool=request.name), args)

    maker._call = execute
    maker._call_scope = lambda: ["review_playtest"]
    monkeypatch.setattr(playtest, "run_scenario", measured)
    monkeypatch.setattr(ctx.services.model, "chat", vision)
    maker.check()
    assert "受阻→恢复" in maker._history[-1]["content"]
    ctx.state.update(single_agent=True, used_playtest_pages=10)
    status, detail = maker.check(final=True)
    assert status == "incomplete"
    assert reviews == ["desktop-A", "mobile-A"]
    if mode == "retake":
        from ruojing.runtime.rollout import restore_state, saved_state
        from ruojing.runtime.tools import ToolFailure

        assert "mobile 可各补拍一次" in detail
        checkpoint = saved_state(ctx)
        ctx.state.pop("route_repair")
        restore_state(ctx, checkpoint)
        ctx.budget_phase = "repair"
        extra = PlayScenario(name="extra-B", device="mobile", seed=123, steps=saved["mobile"]["B"])
        extra.steps[4].purpose = "core"
        manual = replace(ctx, active_tool="play_game", active_call_key="repair:0")
        with pytest.raises(ToolFailure, match="预留"):
            asyncio.run(playtest.record_playtest(replace(manual, run_id="other"), extra))
        with pytest.raises(ToolFailure, match="预留"):
            asyncio.run(playtest.record_playtest(manual, extra.model_copy(update=dict(device="desktop"))))
        assert not playtest._feedback_page(ctx, {}, "different-revision", extra)
        summary, _ = asyncio.run(playtest.record_playtest(manual, extra))
        assert summary["ok"] and ctx.state["used_playtest_pages"] == 11
        with pytest.raises(ToolFailure, match="预留"):
            asyncio.run(playtest.record_playtest(manual, extra))
    status, detail = maker.check(final=True)
    assert (status == "completed") == (mode in {"eligible", "retake"}), detail
    assert maker.check(final=True)[0] == status
    assert reviews == ["desktop-A", "mobile-A"] + {"eligible": ["mobile-B"], "retake": ["extra-B"]}.get(mode, [])
    assert playtest.used_playtest_pages(ctx.state) == (11 if mode == "retake" else 10)


def test_wait_hint_only_compares_verified_winning_turns():
    from ruojing.runtime.route_verification import _wait_tradeoff

    reports = {name: dict(steps=[dict(check=dict(area="ending", passed=True),
                                      observation=dict(state=dict(phase="won", turn=turn)))])
               for name, turn in (("desktop-A", 8), ("desktop-B", 4))}
    assert "等待路线 8 回合通关，立即行动 4 回合" in _wait_tradeoff(reports)
    reports["desktop-A"]["steps"][0]["check"]["passed"] = False
    assert not _wait_tradeoff(reports)
    assert not _wait_tradeoff({"desktop-B": reports["desktop-B"]})


@pytest.mark.parametrize("enabled", [False, True])
def test_expensive_previews_keep_all_final_audio_and_performance_pages(maker, monkeypatch, enabled):
    from ruojing.runtime.rollout import restore_state, saved_state

    ctx = maker.ctx
    ctx.state["game_production"].update(decision_recheck=enabled, gates=["audio", "performance"], silent=False)
    routes = manifest("deliveryTime")
    for pair in routes.values():
        pair["A"][1]["purpose"] = "core"
        pair["A"][2]["purpose"] = "peak"
    save(maker.game / ROUTE_FILE, routes)
    browser = playtest.run_scenario

    async def measured(*args, **options):
        result = await browser(*args, **options)
        assert options["require_audio"] == options["require_performance"]
        if not options["require_audio"]:
            assert options["extra_pages"] == 0
        elif result["name"].endswith("-A"):
            assert options["extra_pages"] >= 2
            result["browser_runs"] = 3
        return result

    monkeypatch.setattr(playtest, "run_scenario", measured)
    maker.wrong_branch = True
    maker.check()
    assert maker.calls == ["desktop-A", "desktop-B"] and not ctx.state.get("playtests")
    saved = saved_state(ctx)
    ctx.state.pop("choice_previews")
    restore_state(ctx, saved)
    early = next(iter(ctx.state["choice_previews"].values()))
    with pytest.raises(ValueError, match="不能用于交付"):
        playtest.verify_playtest_files(ctx.services.storage, ctx.project_id, early)
    maker.check()
    maker.wrong_branch = False
    (maker.game / "rules.js").write_text("const cost = 2;", encoding="utf-8")
    maker.check()
    previews = 4 if enabled else 2
    assert len(maker.calls) == previews and playtest.used_playtest_pages(ctx.state) == previews
    assert all(item["preview_only"] for item in maker.result.diagnostics["route_evidence"])
    if enabled:
        assert maker.result.diagnostics["route_evidence"][-1]["recheck"]["status"] == "passed"
    maker.check(final=True)
    assert maker.calls[previews:] == ["desktop-A", "desktop-B", "mobile-A", "mobile-B"]
    assert len(ctx.state["playtests"]) == 4 and playtest.used_playtest_pages(ctx.state) == previews + 8


def test_strategy_search_keeps_two_pages_after_the_first_pair_with_audio(maker):
    ctx = maker.ctx
    ctx.state["game_production"].update(strategy_search=True, gates=["audio"], silent=False)
    routes = manifest("deliveryTime")
    for pair in routes.values():
        pair["A"][2]["purpose"] = "core"
    save(maker.game / ROUTE_FILE, routes)
    maker.check()
    assert maker.calls == ["desktop-A", "desktop-B"] and not ctx.state.get("playtests")
    maker.result.diagnostics["strategy_search"] = dict(witness=2)
    maker.check()
    assert playtest.used_playtest_pages(ctx.state) == 2
    maker.check(final=True)
    assert maker.calls[2:] == ["desktop-A", "desktop-B", "mobile-A", "mobile-B"]


@pytest.mark.parametrize("explicit", [False, True])
def test_manual_trials_cannot_spend_the_next_revision_final_pages(maker, monkeypatch, explicit):
    from ruojing.runtime.tools import ToolFailure

    ctx = maker.ctx
    ctx.state["single_agent"] = True
    policy = ctx.state["game_production"]
    policy.update(gates=["audio", "performance"], silent=False)
    saved = manifest("deliveryTime")
    for pair in saved.values():
        pair["A"][1]["purpose"] = "core"
        pair["A"][2]["purpose"] = "peak"
        if explicit:
            pair["A"] = dict(steps=pair["A"], audio_check={})
    save(maker.game / ROUTE_FILE, saved)
    routes = route_specs(maker.game, policy["choice_routes"], 123)
    browser = playtest.run_scenario
    calls = []

    async def measured(*args, **options):
        result = await browser(*args, **options)
        calls.append(result["name"])
        if options["require_audio"] and result["name"].endswith("-A"):
            assert options["extra_pages"] >= 1
            result["browser_runs"] = 2
        return result

    monkeypatch.setattr(playtest, "run_scenario", measured)
    maker.check()
    assert playtest.used_playtest_pages(ctx.state) == 2
    manual = replace(ctx, active_call_key="5:0", active_tool="play_game")
    asyncio.run(playtest.record_playtest(manual, routes["desktop-A"]))
    assert playtest.used_playtest_pages(ctx.state) == 4
    with pytest.raises(ToolFailure, match="预留.*8.*提交"):
        asyncio.run(playtest.record_playtest(manual, routes["mobile-A"]))
    assert len(calls) == 3
    (maker.game / "rules.js").write_text("const cost = 3;", encoding="utf-8")
    maker.check(final=True)
    final = maker.result.diagnostics["route_evidence"][-1]
    assert final["replayed"] == list(routes) and not final["missing"]
    assert final["pages"] == {"before": 4, "after": 10, "limit": 12}
    assert not final["reused"] and ctx.state["used_playtest_pages"] == 10


def test_unsaved_routes_protect_room_for_both_devices_only_for_single_agent(maker):
    ctx = maker.ctx
    ctx.state.update(single_agent=True, used_playtest_pages=4)
    ctx.state["game_production"].update(gates=["audio", "performance"], silent=False)
    assert playtest.available_playtest_pages(ctx, {}, "revision") == 0
    ctx.state["single_agent"] = False
    assert playtest.available_playtest_pages(ctx, {}, "revision") == 8
    ctx.state["single_agent"] = True
    ctx.state["game_production"].pop("choice_routes")
    assert playtest.available_playtest_pages(ctx, {}, "revision") == 8


@pytest.mark.parametrize("device,wrong_input", [("mobile", "click"), ("desktop", "touch")])
def test_feedback_page_requires_device_inputs_and_skips_audio(maker, monkeypatch, device, wrong_input):
    from ruojing.acceptance import contract_hash
    from ruojing.game_production import feedback_frames
    from ruojing.runtime.tools import ToolFailure

    ctx = replace(maker.ctx, active_call_key="repair:0", active_tool="play_game")
    ctx.state["game_production"].update(gates=["audio", "visual"], silent=False)
    ctx.state.update(single_agent=True, used_playtest_pages=11, route_repair=dict(
        checked=True, revision=ctx.services.storage.game_revision(ctx.project_id), run_id=ctx.run_id,
        contract_hash=contract_hash(ctx.state["acceptance"]), feedback=[device], spent=[]))
    steps = manifest("deliveryTime")[device]["B"]
    steps[1].update(capture=True, expect=dict(area="feedback", path="turn", operator="unchanged"))
    steps[2]["purpose"] = "core"
    extra = PlayScenario(name="extra-B", device=device, steps=steps)
    browser = playtest.run_scenario

    async def measured(*args, **options):
        assert options["require_audio"] is False and options["extra_pages"] == 0
        return await browser(*args, **options)

    monkeypatch.setattr(playtest, "run_scenario", measured)
    for index in (1, 2):
        mixed = extra.model_copy(deep=True)
        mixed.steps[index].action = wrong_input
        with pytest.raises(ToolFailure, match="预留"):
            asyncio.run(playtest.record_playtest(ctx, mixed))
        report = observation(mixed, 2)
        report["steps"][1]["check"].update(previous=1, actual=1)
        report["steps"][2]["check"].update(previous=1)
        report["screenshots"].append(dict(step_index=1, file="attempt.png"))
        assert not feedback_frames(report)
    summary, _ = asyncio.run(playtest.record_playtest(ctx, extra))
    assert summary["ok"] and playtest.used_playtest_pages(ctx.state) == 12


@pytest.mark.parametrize("complete", [True, False])
def test_repair_transfer_requires_actual_final_four_route_check(maker, monkeypatch, tmp_path, complete):
    from ruojing.runtime.agent import Agent
    from ruojing.runtime.budget import RunTokenBudget
    from ruojing.runtime.roles import Role
    from ruojing.runtime.tools import registry

    ctx = maker.ctx
    maker.wrong_branch = True
    maker.check()
    if not complete:
        ctx.state["playtests"].popitem()
        ctx.state["used_playtest_pages"] = 12
    ctx.role = "agent"
    ctx.state["single_agent"] = True
    ctx.token_budget = RunTokenBudget(tmp_path, 100000, baseline=dict(prompt_tokens=79000),
                                      verification_reserve=.2, repair_reserve=.15)
    monkeypatch.setattr("ruojing.runtime.budget.estimate_tokens", lambda *args, **kwargs: 5000)

    async def model(messages, tools=None, **options):
        assert complete and ctx.budget_phase == "repair"
        assert "verified_repair" not in options
        return reply("提交当前版本")

    monkeypatch.setattr(ctx.services.model, "chat", model)
    agent = Agent(Role("agent", "制作", "制作", "", ["play_game"]), ctx.services.model, registry, ctx,
                  system="验收当前版本")
    result = asyncio.run(agent.run("收尾"))
    assert result.status == "incomplete", result.text
    phases = result.diagnostics["budget_phases"]
    assert [entry["phase"] for entry in phases] == ["verify", "repair"]
    assert bool(phases[-1].get("verified_repair")) is complete
    assert bool(ctx.token_budget.data["entries"]) is complete
    assert all(entry["verified_repair"] and entry["phase"] == "repair" for entry in ctx.token_budget.data["entries"])


def test_mobile_can_preview_first_and_confirmed_failure_is_not_resampled(maker):
    maker.wrong_branch = True
    save(maker.game / ROUTE_FILE, manifest("deliveryTime", ("mobile",)))
    maker.check()
    assert maker.calls == ["mobile-A", "mobile-B"] and maker.execution["mobile_choices_played"]
    assert "需要 desktop" not in maker._history[-1]["content"]
    save(maker.game / ROUTE_FILE, manifest("deliveryTime"))
    maker.check()
    assert maker.calls[2:] == ["desktop-A", "desktop-B"]
    status, detail = maker.check(final=True)
    assert status == "incomplete" and "实际送达路线" in detail
    assert maker.calls[4:] == ["mobile-A", "mobile-B"]
    assert maker.check(final=True) == (status, detail) and len(maker.calls) == 6
    ctx = maker.ctx
    run = dict(id=ctx.run_id, project_id=ctx.project_id, acceptance=ctx.state["acceptance"],
               game_production=ctx.state["game_production"])
    task = dict(id=ctx.task_id, engine_checks=ctx.state["engine_checks"], playtests=list(ctx.state["playtests"].values()))
    for remaining, expected in ((task["playtests"][2:4], "failed"), (task["playtests"][3:4], "unverified")):
        task["playtests"] = remaining
        assert verify_agent_delivery(ctx.services.storage, run, [task])[0] == "incomplete"
        gameplay = next(item for item in task["qa"]["acceptance_results"] if item["id"] == "gameplay")
        assert gameplay["status"] == expected
