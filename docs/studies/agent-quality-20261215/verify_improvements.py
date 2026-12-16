"""Re-run archived games without editing them, calling models, or overwriting prior evidence."""
import argparse
import asyncio
import copy
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "mind-delivery-20261214"), str(HERE.parents[2] / "core")]
from replay import DEFAULT_BROWSER, ROOT, read, save, sha, source, source_revision
from ruojing import playtesting as play

ARCHIVE = ROOT / ".validation/rq02/mind"


async def check(out, case):
    name = {"cloud": "cloud2", "audio": "tram1", "snow": "snow1"}[case]
    game = source(ARCHIVE / name, "mind", name)
    revision = source_revision(game)
    seen = set()
    rows = []
    original = play.confirm_layered_assets

    def record_samples(path, runtime):
        if runtime.get("pending"):
            save(path.with_suffix(".points.json"), copy.deepcopy(runtime["pending"]))
        if runtime.get("paint_transforms"):
            save(path.with_suffix(".poses.json"), copy.deepcopy(runtime["paint_transforms"]))
        original(path, runtime)

    play.confirm_layered_assets = record_samples
    for path in sorted((game.parent / "runtime/playtests").glob("*/report.json")):
        old = read(path)
        if old["revision"] != revision or old.get("standalone") or not old["name"].startswith("一局与重开"):
            continue
        plan = play.PlayScenario.model_validate(old["scenario"])
        seen.add(plan.device)
        for step in range(2 if case == "audio" else 1):
            dest = out / plan.device / ("original" if not step else "suggestion")
            result = await play.run_scenario(str(DEFAULT_BROWSER), game, dest, plan, production=True,
                                             require_audio=case == "audio", require_performance=False, extra_pages=1,
                                             mind_loop="delivery", narrow_layout=plan.device == "mobile")
            save(dest / "report.json", result)
            assert source_revision(game) == revision and result["ok"], result["errors"]
            assert [s["action"] for s in result["steps"]] == [s["action"] for s in old["steps"]]
            assert all(c["passed"] for c in result["checks"])
            core = next(i for i, s in enumerate(plan.steps) if s.purpose == "core")
            photo = next(f for f in result["screenshots"] if not f.get("sequence") and f["step_index"] == core)
            row = dict(case=case, revision=revision[:12], device=plan.device, checks=len(result["checks"]),
                       frame=photo["file"], assets=photo["runtime"]["assets"], variant="original" if not step else "suggestion")
            if case == "cloud":
                row["pixels"] = photo["runtime"].get("asset_pixels", {}).get("assets/balloon.svg")
            if case == "audio":
                trial = result["audio_trial"]
                row["audio"] = trial["ok"]
                assert trial["ok"] == bool(step)
                if not step:
                    gap = trial["issue"]["rearm_gap"]
                    row["gap"] = gap
                    revised = plan.model_dump()
                    suggested = plan.steps[gap["source_step"]].model_copy(
                        update=dict(expect=None, purpose=None, capture=False, burst=False))
                    revised["audio_check"]["rearm_steps"].insert(gap["before_rearm_step"], suggested.model_dump())
                    plan = play.PlayScenario.model_validate(revised)
            print(row, flush=True)
            rows.append(row)
    assert seen == {"mobile", "desktop"}
    save(out / "summary.json", rows)


async def strategy(out, start):
    """One real, isolated browser baseline per device. Toggle only the new candidate generator."""
    from contextlib import closing
    from search_control import search_mode

    from ruojing.play_lab import LabRequest, explore, load_lab
    from ruojing.project_baselines import verify_project_scenario
    from ruojing.runtime.rollout import RunLease
    from ruojing.services import Services

    game = source(ARCHIVE / "cloud2", "mind", "cloud2")
    expected = {"12121": 4, "22112": 6, "22221": 1}[start]
    revision = source_revision(game)
    service = Services.create(out / "home", model=object())
    store = service.storage
    rows = []
    for device in ("mobile", "desktop"):
        pid = store.create_project("送信 " + device, "web", "2d")["id"]
        for path in game.rglob("*"):
            if path.is_file():
                store.write_game_bytes(pid, path.relative_to(game).as_posix(), path.read_bytes())
        assert store.game_revision(pid) == revision
        def move(code, target, **kw):
            action = dict(action="key", key=code) if device == "desktop" else dict(action="touch", selector="#" + target)
            return play.PlayStep(label=target, duration_ms=70, **action, **kw)

        steps = [move("Enter", "start", expect=dict(area="start", path="phase", value="play"))]
        for digit in start:
            steps.extend([move("Digit" + digit, "k" + digit), play.PlayStep(action="wait", label="转场", duration_ms=850)])
        steps[-1].expect = play.Expectation(area="progress", path="sent", value=expected)
        scenario = play.PlayScenario(name="五站投递", steps=steps, seed=123, device=device)
        with closing(RunLease(store.project_dir(pid) / "runtime" / "project")):
            await verify_project_scenario(service, pid, scenario, revision)
        request = LabRequest(expected_revision=revision, goal="score", budget=4)
        for enabled in (False, True):
            # The control also recognizes the sent metric. Both see the same world model.
            mode = "exchange" if enabled else "control"
            with search_mode("current" if enabled else "base"):
                result = await explore(service, pid, request)
            restored, traces = load_lab(store, pid, revision, [])
            assert restored == result and len(traces) <= request.budget
            assert all(trace.scenario.seed == scenario.seed for trace in traces)
            assert store.game_revision(pid) == revision == source_revision(game)
            assert result.metric == "sent" and result.trials[0].score == expected
            save(out / f"{device}-{mode}.json", result.model_dump())
            row = dict(mode=mode, device=device, start=start, status=result.status, scores=[r.score for r in result.trials],
                       budget=result.budget, seed=result.seed, revision=revision[:12])
            print(row, flush=True)
            rows.append(row)
            if result.status == "confirmed":
                winner = result.best_index
                assert winner in (1, 2) and row["scores"][winner] == row["scores"][-1] > expected
                assert traces[winner].states == traces[-1].states and traces[winner].keys == traces[-1].keys
    save(out / "summary.json", rows)


