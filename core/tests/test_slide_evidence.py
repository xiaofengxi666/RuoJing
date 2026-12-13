import asyncio
from pathlib import Path

import pytest

from ruojing import web_quality_benchmark as benchmark
from ruojing.benchmark import save
from ruojing.config import Settings
from ruojing.engines.web import WebEngine
from ruojing.playtest_assets import read_json
from ruojing.quality_routes import requested_routes, route_specs
from ruojing.runtime.agent_delivery import route_findings
from ruojing.runtime.tools import ToolContext
from ruojing.tools.playtest import record_playtest, verify_playtest_files


CASE = next(case for case in read_json(benchmark.SUITE)["cases"] if case["id"] == "frozen-lake")
GAME = Path(__file__).with_name("fixtures") / "ice_choice.html"


def ice_routes(variant):
    routes = {}
    for device in ("desktop", "mobile"):
        def control(name, label, **options):
            keys = {"right": "ArrowRight", "down": "ArrowDown", "wait": "KeyW"}
            if device == "desktop" and name in keys:
                return dict(action="key", key=keys[name], label=label, duration_ms=70, **options)
            return dict(action="touch" if device == "mobile" else "click", selector="#" + name,
                        label=label, duration_ms=70, **options)

        start = control("start", "开局", expect=dict(area="start", path="phase", value="playing"))
        wait = control("down" if variant == "moved" else "wait", "wait-turn")
        slide = control("right", "choice-result", capture=True,
                        expect=dict(area="controls", path="tileId", operator="changed"))
        finish = [dict(action="inspect", label="已滑行", expect=dict(area="progress", path="slides",
                                                                   operator="greater_than", value=0)),
                  control("down", "取物", expect=dict(area="ending", path="phase", value="won")),
                  control("restart", "重开", expect=dict(area="restart", path="slides", value=0))]
        extra = [control("right", "越过消融的碎冰")] if variant == "changing" else []
        routes[device] = dict(A=[start, wait, slide, *extra, *finish], B=[start, slide, *finish])
    return routes


def write_ice(game, variant):
    game.mkdir(exist_ok=True)
    (game / "index.html").write_text(GAME.read_text("utf-8").replace("VARIANT", variant), "utf-8")
    save(game / "quality-routes.json", ice_routes(variant))


@pytest.mark.parametrize("action,pressed,released", [
    ("key", "keyDown", "keyUp"), ("touch", "touchStart", "touchEnd"), ("click", "mousePressed", "mouseReleased"),
])
def test_slide_burst_does_not_hold_input_while_waiting_for_screenshot(action, pressed, released):
    from ruojing.playtesting import PlayStep, _slide_burst_input

    async def exercise():
        events = []
        done = asyncio.Event()

        class Browser:
            async def evaluate(self, expression):
                return dict(width=390, height=844)

            async def send(self, method, params):
                events.append(params["type"])
                if params["type"] == released:
                    done.set()

        async def capture():
            events.append("capture")
            await done.wait()
            return "sample"

        step = PlayStep(action=action, label="choice-result", key="ArrowRight", x=10, y=20, duration_ms=20)
        result = await asyncio.wait_for(_slide_burst_input(Browser(), step, capture), 2)
        assert result == (None, "sample")
        assert events == ([pressed, released, "capture"] if action == "click" else [pressed, "capture", released])

    asyncio.run(exercise())


