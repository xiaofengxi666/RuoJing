"""Small explicit adapters for offline Play Lab ordering. Nothing here produces browser evidence."""
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import re

from ..play_lab_search import LOSSES, WINS, phase, signature
from ..preview import ordinary_file
from ..web_artifact import DSL_ENTRY
from ..web_rules import run_rule_worker

_STARTERS = Path(__file__).resolve().parents[1] / "game_starters"
_GAMES = {"courier": ("d311", 30), "harbor": ("ad01", 10)}
_DIRECTIONS = dict(ArrowRight="right", ArrowDown="down", ArrowLeft="left", ArrowUp="up",
                   KeyD="right", KeyS="down", KeyA="left", KeyW="up", Space="boost")
_FIELDS = {
    "courier": ("phase", "node", "moving", "track", "charge", "goal", "timeLimit", "activeStops", "delivered",
                "lastDelivery", "boosts", "cleanShortcuts", "skids", "stars"),
    "harbor": ("phase", "stage", "life", "kills", "escapes", "count", "dp", "selected", "aim", "speed",
               "spawned", "stars"),
}


def _read(game, name):
    with ordinary_file(game, name).open("rb") as stream:
        data = stream.read(262145)
    if len(data) > 262144:
        raise ValueError("file too large")
    return data


def _rules(game, seed, initial):
    if not (game / "src/rules.js").is_file():
        return None
    source = _read(game, "src/rules.js")
    for kind, (suffix, hz) in _GAMES.items():
        template = _STARTERS / ("tpl_00000000" + suffix) / "game"
        if source != _read(template, "src/rules.js"):
            continue
        # Only the bundled, reviewed entry and input handlers have an explicit mapping.
        entry_files = ["index.html", *(p.relative_to(template).as_posix() for p in (template / "src").glob("*.js"))]
        if any(_read(game, name) != _read(template, name) for name in entry_files):
            raise ValueError("input mapping changed")
        if kind == "courier":
            raw = _read(game, "src/rules.json")
            config = json.loads(raw)
            if (set(config) != {"seed", "delivery_goal", "time_limit"}
                    or not all(type(v) is int for v in config.values())
                    or not 0 <= config["seed"] < 2**32 or not 1 <= config["delivery_goal"] <= 5
                    or not 1 <= config["time_limit"] <= 3600):
                raise ValueError("unknown courier settings")
            seed = config["seed"]  # The live entry calls startRound(rules), not createState(window.__ruojingSeed).
        else:
            raw = _read(game, "tuning.json")
            parameters = json.loads(raw)["parameters"]
            config = {p["id"]: p["value"] for p in parameters}
            if (len(parameters) != 4 or set(config) != {"supply", "durability", "power", "pressure"}
                    or not all(type(v) is int and abs(v) <= 1000 for v in config.values())
                    or initial.get("portrait") is not False or initial.get("stage") != 0):
                raise ValueError("unknown harbor settings")
            config["stage"] = initial["stage"]
        metadata = dict(mapping=kind + "-v1", rules_sha=sha256(source).hexdigest(), config_sha=sha256(raw).hexdigest(),
                        logic_seed=seed, hz=hz)
        return dict(game=kind, source=source.decode("utf-8-sig"), seed=seed, config=config), metadata


def _command(kind, step):
    if (step.at_ms is not None or step.hold or step.end_x is not None or step.button != "left"
            or step.selector_index is not None):
        return None
    if step.action == "wait":
        return "wait"
    if step.action == "key":
        if kind == "courier":
            return _DIRECTIONS.get(step.key)
        keys = ("ArrowRight", "ArrowDown", "ArrowLeft", "ArrowUp")
        return dict(type="dir", dir=keys.index(step.key)) if step.key in keys else None
    if step.action != "click":
        return None
    selector = step.selector
    if selector == "#start" or kind == "courier" and selector == "#restart":
        return selector[1:]
    if kind == "harbor":
        if selector == "#speed":
            return "speed"
        if m := re.fullmatch(r"#unit-([0-5])", selector):
            return dict(type="unit", id=int(m[1]))
        if m := re.fullmatch(r"#cell-(\d{1,2})-(\d{1,2})", selector):
            return dict(type="cell", x=int(m[1]), y=int(m[2]))
        if m := re.fullmatch(r"#dir-([0-3])", selector):
            return dict(type="dir", dir=int(m[1]))


