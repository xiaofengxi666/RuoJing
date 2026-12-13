"""Replay the local polish analysis on archived decision-probe.py reports. No models or browser."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "core"))

from ruojing.playtest_polish import polish_card


def read(folder, path):
    return json.loads((folder / path).read_text(encoding="utf-8"))


def compare(folder, device, before, after, revision):
    previous = read(folder, f"{before}/{device}/report.json")
    current = read(folder, f"{after}/{device}/report.json")
    previous.update(id=before, revision=revision)
    card = polish_card(current, previous)
    if not card or "comparison" not in card:
        raise ValueError(f"Not a usable comparison: {device} {after}")
    return card, (polish_card(previous) or {}).get("focus", {})


def lake(folder, summary):
    feedback = summary["feedback"]
    original = feedback["source"]
    results = Counter()
    shifts = []
    loss = None
    for route in summary["lake"][original]["routes"]:
        for device in summary["devices"]:
            card, previous = compare(folder, device, f"{original}-{route}", f"feedback-{route}",
                                     summary["lake"][original]["revision"])
            results[card["comparison"]["status"]] += 1
            focus = card.get("focus") or {}
            if focus.get("kind") == "hud_shift":
                shifts.append(dict(device=device, route=route, step=focus["step"], y=focus["y"], frames=focus["frames"]))
            if route == "RDRU" and device == "mobile":
                loss = dict(before=previous.get("hud_before"), after=previous.get("hud_after"),
                            edited=focus.get("hud_after"), frames=previous.get("frames"))
    return dict(revision=feedback["revision"], comparisons=results, hud_shifts=shifts, mobile_loss=loss)


def wind(folder, summary):
    results = Counter()
    changed = []
    for plan in summary["wind"]["3"]["routes"]:
        for device in summary["devices"]:
            card, _ = compare(folder, device, f"wind-3-{plan}", f"wind-2-{plan}", summary["wind"]["3"]["revision"])
            trace = card["comparison"]
            results[trace["status"]] += 1
            if trace["status"] == "changed":
                changed.append(dict(plan=plan, device=device, step=trace["step"], field=trace["field"], values=trace["values"]))
    return dict(comparisons=results, changed=changed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--earlier", type=Path, help="Optional earlier HUD edit with wrapping on mobile")
    args = parser.parse_args()
    summary = read(args.archive, "summary.json")
    result = dict(scope="offline_observations_only", seed=summary["seed"], wind=wind(args.archive, summary))
    if summary.get("feedback"):
        result["lake"] = lake(args.archive, summary)
    if args.earlier:
        result["earlier_lake"] = lake(args.earlier, read(args.earlier, "summary.json"))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
