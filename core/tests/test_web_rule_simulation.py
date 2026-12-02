import asyncio
import shutil
import time
from pathlib import Path

import pytest

from conftest import reply
from ruojing.acceptance import evaluate_criteria, normalize_contract
from ruojing.config import Settings
from ruojing.engines.web import WebEngine
from ruojing.runtime.tools import ToolContext
from ruojing.web_rules import RuleSuite, check_rules, simulate_rules


ROOT = Path(__file__).resolve().parents[1] / "ruojing"


@pytest.mark.parametrize("name", [
    "examples/tile-stack", "examples/fog-tide", "examples/merge-drop",
    "game_starters/tpl_00000000ec01", "game_starters/tpl_00000000d311", "game_starters/tpl_00000000ca01",
    "game_starters/tpl_00000000cb01",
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


@pytest.mark.parametrize(("goal", "limit"), [(3, 45), (3, 60), (5, 45), (5, 60)])
def test_postbox_copy_options_use_the_production_rules(tmp_path, goal, limit):
    from ruojing.postbox_template import RULES_FILE, configure_postbox

    game = ROOT / "game_starters/tpl_00000000d311/game"
    files = {RULES_FILE: (game / RULES_FILE).read_bytes()}
    configure_postbox(files, {"delivery_goal": str(goal), "time_limit": str(limit)})
    (tmp_path / "src").mkdir()
    (tmp_path / RULES_FILE).write_bytes(files[RULES_FILE])
    shutil.copyfile(game / "src/rules.js", tmp_path / "src/rules.js")
    suite = RuleSuite.model_validate_json((game / "playtests/rules.json").read_bytes())
    for route in suite.routes:
        route.expect["goal"] = goal
        if route.name == "idle":
            route.expect["tick"] = limit * 30
        else:
            route.expect["delivered.length"] = goal
    result = asyncio.run(simulate_rules(tmp_path, suite))
    assert result["ok"], result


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
