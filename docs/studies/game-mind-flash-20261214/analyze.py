"""Offline descriptive statistics. No API access or third-party libraries."""
from pathlib import Path
from hashlib import sha256
import argparse
import json

HERE = Path(__file__).resolve().parent
CASES = ("light", "bell", "parcel", "garden")
ARMS = ("codex", "current", "mind", "compact")


def verify(data):
    """Validate the extracted study bundle, original game trees and portable copies."""
    root = HERE.parent
    files = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    for name, digest in files.items():
        path = (root / name).resolve()
        if not path.is_relative_to(root) or sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(name)
    for arm, games in data["arms"].items():
        for name, game in games.items():
            base = f"original/{arm}/{name}/"
            revision = sha256()
            for path in sorted(p for p in files if p.startswith(base)):
                revision.update(path[len(base):].encode("utf-8") + b"\0")
                revision.update(bytes.fromhex(files[path]))
            if revision.hexdigest() != game["revision"]:
                raise ValueError(f"Source mismatch in {base}")
            if files.get(f"portable/{arm}/{name}/index.html") != game.get("offline_sha256"):
                raise ValueError(f"Portable copy mismatch in {base}")
            audit = root / "counts" / arm / (name + ".json")
            calls = json.loads(audit.read_text(encoding="utf-8"))
            first = next((i for i, r in enumerate(calls, 1) if r["writes"]), None)
            before = sum(r["input"] + r["output"] for r in calls[:first - 1 if first else None])
            if (first != game["first_write_request"] or before != game["prewrite_tokens"]
                    or len(calls) != game["requests"]
                    or any(sum(r[k] for r in calls) != game[k] for k in ("read_file", "input", "output"))):
                raise ValueError(f"Request count mismatch in {base}")
    gallery = json.loads((HERE / "gallery-check.json").read_text(encoding="utf-8"))
    if (files["index.html"] != gallery["sha"] or gallery["errors"] or gallery["blocked"]
            or len(gallery["rows"]) != 15):
        raise ValueError("Gallery check failed")


def summarize(data):
    result = {}
    for arm in ARMS:
        games = data["arms"][arm]
        if set(games) != set(CASES):
            raise ValueError(f"Missing trial in {arm}")

        def total(k):
            return sum(g[k] for g in games.values())

        loops = []
        for title, game in games.items():
            if game["mind_seen"] != (arm in {"mind", "compact"}):
                raise ValueError(f"Condition mismatch in {arm}/{title}")
            if set(game["tests"]) != {"desktop", "mobile"} or game["requests"] > data["limits"]["max_requests"]:
                raise ValueError(f"Incomplete evidence in {arm}/{title}")
            if all(test == "loop" for test in game["tests"].values()):
                loops.append(title)
        tokens = total("input") + total("output")
        result[arm] = dict(
            loops=loops, model_requests=total("requests"), seconds=round(total("seconds"), 2),
            browser_pages=total("pages"), model_read_file_calls=total("read_file"),
            write_attempt_at=[games[c]["first_write_request"] for c in CASES],
            input=total("input"), cached=total("cached"), output=total("output"),
            raw_tokens=tokens, prewrite_tokens=total("prewrite_tokens"),
            prewrite_pct=round(100 * total("prewrite_tokens") / tokens, 2),
            received_world=total("world_seen"), observed_links_in_run=total("world_observations"))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="Check files in the extracted offline bundle")
    data = json.loads((HERE / "evidence.json").read_text(encoding="utf-8"))
    if parser.parse_args().verify:
        verify(data)
    print(json.dumps(summarize(data), indent=2))
