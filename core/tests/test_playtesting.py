import asyncio
import copy
import json
from pathlib import Path

import httpx
import pytest

from conftest import call, reply, role_of, tool_results
from ruojing.config import Settings
from ruojing.engines.web import WebEngine
from ruojing.playtesting import Expectation, PlayScenario, check_expectation, game_server, run_scenario
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, ToolFailure
from ruojing.tools.playtest import ExperienceArgs, report_experience


GAME = """<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1">
<style>body{margin:0;background:#142029;color:#e8fff7;font:20px sans-serif}button{width:150px;height:64px;margin:16px;font-size:20px}p{margin:20px}</style>
</head><body><h1>体验验收夹具</h1><button id="start">开始</button><button id="move">前进</button><button id="restart">重开</button><p id="hud"></p><script>
let phase='menu', score=0, x=0;
function render(){document.querySelector('#hud').textContent=phase+' / 分数 '+score+' / 位置 '+x;}
function start(){phase='playing';score=0;x=0;render();}
function move(){if(phase!=='playing')return;x++;score++;if(score>=2)phase='lost';render();}
document.querySelector('#start').onclick=start;
document.querySelector('#move').onclick=move;
document.querySelector('#restart').onclick=RESTART;
addEventListener('keydown',e=>{if(e.code==='ArrowRight')move();});
window.__ruojingInspect=()=>({phase,score,player:{x}});render();
</script></body></html>"""


def test_missing_browser_reports_unevaluated_scenario(tmp_path):
    game = tmp_path / "game"
    game.mkdir()
    (game / "index.html").write_text(GAME, encoding="utf-8")
    result = asyncio.run(run_scenario(str(tmp_path / "missing-browser.exe"), game, tmp_path / "oracle", scenario("desktop")))
    assert not result["evaluated"] and not result["ok"] and result["errors"]


def scenario(device):
    # Buttons wrap on mobile; use real touch coordinates based on this fixture's known layout.
    start = dict(action="click", selector="#start") if device == "desktop" else dict(action="touch", x=90, y=131)
    move = dict(action="key", key="ArrowRight") if device == "desktop" else dict(action="touch", x=275, y=131)
    restart = dict(action="click", selector="#restart") if device == "desktop" else dict(action="touch", x=90, y=227)
    return PlayScenario(name="完整玩法与重开", device=device, steps=[
        dict(**start, label="开始", expect=dict(area="start", path="phase", value="playing")),
        dict(**move, label="操作响应", expect=dict(area="controls", path="player.x", operator="changed")),
        dict(action="inspect", label="目标进展", expect=dict(area="progress", path="score", value=1)),
        dict(**move, label="自然结算", expect=dict(area="ending", path="phase", value="lost")),
        dict(**restart, label="重开", expect=dict(area="restart", path="phase", value="playing")),
        dict(action="inspect", label="分数重置", expect=dict(area="restart", path="score", value=0)),
    ])


def test_assertions_require_observed_values_and_real_changes():
    expectation = Expectation(area="controls", path="player.x", operator="changed")
    assert not check_expectation(expectation, {}, {})["passed"]
    before = {"state": {"player": {"x": 0}}}
    assert not check_expectation(expectation, before, before)["passed"]
    assert check_expectation(expectation, before, {"state": {"player": {"x": 4}}})["passed"]
    assert not check_expectation(Expectation(area="start", value="playing"), {}, {})["passed"]
    with pytest.raises(ValueError):
        PlayScenario(name="越界脚本", steps=[dict(action="evaluate", label="伪造分数", script="score=100")])
    with pytest.raises(ValueError):
        PlayScenario(name="浏览器快捷键", steps=[dict(action="key", label="打开地址栏", key="Control+L")])


def test_enter_activates_focused_button_once_and_respects_prevent_default(services, tmp_path):
    service = services(lambda *_: pytest.fail("offline test"))
    project = service.storage.create_project("下一关", "web", "2d")
    browser = service.engine_for(project).browser()
    if not browser:
        pytest.skip("Chromium unavailable")
    game = tmp_path / "game"
    game.mkdir()
    (game / "index.html").write_text("""<!doctype html>
        <button id="next">下一关</button><script>
        const button = document.querySelector("button");
        let presses = 0, clicks = 0;
        button.focus();
        button.onclick = event => { if (event.isTrusted) clicks++; };
        button.onkeydown = event => {
          if (event.code === "Enter" && ++presses === 2) event.preventDefault();
        };
        window.__ruojingInspect = () => ({presses, clicks});
        </script>""", encoding="utf-8")
    route = PlayScenario(name="键盘切关", steps=[
        dict(action="key", key="Enter", label=label, expect=dict(area="controls", path="clicks", value=count))
        for label, count in [("默认激活", 1), ("已取消", 1), ("再次激活", 2)]])
    result = asyncio.run(run_scenario(browser, game, tmp_path / "proof", route))
    assert result["ok"], (result["errors"], result["checks"])
    assert result["steps"][-1]["observation"]["state"] == {"presses": 3, "clicks": 2}


def test_preview_and_playtest_serve_javascript_despite_system_file_associations(tmp_path, monkeypatch):
    import mimetypes
    from contextlib import closing
    from ruojing.preview import PreviewServer

    files = {"main.js": b"export const value = 1", "scene.mjs": b"import './main.js'"}
    for name, data in files.items():
        (tmp_path / name).write_bytes(data)
    monkeypatch.setattr(mimetypes, "guess_type", lambda name: ("text/plain", None))
    with closing(PreviewServer(None)) as preview, game_server(tmp_path) as play, httpx.Client(trust_env=False) as http:
        url = preview.grant_files("script-test", files, "main.js", "http://localhost")
        for base in (url.rsplit("/", 1)[0], play):
            for name, data in files.items():
                response = http.get(f"{base}/{name}")
                assert response.content == data
                assert response.headers["content-type"] == "text/javascript; charset=utf-8"


def test_playtest_origin_cannot_read_creator_files_or_accept_writes(tmp_path):
    root = tmp_path / "game"
    root.mkdir()
    (root / "index.html").write_text("<h1>game</h1>", encoding="utf-8")
    (tmp_path / "settings.json").write_text("private", encoding="utf-8")
    with game_server(root) as origin, httpx.Client(trust_env=False) as client:
        page = client.get(origin)
        assert page.status_code == 200
        assert "sandbox" in page.headers["content-security-policy"]
        assert "connect-src 'self' blob: data:;" in page.headers["content-security-policy"]
        assert client.get(origin + "/api/settings").status_code == 404
        assert client.get(origin + "/%2e%2e/settings.json").status_code == 404
        assert client.put(origin + "/index.html", content="bad").status_code == 501
        assert (root / "index.html").read_text() == "<h1>game</h1>"


