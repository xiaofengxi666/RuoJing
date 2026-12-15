"""Replay a requested draft burst and inspect the two image slots a maker would get per device."""
import asyncio
import json
from pathlib import Path
import sys
from types import SimpleNamespace

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build import OUT as PREVIOUS, ROOT, generated, replay
from ruojing.mind_scene import canvas_scale, scene_reading
from ruojing.playtesting import PlayScenario, run_scenario
from ruojing.runtime.playtest_images import mind_frames
from ruojing.tools.playtest import describe_screenshots
from ruojing.world_model import route_insight

OUT = ROOT / ".validation/gm24"


async def run(label, game):
    project = OUT / label
    revision = replay.source_revision(game)
    folder = project / "runtime/playtests" / revision[:12]
    # The first action is preparation. Choose the actual delivery as the only burst.
    steps = [
        dict(action="touch", label="开始", selector="#start", duration_ms=60),
        dict(action="touch", label="跳过第一站", selector="#k2", duration_ms=60),
        dict(action="wait", label="到第二站", duration_ms=1150, capture=True),
        dict(action="touch", label="投递五封", selector="#k1", duration_ms=60, burst=True),
        dict(action="wait", label="看下一站", duration_ms=1200, capture=True),
    ]
    scenario = PlayScenario(name="投递与接替", device="mobile", width=390, height=844, seed=1701, steps=steps)
    report = await run_scenario(str(replay.DEFAULT_BROWSER), game, folder, scenario, production=True,
                                require_audio=False, require_performance=False, extra_pages=0, mind_loop="draft")
    assert report["ok"] and report.get("browser_runs", 1)==1 and not report.get("blocked_inputs")
    report.update(id=revision[:12], revision=revision, scenario=scenario.model_dump(), report_url="report.json",
                  evidence_scope="choice_preview", preview_source="game_mind")
    describe_screenshots(folder, "frames", report["screenshots"])
    report["world_model"] = route_insight(report)
    report["scene_reading"] = scene_reading(report)
    report["canvas_scale"] = canvas_scale(report)
    replay.save(folder/"report.json", report)
    storage = SimpleNamespace(project_dir=lambda _: project)
    refs = mind_frames(storage, label, report, draft=True)
    sheet = next(s for s in report["screenshots"] if s.get("sequence"))
    later = next(s for s in report["screenshots"] if s.get("step_index")==4)
    assert [r["sha256"] for r in refs[:2]] == [sheet["sha256"], later["sha256"]]
    assert sheet["step_index"] == 3 and len(sheet["sequence"]) == 4 and sheet["before"]
    for kind, ref in zip(("motion", "after"), refs):
        file = project / ref["path"]
        assert replay.sha(file) == ref["sha256"]
        (OUT / f"{label}-{kind}.png").write_bytes(file.read_bytes())
    observations = [step["observation"]["state"] for step in report["steps"]]
    before, during, after = observations[2:]
    assert (before["current"], before["next"], before["total"]) == (5, 2, 0)
    assert (after["current"], after["next"], after["total"]) == (2, 4, 5)
    assert revision == replay.source_revision(game)
    return dict(source=label, revision=revision, during=during, before=before, after=after, pages=1,
                frame_ms=[s["elapsed_ms"] for s in [sheet["before"],*sheet["sequence"],later]],
                slots=[dict(sha256=r["sha256"],label=r["label"]) for r in refs[:2]])


def compare():
    board = Image.new("RGB", (1494, 1232), "#f3f4ef")
    pen = ImageDraw.Draw(board)
    font = ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc", 22)
    for i, (version, title) in enumerate([("original", "若境原稿"), ("edited", "源码修订")]):
        y = 608*i
        pen.text((16, y+14), title+"     ·     第二站投递 5 封", font=font, fill="#174762")
        pen.text((1240, y+14), "等待后", font=font, fill="#176752")
        with Image.open(OUT/f"{version}-motion.png") as motion, Image.open(OUT/f"{version}-after.png") as after:
            assert motion.size == (1200, 542) and after.size == (390,844)
            board.paste(motion,(16,y+55))
            after.thumbnail((251,542),Image.Resampling.LANCZOS)
            board.paste(after,(1232,y+55))
    board.save(OUT/"compare.png")


async def main():
    original, _, _ = generated()
    edited = PREVIOUS / "source"
    record = json.loads((Path(__file__).parent/"evidence.json").read_text("utf8"))
    assert replay.source_revision(edited) == record["edited_revision"]
    rows = [await run("original", original), await run("edited", edited)]
    compare()
    replay.save(OUT/"maker-view.json",dict(rows=rows, offline=True))
    for row in rows:
        print(row["source"],row["frame_ms"],row["during"],flush=True)


if __name__ == "__main__":
    asyncio.run(main())
