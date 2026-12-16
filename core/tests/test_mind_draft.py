"""Maker controls the first pass. Only independent, complete routes count towards delivery."""
import json
from types import SimpleNamespace

import pytest

from conftest import call, reply
from ruojing.runtime import mind_draft
from ruojing.runtime.web_creation import mind_prompt_context
from test_mind_delivery import complete_prototype, create, example


def preview(device):
    actions = [dict(action="key", key="Enter"), dict(action="key", key="Space")] if device == "desktop" else [
        dict(action="touch", selector="#start"), dict(action="touch", selector="#act")]
    return call("play_game", name="自主试玩", device=device, steps=[
        dict(**action, label="开始" if not i else "种植", capture=True) for i, action in enumerate(actions)])


@pytest.mark.parametrize("manual", [True, False])
def test_maker_can_keep_working_after_play_and_only_later_deliver(services, manual):
    def script(messages, tools):
        if tools:
            index = len([r for r in service.model.requests if r["tools"]])
            if index == 1:
                return complete_prototype()
            if manual and index in (2, 3):
                return reply("", preview("desktop" if index == 2 else "mobile"))
            if index == (4 if manual else 2):
                return reply("初稿完成。")
            if index == (5 if manual else 3):
                return reply("", call("write_file", path="playthrough.json",
                                      content=json.dumps(example(), ensure_ascii=False)))
        return reply("等待核验")

    service = services(script)
    assert service.settings.get("agent.web_game_mind_draft") is False
    service.settings.update({"agent": {"web_game_mind_draft": True, "web_game_mind_art_guidance": True,
                                       "web_game_mind_preview_guidance": True}})
    project = service.storage.create_project("林地", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    run = create(service, project, prompt="从零做一个静音游戏，种两棵树。")
    assert run["game_production"].get("game_mind_draft"), run["game_production"].keys()
    task = run["tasks"][0]
    diag = task["diagnostics"]
    requests = [r for r in service.model.requests if r["tools"]]
    boundary = 4 if manual else 2
    assert len(requests) > boundary, (run["status"], run.get("error"), diag.get("mind_draft"))
    for r in requests[:boundary]:
        assert set(r["tools"]) == mind_draft.DRAFT_TOOLS, r["tools"]
        text = str(r["messages"])
        assert "自主起稿" in text and "playthrough.json" not in text
        assert "选择前" in text and "行动后" in text
        assert "本次固定验收清单" not in text and "bindMovementKeyboard" not in text
        assert "精细的像素绘景" not in text and "game-art v" not in text
    after = requests[boundary]
    assert "save_production_contract" in after["tools"]
    assert "本次固定验收清单" in str(after["messages"])
    assert "playthrough.json" in str(after["messages"]) and "遮住说明文字" not in str(after["messages"])
    assert "mind_preview" not in diag
    assert diag["mind_draft"]["reason"] == "maker"
    previews = diag["mind_draft"]["previews"]
    assert [p["device"] for p in previews] == (["desktop", "mobile"] if manual else [])
    assert all(p["ok"] for p in previews)
    assert bool(diag.get("free_preview")) == manual
    if manual:
        assert diag["mind_context_saved"]["preview_chars"] > 0
        for preview_entry in previews:
            receipt, = [json.loads(m["content"]) for m in after["messages"]
                        if m["role"] == "tool" and preview_entry["id"] in m["content"]]
            assert receipt["id"] == preview_entry["id"] and receipt["evidence_scope"] == "choice_preview"
            assert "原图已归档" in receipt["note"] and "不计入交付" in receipt["note"]
    else:
        assert "mind_context_saved" not in diag
    assert not {p["id"] for p in previews}.intersection(p["id"] for p in task["playtests"])
    assert len(task["playtests"]) == 2
    assert diag["mind_delivery"][0]["status"] == "played"
    assert all(task["engine_checks"][a]["ok"] for a in ("validate", "run"))
    assert run["status"] != "completed"  # No valid independent review.


def test_draft_does_not_remove_selected_skills_or_user_material():
    snapshot = dict(skills=[dict(id="game-design", builtin=True), dict(id="game-art", builtin=True),
                            dict(id="web-game", builtin=True), dict(id="private", builtin=False),
                            dict(id="team", builtin=True, team_presets=["artist"])])
    run = dict(game_production=dict(game_mind=True, game_mind_draft=True), skill_ids=["game-art"])
    filtered = mind_prompt_context(snapshot, run, {"skill_ids": ["web-game"]})
    assert [s["id"] for s in filtered["skills"]] == ["game-art", "web-game", "private", "team"]
    assert len(snapshot["skills"]) == 5


@pytest.mark.parametrize("reason", ["budget", "pages", "steering"])
def test_handoff_once_without_fabricating_playtest(reason):
    ctx = SimpleNamespace(state=dict(game_production=dict(silent=True), used_playtest_pages=4 if reason=="pages" else 0),
                          services=SimpleNamespace(storage=SimpleNamespace(game_revision=lambda _: "rev")),
                          project_id="p", run_id="r", emit=lambda *_: None, budget_phase=None)
    state = dict(step=6 if reason == "budget" else 2, mind_opening=True, mind_drafting=True,
                 steering_seen=reason == "steering")
    agent = SimpleNamespace(ctx=ctx, execution=state, max_steps=11, _history=[], result=SimpleNamespace(diagnostics={}))
    mind_draft.check_progress(agent)
    mind_draft.check_progress(agent)
    assert len(agent._history) == 1 and state["mind_draft_done"] and not state.get("free_preview_seen")
    assert agent.result.diagnostics["mind_draft"]["reason"] == reason
    assert ("playthrough.json" in agent._history[0]["content"]) == (reason != "steering")


@pytest.mark.parametrize("steered", [True, False])
def test_failed_preload_never_promises_assisted_delivery(steered):
    ctx = SimpleNamespace(state=dict(game_production=dict(silent=True)),
                          services=SimpleNamespace(storage=SimpleNamespace(game_revision=lambda _: "rev")),
                          project_id="p", run_id="r", emit=lambda *_: None)
    agent = SimpleNamespace(ctx=ctx, execution=dict(step=1, steering_seen=steered),
                            _history=[], result=SimpleNamespace(diagnostics={}))
    mind_draft.handoff(agent, "fallback")
    msg = agent._history[0]["content"]
    assert "playthrough.json" not in msg and "已取得首版" not in msg
    assert ("save_production_contract" in msg) is not steered


def test_draft_shares_current_turn_only_without_changing_original_images():
    from ruojing.runtime.native_images import REFS_KEY, retire_native_images

    history = [dict(role="tool", _images=["prior"]), dict(role="assistant")]
    original = []
    for device in ["desktop", "mobile"]:
        refs = [f"{device}{i}" for i in range(4)]
        original.append(refs)
        history.append(dict(role="tool", _tool_receipt=dict(tool_name="play_game"), _images=refs))
        mind_draft.share_preview_slots(history)
        retire_native_images(history)
        if device == "desktop":
            assert history[-1][REFS_KEY] == refs and REFS_KEY not in history[0]
    assert all(len(group) == 4 for group in original)
    assert [m[REFS_KEY] for m in history[-2:]] == [group[:2] for group in original]


def test_marked_in_game_frames_survive_draft_selection_with_replay():
    from ruojing.runtime.playtest_images import playtest_panels

    steps = [dict(capture=i in (1, 2, 3, 4)) for i in range(6)]
    shots = [dict(file=f"{i}.png", step_index=i, sha256=str(i)) for i in (-1, 1, 2, 3, 4, 5)]
    report = dict(scenario=dict(steps=steps), screenshots=shots, ok=True, checks=[])
    assert [p[0] for p in playtest_panels(report, draft=True) if p[2] == "capture"] == [1, 2, 3, 4]
    assert not any(p[2] == "capture" for p in playtest_panels(report))
    report.update(ok=False, checks=[dict(step=5, passed=False)])
    assert any(p[2] == "fail" for p in playtest_panels(report, draft=True))
