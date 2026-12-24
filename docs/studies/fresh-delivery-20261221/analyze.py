"""Count the first attempts. --collect requires the local runs, otherwise just recompute totals."""
import json
import sys
from pathlib import Path

STUDY = Path(__file__).resolve().parent
sys.path.insert(0, str(STUDY))
from freeze import WORK, read, sha

BOOK = read(STUDY / "cases.json")
SUITE = read(STUDY / "routes.json")["routes"]
ARMS = ("before", "after")


def lines(path):
    return [json.loads(row) for row in path.read_bytes().splitlines() if row]


def replay(case, arm, revision, tag):
    from verify import checks

    output = WORK / tag / case / arm
    data = read(output / "results.json")
    expected = {f"{device}/{name}" for device in ("desktop", "mobile") for name in SUITE[case]}
    assert data["revision"] == revision and set(data["rows"]) == expected
    rows = {}
    for key, result in data["rows"].items():
        device, route = key.split("/")
        folder = output / key
        report = read(folder / "observations.json")
        assert report["device"] == device
        if tag == "recheck":
            steps = report["steps"]
            report["steps"] = [dict(steps[i], observation=steps[i+1].get("observation"))
                               for i in range(0, len(steps)-1, 2)]
        assert checks(case, route, device, report) == result
        assert all((folder / frame["file"]).is_file() for frame in report["screenshots"])
        rows[key] = [result["passed"], result["total"], result["ok"]]
    assert all(v[2] for v in rows.values()) == data["ok"]
    return dict(ok=data["ok"], rows=rows)


def collect_job(job):
    from ruojing.playtest_assets import source_revision

    case, arm = job["case"], job["arm"]
    folder = WORK / "runs" / case / arm
    assert sha(folder / "job.json") == job["sha256"] == read(folder / "attempt.json")["job"]
    spec = read(folder / "job.json")
    g = read(folder / "generation.json")
    assert g["model"] == spec["model"] and (g["case"], g["arm"]) == (case, arm)
    assert all(spec[k] == v for k, v in BOOK["limits"].items())
    game = (folder / g["game"]).resolve()
    assert game.is_relative_to(folder) and source_revision(game) == g["final"]
    run = read(game.parent / "runs" / (g["run_id"] + ".json"))
    task, = run["tasks"]
    budget = run["token_budget"]
    assert run["prompt"] == spec["prompt"] == BOOK["cases"][case]["task"] + BOOK["common"]
    assert g["budget"] == budget["limit"] == BOOK["limits"]["max_run_tokens"]
    assert (budget["verification_reserve"], budget["repair_reserve"], budget["reserved"]) == (40000, 30000, 0)
    if g["termination"] == "build_budget":
        assert task["error"].startswith("验证阶段额度不足")
    assert g["usage_complete"] and g["responses"] == g["calls"] <= BOOK["limits"]["max_requests"]
    raw = lines(folder / "requests.jsonl")
    inputs = [r for r in raw if r["event"] == "request"]
    usage = [r for r in raw if r["event"] == "usage"]
    numbers = list(range(1, g["calls"] + 1))
    assert [r["number"] for r in inputs] == [r["request_number"] for r in usage] == numbers
    assert [r["number"] for r in raw if r["event"] == "response"] == numbers
    assert all(r["network_attempts"] == 1 and r["status"] == "completed" for r in usage)
    assert all(sum(r[key] for r in usage) == val for key, val in g["usage"].items())
    assert sum(g["usage"].values()) == budget["used"] == sum(budget["phase_used"].values())
    log, = (game.parent / "runtime/rollouts").glob("*/*.jsonl")
    rows = [r["data"] for r in lines(log) if r["type"] == "tool.completed"]
    edits = []
    tries = []
    for r in rows:
        step = r["key"].partition(":")[0]
        if not step.isdigit():
            continue
        call = r["call"]
        if call["name"] in ("write_file", "edit_file", "patch_files"):
            path = json.loads(call["arguments"]).get("path")
            edits.append((int(step), path, r["ok"]))
        elif call["name"] == "play_game":
            tries.append([int(step), r["ok"]])
    assert all(p in ("index.html", "style.css", "src/main.js", "tuning.json") or p.startswith("assets/")
               for _, p, _ in edits)
    diag = task["diagnostics"]
    def first(path, success):
        return min((i for i, p, ok in edits if p == path and (ok or not success)), default=None)
    result = dict(status=g["status"], stop=run.get("pause_reason") or g["termination"], verified=g["accepted"],
                  initial=g["initial"], final=g["final"], profile=g["profile"], first_input=usage[0]["prompt_tokens"],
                  calls=len(usage), seconds=g["seconds"], first_entry_try=first("index.html", False),
                  first_entry=first("index.html", True), first_script=first("src/main.js", True),
                  focus=(diag.get("opening_progress") or {}).get("reads"), play_calls=tries,
                  preview=bool(diag.get("mind_preview")), review_denials=sum(
                      r["call"]["name"] == "review_playtest" and not r["ok"] for r in rows),
                  raw=budget["used"], remaining=budget["remaining"], phase_used=budget["phase_used"],
                  input=g["usage"]["prompt_tokens"], output=g["usage"]["completion_tokens"],
                  usage=[[r["prompt_tokens"], r["completion_tokens"], r.get("cached_tokens")] for r in usage],
                  trial_checks=[[p["device"], p["ok"], len(p["checks"])] for p in task.get("playtests", [])],
                  audit=replay(case, arm, g["final"], "audit"))
    if case == "wind":
        result["recheck"] = replay(case, arm, g["final"], "recheck")
    return result


