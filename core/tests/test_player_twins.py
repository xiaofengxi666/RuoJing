import json
from pathlib import Path
from random import Random

import pytest

from ruojing.playtesting import PlayStep
from ruojing.player_twins import MAX_MEMORY_BYTES
from ruojing.twin_search import (ACTIONS, DEFAULTS, Calibration, Habits, Memory, Player,
                                 Sensation, Session, Transition, TwinRequest)
from test_canvas import creator

REV = "b" * 64
SAMPLE = dict(expected_revision=REV, consent=True, sample_id="99c3b186-7394-4aa2-9147-5161c4eba94f",
              actions={"Space": 3, "cell-8": 1}, holds=[0, 0, 4, 0, 0], gaps=[3, 0, 0, 0, 0], repeats=2)


def test_opt_in_only_stores_a_bounded_histogram():
    for bad in [dict(consent=False), dict(holds=[1]), dict(holds=[5] * 5), dict(actions={"code": 4}),
                dict(repeats=3), dict(repeats=0), dict(events=["raw"]), dict(positions=[]), dict(sample_id="-" * 36),
                dict(holds=[0, 0, "4", 0, 0]), dict(gaps=[3, False, 0, 0, 0]), dict(actions={"Space": "4"}),
                dict(actions={}), dict(actions={"Space": 3, "cell-8": True})]:
        with pytest.raises(ValueError):
            Calibration.model_validate(SAMPLE | bad)
    m = Memory(revision=REV)
    sample = Calibration.model_validate(SAMPLE)
    m.add(sample)
    m.add(sample)
    assert m.habits.samples == 1 and m.habits.actions == SAMPLE["actions"]
    p = Player(m, TwinRequest(expected_revision=REV, profile="calibrated"))
    actions = [p.choose(0, []) for _ in range(80)]
    assert sum(a[0] == "Space" for a in actions) > 40
    assert all(a[1].duration_ms == 300 for a in actions)
    assert all(a[2] == 0 for a in actions)


def test_complete_long_take_calibrates_once_but_excess_input_is_rejected():
    counts = [0, 0, 512, 0, 0]
    full = SAMPLE | dict(actions={"Space": 512}, holds=counts, action_holds={"Space": counts},
                         gaps=[511, 0, 0, 0, 0], repeats=511)
    memory = Memory(revision=REV)
    for _ in range(2):
        memory.add(Calibration.model_validate(full))
    assert memory.habits.samples == 1 and memory.habits.action_holds == {"Space": counts}
    assert memory.habits.repeats == 511
    # The total bound still applies even if each row and column is within the limit.
    extra = [1, 0, 0, 0, 0]
    with pytest.raises(ValueError, match="操作分布"):
        Calibration.model_validate(full | dict(actions={"Space": 512, "Enter": 1},
            action_holds={"Space": counts, "Enter": extra}, holds=[1, 0, 512, 0, 0], gaps=[512, 0, 0, 0, 0]))
    # The distinct-action cap is independent of the 64-step baseline contract.
    actions = {f"cell-{i}": 1 for i in range(96)}
    wide = SAMPLE | dict(actions=actions, holds=[96, 0, 0, 0, 0], action_holds=dict.fromkeys(actions, extra),
                         gaps=[95, 0, 0, 0, 0], repeats=0)
    assert Calibration.model_validate(wide).actions == actions


def test_hold_histograms_preserve_action_timing_without_order_or_raw_durations():
    rows = {"Space": [0, 0, 0, 3, 0], "cell-8": [1, 0, 0, 0, 0]}
    values = SAMPLE | dict(action_holds=rows, holds=[1, 0, 0, 3, 0])
    for bad in [{}, {"Space": rows["Space"]}, rows | {"extra": [0] * 5},
                rows | {"cell-8": [0, 0, 0, 0, 1]}, rows | {"Space": [0, 0, 0, 2, 0]},
                rows | {"cell-8": [1]}, rows | {"cell-8": [True, 0, 0, 0, 0]}]:
        with pytest.raises(ValueError):
            Calibration.model_validate(values | dict(action_holds=bad))

    memory = Memory(revision=REV)
    # Existing projects and clients can keep their original pooled statistics.
    memory.add(Calibration.model_validate(SAMPLE | dict(sample_id="56ce8717-7394-4aa2-9147-5161c4eba94f")))
    memory.add(Calibration.model_validate(values))
    memory.add(Calibration.model_validate(values))
    assert memory.habits.samples == 2 and memory.habits.action_holds == rows
    memory = Memory.model_validate_json(memory.model_dump_json()).migrate("c" * 64)
    player = Player(memory, TwinRequest(expected_revision=memory.revision, profile="calibrated"))
    observed = {player.choose(0, [])[1].duration_ms for _ in range(60)}
    assert observed == {80, 500}
    for _ in range(80):
        key, step, _ = player.choose(0, [])
        assert step.duration_ms == (500 if key == "Space" else 80)
    memory.add(Calibration.model_validate(values | dict(sample_id="1322b186-7394-4aa2-9147-5161c4eba94f")))
    assert memory.habits.action_holds == {"Space": [0, 0, 0, 6, 0], "cell-8": [2, 0, 0, 0, 0]}


