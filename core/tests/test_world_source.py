"""One recorded state transition, a separate action window and a no-input control."""
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from ruojing.playtest_dependencies import DependencyTrace
from ruojing.playtesting import ReplayScenario, ReplayStep
from ruojing.web_artifact import record_web_build
from ruojing.web_navigation import _runtime
from ruojing.world.source import _check_replay, _dsl_positions, _routes
from test_canvas import creator


SCRIPT = """const message = "🪁";
let score = 0;
function draw() { requestAnimationFrame(draw); }
function paint() { document.querySelector('output').textContent = score; }
function earn() { score += 1; paint(); }
function onPress(e) { if (e.code === 'Space') earn(); }
window.addEventListener('keydown', onPress);
window.addEventListener('click', earn);
window.__ruojingInspect = () => ({score});
draw();
"""


def test_trace_verified_step_in_real_browser_and_keep_baseline(creator):
    svc = creator.app.state.services
    store = svc.storage
    project = store.create_project("积分动画", "web", "2d")
    if not svc.engine_for(project).browser() or not _runtime(svc.settings):
        pytest.skip("requires Chromium, Node and TypeScript")
    pid = project["id"]
    api = f"/api/projects/{pid}"
    store.write_game_file(pid, "index.html", '<!doctype html><output>0</output><script src="src/main.js"></script>')
    store.write_game_file(pid, "src/main.js", SCRIPT)
    revision = store.game_revision(pid)
    args = dict(name="按键得分", expected_revision=revision, seed=0,
                events=[dict(kind="key", code="Space", duration_ms=90)],
                expect=dict(area="progress", path="score", value=1))
    recorded = creator.post(api + "/playtest-baselines/record", json=args)
    assert recorded.status_code == 201, recorded.text
    original = creator.get(api + "/world-model").json()
    route, = original["routes"]
    url = api + "/world-model/source"
    body = dict(expected_revision=revision, route_id=route["id"], step=1, field="score")
    assert creator.post(url, json={**body, "field": "ghost"}).status_code == 409
    roots = store.project_dir(pid) / "runtime/playtests"
    files = {item.name for item in roots.iterdir()}
    response = creator.post(url, json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "matched" and result["seed"] == 0, result
    assert [result[k] for k in ("before", "after", "idle")] == [0, 1, 0]
    assert result["before_frame"] and result["after_frame"]
    assert result["shared"] >= 1
    targets = {hit["symbol"]: hit for hit in result["candidates"]}
    assert "draw" not in targets and "__ruojingInspect" not in targets
    assert targets["earn"]["line"] == 5 and targets["earn"]["column"] == 10 and targets["earn"]["write_site"]
    assert targets["earn"]["references"][0]["line"] == 6 and targets["paint"]["displays_output"]
    assert targets["onPress"]["input_event"] == "keydown" and targets["earn"]["input_event"] is None
    assert {item.name for item in roots.iterdir()} == files
    assert creator.get(api + "/world-model").json() == original
    assert store.game_revision(pid) == revision
    (roots / route["id"] / "report.json").write_bytes(b"changed")
    assert creator.post(url, json=body).status_code == 409


def test_cloud_post_distinguishes_the_animation_loop_from_a_conditional_fuel_write(creator):
    svc = creator.app.state.services
    store = svc.storage
    project = store.create_project("云邮局", "web", "2d")
    if not svc.engine_for(project).browser() or not _runtime(svc.settings):
        pytest.skip("requires Chromium, Node and TypeScript")
    pid = project["id"]
    svc.ensure_scaffold(pid)
    game = Path(__file__).resolve().parents[2] / "docs/studies/mind-depth-20261215/game"
    for source in game.iterdir():
        if source.is_file():
            store.write_game_bytes(pid, source.name, source.read_bytes())
    api = f"/api/projects/{pid}"
    revision = store.game_revision(pid)
    args = dict(name="首次投递", expected_revision=revision, seed=123, events=[
        dict(kind="click", selector="#start"), dict(kind="key", code="Digit1", duration_ms=1400)],
        expect=dict(area="progress", path="fuel", value=0))
    recorded = creator.post(api + "/playtest-baselines/record", json=args)
    assert recorded.status_code == 201, recorded.text
    route = recorded.json()["item"]["evidence_id"]
    result = creator.post(api + "/world-model/source",
                          json=dict(expected_revision=revision, route_id=route, step=2, field="fuel"))
    assert result.status_code == 200, result.text
    data = result.json()
    assert (data["before"], data["after"], data["idle"]) == (1, 0, 1)
    hits = {(hit["path"], hit["symbol"]): hit for hit in data["candidates"]}
    assert ("main.js", "advance") in hits, data
    advance = hits["main.js", "advance"]
    assert advance["idle_calls"] > 0 and "fuel=send" in advance["write_site"]["text"]
    assert ("main.js", "draw") not in hits
    assert any(hit["input_event"] == "keydown" and hit["line"] == 105 for hit in data["candidates"])


def test_dsl_uses_only_current_build_and_maps_coin_write_to_author(creator):
    from test_dsl_headless_bots import HEALTHY

    svc = creator.app.state.services
    store = svc.storage
    project = store.create_project("拾币定位", "dsl", "2d")
    engine, pid = svc.engine_for(project), project["id"]
    if not engine.compiler_cmd() or not engine.browser() or not _runtime(svc.settings):
        pytest.skip("requires rjc, Chromium, Node and TypeScript")
    svc.ensure_scaffold(pid)
    store.write_game_file(pid, "main.rj", HEALTHY.replace("(3, 2)", "(1.5, 0)"))
    build = asyncio.run(engine.export(store.game_dir(pid), target="web"))
    assert build.ok, build.log
    record_web_build(store, pid, store.source_revision(pid), build.details["web_files"])
    api = f"/api/projects/{pid}"
    response = creator.post(api + "/playtests", json=dict(name="向右拾币", seed=0,
                            steps=[dict(action="key", key="ArrowRight", duration_ms=650, label="向右")]))
    assert response.status_code == 200 and response.json()["ok"], response.text
    report = json.loads((store.project_dir(pid) / response.json()["directory"] / "report.json").read_bytes())
    original = creator.get(api + "/world-model").json()
    body = dict(expected_revision=original["revision"], route_id=report["id"], step=1, field="states.score")
    response = creator.post(api + "/world-model/source", json=body)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["dsl"] and (data["before"], data["after"], data["idle"]) == (0, 1, 0)
    assert all(hit["path"].startswith("export/web/") for hit in data["candidates"])
    assert any(site and site["author"] and site["author"]["path"] == "main.rj" and site["author"]["line"] == 6
               for hit in data["candidates"] for site in [hit, hit["write_site"]]), data["candidates"]
    assert creator.get(api + "/world-model").json() == original
    (store.project_dir(pid) / "runtime/dsl-web-build.json").write_text("{}")
    assert creator.post(api + "/world-model/source", json=body).status_code == 409


def test_dsl_missing_or_unrelated_map_never_offers_an_editor_target(creator):
    store = creator.app.state.services.storage
    pid = store.create_project("未映射", "dsl", "2d")["id"]
    store.write_game_file(pid, "main.rj", "game Test 2d\n")
    script = store.game_dir(pid) / "export/web/src"
    script.mkdir(parents=True, exist_ok=True)
    for data in [None, "invalid", json.dumps(dict(sourceRoot="../../../", sources=["missing.rj"], mappings="AAAA"))]:
        if data:
            (script / "main.js.map").write_text(data, encoding="utf-8")
        hit = dict(path="src/main.js", line=1, column=1)
        _dsl_positions(store, pid, [hit])
        assert hit == dict(path="export/web/src/main.js", line=1, column=1)


def test_only_current_verified_web_routes_are_accepted(creator):
    store = creator.app.state.services.storage
    pid = store.create_project("静态检查", "web", "2d")["id"]
    url = f"/api/projects/{pid}/world-model/source"
    args = dict(expected_revision=store.game_revision(pid), route_id="pt_" + "a" * 32, step=1, field="score")
    assert creator.post(url, json=args, headers={"Authorization": ""}).status_code == 401
    assert creator.post(url, json={**args, "step": 0}).status_code == 422
    assert creator.post(url, json={**args, "steps": []}).status_code == 422
    assert creator.post(url, json=args).status_code == 409
    store.write_game_file(pid, "index.html", "changed")
    assert "已变化" in creator.post(url, json=args).json()["detail"]


def test_delayed_score_also_arrives_without_the_second_input(creator):
    svc = creator.app.state.services
    project = svc.storage.create_project("自动结算", "web", "2d")
    if not svc.engine_for(project).browser():
        pytest.skip("requires Chromium")
    pid = project["id"]
    svc.storage.write_game_file(pid, "index.html", '<!doctype html><button id="begin">开始</button>'
                                '<output>0</output><script src="main.js"></script>')
    svc.storage.write_game_file(pid, "main.js", """
        let score = 0, pressed = false;
        document.querySelector('#begin').onclick = () => {
            setTimeout(() => { score = 1; document.querySelector('output').textContent = score; }, 1800);
        };
        addEventListener('keydown', event => { if (event.code === 'KeyA') pressed = true; });
        window.__ruojingInspect = () => ({score, pressed});
    """)
    api = f"/api/projects/{pid}"
    revision = svc.storage.game_revision(pid)
    recorded = creator.post(api + "/playtest-baselines/record", json=dict(
        name="自动结算", expected_revision=revision, seed=123,
        events=[dict(kind="click", selector="#begin"), dict(kind="key", code="KeyA", duration_ms=2400)],
        expect=dict(area="progress", path="score", value=1)))
    assert recorded.status_code == 201, recorded.text
    route = recorded.json()["item"]["evidence_id"]
    response = creator.post(api + "/world-model/source",
                            json=dict(expected_revision=revision, route_id=route, step=2, field="score"))
    assert response.status_code == 200, response.text
    data = response.json()
    assert [data[k] for k in ("before", "after", "idle")] == [0, 1, 1]
    assert data["status"] == "also_idle" and data["matched"] == 0 and not data["candidates"]


def test_control_keeps_prefix_and_removes_only_last_input():
    steps = [ReplayStep(action="click", selector="#start", label="开始"),
             ReplayStep(action="key", key="Space", hold=["ArrowLeft"], label="跳跃", duration_ms=320),
             ReplayStep(action="wait", label="等待")]
    plan = ReplayScenario(name="按跳跃", seed=7, width=640, height=400, steps=steps)
    report = dict(scenario=plan.model_dump(), device="desktop", steps=[dict(action=s.model_dump()) for s in steps])
    action, idle = _routes(report, 2)
    assert action.steps == steps[:2] and action.seed == idle.seed == 7
    assert idle.width == 640 and idle.height == 400 and idle.steps[0] == steps[0]
    assert idle.steps[1].action == "wait" and not idle.steps[1].hold and idle.steps[1].duration_ms == 420
    assert report["scenario"] == plan.model_dump()
    report["steps"][1]["action"]["key"] = "Enter"
    with pytest.raises(ValueError, match="核对"):
        _routes(report, 2)


def test_replay_rejects_drift_even_when_python_considers_values_equal():
    trace = SimpleNamespace(report=lambda _: {"complete": True})
    row = dict(before_sample=dict(state=dict(score=0, phase="play")), observation=dict(state=dict(score=True)))
    page = dict(ok=True, evaluated=True, steps=[row])
    args = page, trace, "score", SimpleNamespace(step=1, before=0, after=1, context={}), {"phase": "play"}
    with pytest.raises(ValueError, match="未复现"):
        _check_replay(*args, idle=False)
    row["before_sample"]["state"]["phase"] = "end"
    with pytest.raises(ValueError, match="局面"):
        _check_replay(*args, idle=True)
    row["before_sample"]["state"].update(phase="play", x=5)
    args[3].context = {"x": 2}
    with pytest.raises(ValueError, match="局面"):
        _check_replay(*args, idle=True)


@pytest.mark.parametrize(("old", "before", "after", "idle"), [
    (1, 2, 2, False), (1, 1, 2, True), (1, True, True, True), (1, 1, 1, False),
])
def test_same_coordinates_do_not_identify_an_entity(old, before, after, idle):
    def snapshot(identity, x):
        return dict(state=dict(entities=[dict(id=identity, type="star", x=x)]))

    trace = SimpleNamespace(report=lambda _: {"complete": True})
    row = dict(before_sample=snapshot(before, 0), observation=snapshot(after, 1))
    page = dict(ok=True, evaluated=True, steps=[row])
    args = (page, trace, "entities.0.x", SimpleNamespace(step=1, before=0, after=1, context={}),
            {"entities.0.id": old, "entities.0.type": "star"})
    if old == before == after and type(before) is int:
        assert _check_replay(*args, idle=idle) == 1
    else:
        with pytest.raises(ValueError, match="实体"):
            _check_replay(*args, idle=idle)


def test_sampling_never_changes_timed_input():
    step = ReplayStep(action="key", label="节拍", key="Space", at_ms=0)
    route = ReplayScenario(name="节拍游戏", steps=[step])
    report = dict(scenario=route.model_dump(), device="desktop", steps=[dict(action=step.model_dump())])
    with pytest.raises(ValueError, match="定时"):
        _routes(report, 1)
    assert report["scenario"] == route.model_dump()


@pytest.mark.parametrize("change_during", [False, True])
def test_same_idle_result_does_not_credit_an_action_or_an_old_revision(creator, monkeypatch, change_during):
    svc = creator.app.state.services
    store = svc.storage
    project = store.create_project("自动得分", "web", "2d")
    pid = project["id"]
    store.write_game_file(pid, "index.html", "<p>自动得分</p>")
    revision = store.game_revision(pid)
    step = ReplayStep(action="touch", label="触控", selector="#score")
    route = ReplayScenario(name="自动得分", device="mobile", steps=[step])
    sample = SimpleNamespace(step=1, before=0, after=1, context={})
    report = dict(device="mobile", scenario=route.model_dump(), initial=dict(state=dict(score=0)),
                  steps=[dict(action=step.model_dump())], screenshots=[])
    calls = []

    async def replay(browser, root, output, scenario, **options):
        assert not options["capture_frames"] and root != store.game_dir(pid)
        calls.append(scenario.steps[-1].action)
        if change_during and len(calls) == 2:
            store.write_game_file(pid, "index.html", "<p>改版</p>")
        trace = options["dependency_trace"]
        trace.functions["main.js", 0, 10] = 1
        trace.report = lambda _: {"complete": True}
        return dict(ok=True, evaluated=True, steps=[dict(before_sample=dict(state=dict(score=0)),
                                                        observation=dict(state=dict(score=1)))])

    monkeypatch.setattr("ruojing.world.source._select", lambda *_: (sample, report))
    monkeypatch.setattr("ruojing.world.source.run_scenario", replay)
    monkeypatch.setattr("ruojing.engines.web.WebEngine.browser", lambda _: "fixture")
    body = dict(expected_revision=revision, route_id="pt_" + "a" * 32, step=1, field="score")
    response = creator.post(f"/api/projects/{pid}/world-model/source", json=body)
    assert calls == ["touch", "wait"]
    if change_during:
        assert response.status_code == 409 and "已变化" in response.text
    else:
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "also_idle" and not response.json()["candidates"]


def test_interval_coverage_preserves_file_union():
    trace = DependencyTrace({}, sample_step=1)
    scripts = iter(["entry.js", "play.js", "end.js"])

    async def send(name, *args):
        if name == "Profiler.takePreciseCoverage":
            hit = dict(ranges=[dict(startOffset=6, endOffset=32, count=2)])
            return dict(result=[dict(url="http://game/" + next(scripts), functions=[hit])])

    async def run():
        cdp = SimpleNamespace(origin="http://game", send=send)
        await trace.start(cdp)
        await trace.sample(cdp)
        await trace.sample(cdp, keep_functions=True)
        await trace.finish(cdp)

    asyncio.run(run())
    assert trace.functions == {("play.js", 6, 32): 2}
    assert trace.executed == {"entry.js", "play.js", "end.js"}
