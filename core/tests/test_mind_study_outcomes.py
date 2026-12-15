"""Check the independent study with visible outcomes, including games without a state API."""
import asyncio
import json
import runpy
import sys
from pathlib import Path

import pytest

STUDIES = Path(__file__).resolve().parents[2] / "docs" / "studies"
original_path = sys.path[:]
try:
    replay = runpy.run_path(str(STUDIES / "mind-delivery-20261214" / "replay.py"))
finally:
    sys.path[:] = original_path


def evaluate(case, first, *, state=None, reset=None, replay_text="新游戏", wrong_key=False):
    route = replay["plan"](case, 0, 390)
    spec = replay["CASES"][case]
    observations = {"result-0": dict(text=first, state=state),
                    "result-1": dict(text="\n".join(spec["paths"][1][1:])),
                    "replay": dict(text=replay_text, state=reset)}
    report = dict(ok=True, errors=[], steps=[
        dict(action=s.model_dump(), observation=observations.get(s.label, {})) for s in route.steps])
    if wrong_key:
        report["steps"][0]["action"]["selector"] = "#replay"
    return replay["assess"](spec, route, 0, report)["passed"]


@pytest.mark.parametrize("case,text", [
    ("keys", "接住4滴 最高连击20"), ("cloud", "送达-9封"), ("cloud", "送达９封\n送达4封"),
    ("ferry", "没能达成航向晨光，本局结局为一曲晚风"), ("ferry", "航向晨光\n旧锚新家"),
    ("fern", "还未拓印完成 目标共3步，实际共7步"), ("fern", "拓印完成\n共3步\n共7步"),
])
def test_wrong_result_is_not_a_visible_success(case, text):
    assert not evaluate(case, text)


def test_separate_positive_delta_does_not_replace_or_conflict_with_a_total():
    text = "送达 ＋1 封\n送达9封"
    assert evaluate("cloud", text, state={"total": 9})
    assert evaluate("cloud", text)
    assert not evaluate("cloud", text, state={"total": 1})
    assert not evaluate("cloud", "送达 +9 封", state={"total": 9})
    assert not evaluate("cloud", text + "\n送达1封")
    assert not evaluate("cloud", text + "\n送达−1封")
    assert not replay["visible_outcome"](replay["CASES"]["cloud"], {"text": text}, ["送达9封"], version=2)


def test_cached_v2_result_is_verified_and_rescored_without_another_browser(tmp_path, monkeypatch):
    game, proof = tmp_path / "game", tmp_path / "proof"
    game.mkdir()
    scenario = replay["plan"]("cloud", 1, 390)
    observations = {"result-0": {"text": "送达 +1 封\n送达4封", "state": {"total": 4}},
                    "result-1": {"text": "送达9封"}, "replay": {"text": "新一局"}}
    report = dict(ok=True, errors=[], steps=[
        dict(action=s.model_dump(), observation=observations.get(s.label, {})) for s in scenario.steps])
    original = replay["assess"](replay["CASES"]["cloud"], scenario, 1, report, version=2)
    assert not original["passed"]
    raw = proof / "390-1" / "0" / "raw.json"
    receipt = raw.parents[1] / "checks.json"
    replay["save"](raw, report)
    data = dict(assessment_version=2, measured=0, passed=False, revision=replay["source_revision"](game),
                scenario=scenario.model_dump(mode="json", exclude_none=True),
                attempts=[dict(original, report_sha=replay["sha"](raw), frames={})])
    replay["save"](receipt, data)
    one = replay["one"]
    monkeypatch.setitem(one.__globals__, "run_scenario", lambda *_: pytest.fail("unexpected browser"))
    rescored = asyncio.run(one("unused", game, proof, "cloud", 1, 390))
    assert rescored["passed"] and rescored["attempts"][0]["matched"] == [["送达4封"], ["送达9封"]]
    assert replay["read"](receipt) == data
    data["attempts"][0]["matched"] = [["送达4封"], ["送达9封"]]
    replay["save"](receipt, data)
    with pytest.raises(AssertionError):
        asyncio.run(one("unused", game, proof, "cloud", 1, 390))


@pytest.mark.parametrize("case", replay["CASES"])
def test_outcome_without_game_api(case):
    assert evaluate(case, " · ".join(replay["CASES"][case]["paths"][0][1:]))