def _commands(kind, route, jitter=0):
    # Use a continuous clock so rounding each short press does not create extra ticks.
    hz = _GAMES[kind][1]
    elapsed, done, commands = 0, 0, []
    for step in route.steps:
        op = _command(kind, step)
        if op is None:
            return None
        elapsed += max(0, step.duration_ms + jitter)
        ticks = elapsed * hz // 1000
        commands.append((op, ticks - done))
        done = ticks
    return commands


def _values(state, keys):
    return signature([state[key] for key in keys])


async def _web(game, reference, routes):
    observed = [reference.report["initial"]["state"], *(r["observation"]["state"] for r in reference.report["steps"])]
    rules = await asyncio.to_thread(_rules, game, reference.scenario.seed, observed[0])
    if rules is None:
        return None
    payload, metadata = rules
    kind = payload["game"]
    base = _commands(kind, reference.scenario)
    if not base:
        raise ValueError("no input mapping")
    plans = [_commands(kind, route, jitter) for route in routes for jitter in (-17, 0, 17)]
    result = await run_rule_worker(dict(payload, routes=[base, *plans]), mode="lab")
    check, *paths = result["paths"]
    if (not check or len(check) != len(observed) or len(paths) != len(plans)
            or any(_values(state, _FIELDS[kind]) != _values(actual, _FIELDS[kind])
                   for state, actual in zip(check, observed))):
        raise ValueError("browser disagrees with rules")
    return metadata, [paths[i:i + 3] for i in range(0, len(paths), 3)], check


def _evaluate(metadata, batches, goal, metric, reference):
    kind = metadata["mapping"].split("-")[0]
    progress = {"harbor": "kills", "courier": "delivered", "coins": "score"}[kind]
    keys = _FIELDS.get(kind, ("phase", "result", "score"))
    if goal == "explore":
        known = {_values(state, keys) for state in reference}
    samples, conflicts, values = 0, 0, {}
    for i, batch in enumerate(batches):
        if not batch or not all(batch):
            continue
        outcomes = set()
        for path in batch:
            final = path[-1]
            result = phase(final)
            if goal == "explore":
                outcomes.add(len({_values(state, keys) for state in path} - known))
            elif goal == "score":
                if type(final.get(metric)) not in (int, float):
                    raise ValueError("missing score")
                outcomes.add((result not in LOSSES, final[metric]))
            else:
                outcomes.add((result in WINS, result not in LOSSES, final[progress]))
        samples += len(batch)
        if len(outcomes) == 1:
            values[i] = outcomes.pop()
        else:
            conflicts += 1
    summary = dict(samples=samples, conflicts=conflicts, **metadata)
    if 0 not in values or len(set(values.values())) < 2:
        return dict(strategy="fallback", reason="原候选未映射、预测分歧或差异不足，沿用原顺序。", **summary)
    best = max(values, key=values.get)
    engine = "dsl" if kind == "coins" else "quickjs"
    reason = {"explore": "比较可到达的不同局面数", "score": f"比较预测的 {metric}",
              "win": f"优先预测获胜，其次比较 {progress}"}[goal]
    return dict(strategy=engine, reason=f"参考路线的关键字段与实测一致。{reason}，仍须浏览器复测。",
                index=best, **summary)


async def predict(services, pid, reference, routes, goal, metric):
    store = services.storage
    if reference.scenario.device != "desktop":
        return None
    if reference.scenario.entry == DSL_ENTRY:
        from .dsl_prediction import predict_coins
        result = await predict_coins(services, pid, reference, routes)
    else:
        result = await _web(store.game_dir(pid), reference, routes)
    if result is None:
        return None
    metadata, batches, checked = result
    return _evaluate(metadata, batches, goal, metric, checked)
