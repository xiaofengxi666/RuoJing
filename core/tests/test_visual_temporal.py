"""Opt-in playtest recording, zero-model temporal facts, temporal review and optional LPIPS."""
import asyncio
import base64
import hashlib
import io
import json
import sys
import types

import pytest
from PIL import Image, ImageDraw

from ruojing import visual_lpips
from ruojing.config import Settings
from ruojing.engines.web import WebEngine
from ruojing.playtesting import PlayScenario, run_scenario, scenario_key
from ruojing.runtime.tools import ToolFailure
from ruojing.storage import _atomic_write
from ruojing.tools.playtest import get_evidence, verify_playtest_files
from ruojing.visual_diff import pixel_comparison
from ruojing.visual_temporal import (MAX_TEMPORAL_REVIEW_FRAMES, TemporalRecorder, frame_label, select_review_frames,
                                     temporal_facts)
from test_visual_review import png, review, visual  # noqa: F401


def jpeg(color, box=None):
    image = Image.new("RGB", (320, 180), color)
    if box:
        ImageDraw.Draw(image).rectangle(box, fill="white")
    output = io.BytesIO()
    image.save(output, format="JPEG", quality=90)
    return output.getvalue()


def write_recording(root, pictures, steps=()):
    """`pictures` is [(elapsed_ms, step_index, bytes)]; returns a manifest shaped like TemporalRecorder's."""
    frames = []
    for index, (elapsed, step_index, data) in enumerate(pictures):
        name = f"rec-{index:03}.jpg"
        _atomic_write(root / name, data)
        frame = dict(file=name, elapsed_ms=elapsed, step_index=step_index, sha256=hashlib.sha256(data).hexdigest())
        frames.append({**frame, "label": frame_label(frame)})
    return dict(fps=10, max_seconds=20, max_frames=200, truncated=False, started_ms=0,
                duration_ms=frames[-1]["elapsed_ms"] - frames[0]["elapsed_ms"], frames=frames, steps=list(steps), raf=None)


def moving(x):
    return jpeg("black", (x, 60, x + 40, 100))


def test_temporal_facts_flag_flicker_jumps_and_inputs_without_visible_change(tmp_path):
    pictures = [(0, -1, moving(10)), (100, 0, moving(14)), (200, 0, moving(18)),
                # A→B→A within 200 ms: a white flash between two identical frames.
                (300, 0, jpeg("white")), (400, 0, moving(18)),
                # Step 1 (input) produces no new frame; step 2 cuts to a different scene in one frame.
                (1500, 2, jpeg("gray")), (1600, 2, jpeg("gray", (100, 60, 140, 100)))]
    steps = [dict(index=0, label="等待", action="wait", input=False, expect_unchanged=False, start_ms=50, end_ms=450),
             dict(index=1, label="按空格跳跃", action="key", input=True, expect_unchanged=False, start_ms=600, end_ms=800),
             dict(index=2, label="进入关卡", action="click", input=True, expect_unchanged=False, start_ms=1400, end_ms=1550)]
    recording = write_recording(tmp_path, pictures, steps)
    facts = temporal_facts(tmp_path, recording)

    assert facts["frame_count"] == 7 and len(facts["differences"]) == 6
    assert [item["frames"] for item in facts["flicker"]] == [["rec-002.jpg", "rec-003.jpg", "rec-004.jpg"]]
    assert facts["flicker"][0]["start_ms"] == 200 and facts["flicker"][0]["end_ms"] == 400
    assert facts["flicker"][0]["return_mad"] <= 2
    # The flash is reported once, as flicker, not also as two jumps; the scene cut is a jump.
    assert [item["frames"] for item in facts["jumps"]] == [["rec-004.jpg", "rec-005.jpg"]]
    unchanged = {item["step_index"]: item for item in facts["unchanged_inputs"]}
    assert set(unchanged) == {1} and unchanged[1]["new_frames"] == 0 and unchanged[1]["label"] == "按空格跳跃"
    assert "不判断动画好坏" in facts["limitation"]


def test_inputs_after_a_recording_cap_are_not_reported_as_frozen(tmp_path):
    pictures = [(0, -1, moving(10)), (100, 0, moving(20))]
    steps = [dict(index=0, label="移动", action="key", input=True, expect_unchanged=False, start_ms=50, end_ms=90),
             dict(index=1, label="跳跃", action="key", input=True, expect_unchanged=False, start_ms=900, end_ms=950)]
    recording = {**write_recording(tmp_path, pictures, steps), "truncated": True}
    assert temporal_facts(tmp_path, recording)["unchanged_inputs"] == []


