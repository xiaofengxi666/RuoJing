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
                         assistant_text="完成", notifications=None, fail_after_events=False, returned_only=()):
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
            if notifications is not None:
                roots = []
                for session_id, event in notifications:
                    if session_id == self.id:
                        roots.append(event)
                    on_notification(SimpleNamespace(method="session.event",
                                                    payload={"sessionId": session_id, "event": event}))
                if fail_after_events:
                    raise RuntimeError("transport closed")
            if block_run:
                calls["entered"].set()
                calls["closed_event"].wait(timeout=5)
            if notifications is not None:
                return SimpleNamespace(session_id=self.id, final_response=assistant_text,
                                       finish_reason="completed", events=[*roots, *returned_only])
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
    install_fake_harness(monkeypatch, calls, block_run=True, notifications=[
        ("child", _event(1, "assistant/message", usage={"inputTokens": 10, "outputTokens": 2})),
    ])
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

    recorded = []
    context.report_usage = lambda usage, records: recorded.append(usage.copy())

    async def cancel_run():
        task = asyncio.create_task(runner.run("制作游戏"))
        assert await asyncio.to_thread(calls["entered"].wait, 5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(cancel_run())

    assert calls["closed"] is True
    assert recorded == [{"prompt_tokens": 10, "completion_tokens": 2}]
    assert not runner.result.diagnostics["usage_complete"]


ROOT = "harness-session-fixture"


def _event(seq, kind, **data):
    return {"seq": seq, "type": kind, "data": data}


def _tree_context(services):
    service = services(lambda *_: None)
    project = service.storage.create_project("Harness tree", "web", "2d")
    return ToolContext(service, project["id"], run_id="run_tree", task_id="task", session_id="task:task",
                       role="agent", permission_mode="auto")


def _message(text):
    return {"content": [{"type": "text", "text": text}]}


def test_tree_accounts_each_attempt_once_without_mixing_sessions(services, monkeypatch):
    ctx = _tree_context(services)
    usage = dict(inputTokens=10, outputTokens=5, cacheReadTokens=3, cacheWriteTokens=2)
    stream = [{"type": "chunk", "chunk": {"type": "usage", "usage": usage}}]
    child = _event(3, "assistant/message", message=dict(_message("child only"), source={"model": "child-model"}),
                   stream=stream)
    child_call = _event(4, "tool/call", callId="same", name="edit")
    result = _event(5, "tool/result", message=dict(_message("ok"), source={"callId": "same"}))
    install_fake_harness(monkeypatch, {}, notifications=[
        (ROOT, _event(1, "step/start")),
        (ROOT, _event(2, "assistant/attempt", stream=stream)),
        (ROOT, _event(3, "assistant/message", message=_message("root only"), usage=usage, stream=stream)),
        (ROOT, _event(4, "tool/call", callId="same", name="read")),
        ("child", child), ("child", child), ("child", child_call), ("child", child_call),
        (ROOT, result), ("child", result), ("child", result),
        ("child", _event(6, "assistant/message", usage={"inputTokens": True, "outputTokens": 4})),
    ])
    outcome = asyncio.run(DeepSeekHarnessAgent(ctx, system="", max_steps=2).run("run"))
    assert outcome.status == "completed" and outcome.steps == 2
    assert outcome.usage == dict(prompt_tokens=45, completion_tokens=15)
    assert len({c["request_id"] for c in outcome.model_calls}) == len(outcome.model_calls) == 4
    failed, root, nested, missing = outcome.model_calls
    assert failed["status"] == "failed" and failed["cached_tokens"] == 3
    assert root["cache_creation_tokens"] == 2 and not root["dsh_descendant"]
    assert nested["model"] == "child-model" and nested["dsh_descendant"]
    assert missing["prompt_tokens"] is None and missing["completion_tokens"] is None
    assert outcome.diagnostics["usage_available"] and not outcome.diagnostics["usage_complete"]
    assert outcome.diagnostics["missing_usage_calls"] == 1 and outcome.diagnostics["descendant_calls"] == 2
    events = ctx.services.bus.history(ctx.run_id)
    assert "child only" not in json.dumps(events)
    completed = [e["data"] for e in events if e["type"] == "tool.completed"]
    assert [(e["dsh_session_id"], e["tool"]) for e in completed] == [(ROOT, "read"), ("child", "edit")]
    assert len({e["call_id"] for e in completed}) == 2


def test_tree_limit_keeps_root_text_and_partial_usage(services, monkeypatch):
    ctx = _tree_context(services)
    install_fake_harness(monkeypatch, {}, notifications=[
        (ROOT, _event(1, "assistant/message", message=_message("parent"), usage=dict(inputTokens=4, outputTokens=3))),
        (ROOT, _event(2, "tool/call", callId="a", name="subagent")),
        ("child", _event(1, "assistant/message", message=_message("child"), usage=dict(inputTokens=5, outputTokens=6))),
        ("child", _event(2, "tool/call", callId="b", name="write")),
    ])
    outcome = asyncio.run(DeepSeekHarnessAgent(ctx, system="", max_steps=1).run("test"))
    assert outcome.termination_reason == "max_steps" and outcome.steps == 2
    assert outcome.text == "parent" and outcome.usage == dict(prompt_tokens=9, completion_tokens=9)
    assert not outcome.diagnostics["usage_complete"] and not outcome.diagnostics["step_limit_enforced"]


def test_result_fills_only_missing_numbered_root_receipts(services, monkeypatch):
    ctx = _tree_context(services)
    usage = dict(inputTokens=6, outputTokens=3)
    install_fake_harness(monkeypatch, {}, notifications=[
        (ROOT, _event(0, "assistant/message", usage=usage)),
        (ROOT, _event(1, "tool/call", callId="first", name="read")),
    ], returned_only=[
        _event(2, "assistant/message", usage=usage),
        _event(3, "tool/call", callId="second", name="read"),
    ])
    outcome = asyncio.run(DeepSeekHarnessAgent(ctx, system="", max_steps=2).run("test"))
    assert outcome.steps == 2 and len(outcome.model_calls) == 2
    assert outcome.usage == dict(prompt_tokens=12, completion_tokens=6)
    assert all(c["cached_tokens"] is None and c["cache_creation_tokens"] is None for c in outcome.model_calls)
    assert outcome.diagnostics["usage_complete"]


def test_transport_failure_and_resume_keep_distinct_receipts(services, monkeypatch):
    ctx = _tree_context(services)
    previous = _event(7, "assistant/message", usage=dict(inputTokens=8, outputTokens=1))
    install_fake_harness(monkeypatch, {}, notifications=[(ROOT, previous)], fail_after_events=True)
    reported = []
    ctx.report_usage = lambda usage, records: reported.append(list(records))
    runner = DeepSeekHarnessAgent(ctx, system="", max_steps=2)
    with pytest.raises(DeepSeekHarnessError, match="transport closed"):
        asyncio.run(runner.run("test"))
    assert runner.result.diagnostics["usage_available"] and not runner.result.diagnostics["usage_complete"]
    run = dict(runtime="deepseek_harness", session_model_calls={ctx.session_id: reported[0]})
    owner = dict(deepseek_harness_session_id=ROOT)
    options = Team(ctx.services)._session_options(run, ctx, owner)
    options.pop("runtime")
    install_fake_harness(monkeypatch, {}, notifications=[
        (ROOT, previous), (ROOT, _event(8, "assistant/message", usage=dict(inputTokens=2, outputTokens=3))),
    ])
    outcome = asyncio.run(DeepSeekHarnessAgent(ctx, system="", max_steps=2, **options).run("resume"))
    assert len(reported[-1]) == 2 and len(reported[0]) == 1
    assert outcome.usage == dict(prompt_tokens=10, completion_tokens=4)


def test_recorded_sdk_snapshot_keeps_root_reply_and_tree_usage(services, monkeypatch):
    # Contract check against an event stream recorded by the Harness itself, not hand-written events.
    fixture = json.loads((Path(__file__).parent / "fixtures" / "dsh_subagent_send_message.json").read_text("utf-8"))
    notifications = [tuple(item) for item in fixture["notifications"]]
    root_id = notifications[0][0]
    calls = {}
    install_fake_harness(monkeypatch, calls, assistant_text="STARTED", notifications=notifications)
    package = sys.modules["deepseek_harness"]
    package.DeepSeekHarness.start_session = lambda self: types.SimpleNamespace(
        id=root_id, run=lambda prompt, *, on_notification: _replay(notifications, root_id, on_notification))
    ctx = _tree_context(services)

    outcome = asyncio.run(DeepSeekHarnessAgent(ctx, system="", max_steps=4).run("run"))

    assert outcome.status == "completed" and outcome.text == "STARTED"
    assert outcome.steps == 2
    assert outcome.usage == dict(prompt_tokens=40, completion_tokens=20)
    assert outcome.diagnostics["descendant_calls"] == 2 and outcome.diagnostics["usage_complete"]
    completed = [e["data"] for e in ctx.services.bus.history(ctx.run_id) if e["type"] == "tool.completed"]
    assert [(e["tool"], e["ok"]) for e in completed] == [("subagent", True), ("send_message", True)]


def _replay(notifications, root_id, on_notification):
    for session_id, event in notifications:
        on_notification(SimpleNamespace(method="session.event", payload={"sessionId": session_id, "event": event}))
    roots = [event for session_id, event in notifications if session_id == root_id]
    return SimpleNamespace(session_id=root_id, final_response="STARTED", finish_reason="completed", events=roots)


def test_reasoning_effort_is_sent_only_when_configured(services, monkeypatch):
    service = services(lambda *_: None)
    project = service.storage.create_project("Harness effort", "web", "2d")
    seen = []
    for effort in ("", "max"):
        calls = {}
        install_fake_harness(monkeypatch, calls, tool_calls=0)
        service.settings.update({"agent": {"deepseek_harness_reasoning_effort": effort}})
        context = ToolContext(service, project["id"], role="web_engineer", permission_mode="auto")
        context.state["runtime_settings"] = service.settings.section("agent")
        asyncio.run(DeepSeekHarnessAgent(context, system="", max_steps=1).run("run"))
        seen.append(getattr(calls["config"], "reasoning_effort", None))
    assert seen == [None, "max"]


def test_runtime_stderr_tail_is_kept_per_process_and_redacted(services, monkeypatch):
    import logging
    calls = {}
    install_fake_harness(monkeypatch, calls, tool_calls=0)
    package = sys.modules["deepseek_harness"]
    original_start = package.DeepSeekHarness.start_session

    def start_session(self):
        self.client = SimpleNamespace(_proc=SimpleNamespace(pid=4242))
        log = logging.getLogger("deepseek_harness.runtime")
        log.info("dsh runtime[%d] stderr: %s", 4242, "fatal: key sk-fixture-secret rejected")
        log.info("dsh runtime[%d] stderr: %s", 9999, "another run")
        return original_start(self)

    package.DeepSeekHarness.start_session = start_session
    service = services(lambda *_: None)
    project = service.storage.create_project("Harness stderr", "web", "2d")
    service.settings.update({"agent": {"deepseek_harness_api_key": "sk-fixture-secret"}})
    context = ToolContext(service, project["id"], role="web_engineer", permission_mode="auto")
    context.state["runtime_settings"] = service.settings.section("agent")

    outcome = asyncio.run(DeepSeekHarnessAgent(context, system="", max_steps=1).run("run"))

    assert outcome.diagnostics["runtime_stderr_tail"] == ["fatal: key [REDACTED] rejected"]
    assert not any(type(h).__name__ == "_StderrTail" for h in logging.getLogger("deepseek_harness.runtime").handlers)
