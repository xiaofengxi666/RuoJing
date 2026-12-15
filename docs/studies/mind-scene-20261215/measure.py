"""Compare the same eight historical integration turns locally. No replayed text or images in the export."""
from copy import deepcopy
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import shutil

sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo import OUT, CHECK, replay, artifact
from verify import LIVE
from ruojing.game_production import production_results
from ruojing.runtime.draft_context import compact_delivery
from ruojing.runtime.mind_draft import draft_brief, fold_scaffold, handoff, defer_review
from ruojing.runtime.request_guards import fold_blocked_write_payloads
from ruojing.runtime.web_creation import fold_duplicate_reads


def checkpoints(project, run):
    records, history = {}, []
    files = list((project / "runtime/rollouts" / run["id"]).glob("*.jsonl"))
    assert len(files) == 1
    for line in files[0].read_bytes().splitlines():
        item = json.loads(line)
        if item["type"] != "checkpoint":
            continue
        entry = item["data"]
        history = history[:entry["base"]] + entry["tail"]
        if entry["execution"].get("phase") == "sample":
            records[1+len(entry["result"].get("model_calls", []))] = history
    return records


def size(messages):
    chars = sum(len(m["content"]) for m in messages if isinstance(m.get("content"), str))
    args = sum(len(c["function"]["arguments"]) for m in messages for c in m.get("tool_calls", ()))
    return dict(chars=chars+args, images=sum(len(m.get("_images", ())) for m in messages))


def dummy(run, revision):
    services = SimpleNamespace(storage=SimpleNamespace(game_revision=lambda _:revision), redact=lambda x:x)
    ctx = SimpleNamespace(services=services, state=dict(acceptance=run["acceptance"],
                          game_production=run["game_production"]), project_id="local", run_id=run["id"],
                          emit=lambda *_:None)
    return SimpleNamespace(ctx=ctx, execution=dict(mind_opening=True, mind_drafting=True, step=8),
                           result=SimpleNamespace(diagnostics={}), _history=[], _has_steering=lambda **_:False)


def measure(run, root, calls, draft):
    records = checkpoints(root, run)
    helper = dummy(run,draft["revision"])
    handoff(helper, "maker")
    delivery = helper._history[0]["content"]
    rows = []
    for number in [9,10,11,12,13,14,17,18]:
        history = records[number]
        assert calls[number-1]["tools"] and len(history[-1].get("tool_calls", ())) == 0
        base, _ = fold_blocked_write_payloads(fold_scaffold(history), elide_superseded_writes=True)
        base, _ = fold_duplicate_reads(base)
        assert size(base)["images"] == len(calls[number-1]["images"])
        variant = deepcopy(base)
        system = variant[0]["content"]
        start = system.index("# GameMind 自主起稿")
        stop = system.index("\n\n#",start)
        opening = draft_brief(run["game_production"])
        variant[0]["content"] = system[:start]+opening+system[stop:]
        assert variant[24]["content"].startswith("已进入 GameMind 交付阶段")
        variant[24]["content"] = delivery
        assert variant[1] == base[1]
        before = deepcopy(variant)
        after, parts = compact_delivery(variant, draft)
        assert variant == before and len(after) == len(before)
        assert [m.get("tool_call_id") for m in after] == [m.get("tool_call_id") for m in base]
        assert all(a.get("tool_calls")==b.get("tool_calls") for a,b in zip(after,base))
        assert all(a == b for a,b in zip(after,before) if b["role"]=="user" or b.get("_tool_receipt",{}).get("status")=="error")
        rows.append(dict(request=number, original=size(base), revised=size(after), reduced=parts))
    total = {kind:{k:sum(row[kind][k] for row in rows) for k in ("chars","images")} for kind in ("original","revised")}
    return dict(turns=rows, total=total, intro_delta_per_turn=len(opening)-(stop-start),
                integration_instruction_delta=len(delivery)-len(base[24]["content"]))


def review_test(run, final, task):
    """Recompute real, current-revision gate results with the review removed in memory."""
    results = []
    for round_no, record in enumerate(task["diagnostics"]["mind_delivery"]):
        revision = record["revision"]
        with TemporaryDirectory(dir=OUT) as temp:
            game = shutil.copytree(final, Path(temp) / "game")
            if round_no == 0:
                source = game / "playthrough.json"
                source.write_bytes(re.sub(rb'"rearm":\[.*?\],', b'', source.read_bytes(), count=1))
            assert replay.source_revision(game) == revision
            reports = []
            for summary in task["playtests"]:
                if summary["revision"] != revision:
                    continue
                file = final.parent / "runtime/playtests" / summary["id"] / "report.json"
                assert replay.sha(file) == summary["report_sha"]
                report = replay.read(file)
                assert report["revision"]==revision and report["run_id"]==run["id"] and report["ok"]
                for key in ("visual_review", "visual_review_history"):
                    report.pop(key,None)
                reports.append(report)
            assert len(reports)==2
            rows = production_results(game,run["game_production"],reports,revision)
            blocked = defer_review(dummy(run, revision), revision, rows)
            assert blocked == (round_no==0)
            pending = [r["id"] for r in rows if r["status"]!="passed"]
            assert "production_visual" in pending
            results.append(dict(revision=revision, failed=[r["id"] for r in rows if r["status"]=="failed"],
                                pending=pending, defer=blocked))
    return results


def main():
    final = artifact("new")
    g = replay.read(LIVE/"generation.json")
    run = replay.read(LIVE/g["run_file"])
    task = run["tasks"][0]
    calls = replay.read(LIVE/"calls.json")
    assert len(calls)==20 and sum(i["total"] for i in calls)==370534
    assert task["diagnostics"]["mind_draft"]["handoff_step"]==8
    turns = {"draft":range(1,9),"first_integration":range(9,15),"first_review":[15,16],
             "audio_repair":[17,18],"second_review":[19,20]}
    usage = {k:sum(calls[n-1]["total"] for n in indices) for k,indices in turns.items()}
    assert sum(usage.values())==370534
    measured=measure(run, final.parent, calls, task["diagnostics"]["mind_draft"])
    test=review_test(run,final,task)
    saved=dict(observed_tokens=usage, offline_only=True, replayed_maker_context=measured, review_order=test)
    replay.save(OUT/"measure.json", saved)
    print(usage, measured["total"], [i["failed"] for i in test])


if __name__=="__main__":
    main()