async def replays(out):
    """Keep fresh objective checks separate from historical model judgments."""
    from ruojing.game_production import gameplay_frames, production_results
    from ruojing.mind_endings import result_label_warning
    from ruojing.runtime.mind_review import feedback_retake
    from ruojing.turn_order import maker_trade

    summary = {}
    for name in ("cloud2", "snow1", "tram1", "pond1"):
        game = source(ARCHIVE / name, "mind", name)
        revision = source_revision(game)
        info = read(ARCHIVE / name / "generation.json")
        run = read(ARCHIVE / name / info["run_file"])
        policy = run["game_production"]
        records = [read(p) for p in (game.parent / "runtime/playtests").glob("*/report.json")]
        records = [r for r in records if r["revision"] == revision and not r.get("standalone")
                   and r["entry"] == "index.html" and not r.get("evidence_scope")]
        primary = [r for r in records if r["name"].startswith("一局与重开-")]
        assert len(primary) == 2 and {r["device"] for r in primary} == {"mobile", "desktop"}

        def gates(reports):
            return {g["id"]: g["status"] for g in production_results(game, policy, reports, revision)}

        row = summary[name] = dict(revision=revision, archive=info["status"], original=gates(records), devices={})
        current = []
        for old in sorted(primary, key=lambda r: r["device"]):
            device = old["device"]
            plan = play.PlayScenario.model_validate(old["scenario"])
            dest = out / name / device
            fields = row["devices"][device] = {}
            other = [r for r in records if r["device"] == device and r["id"] != old["id"]]
            if other:
                fields["supplements"] = [dict(marked=any(gameplay_frames(r)), warning=result_label_warning(r))
                                         for r in other]
                candidate = feedback_retake([old, *(r for r in other if any(gameplay_frames(r)))], [old["id"]])
                fields["eligible_pair"] = candidate[1] if candidate else None
            if name == "tram1":
                trial = old["audio_trial"]
                gap = play._rearm_gap(plan, old["steps"], trial["source_step"], trial["steps"])
                assert gap and not trial["ok"]
                fields["audio_gap"] = gap
                payload = plan.model_dump()
                step = plan.steps[gap["source_step"]].model_copy(
                    update=dict(expect=None, purpose=None, capture=False, burst=False))
                payload["audio_check"]["rearm_steps"].insert(gap["before_rearm_step"], step.model_dump())
                plan = play.PlayScenario.model_validate(payload)
            result = await play.run_scenario(str(DEFAULT_BROWSER), game, dest, plan, production=True,
                                             require_audio=not policy.get("silent"), require_performance=True,
                                             extra_pages=2, mind_loop="delivery", narrow_layout=device == "mobile")
            assert source_revision(game) == revision
            result["scenario"] = plan.model_dump()
            save(dest / "report.json", result)
            fields.update(ok=result["ok"], checks=len(result["checks"]),
                          passed=sum(bool(c.get("passed")) for c in result["checks"]),
                          audio=(result.get("audio_trial") or {}).get("ok"),
                          same_main=[s["action"] for s in result["steps"]] == [s["action"] for s in old["steps"]],
                          report_sha=sha(dest / "report.json"), trade=maker_trade(plan, result))
            current.append(result)
        row["fresh"] = gates(current)
        assert row["fresh"]["production_visual"] == "unverified"
        print(name, [(k, v) for k, v in row["fresh"].items() if v != "passed"],
              [(d, r["ok"], r["passed"], r["same_main"]) for d, r in row["devices"].items()], flush=True)
        save(out / "summary.json", summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("case", choices=("cloud", "audio", "snow", "strategy", "replays"))
    parser.add_argument("name")
    parser.add_argument("--start", choices=("12121", "22112", "22221"), default="12121")
    args = parser.parse_args()
    if not args.name.isascii() or not args.name.replace("-", "").isalnum():
        parser.error("choose a new simple experiment name")
    output = ROOT / ".validation/aq15" / args.name
    output.mkdir(parents=True, exist_ok=False)
    if args.case == "strategy":
        asyncio.run(strategy(output, args.start))
    elif args.case == "replays":
        asyncio.run(replays(output))
    else:
        asyncio.run(check(output, args.case))