@pytest.mark.parametrize("stderr", [b"", b"GPU subprocess permission denied"])
def test_browser_start_failure_reports_exit_code_and_bounded_log(tmp_path, monkeypatch, stderr):
    from types import SimpleNamespace

    async def failed_browser(*args, **kwargs):
        assert "--enable-logging=stderr" in args and "--no-sandbox" not in args
        kwargs["stderr"].write(b"x" * 4000 + stderr if stderr else b"")
        kwargs["stderr"].flush()
        return SimpleNamespace(returncode=23)

    monkeypatch.setattr("ruojing.playtesting.start_process", failed_browser)
    root = tmp_path / "game"
    root.mkdir()
    result = asyncio.run(run_scenario("fixture-browser.exe", root, tmp_path / "evidence", scenario("desktop")))
    assert not result["ok"] and not result["screenshots"]
    message = result["errors"][0]
    assert "23" in message and "fixture-browser.exe" in message and len(message) < 3400
    assert ("GPU subprocess permission denied" in message) if stderr else ("未输出诊断日志" in message)


def test_replay_can_wait_for_observed_state_without_changing_fixed_waits():
    from ruojing.playtesting import ReplayStep, _act

    class Page:
        def __init__(self):
            self.phases = iter(["run", "pick"])

        async def evaluate(self, expression):
            return {"state": {"phase": next(self.phases)}}

    async def run():
        page, delays = Page(), []

        async def sleep(seconds):
            delays.append(seconds)

        wait = ReplayStep(action="wait", label="选卡", duration_ms=5000,
                          expect=dict(area="progress", path="phase", value="pick"))
        assert "wait_for_state" not in wait.model_dump()
        await _act(page, wait, False, sleep=sleep)
        until = ReplayStep(**wait.model_dump(), wait_for_state=True)
        await _act(page, until, False, sleep=sleep)
        assert delays == [5, 0.25]
        with pytest.raises(ValueError, match="等待状态超时.*pick.*run"):
            await _act(Page(), until.model_copy(update={"duration_ms": 5}), False)

    asyncio.run(run())


@pytest.mark.parametrize("invalid", [
    {"action": "click", "selector": "#start"}, {"hold": ["KeyA"]}, {"duration_ms": 0},
    {"expect": None}, {"expect": {"area": "progress", "path": "phase", "operator": "changed"}},
])
def test_replay_state_wait_requires_bounded_idle_equality(invalid):
    from ruojing.playtesting import ReplayStep

    step = dict(action="wait", label="选卡", wait_for_state=True,
                expect=dict(area="progress", path="phase", value="pick"))
    with pytest.raises(ValueError, match="wait_for_state"):
        ReplayStep(**{**step, **invalid})


def test_protocol_timeout_reports_method_and_deadline(monkeypatch):
    from ruojing.playtesting import BrowserProtocolError, CDP

    class Socket:
        async def send(self, message):
            pass

        async def __aiter__(self):
            await asyncio.Event().wait()
            yield ""

    async def run():
        cdp = CDP(Socket())
        try:
            monkeypatch.setitem(cdp.timeouts, "Page.captureScreenshot", 0.01)
            with pytest.raises(BrowserProtocolError, match=r"Page.captureScreenshot.*超时.*0\.01"):
                await cdp.send("Page.captureScreenshot")
            assert not cdp.pending
        finally:
            await cdp.close()

    asyncio.run(run())


def test_replay_only_credits_actual_screenshot_time():
    from ruojing.playtesting import CDP, _capture_still

    class Tab:
        timeouts = CDP.PAGE_TIMEOUTS

        async def send(self, method, params):
            assert method == "Page.captureScreenshot" and params == {"format": "png"}
            await asyncio.sleep(.01)
            return {"data": "frame"}

    async def check():
        async with asyncio.timeout(5) as deadline:
            original = deadline.when()
            await _capture_still(Tab(), {"format": "png"})
            assert deadline.when() == original
            before = asyncio.get_running_loop().time()
            shot = await _capture_still(Tab(), {"format": "png"}, deadline)
            elapsed = asyncio.get_running_loop().time() - before
            assert shot["data"] == "frame"
            assert 0 < deadline.when() - original <= elapsed + .001

    asyncio.run(check())


def test_browser_start_and_page_navigation_have_separate_timeouts(tmp_path, monkeypatch):
    from contextlib import asynccontextmanager
    from types import SimpleNamespace
    from ruojing import playtesting

    visits = []

    async def launch(*args, **kwargs):
        return SimpleNamespace(returncode=0)

    async def port(*args):
        await asyncio.sleep(0)
        visits.append("port")
        return ["9222", "/fixture"]

    @asynccontextmanager
    async def connection(*args, **kwargs):
        await asyncio.sleep(0)
        visits.append("connected")
        yield object()

    class Tab:
        def __init__(self, *args):
            self.errors, self.console_logs, self.blocked = [], [], []

        async def send(self, method, *args, **kwargs):
            if method == "Page.navigate":
                visits.append("navigate")
                await asyncio.sleep(0)
                pytest.fail("Expected the gameplay deadline to apply to navigation")
            return {"targetId": "page", "sessionId": "session"}

        async def close(self):
            visits.append("closed")

    monkeypatch.setattr(playtesting, "SCENARIO_TIMEOUT_SECONDS", 0)
    monkeypatch.setattr(playtesting, "start_process", launch)
    monkeypatch.setattr(playtesting, "_debug_port", port)
    monkeypatch.setattr(playtesting, "connect", connection)
    monkeypatch.setattr(playtesting, "CDP", Tab)
    result = asyncio.run(run_scenario("fixture-browser.exe", tmp_path, tmp_path / "out", scenario("desktop")))
    assert visits == ["port", "connected", "navigate", "closed"]
    assert not result["ok"] and result["errors"] == ["试玩超时"]


def test_launcher_exit_is_not_a_browser_start_failure(tmp_path, capsys):
    from types import SimpleNamespace
    from ruojing import playtesting

    log = tmp_path / "browser.log"
    log.write_bytes(b"")
    profile = tmp_path / "profile"
    profile.mkdir()

    async def test():
        # 启动器先以 0 退出，被移交的浏览器随后才发布调试端口：仍应连上浏览器。
        waiting = asyncio.create_task(playtesting._debug_port(profile, SimpleNamespace(returncode=0), "fixture.exe", log))
        await asyncio.sleep(0.3)
        (profile / "DevToolsActivePort").write_text("9222\n/devtools/browser/fixture", encoding="utf-8")
        assert await asyncio.wait_for(waiting, 5) == ["9222", "/devtools/browser/fixture"]

    asyncio.run(test())
    captured = capsys.readouterr()
    assert not captured.out and "调试端口" in captured.err