def test_numeric_state_and_reset_must_agree_with_visible_outcome():
    text = "接住 ４ 滴　最高连击：２"
    assert evaluate("keys", text, state={"score": 4, "best": 2}, reset={"score": 0, "best": 0})
    assert not evaluate("keys", text, state={"score": 4, "best": 20})
    assert not evaluate("keys", text, reset={"score": 4})
    assert not evaluate("keys", text, replay_text=text)
    assert not evaluate("keys", text, wrong_key=True)
    assert not evaluate("ferry", "航向晨光", state={"ending": "一曲晚风"})


def test_comparison_keeps_late_inputs_and_replays_only_pure_disconnects(tmp_path, monkeypatch):
    one = replay["one"]
    game = tmp_path / "game"
    game.mkdir()
    seen = []
    failure = dict(ok=False, errors=[], steps=[], screenshots=[], input_timing=[dict(step=1, late_ms=200)])

    async def run(*args, **options):
        seen.append(options["capture_frames"])
        return failure

    monkeypatch.setitem(one.__globals__, "run_scenario", run)
    for recover in (False, True):
        row = asyncio.run(one("unused", game, tmp_path / "proof", "keys", 0, 390, recover=recover))
        assert not row["passed"] and row["measured"] == 0 and len(row["attempts"]) == 1
    assert seen == [True]
    failure.update(errors=["试玩浏览器连接中断"])
    assert replay["transport_failure"](failure)
    assert not replay["transport_failure"](dict(failure, errors=[*failure["errors"], "TypeError"]))
    assert not replay["transport_failure"](dict(failure, blocked_inputs=[1]))
    for recover in (False, True):
        asyncio.run(one("unused", game, tmp_path / "timing", "keys", 0, 390, recover=recover, no_capture=True))
    assert seen == [True, False, False]
    assert replay["evidence_for"](tmp_path / "timing" / "390-0")[1].name == "transport-1"


def test_interrupted_costs_are_separate_and_audit_recovery_never_replays_requests(tmp_path):
    generator = runpy.run_path(str(STUDIES / "mind-guidance-20261214" / "generate.py"))
    usage = runpy.run_path(str(STUDIES / "mind-delivery-20261214" / "study_usage.py"))
    folder = tmp_path / "free" / "cloud1"
    write = generator["write"]
    job = {"case": "cloud1"}
    write(folder / "job.json", job)
    logged = dict(prompt_tokens=100, completion_tokens=5)
    write(folder / "calls.json", [dict(tokens=logged), {}], replace=True)
    for _ in range(2):
        generator["interrupted"](folder, "TimeoutError")
        assert not generator["recover_audit"](folder, "cloud1", "free", job)
    row = usage["ledger"](tmp_path, ("free",), ["cloud1", "cloud2"])["free"]
    assert row["recorded_tokens"] == 105 and row["started"] == 1
    assert row["unaudited"] == ["cloud1"] and row["incomplete_usage"] == 1
    assert row["jobs"]["cloud1"]["unknown_calls"] == 1
    assert row["jobs"]["cloud1"]["status"] == "interrupted"
    write(folder / "generation.json", dict(status="completed", run_file="run.json", usage=logged,
                                           requests=2, usage_complete=False))
    write(folder / "opening.json", {"initial": True})
    recover = generator["recover_audit"]
    recover.__globals__["request_audit"] = lambda *args: {"verified": True}
    assert recover(folder, "cloud1", "free", job)
    assert recover(folder, "cloud1", "free", job)
    result = usage["attempt"](folder, "free")
    assert result["usage"] == logged and result["audited"] and not result["usage_complete"]
    assert json.loads((folder / "audit.json").read_bytes()) == {"verified": True}
    with pytest.raises(ValueError, match="frozen"):
        recover(folder, "cloud1", "free", {"case": "other"})
    partial = tmp_path / "free" / "cloud2"
    write(partial / "calls.json", [dict(tokens=dict(prompt_tokens=3)), dict(tokens={})])
    outcome = usage["attempt"](partial, "free")
    assert outcome["usage"] == {"prompt_tokens": 3, "completion_tokens": 0}
    assert outcome["unknown_calls"] == 2 and not outcome["usage_complete"]
