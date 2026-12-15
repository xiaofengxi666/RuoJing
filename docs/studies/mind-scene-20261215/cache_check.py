"""Rebuild the rejected revision byte for byte. Compare the same assertion and route, off line."""
import asyncio
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate_new import CHECK, generated, replay
from measure import checkpoints
from ruojing.game_production import production_results
from ruojing.playtesting import PlayScenario, run_scenario


async def main():
    final, record, run = generated()
    task = run["tasks"][0]
    first = task["diagnostics"]["mind_delivery"][0]
    revision = first["revision"]
    history = checkpoints(final.parent,run)[16]
    edit = json.loads(history[43]["tool_calls"][0]["function"]["arguments"])
    assert edit["path"] == "src/main.js"
    rows, prior, fresh = [], [], []
    with TemporaryDirectory(dir=CHECK) as scratch:
        game = shutil.copytree(final, Path(scratch)/"game")
        path = game/edit["path"]
        src = path.read_text("utf8")
        for change in reversed(edit["edits"]):
            assert src.count(change["new"]) == 1
            src = src.replace(change["new"],change["old"])
        path.write_bytes(src.encode("utf8"))
        assert replay.source_revision(game)==revision
        for row in first["routes"]:
            meta = next(x for x in task["playtests"] if x["id"]==row["id"])
            file = final.parent/"runtime/playtests"/row["id"]/"report.json"
            assert replay.sha(file) == meta["report_sha"]
            old = replay.read(file)
            prior.append(old)
            assert old["revision"]==revision and old["ok"]
            scenario = PlayScenario.model_validate(old["scenario"])
            dest = CHECK/"sprite"/row["device"]
            report = await run_scenario(str(replay.DEFAULT_BROWSER), game, dest, scenario,
                                        production=True, require_performance=False, require_audio=True,
                                        mind_loop="delivery", extra_pages=1)
            report.update(scenario=scenario.model_dump(),revision=revision,id="local_"+row["device"])
            assert report["ok"] and not report["errors"] and replay.source_revision(game)==revision,report["errors"]
            fresh.append(report)
            replay.save(dest/"local.json",report)
            index = next(i for i, s in enumerate(scenario.steps) if s.purpose=="core")
            def assets(r):
                return next(s["runtime"]["assets"] for s in r["screenshots"] if s.get("step_index")==index and not s.get("sequence"))
            rows.append(dict(device=row["device"],step=index,before=assets(old),after=assets(report),
                             report_sha=replay.sha(dest/"local.json")))
            print(rows[-1],flush=True)
        def gate(entries):
            return next(r for r in production_results(game,run["game_production"],entries,revision)
                        if r["id"]=="production_assets")
        old_gate,new_gate = gate(prior),gate(fresh)
        print(old_gate["status"],new_gate["status"],new_gate["detail"][:100],flush=True)
        assert old_gate["status"]=="failed" and new_gate["status"]=="passed"
    assert replay.source_revision(final)==record["final_revision"]
    replay.save(CHECK/"sprite.json",dict(revision=revision,tests=rows,prior="failed",replay="passed"))


if __name__=="__main__":
    asyncio.run(main())
