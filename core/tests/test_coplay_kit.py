"""The same authored rule drives published play, editor pause and time-machine trials."""
import asyncio
import json
from pathlib import Path
from urllib.request import urlopen

import pytest

from ruojing.playtesting import PlayScenario, probe_page, run_scenario


GAME = """
import {bootstrapGame} from '../vendor/ruojing-bootstrap.js';
let phase='ready', steps=0;
window.game = await bootstrapGame({
  inspect: () => ({phase, steps}),
  init({tuning, rule}) {
    const safe = rule('safe','落点安全',['石面完整','步数足够'],'src/main.js · land');
    const act = code => {
      if (code === 'Enter') {phase='playing'; steps=0}
      else if (phase === 'playing') {
        steps++;
        phase=safe(code==='Digit1',steps>=tuning.goal)?'won':'lost';
      }
    };
    window.run = act;
    window.declare = rule;
    document.getElementById('start').onclick = () => act('Enter');
    document.getElementById('left').onclick = () => act('Digit1');
    document.getElementById('right').onclick = () => act('Digit2');
    const key = event => act(event.code);
    addEventListener('keydown',key);
    return () => removeEventListener('keydown',key);
  }
});
"""


@pytest.fixture
def kit(services):
    service = services(lambda *_: pytest.fail("offline browser only"))
    store = service.storage
    project = store.create_project("落点判定", "web", "2d")
    pid = project["id"]
    service.ensure_scaffold(pid)
    store.write_game_file(pid, "index.html", """<!doctype html><head>
        <meta name="viewport" content="width=device-width,initial-scale=1"></head>
        <body><button id="start">开始</button><button id="left">左</button><button id="right">右</button>
        <script type="module" src="src/main.js"></script></body>""")
    store.write_game_file(pid, "src/main.js", GAME)
    store.write_game_file(pid, "tuning.json", json.dumps(dict(version=1, parameters=[
        dict(id=name, name=name, value=1, min=0, max=3, step=1)
        for name in ("goal", "b", "c", "d")])))
    return service, pid


@pytest.mark.parametrize("bootstrap", ["legacy", "current", "missing"])
def test_production_replenishes_only_the_bootstrap_dependency_in_use(services, bootstrap):
    from ruojing.engines.web import PRODUCTION_KIT, VENDOR_DIR, missing_production_modules

    store = services(lambda *_: pytest.fail("offline only")).storage
    pid = store.create_project("既有工程", "web", "2d")["id"]
    start = "vendor/ruojing-bootstrap.js"
    dependency = "vendor/ruojing-coplay.js"
    for name in PRODUCTION_KIT:
        path = "vendor/" + name
        if path == dependency or path == start and bootstrap == "missing":
            continue
        data = (VENDOR_DIR / name).read_bytes()
        if path == start and bootstrap == "legacy":
            data = b'import {loadTuning} from "./ruojing-production.js";\nexport const bootstrapGame = loadTuning;'
        store.write_game_bytes(pid, path, data)
    revision = store.game_revision(pid)
    missing = missing_production_modules(store, pid)
    if bootstrap == "legacy":
        assert missing == []
        assert store.game_revision(pid) == revision
        return
    assert {path for path, _, _ in missing} == ({dependency, start} if bootstrap == "missing" else {dependency})
    store.write_game_files(pid, missing)
    assert not missing_production_modules(store, pid)
    assert store.read_game_file(pid, dependency) == (VENDOR_DIR / "ruojing-coplay.js").read_text("utf-8")


