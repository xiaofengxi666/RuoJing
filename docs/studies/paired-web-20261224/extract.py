"""Read the local, frozen experiment. Export only aggregate measurements and non-sensitive evidence."""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit import DEVICES, check as evaluate, scenario, suite
from pilot import CASES, STUDY, WORK, check, read, save, sha
from summarize import summarize
from trial_record import INTERRUPTED, generation_record

sys.path.insert(0, str(WORK / "after/core"))


def lines(path):
    return [json.loads(line) for line in path.read_bytes().splitlines() if line]


def meter(folder, generation):
    events = lines(folder / "requests.jsonl")
    sent = [e["number"] for e in events if e["event"] == "request"]
    replies = [e for e in events if e["event"] == "response"]
    usage = [e for e in events if e["event"] == "usage"]
    if (sent != list(range(1, len(sent)+1)) or len(sent) > 16 or generation["calls"] != len(sent)
            or [e["request_number"] for e in usage] != (sent[:-1] if folder.name in INTERRUPTED else sent)
            or [e["number"] for e in replies] != [e["request_number"] for e in usage if e["status"] == "completed"]
            or len(replies) != generation["responses"] or any(e["network_attempts"] != 1 for e in usage)):
        raise ValueError("Unexpected transport history " + folder.name)
    counts = {k: sum(e[k] for e in usage if type(e.get(k)) is int) for k in ("prompt_tokens", "completion_tokens")}
    if any(generation["usage"][k] != v for k, v in counts.items()):
        raise ValueError("Usage differs " + folder.name)
    receipts = sum(all(type(e.get(k)) is int for k in counts) for e in usage)
    complete = len(sent) == receipts
    if generation["usage_complete"] != complete:
        raise ValueError("Inconsistent usage flag " + folder.name)
    return dict(requests=len(sent), responses=len(replies), tokens=sum(counts.values()), **counts,
                usage_complete=complete, missing_usage=len(sent)-receipts,
                errors=[e["error_code"] for e in usage if e.get("error_code")],
                resumed=generation["stream_recovery"]["resumed"])


def browser_audit(folder, key, revision):
    result = read(folder / "audit.json")
    routes = {}
    delays = []
    measured = []
    for name, moves in suite()[key].items():
        for device in DEVICES:
            dest = folder / "independent" / device / name
            raw = read(dest / "report.json")
            spec = scenario(moves, device)
            env = raw["capture_environment"]
            if (raw["device"] != device or env["seed"] != spec.seed
                    or env["touch_emulation_enabled"] != (device == "mobile")
                    or any(not (dest / s["file"]).stat().st_size for s in raw["screenshots"])
                    or any(s["index"] != i or s["action"] != spec.steps[i].model_dump()
                           for i, s in enumerate(raw["steps"]))):
                raise ValueError("Independent capture mismatch " + folder.name)
            label = f"{name}/{device}"
            routes[label] = evaluate(raw, moves, device)
            # Separate an observed state mismatch from a missing or invalid observation.
            # This descriptive measure does not alter the frozen independent score.
            if (raw["ok"] and not raw["errors"] and not raw["blocked_requests"] and raw["screenshots"]
                    and len(raw["steps"]) == len(moves)
                    and raw["input_actions"] == [s["action"]["action"] for s in raw["steps"]
                                                 if s["action"]["action"] in ("key", "touch")
                                                 and not s.get("blocked_input")]
                    and all(observable(s, move) for s, move in zip(raw["steps"], moves))
                    and all(t.get("target_ms") == moves[t["step"]]["ms"] and 0 <= t["actual_ms"]-t["target_ms"] < 150
                            for t in raw.get("input_timing", ()))
                    and [t["step"] for t in raw.get("input_timing", ())]
                    == [i for i, m in enumerate(moves) if m["ms"] is not None]):
                measured.append(label)
            delays.extend(t["late_ms"] for t in raw.get("input_timing", ()))
    failures = {name: r["faults"] for name, r in routes.items() if not r["ok"]}
    if result != dict(revision=revision, ok=not failures, routes=routes):
        raise ValueError("Independent outcome changed " + folder.name)
    return dict(independent=result["ok"], routes=len(routes), passed_routes=len(routes)-len(failures),
                base_regression=any(n.startswith("base/") for n in failures),
                measured_routes=measured, max_delay_ms=max(delays, default=None), failures=failures)


