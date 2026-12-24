"""Read-only reconstruction of the reviewed Fog Rush first gate, never browser evidence."""
from dataclasses import dataclass
from hashlib import sha256
from math import ceil, trunc
from pathlib import Path

from .play_lab_search import action_key, signature
from .playtest_assets import source_revision
from .playtesting import PlayScenario, PlayStep
from .web_rules import RuleSuite, read_rules, run_rule_worker
from .world_state import state_signature
from .world_steering import displayed, fog_schedule, read_steering


# The installed project adds three bundled Three.js files to the reviewed starter.
REVISION = "23ad4fbbaa08bcefdbcb890665fb544fed9dbaa56ba696098adbeef410f2aff6"
_STARTER = "bb8eba9558234f712f8fc11736ee8342d4cf0b7a88b005d8b474834aa030f9c6"
_LEFT = "gates.0.left.value"
_RIGHT = "gates.0.right.value"
_PASSED = "gates.0.passed"
_COMMON = ("phase", "tx", "squad", "peak", "kills", "stars", "pulseTicks", "cooldownTicks", "pulseGuard")
_OBSERVE = [*_COMMON, "t", "x", "z", "boss.hp", "taken.length", "options.length", _LEFT, _RIGHT, _PASSED,
            "events.0.type", "events.0.index", "events.0.side", "events.0.before", "events.0.after"]


class GateAbstention(ValueError):
    """The prefix is outside the calibrated domain or cannot be reconciled."""


@dataclass(frozen=True)
class GateOutcome:
    side: str
    left_value: float
    squad: int


@dataclass(frozen=True)
class GateHistory:
    tick: int
    left_value: float
    right_multiplier: int
    history_sha256: str
    trace_sha256: str
    outcomes: tuple[GateOutcome, ...]

    @property
    def left_bonus(self):
        # Use the JS value accumulated tick by tick. Recombining the increments
        # algebraically can change Math.trunc at an integer boundary.
        return trunc(self.left_value)


def _schedule(plan, rule, clock):
    try:
        return list(fog_schedule(plan, rule, clock))
    except ValueError as error:
        raise GateAbstention(str(error)) from error


def _check_public(view, raw, rule):
    """Compare every rule-backed field. Rendering fields stay in the full browser signatures."""
    expected = {k: raw[k] for k in _COMMON}
    title = raw["phase"] == "title"
    expected.update(screen="title" if title else "play", trial=False, trialEnded=False, paused=False,
                    picks=0, taken=[], options=[], gatesPassed=[], boss=raw["boss.hp"],
                    x=displayed(raw["x"], rule.precision), z=displayed(raw["z"], 10))
    for axis in ("x", "z"):
        if expected[axis].is_integer():
            expected[axis] = int(expected[axis])
    if (raw[_PASSED] is not None or raw["taken.length"] or raw["options.length"]
            or not isinstance(view, dict) or view.keys() != expected.keys() | {"particles", "quality", "sound", "music"}
            or type(view["particles"]) is not int or type(view["quality"]) is not int
            or type(view["sound"]) is not bool or type(view["music"]) is not bool
            or signature({k: view[k] for k in expected}) != signature(expected)):
        raise GateAbstention(f"unmapped or inconsistent public state at tick {raw['t']}")


def _prefix_jobs(plan, schedule, rule):
    # Each worker route starts from createState. Include the title and every
    # prior sample, so a mismatched intermediate state cannot be hidden by a later match.
    actions, counts = [], []
    tick, target = 0, 0
    limit = ceil(rule.first_gate * rule.hz / rule.forward_speed)
    jobs = [dict(name="title", actions=[], expect=dict(t=0, phase="title"))]
    for i, (step, (_, n)) in enumerate(zip(plan.steps, schedule, strict=True)):
        tick += n
        if n <= 0 or tick >= limit:
            raise GateAbstention("history must end before the first gate")
        command = None
        if i == 0:
            command = dict(type="start")
        elif step.action == "key" and step.key in rule.targets:
            new_target = rule.targets[step.key]
            if new_target != target:
                target = new_target
                command = dict(type="steer", x=target)
        elif step.action == "key" and step.key == "Space":
            command = dict(type="pulse")
        elif step.action != "wait":
            raise GateAbstention("unmapped history input")
        if command:
            actions.append(command)
            counts.append(1)
        actions.append("tick")
        counts.append(n)
        jobs.append(dict(name=f"step-{i}", actions=actions.copy(), repetitions=counts.copy(),
                         expect=dict(t=tick, phase="run", tx=target)))
    return jobs


