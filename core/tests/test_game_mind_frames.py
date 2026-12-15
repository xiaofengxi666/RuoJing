"""Protect the last useful gameplay reaction without adding inputs or dropping mandatory frames."""
import pytest

from ruojing.mind_playthrough import Playthrough
from ruojing.playtesting import planned_captures, timed_feedback_frame
from ruojing.runtime.playtest_images import playtest_panels


def performance(*, include_again=True, lead_in=False):
    def hit(mark, label, at_ms, path, value):
        return dict(mark=mark, key="Space", touch="#tap", label=label, at_ms=at_ms, path=path, value=value)

    seq = [hit("start", "开始演出", 0, "phase", "playing")]
    if lead_in:
        seq.append(dict(wait=100, path="score", value=0))
    seq.extend([hit("core", "首次击中", 1800, "combo", 1),
                hit("peak", "密集段落", 4200, "combo", 2),
                hit("climax", "连击最高", 5900, "combo", 3),
                dict(wait=1800, label="错过后断连", path="combo", value=0),
                dict(mark="ending", label="演出结算", wait=3200, value="done"),
                hit("restart", "重新开演", 15000, "phase", "playing")])
    if include_again:
        seq.append(hit("again", "重开命中", 16800, "combo", 1))
    return Playthrough.model_validate(dict(
        genre="节拍游戏", fun="跟着节拍点击", outcome="结束后重开", signature="踏点时舞台灯亮",
        style_en="Footlights around a moonlit stage", original_art="assets/dancer.svg",
        steps=seq, idle_ms=11400, positive="score"))


@pytest.mark.parametrize("device", ["mobile", "desktop"])
@pytest.mark.parametrize("again,lead_in", [(True, False), (False, False), (True, True)])
def test_timed_mind_shows_miss_without_losing_milestones_or_a_distinct_pre_action(device, again, lead_in):
    route = performance(include_again=again, lead_in=lead_in).route(device)
    steps = route.steps
    feedback = timed_feedback_frame(steps)
    assert steps[feedback].expect.path == "combo" and steps[feedback].expect.value == 0
    assert len(planned_captures(steps)) == 7
    assert steps[-1].capture
    assert all(s.capture for s in steps if s.purpose or s.expect and s.expect.area in ("ending", "restart"))
    assert [s.at_ms for s in steps if s.at_ms is not None] == [0, 1800, 4200, 5900, 15000] + ([16800] if again else [])
    if lead_in:
        assert steps[1].capture and not steps[feedback].capture
    else:
        assert steps[1].burst and steps[feedback].capture
        assert steps[0].capture is (not again)


def test_manual_timed_tail_precedes_incidental_frames_and_honours_reserved_slots():
    steps = performance().route("desktop").steps
    feedback = timed_feedback_frame(steps)
    steps[feedback].capture = False
    assert planned_captures(steps) == {n for n, s in enumerate(steps) if s.capture} | {feedback}
    assert feedback not in planned_captures(steps, reserved=(0,))
    steps[0].capture = True
    assert feedback not in planned_captures(steps)
    assert len(planned_captures(steps)) == 7


@pytest.mark.parametrize("invalid", ["untimed", "no_climax", "no_end", "phase", "unasserted", "more_input", "hold"])
def test_no_implicit_feedback_frame_without_an_asserted_timed_tail(invalid):
    steps = performance().route("mobile").steps
    f = timed_feedback_frame(steps)
    if invalid == "untimed":
        for step in steps:
            step.at_ms = None
    elif invalid == "no_climax":
        steps[f - 1].purpose = None
    elif invalid == "no_end":
        steps[f + 1].expect = None
    elif invalid == "phase":
        steps[f].expect.path = "phase"
    elif invalid == "unasserted":
        steps[f].expect = None
    elif invalid == "hold":
        steps[f].hold = ["Space"]
    else:
        steps.insert(f + 1, steps[f - 1].model_copy(update={"purpose": None, "at_ms": 9200}))
    assert timed_feedback_frame(steps) is None


@pytest.mark.parametrize("mode", ["regular", "paired", "failed", "absent"])
def test_timed_reaction_survives_the_maker_sheet_limit(mode):
    route = performance(include_again=False).route("mobile")
    index = timed_feedback_frame(route.steps)
    frames = [dict(step_index=i, file=f"{i}.png", sha256=str(i))
              for i in [-1, *sorted(planned_captures(route.steps))] if mode != "absent" or i != index]
    frames.append(dict(step_index=1, sequence=[dict(file=f"b{j}.png", sha256=f"b{j}") for j in range(4)]))
    report = dict(scenario=route.model_dump(), screenshots=frames, ok=mode != "failed", checks=[])
    if mode == "paired":
        report["world_model"] = dict(visual_check=dict(
            step=2, step_indices=[0, 1], before_file="0.png", after_file="1.png"))
    if mode == "failed":
        report["checks"].append(dict(step=index, passed=False))
    panels = playtest_panels(report)
    assert len(panels) <= 8
    tags = [tag for _, _, tag, _ in panels]
    assert "burst" in tags and "ending" in tags
    if mode == "paired":
        assert tags[:2] == ["before input", "after input"]
    if mode == "failed":
        assert "fail" in tags and "reaction" not in tags
    elif mode == "absent":
        assert "reaction" not in tags
    else:
        assert [shot["file"] for _, _, tag, shot in panels if tag == "reaction"] == [f"{index}.png"]
