import copy
import io

import pytest
from PIL import Image

from ruojing.storage import _atomic_write
from ruojing.visual import read_image
from ruojing.visual_diff import pixel_comparison
from ruojing.tools.playtest import get_evidence
from ruojing.runtime.tools import ToolFailure
from test_visual_review import visual, review, png


def test_pixel_diagnostics_locate_changes_without_turning_them_into_a_verdict(visual):
    svc, ctx, _, _ = visual
    root = svc.storage.project_dir(ctx.project_id) / "runtime/visual/diff"
    before, current = root / "old.png", root / "new.png"
    _atomic_write(before, png("black"))
    im = Image.new("RGB", (320, 180), "black")
    im.paste("white", (32, 18, 64, 36))
    output = io.BytesIO()
    im.save(output, format="PNG")
    _atomic_write(current, output.getvalue())
    diff = pixel_comparison(svc.storage, ctx.project_id, before, current, root, "frame")
    assert diff["changed_pixels"] == 32 * 18 and diff["changed_ratio"] == pytest.approx(.01)
    assert .9 < diff["ssim_luma"] < 1
    assert diff["region"] == dict(x=.1, y=.1, width=.1, height=.1)
    assert "decision" not in diff and "passed" not in diff
    assert diff["heatmap"]["sha256"] == read_image(svc.storage.project_dir(ctx.project_id) / diff["heatmap"]["path"])[1]["sha256"]
    same = pixel_comparison(svc.storage, ctx.project_id, before, before, root, "same")
    assert same["changed_pixels"] == 0 and same["region"] is None
    assert same["ssim_luma"] == 1


def test_controlled_regression_requires_same_setup_and_binds_heatmap_hash(visual):
    svc, ctx, records, response = visual
    current = records[0]
    setup = dict(scene="menu", state="start", camera="front", time_ms=0)
    current["scenario"] = dict(name="开始", device="desktop", seed=3, visual_setup=setup, steps=[dict(action="inspect")])
    current["capture_environment"] = dict(checkpoint_ack={**setup, "seed": 3, "frozen": True})
    before = copy.deepcopy(current)
    before.update(id="pt_" + "c" * 32, revision="old", directory="runtime/playtests/before")
    for frame in before["screenshots"]:
        path = svc.storage.project_dir(ctx.project_id) / before["directory"] / frame["file"]
        _atomic_write(path, png("black"))
        frame.update(read_image(path)[1])
    ctx.state["visual_baselines"] = [before]
    review(ctx, current)
    comparisons = current["visual_review"]["pixel_comparisons"]
    assert len(comparisons) == 3 and all(item["before_evidence_id"] == before["id"] for item in comparisons)
    assert current["visual_review"]["issues"] == []  # Changed pixels alone never create defects.
    heatmap = svc.storage.project_dir(ctx.project_id) / comparisons[0]["heatmap"]["path"]
    original = heatmap.read_bytes()
    heatmap.write_bytes(png("pink"))
    with pytest.raises(ToolFailure, match="已失效"):
        get_evidence(ctx, current["id"])
    heatmap.write_bytes(original)
    current.pop("visual_review")
    before["scenario"]["visual_setup"]["time_ms"] = 1
    review(ctx, current)
    assert current["visual_review"]["pixel_comparisons"] == []


def test_ordinary_playtest_never_gets_a_misleading_pixel_score(visual):
    _, ctx, records, _ = visual
    before = copy.deepcopy(records[0])
    before["revision"] = "old"
    ctx.state["visual_baselines"] = [before]
    review(ctx, records[0])
    assert records[0]["visual_review"]["pixel_comparisons"] == []
