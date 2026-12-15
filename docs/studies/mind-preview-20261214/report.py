"""Read original receipts and recompute route outcomes. Exclude the replayed prefix from new spend."""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "mind-delivery-20261214"))
from analyze import targets
from evidence import trial_record
from replay import read, sha

ROOT = HERE.parents[2] / ".validation/fh19"
SPEC = read(HERE / "protocol.json")
ARMS = ("self", "notes")


def usage(rows):
    return {k: sum(row.get("tokens", {}).get(k, 0) for row in rows)
            for k in ("prompt_tokens", "completion_tokens")}


def sample(name, arm, lock):
    folder = ROOT / "live" / arm / name
    conditions = dict(frozen=lock["source"], cases_sha=read(ROOT / "conditions.json")["book"],
                      model=SPEC["model"], limits=SPEC["limits"])
    item = trial_record(ROOT / "live", name, arm, conditions=conditions)
    info = read(folder / "generation.json")
    audit = read(folder / "audit.json")
    prompt = read(folder / "input.json")
    job = read(folder / "job.json")
    assert prompt["notes"] is job["game_mind_preview_guidance"] is (arm == "notes")
    assert not job["game_mind_art_guidance"] and item["mind_active"] and not item["starter"]
    assert prompt["common"] == read(ROOT / "probe" / arm / name / "input.json")["common"]
    assert info["model"] == SPEC["model"] and len(audit["gates"]) == 11
    assert info["free_creation"]["preview"]["revision"] == prompt["common"]["revision"]
    assert item["requests"] <= SPEC["limits"]["max_requests"]
    assert sum(item["usage"].values()) <= SPEC["limits"]["max_run_tokens"]
    calls = read(folder / "calls.json")
    archived = calls[:audit["archive"]]
    sent = calls[len(archived):]
    assert all(c["kind"] == "archive" for c in archived) and all(c["kind"] == "model" for c in sent)
    assert len(calls) == item["requests"] and len(sent) == audit["model"]
    assert [s["sha256"] for s in sent[0]["images"]] == prompt["common"]["images"]
    assert sent[0]["maker"] and usage(calls) == item["usage"]
    makers = [c for c in sent if c["maker"]]
    assert all(s["original"] for s in sent[0]["images"])
    probe = ROOT / "probe" / arm / name
    seed = read(probe / "generation.json")
    assert seed["final_revision"] == prompt["common"]["revision"]
    initial = probe / seed["game"]
    final = folder / info["game"]
    assert initial.resolve().is_relative_to(probe.resolve()) and final.resolve().is_relative_to(folder.resolve())
    paths = {p.relative_to(base) for base in (initial, final)
             for p in (base / "assets").rglob("*.svg") if p.is_file()}
    artwork = {key.as_posix(): {label: sha(base / key) if (base / key).is_file() else None
                               for label, base in (("before", initial), ("after", final))}
               for key in sorted(paths)}
    item.update(
        input_hash=prompt["full"], common=prompt["common"], svg=artwork,
        prefix_requests=len(archived), prefix_usage=usage(archived),
        new_requests=len(sent), new_usage=usage(sent), usage_complete=info.get("usage_complete", False),
        maker_requests=len(makers), maker_widths=sorted({s["width"] for c in makers
                                                        for s in c["images"] if s["original"]}),
        maker_edits=sum(t in ("edit_file", "write_file") for c in makers for t in c.get("tools", [])),
        service_errors=[{k:c[k] for k in ("status", "code", "error") if k in c} for c in sent if c.get("error")],
    )
    return item


def collect(partial=False):
    lock = read(ROOT / "paired.json")
    assert lock["driver"] == sha(HERE / "compare.py")
    trials = {}
    for name in SPEC["cases"]:
        rows = {"votes": []}
        for arm in ARMS:
            if partial and not (ROOT / "live" / arm / name / "audit.json").exists():
                continue
            item = rows[arm] = sample(name, arm, lock)
            if not partial:
                assert set(item["routes"]) == targets(name)
                if name == "keys1":
                    assert set(item["timing"]) == targets(name)
        if all(arm in rows for arm in ARMS):
            a, b = [rows[arm] for arm in ARMS]
            assert all(a[k] == b[k] for k in ("common", "prefix_requests", "prefix_usage"))
            assert a["input_hash"] != b["input_hash"]
        trials[name] = rows

    # These are archived full builds, separately rechecked. Never pool their original generation costs.
    for name in SPEC["cases"]:
        if partial and not (ROOT / "reference/codex" / name / "result.json").exists():
            continue
        reference = trial_record(ROOT / "reference", name, "codex")
        assert reference["receipt"] == sha(ROOT.parent / "rj17/codex" / name / "result.json")
        if not partial:
            assert set(reference["routes"]) == targets(name)
            if name == "keys1":
                assert set(reference["timing"]) == targets(name)
        trials[name]["codex"] = reference
    totals = {}
    for arm in (*ARMS, "codex"):
        games = [p[arm] for p in trials.values() if arm in p]
        totals[arm] = dict(games=len(games))
        if arm in ARMS:
            totals[arm].update(delivered=sum(g["provider_complete"] for g in games),
                               new_requests=sum(g["new_requests"] for g in games),
                               new_tokens=sum(sum(g["new_usage"].values()) for g in games),
                               complete_usage=all(g["usage_complete"] for g in games),
                               seconds=round(sum(g["seconds"] for g in games), 2),
                               pages=sum(g["pages"] for g in games))
        for mode in ("routes", "timing"):
            tests = [r for g in games for r in g.get(mode, {}).values()]
            totals[arm][mode] = dict(n=len(tests), passed=sum(t["passed"] for t in tests),
                                     recovered=sum(bool(t["previous"]) for t in tests))
    return dict(study=HERE.name, protocol_sha=sha(HERE / "protocol.json"), lock=lock,
                totals=totals, trials=trials)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--partial", action="store_true")
    args = parser.parse_args()
    result = collect(args.partial)
    for name, pair in result["trials"].items():
        for arm in (*ARMS, "codex"):
            if arm in pair:
                row = pair[arm]
                print(name, arm, row["status"], row.get("new_requests"), sum(row.get("new_usage", {}).values()),
                      row.get("maker_widths"), row["pages"], len(row["routes"]),
                      [k for k,r in row["routes"].items() if not r["passed"]])
    print(json.dumps(result["totals"], ensure_ascii=False))
    path = ROOT / ("rolling.json" if args.partial else "evidence.json")
    path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
