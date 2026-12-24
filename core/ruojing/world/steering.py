"""Read-only, source-bound steering diagnostic for the reviewed Fog Rush entry.

The bound applies to the next uninterrupted run interval only. It never supplies
a successor state, an assertion or a route to the search.
"""
from dataclasses import dataclass
from fractions import Fraction
from hashlib import sha256
from math import ceil, floor
import re

from ..playtesting import LAB_CLOCK, POST_STEP_MS
from ..web_rules import read_rule_file


# These are the two reviewed modules, including the input and frame handlers.
# Matching a fragment in an unrelated program is insufficient to use this model.
_MODULES = {
    "src/main.js": "b30c0f9b99be1f18eb1bba9bba5c59330abcab50375567c1605098634e6b3009",
    "src/rules.js": "ddf119b2165257fe4374fdba71cafb30c506256a5fa4b4c574f86087daea8978",
}


def displayed(value, scale):
    # JS Math.round differs from Python round at half-unit boundaries.
    return floor(value * scale + .5) / scale


def fog_schedule(plan, rule, clock):
    """Integrate the reviewed 60 Hz page frames without consulting later observations."""
    if (not plan.steps or plan.steps[0].action != "click" or plan.steps[0].selector != "#start"
            or plan.steps[0].button != "left" or plan.steps[0].selector_index is not None
            or plan.seed != 17 or plan.device != "desktop" or clock != LAB_CLOCK or clock != "timeline-60hz"
            or plan.entry != "index.html" or plan.standalone or plan.visual_setup or plan.record or plan.audio_check
            or any(s.hold or s.at_ms is not None or s.allow_blocked or s.burst or s.expect for s in plan.steps)):
        raise ValueError("unmapped scenario or clock")
    # begin() resets the accumulator at 100 ms. Key changes keep the remainder.
    now, last, remainder = 100, 6, 0.0
    for step in plan.steps:
        now += step.duration_ms + POST_STEP_MS
        count = 0
        while last < now * 60 // 1000:
            last += 1
            remainder += (last * 1000 / 60 - (last - 1) * 1000 / 60) / 1000
            while remainder >= 1 / rule.hz:
                count += 1
                remainder -= 1 / rule.hz
        yield now, count


@dataclass(frozen=True)
class FogSteering:
    hz: int
    speed: float
    forward_speed: float
    first_gate: float
    precision: int
    targets: dict[str, float]
    sources: dict

    def _motion(self, before, action, ticks):
        if (before.get("phase") != "run" or before.get("screen") != "play"
                or before.get("paused") is not False or before.get("trial") is not False
                or before.get("gatesPassed") != [] or type(before.get("picks")) is not int or before["picks"] != 0
                or type(ticks) is not int or ticks <= 0
                or action.at_ms is not None or action.hold or action.allow_blocked):
            return None
        x, z, tx = (before.get(k) for k in ("x", "z", "tx"))
        if (not all(type(v) in (int, float) and -1 <= v <= 1 for v in (x, tx))
                or type(z) not in (float, int) or not 0 <= z < self.first_gate
                or ticks > ceil(self.hz * self.first_gate / self.forward_speed)):
            return None
        if action.action == "wait":
            target = tx
        elif action.action == "key" and action.key in self.targets:
            target = self.targets[action.key]
        else:
            return None
        # Both coordinates are displayed on a known grid. The key target is
        # exact, but the current position may be off by half a display unit.
        if (any((Fraction(str(v)) * self.precision).denominator != 1 for v in (x, tx))
                or (Fraction(str(z)) * 10).denominator != 1):
            return None
        return Fraction(str(x)), Fraction(str(z)), Fraction(str(target))

    def _bound(self, x, target, ticks):
        delta = target - x
        error = Fraction(1, 2 * self.precision)
        capacity = Fraction(str(self.speed)) * ticks / self.hz
        # Leave a second half-unit on the miss side: even a near miss could
        # be displayed as a hit. Do not report that as a confirmed prediction.
        reach = None
        if capacity >= abs(delta) + error:
            reach = True
        elif capacity < abs(delta) - 2 * error:
            reach = False
        # The clamped movement is monotone in x. Check both ends of the
        # displayed interval, including when the path crosses the centre line.
        def advance(origin):
            return origin + max(-capacity, min(capacity, target - origin))

        left, right = advance(x - error), advance(x + error)
        side = "left" if right < 0 else "right" if left >= 0 else None
        return dict(target=float(target), delta=float(delta), ticks=ticks, capacity=float(capacity),
                    rounding=float(error), reach=reach, side=side)

    def estimate(self, before, action, ticks):
        """Estimate travel strictly before the first gate, as in the steering trial."""
        motion = self._motion(before, action, ticks)
        if not motion:
            return None
        x, z, target = motion
        if z + Fraction(1, 20) + ticks * Fraction(str(self.forward_speed)) / self.hz >= self.first_gate:
            return None
        return self._bound(x, target, ticks)

    def gate_crossing(self, before, action, ticks):
        """Bound the first crossing within one input. No gate value is inferred from position."""
        motion = self._motion(before, action, ticks)
        if not motion:
            return None
        x, z, target = motion
        stride = Fraction(str(self.forward_speed)) / self.hz
        remaining = Fraction(str(self.first_gate)) - z
        earliest = ceil((remaining - Fraction(1, 20)) / stride)
        latest = ceil((remaining + Fraction(1, 20)) / stride)
        if earliest != latest or not 1 <= latest <= ticks:
            return None
        return dict(ticks=latest, prior=self._bound(x, target, latest - 1),
                    crossing=self._bound(x, target, latest))