def observable(step, move):
    obs = step.get("observation") or {}
    state = obs.get("state")
    return (not obs.get("stateError") and not obs.get("nonfinite")
            and (not step.get("blocked_input") or move["blocked"])
            and isinstance(state, dict) and move["state"].keys() <= state.keys())


def observed(store, run, events, task, revision):
    from ruojing.game_production import captured_input
    from ruojing.tools.playtest import verify_playtest_files
    from ruojing.playtest_evidence import effective_attempts, playtest_status, timing_confirmed
    from ruojing.runtime import rule_evidence, play_repair

    # Browser launch is logged before dispatch, while the matching tool receipt follows the capture.
    def seconds(event):
        return round((datetime.fromisoformat(event["ts"])-datetime.fromisoformat(run["created_at"])).total_seconds(), 3)

    by_id = {p["id"]: p for p in task.get("playtests", ())}
    verified = {}
    for key, entry in by_id.items():
        if entry["run_id"] != run["id"] or entry.get("evidence_scope"):
            continue
        verified[key] = verify_playtest_files(store, run["project_id"], entry)
    phase, inflight, starts, ends = "build", {}, {}, {}
    for event in events:
        row = event["data"]
        if event["type"] == "agent.budget" and row.get("kind") == "budget_phase":
            phase = row["phase"]
        if event["type"] == "tool.started" and row["tool"] == "play_game":
            inflight[row["call_id"]] = None
        if event["type"] == "playtest.executed":
            identity = row["evidence_id"]
            starts[identity] = (seconds(event), phase)
            if len(inflight) == 1:
                inflight[next(iter(inflight))] = identity
        if event["type"] == "tool.completed" and row["tool"] == "play_game":
            if identity := inflight.pop(row["call_id"], None):
                ends[identity] = seconds(event)
    diagnostics = task.get("diagnostics") or {}
    schedule = [item["evidence_id"] for item in diagnostics.get("paired_play", ()) if item.get("evidence_id")]
    if any(k not in starts or k not in verified for k in schedule):
        raise ValueError("Scheduler lacks report")
    effective = []
    captured = False
    for identity, (start, phase) in starts.items():
        report = verified.get(identity)
        if not report or not timing_confirmed(report) or report.get("standalone"):
            continue
        step = captured_input(report)
        if not step or step["action"]["action"] not in report["input_actions"]:
            continue
        captured = True
        if step.get("runtime", {}).get("response_ms") is None:
            continue
        if identity not in ends:
            raise ValueError("Ambiguous tool completion " + identity)
        effective.append((start, ends[identity], report["revision"] == revision))
    first = min(effective, default=(None, None, False))
    repair = diagnostics.get("play_repair") or {}
    for replay in repair.get("replays", []):
        if replay["status"] == "passed":
            originals = [verified[x["id"]] for x in repair["routes"]]
            matches = [verified[k] for k in replay["evidence"]]
            if (repair["run_id"] != run["id"] or repair["revision"] == replay["revision"]
                    or any(p["revision"] != repair["revision"] or playtest_status(p) != "failed"
                           or not play_repair._matching([p], route)
                           for p, route in zip(originals, repair["routes"], strict=True))
                    or any(p["revision"] != replay["revision"] for p in matches)
                    or any(p["contract_hash"] != repair["contract"] for p in originals + matches)
                    or play_repair.replay_problem(repair, run["id"], repair["contract"], matches)):
                raise ValueError("Could not verify the original repair route")
    rules = rule_evidence.results(run, verified.values(), revision)
    retired = set(run.get("retired_playtests", []))
    current = effective_attempts(p for p in verified.values() if p["revision"] == revision
                                 and p["id"] not in retired and not p.get("standalone"))
    devices = sorted(set(p["device"] for p in current if playtest_status(p) == "passed"))
    outstanding = sum(playtest_status(p) != "passed" for p in current)
    final_phase = next((e["data"]["phase"] for e in reversed(events) if e["type"] == "agent.budget"
                        and e["data"].get("kind") == "budget_phase"), "build")
    return dict(playtests=len(verified), final_playtests=sum(r["revision"] == revision for r in verified.values()),
                current_devices=devices, outstanding=outstanding, last_budget_phase=final_phase,
                paired_reports=len(schedule), paired_in_build=sum(starts[k][1] == "build" for k in schedule),
                rule_kind=((run.get("game_production") or {}).get("play_rules") or {}).get("kind"),
                required_rules={r["id"]: r["status"] for r in rules},
                repair=bool(repair), repair_replays=[a["status"] for a in repair.get("replays", [])],
                captured_input=captured, first_input_start_s=first[0], first_input_end_s=first[1], first_on_final=first[2])


