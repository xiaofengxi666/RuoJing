"""GameMind's opening art switch must not change gameplay, tools, previews or delivery."""
import base64
import hashlib
import json

import pytest

from conftest import reply
from ruojing.runtime.mind_delivery import _paired_frames
from ruojing.runtime.native_images import attach_native_images
from ruojing.runtime.playtest_images import mind_frames
from ruojing.runtime.web_creation import (
    MIND_ART_REVIEW, PREVIEW_ART_NOTES, begin_delivery, delivery_shortcut, mind_art_guidance,
    mind_brief, mind_prompt_context, preview_review,
)
from ruojing.skill_context import skill_section
from test_mind_delivery import create, prototype


@pytest.mark.parametrize("silent", [True, False])
@pytest.mark.parametrize("goal,check", [
    ("做一个经营策略游戏", "验证读局面行动"),
    ("做一个互动小说", "核对后续人物"),
    ("做一个节奏游戏", "共用时钟"),
    ("做一个相邻格拼图", "撤销同步恢复棋面和计数"),
    ("做一个游戏《棋盘》，不要分支剧情", "重玩时验证不同选择"),
])
def test_only_art_can_be_removed(goal, check, silent):
    guided = mind_brief(prompt=goal, silent=silent, art_guidance=True)
    free = mind_brief(prompt=goal, silent=silent, art_guidance=False)
    assert mind_brief(prompt=goal, silent=silent) == free
    art = mind_art_guidance(goal)
    assert guided.count(art) == 1 and guided.replace(art, "") == free
    assert all(t not in free for t in ("绘本", "光影", "光线", "画风", "构图", "小图标", "安静的实底",
                                      "判定点旁", "留白", "预览范围", "代价和收益", "层次", "drawScene", "20px"))
    assert all(t in free for t in (check, "bootstrapGame", "320×568", "tuning.json", "重开", "离线打包"))
    assert ("audio.prepare" in free) is not silent


def test_automatic_reference_filter_preserves_explicit_and_local_guidance():
    run = {"game_production": {"game_mind": True, "game_mind_art_guidance": False}}
    items = [{"id": k, "builtin": True} for k in ("game-art", "game-modeling", "game-qa")]
    snapshot = dict(skills=items, knowledge=[{"title": "自定义的美术要求"}])
    assert mind_prompt_context(snapshot, run, None) == {**snapshot, "skills": items[2:]}
    for add in (dict(skill_ids=["game-art"]), dict(skill_ids=["game-modeling"])):
        for ref in (mind_prompt_context(snapshot, {**run, **add}, None), mind_prompt_context(snapshot, run, add)):
            assert add["skill_ids"][0] in [item["id"] for item in ref["skills"]]
    for entry in ({"builtin": False}, {"project_presets": ["custom"]}, {"plugin_id": "custom"}):
        custom = {"skills": [{**items[0], **entry}]}
        assert mind_prompt_context(custom, run, None) == custom
    assert mind_prompt_context(snapshot, {}, None) is snapshot
    assert len(snapshot["skills"]) == 3


@pytest.mark.parametrize("shortcut", [False, True])
def test_preview_switch_removes_only_art_text_once_and_keeps_old_tasks(shortcut):
    from types import SimpleNamespace

    def message(**policy):
        entry = dict(run_id="current", revision="new", device="mobile", ok=True,
                     scenario=dict(entry="index.html"), screenshots=[dict(file="start.png")])
        ctx = SimpleNamespace(run_id="current", project={}, state=dict(
            game_production=policy, playtests={"p": entry}))
        agent = SimpleNamespace(ctx=ctx, execution=dict(step=3, mind_opening=shortcut), _history=[],
                                result=SimpleNamespace(diagnostics={}))
        begin_delivery(agent)
        begin_delivery(agent)
        only, = agent._history
        return only["content"]

    original = message(game_mind=True)
    assert original == message(game_mind=True, game_mind_preview_guidance=True)
    assert MIND_ART_REVIEW in original
    if shortcut:
        assert original == delivery_shortcut()
    for paragraph in PREVIEW_ART_NOTES:
        assert original.count(paragraph) == 1
        original = original.replace(paragraph, "")
    assert original == message(game_mind=True, game_mind_preview_guidance=False)
    assert all(s in original for s in ("操作前后", "连击", "small_text", "重开入口", "断言", "探索只用于诊断"))
    assert message() == message(game_mind_preview_guidance=False) == message(game_mind_preview_guidance=True)


