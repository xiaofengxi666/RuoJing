import asyncio
import base64
import hashlib
import json

import pytest
from conftest import call, reply, tool_results

from ruojing.llm import LLMError
from ruojing.runtime.agent import Agent
from ruojing.runtime.rollout import SessionJournal
from ruojing.runtime.native_images import (attach_native_images, image_input_rejected, native_image, native_vision_supported,
                                           retire_native_images, REFS_KEY)
from ruojing.runtime.playtest_images import _contact_sheet, playtest_image, playtest_panels
from ruojing.runtime.tools import ToolContext, registry
from ruojing.visual import snapshot_image

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC")

VISION = [{"pattern": "seer", "context_window": 200000, "max_output": 4096, "vision": True}]


def _prepared(svc, pid):
    directory = svc.storage.project_dir(pid) / "runtime/visual/test"
    shot = directory / "shot.png"
    shot.parent.mkdir(parents=True, exist_ok=True)
    shot.write_bytes(PNG)
    prepared, _ = snapshot_image(svc.storage, pid, shot, directory, "current")
    return prepared


def test_native_vision_uses_explicit_declarations_for_unknown_models():
    assert native_vision_supported({"model": "seer"}, "seer", VISION) is True
    assert native_vision_supported({"model": "seer"}, "seer", ()) is False  # undeclared keeps the vision model
    assert native_vision_supported({"managed_cloud": True, "model": "seer"}, "seer", VISION) is False


@pytest.mark.parametrize("model", ["qwen-vl-max", "Qwen2.5-VL-72B-Instruct", "qwen3-vl-plus",
                                   "gpt-4o-mini-2024-07-18", "gpt-4.1", "gpt-5", "claude-sonnet-4-20250514",
                                   "gemini-2.5-pro"])
def test_native_auto_detection_honors_selected_route_and_opt_out(model):
    cfg = {"model": "qwen-plus"}
    assert native_vision_supported(cfg, model)
    assert not native_vision_supported({"model": model}, "qwen-plus")
    assert not native_vision_supported({"managed_cloud": True}, model)
    assert not native_vision_supported({"model_limits": [{"pattern": model, "vision": False}]}, model)
    assert not native_vision_supported(cfg, "other-" + model)
    assert not native_vision_supported(cfg, model + "-text")


@pytest.mark.parametrize("status,message,can_retry", [
    (400, "This model does not support image input", True),
    (422, "Invalid content type. image_url is only supported by certain models.", True),
    (400, "该模型不支持图片输入", True),
    (400, "Invalid tool arguments", False),
    (400, "invalid image_url format", False),
    (400, "unsupported image format", False),
    (401, "image input not supported", False),
    (429, "image input not supported", False),
    (500, "image input not supported", False),
])
def test_native_retry_only_when_the_provider_rejected_vision(status, message, can_retry):
    assert image_input_rejected(LLMError(message, status=status)) is can_retry
    assert not image_input_rejected(LLMError(message, status=status, code="context_limit"))


def test_native_image_reference_is_bounded_and_hash_checked(services):
    svc = services(lambda m, t: None)
    pid = svc.storage.create_project("看图", "web", "2d")["id"]
    ref = native_image(svc.storage, pid, _prepared(svc, pid), "当前图片")
    assert ref["path"].startswith("runtime/visual/") and ref["mime"] in {"image/png", "image/jpeg"}
    assert len(ref["sha256"]) == 64 and ref["width"] >= 1

    messages = [{"role": "assistant", "tool_calls": [{"id": "c1", "function": {"name": "view_image", "arguments": "{}"}}]},
                {"role": "tool", "tool_call_id": "c1", "content": "已准备图片", REFS_KEY: [ref]}]
    sent = attach_native_images(messages, svc.storage, pid, enabled=True)
    assert REFS_KEY not in sent[1]
    attachment = sent[-1]
    assert attachment["role"] == "user"
    assert any(p.get("type") == "image_url" for p in attachment["content"])

    # Tampering with the file on disk drops the image and leaves a note instead.
    svc.storage.project_dir(pid).joinpath(ref["path"]).write_bytes(PNG + b"x")
    changed = attach_native_images(messages, svc.storage, pid, enabled=True)
    assert all(p.get("type") != "image_url" for m in changed for p in (m.get("content") or []) if isinstance(p, dict))
    assert "未发送" in changed[1]["content"]


