"""Separate observed usage from the later offline re-evaluation of page-limit handoff."""
from copy import deepcopy
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from validate_new import CHECK, DATA, LIVE, generated, replay
from measure import checkpoints, dummy, size, compact_delivery, handoff, fold_scaffold, fold_blocked_write_payloads, fold_duplicate_reads


def analyze():
    final,job,run=generated()
    calls=replay.read(LIVE/"calls.json")
    wire=replay.read(LIVE/"wire.json")
    assert job["model"]=="gpt-6.3-astra" and len(calls)==len(wire)==job["requests"]==15
    assert all(r["total"]==sum(r["tokens"].values()) for r in calls)
    assert not any(x.get("network_attempts",0)>1 for x in replay.read(LIVE/"requests.json"))
    assert not any(k in x for x in wire for k in ("reasoning_effort","reasoning_mode"))
    assert sum(x["total"] for x in calls)==sum(job["usage"].values())==297271 and job["usage_complete"]
    diag=run["tasks"][0]["diagnostics"]
    draft=diag["mind_draft"]
    sub=replay.read(LIVE/"submission.json")
    assert sub["revision"]==replay.source_revision(LIVE/"draft") and sub["calls"]==6
    assert draft["reason"]=="pages" and draft["handoff_step"]==7
    assert diag["mind_review_deferred"][0]["gates"]==["production_assets"]
    assert [r["actions"] for r in calls[:4]]==[["write_file"]]*3+[["play_game","play_game"]]
    records=checkpoints(final.parent,run)
    h=dummy(run,draft["revision"])
    handoff(h,"pages")
    note=h._history[-1]["content"]
    rows=[]
    for n in range(7,14):
        base,_=fold_blocked_write_payloads(fold_scaffold(records[n]),elide_superseded_writes=True)
        base,_=fold_duplicate_reads(base)
        assert size(base)["images"]==len(calls[n-1]["images"])
        assert base[22]["content"].startswith("已进入 GameMind 交付阶段")
        variant=deepcopy(base)
        variant[22]["content"]=note
        after,parts=compact_delivery(variant,draft,step=n)
        assert variant[1]==base[1]
        assert all(x.get("tool_calls")==y.get("tool_calls") and x.get("tool_call_id")==y.get("tool_call_id")
                   for x,y in zip(after,base,strict=True))
        assert all(x==y for x,y in zip(after,variant) if y.get("role")=="user" or y.get("_tool_receipt",{}).get("status")=="error")
        assert not (n==7 and parts)
        rows.append(dict(request=n,original=size(base),revised=size(after),reduced=parts))
    totals={kind:{key:sum(r[kind][key] for r in rows) for key in ("chars","images")} for kind in ("original","revised")}
    observed={name:sum(r["total"] for r in sample) for name,sample in (("draft",calls[:6]),
                ("engineering",calls[6:11]),("asset_repair",calls[11:13]),("review",calls[13:]))}
    data=dict(observed=observed,seconds=job["seconds"],requests=len(wire),revision=job["final_revision"],
              submitted=sub,checks=len(run["quality_results"]),model=job["model"],replayed=dict(rows=rows,totals=totals))
    replay.save(CHECK/"cost.json",data)
    print(observed,totals)


if __name__=="__main__":
    analyze()
