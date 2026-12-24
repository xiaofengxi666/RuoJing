import asyncio
import json
import shutil
import time
from pathlib import Path

import pytest

from conftest import reply
from ruojing.acceptance import evaluate_criteria, normalize_contract
from ruojing.config import Settings
from ruojing.engines.web import WebEngine
from ruojing.playtest_cli import main
from ruojing.playtesting import game_server, probe_page
from ruojing.runtime.tools import ToolContext
from ruojing.web_rules import RuleSuite, check_rules, simulate_rules


ROOT = Path(__file__).resolve().parents[1] / "ruojing"
POSTBOX_GAME = ROOT / "game_starters/tpl_00000000d311/game"
ENV_SUITE_FILE = "playtests/rj-env.json"


@pytest.mark.parametrize("seed", [0, 0x7fffffff, 0x80000000, 0xffffffff])
def test_rule_replay_preserves_unsigned_seed(tmp_path, seed):
    (tmp_path / "src").mkdir()
    (tmp_path / "src/rules.js").write_text("""
export function createState(seed) { return {seed}; }
export function step(state, action) { return {...state, remainder: state.seed % 4}; }
""", encoding="utf8")
    suite = RuleSuite(seed=seed, routes=[dict(name="seed", actions=["move"],
                                              expect={"seed": seed, "remainder": seed % 4})])
    result = asyncio.run(simulate_rules(tmp_path, suite))
    assert result["ok"], result


@pytest.mark.parametrize("name", [
    "examples/tile-stack", "examples/fog-tide", "examples/merge-drop",
    "game_starters/tpl_00000000ec01", "game_starters/tpl_00000000d311", "game_starters/tpl_00000000ca01",
    "game_starters/tpl_00000000cb01", "game_starters/tpl_00000000ad01",
])
def test_bundled_routes_run_offline(name, monkeypatch):
    def no_browser(*args, **kwargs):
        pytest.fail("The standalone simulator requested a browser")

    monkeypatch.setattr(WebEngine, "browser", no_browser)
    monkeypatch.setattr("ruojing.web_rules.probe_page", no_browser)
    monkeypatch.setattr("ruojing.web_rules.game_server", no_browser)
    game = ROOT / name / "game"
    suite = RuleSuite.model_validate_json((game / "playtests/rules.json").read_bytes())
    started = time.monotonic()
    result = asyncio.run(simulate_rules(game, suite))
    assert time.monotonic() - started < 5
    assert result["ok"] and result["runtime"] == "quickjs", result
    assert {"reference", "weak", "idle"} <= {r["name"] for r in result["routes"]}
    for route, row in zip(suite.routes, result["routes"], strict=True):
        assert row["states"] == 1 + sum(route.repetitions or [1] * len(route.actions))
        assert len(row["trace_sha256"]) == 64 and row["trace_sha256"] == row["repeat_sha256"]


