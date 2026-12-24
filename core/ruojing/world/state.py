"""Project real inspect paths for the graph. Collection summaries are never assertion paths."""
import json
import math
from collections import Counter
from dataclasses import dataclass, field

from pydantic import BaseModel

from ..playtesting import _state_value
from ..round_outcome import PHASE_FIELDS

Scalar = str | bool | int | float
EXTRA_FIELDS = 48
IGNORED = frozenset({"time", "events", "event_seq"})
LEVEL_FIELDS = ("level", "stage", "levelId", "level_id")
RESOURCE_FIELDS = {"score", "points", "hp", "health", "lives", "ammo", "energy", "mana", "shield",
                   "coins", "gold", "money", "moves", "turns", "steps", "wave", "combo", "kills", "hits", "misses",
                   "collected", "fish", "stars", "progress", "breaches", "leaks", "damageTaken", "fuel"}
CORE_FIELDS = {*PHASE_FIELDS, *LEVEL_FIELDS, *RESOURCE_FIELDS}


class RelativeTarget(BaseModel):
    index: int
    distance: float
    dx: float
    dy: float


class CollectionSummary(BaseModel):
    count: int
    states: dict[str, int]
    nearest: list[RelativeTarget]


@dataclass
class StateReading:
    fields: dict[str, Scalar] = field(default_factory=dict)
    collections: dict[str, CollectionSummary] = field(default_factory=dict)
    dropped_paths: list[str] = field(default_factory=list)
    error: str | None = None
    # Only unique identities from the complete array can support attribution.
    identities: dict[str, tuple] = field(default_factory=dict)
    player_slot: str | None = None

    @property
    def truncated(self):
        return bool(self.dropped_paths)


def _identities(entities):
    slots = {}
    for index, item in enumerate(entities):
        if not isinstance(item, dict):
            continue
        kind, uid = item.get("type"), item.get("id")
        if not isinstance(kind, str) or not kind.strip():
            continue
        if type(uid) not in (int, float, str) or isinstance(uid, str) and not uid.strip():
            continue
        slots[str(index)] = (kind, type(uid), uid)
    counts = Counter(slots.values())
    return {index: identity for index, identity in slots.items() if counts[identity] == 1}


def same_entity(path, before: StateReading, after: StateReading):
    """An indexed assertion path must resolve to the same unique object in both snapshots."""
    if not path.startswith("entities."):
        return True
    slot = path.split(".", 2)[1]
    return slot in before.identities and before.identities[slot] == after.identities.get(slot)


def assertion_paths(steps):
    return {path for step in steps
            if (expect := step.get("expect")) and expect.get("source", "state") == "state"
            for path in (expect.get("path", "phase"), *(expect.get("win_guard") or {}))}


def _position(item):
    if not isinstance(item, dict):
        return
    pos = item.get("pos") if isinstance(item.get("pos"), dict) else item
    x, y = pos.get("x"), pos.get("y")
    if all(type(v) in (int, float) and abs(v) < 1e308 for v in (x, y)):
        return x, y


def _summarize(items, origin, reference):
    states, nearest = Counter(), []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        for key in ("status", "state", "phase"):
            if isinstance(label := item.get(key), str) and 0 < len(label) <= 120:
                states[label] += 1
                break
        if origin and item is not reference and (point := _position(item)):
            dx, dy = point[0] - origin[0], point[1] - origin[1]
            distance = math.hypot(dx, dy)
            if math.isfinite(distance):
                nearest.append(RelativeTarget(index=index, distance=distance, dx=dx, dy=dy))
    return CollectionSummary(count=len(items), states=dict(states),
                             nearest=sorted(nearest, key=lambda item: item.distance)[:3])