@pytest.mark.parametrize("repeats", [0, 3, 8])
def test_repeat_rate_and_action_distribution_are_calibrated_together(repeats):
    habits = Habits(samples=1, actions={"Space": 5, "ArrowUp": 3, "cell-9": 2},
                    repeats=repeats, gaps=[0, 9, 0, 0, 0])
    rng = Random(42)
    previous = None
    repeat_count, space = 0, 0
    for _ in range(16000):
        action = habits.sample_action(rng, previous)
        repeat_count += action == previous
        space += action == "Space"
        previous = action
    assert abs(repeat_count / 15999 - repeats / 9) < .015
    assert abs(space / 16000 - .5) < .035


def test_continuous_memory_at_capacity_can_be_reopened():
    # Even all three profiles filling every screen and coordinate cell must
    # leave room for six maximal frames, the graph and the original samples.
    m = Memory(revision=REV, rounds=1000000, screens=160)
    m.ids = [str(i).zfill(36) for i in range(300)]
    m.impressions = ["A" * 856] * 160
    m.habits.actions = dict.fromkeys(ACTIONS, 19000)
    m.habits.action_holds = dict.fromkeys(ACTIONS, [19000] * 5)
    m.effects = dict.fromkeys(ACTIONS, 1000000)
    for i in range(160):
        for profile in ("calibrated", "curious", "unsteady"):
            m.visits[f"{profile}:{i}"] = dict.fromkeys(ACTIONS, 1000000)
        m.salient[str(i)] = [f"cell-{k}" for k in range(6)]
        m.links[str(i)] = {f"cell-{k}": Transition(screen=159, x=900, y=610, hold=940) for k in range(12)}
    step = Sensation(action="ArrowRight", hold_ms=940, gap_ms=1500, screen=159,
                     changed=False, novel=False, sound=False)
    m.trials = [Session(profile="calibrated", seed=123, steps=[step] * 32, outcome="unknown",
                        stop="budget", samples=300, picture="A" * 100000)] * 6
    data = m.model_dump_json().encode()
    assert len(data) < MAX_MEMORY_BYTES
    assert Memory.model_validate_json(data) == m


@pytest.mark.parametrize("split", [False, True])
def test_browser_uses_sampled_pointer_holds_and_inter_action_gaps(creator, split):
    services = creator.app.state.services
    if not services.engines["web"].browser():
        pytest.skip("需要安装浏览器")
    store = services.storage
    pid = store.create_project("长按分身", "web", "2d")["id"]
    game = b"""<!doctype html><script>
        let t, presses=0, held=true
        addEventListener('mousedown', () => {t = performance.now()})
        addEventListener('mouseup', () => {held = held && performance.now() - t >= 220; presses++})
        window.__ruojingInspect = () => ({status:held && presses===3 ? 'won' : 'lost'})
        </script>"""
    if split:
        game = game.replace(b"status:", b"phase:'over',result:").replace(b"'won'", b"'win'").replace(b"'lost'", b"'lose'")
    store.write_game_bytes(pid, "index.html", game)
    url = f"/api/projects/{pid}/player-twin"
    scope = dict(expected_revision=store.game_revision(pid))
    response = creator.post(url + "/calibrate", json=SAMPLE | scope | dict(
        actions={"cell-29": 4}, repeats=3, gaps=[0, 0, 3, 0, 0]))
    assert response.status_code == 200, response.text
    trial = creator.post(url + "/explore", json=dict(**scope, profile="calibrated", steps=3)).json()["trials"][0]
    assert [s["hold_ms"] for s in trial["steps"]] == [300, 300, 300]
    assert [s["gap_ms"] for s in trial["steps"]] == [0, 350, 350]
    assert trial["outcome"] == "won"


