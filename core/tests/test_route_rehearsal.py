"""A rehearsal can only score checks it has actually evaluated."""
import asyncio

import pytest

from ruojing.playtesting import Expectation
from ruojing.route_rehearsal import Rehearsal, rehearse


def run(game, expect, **extra):
    (game / "src").mkdir(exist_ok=True)
    (game / "src/rules.js").write_text("""
export const DT = 1/60;
export function createState() { return {phase:'playing', result:'win', score:0} }
export function step(state, action) { return state }
""", encoding="utf-8")
    steps = [dict(action="key", key="Enter", label="开始"),
             dict(action="wait", label="结局", expect=expect) | extra]
    args = Rehearsal(scenario=dict(name="排练", steps=steps), seed=0, inputs=dict(start=["Enter"]),
                     samples=4, sweep=[dict(step=1, values=[40, 120])])
    return asyncio.run(rehearse(game, args))


@pytest.mark.parametrize("expect,kind", [
    (None, "no_goal"),
    (dict(area="ending", path="missing", value="won"), "unmodeled"),
    (dict(area="ending", source="text", value="won"), "unmodeled"),
])
def test_no_target_or_unmodeled_checks_abstain_even_in_sweeps(tmp_path, expect, kind):
    report = run(tmp_path, expect)
    assert report["verdict"] == "abstain" and report["pass_rate"] is None
    assert report["sample_counts"][kind] == 4 and report["sample_counts"]["evaluated"] == 0
    assert report["sweep"]["stable"] == 0 and not report["sweep"]["best"]
    assert report["sweep"]["abstained"] == 2 and report["median_passed"] is None


@pytest.mark.parametrize("extra", [dict(hold=["Space"]), dict(action="key", key="Space")])
def test_unmapped_input_cannot_credit_a_true_check(tmp_path, extra):
    report = run(tmp_path, dict(area="progress", path="score", value=0), **extra)
    assert report["unmapped_inputs"] == ["键 Space"] and report["verdict"] == "abstain"
    assert report["sample_counts"]["unmapped"] == 4
    assert report["steps"][1]["check"]["status"] == "unmapped"
    assert report["pass_rate"] is None and report["steps"][1]["check_pass_rate"] is None
    assert not report["sweep"]["best"]


@pytest.mark.parametrize("expected,verdict,rate", [
    (dict(area="ending", value="playing"), "stable", 1),
    (dict(area="feedback", path="score", value=0.1, tolerance=0.1), "stable", 1),
    (dict(area="feedback", path="score", value=0.1, tolerance=0.09), "fails", 0),
    (dict(area="ending", value="won"), "fails", 0),
    (Expectation.victory({"phase": "over", "result": "win"}), "fails", 0),
])
def test_evaluated_checks_keep_real_pass_and_failure_rates(tmp_path, expected, verdict, rate):
    report = run(tmp_path, expected)
    assert report["verdict"] == verdict and report["sample_counts"]["evaluated"] == 4
    assert report["pass_rate"] == rate == report["steps"][1]["check_pass_rate"]
    assert report["sweep"]["stable"] == 2 * rate and len(report["sweep"]["best"]) == 2
    assert report["sweep"]["best"][0]["median_passed"] is bool(rate)
