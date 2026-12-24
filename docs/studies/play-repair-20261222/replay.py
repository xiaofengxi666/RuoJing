"""Replay the seventh-round 云端风闸 desktop failure against three game variants. No inference.

Each variant is a disposable copy of the archived final project. The original scenario is
replayed byte-for-byte in a real browser, then judged by the same functions the runtime uses
for the repair handoff and the delivery gate.
"""
import asyncio
import hashlib
import json
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PROJECT = ROOT / ".validation/f22b/runs/wind/after/home/projects/prj_f6e4938f9c20"
sys.path.insert(0, str(ROOT / "core"))

from ruojing.engines.web import BROWSERS  # noqa: E402
from ruojing.playtesting import PlayScenario, run_scenario, scenario_key  # noqa: E402
from ruojing.runtime.play_repair import _diagnosis, _fault, _key, replay_problem  # noqa: E402

GUARD = "  if (phase !== 'playing' || waiting) return;\n"
# Finish the pending between-plane transition, then apply the player's action.
FLUSH = ("  if (phase !== 'playing') return;\n"
         "  if (waiting) { clearTimeout(advanceTimer); advanceRound(); if (phase !== 'playing') return; }\n")
TIMER_OLD = """  window.setTimeout(() => {
    round += 1;
    if (round >= LOADS.length) {
      finish();
    } else {
      planes[round].state = 'current';
      scene.active = null;
      waiting = false;
      renderHud();
      renderHint();
    }
  }, interval * 1000);
}"""
LAST_ROUND = "  if (round + 1 >= LOADS.length) { advanceRound(); return; }\n"
TIMER_NEW = LAST_ROUND + """  advanceTimer = window.setTimeout(advanceRound, interval * 1000);
}

let advanceTimer = 0;
function advanceRound() {
  round += 1;
  if (round >= LOADS.length) {
    finish();
  } else {
    planes[round].state = 'current';
    scene.active = null;
    waiting = false;
    renderHud();
    renderHint();
  }
}"""


def variant(game: Path, name: str):
    main, css = game / "src/main.js", game / "style.css"
    if name == "style":
        # The kind of edit the live repair request made: style only.
        css.write_text(css.read_text("utf-8") + "\n#charge{padding:14px 18px;border-radius:12px}\n", "utf-8")
    elif name in {"partial", "logic"}:
        text = main.read_text("utf-8")
        assert text.count(GUARD) == 2 and text.count(TIMER_OLD) == 1
        timer = TIMER_NEW if name == "logic" else TIMER_NEW.replace(LAST_ROUND, "")
        main.write_text(text.replace(GUARD, FLUSH).replace(TIMER_OLD, timer), "utf-8")


def digest(game: Path):
    h = hashlib.sha256()
    for path in sorted(p for p in game.rglob("*") if p.is_file()):
        h.update(path.relative_to(game).as_posix().encode() + b"\0" + path.read_bytes())
    return h.hexdigest()


async def main():
    run = json.loads((PROJECT / "runs/run_31f58aca3bfe.json").read_text("utf-8"))
    original, = run["tasks"][0]["playtests"]
    fault = _fault(original)
    assert fault and fault["step"] == 3, "archived failure is no longer a repairable state fault"
    repair = dict(run_id="replay", contract="c", routes=[dict(id=original["id"], device="desktop",
                                                             scenario=_key(original))])
    browser = next(b for b in BROWSERS if Path(b).exists())
    scenario = PlayScenario.model_validate(original["scenario"])
    assert scenario_key(scenario.model_dump()) == scenario_key(original["scenario"])
    out = dict(source=original["id"], diagnosis=_diagnosis(original), variants={})
    with TemporaryDirectory() as tmp:
        for name in ("original", "style", "partial", "logic"):
            game = Path(tmp) / name / "game"
            shutil.copytree(PROJECT / "game", game)
            variant(game, name)
            report = await run_scenario(browser, game, Path(tmp) / name / "out", scenario, production=True)
            report.update(device="desktop", id=f"replay-{name}", scenario=original["scenario"],
                          entry="index.html", screenshots=report.get("screenshots") or [])
            checks = report.get("checks", ())
            first = _fault(report)
            out["variants"][name] = dict(
                revision=digest(game)[:16], ok=bool(report.get("ok")),
                passed=sum(bool(c.get("passed")) for c in checks), total=len(checks),
                first_failure=first and {k: first.get(k) for k in ("step", "path", "value", "actual")},
                gate=replay_problem(repair, "replay", "c", [report]) or "passed")
    print(json.dumps(out, ensure_ascii=False, indent=1))
    (HERE / "evidence.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", "utf-8")


if __name__ == "__main__":
    asyncio.run(main())
