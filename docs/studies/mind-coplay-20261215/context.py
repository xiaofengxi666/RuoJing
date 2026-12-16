"""Measure one repeat of the opening preview per game without calling a model."""
import argparse
import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check import ARCHIVE, GAMES, choices, original, read, save, source_revision
from ruojing.runtime.draft_context import compact_opening
from ruojing.runtime.native_images import REFS_KEY


def measure(name):
    # Only the first eligible sampling checkpoint. Multiple journal checkpoints
    # in one turn do not establish multiple model requests.
    journal, = (ARCHIVE / "mind" / name).glob("home/projects/*/runtime/rollouts/*/*.jsonl")
    digest = choices.sha(journal)
    history, first, run = [], None, None
    with journal.open(encoding="utf-8") as stream:
        for line in stream:
            record = json.loads(line)
            data = record["data"]
            if record["type"] == "header":
                run = data["run_id"]
            if record["type"] != "checkpoint":
                continue
            history = history[:data["base"]] + data["tail"]
            diag = data["result"].get("diagnostics", {})
            info = data["execution"]
            if not diag.get("mind_preview") or info["phase"] != "sample" or info.get("steering_seen"):
                continue
            i, = [n for n, msg in enumerate(history) if msg.get("tool_call_id") == "rj_mind_preview"]
            ctx = SimpleNamespace(run_id=run, state=data["state"])
            out, saved = compact_opening(history, ctx, diag, info["step"])
            if not saved:
                assert out == history
                if info["step"] == diag.get("free_preview", {}).get("step"):
                    first = history[i]
                continue
            assert first and first == history[i] and first.get(REFS_KEY)
            assert out[:i] == history[:i] and out[i+1:] == history[i+1:]
            before, after = first["content"], out[i]["content"]
            raw, reduced = json.loads(before), json.loads(after)
            assert raw["screenshots"] and not reduced.get("screenshots") and not out[i].get(REFS_KEY)
            assert raw["last_observation"]["state"] == reduced["last_observation"]["state"]
            assert all(raw[k] == reduced[k] for k in ("id", "revision", "world_model", "checks", "page_budget"))
            assert len(before) - len(after) == saved["preview_chars"]
            assert len(first[REFS_KEY]) == saved["preview_images"] and digest == choices.sha(journal)
            return dict(journal_sha256=digest, step=info["step"], before_chars=len(before),
                        after_chars=len(after), omitted_image_refs=saved["preview_images"])
    raise AssertionError(f"No eligible automatic preview for {name}")


def main():
    if not __debug__:
        raise RuntimeError("Assertions required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("routes", type=Path)
    parser.add_argument("ui", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    summary = read(args.routes / "summary.json")
    comparisons = read(args.ui / "comparisons.json")
    assert set(comparisons) == set(summary["games"]) == set(GAMES)
    for name in GAMES:
        revisions = summary["revisions"][name]
        assert source_revision(original(name)) == revisions["original"]
        assert comparisons[name]["revision"] == revisions["copy"] == source_revision(args.routes / name)
        for key, row in summary["games"][name]["results"].items():
            assert not row["failed"] and row["passed"] == summary["games"][name]["routes"]
            assert row["sha"] == choices.sha(args.routes / f"{name}-{key}.jsonl")
    measured = {name: measure(name) for name in GAMES}
    totals = {k: sum(row[k] for row in measured.values()) for k in ("before_chars", "after_chars", "omitted_image_refs")}
    print(json.dumps(totals))
    report = dict(**summary, comparisons=comparisons, opening_preview=measured, preview_totals=totals)
    if args.out.exists():
        assert read(args.out) == report, "Choose a new path to save another run"
    else:
        save(args.out, report)


if __name__ == "__main__":
    main()