def test_rj_env_cli_replays_bundled_routes(capsys, monkeypatch):
    monkeypatch.setattr(WebEngine, "browser", lambda _: pytest.fail("requested a browser"))
    assert main(["simulate", "--game", str(POSTBOX_GAME), "--suite", str(POSTBOX_GAME / ENV_SUITE_FILE)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["ok"] and result["runtime"] == "quickjs", result
    assert result["environment_version"] == 1 and result["step_seconds"] == 1 / 30
    assert {row["name"]: row["states"] for row in result["routes"]} == {"reference": 257, "idle": 1351}
    assert all(row["trace_sha256"] == row["repeat_sha256"] for row in result["routes"])


def test_rj_env_accumulates_half_ticks_and_reset_discards_queued_input():
    suite = RuleSuite(seed=3668339987, environment="rj-env", routes=[
        dict(name="half", actions=["up"], expect={"states.tick": 0, "states.moving": False}),
        dict(name="reset", actions=["wait", "wait"], expect={"states.tick": 1, "states.moving": False}),
        dict(name="move", actions=["up", "wait"], expect={"states.tick": 1, "states.moving": True}),
    ])
    result = asyncio.run(simulate_rules(POSTBOX_GAME, suite))
    assert result["ok"] and result["step_seconds"] == 1 / 60, result


def test_postbox_rj_env_browser_matches_offline_trace_without_advancing_live_game():
    browser = WebEngine(Settings()).browser()
    if not browser:
        pytest.skip("需要 Edge/Chrome")
    suite = RuleSuite.model_validate_json((POSTBOX_GAME / ENV_SUITE_FILE).read_bytes())
    browser_replay = """async ({ seed, routes, step_seconds }) => {
      const env = window.__rj;
      const hashes = [];
      for (const route of routes) {
        const frames = [JSON.stringify(env.reset(seed))];
        for (const [i, action] of route.actions.entries())
          for (let n = route.repetitions[i]; n > 0; n--)
            frames.push(JSON.stringify(env.step({ action }, step_seconds)));
        if (JSON.stringify(env.observe()) !== frames.at(-1)) throw Error('Observation differs from step');
        const bytes = new TextEncoder().encode(frames.join('\\n') + '\\n');
        const digest = await crypto.subtle.digest('SHA-256', bytes);
        hashes.push(Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join(''));
      }
      return hashes;
    }"""

    async def exercise():
        result = await simulate_rules(POSTBOX_GAME, suite)
        assert result["ok"], result
        with game_server(POSTBOX_GAME) as origin:
            async with probe_page(browser, origin + "/index.html", local_only=True) as cdp:
                async with asyncio.timeout(10):
                    while not await cdp.evaluate("window.__ruojingReady === true"):
                        await asyncio.sleep(.05)
                assert await cdp.evaluate("window.__rj.version") == 1
                before = await cdp.evaluate("window.__ruojingInspect()")
                hashes = await cdp.evaluate(f"({browser_replay})({suite.model_dump_json()})", await_promise=True)
                assert hashes == [row["trace_sha256"] for row in result["routes"]]
                assert before["phase"] == "ready" and before["tick"] == 0
                assert await cdp.evaluate("window.__ruojingInspect()") == before

    asyncio.run(exercise())


@pytest.mark.parametrize(("goal", "limit"), [(3, 45), (3, 60), (5, 45), (5, 60)])
def test_postbox_copy_options_use_the_production_rules(tmp_path, goal, limit):
    from ruojing.postbox_template import RULES_FILE, configure_postbox

    files = {path: (POSTBOX_GAME / path).read_bytes() for path in (RULES_FILE, ENV_SUITE_FILE)}
    configure_postbox(files, {"delivery_goal": str(goal), "time_limit": str(limit)})
    (tmp_path / "src").mkdir()
    (tmp_path / RULES_FILE).write_bytes(files[RULES_FILE])
    shutil.copyfile(POSTBOX_GAME / "src/rules.js", tmp_path / "src/rules.js")
    suite = RuleSuite.model_validate_json((POSTBOX_GAME / "playtests/rules.json").read_bytes())
    for route in suite.routes:
        route.expect["goal"] = goal
        if route.name == "idle":
            route.expect["tick"] = limit * 30
        else:
            route.expect["delivered.length"] = goal
    result = asyncio.run(simulate_rules(tmp_path, suite))
    assert result["ok"], result
    env = asyncio.run(simulate_rules(tmp_path, RuleSuite.model_validate_json(files[ENV_SUITE_FILE])))
    assert env["ok"], env


def test_same_final_state_different_trace_fails_and_evidence_expires(services, monkeypatch):
    svc = services(lambda *_: reply(""))
    store = svc.storage
    pid = store.create_project("规则轨迹", "web", "2d")["id"]
    ctx = ToolContext(svc, pid, role="qa")
    monkeypatch.setattr(WebEngine, "browser", lambda _: pytest.fail("requested a browser"))
    ctx.state["acceptance"] = normalize_contract(dict(goal="核对中间状态", criteria=[
        dict(id="route", description="规则可重复", method="simulate", procedure="固定种子走到结局")]), "web")
    source = """
let counter = 0;
export function createState(seed) { counter++; return {value: seed}; }
export function step(s, a) { return {value: a === 'finish' ? 0 : counter}; }
"""
    store.write_game_file(pid, "src/rules.js", source)
    suite = RuleSuite(seed=3, criterion_id="route", routes=[dict(name="重放", actions=["move", "finish"], expect={"value": 0})])
    result = asyncio.run(check_rules(ctx, suite))
    row = result["routes"][0]
    assert not result["ok"] and row["checks"][0]["passed"] and row["trace_sha256"] != row["repeat_sha256"]
    assert evaluate_criteria(ctx, [])[0]["status"] == "failed"
    store.write_game_file(pid, "src/rules.js", source.replace(": counter", ": s.value + 1"))
    assert evaluate_criteria(ctx, [])[0]["status"] == "unverified"
    assert asyncio.run(check_rules(ctx, suite))["ok"]
    assert evaluate_criteria(ctx, [])[0]["evidence"] == ["simulate/route"]
    ctx.state["acceptance"]["goal"] += " 与计分"
    assert evaluate_criteria(ctx, [])[0]["status"] == "unverified"


def test_validation_points_to_clock_and_rng_lines(tmp_path, monkeypatch):
    (tmp_path / "src").mkdir()
    (tmp_path / "index.html").write_text('<script type="module" src="src/rules.js"></script>')
    (tmp_path / "src/rules.js").write_text(
        '// Math.random()\nconst label = "Date.now()", pattern = /Math.random/;\n'
        "const roll = Math /* dice */ .random;\nconst clock = Date['now'];\n"
        "const shown = `clock: ${Date.now()}`;\n", encoding="utf-8")
    monkeypatch.setattr(WebEngine, "node", lambda _: None)
    result = asyncio.run(WebEngine(Settings()).validate(tmp_path))
    assert not result.ok
    for line in (3, 4, 5):
        assert f"src/rules.js:{line} " in result.log
    for line in (1, 2):
        assert f"src/rules.js:{line} " not in result.log


def test_optional_config_and_no_host_apis(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "rules.json").write_text('{"goal": 3}')
    (src / "rules.js").write_text("""
export function createState(seed, config) {
  return {value: seed + config.goal, freeOfHostApis:
    [typeof process, typeof require, typeof fetch, typeof std, typeof os].every(x => x === 'undefined')};
}
export function step(s) { return s; }
""")
    suite = RuleSuite(seed=2, routes=[dict(name="config", actions=[], expect={"value":5, "freeOfHostApis":True})])
    assert asyncio.run(simulate_rules(tmp_path, suite))["ok"]


@pytest.mark.parametrize("source", [
    "window.__ruojingRules = {createState: n => ({n}), step: s => s}",
    "export const createState = n => ({n}), step = s => s;",
])
def test_explicit_rj_env_requires_factory_without_browser_fallback(services, monkeypatch, source):
    svc = services(lambda *_: reply(""))
    project = svc.storage.create_project("旧规则接口", "web", "2d")
    ctx = ToolContext(svc, project["id"], role="qa")
    svc.storage.write_game_file(ctx.project_id, "src/rules.js", source)
    monkeypatch.setattr(WebEngine, "browser", lambda _: pytest.fail("requested a browser"))
    suite = RuleSuite(seed=7, environment="rj-env", routes=[dict(name="route", actions=[], expect={"score": 0})])
    with pytest.raises(ValueError, match="createEnvironment"):
        asyncio.run(check_rules(ctx, suite))


def test_existing_browser_only_rules_file(services):
    svc = services(lambda *_: reply(""))
    project = svc.storage.create_project("旧规则接口", "web", "2d")
    if not svc.engine_for(project).browser():
        pytest.skip("需要 Edge/Chrome")
    ctx = ToolContext(svc, project["id"], role="qa")
    svc.storage.write_game_file(ctx.project_id, "index.html", '<script src="src/rules.js"></script>')
    svc.storage.write_game_file(ctx.project_id, "src/rules.js",
        "window.__ruojingRules = {createState: n => ({n}), step: s => ({n:s.n+1})}")
    suite = RuleSuite(seed=7, routes=[dict(name="旧接口", actions=["move"], expect={"n":8})])
    result = asyncio.run(check_rules(ctx, suite))
    assert result["ok"] and result["runtime"] == "browser"
