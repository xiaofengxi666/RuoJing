"""Extract allowlisted measurements. Never export prompts, internal logs or project settings."""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from replay import (BOOK, CASES, DATA, SCHEDULE, VIEWPORTS, evidence_for, measured_report, plan,
                    read, reassess, save, sha, source, source_revision, transport_failure)
from judge import ARMS, DIMENSIONS, POLICY, SPEC, UNSAFE, prepare, validate
from study_usage import ledger


def measured_routes(folder, trial, revision, group):
    case = trial[:-1]
    checked = {}
    for width in VIEWPORTS:
        for path in range(len(CASES[case]["paths"])):
            key = f"{width}-{path}"
            directory = folder / group / key
            if not (directory / "checks.json").is_file():
                continue
            item, location = evidence_for(directory)
            scenario = plan(case, path, width)
            assert item["scenario"] == scenario.model_dump(mode="json", exclude_none=True)
            assert item["revision"] == revision and item.get("capture", True) == (group == "proof")
            last = item["attempts"][-1]
            raw = measured_report(item, location)
            scores = reassess(item, CASES[case], scenario, path, raw)
            old = []
            for step in (directory, directory / "transport-1", directory / "transport-2"):
                if not (step / "checks.json").is_file():
                    continue
                copy = read(step / "checks.json")
                for n, record in enumerate(copy["attempts"]):
                    file = step / str(n) / "raw.json"
                    assert sha(file) == record["report_sha"]
                    assert all(sha(file.parent / f["file"]) == f["sha256"] for f in record["frames"].values())
                    if step != location or n != item["measured"]:
                        old.append({"sha": record["report_sha"], "passed": record["passed"],
                                    "disconnect": transport_failure(read(file)),
                                    "max_late_ms": max((x["late_ms"] for x in record["dispatch"]), default=0)})
            checked[key] = {
                "passed": scores["passed"], "failed": [k for k, v in scores["checks"].items() if not v],
                "matched": scores["matched"], "inputs": last["inputs"], "previous": old, "sha": last["report_sha"],
                "disconnected": transport_failure(raw), "overflow": bool(last["overflow"]),
                "short_target": bool(last["small"]), "small_action": any(
                    name in {"start", "replay", "k1", "k2", "k3", "undo", "hit"} for _, name, _, _ in last["small"]),
                "clip": bool(last["clipped"]), "max_late_ms": max((x["late_ms"] for x in last["dispatch"]), default=0),
            }
    return checked