def test_maker_registers_real_rule_in_one_automatic_preview_page(services):
    from conftest import call, reply
    from test_mind_delivery import create

    def script(messages, tools):
        if len(service.model.requests) > 1:
            return reply("仅提交起稿。")
        assert "const safe=rule(" in str(messages)
        mount = """document.body.innerHTML = '<button id="start" data-rj-start>开始</button>'
            + '<button id="left" data-rj-act>左</button><button id="right">右</button>';"""
        return reply("", *[call("write_file", path=path, content=value) for path, value in {
            "src/main.js": mount + GAME,
            "style.css": "button{margin:6px;width:76px;height:60px}",
            "assets/stone.svg": '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20"><circle r="9"/></svg>',
            "tuning.json": json.dumps(dict(version=1, parameters=[
                dict(id=name, name=name, value=1, min=0, max=3, step=1) for name in ("goal", "b", "c", "d")])),
        }.items()])

    service = services(script)
    service.settings.update({"agent": {"web_game_mind_draft": False}})
    project = service.storage.create_project("跳石", "web", "2d")
    browser_for(service, project["id"])
    run = create(service, project, prompt="做一个在两块石头中选择落点的小游戏。")
    message, = [m for m in service.model.requests[1]["messages"] if m.get("tool_call_id") == "rj_mind_preview"]
    report = json.loads(message["content"])
    assert report["ok"] and report["page_budget"]["used"] == 1
    assert report["last_observation"]["state"]["phase"] == "won"
    assert report["co_play"] == dict(inspect=True, tuning=True, pause="editor", predicates=True,
                                     declared=1, evaluated=1, unmet=0)
    assert "首玩未发现可推演条件" not in message["content"]
    assert not run["tasks"][0].get("playtests") and run["status"] != "completed"


def browser_for(service, pid):
    browser = service.engine_for(service.storage.get_project(pid)).browser()
    if not browser:
        pytest.skip("needs Chromium")
    return browser


def test_edit_clock_only_installed_for_live_preview(kit):
    service, pid = kit
    base = service.preview.snapshot(pid, "index.html", "http://localhost")["url"]
    for query, included in [("", False), ("?__ruojing_edit=1", True), ("?__ruojing_coplay=0", True),
                            ("?__ruojing_edit=1&__ruojing_coplay=123&__ruojing_timeline=record", False),
                            ("?__ruojing_coplay=0&__ruojing_timeline=1", False)]:
        with urlopen(base + query, timeout=5) as page:
            assert page.read().count(b"/edit-clock.js") == int(included)


@pytest.mark.parametrize("standalone", [False, True], ids=["project", "single-file"])
@pytest.mark.parametrize("device", ["mobile", "desktop"])
def test_ordinary_play_observes_real_decisions_without_editing_the_route(kit, tmp_path, device, standalone):
    service, pid = kit
    browser = browser_for(service, pid)
    root = service.storage.game_dir(pid)

    def step(key, selector, phase):
        action = dict(action="touch", selector=selector) if device == "mobile" else dict(action="key", key=key)
        return dict(**action, label=selector, duration_ms=60, expect=dict(area="progress", path="phase", value=phase))
    start = step("Enter", "#start", "playing")
    scenario = PlayScenario(name="试错与重开", device=device, seed=0, steps=[
        start, step("Digit2", "#right", "lost"), start, step("Digit1", "#left", "won")])
    if standalone:
        from ruojing.engines.web import PRODUCTION_KIT
        from ruojing.engines.web_bundle import bundle_html, esbuild_module

        node = service.engine_for(service.storage.get_project(pid)).node()
        module = esbuild_module(node) if node else None
        if not module:
            pytest.skip("needs local Node.js and the pinned web esbuild dependency")
        files = ["index.html", "src/main.js", "tuning.json", *("vendor/" + asset for asset in PRODUCTION_KIT)]
        content, report = asyncio.run(bundle_html("index.html", {p: (root / p).read_bytes() for p in files}, node, module))
        assert "vendor/ruojing-coplay.js" in report["inputs"]
        (root / "standalone.html").write_text(content, "utf-8")
        scenario = scenario.model_copy(update=dict(entry="standalone.html", standalone=True))
    result = asyncio.run(run_scenario(browser, root, tmp_path / "play", scenario,
                                      extra_pages=0, production=True, require_performance=False,
                                      require_audio=False, mind_loop="delivery"))
    assert result["ok"] and len(result["checks"]) == 4 and result.get("browser_runs", 1) == 1, result["errors"]
    assert not result["blocked_requests"] and result["standalone"] == standalone
    assert result["co_play"] == dict(inspect=True, tuning=True, pause="editor", predicates=True,
                                     declared=1, evaluated=1, unmet=1)


