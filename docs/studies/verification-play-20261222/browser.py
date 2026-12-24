"""Check emitted candidate names against short browser traces in disposable game copies."""
import argparse
import asyncio
import hashlib
import json
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "core"))

from ruojing.playtest_assets import source_revision
from ruojing.playtesting import ReplayScenario, run_scenario


def read(path):
    return json.loads(path.read_bytes())


def scenario(case, device, names, routes):
    # Use the original route prefix. In wind, retry the ignored input once after the lock.
    loom = case == "loom"
    route = routes["routes"][case]["active" if loom else "immediate"]
    actions = route[:2 if loom else 3]
    steps = []
    for move in actions:
        key = move["key"]
        # A screenshot between send and charge can consume the animation lock.
        # Sample state at every input and take the last screenshot after the retry.
        action = dict(label=key, duration_ms=100, capture=loom or key == "begin")
        if device == "desktop":
            assert routes["keymap"][key] in names
            action.update(action="key", key=routes["keymap"][key])
        else:
            assert "#" + key in names
            action.update(action="touch", selector="#" + key)
        if "at_ms" in move:
            action.update(at_ms=move["at_ms"])
        steps.append(action)
    if not loom:
        steps.extend([dict(action="wait", label="wait", duration_ms=1000), dict(steps[-1], label="retry", capture=True)])
    return ReplayScenario.model_validate(dict(name=case, device=device, steps=steps, seed=123))


async def check(root, case, sample, browser, routes):
    folder = ROOT / ".validation" / ("f21e" if case == "wind" else "f21d") / "runs" / case / "after"
    info = read(folder / "generation.json")
    source = (folder / info["game"]).resolve()
    assert source.is_relative_to(folder) and source_revision(source) == info["final"] == sample["revision"]
    game = shutil.copytree(source, root / case / "game")
    assert source_revision(game) == info["final"]
    names = set(" ".join(sample["candidates"]).split())
    fields = ("phase", "hits", "inGolden") if case == "loom" else ("phase", "power", "score", "busy")
    assert names.issuperset(fields)
    results = {}
    for device in ("desktop", "mobile"):
        dest = root / case / device
        dest.mkdir()
        spec = scenario(case, device, names, routes)
        report = await run_scenario(browser, game, dest, spec)
        assert report["ok"] and not report["errors"] and not report["blocked_requests"] and report["screenshots"]
        assert ("key" if device == "desktop" else "touch") in report["input_actions"]
        trace = []
        for move, row in zip(spec.steps, report["steps"], strict=True):
            obs = row["observation"]
            assert not row.get("blocked_input") and not obs.get("stateError") and not obs.get("nonfinite")
            trace.append(dict(action=move.label, **{key: obs["state"][key] for key in fields}))
        assert all(row["phase"] == "playing" for row in trace)
        if case == "loom":
            assert [(row["hits"], row["inGolden"]) for row in trace] == [(0, False), (1, True)], trace
        else:
            assert [(row["power"], row["score"], row["busy"]) for row in trace] == [
                (1, 0, False), (0, 2, True), (0, 2, True), (0, 2, False), (1, 2, True)], trace
        results[device] = trace
        print(case, device, [row["action"] for row in trace])
    assert source_revision(source) == source_revision(game) == info["final"]
    return dict(revision=info["final"], traces=results)


async def main():
    frozen = read(ROOT / ".validation/f21d/frozen.json")
    routes = HERE.parent / "fresh-delivery-20261221/routes.json"
    assert hashlib.sha256(routes.read_bytes()).hexdigest() == frozen["files"]["routes.json"]
    samples = read(HERE / "evidence.json")["samples"]
    with TemporaryDirectory(dir=ROOT / ".validation") as root:
        return {case: await check(Path(root), case, sample, frozen["browser"], read(routes))
                for case, sample in samples.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Create the trace summary once")
    args = parser.parse_args()
    result = asyncio.run(main())
    path = HERE / "browser.json"
    if args.write:
        with path.open("x", encoding="utf8", newline="\n") as stream:
            json.dump(result, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
    else:
        assert result == read(path), "Browser observations changed"