def test_slide_burst_captures_motion_without_using_it_as_the_landing(tmp_path):
    from PIL import Image

    browser = WebEngine(Settings(tmp_path / "settings.json")).browser()
    if not browser:
        pytest.skip("Chromium unavailable")
    game = tmp_path / "game"
    write_ice(game, "inflight")
    route = route_specs(game, CASE, 123)["desktop-A"]
    route.steps[2].burst = True
    target = tmp_path / "motion"
    target.mkdir()
    report = asyncio.run(benchmark.run_scenario(browser, game, target, route, slide_choice=True))
    landing = next(frame for frame in report["screenshots"] if frame["label"] == "choice-result" and not frame.get("sequence"))
    frames = report["burst"]["sequence"]
    assert len(frames) == 4 and frames[0]["elapsed_ms"] < landing["elapsed_ms"] <= frames[1]["elapsed_ms"]
    assert report["ok"] and landing["slide_board"]["tile"] == "4" and landing["state"]["sliding"] is False
    origin = next(frame for frame in report["screenshots"] if frame["label"] == "wait-turn")
    start_box, end_box = origin["slide_board"]["box"], landing["slide_board"]["box"]
    midpoint = ((start_box[0] + end_box[2]) // 2, (end_box[1] + end_box[3]) // 2)
    with Image.open(target / frames[0]["file"]) as early, Image.open(target / landing["file"]) as settled:
        assert early.getpixel(midpoint)[:3] == (211, 53, 56)
        assert settled.getpixel(midpoint)[:3] != (211, 53, 56)


@pytest.mark.parametrize(("variant", "expected", "reason"), [
    ("changing", [2, 4], ""),
    ("static", [4, 4], "原地推进一回合"),
    ("hud", [4, 4], "A=4，B=4"),
    ("moved", [9, 4], "不能移动"),
    ("different-start", [9, 4], "相同种子、底图、回合和起点"),
    ("inflight", [4, 4], "A=4，B=4"),
    ("spoof", [2, 4], "data-rj-player"),
])
def test_ice_choice_real_browser(tmp_path, monkeypatch, variant, expected, reason):
    browser = WebEngine(Settings(tmp_path / "settings.json")).browser()
    if not browser:
        pytest.skip("Chromium unavailable")
    game = tmp_path / "game"
    write_ice(game, variant)
    if variant == "different-start":
        run = benchmark.run_scenario

        async def different_save(browser, game, target, scenario, **options):
            if scenario.name.endswith("-A"):
                options["initial_storage"] = {"south": "1"}
            return await run(browser, game, target, scenario, **options)

        monkeypatch.setattr(benchmark, "run_scenario", different_save)
    policy = requested_routes(benchmark.case_prompt(CASE, seed=777))
    assert policy["wait_turn"] and policy["seed"] == 777
    routes = route_specs(game, policy, policy["seed"])
    result = asyncio.run(benchmark.replay(game, tmp_path, browser, CASE, seed=777))
    assert result["gates"] == dict(desktop=True, mobile=True, choice=not reason), result
    assert result["choices"] == dict(desktop=expected, mobile=expected)
    reports = [read_json(tmp_path / path, limit=32_000_000) for path in result["evidence"].values()]
    choices, problems = route_findings(routes, reports, policy)
    if reason:
        for errors in (result["errors"], problems):
            for device in ("mobile", "desktop"):
                assert any(device in error and reason in error for error in errors), errors
    else:
        assert not result["errors"] and not problems
        assert choices == {"desktop-A": 2, "mobile-A": 2, "desktop-B": 4, "mobile-B": 4}


@pytest.mark.parametrize("variant", ["changing", "moved"])
def test_maker_verifies_archived_slide_frames(services, variant):
    service = services(lambda *_: pytest.fail("回放不应请求模型"))
    project = service.storage.create_project("冰湖验收", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    project_id = project["id"]
    service.ensure_scaffold(project_id)
    game = service.storage.game_dir(project_id)
    write_ice(game, variant)
    policy = requested_routes(benchmark.case_prompt(CASE, seed=442))
    routes = route_specs(game, policy, policy["seed"], devices=("desktop",))
    context = ToolContext(service, project_id, run_id="run_ice", state=dict(agent_game_gate=True,
                          game_production=dict(gates=[], silent=True, choice_routes=policy)))
    reports = []
    for scenario in routes.values():
        manual = scenario.model_copy(update=dict(name="手动回放", seed=None))
        summary, _ = asyncio.run(record_playtest(context, manual))
        assert summary["ok"], summary["errors"]
        reports.append(verify_playtest_files(service.storage, project_id, summary))
    choices, problems = route_findings(routes, reports, policy)
    if variant == "moved":
        assert any("wait-turn" in problem and "不能移动" in problem for problem in problems), problems
    else:
        assert not problems and choices == {"desktop-A": 2, "desktop-B": 4}
        reports[0]["capture_environment"]["seed"] += 1
        assert any("种子" in error for error in route_findings(routes, reports, policy)[1])
