"""Replay the original pre-repair delivery without changing the measured artifacts."""
import asyncio
from pathlib import Path
import re
import shutil
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify import LIVE, CHECK, artifact, replay
from ruojing.playtesting import PlayScenario, run_scenario


async def main():
    final = artifact("new")
    generation = replay.read(LIVE / "generation.json")
    run = replay.read(LIVE / generation["run_file"])
    first = run["tasks"][0]["diagnostics"]["mind_delivery"][0]
    results = []
    CHECK.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=CHECK) as scratch:
        game = shutil.copytree(final, Path(scratch) / "game")
        source = game / "playthrough.json"
        data, changes = re.subn(rb'"rearm":\[.*?\],', b'', source.read_bytes(), count=1)
        assert changes == 1
        source.write_bytes(data)
        assert replay.source_revision(game) == first["revision"]
        for row in first["routes"]:
            prior = replay.read(final.parent / "runtime/playtests" / row["id"] / "report.json")
            assert prior["revision"] == first["revision"] and not prior["audio_trial"]["ok"]
            issue = prior["audio_trial"]["issue"]
            assert issue["stage"] == "restored_core" and issue["reason"] == "input_unconfirmed"
            scenario = PlayScenario.model_validate(prior["scenario"])
            assert scenario.audio_check is None
            output = CHECK / "audio" / row["device"]
            report = await run_scenario(str(replay.DEFAULT_BROWSER), game, output, scenario,
                                        production=True, require_performance=False, require_audio=True, extra_pages=1)
            replay.save(output / "local.json", report)
            assert report["ok"] and not report["errors"] and report["browser_runs"] == 2
            assert [r["action"] for r in report["steps"]] == [r["action"] for r in prior["steps"]]
            trial = report["audio_trial"]
            assert trial["mode"] == "detected" and trial["ok"] and not trial["errors"], trial.get("issue")
            assert trial["rearm_source_steps"] == [2, 3]
            assert [r["action"]["purpose"] for r in trial["steps"]] == [None, "mute", "muted_core", None, None, "unmute", "core"]
            checks = [r["check"] for r in trial["steps"] if (r.get("check") or {}).get("path") == "fuel"]
            values = [r["actual"] for r in checks]
            assert values == [2, 2, 1, 2] and all(r["passed"] for r in checks)
            assert replay.source_revision(game) == first["revision"]
            results.append(dict(device=row["device"], revision=first["revision"], prior=issue["reason"],
                                rearm=trial["rearm_source_steps"], fuel=values, audio=trial["ok"],
                                sha256=replay.sha(output / "local.json")))
            print(row["device"], first["revision"][:12], "automatic audio passed", values, flush=True)
    assert len(results) == 2 and replay.source_revision(final) == generation["final_revision"]
    replay.save(CHECK / "audio.json", results)


if __name__ == "__main__":
    asyncio.run(main())
