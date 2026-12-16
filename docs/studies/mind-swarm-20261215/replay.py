"""Replay the real template and two isolated variants. Refuse existing output paths."""
import argparse
import asyncio
import json
import sys
from pathlib import Path

from search import BASE, FIXED, MAIN, RECOVER, play, study

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "core"))
from ruojing.playtest_assets import source_revision
from ruojing.playtesting import PlayScenario, run_scenario
from ruojing.template_catalog import catalog, write_game

SOURCE = "6c967cabfadd3cc0e39935395000dc9b0264e87ca4884d0cd6b598fe8bb615c3"
BUTTONS = {"1": "west", "2": "middle", "3": "east", "O": "open-sluice"}
EXTRA = {**FIXED, "recover": RECOVER, "empty": ("",)}


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


def extra_route(device, waves, shield):
    tap = "touch" if device == "mobile" else "click"
    steps = [dict(action=tap, label="开始", selector="#start", duration_ms=75)]
    for name, route in EXTRA.items():
        active = ""
        for pair, state in zip(route, play(waves, route, shield)):
            actions = "".join(k for k in active if k not in pair) + "".join(k for k in pair if k not in active)
            for k in actions + "O":
                control = (dict(action="touch", selector="#" + BUTTONS[k]) if tap == "touch"
                           else dict(action="key", key="Space" if k == "O" else "Digit" + k))
                steps.append(dict(**control, label=name + " " + BUTTONS[k], duration_ms=75,
                                  capture=k == "O" and state["phase"] != "playing"))
            active = pair
        steps.append(dict(action=tap, label="重开", selector="#restart", duration_ms=75,
                          expect=dict(area="restart", path="wave", value=0)))
    return PlayScenario(name="三种固定布置、晚换位、空场", device=device, seed=123, steps=steps)


def validate(route, report, spec, primary):
    assert not report.get("blocked_inputs") and not report.get("blocked_requests")
    assert not report["errors"] and len(report["steps"]) == len(route.steps)
    failed = [c for c in report["checks"] if c["passed"] is False]
    negative = primary and spec["shield"] == 2
    if negative:
        assert not report["ok"] and len(failed) == 1 and failed[0]["path"] == "shield"
        assert failed[0]["area"] == "restart" and failed[0]["value"] == 3 and failed[0]["actual"] == 2
    else:
        assert report["ok"] and not failed
    states = [s["observation"]["state"] for s in report["steps"]]
    expected = {"main": MAIN} if primary else EXTRA
    observed, openings = {}, []
    names = iter(expected)
    for step, state in zip(route.steps, states, strict=True):
        assert not state["overflow"]
        if step.key == "Space" or step.selector == "#open-sluice":
            openings.append({k: state[k] for k in ("wave", "phase", "shield", "diverted")})
        if step.selector in ("#start", "#restart"):
            assert state["phase"] == "playing" and state["shield"] == spec["shield"]
            assert state["wave"] == state["fans"] == state["diverted"] == 0
            if step.selector == "#restart":
                observed[next(names)] = openings
                openings = []
    assert observed == {n: play(spec["waves"], r, spec["shield"]) for n, r in expected.items()}
    return dict(traces=observed, restart=states[-1]["shield"], ok=report["ok"],
                checks=len(report["checks"]), failures=failed, actions=len(states)), states


async def main(args):
    data = study()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    template, files, routes = next(catalog(["tpl_00000000100d"]))
    assert template.source.revision == SOURCE
    for name, spec in data["variants"].items():
        bundle = dict(files)
        if name == "waves":
            literal = lambda w: ("const waves = " + json.dumps(w) + ";").encode()
            assert bundle["src/main.js"].count(literal(BASE)) == 1
            bundle["src/main.js"] = bundle["src/main.js"].replace(literal(BASE), literal(spec["waves"]))
        if name == "shield":
            tuning = json.loads(files["tuning.json"])
            next(t for t in tuning["parameters"] if t["id"] == "shield_limit")["value"] = spec["shield"]
            bundle["tuning.json"] = json.dumps(tuning, ensure_ascii=False, indent=2).encode()
        game = out / name / "game"
        write_game(game, bundle)
        revision = source_revision(game)
        assert (revision == SOURCE) == (name == "base")
        spec.update(revision=revision, pages={})
        desktop = {}
        for source in routes[:2]:
            device = source.device
            spec["pages"][device] = {}
            for trial, route in [("stock", source.model_copy(update={"seed": 123})),
                                 ("extra", extra_route(device, spec["waves"], spec["shield"]))]:
                folder = out / name / device / trial
                raw = await run_scenario(args.browser, game, folder, route, production=True,
                                         require_performance=False, require_audio=False, extra_pages=0)
                write(folder / "report.json", dict(raw, scenario=route.model_dump()))
                print(name, device, trial, raw["ok"], raw["errors"], flush=True)
                page, states = validate(route, raw, spec, trial == "stock")
                assert source_revision(game) == revision
                if device == "desktop":
                    desktop[trial] = states
                else:
                    assert device == "mobile" and desktop[trial] == states
                spec["pages"][device][trial] = page
    export(data, out)


def export(data, out):
    # Retain browser checks and revisions. Compact the repeated search logs.
    for goal in data["goals"].values():
        goal["example"] = goal["comparisons"][0]["shared"]["events"]
        for row in goal["comparisons"]:
            for key, val in row.items():
                if key != "priority":
                    row[key] = {k: val[k] for k in ("seen", "reviews", "checks")}
    write(out / "evidence.json", data)
    print(out / "evidence.json")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--browser", default="C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")
    asyncio.run(main(p.parse_args()))