def test_launcher_exit_without_port_still_reports_a_bounded_failure(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from ruojing import playtesting

    monkeypatch.setattr(playtesting, "BROWSER_EXIT_GRACE", 0.3)
    log = tmp_path / "browser.log"
    log.write_bytes(b"")
    profile = tmp_path / "profile"
    profile.mkdir()

    async def test():
        with pytest.raises(ValueError, match="退出码 0"):
            await playtesting._debug_port(profile, SimpleNamespace(returncode=0), "fixture.exe", log)

    asyncio.run(test())


def test_nonzero_launcher_exit_fails_without_waiting(tmp_path):
    from types import SimpleNamespace
    from ruojing import playtesting

    log = tmp_path / "browser.log"
    log.write_bytes(b"")
    profile = tmp_path / "profile"
    profile.mkdir()

    async def test():
        with pytest.raises(ValueError, match="退出码 7"):
            await playtesting._debug_port(profile, SimpleNamespace(returncode=7), "fixture.exe", log)

    asyncio.run(test())


@pytest.mark.parametrize("long_messages", [False, True])
def test_console_tail_is_bounded_and_continues_after_error_limit(long_messages):
    from ruojing.playtesting import CDP

    class Socket:
        async def __aiter__(self):
            for i in range(100):
                yield json.dumps({"method": "Runtime.consoleAPICalled", "params": {
                    "type": "error" if i < 40 else "log",
                    "args": [{"value": str(i) + ("x" * 2000 if long_messages else "")}]}})
            yield json.dumps({"method": "Runtime.consoleAPICalled", "params": {
                "type": "warning", "args": [{"description": "Object"}, {"unserializableValue": "NaN"}]}})

    async def test():
        cdp = CDP(Socket())
        await cdp.reader
        entries = list(cdp.console_logs)
        assert len(cdp.errors) == 30 and all(len(error) <= 1500 for error in cdp.errors)
        assert entries[-1]["level"] == "warning" and entries[-1]["text"] == "Object NaN"
        assert entries[-2]["text"].startswith("99")
        assert all(0 <= entry["elapsed_ms"] <= entries[-1]["elapsed_ms"] for entry in entries)
        assert len(entries) <= 50 and sum(len(entry["text"]) for entry in entries) <= 8000
        assert all(len(entry["text"]) <= 500 for entry in entries)
        if not long_messages:
            assert len(entries) == 50 and entries[0]["text"] == "51"
        await cdp.close()

    asyncio.run(test())


@pytest.mark.parametrize("outcome", ["passed", "assertion", "error", "timeout"])
def test_real_browser_failure_response_includes_console_tail(services, monkeypatch, outcome):
    from ruojing import playtesting
    from ruojing.tools.playtest import play_game

    svc = services(lambda *_: reply(""))
    project = svc.storage.create_project("console diagnostics", "web", "2d")
    browser = svc.engine_for(project).browser()
    if not browser:
        pytest.skip("需要已安装的 Chromium/Edge/Chrome")
    ctx = ToolContext(svc, project["id"], role="playtester")
    code = "console.error('fatal diagnostic');" if outcome == "error" else ""
    svc.storage.write_game_file(project["id"], "index.html", """<!doctype html><h1>ready</h1><script>
        for(let i=0;i<60;i++) console.log('boot '+i);
        console.warn('restart pending');
        window.__ruojingInspect=()=>({phase:'ready'});
        """ + code + "</script>")
    if outcome == "timeout":
        original = playtesting.CDP.evaluate

        async def timeout_observation(self, expression, **kwargs):
            result = await original(self, expression, **kwargs)
            if expression == playtesting.OBSERVE:
                raise TimeoutError("fixture observation timeout")
            return result

        monkeypatch.setattr(playtesting.CDP, "evaluate", timeout_observation)
    steps = PlayScenario(name="console evidence", steps=[dict(action="inspect", label="初始状态", duration_ms=0,
        expect=dict(area="start", path="phase", value="playing" if outcome == "assertion" else "ready"))])
    output = asyncio.run(play_game(ctx, steps))
    summary = json.loads(output.text)
    report = json.loads((svc.storage.project_dir(project["id"]) / summary["directory"] / "report.json").read_text(encoding="utf-8"))
    assert summary["ok"] is (outcome == "passed")
    assert len(report["console_logs"]) == 50
    assert any(entry["text"] == "boot 59" for entry in report["console_logs"])
    assert any(entry["level"] == "warning" and entry["text"] == "restart pending" for entry in report["console_logs"])
    if outcome == "passed":
        assert "console_logs" not in summary
    else:
        assert summary["console_logs"] == report["console_logs"]
        assert ctx.state["playtests"][summary["id"]]["console_logs"] == report["console_logs"]
    if outcome == "assertion":
        assert not summary["errors"] and not summary["checks"][0]["passed"]
    elif outcome == "error":
        assert "fatal diagnostic" in summary["errors"]
    elif outcome == "timeout":
        assert "fixture observation timeout" in summary["errors"] and not summary["screenshots"]


@pytest.mark.parametrize("mode", ["missing", "non_callable", "text", "inspect", "delayed"])
def test_real_browser_checks_required_probe_after_initialization_before_inputs(tmp_path, monkeypatch, mode):
    from ruojing import playtesting

    browser = WebEngine(Settings(tmp_path / "settings.json")).browser()
    if not browser:
        pytest.skip("需要已安装的 Chromium/Edge/Chrome")
    root = tmp_path / "game"
    root.mkdir()
    hook = {
        "non_callable": "window.__ruojingInspect=42;",
        "delayed": "window.__ruojingReady=false; setTimeout(()=>{window.__ruojingInspect=()=>({phase}); window.__ruojingReady=true;},400);",
    }.get(mode, "")
    (root / "index.html").write_text("""<!doctype html><button id="start">start</button><script>
        let phase='ready'; console.warn('probe initialization');
        document.querySelector('button').onclick=()=>{phase='done';document.querySelector('button').textContent=phase;};
        """ + hook + "</script>", encoding="utf-8")
    expectation = dict(area="start", value="done", **(
        dict(source="text", operator="contains") if mode == "text" else dict(path="phase")))
    steps = PlayScenario(name="预检观测接口", steps=[
        dict(action="click", label="开始操作", selector="#start", duration_ms=0),
        dict(action="inspect", label="检查结果", duration_ms=0, **({} if mode == "inspect" else dict(expect=expectation))),
    ])
    performed = []
    original = playtesting.perform

    async def track(cdp, step):
        performed.append(step.label)
        await original(cdp, step)

    monkeypatch.setattr(playtesting, "perform", track)
    result = asyncio.run(run_scenario(browser, root, tmp_path / "evidence", steps))
    if mode in {"missing", "non_callable"}:
        assert not result["ok"] and not performed and not result["steps"] and not result["screenshots"]
        assert any("__ruojingInspect" in error and "state 断言" in error for error in result["errors"])
        assert any(entry["text"] == "probe initialization" for entry in result["console_logs"])
    else:
        assert result["ok"] and len(performed) == 2, result
        assert result["input_actions"] == ["click"]
        assert all(check["passed"] for check in result["checks"])


def test_browser_counts_only_new_confirmed_events(tmp_path, monkeypatch):
    from conftest import creator_client
    browser = WebEngine(Settings(tmp_path / "settings.json")).browser()
    if not browser:
        pytest.skip("requires a Chromium browser")
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path / "data"))
    with creator_client(monkeypatch) as client:
        result = client.post("/api/templates/tpl_000000001003/remix", json={"name": "确认事件"})
        assert result.status_code == 201, result.text
        game = client.app.state.services.storage.game_dir(result.json()["project"]["id"])
        steps = [dict(action="click", selector="#start", label="开始")]
        for key, event, count in (("ArrowUp", "tree_hit", 1), ("ArrowUp", "tree_hit", 0), ("ArrowRight", "updraft_caught", 1)):
            steps.append(dict(action="key", label=event, key=key, duration_ms=30,
                              expect=dict(area="feedback", source="event", path=event, value=count)))
        result = asyncio.run(run_scenario(browser, game, tmp_path / "events", PlayScenario(name="事件试玩", steps=steps)))
        assert result["ok"], result
        assert [c["actual"] for c in result["checks"] if c.get("source") == "event"] == [1, 0, 1]
    expect = Expectation(area="feedback", source="event", path="tree_hit", value=0)
    lost = check_expectation(expect, {"state": {"event_seq": 3}}, {"state": {"event_seq": 6, "events": []}})
    assert not lost["passed"] and lost["actual"] is None