def collect():
    sys.path.insert(0, str(WORK / "after" / "core"))
    from ruojing.web_quality_benchmark import source_hash
    from verify import MANIFEST
    for key in ARMS:
        assert MANIFEST["sources"][key] == source_hash(WORK / key)
    assert all(sha(STUDY / name) == digest for name, digest in MANIFEST["files"].items())
    rows = {}
    for job in MANIFEST["jobs"]:
        case, arm = job["case"], job["arm"]
        spec = read(WORK / "runs" / case / arm / "job.json")
        assert spec["model"] == MANIFEST["model"] and spec["source"] == MANIFEST["sources"][arm]
        assert case + "/" + arm not in rows
        rows[case + "/" + arm] = collect_job(job)
    return dict(model=MANIFEST["model"], sources=MANIFEST["sources"], plan=MANIFEST["files"],
                verifier=sha(STUDY / "verify.py"), frozen=sha(WORK / "frozen.json"), samples=rows)


def summarize(data):
    rows = data["samples"]
    assert set(rows) == {case + "/" + arm for case in SUITE for arm in ARMS}
    for name, digest in data["plan"].items():
        assert sha(STUDY / name) == digest, name
    assert sha(STUDY / "verify.py") == data["verifier"]
    for case in SUITE:
        assert rows[case + "/before"]["initial"] == rows[case + "/after"]["initial"]
    for arm in ARMS:
        samples = [rows[case + "/" + arm] for case in SUITE]
        for case, item in zip(SUITE, samples, strict=True):
            assert item["profile"] == BOOK["cases"][case]["profile"]
            assert item["calls"] == len(item["usage"]) <= BOOK["limits"]["max_requests"]
            assert item["first_input"] == item["usage"][0][0]
            assert item["input"] == sum(a for a, b, _ in item["usage"])
            assert item["output"] == sum(b for a, b, _ in item["usage"])
            assert item["raw"] == item["input"] + item["output"] == sum(item["phase_used"].values())
            assert item["remaining"] + item["raw"] == BOOK["limits"]["max_run_tokens"]
            assert ("recheck" in item) == (case == "wind")
            for group in ("audit", "recheck") if case == "wind" else ("audit",):
                routes = item[group]["rows"]
                assert set(routes) == {f"{d}/{r}" for d in ("desktop", "mobile") for r in SUITE[case]}
                for key, (passed, total, ok) in routes.items():
                    moves = SUITE[case][key.split("/")[1]]
                    assert 0 <= passed <= total == sum(len(move["state"]) for move in moves)
                    assert not ok or passed == total
                assert all(ok for _, _, ok in routes.values()) == item[group]["ok"]
        original = [r for r in samples if r["profile"] != "incremental"]
        routes = [ok for s in samples for _, _, ok in s["audit"]["rows"].values()]
        print(arm, {k: sum(s[k] for s in samples) for k in ("raw", "input", "output", "calls", "verified")},
              "seconds", round(sum(s["seconds"] for s in samples), 2),
              "new project first input", sum(s["first_input"] for s in original),
              "strict routes", f"{sum(routes)}/{len(routes)}",
              "audit", sum(s["audit"]["ok"] for s in samples),
              "with waits", sum(s.get("recheck", s["audit"])["ok"] for s in samples))


if __name__ == "__main__":
    path = STUDY / "evidence.json"
    if sys.argv[1:] == ["--collect"]:
        data = collect()
        summarize(data)
        if path.exists():
            assert read(path) == data
        else:
            path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf8", newline="\n")
    else:
        summarize(read(path))