def test_review_frame_selection_is_bounded_ordered_and_keeps_anomalies():
    frames = [dict(file=f"rec-{i:03}.jpg", elapsed_ms=i * 100) for i in range(60)]
    facts = dict(flicker=[dict(frames=["rec-031.jpg", "rec-032.jpg", "rec-033.jpg"])],
                 jumps=[dict(frames=["rec-050.jpg", "rec-051.jpg"])], unchanged_inputs=[])
    chosen = select_review_frames(frames, facts, priority=["rec-007.jpg"])
    names = [frame["file"] for frame in chosen]
    assert len(names) == MAX_TEMPORAL_REVIEW_FRAMES == 12
    assert names == sorted(names)
    assert {"rec-007.jpg", "rec-031.jpg", "rec-032.jpg", "rec-033.jpg", "rec-050.jpg", "rec-051.jpg"} <= set(names)
    assert names[0] == "rec-000.jpg" and names[-1] == "rec-059.jpg"
    assert select_review_frames(frames[:5], facts) == frames[:5]


class FakeCDP:
    def __init__(self):
        self.screencast_frame = None
        self.sent = []

    async def send(self, method, params=None, *, session=True):
        self.sent.append(method)
        if method == "Page.getFrameTree":
            return {"frameTree": {"frame": {"id": "main"}}}
        if method == "Page.createIsolatedWorld":
            return {"executionContextId": 7}
        if method == "Runtime.evaluate" and "__ruojingTemporalSample()" in params["expression"]:
            # 16.7 ms frames with one 120 ms hitch, in page performance.now() time.
            stamps = [1000 + 16.7 * i for i in range(30)]
            stamps += [stamps[-1] + 120 + 16.7 * i for i in range(10)]
            return {"result": {"value": stamps}}
        if method == "Runtime.evaluate":
            return {"result": {"value": 1000.0}}
        return {}


def test_recorder_keeps_distinct_frames_with_hashes_steps_and_frame_times(tmp_path):
    async def scenario():
        import time
        cdp = FakeCDP()
        recorder = TemporalRecorder(tmp_path, fps=10, max_seconds=5)
        await recorder.start(cdp, time.monotonic())
        assert cdp.screencast_frame == recorder.receive
        for color in ("red", "red", "blue"):
            cdp.screencast_frame(base64.b64encode(jpeg(color)).decode())
            await asyncio.sleep(0.12)
        recorder.step(0, PlayScenario(name="录制", steps=[dict(action="key", label="按键")]).steps[0])
        cdp.screencast_frame(base64.b64encode(jpeg("green")).decode())
        await asyncio.sleep(0.12)
        recorder.step_done(0)
        return cdp, await recorder.finish(cdp)

    cdp, manifest = asyncio.run(scenario())
    assert cdp.screencast_frame is None and "Page.stopScreencast" in cdp.sent
    assert [frame["file"] for frame in manifest["frames"]] == ["rec-000.jpg", "rec-001.jpg", "rec-002.jpg"]
    for frame in manifest["frames"]:
        assert hashlib.sha256((tmp_path / frame["file"]).read_bytes()).hexdigest() == frame["sha256"]
    assert [frame["step_index"] for frame in manifest["frames"]] == [-1, -1, 0]
    assert manifest["steps"][0]["input"] is True and manifest["steps"][0]["end_ms"] >= manifest["steps"][0]["start_ms"]
    raf = manifest["raf"]
    assert raf["sample_count"] == 39 and raf["long_frame_count"] == 1 and raf["max_frame_ms"] > 100
    assert raf["long_frame_times"][0]["duration_ms"] > 100


def test_recording_options_are_bounded_and_do_not_change_scenario_identity():
    base = dict(name="录制路线", steps=[dict(action="inspect", label="开始")])
    for bad in (dict(fps=11), dict(max_seconds=21), dict(fps=0), dict(extra=1)):
        with pytest.raises(ValueError):
            PlayScenario(**base, record=bad)
    recorded = PlayScenario(**base, record=dict(fps=5)).model_dump()
    assert scenario_key(recorded) == scenario_key(PlayScenario(**base).model_dump())