def test_disabled_model_sends_no_image_and_explains(services):
    svc = services(lambda m, t: None)
    pid = svc.storage.create_project("看图", "web", "2d")["id"]
    ref = native_image(svc.storage, pid, _prepared(svc, pid), "当前图片")
    messages = [{"role": "assistant", "tool_calls": [{"id": "c1", "function": {"name": "view_image", "arguments": "{}"}}]},
                {"role": "tool", "tool_call_id": "c1", "content": "已准备图片", REFS_KEY: [ref]}]
    sent = attach_native_images(messages, svc.storage, pid, enabled=False)
    assert all(m["role"] != "user" or isinstance(m["content"], str) for m in sent)
    assert "未声明支持图片" in sent[1]["content"]


def test_only_the_newest_images_are_retained(services):
    svc = services(lambda m, t: None)
    pid = svc.storage.create_project("看图", "web", "2d")["id"]
    refs = [native_image(svc.storage, pid, _prepared(svc, pid), f"图{i}") for i in range(5)]
    history = []
    for i, ref in enumerate(refs):
        history.append({"role": "tool", "tool_call_id": f"c{i}", "content": "图", REFS_KEY: [ref]})
    retire_native_images(history, limit=3)
    kept = [m for m in history if REFS_KEY in m]
    assert len(kept) == 3 and kept == history[-3:]
    assert "不再随请求发送" in history[0]["content"]


def test_replayed_view_image_result_keeps_its_image_reference(services, monkeypatch):
    captured = []

    def script(messages, tools):
        if not tool_results(messages):
            return reply("", call("view_image", asset_id="", path="images/hero.png", question="画面干净吗？"))
        captured.append(json.loads(json.dumps(messages)))
        return reply("看过了。")

    svc = services(script)
    svc.settings.update({"llm": {"model": "seer", "model_limits": VISION},
                         "agent": {"native_image_input": True}})
    pid = svc.storage.create_project("看图", "web", "2d")["id"]
    svc.storage.write_game_bytes(pid, "images/hero.png", PNG)
    role = svc.roles["web_engineer"]

    def make():
        ctx = ToolContext(svc, pid, run_id="r_native", task_id="t1", role=role.id, session_id="task:t1")
        return Agent(role, svc.model, registry, ctx, system="s")

    append = SessionJournal.append

    def crash_after_durable_result(self, kind, data):
        append(self, kind, data)
        if kind == "tool.completed":
            raise asyncio.CancelledError

    monkeypatch.setattr(SessionJournal, "append", crash_after_durable_result)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(make().run("看看首页"))
    monkeypatch.setattr(SessionJournal, "append", append)
    assert not captured

    result = asyncio.run(make().run("看看首页"))
    assert result.status == "completed"
    images = [p for m in captured[-1] if m["role"] == "user" and isinstance(m["content"], list)
              for p in m["content"] if p.get("type") == "image_url"]
    assert len(images) == 1  # the replayed tool result still carries its hashed reference
    assert any(e["type"] == "tool.completed" and e["data"].get("replayed") for e in svc.bus.history("r_native"))


def test_view_image_native_branch_attaches_to_main_request(services):
    captured = {}

    def script(messages, tools):
        results = tool_results(messages)
        if not results:
            return reply("", call("view_image", asset_id="", path="images/hero.png", question="画面干净吗？"))
        captured["messages"] = json.loads(json.dumps(messages))
        return reply("我看到一个纯色方块，布局正常。")

    svc = services(script)
    svc.settings.update({"llm": {"model": "seer", "model_limits": VISION},
                         "agent": {"native_image_input": True}})
    pid = svc.storage.create_project("看图", "web", "2d")["id"]
    svc.storage.write_game_bytes(pid, "images/hero.png", PNG)
    role = svc.roles["web_engineer"]
    result = asyncio.run(Agent(role, svc.model, registry, ToolContext(svc, pid, run_id="r1", task_id="t1", role=role.id),
                               system="s").run("看看首页"))
    assert result.status == "completed"
    # The vision model was never called; only the two scripted main-model turns ran.
    assert len(svc.model.requests) == 2
    user_images = [p for m in captured["messages"] if m["role"] == "user" and isinstance(m["content"], list)
                   for p in m["content"] if p.get("type") == "image_url"]
    assert len(user_images) == 1
    assert user_images[0]["image_url"]["url"].startswith("data:image/")


