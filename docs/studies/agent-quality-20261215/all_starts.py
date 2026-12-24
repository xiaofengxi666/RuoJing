"""Head-to-head real browser search from every suboptimal legal route. No model or game edits."""
import argparse
import asyncio
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
from search_control import search_mode
from search_games import LIGHTHOUSES, board
from choices import read, save, sha, source_revision
from ruojing.play_lab import LabRequest, LabRun, _checked_trace, explore, load_lab, summarize
from ruojing import play_lab_search
from ruojing.project_baselines import verify_project_scenario
from ruojing.runtime.rollout import RunLease
from ruojing.services import Services
from ruojing.world.model import world_snapshot

DEVICES = ("desktop", "mobile")
ARMS = ("control", "search")


def versions():
    return {name: sha(Path(play_lab_search.__file__).parent / name) for name in (
        "play_lab.py", "play_lab_search.py", "turn_order.py", "world/model.py", "world/evidence.py")}


def encoded(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def inspect(game, folder, pid, run, device, start):
    traces = []
    for receipt in run.reports:
        report = folder / "home/projects" / pid / "runtime/playtests" / receipt.id / "report.json"
        assert sha(report) == receipt.report_sha
        data = read(report)
        assert data["device"] == device and data["scenario"]["seed"] == 123 and not data["blocked_requests"]
        for frame in data["screenshots"]:
            assert sha(report.parent / frame["file"]) == frame["sha256"]
        traces.append(_checked_trace(data, pid, game.revision, traces[0] if traces else None))
    result = summarize(run, traces)
    assert result.goal == "score" and result.metric == game.metric and result.budget == 4
    assert len(result.trials) <= 4 and result.seed == 123
    runs = []
    for trace, trial, receipt in zip(traces, result.trials, run.reports, strict=True):
        steps = trace.scenario.steps
        assert steps[0].action in {"touch", "key"}
        row = dict(input=game.planned(steps), score=trial.score, phase=trial.phase, report_sha=receipt.report_sha)
        if trial.problem:
            assert trial.score is None
            row["problem"] = ("unfinished" if "尚未确认结算" in trial.problem else
                              "unavailable" if "目标不可交互" in trial.problem else "other")
        else:
            observation = trace.report["steps"][-1]["observation"]
            row["played"] = game.outcome(observation, trial)
        runs.append(row)
    assert runs[0]["played"] == runs[0]["input"] == start
    best = result.best_index
    confirmed = result.status == "confirmed"
    if confirmed:
        assert best in (1, 2) and best < len(traces)-1 and runs[best]["score"] > game.scores[start]
        assert traces[best].keys == traces[-1].keys and traces[best].states == traces[-1].states
        assert traces[best].report["id"] != traces[-1].report["id"]
    high = runs[best]["score"] if confirmed else game.scores[start]
    return result, dict(status=result.status, best=high, improved=confirmed, optimum=high == max(game.scores.values()),
                        pages=len(traces), trials=runs), traces[0].states


async def experiment(game, folder, start, device, arms):
    service = Services.create(folder / "home", model=object())
    store = service.storage
    pid = store.create_project(game.name + " " + device, "web", "2d")["id"]
    for src in game.path.rglob("*"):
        if src.is_file():
            store.write_game_bytes(pid, src.relative_to(game.path).as_posix(), src.read_bytes())
    assert store.game_revision(pid) == game.revision
    with closing(RunLease(store.project_dir(pid) / "runtime" / "project")):
        await verify_project_scenario(service, pid, game.seed(device, start), game.revision)
    request = LabRequest(expected_revision=game.revision, goal="score", budget=4)
    observed, states = None, None
    for arm in arms:
        model, _ = world_snapshot(store, pid)
        snapshot = encoded(model.model_dump(mode="json"))
        assert observed is None or snapshot == observed
        observed = snapshot
        # Both groups use the same score, end check, model, budget and starting route.
        with search_mode("base" if arm == "control" else "current"):
            result = await explore(service, pid, request)
        warnings = []
        restored, _ = load_lab(store, pid, game.revision, warnings)
        assert restored == result and not warnings
        run = LabRun.model_validate_json((store.project_dir(pid) / "runtime/last-play-lab.json").read_bytes())
        assert run.request == request
        checked, summary, reference = inspect(game, folder, pid, run, device, start)
        assert checked == result and (states is None or states == reference)
        states = reference
        assert store.game_revision(pid) == game.revision == source_revision(game.path)
        save(folder / (arm + ".json"), dict(pid=pid, run=run.model_dump(), summary=summary))
        print(device, start, arm, summary["status"], [t["score"] for t in summary["trials"]], flush=True)


async def sweep(game, base, candidates):
    manifest = dict(source=versions(), revision=game.revision, seed=123, budget=4)
    if not base.exists():
        base.mkdir(parents=True)
        save(base / "manifest.json", manifest)
    assert read(base / "manifest.json") == manifest
    for start in candidates:
        for i, device in enumerate(DEVICES):
            name = start + "-" + device
            case = base / name
            if (case / "complete.json").exists():
                continue
            attempt = len(list(case.glob("run-*"))) + 1
            folder = case / f"run-{attempt}"
            folder.mkdir(exist_ok=False, parents=True)
            # Counterbalance arm order, independent of the observed result.
            arms = ARMS if (game.starts.index(start) + i) % 2 == 0 else ARMS[::-1]
            await experiment(game, folder, start, device, arms)
            save(case / "complete.json", dict(attempt=attempt, order=arms))
    assert manifest["source"] == versions()


def aggregate(game, base):
    manifest = read(base / "manifest.json")
    assert manifest["revision"] == game.revision and manifest["source"] == versions()
    rows, totals = {}, {}
    for device in DEVICES:
        totals[device] = {}
        for start in game.starts:
            case = base / (start + "-" + device)
            info = read(case / "complete.json")
            folder = case / ("run-" + str(info["attempt"]))
            row = rows.setdefault(start, {})[device] = dict(order=info["order"], attempts=info["attempt"])
            first = None
            for arm in ARMS:
                data = read(folder / (arm + ".json"))
                _, result, states = inspect(game, folder, data["pid"], LabRun.model_validate(data["run"]), device, start)
                assert data["summary"] == result and (first is None or first == states)
                first = states
                row[arm] = result
        for arm in ARMS:
            stats = [rows[s][device][arm] for s in game.starts]
            issues = Counter(t["problem"] for r in stats for t in r["trials"] if t.get("problem"))
            totals[device][arm] = dict(starts=len(stats), **{k: sum(r[k] for r in stats)
                for k in ("improved", "optimum", "pages", "best")}, issues=issues)
        diffs = [rows[s][device]["search"]["best"] - rows[s][device]["control"]["best"] for s in game.starts]
        totals[device]["pair"] = dict(better=sum(d > 0 for d in diffs), tied=diffs.count(0), worse=sum(d < 0 for d in diffs))
    return dict(scope="One archived game. Actual browser outcomes. ? means an input other than a listed choice.",
                **manifest, totals=totals, starts=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--game", choices=["cloud", *LIGHTHOUSES], default="cloud")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--run", action="store_true")
    mode.add_argument("--start")
    mode.add_argument("--collect", type=Path)
    args = parser.parse_args()
    if not __debug__ or args.collect and args.collect.exists():
        parser.error("Enable assertions and choose a new result file")
    game = board(args.game)
    if args.start and args.start not in game.starts:
        parser.error("Choose a suboptimal legal start")
    if args.collect:
        result = aggregate(game, args.folder)
        save(args.collect, result)
        print(json.dumps(result["totals"], indent=2))
    else:
        first = ["22222", "12121", "22112", "22221"] if args.game == "cloud" else ["ADADA", "DDDDD"]
        order = list(dict.fromkeys([*first, *game.starts]))
        asyncio.run(sweep(game, args.folder, [args.start] if args.start else order))
