"""Engine-level rjc bots diagnostics and evidence reuse for the DSL canvas."""
import asyncio
import json

import pytest

from ruojing.engines.dsl import DSL_DIR, DslEngine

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


@pytest.fixture
def compiler():
    engine = DslEngine({})
    if not engine.compiler_cmd() or not (DSL_DIR / "dist" / "rjc.mjs").is_file():
        pytest.skip("requires Node and a built DSL compiler")
    return engine


@pytest.mark.parametrize(("code", "payload"), [
    (1, {"ok": False, "diagnostics": [{"code": "RJD5001", "severity": "error", "message": "crash"}, "bad"]}),
    (0, {"ok": True, "diagnostics": [], "strategies": []}),
    (0, {"ok": True, "diagnostics": [], "truncated": False, "strategies":
         {k: {"runs": "bad", "win": 0} for k in ("idle", "random", "seek")}}),
    (1, {"ok": True, "skipped": "extern"}),
])
def test_invalid_compiler_reports_are_rejected(tmp_path, monkeypatch, code, payload):
    engine = DslEngine({})
    monkeypatch.setattr(engine, "compiler_cmd", lambda: ["rjc"])

    async def process(*args, **kwargs):
        return code, json.dumps(payload)

    monkeypatch.setattr("ruojing.engines.dsl.run_process", process)
    result = asyncio.run(engine.bots(tmp_path))
    assert not result.ok and "bots" not in result.details


def test_real_compiler_maps_a_runtime_error_to_the_source_line(compiler, tmp_path):
    source = tmp_path / "main.rj"
    source.write_text(CRASH, encoding="utf-8")
    result = asyncio.run(compiler.bots(tmp_path))
    assert not result.ok and result.error_code == "DSL_BOTS_FAILED"
    located = [d for d in result.diagnostics if d["code"] == "RJD5001"]
    assert located and located[0]["file"] == "main.rj" and located[0]["line"] == 8
    assert "无头试玩" in result.log and result.details["bots"]["games"] > 0

    source.write_text(HEALTHY, encoding="utf-8")
    healthy = asyncio.run(compiler.bots(tmp_path))
    assert healthy.ok and healthy.diagnostics == [], healthy.log
    assert healthy.details["bots"]["wins"]["seek"].split("/")[0] != "0"


def test_bot_evidence_reuses_only_unchanged_compiler_inputs(compiler, tmp_path):
    (tmp_path / "main.rj").write_text(CRASH.replace("int(target.position.x)", "points(target)"), encoding="utf-8")
    rules = tmp_path / "rules.rj"
    rules.write_text("fn points(handle: entity): int { return 0 }", encoding="utf-8")
    first = asyncio.run(compiler.bots(tmp_path))
    assert first.ok and not first.details["bots"].get("reused")
    evidence = first.details["bots"]["evidence"]
    assert set(evidence["files"]) == {"main.rj", "rules.rj"}

    (tmp_path / "assets").mkdir()
    (tmp_path / "assets/theme.css").write_text("body { background: #000; }", encoding="utf-8")
    second = asyncio.run(compiler.bots(tmp_path))
    assert second.ok and second.details["bots"]["reused"]
    assert second.details["bots"]["evidence"] == evidence

    rules.write_text("fn points(handle: entity): int { return int(handle.position.x) }", encoding="utf-8")
    failed = asyncio.run(compiler.bots(tmp_path))
    assert not failed.ok and failed.error_code == "DSL_BOTS_FAILED"
    assert "RJD5001" in failed.log and not failed.details["bots"].get("reused")
    reproduction = failed.details["reproduction"]
    assert reproduction["diagnostic"]["file"] == "rules.rj"
    assert reproduction["route"]["inputs"] == []
    repeated = asyncio.run(compiler.bots(tmp_path))
    assert not repeated.ok and repeated.details["bots"]["reused"]
    assert repeated.details["reproduction"] == reproduction


def test_bot_evidence_is_discarded_if_the_bundle_is_rebuilt(tmp_path, monkeypatch):
    engine = DslEngine({})
    compiler = tmp_path / "rjc.mjs"
    compiler.write_text("original", encoding="utf-8")
    monkeypatch.setattr(engine, "compiler_cmd", lambda: ["node", str(compiler)])

    async def rebuild_during_process(*args, **kwargs):
        compiler.write_text("rebuilt bundle", encoding="utf-8")
        return 0, json.dumps({"ok": True, "diagnostics": [], "reusedKey": "a" * 64})

    monkeypatch.setattr("ruojing.engines.dsl.run_process", rebuild_during_process)
    result = asyncio.run(engine.bots(tmp_path))
    assert not result.ok and result.error_code == "DSL_COMPILER_CHANGED"
