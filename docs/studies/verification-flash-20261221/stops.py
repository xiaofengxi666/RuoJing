"""Rebuild the four rejected main requests in isolated copies. The provider is offline."""
import argparse
import asyncio
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from run import CASES, OLD, WORK, read, save, sha, validate

DATA = read(HERE / "evidence.json")
REPLAY = HERE.parent / "verification-budget-20261221"


async def inspect(arm):
    # Import one frozen runtime per interpreter. Both read the current four end states.
    build = (OLD if arm == "prior" else WORK) / "after"
    sys.path[:0] = [str(build / "core"), str(REPLAY)]
    import measure

    assert Path(sys.modules[measure.Agent.__module__].__file__).resolve().is_relative_to(build)
    assert measure.source_hash(build) == DATA["prior" if arm == "prior" else "source"]
    result = {}
    for case, row in DATA["samples"].items():
        with TemporaryDirectory(dir=WORK.parent) as tmp:
            result[case] = await measure.replay(case + "/after", row, Path(tmp), archive=WORK)
    return result


def collect():
    validate()
    assert sha(WORK / "frozen.json") == DATA["frozen"]
    prior = json.loads(subprocess.check_output(
        [sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__)), "--prior"]))
    current = asyncio.run(inspect("current"))
    from measure import rows
    result = {}
    for case in CASES:
        row = DATA["samples"][case]
        old, new = prior[case], current[case]
        for k in ("phase", "calibration", "tools", "images", "remaining", "minimum_output", "admission"):
            assert old[k] == new[k], (case, k)
        assert new["admission"] == "build_budget" and new["phase"] == "verify"
        assert new["remaining"] == row["remaining"] and new["minimum_output"] == 256
        assert not row["transfers"] and not row["phase_used"]["repair"]
        available = row["remaining"] - 30000
        gap = new["input_estimate"] + new["minimum_output"] - available
        assert gap > 0
        folder = WORK / "runs" / case / "after"
        info = read(folder / "generation.json")
        game = (folder / info["game"]).resolve()
        assert game.is_relative_to(folder)
        log, = (game.parent / "runtime/rollouts").glob("*/*.jsonl")
        ledger = read(log.parent / "budget.json")["data"]["entries"]
        assert len(ledger) == row["calls"]
        turns = []
        for line in rows(log):
            if line["type"] != "tool.completed":
                continue
            receipt = line["data"]
            step, _, index = receipt["key"].partition(":")
            if not step.isdigit():
                continue
            call = receipt["call"]
            event = dict(turn=int(step), index=int(index), tool=call["name"])
            if call["name"] in {"read_file", "write_file"}:
                args = json.loads(call["arguments"])
                event.update({k: args[k] for k in ("path", "offset", "limit") if k in args})
                if args.get("source", "game") != "game":
                    event["source"] = args["source"]
            if not receipt["ok"]:
                event["error"] = receipt["error_code"]
            if event["tool"] == "review_playtest":
                event["incomplete"] = "视觉评审响应不完整" in receipt["text"]
            turns.append(event)
        result[case] = dict(available=available, prior_input=old["input_estimate"],
                            current_input=new["input_estimate"], minimum_output=new["minimum_output"],
                            missing=gap, calibration=new["calibration"], images=len(new["images"]),
                            truncated=[dict(request=i, limit=e["output_limit"],
                                            source=json.loads(e["session"])[-1],
                                            reasoning_tokens=e["reply"]["usage"].get("completion_tokens_details", {}).get("reasoning_tokens"))
                                       for i, e in enumerate(ledger, 1) if e["reply"]["finish_reason"] == "length"],
                            tools=sorted(turns, key=lambda x: (x["turn"], x["index"])))
        print(case, available, old["input_estimate"], new["input_estimate"], gap)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prior", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.prior:
        print(json.dumps(asyncio.run(inspect("prior"))))
    else:
        path = HERE / "stops.json"
        records = collect()
        if path.exists():
            assert read(path) == records
        else:
            save(path, records)
