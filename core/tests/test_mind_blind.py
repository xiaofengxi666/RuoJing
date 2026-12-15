"""Volunteer ballots are distinct from model scoring and automated runs."""
from copy import deepcopy
from pathlib import Path
import runpy

import pytest


summarize = runpy.run_path(str(Path(__file__).resolve().parents[2] / "docs" / "studies"
                               / "mind-preview-20261214" / "blind.py"))["summarize"]
KEY = dict(study="blind-group", arms=["self", "notes"],
           pairs={"cloud1": {"q": "self", "r": "notes"}, "fern1": {"x": "self", "y": "notes"}})


def ballot():
    return dict(version=2, study=KEY["study"], participant="1" * 32, ballots={
        "cloud1": dict(order=["q", "r"], art="B", feel=None, revealed=False, opened=[True, True], played=[True, False]),
        "fern1": dict(order=["y", "x"], art="A", feel="tie", revealed=False, opened=[True, True], played=[True, True]),
    })


def test_count_blind_preferences_separately_after_decoding_the_display_order():
    a, b = ballot(), ballot()
    b.update(participant="2" * 32)
    b["ballots"]["cloud1"].update(art=None)
    b["ballots"]["fern1"].update(art=None, feel="B")
    report = summarize(KEY, [a, b, deepcopy(a)])
    assert report["profiles"] == 2 and report["duplicate_exports"] == 1
    assert report["ballots"]["art"] == dict(self=0, notes=2, tie=0, skipped=2)
    assert report["per_profile"]["art"] == dict(self=0, notes=1, tie=0, skipped=1)
    assert report["by_game"]["fern1"]["feel"] == dict(self=1, notes=0, tie=1, skipped=0)
    assert report["by_game"]["cloud1"]["feel"]["skipped"] == 2
    assert summarize(KEY, [])["profiles"] == 0


@pytest.mark.parametrize("change", [
    dict(revealed=True), dict(order=["r", "r"]), dict(order=["x", "y"]), dict(feel="A"),
    dict(played=[True, 1]), dict(played=[False]), dict(opened=[False, True]), dict(art="self"),
])
def test_reject_unblinded_invalid_or_open_only_replay_votes(change):
    data = ballot()
    data["ballots"]["cloud1"].update(change)
    with pytest.raises(ValueError):
        summarize(KEY, [data])


@pytest.mark.parametrize("change", [
    dict(version=1), dict(study="other"), dict(participant=""), dict(simulated=True), dict(ballots={}),
])
def test_reject_wrong_study_and_legacy_exports(change):
    with pytest.raises(ValueError):
        summarize(KEY, [dict(ballot(), **change)])


def test_conflicting_exports_with_the_same_profile_require_explicit_resolution():
    a, b = ballot(), ballot()
    b["ballots"]["fern1"]["art"] = "tie"
    with pytest.raises(ValueError, match="不同答卷"):
        summarize(KEY, [a, b])
