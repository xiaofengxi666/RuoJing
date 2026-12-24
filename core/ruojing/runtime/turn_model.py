"""Small deterministic turn model for deriving independent witnesses from the user goal."""
from collections import deque
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import Literal


@dataclass(frozen=True)
class State:
    points: int = 0
    power: int = 0
    turn: int = 0
    waited: int = 0
    done: bool = False


@dataclass(frozen=True)
class Rules:
    finish: Literal["target", "gate", "verdict", "total"]
    target: int
    initial: int = 0
    capacity: int = 0
    cost: int = 0
    refill: int = 0
    rounds: int = 0
    rewards: tuple[int, ...] = ()
    delay: int = 0
    undo: bool = False
    single: bool = False
    full_turn: bool = False

    @property
    def actions(self):
        yield "core"
        if self.cost:
            yield "charge"
        elif self.rounds:
            yield "skip"
        if self.delay:
            yield "wait"
        if self.finish == "gate":
            yield "enter"

    def unlocked(self, state):
        return state.points >= self.target and state.waited >= self.delay

    def advance(self, state, action):
        """Return None for a forbidden action. Only legal moves spend a turn."""
        if state.done:
            return None
        if action == "core":
            if state.power < self.cost or self.finish == "gate" and state.points >= self.target:
                return None
            reward = self.rewards[state.turn] if self.rewards else 1
            state = replace(state, power=state.power - self.cost, points=state.points + reward)
        elif action == "charge":
            if not self.cost or state.power == self.capacity and not self.full_turn:
                return None
            state = replace(state, power=min(self.capacity, state.power + self.refill))
        elif action == "wait":
            if state.points < self.target or state.waited >= self.delay:
                return None
            state = replace(state, waited=state.waited + 1)
        elif action == "enter":
            if self.finish != "gate" or not self.unlocked(state):
                return None
            return replace(state, done=True)
        elif action != "skip" or self.cost or not self.rounds:
            return None
        if self.rounds:
            return replace(state, turn=state.turn + 1, done=state.turn + 1 == self.rounds)
        return replace(state, done=self.finish == "target" and state.points >= self.target)

    def trace(self, actions):
        """One-step rollback uses a prior model state, never the game's own saved score."""
        state, prior = State(power=self.initial), None
        yield "start", state, False
        for action in actions:
            if action == "undo":
                if not self.undo or state.done or prior is None and not self.single:
                    raise ValueError("未声明这种撤回操作")
                following, prior = prior, None
            else:
                following = self.advance(state, action)
                if following is not None:
                    prior = state
            denied = following is None
            if not denied:
                state = following
            yield action, state, denied

    def fields(self, state):
        result = {"phase": "done" if state.done else "playing"}
        if self.finish == "gate":
            result.update(level=2 if state.done else 1)
            if not state.done:
                result.update(keys=state.points, unlocked=self.unlocked(state))
        else:
            result.update(score=state.points)
        if self.cost:
            result.update(power=state.power)
        if self.finish == "verdict" and state.done:
            result.update(outcome="won" if state.points >= self.target else "lost")
        return result


def _search(rules):
    """Breadth first, with unique states and no rollback loops or unbounded input sequences."""
    start = State(power=rules.initial)
    queue, seen = deque([(start, ())]), {start}
    while queue:
        state, path = queue.popleft()
        yield state, path
        if state.done or len(path) >= 12:
            continue
        for action in rules.actions:
            result = rules.advance(state, action)
            if result is None or result in seen:
                continue
            if len(seen) >= 512:
                raise ValueError("回合组合超出推演范围")
            seen.add(result)
            queue.append((result, (*path, action)))


@lru_cache(maxsize=128)
def witnesses(rules):
    """Choose a legal finish, then isolate one boundary at a time. Cache only immutable numbers/paths."""
    wins, losses, probes = [], [], {}
    for state, path in _search(rules):
        if state.done:
            if rules.finish == "verdict" and state.points < rules.target:
                losses.append((state.points, path))
            else:
                wins.append((state.points, path))
            continue
        if state.power < rules.cost and "empty" not in probes:
            denied = (*path, "core")
            if rules.rounds:
                # A rejected choice must also preserve the remaining turns.
                cursor = state
                for _ in range(state.turn, rules.rounds):
                    action = "charge" if cursor.power < rules.cost else "core"
                    cursor = rules.advance(cursor, action)
                    denied += (action,)
            probes["empty"] = denied
        if rules.full_turn and state.power == rules.capacity:
            probes.setdefault("full", path + ("charge",) * (rules.rounds - state.turn))
        if rules.finish == "gate":
            if state.points == rules.target - 1:
                probes.setdefault("locked", (*path, "enter"))
            if state.points == rules.target and state.waited == rules.delay - 1:
                probes.setdefault("early", (*path, "enter"))
        if rules.undo and state.points and (after := rules.advance(state, "core")) and not after.done:
            # Undo after real progress, then distinguish single rollback from unlimited history.
            undo = ("undo", "undo") if rules.single else ("undo",)
            probes.setdefault("undo", (*path, "core", *undo, "core"))
    if not wins or rules.finish == "verdict" and not losses or rules.undo and "undo" not in probes:
        raise ValueError("在推演范围内无法对照验证要求")
    if rules.cost and "empty" not in probes:
        raise ValueError("无法在局内制造资源不足的情形")
    if rules.finish == "total":
        main = max(wins, key=lambda row: row[0])[1]
        # A different sequence must produce its own predicted total.
        alternative = tuple("core" if i % 2 == 0 else "charge" for i in range(rules.rounds))
        if alternative != main and not any(denied for _, _, denied in rules.trace(alternative)):
            probes["alternative"] = alternative
    else:
        main = min(wins, key=lambda row: row[0])[1]
    if losses:
        probes["loss"] = max(losses, key=lambda row: row[0])[1]
    if len(main) < 2:
        raise ValueError("缺少可观测的局内进展")
    return (("main", main), *probes.items())
