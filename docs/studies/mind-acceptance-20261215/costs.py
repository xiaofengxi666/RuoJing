"""Split fully metered pairs at the first play_game call recorded by each runner."""
import argparse
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "mind-delivery-20261214"))
from analyze import ARMS, checks
from replay import DATA, read, save, sha
from study_usage import ledger


def measure():
    archive = read(DATA / "rolling.json")
    checks(archive, partial=True)
    active = {name: pair for name, pair in archive["trials"].items() if all(a in pair for a in ARMS)
              and pair["mind"]["mind_active"]}
    logs = ledger(DATA, ARMS, active)
    result = {}
    for name, pair in active.items():
        if not all(logs[arm]["jobs"][name]["usage_complete"] for arm in ARMS):
            continue
        row = {}
        for arm in ARMS:
            file = DATA / arm / name / ("generation.json" if arm == "mind" else "result.json")
            assert sha(file) == pair[arm]["receipt"]
            meta = read(file)
            assert meta["usage"] == logs[arm]["jobs"][name]["usage"] == pair[arm]["usage"]
            before = meta["first_play_game"]["total"] if arm == "mind" else meta["first"]["tokens"]
            total = sum(meta["usage"].values())
            assert before == pair[arm]["first_play_tokens"] and 0 < before < total
            row[arm] = dict(before=before, after=total-before, total=total)
        chat = DATA / "mind" / name / "calls.json"
        calls = read(chat)
        assert len(calls) == pair["mind"]["requests"]
        split = dict(before=0, tools_before_vision_review=0, images_without_tools=0, tools_after_vision_review=0)
        reviews = 0
        for call in calls:
            tokens = sum(call["tokens"].values())
            if split["before"] < row["mind"]["before"]:
                assert not call["vision"] and call["tools"]
                split["before"] += tokens
            elif call["tools"]:
                split["tools_after_vision_review" if reviews else "tools_before_vision_review"] += tokens
            else:
                assert call["vision"] and not call["calls"]
                split["images_without_tools"] += tokens
                reviews += 1
        assert split["before"] == row["mind"]["before"] and sum(split.values()) == row["mind"]["total"]
        result[name] = dict(**row, split=split, images_without_tools_requests=reviews, calls_sha=sha(chat))
    totals = {arm: {key: sum(row[arm][key] for row in result.values()) for key in next(iter(result.values()))[arm]}
              for arm in (*ARMS, "split")}
    receipts = read(HERE / "evidence.json")["historical_costs"]["active_tokens"]
    assert len(result) == receipts["n"] and all(totals[arm]["total"] == receipts[arm]["total"] for arm in ARMS)
    gaps = {k: totals["mind"][k] - totals["codex"][k] for k in totals["mind"]}
    # Check whether a single unusually expensive run drives the aggregate.
    omitted = {}
    higher_after = 0
    for name, row in result.items():
        delta = {k: row["mind"][k] - row["codex"][k] for k in gaps}
        higher_after += delta["after"] > 0
        omitted[name] = round((gaps["after"] - delta["after"]) / (gaps["total"] - delta["total"]), 5)
    return dict(pairs=len(result), totals=totals, difference=gaps,
                after_share_of_difference=round(gaps["after"]/gaps["total"], 5),
                more_tokens_after_first_play=higher_after, after_share_excluding_pair=omitted,
                images_without_tools_requests=sum(r["images_without_tools_requests"] for r in result.values()),
                trials=result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    stats = measure()
    if args.save:
        save(HERE / "costs.json", stats)
    else:
        assert stats == read(HERE / "costs.json")
    print({k: v for k, v in stats.items() if k != "trials"})
