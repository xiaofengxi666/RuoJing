"""Package the untouched high-effort experiment locally, attaching only bounded measurements."""
import asyncio
import json
import sys
from pathlib import Path

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"mind-scene-20261215"))
from validate_new import ROOT, gallery, replay, ready, paths, perform, PlayStep, probe_page

OUT=ROOT/".validation/gm25"
FIRST=OUT/"trial/live"
LIVE=OUT/"trial/continued"
ROOM=OUT/"room"
PRIOR=ROOT/".validation/gm22/trial/live"


def get_trial():
    g=replay.read(LIVE/"generation.json")
    assert g["model"]=="gpt-6.3-astra"
    game=(LIVE/g["game"]).resolve()
    assert game.is_relative_to(LIVE.resolve()) and not any(p.is_symlink() for p in game.rglob("*"))
    assert replay.source_revision(game)==g["final_revision"]
    run=replay.read(LIVE/g["run_file"])
    return game,g,run


def audit(game,g,run):
    job=replay.read(LIVE/"job.json")
    prior=replay.read(PRIOR/"job.json")
    assert job["reasoning_effort"]=="high"
    assert all(job[k]==v for k,v in prior.items() if k!="source")
    assert not any(item.get("reasoning_effort") or item.get("reasoning_mode") for item in replay.read(PRIOR/"wire.json"))
    initial=replay.read(FIRST/"generation.json")
    restored=replay.read(LIVE/"restored.json")
    assert initial["final_revision"] == restored["revision"] == replay.source_revision(FIRST/initial["game"])
    assert replay.read(FIRST/"requests.json")[-1]["error_code"]=="stream_error"
    calls=replay.read(LIVE/"calls.json")
    first_calls=replay.read(FIRST/"calls.json")
    assert len(first_calls)==5 and all(calls[i]==dict(first_calls[i],offline_replay=True) for i in range(4))
    wire=replay.read(FIRST/"wire.json")+replay.read(LIVE/"wire.json")
    assert len(wire)==g["requests"]+1<=24 and all(x.get("reasoning_effort")=="high" and x["model"]==g["model"] for x in wire)
    charged_bound=sum(c.get("total",0) for c in calls)+restored["unknown_reserve"]
    assert charged_bound<=800000 and sum(g["usage"].values())<=charged_bound
    if g["usage_complete"]:
        assert sum(c.get("total",0) for c in calls if c.get("tokens"))==sum(g["usage"].values())
    submission=replay.read(LIVE/"submission.json") if (LIVE/"submission.json").is_file() else None
    gates={x["id"]:x["status"] for x in run.get("quality_results",[])}
    assert len(gates)==11 and all(x["revision"]==g["final_revision"] and x["status"]=="passed"
                                  for x in run["quality_results"])
    snapshots=[]
    for item in run["tasks"][0].get("diagnostics",{}).get("mind_draft",{}).get("previews",[]):
        base=game.parent/"runtime/playtests"/item["id"]
        report=replay.read(base/"report.json")
        assert report["revision"]==item["revision"]
        snapshots.append(dict(device=report["device"],ok=report["ok"],steps=len(report["steps"]),
                             burst=any(s.get("sequence") for s in report["screenshots"]),
                             frames=len(report["screenshots"]),revision=item["revision"]))
    data=dict(model=g["model"],effort="high",requests=len(wire),wire=len(wire),high=len(wire),
              receipts=sum(bool(c.get("tokens")) for c in calls),usage=g["usage"],complete=False,
              interrupted=5,unknown_reserve=restored["unknown_reserve"],reserved_and_reported=charged_bound,
              segments_seconds=[initial["seconds"],g["seconds"]],status=g["status"],gates=gates,
              revision=g["final_revision"],submission=submission,
              draft_tokens=sum(c.get("total",0) for c in calls[:submission["calls"]] if c.get("tokens")) if submission else None,
              previews=snapshots,actions=[c.get("actions",[]) for c in calls],source=job["source"])
    return data


async def main():
    game,g,run=get_trial()
    audit_data=audit(game,g,run)
    dest,digest=await gallery.build_game(game,OUT/"cache",OUT/"bundle",g["final_revision"])
    assert gallery.place(ROOM,"index.html",(OUT/"cache"/dest).read_bytes())==digest
    assert replay.source_revision(game)==g["final_revision"]
    audit_data["package"]=digest
    replay.save(OUT/"audit.json",audit_data)
    print({k:v for k,v in audit_data.items() if k not in ("source","actions","previews")},flush=True)
    print("previews",[(p["device"],p["ok"],p["burst"]) for p in audit_data["previews"]],flush=True)


if __name__=="__main__":
    asyncio.run(main())
