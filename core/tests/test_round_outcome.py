"""Round labels shared by search, playtest reports and replay receipts."""
import pytest

from ruojing.round_outcome import RoundOutcome, ending, phase, phase_field, resolve_round


@pytest.mark.parametrize("fields, field, label, result", [
    ({}, None, "", None),
    ({"phase": "  ", "status": None, "result": False, "state": {"score": 7}}, None, "", None),
    ({"phase": "  ViCtOrY\n"}, "phase", "victory", "won"),
    ({"status": " 通关 "}, "status", "通关", "won"),
    ({"result": "失败"}, "result", "失败", "lost"),
    ({"outcome": "DEAD"}, "outcome", "dead", "lost"),
    ({"phase": "结算", "score": 999}, "phase", "结算", None),
    ({"result": "finished", "score": 0}, "result", "finished", None),
    # Restart and custom stages override leftover results from the last round.
    ({"phase": "playing", "result": "win", "outcome": "lost"}, "phase", "playing", None),
    ({"phase": "won", "status": "Wave 2", "result": "won"}, "status", "wave 2", None),
    ({"status": "ready", "phase": "intro"}, "phase", "intro", None),
    ({"screen": "menu", "result": "won"}, "screen", "menu", None),
    ({"phase": "", "mode": "Paused", "result": "lost"}, "mode", "paused", None),
    ({"status": 42, "state": "running", "result": "won"}, "state", "running", None),
    ({"screen": "menu", "status": "won"}, "status", "won", "won"),
    # Generic end screens can carry a separate, more specific outcome.
    ({"phase": "gameover", "result": "胜利"}, "result", "胜利", "won"),
    ({"status": "game_over", "outcome": "defeat"}, "outcome", "defeat", "lost"),
    ({"phase": "gameover"}, "phase", "gameover", "lost"),
    ({"phase": "over", "status": "cleared", "result": "win"}, "status", "cleared", "won"),
    ({"outcome": "lost", "result": "failed"}, "result", "failed", "lost"),
])
def test_round_labels_and_canonical_endings(fields, field, label, result):
    assert resolve_round(fields) == RoundOutcome(field, label)
    assert phase_field(fields) == field
    assert phase(fields) == label
    assert ending(fields) == result


@pytest.mark.parametrize("fields", [
    {"phase": "won", "status": "lost"},
    {"result": "失败", "outcome": "通关"},
    {"phase": "ended", "result": "clear", "state": "dead"},
])
def test_disagreement_exposes_conflict_without_an_early_stop_result(fields):
    assert resolve_round(fields) == RoundOutcome(conflict=True)
    assert phase_field(fields) is None
    assert phase(fields) == ""
    assert ending(fields) is None
