"""A bounded rjc trace adapter for small, deterministic DSL coin collection levels."""
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from ..preview import ordinary_file
from ..web_artifact import web_build_files

_MOVES = {"ArrowUp": (0, 1), "ArrowDown": (0, -1), "ArrowLeft": (-1, 0), "ArrowRight": (1, 0),
          "KeyW": (0, 1), "KeyS": (0, -1), "KeyA": (-1, 0), "KeyD": (1, 0)}


def _source(store, pid, revision):
    web_build_files(store, pid, revision)
    files = store.revision_files(pid, authoring_only=True)
    if [p for p in files if p.endswith((".rj", ".rj.ts"))] != ["main.rj"]:
        return None
    path = ordinary_file(store.game_dir(pid), "main.rj")
    if path.stat().st_size > 4096:
        return None
    source = path.read_bytes()
    text = source.decode("utf-8-sig")
    if (not all(word in text for word in ('input.axis2("move")', 'entity Coin', 'entity Player', 'state score:', '2d'))
            or re.search(r"extern|random|rand|modelPlaying|on\s+start|repeat|while|every", text, re.I)):
        return None
    return source


def _script(route):
    result = []
    for step in route.steps:
        if step.hold or step.at_ms is not None or step.duration_ms < 34:
            return None
        move = (0, 0) if step.action == "wait" else _MOVES.get(step.key) if step.action == "key" else None
        if move is None:
            return None
        result.append(dict(frames=round(step.duration_ms * 60 / 1000), move=move))
    return result


def _view(frame):
    if type(frame["S"].get("score")) is not int:
        raise ValueError("missing counter")
    return dict(phase=frame["phase"], result=frame["result"], score=frame["S"]["score"])


async def predict_coins(services, pid, reference, routes):
    store = services.storage
    source = await asyncio.to_thread(_source, store, pid, reference.report["revision"])
    if source is None:
        return None
    plans = [_script(r) for r in [reference.scenario, *routes]]
    if not plans[0]:
        raise ValueError("unknown DSL input")
    # One compiler invocation. Only freshly compiled logic is run, never code from export/web.
    script, boundaries, total = [], [], 0
    for plan in plans:
        indices = []
        if plan:
            script.append(dict(restart=True, frames=1))
            total += 1
            indices.append(total - 1)
            for step in plan:
                script.append(step)
                total += step["frames"]
                indices.append(total - 1)
        boundaries.append(indices)
    if total > 2400:
        raise ValueError("trace budget exceeded")
    seed = reference.scenario.seed
    engine = services.engine_for(store.get_project(pid))
    game = store.game_dir(pid)
    with TemporaryDirectory(prefix="rj-lab-") as tmp:
        inputs, output = Path(tmp) / "inputs.json", Path(tmp) / "frames.json"
        inputs.write_text(json.dumps(dict(seed=seed, hz=60, steps=script)), encoding="utf-8")
        code, status, _ = await engine._rjc(game, ["trace", str(game / "main.rj"), "--script", str(inputs),
                                                "--out", str(output)])
        if code or not status.get("ok") or output.stat().st_size > 4 * 1024 * 1024:
            raise ValueError("trace skipped")
        result = json.loads(output.read_bytes())
    if result["runtime"] != "dsl-web" or len(result["frames"]) != total:
        raise ValueError("truncated trace")
    paths = [[_view(result["frames"][i]) for i in indices] for indices in boundaries]
    actual = [reference.report["initial"]["state"], *(r["observation"]["state"] for r in reference.report["steps"])]
    for state, browser in zip(paths[0], actual, strict=True):
        if (browser.get("runtime") != "dsl-web2d" or state["phase"] != browser["phase"]
                or state["result"] != browser["result"] or state["score"] != browser["states"]["score"]):
            raise ValueError("browser and trace disagree")
    metadata = dict(mapping="coins-v1", rules_sha=sha256(source).hexdigest(), logic_seed=seed, hz=60)
    return metadata, [[path] for path in paths[1:]], paths[0]
