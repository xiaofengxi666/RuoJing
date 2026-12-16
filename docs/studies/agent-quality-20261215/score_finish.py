"""Check whether a repeated in-progress count can be confused with a finished score."""
import argparse
import asyncio
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
# Import the selected runtime before replay.py prepends the main working copy.
parser = argparse.ArgumentParser()
parser.add_argument("folder", type=Path)
parser.add_argument("--capture", action="store_true")
parser.add_argument("--frozen", type=Path, help="Local tested core directory for the old decision")
parser.add_argument("--output", type=Path)
args = parser.parse_args()
if not __debug__ or (args.output and args.output.exists()) or args.frozen and args.capture:
    parser.error("Use assertions, a new output file, and the working runtime for capture")
core = (args.frozen or ROOT / "core").resolve()
sys.path.insert(0, str(core))
from ruojing.play_lab import LabRequest, LabRun, _checked_trace, summarize
from ruojing.playtesting import PlayScenario, PlayStep
from ruojing.runtime.tools import ToolContext
from ruojing.services import Services
from ruojing.tools.playtest import PLAY_LAB_PREVIEW_KEY, record_playtest, verify_playtest_files

sys.path.insert(0, str(HERE.parent / "mind-delivery-20261214"))
from replay import read, save, sha, source, source_revision

ROUTES = ("12121", "211", "211")


def scenario(device, path):
    def press(key, control):
        action = dict(action="key", key=key) if device == "desktop" else dict(action="touch", selector="#" + control)
        return PlayStep(**action, duration_ms=70, label=control)
    steps = [press("Enter", "start")]
    for digit in path:
        steps.extend([press("Digit" + digit, "k" + digit), PlayStep(action="wait", label="等待", duration_ms=680)])
    return PlayScenario(name="自主探索 · 结算对照", steps=steps, seed=123, device=device)


async def capture(folder):
    folder.mkdir(parents=True, exist_ok=False)
    game = source(ROOT / ".validation/rq02/mind/cloud2", "mind", "cloud2")
    revision = source_revision(game)
    service = Services.create(folder / "home", model=object())
    store = service.storage
    pid = store.create_project("核对结算", "web", "2d")["id"]
    for path in game.rglob("*"):
        if path.is_file():
            store.write_game_bytes(pid, path.relative_to(game).as_posix(), path.read_bytes())
    assert store.game_revision(pid) == revision
    ctx = ToolContext(service, pid, role="playtester", verification_revision=revision, active_call_key=PLAY_LAB_PREVIEW_KEY)
    recorded = {}
    for device in ("desktop", "mobile"):
        receipts = []
        for path in ROUTES:
            receipt, _ = await record_playtest(ctx, scenario(device, path))
            report = verify_playtest_files(store, pid, receipt, allow_preview=True)
            assert report["ok"] and not report["blocked_requests"] and report["revision"] == revision
            receipts.append(dict(id=receipt["id"], report_sha=receipt["report_sha"]))
        recorded[device] = receipts
        print(device, "three independent pages", flush=True)
    assert store.game_revision(pid) == source_revision(game) == revision
    save(folder / "captures.json", dict(pid=pid, revision=revision, recorded=recorded))


def audit(folder):
    info = read(folder / "captures.json")
    pid, revision = info["pid"], info["revision"]
    assert revision == read(HERE / "evidence.json")["trials"]["cloud2"]["mind"]["revision"]
    review = dict(scope="Diagnostic only. Identical recorded browser input, scored by two local runtimes.",
                  revision=revision, source_sha256={name: sha(core / "ruojing" / name)
                  for name in ("play_lab.py", "play_lab_search.py")}, devices={})
    for device, receipts in info["recorded"].items():
        run = LabRun(request=LabRequest(expected_revision=revision, goal="score", budget=3),
                     goal="score", reports=receipts)
        traces, records = [], []
        for path, receipt in zip(ROUTES, receipts, strict=True):
            location = folder / "home/projects" / pid / "runtime/playtests" / receipt["id"] / "report.json"
            assert sha(location) == receipt["report_sha"]
            report = read(location)
            assert report["scenario"] == scenario(device, path).model_dump(mode="json")
            trace = _checked_trace(report, pid, revision, traces[0] if traces else None)
            assert not trace.problem
            traces.append(trace)
            frame = next(f for f in report["screenshots"] if f["step_index"] == len(report["steps"]) - 1)
            assert sha(location.parent / frame["file"]) == frame["sha256"]
            records.append(dict(route=path, phase=trace.final["phase"], sent=trace.final["sent"],
                                fuel=trace.final["fuel"], sha256=receipt["report_sha"], frame_sha=frame["sha256"]))
        assert len({r["sha256"] for r in records}) == 3
        assert [(t.final["phase"], t.final["sent"]) for t in traces] == [("end", 4), ("play", 7), ("play", 7)]
        assert traces[1].states == traces[2].states and traces[1].final["fuel"] == 0
        result = summarize(run, traces)
        expected = args.frozen is not None
        assert (result.status == "confirmed") == expected
        assert result.best_index == (1 if expected else None)
        assert [t.score for t in result.trials] == ([4, 7, 7] if expected else [4, None, None])
        review["devices"][device] = dict(records=records, status=result.status, accepted=result.best_index,
                                          comparable_scores=[t.score for t in result.trials])
        print(device, result.status, [t.score for t in result.trials], flush=True)
    assert set(review["devices"]) == {"desktop", "mobile"}
    if args.output:
        with args.output.open("x", encoding="utf8") as f:
            json.dump(review, f, ensure_ascii=False, indent=2)
            f.write("\n")


if __name__ == "__main__":
    if args.capture:
        asyncio.run(capture(args.folder))
    audit(args.folder)
