"""Interpret public round labels consistently across search, reports and replay."""
from dataclasses import dataclass

PHASE_FIELDS = ("phase", "status", "result", "outcome", "screen", "mode", "state")
WINS = {"won", "win", "victory", "cleared", "clear", "胜利", "通关"}
LOSSES = {"lost", "lose", "defeat", "failed", "dead", "gameover", "game_over", "失败"}
SCORE_ENDS = {"over", "end", "ended", "finished", "result", "complete", "结算"}
STARTS = {"menu", "ready", "title", "start", "intro", "idle", "home"}
_NEUTRAL_ENDS = SCORE_ENDS | {"gameover", "game_over"}


@dataclass(frozen=True)
class RoundOutcome:
    field: str | None = None
    label: str = ""
    conflict: bool = False


def resolve_round(fields):
    labels = {key: value.strip().casefold() for key in PHASE_FIELDS
              if isinstance(value := fields.get(key), str) and value.strip()}
    stages = [key for key in ("phase", "status") if key in labels]
    # A restart can leave the preceding round's result in the state. Even a
    # custom phase is authoritative unless it explicitly denotes an ending.
    for key in stages:
        if labels[key] not in WINS | LOSSES | SCORE_ENDS:
            return RoundOutcome(key, labels[key])
    if not stages:
        for key in ("screen", "mode", "state"):
            if labels.get(key) in STARTS | {"playing", "paused", "running"}:
                return RoundOutcome(key, labels[key])
    # Some exporters use gameover for both endings, with a separate winner.
    decisive = [key for key, label in labels.items()
                if label in WINS | LOSSES and not (key in stages and label in _NEUTRAL_ENDS)]
    if len({labels[key] in WINS for key in decisive}) > 1:
        return RoundOutcome(conflict=True)
    key = decisive[0] if decisive else next(iter(labels), None)
    return RoundOutcome(key, labels.get(key, ""))


def phase_field(fields):
    return resolve_round(fields).field


def phase(fields):
    return resolve_round(fields).label


def ending(fields):
    """Canonical result stored in early-stop receipts."""
    label = phase(fields)
    return "won" if label in WINS else "lost" if label in LOSSES else None
