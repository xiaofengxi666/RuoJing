"""agent.dsl_headless_bots：engine_run 冒烟通过后用 rjc bots 无头试玩，运行期错误让本次运行失败。

默认关闭，关闭时 engine_run 与原来相同；试玩工具自身出故障时不拦住运行。"""
import asyncio
import json

import pytest

from ruojing.engines.base import BuildResult
from ruojing.engines.dsl import DSL_DIR
from ruojing.runtime.tools import ToolContext, registry
from ruojing.web_artifact import DSL_ENTRY, record_web_build

HEALTHY = """game Coins 2d
state score: int = 0
entity Player {
  collider box { width 0.9 height 0.9 }
  on update { move(input.axis2("move") * 4) }
  on collide(pickup: Coin) { score += 1; destroy(pickup) }
}
entity Coin { collider sphere { radius 0.35 trigger } }
spawn Player at (0, 0)
spawn Coin at (3, 2)
when score >= 1 { end(win, "done") }
"""
CRASH = """game Crash 2d
state score: int = 0
state target: entity
entity Player {
  collider box { width 1 height 1 }
  on update {
    move(input.axis2("move") * 4)
    if time > 1 { score = int(target.position.x) }
  }
}
spawn Player at (0, 0)
when score >= 5 { end(win, "ok") }
"""


def project(service, enabled, source=HEALTHY):
    if enabled is not None:
        service.settings.update({"agent": {"dsl_headless_bots": enabled}})
    created = service.storage.create_project("bots", "dsl", "2d")
    service.storage.write_game_file(created["id"], "main.rj", source)
    return created, ToolContext(service, created["id"], role="dsl_engineer")


def smoke_passes(service):
    async def build(pid, action, target=None, **_):
        return BuildResult(True, action, "编译通过；浏览器冒烟通过", target="web").public()

    service.build = build


def bots_returns(service, created, result, calls=None):
    async def bots(game_dir):
        if calls is not None:
            calls.append(game_dir)
        return result

    service.engine_for(created).bots = bots


def run(context):
    return asyncio.run(registry.call(context, "engine_run", {}, ["engine_run"]))


def play(context):
    scenario = {"name": "bot preflight", "steps": [{"action": "inspect", "label": "start"}]}
    return asyncio.run(registry.call(context, "play_game", scenario, ["play_game"]))


def crash(line=8, severity="error", code="RJD5001"):
    return {"code": code, "severity": severity, "message": "idle 策略、种子 1、第 61 帧出错", "file": "main.rj", "line": line}


@pytest.mark.parametrize("enabled", [None, False])
def test_switch_off_never_runs_the_bots(services, enabled):
    service = services(lambda *_: pytest.fail("no model"))
    created, context = project(service, enabled)
    smoke_passes(service)
    calls = []
    bots_returns(service, created, BuildResult(False, "bots", "", diagnostics=[crash()]), calls)
    ok, output = run(context)
    assert ok and calls == []
    assert "无头试玩" not in output.text
    assert service.settings.get("agent.dsl_headless_bots") is False


def test_a_runtime_error_fails_the_run_as_a_source_error(services):
    service = services(lambda *_: pytest.fail("no model"))
    created, context = project(service, True)
    smoke_passes(service)
    bots_returns(service, created, BuildResult(False, "bots", "无头试玩 18 局：1 个运行期错误", error_code="DSL_BOTS_FAILED",
                                               diagnostics=[crash()], details={"bots": {"games": 18}}))
    ok, output = run(context)
    assert not ok
    receipt = json.loads(output.text)
    assert receipt["outcome"] == "source-error" and receipt["error_codes"] == ["RJD5001"]
    assert receipt["error_code"] == "DSL_BOTS_FAILED"
    assert "无头试玩 18 局" in receipt["summary"] and receipt["details"]["bots"] == {"games": 18}
    assert context.state["engine_checks"]["run"]["ok"] is False


def test_warnings_are_reported_without_failing_the_run(services):
    service = services(lambda *_: pytest.fail("no model"))
    created, context = project(service, True)
    smoke_passes(service)
    bots_returns(service, created, BuildResult(True, "bots", "无头试玩 18 局：未发现运行期错误，1 条警告",
                                               diagnostics=[crash(11, "warning", "RJD5003")], details={"bots": {"games": 18}}))
    ok, output = run(context)
    assert ok
    receipt = json.loads(output.text)
    assert receipt["outcome"] == "ok" and receipt["warning_codes"] == ["RJD5003"]
    assert context.state["engine_checks"]["run"]["ok"] is True


