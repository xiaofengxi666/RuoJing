"""Verify native Team receipts against the local archives. Never calls a model."""
import argparse
import asyncio
import hashlib
import json
import sys
from pathlib import Path
from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from deliver import ARCHIVE, BASE, CASES, LEDGER, read, save, sha, source, source_revision
from snow_repair import sweep
from ruojing.acceptance import contract_hash
from ruojing.game_production import production_results
from ruojing.mind_playthrough import Playthrough
from ruojing.playtesting import scenario_key
from ruojing.storage import Storage
from ruojing.tools.playtest import verify_playtest_files, verified_playtest_report


async def endings(out):
    game, = (BASE / "delivery16-b/snow1/projects").glob("*/game")
    revision = source_revision(game)
    baseline = read(BASE / "snow-repair-a/summary.json")
    assert baseline["archive"] == source_revision(source(ARCHIVE / "snow1", "mind", "snow1"))
    out.mkdir(exist_ok=False)
    data = dict(revision=revision, views={})
    for width in (390, 1440, 320):
        old = baseline["views"][str(width)]["archive"]
        new = await sweep(game, "actual", width, out)
        assert new.keys() == old.keys() and len(old) == 11
        for keys, row in new.items():
            before = old[keys]
            assert row["correct"] and row["goal"] == before["goal"]
            assert row["text"] == before["text"].replace(before["actual"], row["actual"])
            assert row["actual"].partition(" · ")[2] == before["actual"].partition(" · ")[2]
        data["views"][width] = new
        assert source_revision(game) == revision
        save(out / "summary.json", data)


def checked_run(folder, case, images):
    root = BASE / folder / case
    summary = read(root / "summary.json")
    store = Storage(root)
    pid, rid = summary["project"], summary["run"]
    project = store.project_dir(pid)
    path = project / "runs" / (rid + ".json")
    run = read(path)
    task, = run["tasks"]
    qa = task["qa"]
    revision = store.game_revision(pid)
    assert summary["live"] and summary["revision"] == revision == qa["revision"]
    assert run["status"] == summary["status"] and run["game_production"]["game_mind"]
    assert summary["delivery"] == task["diagnostics"]["mind_delivery"]
    original = source(ARCHIVE / case, "mind", case)
    assert summary["original"] == source_revision(original)
    game = store.game_dir(pid)
    for f in original.rglob("*"):
        rel = f.relative_to(original)
        if rel.parts[0] == "vendor" or f.name == "standalone.html" or not f.is_file():
            continue
        if case == "snow1" and rel.as_posix() == "src/main.js":
            old = "${cn[turn]}更 · ${weather[turn-1]}".encode()
            assert f.read_bytes().count(old) == 1
            assert (game / rel).read_bytes() == f.read_bytes().replace(old, old.replace(b"[turn]", b"[turn-1]"))
        elif f.suffix in (".css", ".svg", ".html", ".js") or f.name in ("tuning.json", "playthrough.json"):
            assert sha(f) == sha(game / rel)
    plan = Playthrough.model_validate_json((original / "playthrough.json").read_bytes())
    reports, samples = {}, {}
    for entry, recorded in zip(task["playtests"], summary["reports"], strict=True):
        report = verify_playtest_files(store, pid, entry)
        assert report["run_id"] == rid and report["contract_hash"] == contract_hash(run["acceptance"])
        for field in ("id", "device", "revision", "ok", "report_sha"):
            assert recorded[field] == entry[field]
        assert recorded["checks"] == len(report["checks"])
        assert recorded["passed"] == sum(c["passed"] for c in report["checks"])
        assert recorded["pages"] == report.get("browser_runs", 1)
        trial = report.get("audio_trial") or {}
        assert recorded["audio"] == trial.get("ok")
        assert recorded["gap"] == (trial.get("issue") or {}).get("rearm_gap")
        rubric = (report.get("visual_review") or {}).get("production_rubric", {})
        assert recorded["visual"] == {k: v["score"] for k, v in rubric.items()}
        if report["revision"] == revision:
            reports[report["id"]] = report
    policy = run["game_production"]
    gates = {x["id"]: x["status"] for x in production_results(game, policy, list(reports.values()), revision)}
    assert len(gates) == 11 and all(summary["gates"][k] == v for k, v in gates.items())
    assert summary["gates"] == {row["id"]: row["status"] for row in qa["acceptance_results"]}
    passed = all(x == "passed" for x in summary["gates"].values())
    assert passed == (run["status"] == "completed") == bool(qa["passed"])
    if passed:
        assert task["termination_reason"] == "verified_delivery"
    diag = summary["delivery"][-1]
    assert diag["revision"] == revision
    pages = diag["pages"]["used"]
    receipts = []
    for line in path.with_suffix(".events.jsonl").read_text("utf8").splitlines():
        event = json.loads(line)
        tool = event["data"]
        if event["type"] == "tool.completed" and tool["tool"] == "play_game" and tool["ok"]:
            proof = tool["receipt"]["playtest"]
            report = reports.get(proof["id"])
            if report and report.get("visual_review"):
                # review_playtest appends these two keys and updates the final digest.
                before = {k: v for k, v in report.items() if k not in ("visual_review", "visual_review_history")}
                raw = json.dumps(before, ensure_ascii=False, indent=2).encode()
                assert hashlib.sha256(raw).hexdigest() == proof["report_sha"]
            else:
                report = verified_playtest_report(store, pid, proof["id"], proof["report_sha"], allow_preview=True)
            receipts.append(report)
    assert pages == sum(r.get("browser_runs", 1) for r in receipts) <= 12
    primary, scores = {}, {}
    for row in diag["routes"]:
        report = reports[row["id"]]
        device = row["device"]
        scenario = plan.route(device)
        assert scenario_key(report["scenario"]) == scenario_key(scenario.model_dump())
        assert report["ok"] and all(c["passed"] for c in report["checks"])
        primary[device] = len(report["checks"])
        rated, = [r for r in reports.values() if r["device"] == device and r.get("visual_review")]
        scores[device] = {k: v["score"] for k, v in rated["visual_review"]["production_rubric"].items()}
        if case == "tram1":
            trial = report["audio_trial"]
            gap = trial["issue"]["rearm_gap"]
            fixed = reports[row["audio_recheck"]["id"]]
            assert not trial["ok"] and row["audio_recheck"]["ok"] and fixed["audio_trial"]["ok"]
            assert fixed["scenario"]["steps"] == report["scenario"]["steps"]
            steps = list(fixed["scenario"]["audio_check"]["rearm_steps"])
            added = steps.pop(gap["before_rearm_step"])
            assert steps == report["scenario"]["audio_check"]["rearm_steps"]
            assert all(added[k] == v for k, v in gap["input"].items())
            samples[device] = dict(original=report["id"], recheck=fixed["id"])
            for step in fixed["audio_trial"]["steps"]:
                purpose = step["action"]["purpose"]
                if purpose in ("core", "muted_core"):
                    check = step["check"]
                    assert (check["previous"], check["actual"]) == (1, 2)
                    levels = step["runtime"]["audio_peak"]
                    assert set(levels) == {"music", "sfx"}
                    assert all((value >= .001) == (purpose == "core") for value in levels.values())
                    samples[device][purpose] = dict(previous=check["previous"], actual=check["actual"], peak=levels)
            assert {"core", "muted_core"} <= samples[device].keys()
    if case == "snow1" and passed:
        first = summary["delivery"][0]["alternate_ending"]
        preview, = [r for r in receipts if r["id"] == first["id"]]
        assert first["status"] == "warning" and preview["evidence_scope"] == "choice_preview"
        assert "第undefined更" in preview["steps"][-1]["observation"]["text"]
        assert diag["alternate_ending"]["status"] == "observed"
        photos = [(preview, 4)]
        for row in diag["alternate_ending"]["routes"]:
            report = reports[row["id"]]
            assert row["ok"] and report["visual_review"] and not report.get("result_warning")
            assert "第四更" in report["steps"][-1]["observation"]["text"]
            assert "观测1次" in report["steps"][5]["observation"]["text"]
            if row["device"] == "desktop":
                photos.extend([(report, len(report["steps"]) - 1), (report, 5)])
        for report, index in photos:
            shot, = [s for s in report["screenshots"] if s["step_index"] == index and not s.get("sequence")]
            images.append(project / "runtime/playtests" / report["id"] / shot["file"])
    return dict(case=case, run=rid, run_sha=sha(path), revision=revision, original=summary["original"],
                status=run["status"], reason=task["termination_reason"], pages=pages, visual=scores, gates=gates,
                calls=summary["calls"], modified=summary["modified"], primary=primary, reports=summary["reports"],
                audio_rechecks=samples, alternate_endings=[step["alternate_ending"] for step in summary["delivery"]
                                                         if step.get("alternate_ending")])