@pytest.mark.parametrize("enabled,declared", [(True, True), (False, True), (True, False)])
def test_play_game_attaches_only_verified_frames_for_opted_in_models(services, scripted_playtesting, enabled, declared):
    def script(messages, tools):
        if not tool_results(messages):
            return reply("", call("play_game", name="试玩反馈", device="mobile", steps=[dict(action="inspect", label="首屏")]))
        return reply("已检查。")

    svc = services(script)
    svc.settings.update({"llm": {"model": "seer", "model_limits": VISION if declared else []},
                         "agent": {"native_image_input": enabled}})
    pid = svc.storage.create_project("试玩附件", "web", "2d")["id"]
    svc.ensure_scaffold(pid)
    ctx = ToolContext(svc, pid, run_id="r_frames", task_id="t1", role="web_engineer")
    agent = Agent(svc.roles[ctx.role], svc.model, registry, ctx, system="s")
    result = asyncio.run(agent.run("试玩手机首屏"))
    assert result.status == "completed" and len(svc.model.requests) == 2
    messages = svc.model.requests[-1]["messages"]
    assert ("data:image/" in json.dumps(messages)) == (enabled and declared)
    assert "data:image/" not in json.dumps(agent.journal.events)
    assert "data:image/" not in json.dumps(agent._history)
    summary, = ctx.state["playtests"].values()
    assert summary["ok"] and "visual_review" not in summary
    refs = [ref for message in agent._history for ref in message.get(REFS_KEY, [])]
    assert len(refs) == int(enabled and declared)
    if refs:
        assert refs[0]["path"].startswith("runtime/visual/") and summary["id"] in refs[0]["label"]
        original = svc.storage.project_dir(pid) / summary["directory"] / "frame.png"
        original.write_bytes(PNG + b"modified")
        with pytest.raises(ValueError, match="截图已改变"):
            playtest_image(svc.storage, pid, summary)


def test_playtest_panels_keep_failure_and_order_even_when_the_burst_is_archived_last():
    shots = [dict(step_index=index, file=str(index)) for index in range(-1, 7)]
    shots.append(dict(step_index=1, sequence=[dict(file=f"burst-{index}", sha256=str(index)) for index in range(4)]))
    steps = [{}, dict(purpose="core"), dict(purpose="peak"), {}, {}, dict(expect=dict(area="ending")), {}]
    panels = playtest_panels(dict(screenshots=shots, checks=[dict(step=4, passed=False)], scenario=dict(steps=steps)))
    assert [tag for _, _, tag, _ in panels] == ["open", *["burst"] * 4, "peak", "fail", "ending"]
    assert [frame["file"] for _, _, _, frame in panels[1:5]] == [f"burst-{index}" for index in range(4)]


def test_playtest_panels_collapse_only_consecutive_identical_burst_frames_without_mutating_evidence():
    frames = [dict(sha256=digest, elapsed_ms=100 * index) for index, digest in enumerate("abba")]
    screenshots = [dict(step_index=0, sha256="a"), dict(step_index=0, sequence=frames)]
    scenario = dict(steps=[dict(purpose="core", burst=True)])
    panels = playtest_panels(dict(screenshots=screenshots, checks=[], scenario=scenario))
    assert [number for _, number, _, _ in panels] == [1, 2, 4]
    assert panels[1][-1] == dict(sha256="b", elapsed_ms=100, last_number=3, last_ms=200)
    assert "last_ms" not in frames[1]


def _paired_playtest():
    frames = [dict(file=f"still-{i}.png", step_index=i, sha256=str(i)) for i in range(-1, 5)]
    frames[1]["sha256"] = frames[2]["sha256"]  # Two distinct steps can look identical.
    frames.append(dict(step_index=1, sequence=[dict(file=f"burst-{i}", sha256=str(i)) for i in range(1, 10)]))
    steps = [{}, dict(purpose="core", burst=True), {}, dict(purpose="peak"), dict(expect=dict(area="ending"))]
    pair = dict(step=2, step_indices=[0, 1], before_file="still-0.png", after_file="still-1.png")
    return dict(ok=True, checks=[], screenshots=frames, scenario=dict(steps=steps), world_model=dict(visual_check=pair))


def test_maker_keeps_both_exact_input_stills_beside_an_oversubscribed_burst():
    report = _paired_playtest()
    snapshot = json.dumps(report)
    panels = playtest_panels(report)
    assert len(panels) == 8
    assert [shot["file"] for *_, shot in panels[:2]] == ["still-0.png", "still-1.png"]
    assert [p[2] for p in panels] == ["before input", "after input", "open", "burst", "burst", "burst", "peak", "ending"]
    assert [p[1] for p in panels if p[2] == "burst"] == [2, 3, 4]
    assert json.dumps(report) == snapshot


@pytest.mark.parametrize("change", [
    {"step": True}, {"step": 0}, {"step": 12}, {"step_indices": [0, 2]},
    {"before_file": "still-1.png"}, {"after_file": "burst-1"}, {"after_file": "../other.png"},
])
def test_mismatched_game_mind_references_keep_the_normal_sheet(change):
    report = _paired_playtest()
    report["world_model"]["visual_check"].update(change)
    panels = playtest_panels(report)
    del report["world_model"]
    assert panels == playtest_panels(report)


