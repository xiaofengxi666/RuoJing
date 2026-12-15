"""A failed play can suggest the next repair without producing a verified edge."""
from copy import deepcopy

import pytest

from ruojing.world_model import route_insight


def route(states, ok=False):
    actions = [dict(action="key", key="Space", label=f"按键{i}") for i in range(len(states) - 1)]
    return dict(id="pt", name="原路线", device="desktop", report_url="local", ok=ok,
                initial={"state": states[0]}, input_actions=["key"] * len(actions),
                checks=[] if ok else [dict(passed=False, step=0, label="点灯", path="oil", value=4, actual=6)],
                screenshots=[{"file": "frame.png"}], scenario={"steps": actions},
                steps=[dict(index=i, action=deepcopy(action), observation={"state": states[i+1]})
                       for i, action in enumerate(actions)])


def losses():
    return route([dict(phase=phase, lost=value, saved=0, oil=6)
                  for phase, value in (("title", 0), ("playing", 2), ("playing", 8), ("result", 13))])


def test_failed_play_reports_anomaly_without_observed_edges(monkeypatch):
    report = losses()
    frozen = deepcopy(report)
    monkeypatch.setattr("ruojing.world_model.WorldGraph.observe", lambda *_: pytest.fail("failure entered graph"))
    data = route_insight(report)
    assert report == frozen and data["observed"] == 0 and "examples" not in data
    info = data["diagnostic"]
    assert info["failed_check"] == dict(step=0, label="点灯", path="oil", value=4, actual=6)
    assert info["outcome_check"]["total"] == 13
    assert info["nearby"] == dict(step_index=0, changes=[
        dict(field="phase", before="title", after="playing"), dict(field="lost", before=0, after=2)])


def test_broken_last_action_keeps_only_the_intact_prefix():
    report = route([dict(level=n) for n in (1, 3, 4)])
    report.update(errors=["控件不可见"], checks=[])
    report["steps"][-1] = dict(index=1, error="控件不可见")
    detail = route_insight(report)["diagnostic"]
    assert detail["completed_steps"] == 1 and detail["first_error"] == "控件不可见"
    assert detail["review"][0]["field"] == "level"
    assert detail["nearby"]["changes"][0] == {"field": "level", "before": 1, "after": 3}


@pytest.mark.parametrize("change", [
    dict(visual_setup=True), dict(standalone=True), dict(blocked_inputs=["unavailable"]),
    dict(blocked_requests=["local"]), dict(nonfinite_state=["oil"]), dict(input_actions=[]),
])
def test_ineligible_reports_cannot_produce_changes(change):
    data = route_insight({**losses(), **change})
    assert data["observed"] == 0
    assert not {"nearby", "review", "outcome_check"}.intersection(data.get("diagnostic", {}))


@pytest.mark.parametrize("step", [
    dict(reloaded=True), dict(observation=None), dict(observation={"stateError": "bad"}),
    dict(error="late"), dict(action={"action": "wait"}), dict(index=7),
])
def test_stop_diagnosing_at_first_unreliable_step(step):
    report = losses()
    report["steps"][1].update(step)
    info = route_insight(report)["diagnostic"]
    assert info["completed_steps"] == 1 and "outcome_check" not in info


def test_empty_chart_warning_needs_an_explicit_combination_of_counts():
    end = dict(phase="won", totalNotes=0, hits=0, misses=0)
    def evaluate(state):
        return route_insight(route([{"phase": "playing"}, state], ok=True))
    assert evaluate(end)["outcome_check"]["field"] == "totalNotes"
    for change in (dict(phase="playing"), dict(totalNotes=None), dict(totalNotes=False), dict(totalNotes=5),
                   dict(hits=1), dict(misses=5)):
        assert "outcome_check" not in evaluate({**end, **change})
