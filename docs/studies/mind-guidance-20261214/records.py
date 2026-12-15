"""Rebuild de-identified numerical evidence from the two frozen GameMind arms."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from generate import ARMS, BROWSER, DATA, NAMES, SPEC, digest, job, paired, read, request_audit, sha, write
from evaluate import PREVIEW, final_pair, load_runtime, preview_frames, preview_pair


def verified_frames(folder, generation, calls):
    """Match exact bytes seen by a successful maker response against archived screenshots."""
    archive = set()
    root = (folder / generation["game"]).parent / "runtime/playtests"
    for report in root.glob("*/report.json"):
        raw = read(report)
        if raw.get("run_id") != generation["run_id"]:
            continue
        for shot in raw["screenshots"]:
            for frame in ([shot] if not shot.get("sequence") else [shot.get("before"), *shot["sequence"]]):
                if not frame:
                    continue
                file = report.parent / frame["file"]
                assert file.resolve().is_relative_to(report.parent.resolve())
                assert sha(file.read_bytes()) == frame["sha256"]
                archive.add((frame["sha256"], frame["width"], frame["height"]))
    dimensions, seen, first, requests, derivatives = Counter(), set(), None, 0, 0
    for i, row in enumerate(calls):
        if not row["maker"] or not row.get("tokens") or not row["images"]:
            continue
        assert len(row["images"]) <= 4
        requests += 1
        for frame in row["images"]:
            if not frame["original"]:
                derivatives += 1
                continue
            key = (frame["sha256"], frame["width"], frame["height"])
            assert key in archive
            if not first:
                first = i + 1
            if key not in seen:
                dimensions[f"{key[1]}x{key[2]}"] += 1
                seen.add(key)
    return dict(first=first, distinct=len(seen), sizes=dict(dimensions),
                maker_requests=requests, other_images=derivatives, hashes=sorted({x[0] for x in seen}))


def sample(root, folder, arm, name, fixed, condition):
    import evidence

    if not (folder / "audit.json").exists():
        return None
    info = read(folder / "generation.json")
    assert read(folder / "job.json") == job(name, arm, fixed["source"], BROWSER)
    audit = read(folder / "audit.json")
    assert audit == request_audit(read(folder / "opening.json"), folder, name, arm, info)
    calls = read(folder / "calls.json")
    assert len(calls) <= info["requests"] <= SPEC["limits"]["max_requests"]
    assert calls[0]["maker"] and calls[0]["art"] == [arm == "guided"] * 3
    assert not calls[0]["images"] and not calls[0]["review"]
    # No automatic guidance may appear on a later turn of the no-guidance arm.
    if arm == "free":
        assert all(not any(r["art"]) for r in calls if r["maker"])
    row = evidence.trial_record(root, name, arm, conditions=condition)
    assert row["mind_active"] and row["start_kind"] == "original"
    row["audit"] = audit
    row["frames"] = verified_frames(folder, info, calls)
    row["request_outcomes"] = dict(Counter(r["status"] for r in read(folder / "requests.json")))
    row["usage_complete"] = info["usage_complete"]
    row["maker_turns"] = sum(bool(c["maker"]) for c in calls)
    row["review_seen"] = any(c.get("review") and "tokens" in c for c in calls if c["maker"])
    row["external_reviews"] = sum(bool(not r["maker"] and r["images"]) for r in calls)
    try:
        _, early = preview_frames(folder)
        row["preview_frames"] = [sha(p) for p in early]
    except FileNotFoundError:
        row["preview_frames"] = []
    return row


def failures(root, name, folder):
    path = root / folder / name / "errors.json"
    return read(path) if path.exists() else []


def extract(root):
    _, judge = load_runtime(root, False)
    import evidence
    from study_usage import ledger

    fixed = read(root / "conditions.json")
    condition = dict(cases_sha=fixed["book"], model=SPEC["model"], temperature=SPEC["temperature"],
                     frozen=fixed["source"], limits=SPEC["limits"])
    result = dict(conditions={arm: dict(condition, game_mind_art_guidance=arm == "guided") for arm in ARMS},
                  cases=fixed["book"], visual=fixed["assessments"], preview=sha(PREVIEW.read_bytes()),
                  design=fixed, trials={}, early={}, missing={}, errors={})
    result["generation_ledger"] = ledger(root, ARMS, NAMES)
    for name in NAMES:
        pair = {}
        for arm in ARMS:
            folder = root / arm / name
            row = sample(root, folder, arm, name, fixed, condition)
            if row:
                pair[arm] = row
        if not pair:
            continue
        if len(pair) == 2:
            paired(*(pair[arm]["audit"] for arm in ARMS))
            if not all(pair[a]["preview_frames"] for a in ARMS):
                result["missing"].setdefault(name, {})["early"] = [a for a in ARMS if not pair[a]["preview_frames"]]
            if all(len(pair[a].get("routes", {})) for a in ARMS):
                labels = judge.SPEC["timed_labels" if "times" in judge.CASES[name[:-1]] else "labels"]
                missing = {}
                for arm in ARMS:
                    for width in (390, 1440):
                        trial = root / arm / name / "proof" / f"{width}-0"
                        if not (trial / "checks.json").is_file():
                            continue
                        rec, _ = judge.evidence_for(trial)
                        absent = [x for x in labels if x not in rec["attempts"][rec["measured"]]["frames"]]
                        if absent:
                            missing[f"{arm}-{width}"] = absent
                if missing:
                    result["missing"].setdefault(name, {})["review"] = missing
        for key in ("review", "early"):
            if failures_list := failures(root, name, key):
                result["errors"].setdefault(name, {})[key] = failures_list
        pair["votes"] = evidence.verdicts(root, name, prepare_pair=final_pair)
        result["early"][name] = evidence.verdicts(root, name, prepare_pair=preview_pair, folder="early")
        result["trials"][name] = pair
    assert not judge.UNSAFE.search(json.dumps(result, ensure_ascii=False))
    return result


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Use normal Python without -O")
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=DATA)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--verify", type=Path)
    args = parser.parse_args()
    result = extract(args.root.resolve())
    if args.verify:
        assert result == read(args.verify)
    if args.output:
        write(args.output, result, replace=True)
    for key in ARMS:
        values = [v[key] for v in result["trials"].values() if key in v]
        print(key, len(values), "completed", sum(x["provider_complete"] for x in values),
              "original frames", sum(v["frames"]["distinct"] for v in values))