@pytest.mark.parametrize("failure", ["status", "check", "label", "duplicate"])
def test_game_mind_never_displaces_failed_steps_or_guesses_ambiguous_stills(failure):
    report = _paired_playtest()
    if failure == "status":
        report["ok"] = False
    elif failure == "check":
        report["checks"].append(dict(step=2, passed=False))
    elif failure == "label":
        report["screenshots"][3]["label"] = "操作失败：按钮不可见"
    else:
        report["screenshots"].append(dict(report["screenshots"][1]))
    panels = playtest_panels(report)
    del report["world_model"]
    assert panels == playtest_panels(report)
    if failure in ("check", "label"):
        assert any(p[:3] == (2, 0, "fail") for p in panels)


def test_maker_input_sheet_includes_the_opening_and_validates_archived_bytes(tmp_path):
    report = _paired_playtest()
    report["screenshots"] = report["screenshots"][:2]
    report["world_model"]["visual_check"].update(step=1, step_indices=[-1, 0],
                                                 before_file="still--1.png", after_file="still-0.png")
    digest = hashlib.sha256(PNG).hexdigest()
    for shot in report["screenshots"]:
        shot.update(width=1, height=1, sha256=digest)
        (tmp_path / shot["file"]).write_bytes(PNG)
    panels = playtest_panels(report)
    assert [p[:3] for p in panels] == [(-1, 0, "before input"), (0, 0, "after input")]
    _contact_sheet(tmp_path, panels)
    assert all(file.read_bytes() == PNG for file in tmp_path.iterdir())
    (tmp_path / "still--1.png").write_bytes(PNG + b"changed")
    with pytest.raises(ValueError, match="截图已改变"):
        _contact_sheet(tmp_path, panels)


@pytest.mark.parametrize("phase,expected", [("lost", [3, 4]), ("won", [3, 4]), ("playing", [4, 5])])
def test_untagged_route_shows_the_outcome_and_preceding_action_before_a_restart(phase, expected):
    shots = [dict(step_index=index, state=dict(phase=phase if index == 4 else "playing")) for index in range(-1, 6)]
    panels = playtest_panels(dict(screenshots=shots, checks=[], scenario=dict(steps=[{}] * 6)))
    assert [index for index, _, _, _ in panels] == [-1, 0, *expected]


def test_saved_ice_routes_return_frames_and_rearm_diagnosis_before_first_model_request(services):
    from copy import deepcopy
    from ruojing.runtime.agent_delivery import game_contract
    from ruojing.template_catalog import catalog, write_game

    svc = services(lambda *_: reply("", call("read_file", path="index.html")))
    svc.settings.update({"llm": {"model": "seer", "model_limits": VISION}, "agent": {"native_image_input": True}})
    project = svc.storage.create_project("冰岸复测", "web", "2d")
    if not svc.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    pid = project["id"]
    game = svc.storage.game_dir(pid)
    _, files, scenarios = next(catalog(["tpl_00000000100e"]))
    write_game(game, files)
    first = next(scenario for scenario in scenarios if scenario.device == "desktop").model_dump()["steps"]
    second = deepcopy(first)
    first[1].update(purpose="core", burst=True, label="choice-result")
    first[2].update(purpose="peak")
    second[2].update(label="choice-result", expect=dict(area="progress", path="position", operator="changed"))
    svc.storage.write_game_file(pid, "quality-routes.json", json.dumps(dict(desktop=dict(A=first, B=second))))
    policy = dict(gates=["audio"], silent=False, playtest_polish=True, choice_routes=dict(seed=123, metric="position"))
    acceptance = game_contract(project, dict(mode="agent", prompt="制作一款完整游戏"))
    ctx = ToolContext(svc, pid, run_id="r_ice", task_id="t1", role="web_engineer",
                      state=dict(game_production=policy, acceptance=acceptance, single_agent=True, agent_game_gate=True))
    agent = Agent(svc.roles[ctx.role], svc.model, registry, ctx, system="s", stop_tools=frozenset({"read_file"}))
    result = asyncio.run(agent.run("检查冰岸"))
    assert result.status == "completed", result.text
    request, = svc.model.requests
    feedback = next(message for message in request["messages"] if "保存路线的实机结果" in message["content"])
    assert "desktop-A=12" in feedback["content"] and "desktop-B=48" in feedback["content"]
    assert "主路线步骤 1" in feedback["content"] and "position 仍为 12" in feedback["content"]
    assert "desktop-A 打磨观察" in feedback["content"] and "changed_pixel_fractions" in feedback["content"]
    assert "audio_check.rearm_steps" in feedback["content"]
    assert json.dumps(request["messages"]).count("data:image/") == 2
    assert ctx.state["used_playtest_pages"] == 3
    assert all(row["ok"] for row in ctx.state["playtests"].values())
    assert not next(iter(ctx.state["playtests"].values()))["audio_trial"]["ok"]