def state_signature(observation, required=()):
    """Compare original JSON including hidden tails, never a clipped list of display fields."""
    state = observation.get("state")
    if observation.get("stateError") or observation.get("nonfinite") or not isinstance(state, dict):
        return None
    raw = {k: v for k, v in state.items() if k not in IGNORED}
    # Pin only the exact check. Sibling timestamps in the event log are still noise.
    missing = object()
    pinned = {path: value for path in required if path.partition(".")[0] in IGNORED
              and (value := _state_value(observation, path, missing)) is not missing}
    if raw or pinned:
        return json.dumps([raw, pinned], sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def read_state(observation, required=(), *, ignored=IGNORED, arrays=True):
    state = observation.get("state")
    if observation.get("stateError") or observation.get("nonfinite") or not isinstance(state, dict):
        if "观测状态超过" in str(observation.get("stateError")):
            return StateReading(error="状态超过采集上限", dropped_paths=["$"])
        return StateReading(error="状态读取失败或缺少只读状态")
    reading = StateReading()
    extra = {}
    entities = state.get("entities")
    players = {i: item for i, item in enumerate(entities) if isinstance(item, dict)
               and item.get("type") in ("Player", "player")} if arrays and isinstance(entities, list) else {}
    if arrays and isinstance(entities, list):
        reading.identities = _identities(entities)
        if len(players) == 1:
            index, player = next(iter(players.items()))
            if player.get("id") is None:
                reading.player_slot = str(index)
    reference = state.get("player")
    if not _position(reference) and len(players) == 1:
        reference = next(iter(players.values()))
    origin = _position(reference) or _position(state)

    # Resolve exact assertions first, even deep inside a summarized list. Keep identity
    # checks for a selected DSL entity even when its neighbours are not expanded.
    pinned = set(required)
    # The DSL exposes Player in the same array as coins and obstacles. Movement
    # checks need real paths even when this collection is summarized.
    for index in players:
        pinned.update(f"entities.{index}.{key}" for key in ("type", "id", "x", "y", "z", "pos.x", "pos.y", "pos.z"))
    for path in required:
        parts = path.split(".")
        if len(parts) >= 3 and parts[0] == "entities":
            pinned.update(f"entities.{parts[1]}.{key}" for key in ("type", "id"))
    for path in sorted(pinned):
        value = _state_value(observation, path)
        if isinstance(value, (str, int, float)) and not (isinstance(value, float) and not math.isfinite(value)):
            reading.fields[path] = value

    def visit(value, path):
        # Match the playback path limit. A depth cutoff would silently discard
        # resources such as scene.team.leader.stats.hp before we see the leaf.
        if len(path) > 120:
            reading.dropped_paths.append(path)
            return
        if isinstance(value, list):
            if not arrays:
                return
            name = path.rsplit(".", 1)[-1].casefold()
            if (name in {"enemies", "bullets", "projectiles", "mobs"} or len(value) > EXTRA_FIELDS
                    or len(value) > 4 and any(isinstance(item, dict) for item in value)):
                reading.collections[path] = _summarize(value, origin, reference)
                if path == "entities":
                    for index, player in players.items():
                        visit(player, f"entities.{index}")
                if value:
                    reading.dropped_paths.append(path + ".*")
                return
            for index, item in enumerate(value):
                visit(item, f"{path}.{index}")
        elif isinstance(value, dict):
            for key, item in value.items():
                if not isinstance(key, str) or not path and key in ignored:
                    continue
                child = f"{path}.{key}" if path else key
                if not key or "." in key:
                    reading.dropped_paths.append(child)
                    continue
                visit(item, child)
        elif path in reading.fields or value is None:
            return
        elif not isinstance(value, (str, int, float)) or (isinstance(value, float) and not math.isfinite(value)):
            reading.dropped_paths.append(path)
        elif (path.rsplit(".", 1)[-1] in CORE_FIELDS
              or path.startswith("entities.") and path.endswith((".type", ".id"))):
            reading.fields[path] = value
        elif isinstance(value, str) and len(value) > 120:
            reading.dropped_paths.append(path)
        else:
            extra[path] = value

    visit(state, "")
    # Changing object insertion order must not change which fields survive.
    paths = sorted(extra)
    for path in paths[:EXTRA_FIELDS]:
        reading.fields[path] = extra[path]
    reading.dropped_paths.extend(paths[EXTRA_FIELDS:])
    reading.dropped_paths.sort()
    return reading