def test_real_browser_waits_for_temporarily_locked_debugger_file(tmp_path, monkeypatch):
    browser = WebEngine(Settings(tmp_path / "settings.json")).browser()
    if not browser:
        pytest.skip("需要已安装的 Chromium/Edge/Chrome")
    root = tmp_path / "game"
    root.mkdir()
    (root / "index.html").write_text(GAME.replace("RESTART", "start"), encoding="utf-8")
    original, locked = Path.read_text, []

    def read(path, *args, **kwargs):
        if path.name == "DevToolsActivePort" and path.exists() and not locked:
            locked.append(path)
            raise PermissionError("simulated temporary Chromium write lock")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read)
    result = asyncio.run(run_scenario(browser, root, tmp_path / "evidence", scenario("desktop")))
    assert len(locked) == 1 and result["ok"] and not result["errors"], result


def test_real_browser_visual_capture_waits_for_assets_and_reuses_seed(tmp_path):
    browser = WebEngine(Settings(tmp_path / "settings.json")).browser()
    if not browser:
        pytest.skip("需要已安装的 Chromium/Edge/Chrome")
    root = tmp_path / "game"
    root.mkdir()
    (root / "index.html").write_text('''<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
        <h1>Visual fixture</h1><script>
        const sample = Math.random(); let phase='loading'; window.__ruojingReady=false;
        window.__ruojingInspect=()=>({phase,sample,width:innerWidth,height:innerHeight});
        setTimeout(()=>{phase='ready';window.__ruojingReady=true;},350);
        </script>''', encoding="utf-8")
    steps = PlayScenario(name="受控视觉截图", seed=17, width=800, height=600,
                         steps=[dict(action="inspect", label="资源就绪", expect=dict(area="layout", path="phase", value="ready"))])
    first = asyncio.run(run_scenario(browser, root, tmp_path / "first", steps))
    second = asyncio.run(run_scenario(browser, root, tmp_path / "second", steps))
    assert first["ok"] and second["ok"], (first, second)
    assert first["initial"]["state"]["phase"] == "ready"
    assert first["initial"]["state"]["sample"] == second["initial"]["state"]["sample"]
    assert first["capture_environment"] == dict(width=800, height=600, device_scale_factor=1, seed=17,
                                               touch_emulation_enabled=False)
    assert first["screenshots"][0]["width"] == 800 and first["screenshots"][0]["height"] == 600


def test_audio_check_identity_input_copy_and_limits():
    from ruojing.playtesting import scenario_key
    core = dict(action="key", key="KeyC", hold=["ShiftLeft"], duration_ms=500, label="拾取", purpose="core",
                expect=dict(area="progress", path="score", operator="greater_than", value=0))
    route = PlayScenario(name="复测", steps=[core])
    old = route.model_dump(exclude={"audio_check"})
    assert scenario_key(old) == scenario_key(route.model_dump())
    auto = PlayScenario(**old, audio_check={})
    assert scenario_key({**old, "audio_check": {}}) == scenario_key(auto.model_dump()) != scenario_key(old)
    _, cycle = auto.audio_route()
    for step in [cycle.steps[1], cycle.steps[3]]:
        assert (step.hold, step.duration_ms, step.key) == (["ShiftLeft"], 500, "KeyC")
    with pytest.raises(ValueError, match="core_step_index"):
        PlayScenario(**old, audio_check={"core_step_index": 1}).audio_route()
    with pytest.raises(ValueError):
        PlayScenario(name="超额", steps=[dict(action="inspect", label="前置")] * 39 + [core], audio_check={}).audio_route()


def test_detected_audio_selects_effective_core_and_preserves_bounded_main_route():
    from ruojing.playtesting import _infer_audio_route

    core = dict(action="key", key="KeyC", hold=["ShiftLeft"], label="拾取", purpose="core",
                expect=dict(area="progress", path="score", operator="greater_than", value=0))
    route = PlayScenario(name="两次拾取", steps=[core, core])
    unchanged = dict(mute_selector="#mute", check=dict(previous=1, actual=1, passed=True))
    changed = dict(mute_selector="#mute", check=dict(previous=1, actual=2, passed=True))
    (index, trial), issue = _infer_audio_route(route, [unchanged, changed], route.audio_core_indices(), 1)
    assert issue is None and index == 1 and trial.steps[-1].hold == ["ShiftLeft"]
    plan, issue = _infer_audio_route(route, [unchanged, unchanged], route.audio_core_indices(), 1)
    assert plan is None and issue["reason"] == "input_unconfirmed"
    full = PlayScenario(name="完整主路线", steps=[core] * 40)
    plan, issue = _infer_audio_route(full, [changed] * 40, full.audio_core_indices(), 1)
    assert plan is None and issue["reason"] == "route_budget" and "44" in issue["detail"]