async def wait_game(page):
    for _ in range(100):
        if await page.evaluate("!!window.game && window.__ruojingReady === true"):
            return
        await asyncio.sleep(.05)
    pytest.fail(str(page.errors))


def test_live_clock_holds_frames_timers_input_and_only_running_animations(kit):
    service, pid = kit
    browser = browser_for(service, pid)
    base = service.preview.snapshot(pid, "index.html", "http://localhost")["url"]

    async def check():
        async with probe_page(browser, base + "?__ruojing_edit=1", local_only=True) as page:
            await wait_game(page)
            state = await page.evaluate("""(() => {
              run('Enter');
              const button=document.querySelector('#left');
              window.counts=[0,0,0,0];
              window.timer=setInterval(()=>counts[0]++,30);
              setTimeout(()=>counts[1]++,80);
              const cancelled=setTimeout(()=>counts[3]++,20);
              const paint=t=>{counts[2]++; window.time=t; requestAnimationFrame(paint)};
              requestAnimationFrame(paint);
              window.motion=button.animate({opacity:[1,.1]}, {duration:2000, iterations:Infinity});
              window.already=button.animate({opacity:[.8,1]}, {duration:2000, iterations:Infinity});
              already.pause();
              window.done=__ruojingPauseForEdit();
              window.other=__ruojingPauseForEdit();
              clearInterval(cancelled);
              button.click(); done(); done();
              return performance.now();
            })()""")
            await asyncio.sleep(.28)
            assert await page.evaluate("[performance.now(), counts, __ruojingInspect().phase, motion.playState]") == [
                state, [0, 0, 0, 0], "playing", "paused"]
            assert await page.evaluate("other(); performance.now()") < state + 65
            await asyncio.sleep(.30)
            result = await page.evaluate("""(() => {
              clearTimeout(timer); document.querySelector('#left').click();
              const phase=__ruojingInspect().phase;
              const played=[motion.playState,already.playState];
              const delta=performance.now()-time;
              const release=__ruojingPauseForEdit();
              game.dispose(); release();
              return [counts,phase,played,delta,typeof window.__ruojingPauseForEdit,typeof window.__ruojingPredicates,
                      Object.hasOwn(performance,'now')];
            })()""")
            counts, phase, animations, delta, *rest = result
            assert counts[0] > 0 and counts[1] == 1 and counts[2] > 0 and counts[3] == 0
            assert phase == "won" and animations == ["running", "paused"] and 0 <= delta < 250
            assert rest == ["undefined", "undefined", False] and not page.errors
    asyncio.run(check())


def test_editor_audio_only_resumes_if_it_was_playing_before_pause(kit):
    service, pid = kit
    browser = browser_for(service, pid)
    base = service.preview.snapshot(pid, "index.html", "http://localhost")["url"]

    async def check():
        async with probe_page(browser, base + "?__ruojing_edit=1", local_only=True) as page:
            await wait_game(page)

            async def audio_state(expected):
                for _ in range(60):
                    if await page.evaluate("window.track?.state") == expected:
                        return
                    await asyncio.sleep(.05)
                pytest.fail(f"Audio did not reach {expected}: {page.errors[:2]}")

            # Observe a genuine browser context without exposing it in the game API.
            await page.evaluate("""(async () => {
              const Audio = window.AudioContext;
              window.AudioContext = class extends Audio {
                constructor(...args) { super(...args); window.track=this; }
              };
              try { await game.audio.prepare(); }
              finally { window.AudioContext = Audio; }
            })()""", await_promise=True)
            await audio_state("suspended")
            await page.evaluate("__ruojingPauseForEdit()()")
            await asyncio.sleep(.15)
            assert await page.evaluate("track.state") == "suspended"
            await page.evaluate("game.audio.startMusic()", await_promise=True)
            await audio_state("running")
            await page.evaluate("window.first=__ruojingPauseForEdit();window.second=__ruojingPauseForEdit();first()")
            await audio_state("suspended")
            await page.evaluate("second()")
            await audio_state("running")
            await page.evaluate("window.end=__ruojingPauseForEdit();game.dispose();end()")
            await audio_state("closed")
            assert not page.errors
    asyncio.run(check())