def extract(job, initial):
    from ruojing.delivery import current_delivery
    from ruojing.playtest_assets import source_revision
    from ruojing.storage import Storage
    folder = WORK / "runs" / job["id"]
    generation = generation_record(folder)
    store = Storage(folder / "home")
    pid, rid = generation["project_id"], generation["run_id"]
    path = store.project_dir(pid) / "runs"
    run = read(path / (rid + ".json"))
    events = lines(path / (rid + ".events.jsonl"))
    revision = source_revision(store.game_dir(pid))
    task, = run["tasks"]
    received = current_delivery(store, pid)
    accepted = run["status"] == "completed" and received["accepted"] and received["run_id"] == rid
    started = read(folder / "started.json")
    if (generation["final"] != revision or generation["accepted"] != accepted or generation["initial"] != initial
            or any(generation[k] != v for k, v in started.items() if k != "stream_recovery")
            or run["id"] != rid or run["project_id"] != pid or run["token_budget"]["limit"] != job["max_run_tokens"]
            or generation["budget"] != 200000 or generation["status"] != run["status"]
            or run["prompt"] != job["prompt"] or generation["model"] != job["model"]
            or generation["case"] != job["case"] or generation["arm"] != job["arm"]
            or read(folder / "attempt.json")["job"] != job["sha256"]):
        raise ValueError("Mismatched attempt " + job["id"])
    audit = browser_audit(folder, job["case"], revision)
    stop = ("timeout" if generation.get("timed_out") else run.get("pause_reason")
            or generation["termination"] or run["status"])
    return dict(id=job["id"], case=job["case"], category=CASES[job["case"]][0], repeat=job["repeat"],
                arm=job["arm"], initial=initial, revision=revision, status=run["status"], stop=stop,
                autonomous=bool((run.get("game_production") or {}).get("autonomous")),
                official=accepted, qualified=accepted and audit["independent"], seconds=generation["seconds"],
                **meter(folder, generation), **observed(store, run, events, task, revision), **audit)


def export(partial=False, write=False):
    from ruojing.web_quality_benchmark import source_hash
    manifest = check()
    inspection = read(WORK / "inspected.json")
    if (inspection["sha256"] != sha(WORK / "frozen.json")
            or any(source_hash(WORK / arm) != digest for arm, digest in manifest["sources"].items())):
        raise ValueError("Source mismatch")
    rows = []
    for job in manifest["jobs"]:
        if partial and not (WORK / "runs" / job["id"] / "audit.json").exists():
            continue
        row = extract(job, inspection["initial"][job["case"]]["initial"])
        rows.append(row)
        print(row["id"], row["case"], row["arm"], row["official"], row["independent"], row["stop"],
              row["requests"], row["tokens"], row["paired_in_build"], row["first_input_start_s"])
    results = summarize(rows, partial=partial)
    print(json.dumps(results["overall"], ensure_ascii=False, indent=2))
    if not partial:
        frozen = {k: v for k, v in manifest.items() if k != "jobs"}
        frozen.update(sha256=inspection["sha256"], jobs=[{k: j[k] for k in ("id", "case", "arm", "repeat", "sha256")}
                                                       for j in manifest["jobs"]])
        for filename, obj in (("frozen.json", frozen), ("runs.json", rows), ("results.json", results)):
            dest = STUDY / filename
            if write and not dest.exists():
                save(dest, obj)
            if read(dest) != obj:
                raise ValueError("Export differs " + filename)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--partial", action="store_true", help="Show audited rows so far, without writing")
    group.add_argument("--write", action="store_true", help="Save first complete export")
    args = parser.parse_args()
    export(args.partial, args.write)