def test_mobile_ending_diagnoses_a_trusted_click_on_the_replacement_button(tmp_path):
    from ruojing.runtime.agent_delivery import assess_routes

    browser = WebEngine(Settings(tmp_path / "settings.json")).browser()
    if not browser:
        pytest.skip("Chromium unavailable")
    game = tmp_path / "game"
    game.mkdir()
    (game / "index.html").write_text("""<!doctype html><meta name=viewport content="width=device-width,initial-scale=1">
        <style>button {position:absolute;left:30px;top:80px;width:120px;height:64px;touch-action:none}</style>
        <button id="up">滑动</button><button id="restart" hidden>重开</button><script>
        let phase = 'playing';
        const move = document.querySelector('#up'), restart = document.querySelector('#restart');
        window.__ruojingInspect = () => ({phase});
        move.onpointerdown = event => {
          event.preventDefault();
          setTimeout(() => { phase = 'won'; move.hidden = true; restart.hidden = false; }, 40);
        };
        restart.onclick = () => { phase = 'playing'; move.hidden = false; restart.hidden = true; };
        </script>""", "utf-8")
    scenario = PlayScenario(name="mobile-A", device="mobile", steps=[
        dict(action="inspect", label="choice-result", capture=True, expect=dict(area="controls", value="playing")),
        dict(action="touch", selector="#up", duration_ms=220, label="最后滑动", expect=dict(area="ending", value="won"))])
    report = asyncio.run(run_scenario(browser, game, tmp_path / "touch", scenario, production=True))
    assert not report["ok"] and report["checks"][1]["actual"] == "playing", report["errors"]
    failure = report["checks"][1]["touch_retarget"]
    assert (failure["pressed"], failure["clicked"]) == ("up", "restart")
    assert report["steps"][1]["check"]["touch_retarget"] == failure
    report["scenario"] = scenario.model_dump()
    _, issues, failed = assess_routes({"mobile-A": scenario}, [report], {})
    assert failed and any("#up" in issue and "#restart" in issue for issue in issues)


def test_short_peak_collects_browser_intervals_without_extending_main_route(tmp_path):
    from ruojing.playtesting import _run_page

    engine = WebEngine(Settings(tmp_path / "settings.json"))
    browser = engine.browser()
    if not browser:
        pytest.skip("Chromium unavailable")
    game = tmp_path / "game"
    game.mkdir()
    (game / "index.html").write_text(GAME.replace("RESTART", "start"), "utf-8")
    route = PlayScenario(name="短峰值片段", steps=[dict(action="click", selector="#start", label="开始",
        duration_ms=0, purpose="peak", expect=dict(area="start", path="phase", value="playing"))])
    report = asyncio.run(run_scenario(browser, game, tmp_path / "play", route, production=True))
    assert report["ok"] and len(report["steps"]) == 1, report["errors"]
    assert not report["performance"]["frames"]["sufficient_sample"]
    trial = report["performance_trial"]
    assert trial["ok"] and trial["source_step"] == 0, trial["errors"]
    assert trial["performance"]["frames"]["sample_count"] >= 60
    # A long menu prefix cannot supply the missing gameplay frames on a short replay budget.
    with_menu = PlayScenario(name=route.name, steps=[
        dict(action="wait", label="停在菜单", duration_ms=1400), *route.steps])
    limited = asyncio.run(_run_page(browser, game, tmp_path / "short-budget", with_menu,
        production=True, capture_frames=False, peak_budget_ms=150))
    assert limited["ok"], limited["errors"]
    assert not limited["performance"]["frames"]["sufficient_sample"]


def test_explicit_keyframes_are_bounded_before_browser_start():
    with pytest.raises(ValueError, match="关键帧"):
        PlayScenario(name="关键画面", steps=[dict(action="inspect", label=str(i), capture=True) for i in range(8)])


def test_framing_is_bounded_and_preserves_legacy_routes_and_audio_replays():
    from ruojing.playtesting import scenario_key

    step = dict(action="key", label="瞄准出口", purpose="core", capture=True,
                expect=dict(area="controls", path="aim", value="exit"))
    plain = PlayScenario(name="取景检查", steps=[step]).model_dump()
    assert "framing" not in plain["steps"][0]
    empty = copy.deepcopy(plain)
    empty["steps"][0]["framing"] = []
    assert scenario_key(empty) == scenario_key(plain)
    route = PlayScenario(name="取景检查", steps=[dict(step, framing=["exit", "aim.point"])])
    assert scenario_key(route.model_dump()) != scenario_key(plain)
    assert all(not item.framing for item in route.audio_route()[1].steps)
    assert route.steps[0].framing == ["exit", "aim.point"]
    for targets in [[""], ["hero", "hero"], ["a" * 65], ["foo()"], ["one", "two", "three", "four", "five"]]:
        with pytest.raises(ValueError, match="framing"):
            PlayScenario(name="无效取景", steps=[dict(step, framing=targets)])
    with pytest.raises(ValueError, match="capture"):
        PlayScenario(name="没有截图", steps=[dict(step, capture=False, framing=["exit"])])