ANIMATED_PAGE = '''<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
<style>body{margin:0;background:#123}#box{position:absolute;top:80px;width:60px;height:60px;background:#fc3}</style>
<div id="box"></div><p id="score" style="color:white;font:24px sans-serif;margin-top:200px">0</p><script>
let x=0, score=0; window.__ruojingInspect=()=>({score});
addEventListener('keydown', e => { if (e.code==='Space') { score++; document.getElementById('score').textContent=score; } });
const tick=()=>{x=(x+4)%600; document.getElementById('box').style.left=x+'px'; requestAnimationFrame(tick);}; requestAnimationFrame(tick);
</script>'''


def test_real_browser_records_screencast_frames_and_frame_times(tmp_path):
    browser = WebEngine(Settings(tmp_path / "settings.json")).browser()
    if not browser:
        pytest.skip("需要已安装的 Chromium/Edge/Chrome")
    root = tmp_path / "game"
    root.mkdir()
    (root / "index.html").write_text(ANIMATED_PAGE, encoding="utf-8")
    steps = [dict(action="wait", label="观察动画", duration_ms=700),
             dict(action="key", key="Space", label="按空格得分", expect=dict(area="controls", path="score", operator="greater_than", value=0)),
             dict(action="wait", label="结束", duration_ms=300)]
    recorded = asyncio.run(run_scenario(browser, root, tmp_path / "recorded",
                                        PlayScenario(name="动画录制", width=640, height=360, steps=steps, record=dict(fps=10, max_seconds=5))))
    plain = asyncio.run(run_scenario(browser, root, tmp_path / "plain", PlayScenario(name="动画录制", width=640, height=360, steps=steps)))
    assert recorded["ok"] and plain["ok"], (recorded["errors"], plain["errors"])
    assert "recording" not in plain and not list((tmp_path / "plain").glob("rec-*.jpg"))
    # Keyframe screenshots are unchanged by the option.
    assert [shot["label"] for shot in recorded["screenshots"]] == [shot["label"] for shot in plain["screenshots"]]
    manifest = recorded["recording"]
    assert "error" not in manifest, manifest.get("error")
    frames = manifest["frames"]
    assert 5 <= len(frames) <= 5 * 10 + 1
    for frame in frames:
        assert hashlib.sha256((tmp_path / "recorded" / frame["file"]).read_bytes()).hexdigest() == frame["sha256"]
    assert [frame["elapsed_ms"] for frame in frames] == sorted(frame["elapsed_ms"] for frame in frames)
    assert {frame["step_index"] for frame in frames} >= {0, 1}
    assert [step["index"] for step in manifest["steps"]] == [0, 1, 2] and manifest["steps"][1]["input"] is True
    assert manifest["raf"]["sample_count"] >= 20 and manifest["raf"]["p95_frame_ms"] > 0
    facts = temporal_facts(tmp_path / "recorded", manifest)
    # The box keeps moving, so the key press is never a frozen input.
    assert facts["unchanged_inputs"] == [] and facts["frame_count"] == len(frames)


def add_recording(svc, ctx, entry, pictures, steps):
    root = svc.storage.project_dir(ctx.project_id) / entry["directory"]
    recording = write_recording(root, pictures, steps)
    for frame in recording["frames"]:
        frame["url"] = f"/files/{ctx.project_id}/{entry['directory']}/{frame['file']}"
    recording["facts"] = temporal_facts(root, recording)
    entry["recording"] = recording
    _atomic_write(root / "report.json", json.dumps(entry).encode())
    return root


TEMPORAL_STEPS = [dict(index=0, label="等待", action="wait", input=False, expect_unchanged=False, start_ms=0, end_ms=900),
                  dict(index=1, label="按空格跳跃", action="key", input=True, expect_unchanged=False, start_ms=1000, end_ms=1200)]


def temporal_pictures(count=20):
    pictures = [(i * 100, 0 if i < 10 else 1, moving(5 + i * 6)) for i in range(count)]
    if count > 13:
        pictures[12] = (1200, 1, jpeg("white"))  # One-frame flash between two near-identical frames.
        pictures[13] = (1300, 1, pictures[11][2])
    return pictures


