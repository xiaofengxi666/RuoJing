import asyncio
import json
import sys
import threading
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

from ruojing.runtime.deepseek_harness import DeepSeekHarnessAgent, DeepSeekHarnessError
from ruojing.runtime.tools import ToolContext
from ruojing.runtime.team import Team
from ruojing.submissions import RunInput


def install_fake_harness(monkeypatch, calls, *, tool_calls=1, start_error=False, block_run=False,
                         assistant_text="完成"):
    package = types.ModuleType("deepseek_harness")

    class Config:
        def __init__(self, **kwargs):
            self.__dict__.update(kwargs)

    class Session:
        id = "harness-session-fixture"

        def __init__(self, workspace):
            self.workspace = workspace

        def run(self, prompt, *, on_notification):
            calls["prompt"] = prompt
            if block_run:
                calls["entered"].set()
                calls["closed_event"].wait(timeout=5)
            (self.workspace / "harness-output.txt").write_text("generated", encoding="utf-8")
            on_notification(SimpleNamespace(method="session.event", payload={
                "event": {"type": "tool/call", "data": {
                    "callId": "write-call", "name": "write", "arguments": {"path": "harness-output.txt"},
                }},
            }))
            on_notification(SimpleNamespace(method="session.event", payload={
                "event": {"type": "tool/result", "data": {"message": {
                    "source": {"callId": "write-call"}, "isError": False,
                    "content": [{"type": "text", "text": "写入成功"}],
                }}},
            }))
            for index in range(1, tool_calls):
                on_notification(SimpleNamespace(method="session.event", payload={
                    "event": {"type": "tool/call", "data": {
                        "callId": f"write-call-{index + 1}", "name": "write",
                        "arguments": {"path": "harness-output.txt"},
                    }},
                }))
            usage = {"inputTokens": 11, "outputTokens": 4, "cacheReadTokens": 3, "cacheWriteTokens": 1}
            event = {"type": "assistant/message", "data": {"usage": usage,
                "message": {"content": [{"type": "text", "text": assistant_text}]}}}
            on_notification(SimpleNamespace(method="session.event", payload={
                "event": {"type": "assistant/message", "data": event["data"]},
            }))
            return SimpleNamespace(session_id=self.id, final_response=assistant_text, finish_reason="completed",
                                   events=[{"type": "tool/call", "data": {}}, event])

    class Harness:
        def __init__(self, config):
            self.config = config
            calls["config"] = config

        def start_session(self):
            if start_error:
                raise RuntimeError("startup failed")
            return Session(Path(self.config.cwd))

        def resume_session(self, session_id, options):
            calls["resume"] = session_id, options
            return Session(Path(self.config.cwd))

        def close(self):
            calls["closed"] = True
            if block_run:
                calls["closed_event"].set()

    if block_run:
        calls["entered"] = threading.Event()
        calls["closed_event"] = threading.Event()
    package.DeepSeekHarness = Harness
    package.DeepSeekHarnessConfig = Config
    monkeypatch.setitem(sys.modules, "deepseek_harness", package)


def test_deepseek_harness_runtime_saves_session_usage_and_file_changes(services, monkeypatch):
    calls = {}
    install_fake_harness(monkeypatch, calls)
    service = services(lambda *_: None)
    project = service.storage.create_project("Harness runtime", "web", "2d")
    service.settings.update({"agent": {
        "deepseek_harness_api_key": "sk-fixture-secret",
        "deepseek_harness_dsh_home": "",
        "deepseek_harness_provider": "deepseek-official",
        "deepseek_harness_model": "deepseek-v4-flash",
        "deepseek_harness_profile": "sdk-custom",
        "deepseek_harness_base_url": "https://api.deepseek.com",
    }})
    context = ToolContext(service, project["id"], run_id="run_harness_fixture", task_id="task",
                          role="web_engineer", permission_mode="auto")
    context.state["runtime_settings"] = service.settings.section("agent")
    context.state["runtime_settings"].pop("deepseek_harness_api_key")
    service.settings.update({"agent": {
        "deepseek_harness_provider": "changed-after-submit",
        "deepseek_harness_model": "changed-after-submit-model",
    }})
    reported = []
    context.report_usage = lambda usage, calls_: reported.append((usage.copy(), list(calls_)))
    sessions = []
    runner = DeepSeekHarnessAgent(context, system="system", max_steps=8, session_id="saved-session",
                                  on_session=sessions.append)

    result = asyncio.run(runner.run("修改工程"))

    assert result.status == "completed"
    assert result.text == "完成"
    assert result.usage == {"prompt_tokens": 15, "completion_tokens": 4}
    assert result.steps == 1
    assert sessions == ["harness-session-fixture"]
    assert calls["resume"] == ("saved-session", {"permission_mode": "workspace-write"})
    assert calls["config"].provider == "deepseek-official"
    assert calls["config"].model == "deepseek-v4-flash"
    assert calls["config"].profile == "sdk-custom"
    assert calls["config"].api_key == "sk-fixture-secret"
    assert calls["config"].env["DSH_PERMISSION_MODE"] == "workspace-write"
    assert (service.storage.game_dir(project["id"]) / "harness-output.txt").read_text("utf-8") == "generated"
    assert context.state["file_changes"] == [{
        "path": "harness-output.txt", "deleted": False, "size": 9, "edits": 1,
    }]
    assert reported[-1][0] == result.usage
    assert "不得声称调用过这些工具" in calls["prompt"]
    assert calls["closed"] is True
    event_types = [event["type"] for event in service.bus.history("run_harness_fixture")]
    assert "tool.started" in event_types and "tool.completed" in event_types
    assert result.diagnostics["step_limit_enforced"] is False