def test_a_broken_bot_run_does_not_block_the_engine_run(services):
    service = services(lambda *_: pytest.fail("no model"))
    created, context = project(service, True)
    smoke_passes(service)
    bots_returns(service, created, BuildResult(False, "bots", "rjc 运行超时", error_code="DSL_COMPILER_TIMEOUT"))
    ok, output = run(context)
    assert ok
    receipt = json.loads(output.text)
    assert receipt["error_codes"] == [] and "无头试玩未完成，未作判断" in receipt["summary"]


@pytest.mark.parametrize(("code", "payload"), [
    (1, {"ok": False, "diagnostics": [crash(), "bad"]}),
    (0, {"ok": True, "diagnostics": [], "strategies": []}),
    (0, {"ok": True, "diagnostics": [], "truncated": False, "strategies":
         {k: {"runs": "bad", "win": 0} for k in ("idle", "random", "seek")}}),
    (1, {"ok": True, "skipped": "extern"}),
])
def test_invalid_compiler_reports_leave_the_smoke_result_usable(services, monkeypatch, code, payload):
    service = services(lambda *_: pytest.fail("no model"))
    created, context = project(service, True)
    smoke_passes(service)
    monkeypatch.setattr(service.engine_for(created), "compiler_cmd", lambda: ["rjc"])

    async def process(*args, **kwargs):
        return code, json.dumps(payload)

    monkeypatch.setattr("ruojing.engines.dsl.run_process", process)
    ok, output = run(context)
    receipt = json.loads(output.text)
    assert ok and receipt["error_codes"] == [] and "无头试玩未完成，未作判断" in receipt["summary"]
    assert "bots" not in receipt["details"]


def test_a_frozen_web_run_skips_bots_even_when_enabled(services):
    service = services(lambda *_: pytest.fail("no model"))
    created, context = project(service, True)
    store, pid = service.storage, created["id"]
    page = store.game_dir(pid) / DSL_ENTRY
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text("<html></html>", encoding="utf-8")
    record_web_build(store, pid, store.source_revision(pid), ["index.html"])
    context.verification_revision = store.game_revision(pid)
    smoke_passes(service)
    calls = []
    bots_returns(service, created, BuildResult(True, "bots"), calls)
    ok, output = run(context)
    assert ok, output.text
    assert "无头试玩" not in output.text and not calls


def test_a_failed_smoke_skips_the_bots(services):
    service = services(lambda *_: pytest.fail("no model"))
    created, context = project(service, True)

    async def build(pid, action, target=None, **_):
        return BuildResult(False, action, "浏览器冒烟失败", error_code="ENGINE_RUNTIME_FAILED").public()

    service.build = build
    calls = []
    bots_returns(service, created, BuildResult(True, "bots", ""), calls)
    ok, _ = run(context)
    assert not ok and calls == []


def test_play_game_checks_before_opening_browser_and_reuses_only_the_same_version(services, scripted_playtesting):
    service = services(lambda *_: pytest.fail("no model"))
    created, context = project(service, True)
    calls = []
    bots_returns(service, created, BuildResult(False, "bots", "结算后计分", diagnostics=[crash(code="RJD5008")],
                                              details={"bots": {"games": 18}}), calls)
    for _ in range(2):
        ok, output = play(context)
        assert not ok and output.error_code == "DSL_BOTS_FAILED" and "RJD5008" in output.text
    assert len(calls) == 1 and not context.state.get("playtests")

    service.storage.write_game_file(created["id"], "main.rj", HEALTHY + "\n// updated")
    bots_returns(service, created, BuildResult(True, "bots", "疑似卡住", diagnostics=[crash(4, "warning", "RJD5007")],
                                              details={"bots": {"games": 18}}), calls)
    ok, output = play(context)
    assert ok, output.text
    preflight = json.loads(output.text)["headless_bots"]
    assert preflight["games"] == 18 and preflight["diagnostics"][0]["code"] == "RJD5007"
    assert len(calls) == 2 and len(context.state["playtests"]) == 1


def test_play_game_reuses_engine_run_and_allows_unavailable_bots(services, scripted_playtesting):
    service = services(lambda *_: pytest.fail("no model"))
    created, context = project(service, True)
    smoke_passes(service)
    calls = []
    bots_returns(service, created, BuildResult(True, "bots", "无头试玩", details={"bots": {"games": 18}}), calls)
    assert run(context)[0] and play(context)[0] and len(calls) == 1
    service.storage.write_game_file(created["id"], "main.rj", HEALTHY + "\n// new revision")
    bots_returns(service, created, BuildResult(False, "bots", "rjc 运行超时"), calls)
    ok, output = play(context)
    assert ok and "未作判断" in json.loads(output.text)["headless_bots"]["reason"]
    assert len(calls) == 2