@pytest.mark.parametrize("after", [True, False])
def test_real_maker_first_turn_and_unscaled_preview_in_both_arms(services, after):
    goal = "从零做一款原创的种树经营策略游戏。"
    firsts = []
    for guided in (True, False):
        def script(messages, tools):
            return prototype() if len(service.model.requests) == 1 else reply("已检查样例。")

        service = services(script)
        service.settings.update({
            "llm": {"model": "seer", "model_limits": [
                {"pattern": "seer", "context_window": 200000, "max_output": 4096, "vision": True}]},
            "agent": {"web_game_mind_art_guidance": guided, "web_game_mind_preview_guidance": after,
                      "native_image_input": True},
        })
        project = service.storage.create_project("林地", "web", "2d")
        if not service.engine_for(project).browser():
            pytest.skip("Chromium unavailable")
        run = create(service, project, prompt=goal)
        assert run["game_production"]["game_mind_art_guidance"] is guided
        assert run["game_production"]["game_mind_preview_guidance"] is after
        assert run["runtime_settings"]["web_game_mind_preview_guidance"] is after
        first, preview = service.model.requests[:2]
        firsts.append((first, run))
        initial = first["messages"][0]["content"]
        assert ("game-art v" in initial) is guided and ("game-modeling v" in initial) is guided
        assert ("精细的像素绘景" in initial) is guided
        assert "game-qa v" in initial and "web-game v" in initial
        assert MIND_ART_REVIEW not in initial
        assert any(m["content"] == delivery_shortcut(preview_review(after)) for m in preview["messages"])
        assert any(MIND_ART_REVIEW in str(m["content"]) for m in preview["messages"]) is after
        images = [base64.b64decode(p["image_url"]["url"].split(",", 1)[1])
                  for msg in preview["messages"] if isinstance(msg.get("content"), list)
                  for p in msg["content"] if p.get("type") == "image_url"]
        diag = run["tasks"][0]["diagnostics"]["mind_preview"]
        folder = service.storage.project_dir(project["id"]) / "runtime/playtests" / diag["evidence_id"]
        raw = json.loads((folder / "report.json").read_bytes())
        assert "init({tuning,audio,rule})" in initial
        assert "首玩未发现可推演条件" in str(preview["messages"])
        assert raw["co_play"] == dict(inspect=True, tuning=False, pause="missing", predicates=False,
                                      declared=0, evaluated=0, unmet=0)
        assert diag["ok"] and len(images) == 3
        assert all((s["width"], s["height"]) == (320, 568) for s in raw["screenshots"])
        assert {hashlib.sha256(b).hexdigest() for b in images} == {s["sha256"] for s in raw["screenshots"]}

    (a, run), (b, _) = firsts
    assert a["tools"] == b["tools"]
    prompt = a["messages"][0]["content"].replace(mind_art_guidance(goal), "")
    for item in run["context"]["skills"]:
        if item["id"] in ("game-art", "game-modeling"):
            prompt = prompt.replace(skill_section(item) + "\n\n", "")
    assert prompt == b["messages"][0]["content"]
    assert a["messages"][1:] == b["messages"][1:]


def test_dual_device_raw_images_are_ordered_checked_and_kept_together(services):
    from PIL import Image

    svc = services(lambda *_: reply("ok"))
    pid = svc.storage.create_project("帧验证", "web", "2d")["id"]
    project = svc.storage.project_dir(pid)
    devices = {}
    for device, dims in (("mobile", (390, 844)), ("desktop", (1440, 900))):
        name = "pt_" + device
        folder = project / "runtime/playtests" / name
        folder.mkdir(parents=True)
        frames = []
        for i in range(4):
            file = folder / f"{i}.png"
            Image.new("RGB", dims, (i * 30, 110, 255)).save(file)
            frames.append(dict(step_index=i - 1, file=file.name, width=dims[0], height=dims[1],
                               sha256=hashlib.sha256(file.read_bytes()).hexdigest()))
        report = dict(id=name, revision="r", device=device, ok=True, checks=[], screenshots=frames,
                      scenario={"steps": [{}, {}, {}]}, world_model={"visual_check": dict(
                          step=2, step_indices=[0, 1], before_file="1.png", after_file="2.png")})
        refs = devices[device] = mind_frames(svc.storage, pid, report)
        assert len(refs) == 4 and [ref["sha256"] for ref in refs[:2]] == [f["sha256"] for f in frames[1:3]]
        for ref in refs:
            assert ref["path"].startswith("runtime/visual/") and "实机原图" in ref["label"]
            assert (ref["width"], ref["height"]) == dims
        failed = dict(report, ok=False, checks=[{"step": 2, "passed": False}])
        assert mind_frames(svc.storage, pid, failed)[0]["sha256"] == frames[3]["sha256"]
        frames[1]["width"] += 1
        with pytest.raises(ValueError, match="已改变"):
            mind_frames(svc.storage, pid, report)
        frames[1]["width"] -= 1
        (folder / "1.png").write_bytes((folder / "0.png").read_bytes())
        with pytest.raises(ValueError, match="已改变"):
            mind_frames(svc.storage, pid, report)

    group = _paired_frames(devices)
    assert group == devices["mobile"][:2] + devices["desktop"][:2]
    assert _paired_frames({"mobile": devices["mobile"], "desktop": []}) == devices["mobile"]
    assert _paired_frames({}) == []
    result = attach_native_images([dict(role="user", content="实测", _images=group)], svc.storage, pid, enabled=True)
    sent = [p for p in result[-1]["content"] if p.get("type") == "image_url"]
    assert len(sent) == 4
