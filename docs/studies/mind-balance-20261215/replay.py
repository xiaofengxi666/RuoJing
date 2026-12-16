"""Reproduce a fixed-layout win and test one change, without editing the template."""
import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "core"))

from ruojing.mind_balance import challenges, experiment, proposed_change, result, trial_key, trial_page
from ruojing.playtest_assets import source_revision
from ruojing.playtesting import PlayScenario, run_scenario
from ruojing.template_catalog import catalog, write_game
from ruojing.tools.playtest import describe_screenshots


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


def reference_route(route, *, pinned):
    # The stock restart pins the numeric capacity. Keep it in the negative control.
    # The independent design target checks a fresh wave and a playable new round.
    steps = [s.model_copy(deep=True) for s in route.steps]
    for step in steps:
        if step.expect and step.expect.area in {"start", "ending", "restart"} and step.action != "inspect":
            step.expect.check_id = step.expect.area
            step.capture = True
            if not pinned and step.expect.area == "restart":
                step.expect.path, step.expect.value = "wave", 0.0
    return PlayScenario(name="固定初值" if pinned else "三波和重开", device=route.device, seed=123, steps=steps)


async def run(out, browser, lake_archive):
    out.mkdir(exist_ok=False, parents=True)
    game = out / "game"
    _, files, routes = next(catalog(["tpl_00000000100d"]))
    write_game(game, files)
    revision = source_revision(game)
    change = proposed_change(files["tuning.json"], None)
    records = []

    async def play(route, option=None):
        identity = f"page-{len(records)+1:02d}"
        folder = out / identity
        opts = {}
        with trial_page(game, revision, route, trial_key(revision, route, option), opts) as (stage, meta, trace):
            raw = await run_scenario(browser, stage, folder, route, production=True, require_performance=False,
                                     require_audio=False, extra_pages=0, **opts)
        assert source_revision(game) == revision
        assert trace.verified_load("tuning.json"), (identity, raw.get("errors"), trace.issues)
        assert raw.get("browser_runs", 1) == 1
        raw.update(id=identity, scenario=route.model_dump(), mind_balance=dict(meta, loaded=True))
        describe_screenshots(folder, identity, raw["screenshots"])
        write(folder / "report.json", raw)
        row = dict(id=identity, device=route.device, name=route.name, ok=raw["ok"], seed=route.seed,
                   value=option["value"] if option else change["before"] if change else None,
                   tuning_sha=meta["tuning_sha"], early=raw.get("early_ending"),
                   actions=[s.key if s.action == "key" else s.selector or s.action for s in route.steps[:len(raw["steps"])]],
                   states=[s["observation"]["state"] for s in raw["steps"] if "observation" in s],
                   failed=[c for c in raw["checks"] if not c["passed"]], errors=raw["errors"])
        records.append(row)
        print(identity, route.name, row["value"], raw["ok"], row["states"][-1:] or raw["errors"], flush=True)
        return raw

    route = reference_route(routes[0], pinned=False)
    reference = await play(route)
    study = await experiment(route, reference, None, change, play, lambda: 12-len(records))
    print(study, flush=True)
    assert study and study["status"] == "suggested"
    for index in (2, 4):
        progress = [s for s in records[index]["states"] if s["phase"] == "won"]
        assert [s["diverted"] for s in progress] == [14, 15, 15]
    pinned = reference_route(routes[0], pinned=True)
    strict = await experiment(pinned, await play(pinned), None, change, play, lambda: 12-len(records))
    assert strict["status"] == "shortcut" and strict["reason"] == "recovery_or_solution_changed"
    assert strict["candidate_control"]["failed_check"]["path"] == "shield"
    assert any(c["path"] == "shield" and c["value"] == 3 and c["actual"] == 2 for c in records[-1]["failed"])
    # The actual touch selectors come from the bundled route. Copy the generated
    # desktop actions by binding them to the same switches on the mobile device.
    bindings = {a.key:b.selector for a,b in zip(routes[0].steps, routes[1].steps) if a.action == "key"}
    def touch(s):
        if s.action == "inspect":
            return s
        selector = bindings[s.key] if s.action == "key" else s.selector
        return s.model_copy(update=dict(action="touch", selector=selector, key="Enter"))
    candidate = next(challenges(route, reference))
    for source in (candidate.route, candidate.recovery):
        mobile = PlayScenario(name=source.name, device="mobile", seed=123, steps=[touch(s) for s in source.steps])
        for option in (None, change):
            report = await play(mobile, option)
            assert report["ok"] and not report.get("blocked_inputs") and not report.get("blocked_requests")
            assert result(report, mobile, None, guarded=source is candidate.recovery)
            assert records[-1]["states"] == next(r["states"] for r in records if r["device"] == "desktop"
                                                and r["name"] == mobile.name and r["value"] == records[-1]["value"])
    evidence = dict(revision=revision, design=study, pinned=strict, pages=records)
    if lake_archive:
        archive = (lake_archive / "frozen-lake-1-candidate").resolve()
        generation = json.loads((archive / "generation.json").read_text(encoding="utf-8"))
        game = (archive / generation["game"]).resolve()
        assert game.is_relative_to(archive)
        revision = source_revision(game)
        assert revision == generation["final_revision"] == "f6aa3c7e912323a86730ade6ef5bfb8d69470327adb0594e8a43f02e5079e68a"
        change = proposed_change((game / "tuning.json").read_bytes(), None)
        assert change is None
        # Only supply the four-move walkthrough. The probe generates its own alternative.
        steps = [dict(action="click", selector="#start", label="开始", capture=True,
                      expect=dict(area="start", value="playing"))]
        steps.extend(dict(action="key", key="Arrow" + direction, label=direction)
                     for direction in ("Right", "Down", "Right", "Up"))
        steps[-1].update(capture=True, expect=dict(area="ending", value="won"))
        steps.append(dict(action="click", selector="#restart", label="重开", capture=True,
                          expect=dict(area="restart", value="playing")))
        lake = PlayScenario(name="冰湖绕行", seed=123, steps=steps)
        reference = await play(lake)
        assert "立刻滑行则需绕湖四步" in reference["initial"]["text"]
        probe = await experiment(lake, reference, None, None, play, lambda: 2)
        assert probe["status"] == "shortcut" and probe["attempts"][0]["keys"] == ["ArrowRight"] * 2
        assert records[-1]["early"]["index"] == 2
        evidence["lake"] = dict(revision=revision, study=probe, run=generation["run_id"])
    write(out / "evidence.json", evidence)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--lake-archive", type=Path)
    parser.add_argument("--browser", default="C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")
    args = parser.parse_args()
    asyncio.run(run(args.output.resolve(), args.browser, args.lake_archive))