def test_real_compiler_maps_a_runtime_error_to_the_source_line(services):
    service = services(lambda *_: pytest.fail("no model"))
    created, _ = project(service, True, CRASH)
    engine = service.engine_for(created)
    if not engine.compiler_cmd() or not (DSL_DIR / "dist" / "rjc.mjs").is_file():
        pytest.skip("requires Node and a built DSL compiler")
    game = service.storage.game_dir(created["id"])
    result = asyncio.run(engine.bots(game))
    assert not result.ok and result.error_code == "DSL_BOTS_FAILED"
    located = [d for d in result.diagnostics if d["code"] == "RJD5001"]
    assert located and located[0]["file"] == "main.rj" and located[0]["line"] == 8
    assert "无头试玩" in result.log and result.details["bots"]["games"] > 0

    service.storage.write_game_file(created["id"], "main.rj", HEALTHY)
    healthy = asyncio.run(engine.bots(game))
    assert healthy.ok and healthy.diagnostics == [], healthy.log
    assert healthy.details["bots"]["wins"]["seek"].split("/")[0] != "0"


def test_bot_evidence_reuses_only_unchanged_compiler_inputs(services, scripted_playtesting):
    service = services(lambda *_: pytest.fail("no model"))
    created, context = project(service, True, CRASH.replace("int(target.position.x)", "points(target)"))
    engine = service.engine_for(created)
    if not engine.compiler_cmd() or not (DSL_DIR / "dist" / "rjc.mjs").is_file():
        pytest.skip("requires Node and a built DSL compiler")
    store, pid = service.storage, created["id"]
    store.write_game_file(pid, "rules.rj", "fn points(handle: entity): int { return 0 }")

    ok, output = play(context)
    assert ok, output.text
    first = json.loads(output.text)
    evidence = first["headless_bots"]["evidence"]
    assert set(evidence["files"]) == {"main.rj", "rules.rj"}
    assert not first["headless_bots"].get("reused")

    store.write_game_file(pid, "assets/theme.css", "body { background: #000; }")
    ok, output = play(context)
    assert ok, output.text
    second = json.loads(output.text)
    assert second["headless_bots"]["reused"]
    assert second["headless_bots"]["evidence"] == evidence
    assert second["revision"] != first["revision"]
    assert second["id"] != first["id"]

    store.write_game_file(pid, "rules.rj", "fn points(handle: entity): int { return int(handle.position.x) }")
    ok, output = play(context)
    assert not ok and output.error_code == "DSL_BOTS_FAILED"
    assert "RJD5001" in output.text
    reproduction = json.loads(output.text.split("\n确定性复现路线\n", 1)[1])["reproduction"]
    assert reproduction["diagnostic"]["file"] == "rules.rj"
    assert reproduction["route"]["inputs"] == []
    assert len(context.state["playtests"]) == 2

    smoke_passes(service)
    ok, output = run(context)
    assert not ok and output.error_code == "DSL_BOTS_FAILED"
    result = json.loads(output.text)
    assert result["details"]["bots"]["reused"]
    assert result["details"]["reproduction"] == reproduction


def test_bot_evidence_is_discarded_if_the_bundle_is_rebuilt(services, tmp_path, monkeypatch):
    service = services(lambda *_: pytest.fail("no model"))
    created, _ = project(service, True)
    engine = service.engine_for(created)
    compiler = tmp_path / "rjc.mjs"
    compiler.write_text("original", encoding="utf-8")
    monkeypatch.setattr(engine, "compiler_cmd", lambda: ["node", str(compiler)])

    async def rebuild_during_process(*args, **kwargs):
        compiler.write_text("rebuilt bundle", encoding="utf-8")
        return 0, json.dumps({"ok": True, "diagnostics": [], "reusedKey": "a" * 64})

    monkeypatch.setattr("ruojing.engines.dsl.run_process", rebuild_during_process)
    result = asyncio.run(engine.bots(service.storage.game_dir(created["id"])))
    assert not result.ok and result.error_code == "DSL_COMPILER_CHANGED"


def test_the_switch_is_available_for_a_paired_dsl_comparison(tmp_path, monkeypatch):
    from scripts import benchmark_dsl
    import ruojing.dsl_benchmark as module
    captured = []

    async def execute(args, config=None):
        captured.append(args)
        return 0

    monkeypatch.setattr(module, "execute", execute)
    assert benchmark_dsl.main(["--arms", "dsl", "--compare-agent-setting", "dsl_headless_bots=true",
                               "--output", str(tmp_path / "out")]) == 0
    assert captured[0].compare_agent_settings == {"dsl_headless_bots": True}
