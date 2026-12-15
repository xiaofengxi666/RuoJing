"""Reproduce cloud1's failed sound check on its actual pre-fix revision, separately from the trial."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from replay import DATA, DEFAULT_BROWSER, PlayScenario, read, run_scenario, save, sha, source, source_revision
from ruojing.playtesting import _infer_audio_route


async def verify(root, out, browser):
    final = source(root / "mind" / "cloud1", "mind", "cloud1")
    runtime = final.parent / "runtime"
    changes = list(map(json.loads, next(runtime.glob("changes/*/*.jsonl")).read_bytes().splitlines()))
    first = next(c for c in changes if c["path"] == "playthrough.json")
    assert first["status"] == "added" and not first["truncated"]
    original = first["diff"].splitlines()[3][1:].encode()
    assert hashlib.sha256(original).hexdigest() == first["after_revision"]
    game = out / "game"
    shutil.copytree(final, game)
    (game / "playthrough.json").write_bytes(original)
    summary = {}
    for file in runtime.glob("playtests/*/report.json"):
        prior = read(file)
        trial = prior.get("audio_trial", {})
        if trial.get("mode") != "detected":
            continue
        device = prior["device"]
        assert device not in summary and not trial["ok"] and trial["issue"]["reason"] == "input_unconfirmed"
        assert prior["revision"] == source_revision(game)
        route = PlayScenario.model_validate(prior["scenario"])
        assert route.audio_check is None
        (index, replay), error = _infer_audio_route(route, prior["steps"], route.audio_core_indices(), 1)
        assert not error and index == trial["source_step"] == 1
        back = replay.steps[index+2]
        assert back.expect.path == "fuel" and back.expect.value == 1
        assert back.key == route.steps[2].key and back.selector == route.steps[2].selector
        result = await run_scenario(str(browser), game, out / device, route, production=True,
                                    require_audio=True, require_performance=False, extra_pages=1)
        fresh = out / device / "rechecked.json"
        save(fresh, result)
        assert prior["revision"] == source_revision(game)
        assert result["ok"] and result["checks"] == prior["checks"]
        assert [s["observation"]["state"] for s in result["steps"]] == [s["observation"]["state"] for s in prior["steps"]]
        audio = result["audio_trial"]
        assert audio["ok"] and audio["mode"] == "detected" and audio["rearm_source_steps"] == [2]
        fuel = [s["check"]["actual"] for s in audio["steps"] if (s.get("check") or {}).get("path") == "fuel"]
        assert fuel == [2, 1, 2]
        summary[device] = dict(source=prior["revision"], original=sha(file), replay=sha(fresh), checks=len(result["checks"]),
                               steps=len(result["steps"]), fuel=fuel, detected=True, sound=audio["ok"])
        print(device, summary[device], flush=True)
    assert set(summary) == {"desktop", "mobile"}
    save(out / "summary.json", summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=DATA)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--browser", type=Path, default=DEFAULT_BROWSER)
    args = parser.parse_args()
    asyncio.run(verify(args.root, args.out, args.browser))