def test_temporal_review_sends_bounded_labelled_frames_and_issues_carry_a_time_range(visual):
    svc, ctx, records, response = visual
    entry = records[0]
    add_recording(svc, ctx, entry, temporal_pictures(), TEMPORAL_STEPS)
    flagged = entry["recording"]["facts"]["flicker"]
    assert flagged and flagged[0]["frames"][1] == "rec-012.jpg"
    response["issues"] = [dict(severity="major", owner="motion_designer", detail="按下跳跃后角色整屏闪白一帧",
                               expected="跳跃动作平滑过渡", fix="移除重置时的白色清屏", frame="rec-012.jpg",
                               start_ms=1100, end_ms=1300)]
    review(ctx, entry, mode="temporal")

    content = svc.model.requests[-1]["messages"][0]["content"]
    prompt = content[0]["text"]
    for phrase in ("盲审原则", "抗时序抖动说明", "不可信资料", "客观时序事实", "闪烁"):
        assert phrase in prompt
    images = [part for part in content if part["type"] == "image_url"]
    labels = [part["text"] for part in content if part["type"] == "text" and part["text"].startswith("录制帧")]
    assert len(images) == len(labels) == MAX_TEMPORAL_REVIEW_FRAMES
    assert "rec-012.jpg：1200 ms · 录制·第2步（按空格跳跃）" in "\n".join(labels)
    times = [int(text.split("：")[1].split(" ms")[0]) for text in labels]
    assert times == sorted(times)

    saved = entry["visual_review"]
    issue = saved["issues"][0]
    assert (issue["start_ms"], issue["end_ms"]) == (1100, 1300)
    assert issue["origin"]["label"] == "录制·第2步" and issue["origin"]["step_index"] == 1
    assert issue["origin"]["path"].endswith("/rec-012.jpg")
    assert issue["origin"]["sha256"] == next(f["sha256"] for f in entry["recording"]["frames"] if f["file"] == "rec-012.jpg")
    assert saved["temporal"]["frames"][0] == "rec-000.jpg" and "rec-012.jpg" in saved["temporal"]["frames"]
    assert saved["temporal"]["facts"]["flicker"][0]["start_ms"] == 1100
    assert {frame["source"] for frame in saved["frames"]} == {"recording"}
    assert len(entry["visual_review_history"]) == 1
    # A later keyframe review keeps the temporal finding and summary.
    response["issues"] = []
    review(ctx, entry)
    assert entry["visual_review"]["issues"][0]["id"] == issue["id"]
    assert entry["visual_review"]["temporal"] == saved["temporal"]


def test_temporal_review_rejects_unseen_frames_bad_ranges_and_missing_recordings(visual):
    svc, ctx, records, response = visual
    with pytest.raises(ToolFailure, match="录制帧"):
        review(ctx, records[0], mode="temporal")
    add_recording(svc, ctx, records[0], temporal_pictures(30), TEMPORAL_STEPS)
    with pytest.raises(ToolFailure, match="自动选帧"):
        review(ctx, records[0], mode="temporal", frame_files=["frame-1.png"])
    shown = select_review_frames(records[0]["recording"]["frames"], records[0]["recording"]["facts"])
    unseen = next(frame["file"] for frame in records[0]["recording"]["frames"] if frame not in shown)
    response["issues"] = [dict(severity="major", detail="动画跳帧", frame=unseen)]
    assert "未查看的截图" in review(ctx, records[0], mode="temporal").text
    response["issues"] = [dict(severity="major", detail="动画跳帧", frame="rec-012.jpg", start_ms=1200, end_ms=90000)]
    assert "超出本次录制" in review(ctx, records[0], mode="temporal").text
    response["issues"] = [dict(severity="major", detail="动画跳帧", frame="rec-012.jpg", start_ms=1300, end_ms=1200)]
    assert "未形成有效结果" in review(ctx, records[0], mode="temporal").text
    assert "visual_review" not in records[0]


def test_recording_frame_hashes_are_part_of_the_verified_report(visual):
    svc, ctx, records, _ = visual
    entry = records[0]
    root = add_recording(svc, ctx, entry, temporal_pictures(6), TEMPORAL_STEPS)
    report = json.dumps(entry).encode()
    _atomic_write(root / "report.json", report)
    entry["report_sha"] = hashlib.sha256(report).hexdigest()
    verify_playtest_files(svc.storage, ctx.project_id, entry)
    (root / "rec-003.jpg").write_bytes(jpeg("purple"))
    with pytest.raises(ValueError, match="录制帧已改变"):
        verify_playtest_files(svc.storage, ctx.project_id, entry)
    with pytest.raises(ToolFailure, match="录制帧已改变"):
        get_evidence(ctx, entry["id"])


