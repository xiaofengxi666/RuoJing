import pytest

from ruojing.playtest_scenarios import Expectation, check_expectation
from ruojing.project_baselines import freeze_recorded_trace
from test_canvas import creator


def metric(**overrides):
    return dict(area="feedback", path="player.speed", value=0.3, tolerance=0.1) | overrides


@pytest.mark.parametrize("value,passed", [(0.2, True), (0.4, True), (0.3, True), (0.19999, False),
                                          (0.401, False), (True, False), ("0.3", False), (None, False)])
def test_measured_state_includes_endpoints_but_requires_a_number(value, passed):
    expect = Expectation(**metric())
    check = check_expectation(expect, {}, {"state": {"player": {"speed": value}}})
    assert check["passed"] is passed
    assert check["tolerance"] == 0.1
    assert not check_expectation(expect, {}, {"state": {}})["passed"]


@pytest.mark.parametrize("override", [
    dict(tolerance=0), dict(tolerance=-1), dict(tolerance=True), dict(tolerance=float("inf")),
    dict(value=True), dict(value="0.3"), dict(value=float("nan")), dict(source="text"),
    dict(operator="less_than"), dict(criterion_id="controls"), dict(check_id="must_stop"),
])
def test_numeric_margin_cannot_relax_other_goals(override):
    with pytest.raises(ValueError):
        Expectation(**metric(**override))


def test_old_routes_keep_exact_comparison_and_serialization():
    expect = Expectation(area="feedback", path="speed", value=0.3)
    assert "tolerance" not in expect.model_dump()
    assert not check_expectation(expect, {}, {"state": {"speed": 0.301}})["passed"]
    trace = freeze_recorded_trace("加速手感", "desktop", [{"kind": "key", "code": "ArrowRight"}],
                                  expect=Expectation(**metric()))
    assert trace.model_dump()["steps"][-1]["expect"]["tolerance"] == 0.1


def test_unreliable_numeric_sample_cannot_pass():
    expect = Expectation(**metric())
    for sample in ({"state": {"player": {"speed": 0.3}}, "stateError": "read failed"},
                   {"state": {"player": {"speed": 0.3}}, "nonfinite": True},
                   {"state": {"player": {"speed": float("inf")}}}):
        assert not check_expectation(expect, {}, sample)["passed"]


def test_browser_replay_required_before_saving_a_numeric_margin(creator):
    svc = creator.app.state.services
    project = svc.storage.create_project("加速手感", "web", "2d")
    if not svc.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    pid = project["id"]
    svc.ensure_scaffold(pid)
    svc.storage.write_game_file(pid, "index.html", """<!doctype html><button>Go</button><script>
let speed = 0;
addEventListener('keydown', e => { if (e.code === 'ArrowRight') speed = 0.4 });
window.__ruojingInspect = () => ({ player: { speed } });
</script>""")
    url = f"/api/projects/{pid}/playtest-baselines/record"
    body = dict(name="加速手感", expected_revision=svc.storage.game_revision(pid),
                events=[dict(kind="key", code="ArrowRight", duration_ms=100)])
    rejected = creator.post(url, json=dict(body, expect=metric(tolerance=0.09)))
    assert rejected.status_code == 400, rejected.text
    assert not svc.storage.baselines.list(pid)
    saved = creator.post(url, json=dict(body, expect=metric()))
    assert saved.status_code == 201, saved.text
    assert saved.json()["item"]["scenario"]["steps"][-1]["expect"]["tolerance"] == 0.1
