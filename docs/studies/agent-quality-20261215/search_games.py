"""Test oracles for the four archived builds. Never passed to the search policy."""
from dataclasses import dataclass
from itertools import product
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent / "mind-acceptance-20261215"))
from choices import read, routes, source, source_revision
from ruojing.playtesting import Expectation, PlayScenario, PlayStep

LIGHTHOUSES = {
    "new3": ("13b678dd33d779526be9d420b2404d81f31b6106bbce5f4c2fd49c0196750934", (4, 1, 2, 5, 4), 2, 3),
    "new4": ("61e1297b7a3d277b8c01828a1c3ea8f02b0210a11b6a1a0a0513e166eb91150c", (1, 4, 3, 1, 5), 2, 2),
    "focus14": ("13ea27858ec0eaece738fa8ed2d42789d6b8a9813c8976d17f36b760fb7ff5e5", (3, 1, 2, 5, 4), 3, 2),
}


def light_scores(ships, initial, gain):
    scores = {}
    for moves in product("AD", repeat=5):
        total, oil = 0, initial
        for move, value in zip(moves, ships, strict=True):
            if move == "A":
                oil -= 2
                if oil < 0:
                    break
                total += value
            else:
                oil = min(4, oil + gain)
        else:
            scores["".join(moves)] = total
    return scores


@dataclass(frozen=True)
class Board:
    name: str
    path: Path
    revision: str
    scores: dict
    keys: dict
    metric: str

    @property
    def starts(self):
        return sorted(s for s, score in self.scores.items() if score < max(self.scores.values()))

    def seed(self, device, path):
        def move(code, target, **kw):
            press = dict(action="key", key=code) if device == "desktop" else dict(action="touch", selector="#" + target)
            return PlayStep(**press, duration_ms=70, label=target, **kw)

        cloud = self.name == "cloud"
        steps = []
        if self.name != "new4":
            steps.append(move("Enter", "start", expect=dict(area="start", path="phase",
                                                           value="play" if cloud else "playing")))
        for digit in path:
            steps.extend([move(*self.keys[digit]), PlayStep(action="wait", label="转场", duration_ms=850 if cloud else 180)])
        steps[-1].expect = Expectation(area="progress", path=self.metric, value=self.scores[path])
        return PlayScenario(name="五站投递" if cloud else "五夜引航", steps=steps, seed=123, device=device)

    def planned(self, steps):
        if self.name != "new4":
            steps = steps[1:]
        labels = {control: symbol for symbol, (key, target) in self.keys.items() for control in (key, "#" + target)}
        return "".join(labels.get(step.selector or step.key, "?") for step in steps
                       if step.action in {"key", "click", "touch"})

    def outcome(self, observation, trial):
        state = observation["state"]
        text = "".join(observation["text"].split())
        if self.name == "cloud":
            actual = "".join(map(str, state["choices"]))
            assert trial.phase == "end" and f"送达{trial.score}封" in text
        else:
            history = state["log" if self.name == "new4" else "history"]
            assert all(type(lit) is bool for lit in history)
            actual = "".join("A" if lit else "D" for lit in history)
            label = {"new4": f"五夜救回{trial.score}艘", "new3": f"{trial.score}/16艘归港",
                     "focus14": f"救回{trial.score}/15艘"}[self.name]
            assert label in text, (self.name, label, text[:180])
            assert trial.phase == (("won" if trial.score else "lost") if self.name == "focus14" else "ended")
        assert actual in self.scores and trial.score == self.scores[actual]
        return actual


def board(name):
    if name == "cloud":
        game = source(ROOT / ".validation/rq02/mind/cloud2", "mind", "cloud2")
        rev = read(HERE / "evidence.json")["trials"]["cloud2"]["mind"]["revision"]
        scores = {keys: int(text[2:-1]) for keys, text in routes("cloud2").items()}
        selected = Board(name, game, rev, scores, {"1": ("Digit1", "k1"), "2": ("Digit2", "k2")}, "sent")
    else:
        game, = (ROOT / ".validation/q13" / name / "light1/home/projects").glob("*/game")
        rev, ships, initial, gain = LIGHTHOUSES[name]
        selected = Board(name, game, rev, light_scores(ships, initial, gain),
                         {"A": ("KeyA", "light"), "D": ("KeyD", "dark")}, "score")
    assert source_revision(game) == rev
    assert len(selected.scores) == 19 and len(selected.starts) == 18
    return selected