def read_steering(game):
    """Bind constants and source positions to this template. Reject changed rules."""
    modules = {}
    for name, expected in _MODULES.items():
        text = read_rule_file(game, name, 262144)
        if sha256(text.encode("utf-8")).hexdigest() != expected:
            raise ValueError(f"unreviewed steering source: {name}")
        modules[name] = text
    sites = {}

    def site(key, path, pattern):
        match, = re.finditer(pattern, modules[path], re.MULTILINE)
        sites[key] = dict(path=path, line=modules[path].count("\n", 0, match.start()) + 1,
                          expression=match.group(0).strip())
        return match.group(1) if match.groups() else None

    rules, main = "src/rules.js", "src/main.js"
    hz = int(site("tick", rules, r"^export const TICK = 1 / (\d+)"))
    speed = float(site("speed", rules, r"^  steerSpeed: ([\d.]+),"))
    forward = float(site("forward", rules, r"^  speed: ([\d.]+),"))
    gate = float(site("first_gate", rules, r"^  gates: \[\s+\{ z: ([\d.]+),"))
    site("limit", rules, r"^  const steer = rules\.steerSpeed \* TICK")
    site("move", rules, r"^  n\.x = clamp\(n\.x \+ clamp\(n\.tx - n\.x, -steer, steer\), -1, 1\)")
    site("gate_side", rules, r"^const sideOf = x => x < 0 \? 'left' : 'right'")
    site("gate_step", rules, r"^  for \(const gate of n\.gates\) if \(!gate.passed && gate.z <= n.z\) applyGate\(n, gate\)")
    site("gate_value", rules, r"^  return door.op === 'add' \? Math.trunc\(door.value\) : door.value")
    site("gate_charge", rules, r"^    door.value = Math.min\(door.cap, door.value \+ pool / door.hardness\)")
    site("input", main, r"^  if \(tx !== state.tx\) state = step\(state, .+")
    site("loop", main, r"^    while \(acc >= TICK\) \{")
    precision = int(site("display", main, r"x: Math\.round\(state\.x \* (\d+)\) / \1"))
    targets = {}
    for key in ("ArrowLeft", "ArrowRight"):
        keydown = rf"^    if \(\['{key}', '[^']+'\]\.includes\(key\)\) \{{ steer\(([-.\d]+)\)"
        targets[key] = float(site(key, main, keydown))
    return FogSteering(hz, speed, forward, gate, precision, targets, sites)
