"""Read the pilot's attempts without completing or rewriting an interrupted worker's files."""
import json

from pilot import read

# These four workers were no longer running when the experiment was recovered.
# Only this specific batch can be audited from its start record and pending request.
INTERRUPTED = frozenset({"38", "39", "40", "41"})


def generation_record(folder):
    output = folder / "generation.json"
    if folder.name not in INTERRUPTED:
        return read(output)

    start = read(folder / "started.json")
    run_path = folder / "home/projects" / start["project_id"] / "runs" / (start["run_id"] + ".json")
    run = read(run_path)
    events = [json.loads(s) for s in (folder / "requests.jsonl").read_bytes().splitlines()]
    requests = [e for e in events if e["event"] == "request"]
    responses = [e for e in events if e["event"] == "response"]
    usage = [e for e in events if e["event"] == "usage"]
    if (output.exists() or run["id"] != start["run_id"] or run["project_id"] != start["project_id"]
            or run["status"] != "running" or run["finished_at"] or run["resume_count"]
            or run["tasks"][0].get("playtests") or run["token_budget"]["reserved"] <= 0
            or run["token_budget"]["used"] != sum(run["usage"].values())
            or not requests or events[-1] != requests[-1] or len(usage) != len(requests) - 1
            or len(responses) != len(usage) or any(e["status"] != "completed" for e in usage)):
        raise ValueError("Unexpected interrupted attempt " + folder.name)
    # The retained project must still match the inspected starter. Browser replay
    # and extraction both compute the on-disk revision before accepting this value.
    return dict(start, final=start["initial"], status=run["status"], accepted=False,
                termination="worker_interrupted", seconds=None, budget=run["token_budget"]["limit"],
                usage=run["usage"], usage_complete=False, calls=len(requests), responses=len(responses))