async def _replay(source, seed, jobs):
    rows = []
    for i in range(0, len(jobs), 12):
        suite = RuleSuite(seed=seed, routes=jobs[i:i + 12])
        batch = await run_rule_worker(dict(source=source, config=None, suite=suite.model_dump(), observe=_OBSERVE))
        for job, row in zip(suite.routes, batch["routes"], strict=True):
            if (job.name != row["name"] or not row["passed"] or not row["repeatable"]
                    or row["trace_sha256"] != row["repeat_sha256"]
                    or any(k not in row.get("observed", {}) for k in _OBSERVE if not k.startswith("events."))):
                raise GateAbstention(f"unverified rule history at {job.name}")
            rows.append(row)
    return rows


async def reconstruct_gate(game: Path, prefix: PlayScenario, *, revision: str, clock: str,
                           virtual_ms: list[int], states: list[dict],
                           candidates: tuple[PlayStep, ...] = ()) -> GateHistory:
    """Replay only a checked prefix. Optional one-input forecasts receive no future observations.

    The caller verifies the original receipts and strict independent replays.
    No results are cached by public state or written back to the graph.
    """
    version = source_revision(game)
    if revision != REVISION or version not in (_STARTER, REVISION):
        raise GateAbstention("unreviewed game revision")
    if (prefix.width, prefix.height) != (640, 400) or len(candidates) > 2:
        raise GateAbstention("unmapped viewport or candidate count")
    rule = read_steering(game)
    source, config = read_rules(game)
    if config is not None:
        raise GateAbstention("unreviewed rule configuration")
    schedule = _schedule(prefix, rule, clock)
    if (len(states) != len(prefix.steps) + 1 or signature(virtual_ms) != signature([t for t, _ in schedule])):
        raise GateAbstention("incomplete or mistimed prefix")
    jobs = _prefix_jobs(prefix, schedule, rule)
    rows = await _replay(source, prefix.seed, jobs)
    for view, row in zip(states, rows, strict=True):
        _check_public(view, row["observed"], rule)
    current = rows[-1]["observed"]
    identity = signature([revision, clock, prefix.seed, prefix.device, prefix.width, prefix.height,
                          [action_key(s) for s in prefix.steps], virtual_ms,
                          [state_signature(dict(state=s)) for s in states]])

    # Re-run from the same initial state. Carry all hidden variables, including
    # pulse cooldown and approaching enemies, through to the actual gate event.
    futures, sides = [], []
    for i, step in enumerate(candidates):
        plan = prefix.model_copy(update=dict(steps=[*prefix.steps, step]))
        ticks = _schedule(plan, rule, clock)[-1][1]
        crossing = rule.gate_crossing(states[-1], step, ticks)
        if not crossing or crossing["ticks"] != ticks or not crossing["crossing"]["side"]:
            raise GateAbstention("unresolved or unsampled gate crossing")
        sides.append(crossing["crossing"]["side"])
        actions, counts = jobs[-1]["actions"].copy(), jobs[-1]["repetitions"].copy()
        if step.action == "key" and rule.targets[step.key] != current["tx"]:
            actions.append(dict(type="steer", x=rule.targets[step.key]))
            counts.append(1)
        futures.append(dict(name=f"candidate-{i}", actions=[*actions, "tick"], repetitions=[*counts, ticks],
                            expect=dict(phase="run", t=current["t"] + ticks)))
    outcomes = []
    for side, row in zip(sides, await _replay(source, prefix.seed, futures), strict=True):
        raw = row["observed"]
        event = [raw.get("events.0." + k) for k in ("type", "index", "side", "before", "after")]
        if (raw[_PASSED] != side or event != ["gate", 0, side, current["squad"], raw["squad"]]):
            raise GateAbstention("unverified first gate event")
        outcomes.append(GateOutcome(side, raw[_LEFT], raw["squad"]))
    if source_revision(game) != version:
        raise GateAbstention("source changed during replay")
    return GateHistory(current["t"], current[_LEFT], current[_RIGHT], sha256(identity.encode()).hexdigest(),
                       rows[-1]["trace_sha256"], tuple(outcomes))
