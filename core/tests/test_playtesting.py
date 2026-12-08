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


def test_explicit_keyframes_are_bounded_before_browser_start():
    with pytest.raises(ValueError, match="关键帧"):
        PlayScenario(name="关键画面", steps=[dict(action="inspect", label=str(i), capture=True) for i in range(8)])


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
