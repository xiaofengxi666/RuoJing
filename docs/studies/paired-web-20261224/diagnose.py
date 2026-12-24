"""Re-read final criteria and early play reports. Never submit candidates or alter primary scores."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from extract import lines
from pilot import STUDY, WORK, check, read, save, sha
from trial_record import generation_record


def diagnose(row):
    from ruojing.playtest_assets import source_revision
    from ruojing.runtime import agent_delivery, candidate_review
    from ruojing.storage import Storage
    from ruojing.tools.playtest import verify_playtest_files

    folder = WORK / "runs" / row["id"]
    gen = generation_record(folder)
    storage = Storage(folder / "home")
    directory = storage.project_dir(gen["project_id"]) / "runs"
    run = read(directory / (gen["run_id"] + ".json"))
    if (source_revision(storage.game_dir(run["project_id"])) != row["revision"]
            or gen["final"] != row["revision"] or gen["accepted"] != row["official"]):
        raise ValueError("Final project differs " + row["id"])
    task, = run["tasks"]
    events = lines(directory / (gen["run_id"] + ".events.jsonl"))
    phase, build_ids = "build", set()
    for event in events:
        data = event["data"]
        if event["type"] == "agent.budget" and data.get("kind") == "budget_phase":
            phase = data["phase"]
        elif event["type"] == "playtest.executed" and phase == "build":
            build_ids.add(data["evidence_id"])
    diagnostics = task.get("diagnostics", {})
    log = diagnostics.get("paired_play", [])
    entries = {p["id"]: p for p in task.get("playtests", [])}
    early = []
    for item in log:
        if (key := item.get("evidence_id")) in build_ids:
            report = verify_playtest_files(storage, run["project_id"], entries[key])
            if report["revision"] != item["revision"] or report["run_id"] != run["id"]:
                raise ValueError("Early report mismatch")
            early.append(dict(on_final=report["revision"] == row["revision"], status=item["status"],
                              source=item["source"], device=item["device"]))
    if len(early) != row["paired_in_build"] or phase != row["last_budget_phase"]:
        raise ValueError("Phase mismatch")
    limits = [{k: item[k] for k in ("route", "available", "page_cost", "reserved")}
              for item in log if item["status"] == "budget"]
    # Evaluate only what is archived, without constructing a new candidate. Incremental
    # verdict() checks the criteria, while completed_candidate() confirms the handoff.
    if row["autonomous"]:
        agent_delivery.verify_agent_delivery(storage, run, [task])
    else:
        candidate_review.verdict(storage, run, task, row["revision"])
    criteria = {a["id"]: a["status"] for a in task["qa"]["acceptance_results"] if a.get("required", True)}
    if {k: v for k, v in criteria.items() if k.startswith("rule_")} != row["required_rules"]:
        raise ValueError("Rule decisions disagree " + row["id"])
    candidate = candidate_review.completed_candidate(storage, run, task, row["revision"], task["experience"]["evidence"])
    missing = {k: v for k, v in criteria.items() if v != "passed"}
    if row["official"] and (missing or not candidate):
        raise ValueError("Cannot confirm official result " + row["id"])
    return dict(id=row["id"], early=early, limits=limits, unmet=missing, confirmed_candidate=candidate,
                remaining_tokens=run["token_budget"]["remaining"] if row["seconds"] is not None else None)


def main(write):
    from ruojing.web_quality_benchmark import source_hash
    book = check()
    if (source_hash(WORK / "after") != book["sources"]["after"]
            or sha(WORK / "frozen.json") != read(STUDY / "frozen.json")["sha256"]):
        raise ValueError("Frozen source differs")
    rows = read(STUDY / "runs.json")
    data = [diagnose(row) for row in rows]
    early = [p for d in data for p in d["early"]]
    print("Early reports", len(early), "on final", sum(p["on_final"] for p in early))
    print("Independent only, required rows passed", [d["id"] for row, d in zip(rows, data)
          if row["independent"] and not row["official"] and not d["unmet"]])
    dest = STUDY / "diagnostics.json"
    if write and not dest.exists():
        save(dest, data)
    if read(dest) != data:
        raise ValueError("Diagnostic differs")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    main(parser.parse_args().write)
