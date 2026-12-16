"""Verify the feedback the web client puts in a draft, including the timing of a reversal."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
CHECK_JS = """
import {pathToFileURL} from 'node:url';
const {labDraft}=await import(pathToFileURL(process.argv[1]).href)
let source=''
process.stdin.setEncoding('utf8')
for await(const part of process.stdin) source+=part
process.stdout.write(JSON.stringify(JSON.parse(source).map(labDraft)))
"""
SWING = re.compile(r"第 (\d+) 步后，新路线 (\d+)，原路线 (\d+)。到第 (\d+) 步后新路线首次领先，(\d+) 比 (\d+)。")


def progression(folder, game, item, trial):
    path = folder / "home/projects" / item["pid"] / "runtime/playtests" / trial.id / "report.json"
    stages = []
    for index, row in enumerate(json.loads(path.read_bytes())["steps"], 1):
        if row["action"]["action"] not in ("touch", "key", "click"):
            continue
        score = row["observation"]["state"].get(game.metric)
        stages.append((index, score))
    return stages[-5:]


def validate_advice(result, summary, game, folder, item):
    text = result.suggestion
    match = SWING.search(text)
    if not summary["improved"]:
        assert match is None
        return
    idx = result.best_index
    stages = [progression(folder, game, item, result.trials[i]) for i in (0, idx, -1)]
    assert stages[-1] == stages[1]
    if not match:
        return
    before, after, _ = stages
    assert len(before) == len(after) == 5 and [a[0] for a in before] == [b[0] for b in after]
    assert before[-1][1] == result.trials[0].score and after[-1][1] == result.trials[idx].score
    original, changed = [summary["trials"][n]["played"] for n in (0, idx)]
    start = next(i for i, (x, y) in enumerate(zip(original, changed, strict=True)) if x != y)
    assert before[:start] == after[:start] and after[start][1] < before[start][1]
    lead = next(i for i in range(start + 1, 5) if before[i][1] < after[i][1])
    expected = [n for i in (start, lead) for n in (before[i][0], after[i][1], before[i][1])]
    assert list(map(int, match.groups())) == expected
    return dict(first_change=start + 1, first_lead=lead + 1, step_numbers=[n for n, _ in before],
                start=[v for _, v in before], candidate=[v for _, v in after])


def check(args):
    sys.path[:0] = [str(args.code.resolve() / "core"), str(HERE)]
    from ruojing import play_lab
    from all_starts import ARMS, DEVICES, LabRun, board, inspect, read, sha, versions

    assert Path(play_lab.__file__).resolve().is_relative_to(args.code.resolve() / "core")
    web = args.code / "web/src/play-lab.ts"
    game = board(args.game)
    manifest = read(args.work / "manifest.json")
    assert manifest["source"] == versions() and manifest["revision"] == game.revision
    record = read(args.audit) if args.audit else None
    if record:
        assert all(record[k] == v for k, v in manifest.items())
        assert set(record["starts"]) == set(game.starts)
    counters = {k: Counter() for k in ARMS}
    cases = {}
    results = []
    for start in [args.start] if args.start else game.starts:
        cases[start] = {}
        for device in DEVICES:
            case = args.work / (start + "-" + device)
            folder = case / ("run-" + str(read(case / "complete.json")["attempt"]))
            cases[start][device] = {}
            for arm in ARMS:
                item = read(folder / (arm + ".json"))
                run = LabRun.model_validate(item["run"])
                result, summary, _ = inspect(game, folder, item["pid"], run, device, start)
                assert item["summary"] == summary
                if record:
                    assert record["starts"][start][device][arm] == summary
                swing = validate_advice(result, summary, game, folder, item)
                entry = dict(suggestion=result.suggestion, status=result.status, best=summary["best"])
                if swing:
                    entry["changes"] = swing
                if summary["improved"]:
                    entry["route"] = summary["trials"][-1]["played"]
                counters[arm].update(dict(drafts=1, confirmed=int(summary["improved"]), reversal=int(bool(swing))))
                cases[start][device][arm] = entry
                results.append((result.model_dump(mode="json"), entry))
    # Node 24 imports the real .ts module. Preserve its output for hash checks only,
    # omitting session IDs, project locators and unneeded report content from the study.
    run = subprocess.run(["node", "--input-type=module", "-e", CHECK_JS, str(web.resolve())],
                         input=json.dumps([r for r, _ in results]).encode(), check=True, stdout=subprocess.PIPE)
    for (result, item), draft in zip(results, json.loads(run.stdout), strict=True):
        assert "待检查：" + item["suggestion"] in draft.splitlines()
        assert result["revision"] in draft and result["device"] in draft
        assert "探索预演不计入交付" in draft and "改版后重新实际试玩" in draft
        assert ("没有已复现的新路线" in draft) == (item["status"] != "confirmed")
        if item["status"] == "confirmed":
            assert "独立复跑" in draft and " → ".join(result["trials"][result["best_index"]]["actions"]) in draft
    if "12121" in cases:
        for device in DEVICES:
            sample = cases["12121"][device]["search"]
            assert sample["changes"] == dict(first_change=1, first_lead=2, step_numbers=[2, 4, 6, 8, 10],
                                             start=[1, 1, 3, 3, 4], candidate=[0, 5, 5, 9, 10])
            print(sample["suggestion"])
    out = dict(scope="Rebuilt from measured traces. Web labDraft checked offline. No messages or API calls.",
               **manifest, frontend_sha=sha(web), audit_sha=sha(args.audit) if args.audit else None,
               counts=counters, cases=cases)
    print(counters)
    with args.output.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(out, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("game", choices=["cloud", "new3", "new4", "focus14"])
    parser.add_argument("work", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--code", type=Path, default=ROOT)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--start")
    mode.add_argument("--audit", type=Path)
    options = parser.parse_args()
    if not __debug__ or options.output.exists():
        parser.error("Enable assertions and choose a new file")
    check(options)