def test_real_browser_framing_is_advisory_and_bound_to_selected_screenshots(services, monkeypatch):
    from ruojing.tools.playtest import VisualReviewArgs, play_game, review_playtest

    svc = services(lambda *_: reply(""))
    project = svc.storage.create_project("取景观测", "web", "2d")
    if not svc.engine_for(project).browser():
        pytest.skip("需要已安装的 Chromium/Edge/Chrome")
    ctx = ToolContext(svc, project["id"], role="playtester")
    svc.storage.write_game_file(project["id"], "index.html", """<!doctype html>
        <button id="start">开始</button><div style="position:fixed;left:200px;top:50px;width:400px;height:150px">出口</div>
        <script>
        window.__ruojingInspect = () => ({phase: window.__ruojingFraming ? 'playing' : 'menu'});
        document.querySelector('button').onclick = () => {
          window.__ruojingFraming = id => {
            if (id === 'exit') {
              const box = document.querySelector('div').getBoundingClientRect();
              return [[box.left, box.top], [box.right, box.bottom]].map(([left, top]) =>
                [2 * left / innerWidth - 1, 1 - 2 * top / innerHeight, 0]);
            }
            if (id === 'broken') throw Error('unavailable');
            if (id === 'async') return Promise.resolve([[0,0,0]]);
            return {edge:[[0,0.95,0]], clipped:[[-1.1,0,0],[-0.5,0,0]], away:[[1.1,0,0]],
              rear:[[0,0,1.1]], near:[[0,0,-1.1],[0,0,0]], malformed:[[0,0]], nan:[[NaN,0,0]],
              huge:Array(257).fill([0,0,0])}[id];
          };
        };
        </script>""")
    route = PlayScenario(name="出口与视锥", width=800, height=400, steps=[
        dict(action="inspect", label="未接入", capture=True, framing=["exit"]),
        dict(action="click", label="进入", selector="#start", capture=True, framing=["exit", "edge", "clipped", "away"],
             expect=dict(area="start", value="playing")),
        dict(action="inspect", label="普通截图", capture=True),
        dict(action="inspect", label="深度", capture=True, framing=["rear", "near", "malformed", "nan"]),
        dict(action="inspect", label="不可观测", capture=True, framing=["missing", "broken", "huge", "async"])])
    summary = json.loads(asyncio.run(play_game(ctx, route)).text)
    assert summary["ok"] and len(summary["checks"]) == 1 and not summary["errors"]
    initial, missing, entered, normal, depth, invalid = summary["screenshots"]
    assert "framing" not in initial and "framing" not in normal
    assert missing["framing"]["targets"][0]["status"] == "unknown"
    sample = entered["framing"]
    assert (entered["step_index"], sample["width"], sample["height"]) == (1, 800, 400)
    assert [item["status"] for item in sample["targets"]] == ["safe", "edge", "clipped", "outside"]
    assert sample["targets"][0] == dict(id="exit", status="safe", points=2, bounds_px=[200, 50, 600, 200], depth=[0, 0])
    assert sample["targets"][2]["bounds_px"][0] == -40
    assert [item["status"] for item in depth["framing"]["targets"]] == ["outside", "clipped", "unknown", "unknown"]
    assert all(item["status"] == "unknown" and item["reason"] for item in invalid["framing"]["targets"])

    async def vision(messages, **kwargs):
        texts = [part["text"] for part in messages[0]["content"] if part["type"] == "text"]
        projection, = [text for text in texts if "bounds_px" in text]
        assert entered["file"] in projection and json.dumps(sample, ensure_ascii=False) in projection
        return reply(json.dumps(dict(observations="出口在画面内", issues=[], limitations="仅核对截图", assessments=[])))

    monkeypatch.setattr(ctx, "chat", vision)
    asyncio.run(review_playtest(ctx, VisualReviewArgs(evidence_id=summary["id"], focus="核实出口", frame_files=[entered["file"]])))


def test_controlled_setup_requires_seed_and_preserves_old_scenario_keys():
    from ruojing.playtesting import scenario_key
    setup = dict(scene="room", state="hurt", camera="front", time_ms=400)
    old = dict(name="受伤画面", steps=[dict(action="inspect", label="受伤")])
    assert scenario_key(old) == scenario_key({**old, "visual_setup": None})
    with pytest.raises(ValueError, match="seed"):
        PlayScenario(**old, visual_setup=setup)
    assert scenario_key({**old, "seed": 1, "visual_setup": setup}) != scenario_key({**old, "seed": 1})


def test_real_browser_controlled_checkpoint_fixes_state_camera_and_time(tmp_path):
    from ruojing.visual import digest
    browser = WebEngine(Settings(tmp_path / "settings.json")).browser()
    if not browser:
        pytest.skip("需要已安装的 Chromium/Edge/Chrome")
    root = tmp_path / "game"
    root.mkdir()
    (root / "index.html").write_text('''<!doctype html><h1>受控场景</h1><script>
        let state={phase:'menu'};
        window.__ruojingInspect=()=>state;
        window.__ruojingVisualCheckpoint=async function(setup){
          await new Promise(resolve=>setTimeout(resolve,120));
          state={...setup,frozen:true,sample:Math.random()};
          document.querySelector('h1').textContent=JSON.stringify(state);
          return state;
        };
        </script>''', encoding="utf-8")
    setup = dict(scene='room";window.injected=true;//', state="hurt", camera="front", time_ms=400)
    scenario = PlayScenario(name="固定受伤画面", seed=23, visual_setup=setup,
        steps=[dict(action="inspect", label="受伤", expect=dict(area="feedback", path="state", value="hurt"))])
    first = asyncio.run(run_scenario(browser, root, tmp_path / "first", scenario))
    second = asyncio.run(run_scenario(browser, root, tmp_path / "second", scenario))
    assert first["ok"] and second["ok"], (first["errors"], second["errors"])
    assert first["initial"]["state"] == second["initial"]["state"]
    assert first["capture_environment"]["checkpoint_ack"] == {**setup, "seed": 23, "frozen": True}
    assert digest((tmp_path / "first" / first["screenshots"][0]["file"]).read_bytes()) == digest((tmp_path / "second" / second["screenshots"][0]["file"]).read_bytes())
    # Unsupported projects must fail explicitly, never silently use the default scene.
    (root / "index.html").write_text("<!doctype html><h1>No checkpoint hook</h1>", encoding="utf-8")
    unsupported = asyncio.run(run_scenario(browser, root, tmp_path / "unsupported", scenario))
    assert not unsupported["ok"] and not unsupported["screenshots"]
    assert any("未确认受控视觉" in error for error in unsupported["errors"])


def test_real_browser_marks_input_reload_and_observes_the_initialized_replacement(tmp_path):
    browser = WebEngine(Settings(tmp_path / "settings.json")).browser()
    if not browser:
        pytest.skip("需要已安装的 Chromium/Edge/Chrome")
    root = tmp_path / "game"
    root.mkdir()
    (root / "index.html").write_text('''<!doctype html><button id="reload">重新载入</button><script>
        const reload = performance.getEntriesByType('navigation')[0].type === 'reload';
        let phase = reload ? 'loading' : 'menu';
        window.__ruojingInspect = () => ({phase});
        if (reload) {
          window.__ruojingReady = false;
          setTimeout(() => { phase = 'restored'; window.__ruojingReady = true }, 650);
        }
        document.querySelector('#reload').onclick = () => location.reload();
        </script>''', encoding="utf-8")
    scenario = PlayScenario(name="等候重载", steps=[
        dict(action="click", selector="#reload", duration_ms=60, label="重载",
             expect=dict(area="progress", path="phase", value="restored")),
        dict(action="inspect", label="已恢复", duration_ms=0)])
    result = asyncio.run(run_scenario(browser, root, tmp_path / "evidence", scenario))
    assert result["ok"], (result["errors"], result["checks"])
    assert result["initial"]["state"]["phase"] == "menu"
    assert result["steps"][0]["reloaded"] and not result["steps"][1].get("reloaded")