def test_curiosity_uses_unvisited_actions_and_resets_on_revision():
    m = Memory(revision=REV)
    p = Player(m, TwinRequest(expected_revision=REV, profile="curious"))
    assert m.register(bytes(640)) == (0, True)
    assert m.register(bytes([1]) * 640) == (0, False)
    assert m.register(bytes([20]) * 640) == (1, True)
    assert len({p.choose(0, [])[0] for _ in range(7)}) == 7
    assert len(m.visits) == 1
    assert not m.migrate("d" * 64).visits
    with pytest.raises(ValueError, match="校准"):
        Player(m, TwinRequest(expected_revision=REV, profile="calibrated"))


def test_curiosity_uses_only_observed_transitions_to_reach_untried_branches():
    m = Memory(revision=REV)
    for i in range(4):
        assert m.register(bytes([i * 32]) * 640) == (i, True)
        m.visits[f"curious:{i}"] = dict.fromkeys(DEFAULTS, 1)
    m.salient["3"] = ["cell-42"]
    button = PlayStep(label="cell-11", action="click", x=915, y=52, duration_ms=100)
    m.connect(0, 1, "cell-11", button)
    m.connect(1, 0, "Enter", PlayStep(label="Enter", action="key", key="Enter", duration_ms=150))
    m.connect(1, 3, "ArrowRight", PlayStep(label="go", action="key", key="ArrowRight", duration_ms=300))
    assert m.point_towards_untried(0, 2) is None
    # Save and reopen between rounds. A loop back to screen 0 must not trap the search.
    m = Memory.model_validate_json(m.model_dump_json())
    p = Player(m, TwinRequest(expected_revision=REV, profile="curious", steps=3))
    first = p.choose(0, [])
    assert first[0] == "cell-11" and (first[1].x, first[1].y) == (915, 52)
    p.record(first, 0, 1, False, False)
    second = p.choose(1, [])
    assert second[0] == "ArrowRight" and second[1].duration_ms == 300
    p.record(second, 1, 3, False, False)
    last = p.choose(3, ["cell-42"])
    assert last[0] == "cell-42"
    p.record(last, 3, 3, False, False)
    assert [step.via_memory for step in p.steps] == [True, True, False]
    assert not m.point_towards_untried(0, 10)
    m.connect(0, 0, "cell-11", button)
    assert not m.links["0"] and not m.migrate("c" * 64).links


def test_browser_exploration_is_independent_and_continuable(creator):
    services = creator.app.state.services
    if not services.engines["web"].browser():
        pytest.skip("需要安装浏览器")
    store = services.storage
    pid = store.create_project("分身", "web", "2d")["id"]
    for entry in (Path(__file__).parent / "fixtures/studio").iterdir():
        store.write_game_bytes(pid, entry.name, entry.read_bytes())
    revision = store.game_revision(pid)
    url = f"/api/projects/{pid}/player-twin"
    scope = dict(expected_revision=revision)
    assert creator.post(url + "/calibrate", json=SAMPLE).status_code == 409
    for _ in range(2):
        response = creator.post(url + "/calibrate", json=SAMPLE | scope)
        assert response.status_code == 200, response.text
        assert response.json()["habits"]["samples"] == 1
        assert "ids" not in response.json()
    for i, profile in enumerate(("calibrated", "curious")):
        response = creator.post(url + "/explore", json=dict(**scope, profile=profile, steps=4))
        assert response.status_code == 200, response.text[:250]
        result = response.json()
        assert result["rounds"] == i + 1
        trial = result["trials"][0]
        assert trial["profile"] == profile and len(trial["steps"]) == 4 and trial["picture"].startswith("/9j/")
        if not i:
            assert trial["outcome"] == "lost"
            assert trial["steps"][0]["action"] == "Space"
        else:
            assert len(set(item["action"] for item in trial["steps"])) == 4
        assert result["screens"] >= 2
        assert not store.baselines.list(pid)
    assert creator.get(url).json() == result
    assert store.game_revision(pid) == revision
    assert creator.post(url + "/clear", json=scope).json()["habits"]["samples"] == 0
    saved = json.loads((store.project_dir(pid) / "runtime/player-twin.json").read_text("utf8"))
    assert not saved["trials"] and not saved["ids"] and not saved["impressions"]
