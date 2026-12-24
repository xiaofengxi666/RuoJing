"""Cross-check the first successful play, recorded flags and static hints. Offline only."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from compare import EXTRA, OLD, PAST, WORK, actions, lines, milestones, read, rollouts, save
from trial import freeze, validate


def details(case, row, directory):
    from ruojing.playtest_assets import source_revision
    from ruojing.runtime.play_hints import play_hints

    folder = directory / "runs" / case / "after"
    info = read(folder / "generation.json")
    game = (folder / info["game"]).resolve()
    assert game.is_relative_to(folder) and source_revision(game) == info["final"] == row["final"]
    run = read(game.parent / "runs" / (info["run_id"] + ".json"))
    task, = run["tasks"]
    entries, receipts = rollouts(game)
    requests = [r for r in lines(folder / "requests.jsonl") if r["event"] == "request"]
    assert len(entries) == len(requests) == row["calls"]
    events = actions(receipts)
    summary = milestones(events)
    for key in ("first_entry", "first_script"):
        assert row[key] == summary[key]
    play = summary["first_play"]
    if play:
        assert all(json.loads(e["session"])[-1] == "agent" for e in entries[:play])
        assert any(p["ok"] and p["revision"] == info["final"] for p in task["playtests"])
    summary.update(reads_before_play=sum(e["tool"].startswith("read_") and bool(e["turn"])
                                        and (not play or e["turn"] < play) for e in events),
                   through_first_play=sum(u[0] + u[1] for u in row["usage"][:play]) if play else None,
                   reasoning_tokens=sum(e["reply"]["usage"]["completion_tokens_details"]["reasoning_tokens"]
                                        for e in entries))
    if directory == OLD:
        assert not any(p.get("visual_review") for p in task.get("playtests", []))
        return summary

    assert read(folder / "home/settings.json")["llm"]["base_url"] == freeze.ORIGIN
    summary["visual"] = []
    reports = {p["id"]: p for p in task.get("playtests", [])}
    for receipt in receipts:
        if receipt["call"]["name"] != "review_playtest":
            continue
        evidence = reports[json.loads(receipt["call"]["arguments"])["evidence_id"]]
        saved = evidence.get("visual_review")
        summary["visual"].append(dict(device=evidence["device"], error=receipt.get("error_code"),
                                      saved=bool(saved), issues=[i["severity"] for i in saved["issues"]] if saved else []))
    tool_requests = [dict(request=n, estimate=q["estimate"]) for n, (e, q) in enumerate(zip(entries, requests), 1)
                     if json.loads(e["session"])[-1] == "tool"]
    summary["tool_requests"] = tool_requests
    assert len(tool_requests) == sum(v["saved"] for v in summary["visual"])
    assert summary["first_play"] == row["first_play"]
    hints = [q for q in requests if q["hints"]]
    if hints:
        candidates = {}
        for path in ("index.html", "src/main.js"):
            body = (game / path).read_text(encoding="utf8")
            assert any(r["ok"] and r["call"]["name"] == "write_file"
                       and json.loads(r["call"]["arguments"]).get("path") == path
                       and json.loads(r["call"]["arguments"]).get("content") == body for r in receipts)
            text = play_hints(body)
            if text and len(text) <= min(480, len(body) // 2):
                candidates[path] = text.splitlines()[2:]
        assert all(q["hints"] == len(candidates) for q in hints)
        summary["reconstructed_hints"] = candidates
    return summary


def collect():
    plan = validate()
    sys.path.insert(0, str(WORK / "after/core"))
    from ruojing.web_quality_benchmark import source_hash
    assert source_hash(WORK / "after") == source_hash(EXTRA / "after") == plan["sources"]["after"]
    current = read(HERE / "evidence.json")["samples"]
    results = {}
    for case, row in current.items():
        prior = details(case, PAST["samples"][case], OLD)
        new = details(case, row, EXTRA if case == "wind" else WORK)
        results[case] = dict(previous=prior, current=new)
        print(case, prior["first_play"], new["first_play"], new.get("reconstructed_hints"), new["visual"])
    return results


if __name__ == "__main__":
    records = collect()
    path = HERE / "details.json"
    if path.exists():
        assert read(path) == records
    else:
        save(path, records)
