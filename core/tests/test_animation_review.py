import asyncio
import json
from pathlib import Path

import pytest
from PIL import Image

from conftest import reply
from test_view_image import PNG
from ruojing.runtime.team import Team

SHEET = {"format": "ruojing-spritesheet", "version": 1, "image": "hero.png", "frame_width": 48, "frame_height": 96,
         "columns": 4, "anchor": [17.0, 92.0], "pixels_per_meter": 53.9, "view": "side", "style": "pixel",
         "animations": [{"name": "idle", "row": 0, "frames": 4, "duration": 0.375, "loop": True, "advance_px": 0.0, "fps": 12},
                        {"name": "death", "row": 1, "frames": 6, "duration": 0.5, "loop": False, "advance_px": 0.0, "fps": 12}]}
VERDICT = {"score": 0.8, "decision": "accept", "summary": "动作清楚",
           "issues": [{"severity": "low", "clip": "idle", "frame": 2, "detail": "披风轻微穿插", "fix": "可接受"}]}


@pytest.fixture
def review(services, monkeypatch):
    svc = services(lambda messages, tools: reply(json.dumps(VERDICT, ensure_ascii=False)))
    pid = svc.storage.create_project("动画评审", "godot", "2d")["id"]
    svc.settings.update({"llm": {"vision_model": "vision-x"}})
    monkeypatch.setattr(svc.blender, "executable", lambda: "blender")
    calls = []

    async def fake_call(operation, timeout=600, **arguments):
        calls.append((operation, arguments))
        if operation == "contact_sheet":
            Path(arguments["out_png"]).write_bytes(PNG)
            return {"png": arguments["out_png"]}
        Path(arguments["out_png"]).write_bytes(PNG)
        return {"frame_width": 64, "frame_height": 160, "columns": 3, "anchor": [30, 150], "pixels_per_meter": 90,
                "render_manifest": {"camera": {"lens": 50}, "frames": [{"clip": "idle", "frame": 1, "time_seconds": 0}]},
                "clips": [{"name": "idle", "row": 0, "frames": 3, "duration": 0.5, "loop": True, "advance_px": 0}],
                "issues": [{"kind": "empty", "hard": True, "clip": "idle", "frame": 1, "detail": "idle 第 1 帧是空白"}]}

    monkeypatch.setattr(svc.blender, "call", fake_call)

    def add(kind, meta):
        path = svc.storage.new_asset_path(pid, kind, ".png" if kind == "image" else ".glb", "hero")
        path.write_bytes(b"x")
        return svc.storage.add_asset(pid, kind, path, name="hero", source="blender", meta=meta)

    return svc, pid, add, calls


def test_spritesheet_review_sends_contact_sheet_and_row_legend(review):
    svc, pid, add, calls = review
    sheet = add("image", {"purpose": "spritesheet", "sheet": SHEET})
    verdict = asyncio.run(svc.critique_animation(pid, sheet["id"], "黑衣骑士，攻击干脆"))
    assert {key: value for key, value in verdict.items() if key != "evidence"} == VERDICT
    saved = svc.storage.project_dir(pid) / verdict["evidence"]["frames"][0]["path"]
    assert saved.is_file()  # Contact sheet survives the temporary render directory.
    assert [op for op, _ in calls] == ["contact_sheet"]
    assert calls[0][1] | {"png": None, "out_png": None} == {"png": None, "out_png": None, "frame_width": 48,
                                                             "frame_height": 96, "rows": 2, "columns": 4}
    request = svc.model.requests[-1]
    assert request["model"] == "vision-x"
    text_part, label, image = request["messages"][0]["content"]
    assert label["text"] == "动作总览"
    text = text_part["text"]
    assert "黑衣骑士" in text and "视角：side" in text
    assert "第 1 行 idle：4 帧，时长 0.375 秒，loop=true" in text and "第 2 行 death：6 帧" in text
    assert image["image_url"]["url"].startswith("data:image/png;base64,")
    assert "动作体检" not in text


