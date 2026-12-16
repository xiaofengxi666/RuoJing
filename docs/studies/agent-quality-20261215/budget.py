"""Replay only phase accounting, with archived aggregate usage and no model requests."""
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "core"))
from ruojing.runtime.budget import RunTokenBudget


def events(name):
    folder = ROOT / ".validation/rq02/mind" / name
    run = json.loads((folder / "generation.json").read_bytes())
    rows = [json.loads(line) for line in (folder / run["run_file"]).with_suffix(".events.jsonl").read_bytes().splitlines()]
    phases = [(row["seq"], row["data"]["phase"]) for row in rows if row["type"] == "agent.budget"
              and row["data"].get("kind") == "budget_phase"]
    assert [x[1] for x in phases] == ["verify", "repair"] and phases[1][0] == phases[0][0] + 1
    model = [row["data"] for row in rows if row["type"] == "agent.model_call" and row["seq"] > phases[-1][0]
             and row["data"]["status"] == "completed"]
    assert sum(m["prompt_tokens"] + m["completion_tokens"] for m in model) == run["token_budget"]["phase_used"]["repair"]
    tools = [row["data"] for row in rows if row["type"] == "tool.started" and row["seq"] > phases[-1][0]]
    print(name, phases, [(m["prompt_tokens"], m["completion_tokens"]) for m in model])
    if name == "snow1":
        keys = [json.loads(t["arguments"])["query"] for t in tools if t["tool"] == "discover_tools"]
        assert keys == ["edit_file", "edit_file", "write_file"]
        assert len([e for e in rows if e["type"] == "tool.completed" and e["data"]["tool"] == "review_playtest"
                    and not e["data"]["ok"] and "修复阶段额度不足" in e["data"]["output"]]) == 2
    if name == "cloud2":
        assert run["timed_out"] and any(e["type"] == "tool.cancelled" and e["data"]["tool"] == "review_playtest"
                                        for e in rows)
    return run["token_budget"]


def main():
    archive = json.loads((HERE / "evidence.json").read_bytes())
    limits = archive["protocol"]["limits"]
    with TemporaryDirectory() as temp:
        for name in ("cloud2", "snow1"):
            used = archive["trials"][name]["mind"]["phase_use"]
            limit = limits["max_run_tokens"]
            ledger = RunTokenBudget(Path(temp), limit, verification_reserve=.2, repair_reserve=.15)
            ledger.data["entries"] = [dict(phase=k, prompt_tokens=v, completion_tokens=0, status="completed")
                                      for k, v in used.items()]
            remaining = limit - sum(used.values())
            print(name, "remaining", remaining)
            for stage in ("repair", "verify"):
                hold = ledger._phase_hold(stage, limit)
                print(stage, "protected", hold, "headroom before next input and output", remaining - hold)
            if "--events" in sys.argv:
                raw = events(name)
                assert raw["phase_used"] == used and raw["remaining"] == remaining
                assert (raw["verification_reserve"], raw["repair_reserve"]) == (160000, 120000)


if __name__ == "__main__":
    main()