def test_real_browser_keeps_late_keyframes_and_waits_for_new_scene_resources(tmp_path):
    browser = WebEngine(Settings(tmp_path / "settings.json")).browser()
    if not browser:
        pytest.skip("需要已安装的 Chromium/Edge/Chrome")
    root = tmp_path / "game"
    root.mkdir()
    (root / "index.html").write_text('''<!doctype html><button id="scene">展开菜单</button><script>
        let phase='ready'; window.__ruojingInspect=()=>({phase});
        document.querySelector('button').onclick=()=>{window.__ruojingReady=false;phase='loading';
          setTimeout(()=>{phase='menu';window.__ruojingReady=true;},400);};
        </script>''', encoding="utf-8")
    scenario = PlayScenario(name="后段关键画面", steps=[
        *[dict(action="inspect", label=f"普通断言{i}", duration_ms=0,
               expect=dict(area="layout", path="phase", value="ready")) for i in range(9)],
        dict(action="click", selector="#scene", duration_ms=0, label="菜单展开", capture=True),
        dict(action="inspect", label="完成", duration_ms=0)])
    result = asyncio.run(run_scenario(browser, root, tmp_path / "evidence", scenario))
    assert result["ok"], result["errors"]
    assert len(result["screenshots"]) == 8
    frame = next(item for item in result["screenshots"] if item["label"] == "菜单展开")
    assert frame["state"]["phase"] == "menu" and frame["step_index"] == 9
    assert result["screenshots"][-1]["label"] == "完成"


@pytest.mark.parametrize("device,broken", [("desktop", False), ("mobile", False), ("desktop", True)])
def test_real_browser_finds_broken_restart_without_script_errors(tmp_path, device, broken):
    engine = WebEngine(Settings(tmp_path / "settings.json"))
    browser = engine.browser()
    if not browser:
        pytest.skip("需要已安装的 Chromium/Edge/Chrome")
    root = tmp_path / "game"
    root.mkdir()
    (root / "index.html").write_text(GAME.replace("RESTART", "()=>{}" if broken else "start"), encoding="utf-8")
    assert asyncio.run(engine.validate(root)).ok
    result = asyncio.run(run_scenario(browser, root, tmp_path / "evidence", scenario(device)))
    assert not result["errors"], result
    assert result["ok"] is not broken, result
    assert result["screenshots"]
    if broken:
        assert any(check["area"] == "restart" and not check["passed"] for check in result["checks"])
    else:
        assert all(check["passed"] for check in result["checks"])
    assert all((tmp_path / "evidence" / frame["file"]).stat().st_size > 100 for frame in result["screenshots"])


def evidence(ctx, device):
    return dict(id="pt_" + ("a" if device == "desktop" else "b") * 32, device=device, name="夹具", ok=True,
        revision=ctx.services.storage.game_revision(ctx.project_id), errors=[], screenshots=[], report_url="/fixture",
        checks=[dict(area=area, passed=True) for area in ("start", "controls", "progress", "ending", "restart")],
        input_actions=["key" if device == "desktop" else "touch"], visual_review={"observations": "夹具"})


def test_experience_gate_rejects_missing_failed_stale_and_partial_evidence(services):
    svc = services(lambda *_: reply(""))
    pid = svc.storage.create_project("体验门禁", "web", "2d")["id"]
    ctx = ToolContext(svc, pid, role="playtester")
    records = [evidence(ctx, device) for device in ("desktop", "mobile")]
    pristine = {record["id"]: record for record in records}
    args = ExperienceArgs(passed=True, summary="通过", evidence_ids=list(pristine))

    async def test():
        with pytest.raises(ToolFailure):
            await report_experience(ctx, args)
        for change in (lambda data: data.pop(records[1]["id"]),
                       lambda data: data[records[0]["id"]].update(ok=False),
                       lambda data: data[records[0]["id"]].update(revision="old"),
                       lambda data: data[records[1]["id"]].update(input_actions=["click"]),
                       lambda data: data[records[0]["id"]].pop("visual_review"),
                       lambda data: data[records[1]["id"]].update(checks=[
                           {**check, "operator": "unchanged"} if check["area"] == "controls" else check
                           for check in data[records[1]["id"]]["checks"]]),
                       lambda data: data[records[1]["id"]].update(checks=[])):
            ctx.state["playtests"] = copy.deepcopy(pristine)
            change(ctx.state["playtests"])
            with pytest.raises(ToolFailure):
                await report_experience(ctx, args)
            assert "experience" not in ctx.state
        ctx.state["playtests"] = copy.deepcopy(pristine)
        await report_experience(ctx, args)
        assert ctx.state["experience"]["passed"]

    asyncio.run(test())


def test_controlled_visual_evidence_never_proves_real_gameplay(services):
    from ruojing.acceptance import evaluate_criteria, normalize_contract
    svc = services(lambda *_: reply(""))
    pid = svc.storage.create_project("预设不能替代实测", "web", "2d")["id"]
    ctx = ToolContext(svc, pid, role="playtester")
    records = [evidence(ctx, device) for device in ("desktop", "mobile")]
    for entry in records:
        entry["scenario"] = dict(visual_setup=dict(scene="level", state="won", camera="front", time_ms=0))
        for check in entry["checks"]:
            check["criterion_id"] = "ending"
    ctx.state["playtests"] = {entry["id"]: entry for entry in records}
    with pytest.raises(ToolFailure, match="缺少成功的玩法断言"):
        asyncio.run(report_experience(ctx, ExperienceArgs(passed=True, summary="声称预设过关", evidence_ids=list(ctx.state["playtests"]))))
    ctx.state["acceptance"] = normalize_contract(dict(goal="真实过关", criteria=[dict(
        id="ending", description="真实过关", method="playtest", procedure="正常操作到达结算")]), "web")
    ctx.state["acceptance_playtests"] = records
    assert evaluate_criteria(ctx, [])[0]["status"] == "unverified"