def test_deepseek_harness_submission_requires_supported_mode_and_permission(services):
    assert RunInput(prompt="制作游戏", mode="agent", runtime="deepseek_harness").runtime == "deepseek_harness"
    with pytest.raises(ValueError, match="单智能体模式"):
        RunInput(prompt="制作游戏", mode="team", runtime="deepseek_harness")
    with pytest.raises(ValueError, match="逐工具审批"):
        RunInput(prompt="制作游戏", mode="agent", runtime="deepseek_harness", permission_mode="ask")

    service = services(lambda *_: None)
    project = service.storage.create_project("Harness permission", "web", "2d")
    with pytest.raises(ValueError, match="逐工具审批"):
        Team(service).start(project["id"], "制作游戏", mode="agent", runtime="deepseek_harness",
                            permission_mode="ask")


def test_deepseek_harness_runtime_rejects_run_token_budget(services):
    service = services(lambda *_: None)
    project = service.storage.create_project("Harness budget", "web", "2d")
    service.settings.update({"agent": {"max_run_tokens": 1000}})

    with pytest.raises(ValueError, match="Token 总上限"):
        Team(service).start(project["id"], "制作游戏", mode="agent", runtime="deepseek_harness")


def test_deepseek_harness_stops_after_tool_call_limit(services, monkeypatch):
    calls = {}
    install_fake_harness(monkeypatch, calls, tool_calls=2)
    service = services(lambda *_: None)
    project = service.storage.create_project("Harness step limit", "web", "2d")
    service.settings.update({"agent": {
        "deepseek_harness_api_key": "sk-fixture-secret",
        "deepseek_harness_provider": "deepseek-official",
        "deepseek_harness_model": "deepseek-v4-flash",
    }})
    context = ToolContext(service, project["id"], run_id="run_harness_step_limit", task_id="task",
                          role="web_engineer", permission_mode="auto")
    context.state["runtime_settings"] = service.settings.section("agent")
    runner = DeepSeekHarnessAgent(context, system="system", max_steps=1)

    result = asyncio.run(runner.run("修改工程"))

    assert result.status == "incomplete"
    assert result.termination_reason == "max_steps"
    assert result.steps == 2
    assert result.diagnostics["observed_tool_calls"] == 2
    assert result.diagnostics["step_limit_interrupt_requested"] is True
    interrupted = next(event for event in service.bus.history("run_harness_step_limit")
                       if event["type"] == "tool.completed" and event["data"].get("uncertain"))
    assert interrupted["data"]["error_code"] == "STEP_LIMIT_INTERRUPT"
    assert calls["closed"] is True


def test_deepseek_harness_closes_when_session_start_fails(services, monkeypatch):
    calls = {}
    install_fake_harness(monkeypatch, calls, start_error=True)
    service = services(lambda *_: None)
    project = service.storage.create_project("Harness startup failure", "web", "2d")
    service.settings.update({"agent": {
        "deepseek_harness_api_key": "sk-fixture-secret",
        "deepseek_harness_provider": "deepseek-official",
        "deepseek_harness_model": "deepseek-v4-flash",
    }})
    context = ToolContext(service, project["id"], role="web_engineer", permission_mode="auto")
    context.state["runtime_settings"] = service.settings.section("agent")
    runner = DeepSeekHarnessAgent(context, system="system", max_steps=1)

    with pytest.raises(DeepSeekHarnessError, match="startup failed"):
        asyncio.run(runner.run("制作游戏"))

    assert calls["closed"] is True


def test_deepseek_harness_redacts_streamed_and_final_text(services, monkeypatch):
    calls = {}
    install_fake_harness(monkeypatch, calls, tool_calls=0, assistant_text="sk-fixture-secret")
    service = services(lambda *_: None)
    project = service.storage.create_project("Harness secret output", "web", "2d")
    service.settings.update({"agent": {
        "deepseek_harness_api_key": "sk-fixture-secret",
        "deepseek_harness_provider": "deepseek-official",
        "deepseek_harness_model": "deepseek-v4-flash",
    }})
    context = ToolContext(service, project["id"], run_id="run_harness_secret", task_id="task",
                          role="web_engineer", permission_mode="auto")
    context.state["runtime_settings"] = service.settings.section("agent")
    runner = DeepSeekHarnessAgent(context, system="system", max_steps=1)

    result = asyncio.run(runner.run("制作游戏"))
    history = json.dumps(service.bus.history("run_harness_secret"), ensure_ascii=False)

    assert result.text == "[REDACTED]"
    assert "sk-fixture-secret" not in history


def test_deepseek_harness_closes_when_cancelled(services, monkeypatch):
    calls = {}
    install_fake_harness(monkeypatch, calls, block_run=True)
    service = services(lambda *_: None)
    project = service.storage.create_project("Harness cancelled", "web", "2d")
    service.settings.update({"agent": {
        "deepseek_harness_api_key": "sk-fixture-secret",
        "deepseek_harness_provider": "deepseek-official",
        "deepseek_harness_model": "deepseek-v4-flash",
    }})
    context = ToolContext(service, project["id"], run_id="run_harness_cancel", task_id="task",
                          role="web_engineer", permission_mode="auto")
    context.state["runtime_settings"] = service.settings.section("agent")
    runner = DeepSeekHarnessAgent(context, system="system", max_steps=1)

    async def cancel_run():
        task = asyncio.create_task(runner.run("制作游戏"))
        assert await asyncio.to_thread(calls["entered"].wait, 5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(cancel_run())

    assert calls["closed"] is True