def audit(publish):
    images = []
    runs = [checked_run("delivery16", case, images) for case in CASES]
    runs.append(checked_run("delivery16-b", "snow1", images))
    assert sum(r["status"] == "completed" for r in runs[:4]) == 3
    assert runs[2]["status"] == "incomplete" and runs[-1]["status"] == "completed"
    assert all(d["feedback"] is None for d in runs[2]["visual"].values())
    assert runs[2]["revision"] == runs[-1]["revision"]
    assert sum(sum(r["primary"].values()) for r in runs[:4]) == 100
    slots = {s.stem: read(s) for s in sorted(LEDGER.glob("*.json"))}
    assert sorted(c for r in runs for c in r["calls"]) == sorted(slots) and len(slots) == 12
    assert all(slots[c]["case"] == r["case"] and slots[c]["status"] == "completed"
               for r in runs for c in r["calls"])
    usage = {key: sum(r[key] for r in slots.values()) for key in ("prompt_tokens", "completion_tokens")}
    sweep_dir = BASE / "delivery16-sweep"
    data = read(sweep_dir / "summary.json")
    assert data["revision"] == runs[-1]["revision"] and len(data["views"]) == 3
    for rows in data["views"].values():
        assert len(rows) == 11 and all(row["correct"] for row in rows.values())
        assert all(sha(sweep_dir / row["frame"]) == row["sha256"] for row in rows.values() if "frame" in row)
    output = HERE / "delivery-20261216.json"
    sheet = HERE / "endings.webp"
    assert len(images) == 3
    if publish:
        board = Image.new("RGB", (3 * 1440, 900))
        for i, photo in enumerate(images):
            with Image.open(photo) as frame:
                assert frame.size == (1440, 900)
                board.paste(frame, (i * 1440, 0))
        board.save(sheet, quality=93, method=6)
    export = dict(runs=runs, requests=slots, usage=usage, originals=[sha(p) for p in images],
                  webp=sha(sheet), sweep=data)
    if publish:
        save(output, export)
    assert read(output) == export
    print("Checked five runs, 12 calls, double endings and 33 independent outcomes.", usage)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--snow", type=str)
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    if args.snow:
        if not args.snow.isascii() or not args.snow.replace("-", "").isalnum():
            parser.error("choose a new destination")
        asyncio.run(endings(BASE / args.snow))
    else:
        audit(args.publish)