def test_invalid_declarations_and_failing_init_do_not_leave_hooks(kit):
    service, pid = kit
    browser = browser_for(service, pid)
    base = service.preview.snapshot(pid, "index.html", "http://localhost")["url"]

    async def prepare(page):
        probe = Path(__file__).resolve().parents[1] / "ruojing/game_probe.js"
        await page.send("Page.addScriptToEvaluateOnNewDocument", {"source": probe.read_text("utf-8")})

    async def check():
        async with probe_page(browser, base, local_only=True, prepare=prepare) as page:
            await wait_game(page)
            await page.evaluate("run('Enter'); run('Digit2')")
            assert (await page.evaluate("__rjProductionProbe.coPlay()"))["unmet"] == 1
            result = await page.evaluate("""(async () => {
              const invalid = [()=>declare('wrong.id','x',['a']), ()=>declare('safe','x',['a']),
                ()=>declare('dup','x',['a','a']), ()=>declare('empty','x',[]),
                ()=>declare('bad','bad',['x'])(1), ()=>declare('few','few',['x','y'])(true)];
              let rejected=0;
              for(const act of invalid){ try {act()} catch {rejected++} }
              const spec=__ruojingPredicates()[0];
              const normal=typeof window.__ruojingPauseForEdit;
              game.dispose();
              const {bootstrapGame}=await import('./vendor/ruojing-bootstrap.js');
              window.__ruojingRules={step:1};
              const pause=()=>()=>{};
              try { await bootstrapGame({inspect:()=>({}),onPauseForEdit:pause,
                init({rule}){rule('ready','ok',['x']); throw Error('abort')}}) } catch {}
              const clean=[typeof window.__ruojingPauseForEdit,typeof window.__ruojingPredicates];
              const disposed=__rjProductionProbe.coPlay();
              const next=await bootstrapGame({inspect:()=>({}),onPauseForEdit:pause,
                init({rule}){rule('safe','new',['test'])(true)}});
              const custom=(window.__ruojingPauseForEdit===pause);
              const current=__rjProductionProbe.coPlay();
              window.__ruojingPauseForEdit=()=>123;
              next.dispose();
              const legacy=()=>[];
              window.__ruojingPredicates=legacy;
              let conflict=false;
              try { await bootstrapGame({inspect:()=>({}),init({rule}){rule('legacy','old',['x'])}}); }
              catch { conflict = true; }
              return [rejected,spec,normal,clean,custom,window.__ruojingPauseForEdit(),window.__ruojingRules.step,
                      conflict, window.__ruojingPredicates===legacy, disposed, current];
            })()""", await_promise=True)
            assert result == [6, dict(id="safe", label="落点安全", conditions=["石面完整", "步数足够"]),
                              "undefined", ["undefined", "undefined"], True, 123, 1, True, True,
                              dict(inspect=False, tuning=False, pause="missing", predicates=False,
                                   declared=0, evaluated=0, unmet=0),
                              dict(inspect=True, tuning=True, pause="custom", predicates=True,
                                   declared=1, evaluated=1, unmet=0)]
    asyncio.run(check())