def test_experience_failure_triggers_engineer_fix_and_new_playtest(services, scripted_playtesting, monkeypatch):
    from ruojing.tools import playtest
    from test_team import passing_build

    async def browser(executable, root, output, steps):
        result = await scripted_playtesting(executable, root, output, steps)
        if not (root / "fixed.txt").is_file():
            result["ok"] = False
            result["checks"][-1]["passed"] = False
        return result

    monkeypatch.setattr(playtest, "run_scenario", browser)

    def model(messages, tools):
        if not tools:
            return reply("交付记录")
        role = role_of(messages)
        if role.startswith("制作人"):
            return reply("", call("submit_plan", summary="制作", tasks=[dict(id="build", role="web_engineer", title="制作", instructions="制作")]))
        if role.startswith("HTML5") and "修复" in messages[1]["content"] and not tool_results(messages):
            return reply("", call("write_file", path="fixed.txt", content="fixed"))
        if role.startswith("QA"):
            return reply("", call("engine_validate"), call("engine_run"), call("report_qa", passed=True, summary="通过"))
        return reply("实现完成")

    svc = services(model)
    svc.build = passing_build
    pid = svc.storage.create_project("修复循环", "web", "2d", quality="low")["id"]

    async def test():
        team = Team(svc)
        run = team.start(pid, "完整制作小游戏")
        await team.active[run["id"]]
        assert run["status"] == "completed", run["error"]
        experiences = [task for task in run["tasks"] if task["role"] == "playtester"]
        assert [task["experience"]["passed"] for task in experiences] == [False, True]
        assert experiences[1]["regression_scenarios"] == [entry["scenario"] for entry in experiences[0]["experience"]["evidence"]]
        assert experiences[1]["acceptance_hash"] == experiences[0]["acceptance_hash"]
        assert experiences[0]["experience"]["revision"] != experiences[1]["experience"]["revision"]
        assert run["recovery"]["fixes"] == 1
        assert any(task["termination_reason"] == "experience_gate" for task in run["tasks"])
        svc.storage.write_game_file(pid, "later.txt", "changed")
        assert team._delivery_state(run)[0] == "incomplete"

    asyncio.run(test())


def test_visual_usage_and_evidence_survive_durable_tool_replay(services, monkeypatch):
    from pydantic import BaseModel
    from ruojing.runtime.agent import Agent
    from ruojing.runtime.roles import Role
    from ruojing.runtime.rollout import SessionJournal
    from ruojing.runtime.tools import ToolOutput, ToolRegistry

    class Args(BaseModel):
        pass

    svc = services(lambda m, t: reply("完成") if tool_results(m) else reply("", call("visual")))
    pid = svc.storage.create_project("用量与证据恢复", "web", "2d")["id"]
    registry = ToolRegistry()
    calls = []

    @registry.register("visual", "视觉评审", Args)
    async def visual(ctx, args):
        calls.append(1)
        ctx.state["playtests"] = {"record": {"ok": True}}
        ctx.state["experience"] = {"passed": True}
        return ToolOutput("评审完成", usage={"prompt_tokens": 31, "completion_tokens": 7})

    def agent():
        role = Role("tester", "tester", "tester", "", ["visual"])
        return Agent(role, svc.model, registry,
            ToolContext(svc, pid, run_id="run_visual", task_id="test", session_id="test", role="tester"), system="test")

    append = SessionJournal.append

    def crash(journal, kind, data):
        append(journal, kind, data)
        if kind == "tool.completed":
            raise asyncio.CancelledError

    monkeypatch.setattr(SessionJournal, "append", crash)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(agent().run("test"))
    monkeypatch.setattr(SessionJournal, "append", append)
    restored = agent()
    result = asyncio.run(restored.run("test"))
    assert result.status == "completed" and calls == [1]
    assert result.usage == {"prompt_tokens": 51, "completion_tokens": 17}
    assert restored.ctx.state["playtests"] == {"record": {"ok": True}}
    assert restored.ctx.state["experience"] == {"passed": True}


def test_non_web_experience_role_is_rejected_and_old_run_keeps_its_contract(services):
    svc = services(lambda *_: reply("完成"))
    team = Team(svc)
    project = svc.storage.create_project("Godot", "godot", "2d")
    with pytest.raises(ValueError, match="暂不支持"):
        team.start(project["id"], "体验一下", "expert", "playtester")
    tasks = [team._task("qa", "qa", "旧验收", "", [])]
    run = {"final_qa_id": "qa"}
    team._ensure_playtest(run, tasks)
    assert len(tasks) == 1 and "final_playtest_id" not in run


def test_real_browser_detects_nonfinite_state_and_ui_overlaps(services):
    from ruojing.tools.playtest import play_game

    svc = services(lambda *_: reply(""))
    project = svc.storage.create_project("state and overlap diagnostics", "web", "2d")
    browser = svc.engine_for(project).browser()
    if not browser:
        pytest.skip("需要已安装的 Chromium/Edge/Chrome")
    ctx = ToolContext(svc, project["id"], role="playtester")

    svc.storage.write_game_file(project["id"], "index.html", """<!doctype html><h1>nan</h1><script>
        window.__ruojingInspect=()=>({phase:'playing',player:{x:NaN,vy:Infinity}});
        </script>""")
    steps = PlayScenario(name="非有限数值检测", steps=[dict(action="inspect", label="读取状态", duration_ms=0,
        expect=dict(area="start", path="phase", value="playing"))])
    out_nan = json.loads(asyncio.run(play_game(ctx, steps)).text)
    assert not out_nan["ok"]
    assert "player.x=NaN" in out_nan["nonfinite_state"]
    assert "player.vy=Infinity" in out_nan["nonfinite_state"]
    assert any("非有限数值" in err for err in out_nan["errors"])

    svc.storage.write_game_file(project["id"], "index.html", """<!doctype html>
        <div id="hud" data-rj-hud style="position:fixed;left:10px;top:10px;width:120px;height:40px">HP 10</div>
        <button id="start" style="position:fixed;left:20px;top:15px;width:120px;height:40px">开始</button>
        <script>window.__ruojingInspect=()=>({phase:'ready',score:0});</script>""")
    steps_ok = PlayScenario(name="布局重叠观测", steps=[dict(action="inspect", label="检查布局", duration_ms=0,
        expect=dict(area="start", path="phase", value="ready"))])
    out_overlap = json.loads(asyncio.run(play_game(ctx, steps_ok)).text)
    assert out_overlap["ok"]
    assert "nonfinite_state" not in out_overlap
    assert any({pair["a"], pair["b"]} == {"#hud", "#start"} and pair["ratio"] >= 0.25
               for pair in out_overlap.get("ui_overlaps", []))