@pytest.mark.parametrize("missing,reason", [("torch", "PyTorch"), ("lpips", "lpips")])
def test_lpips_reports_missing_package_without_loading_or_downloading(monkeypatch, missing, reason):
    # Exercise each optional dependency independently, including on minimal CI workers.
    monkeypatch.setitem(sys.modules, "torch", None if missing == "torch" else types.ModuleType("torch"))
    monkeypatch.setitem(sys.modules, "lpips", None)
    monkeypatch.setattr(visual_lpips, "_load_model", lambda: pytest.fail("must not construct the network"))
    status = visual_lpips.availability()
    assert status["available"] is False and reason in status["reason"]
    assert visual_lpips.compare(png("red"), png("blue")) == status


def test_lpips_reports_uncached_weights_and_points_to_explicit_setup(monkeypatch, tmp_path):
    torch = pytest.importorskip("torch")
    monkeypatch.setitem(sys.modules, "lpips", types.ModuleType("lpips"))
    monkeypatch.setattr(torch.hub, "get_dir", lambda: str(tmp_path / "hub"))
    monkeypatch.setattr(visual_lpips, "_load_model", lambda: pytest.fail("must not download weights"))
    status = visual_lpips.compare(png("red"), png("blue"))
    assert status["available"] is False and "--setup" in status["reason"]
    (tmp_path / "hub" / "checkpoints").mkdir(parents=True)
    (tmp_path / "hub" / "checkpoints" / "alexnet-old.pth").write_bytes(b"")
    assert visual_lpips.compare(png("red"), png("blue")) == status
    (tmp_path / "hub" / "checkpoints" / "alexnet-owt-7be5be79.pth").write_bytes(b"")
    assert visual_lpips.availability() == {"available": True}


def test_lpips_offline_distance_matches_reference_with_cached_weights(monkeypatch):
    lpips = pytest.importorskip("lpips")
    import numpy as np
    import torch

    if not visual_lpips.availability()["available"]:
        pytest.skip("LPIPS AlexNet weights are not cached")
    monkeypatch.setattr(torch.hub, "download_url_to_file", lambda *a, **kw: pytest.fail("offline metric downloaded weights"))
    monkeypatch.setattr(visual_lpips, "_MODEL", None)
    before = jpeg("navy", (15, 20, 45, 50))
    after = jpeg("navy", (55, 20, 85, 50))
    with torch.no_grad(), Image.open(io.BytesIO(before)) as left, Image.open(io.BytesIO(after)) as right:
        reference = lpips.LPIPS(net="alex", verbose=False)
        distance = reference(lpips.im2tensor(np.array(left)), lpips.im2tensor(np.array(right))).item()
    result = visual_lpips.compare(before, after)
    assert result["available"] and result["distance"] == pytest.approx(distance, abs=1e-6)
    assert visual_lpips.compare(before, before)["distance"] == 0


def fake_lpips():
    torch = pytest.importorskip("torch")
    calls = []

    def net(first, second):
        calls.append((tuple(first.shape), float(first.min()), float(first.max())))
        return (first - second).abs().mean().reshape(1, 1, 1, 1)
    return (net, torch), calls


def test_lpips_scores_bounded_inputs_with_an_injected_model():
    model, calls = fake_lpips()
    big = io.BytesIO()
    Image.new("RGB", (1600, 900), "black").save(big, format="PNG")
    other = io.BytesIO()
    Image.new("RGB", (1600, 900), "white").save(other, format="PNG")
    result = visual_lpips.compare(big.getvalue(), other.getvalue(), model=model)
    assert result["available"] and result["distance"] == pytest.approx(2.0)
    assert result["input_size"] == [512, 288] and result["device"] == "cpu" and result["version"] == "injected"
    assert calls[0] == ((1, 3, 288, 512), -1.0, -1.0)
    assert visual_lpips.compare(png("red"), png("red"), model=model)["distance"] == 0


def test_pixel_comparison_reports_lpips_next_to_ssim(visual):
    svc, ctx, _, _ = visual
    root = svc.storage.project_dir(ctx.project_id) / "runtime/visual/lpips"
    before, current = root / "old.png", root / "new.png"
    _atomic_write(before, png("black"))
    _atomic_write(current, png("gray"))
    model, _ = fake_lpips()
    diff = pixel_comparison(svc.storage, ctx.project_id, before, current, root, "frame", lpips_model=model)
    assert "ssim_luma" in diff and diff["lpips"]["available"] and diff["lpips"]["distance"] > 0
    broken = pixel_comparison(svc.storage, ctx.project_id, before, current, root, "broken",
                              lpips_model=(lambda *_: 1 / 0, model[1]))
    assert broken["lpips"] == {"available": False, "reason": "LPIPS 计算失败：ZeroDivisionError"}