def test_motion_peaks_guide_visual_review_without_overriding_the_verdict(review):
    svc, pid, add, _ = review
    manifest = {"motion_checks": [
        {"row": 0, "available": False, "reason": "unavailable"},
        {"row": 1, "available": True, "peaks": [
            {"column": 2, "signals": [{"kind": "stretch", "bone": "untrusted-name"}, {"kind": "torso"}, {"kind": "floor"}]},
            {"column": 6, "signals": [{"kind": "compression"}]},
            {"column": 3, "signals": [{"kind": "untrusted-label"}]}]},
    ]}
    sheet = add("image", {"sheet": {**SHEET, "render_manifest": manifest}})
    verdict = asyncio.run(svc.critique_animation(pid, sheet["id"], "刻意夸张的动作"))
    assert verdict["decision"] == "accept" and verdict["issues"] == VERDICT["issues"]
    assert verdict["evidence"]["render_manifest"] == manifest
    prompt = svc.model.requests[-1]["messages"][0]["content"][0]["text"]
    assert "第 2 行第 3 格（拉伸、手臂进入躯干估算区、低于静止底面）" in prompt and "勿仅凭指标判退" in prompt
    assert "untrusted-" not in prompt and "第 7 格" not in prompt


def test_animated_model_review_renders_first_and_hard_render_issues_force_revise(review):
    svc, pid, add, calls = review
    model = add("model", {"clips": [{"name": "idle", "duration": 0.5, "channels": 3}]})
    verdict = asyncio.run(svc.critique_animation(pid, model["id"], "骑士"))
    assert [op for op, _ in calls] == ["sprites", "contact_sheet"]
    assert calls[0][1]["view"] == "three_quarter" and calls[0][1]["clips"] == ["idle"]
    assert verdict["decision"] == "revise"  # 视觉模型说 accept，但渲染发现空白帧
    assert verdict["issues"][0]["source"] == "render" and verdict["issues"][0]["severity"] == "high"
    assert verdict["issues"][1] == VERDICT["issues"][0]
    assert verdict["evidence"]["render_manifest"]["camera"]["lens"] == 50
    assert verdict["evidence"]["render_manifest"]["frames"][0]["clip"] == "idle"
    assert "视角：three_quarter" in svc.model.requests[-1]["messages"][0]["content"][0]["text"]


def test_review_rejects_static_models_and_accepts_sheets_without_renderers(review, monkeypatch):
    svc, pid, add, _ = review
    static = add("model", {})
    from test_rigging import make_glb
    svc.storage.asset_path(pid, static).write_bytes(make_glb())
    with pytest.raises(ValueError, match="精灵图或带动画剪辑的模型"):
        asyncio.run(svc.critique_animation(pid, static["id"], "x"))
    monkeypatch.setattr(svc.blender, "executable", lambda: None)
    monkeypatch.setattr(svc.engines["web"], "browser", lambda: None)
    sheet = add("image", {"sheet": SHEET})
    Image.new("RGBA", (192, 192)).save(svc.storage.asset_path(pid, sheet))
    result = asyncio.run(svc.critique_animation(pid, sheet["id"], "x"))
    evidence = svc.storage.project_dir(pid) / result["evidence"]["frames"][0]["path"]
    with Image.open(evidence) as contact:
        assert contact.size == (384, 384) and contact.getpixel((0, 0))[:3] == (128, 128, 128)
    with pytest.raises(ValueError, match="Blender 或本机 Edge / Chrome"):
        asyncio.run(svc.critique_animation(pid, add("model", {"clips": [{"name": "idle"}]})["id"], "x"))


def test_producer_sees_animation_pipeline_availability(services, monkeypatch):
    svc = services(lambda m, t: reply("ok"))
    team = Team(svc)
    project = svc.storage.create_project("横版", "godot", "2d")
    monkeypatch.setattr(svc.blender, "executable", lambda: None)
    monkeypatch.setattr(svc.engines["web"], "browser", lambda: None)
    roster = team._roster(project, None)
    assert "# 角色动画管线" in roster and "rig_and_animate）：不可用：未配置 Tripo 或 Meshy" in roster
    assert "review_animation）：不可用：请配置 Blender 或 Edge / Chrome" in roster
    monkeypatch.setattr(svc.engines["web"], "browser", lambda: "edge")
    assert "review_animation）：可用（本机浏览器 / three.js）" in team._roster(project, None)
    svc.settings.update({"model3d": {"meshy": {"api_key": "k"}}})
    assert "rig_and_animate）：可用（Meshy；" in team._roster(project, None)
    monkeypatch.setattr(svc.blender, "executable", lambda: "blender")
    assert "review_animation）：可用（Blender）" in team._roster(project, None)
    # 团队里没有建模师时不提
    custom = {"context": {"team": {"name": "精简", "description": "", "instructions": "", "skill_ids": [],
                                   "members": [{"role": r, "instructions": ""} for r in ("producer", "godot_engineer")]}}}
    assert "角色动画管线" not in team._roster(project, custom)