def trial_record(root, name, arm, *, conditions=None):
    folder = root / arm / name
    record = folder / ("result.json" if arm == "codex" else "generation.json")
    if arm == "codex" and not record.exists():
        record = folder / "interruption.json"
    if not record.exists():
        return None
    info = read(record)
    data = {k: info.get(k) for k in ("status", "blocked", "requests", "seconds", "usage")}
    data["provider_complete"] = bool(info["status"] == "completed" and not info.get("blocked"))
    data["receipt"] = sha(record)
    game = source(folder, arm, name)
    assert game is not None
    revision = source_revision(game)
    data.update(revision=revision, playable_entry=(game / "index.html").is_file())
    if conditions is None:
        conditions = read(folder.parent / "conditions.json")
    assert conditions["cases_sha"] == sha(HERE / "cases.json")
    assert conditions["model"] == SPEC["model"] and conditions["limits"] == BOOK["limits"]
    if arm == "codex":
        if info["status"] != "interrupted":
            assert info["model"] == conditions["model"]
            assert all(info[k] == v for k, v in conditions["frozen"].items())
        data.update(first_play_tokens=(info.get("first") or {}).get("tokens"), pages=info.get("pages"))
    else:
        job = read(folder / "job.json")
        assert job["source"] == conditions["frozen"] and job["game_mind"] and job["maker_vision"]
        assert all(job[k] == v for k, v in conditions["limits"].items() if k != "pages")
        data["first_play_tokens"] = (info.get("first_play_game") or {}).get("total")
        calls = read(folder / "calls.json") if (folder / "calls.json").exists() else []
        data["quota"] = any(r.get("quota") for r in calls)
        data["vision_requests"] = sum(bool(r.get("vision") or r.get("images")) for r in calls)
        data["maker_saw_image"] = any((r.get("vision") or r.get("images")) and r.get("maker", bool(r["tools"]))
                                      and "tokens" in r for r in calls)
        run = read(folder / info["run_file"]) if info.get("run_file") else {}
        # Assignment and actual treatment can differ when an automatic starter matches the genre.
        production = run.get("game_production") or {}
        remix = run.get("remix_route") or {}
        data["start_kind"] = remix.get("kind")
        data["mind_active"] = bool(production.get("game_mind"))
        data["starter"] = remix.get("name") if remix.get("kind") == "template" else None
        data["stage_budget"] = any("阶段额度不足" in (t.get("error") or "") for t in run.get("tasks", []))
        data["gates"] = {r["id"].removeprefix("production_"): r["status"] for r in run.get("quality_results", ())}
        data["delivery"] = []
        for task in run.get("tasks", []):
            diag = task.get("diagnostics") or {}
            if preview := diag.get("mind_preview"):
                data["preview"] = {k: preview[k] for k in ("ok", "device", "step")}
            for auto in diag.get("mind_delivery", []):
                data["delivery"].append(dict(
                    status=auto["status"], routes=[dict(device=r["device"], ok=r["ok"], idle=bool(r.get("idle_ms")))
                                                   for r in auto["routes"]],
                    late_recheck="late_recheck" in auto, documents=len(auto.get("generated", []))))
            if art := diag.get("visual_polish"):
                data["polish"] = {k: art[k] for k in ("status", "reason", "pages_used") if k in art}
                if art.get("target"):
                    data["polish"]["target"] = {k: art["target"][k] for k in ("device", "aspect")}
                if compare := art.get("blind_review"):
                    data["polish"]["votes"] = compare["votes"]
        data["pages"] = sum(read(p).get("browser_runs", 1)
                            for p in (game.parent / "runtime/playtests").glob("*/report.json"))
        if data["provider_complete"]:
            assert len(data["gates"]) >= 11 and set(data["gates"].values()) == {"passed"}
    if data["playable_entry"]:
        data["routes"] = measured_routes(folder, name, revision, "proof")
        if name[:-1] == "keys":
            data["timing"] = measured_routes(folder, name, revision, "timing")
    return data


def verdicts(root, name, *, prepare_pair=prepare, folder="review"):
    path = root / folder / name
    votes = []
    if (path / "paired.json").exists():
        paired, info = prepare_pair(root, name)
        for i, order in enumerate(info["order"]):
            file = path / f"vote-{i}.json"
            if not file.exists():
                continue
            result = read(file)
            assert result["order"] == order and result["pair"] == sha(paired)
            vote = validate(result["assessment"])
            votes.append(dict(order=order, usage=result["usage"], sha=sha(file),
                              scores={arm: vote[letter] for letter, arm in zip(("A", "B"), order, strict=True)}))
    return votes


def extract(root):
    evidence = dict(conditions={}, cases=sha(HERE / "cases.json"), visual=sha(POLICY), trials={})
    evidence["generation_ledger"] = ledger(root, ARMS, SCHEDULE)
    for arm in ARMS:
        control = root / arm / "conditions.json"
        if control.exists():
            evidence["conditions"][arm] = read(control)
    for name in SCHEDULE:
        row = {k: v for k in ARMS if (v := trial_record(root, name, k)) is not None}
        if row:
            row["votes"] = verdicts(root, name)
            evidence["trials"][name] = row
    assert not UNSAFE.search(json.dumps(evidence, ensure_ascii=False))
    return evidence


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=DATA)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--verify", type=Path)
    args = parser.parse_args()
    result = extract(args.root)
    if args.verify:
        assert read(args.verify) == result, "The receipts differ from the published data"
    if args.output:
        save(args.output, result)
    for arm in ARMS:
        games = [r[arm] for r in result["trials"].values() if arm in r]
        print(arm, len(games), "completed", sum(g["provider_complete"] for g in games),
              "routes", sum(len(g.get("routes", {})) for g in games))
