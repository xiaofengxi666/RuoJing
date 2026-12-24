"""Summarize rounds eight and nine from the local frozen archives. No inference."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CASES = ("loom", "wind", "radio", "stamp")


def read(path):
    return json.loads(Path(path).read_text("utf8"))


def collect(work):
    rows, phases = {}, {}
    for case in CASES:
        folder = ROOT / ".validation" / work / "runs" / case / "after"
        info, started = read(folder / "generation.json"), read(folder / "started.json")
        run = read(folder / "home/projects" / started["project_id"] / "runs" / (started["run_id"] + ".json"))
        task = run["tasks"][0]
        usage = [e for e in map(json.loads, (folder / "requests.jsonl").read_text("utf8").splitlines())
                 if e["event"] == "usage"]
        for key, value in (run.get("token_budget", {}).get("phase_used") or {}).items():
            phases[key] = phases.get(key, 0) + value
        audit = ROOT / ".validation" / work / "audit" / case / "after/results.json"
        rows[case] = dict(
            accepted=info["accepted"], status=info["status"], termination=info["termination"], calls=len(usage),
            receipts=all(u.get("status") == "completed" for u in usage),
            tokens=sum(u.get("prompt_tokens", 0) + u.get("completion_tokens", 0) for u in usage),
            plays=[(p["device"], p["ok"]) for p in task.get("playtests") or ()],
            play_repair=bool((task.get("diagnostics") or {}).get("play_repair")),
            audit=read(audit) if audit.is_file() else None)
    return dict(cases=rows, phases=phases, tokens=sum(r["tokens"] for r in rows.values()),
                calls=sum(r["calls"] for r in rows.values()), accepted=sum(r["accepted"] for r in rows.values()))


if __name__ == "__main__":
    data = dict(round8=collect("f22c"), round9=collect("f22d"))
    for name, book in data.items():
        print(name, f'{book["accepted"]}/4', book["calls"], book["tokens"], book["phases"])
        for case, row in book["cases"].items():
            print("  ", case, row["status"], row["termination"], row["calls"], row["tokens"], row["plays"],
                  "repair" if row["play_repair"] else "")
