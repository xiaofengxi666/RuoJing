import asyncio
import base64
import json

import pytest
from conftest import call, reply, tool_results

from ruojing.runtime.agent import Agent
from ruojing.runtime.rollout import SessionJournal
from ruojing.runtime.native_images import (attach_native_images, native_image, native_vision_supported,
                                           retire_native_images, REFS_KEY)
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


def test_native_vision_requires_explicit_declaration():
    assert native_vision_supported({"model": "seer"}, "seer", VISION) is True
    assert native_vision_supported({"model": "seer"}, "seer", ()) is False  # undeclared keeps the vision model
    assert native_vision_supported({"managed_cloud": True, "model": "seer"}, "seer", VISION) is False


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
