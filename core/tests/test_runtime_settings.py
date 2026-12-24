import asyncio

import pytest

from conftest import reply
from ruojing.config import Settings
from ruojing.runtime.team import Team


@pytest.mark.parametrize("patch", [
    {"agent": {"context_budget": 15999}}, {"agent": {"context_budget": 2000001}},
    {"agent": {"auto_compact_token_limit": -1}}, {"agent": {"auto_compact_token_limit": 2000001}},
    {"agent": {"auto_compact_token_limit": 10.5}}, {"agent": {"auto_compact_token_limit": True}},
    {"agent": {"max_parallel_tools": 0}}, {"agent": {"max_parallel_tools": 17}},
    {"llm": {"max_retries": -1}}, {"llm": {"max_retries": 9}},
    {"agent": {"max_context_retries": -1}}, {"agent": {"max_context_retries": 6}},
    {"agent": {"max_context_retries": True}}, {"agent": {"llm_compaction": "yes"}},
    {"agent": {"task_continuity": "yes"}},
    {"agent": {"inspect_run_status": "yes"}}, {"agent": {"memory_hybrid": 1}}, {"agent": {"memory_shadow": "yes"}},
    {"agent": {"deferred_mcp_tools": "yes"}},
    {"agent": {"agent_goal_loop": "yes"}},
])
def test_runtime_settings_validate_before_writing(tmp_path, patch):
    settings = Settings(tmp_path / "settings.json")
    original = settings.masked()
    with pytest.raises(ValueError):
        settings.update(patch)
    assert settings.masked() == original
    assert not settings.path.exists()


def test_run_freezes_runtime_budget_and_persists_diagnostics(services):
    svc = services(lambda messages, tools: reply("已完成设计建议"))
    svc.settings.update({"agent": {"max_steps": 48, "task_continuity": True, "deferred_mcp_tools": True,
                                   "agent_goal_loop": True, "inspect_run_status": True, "memory_shadow": True}})
    project = svc.storage.create_project("runtime", "web", "2d")

    async def main():
        team = Team(svc)
        run = team.start(project["id"], "提供设计建议", mode="expert", role="designer")
        svc.settings.update({"agent": {"max_steps": 64, "context_budget": 16000, "max_parallel_tools": 1,
                                        "auto_compact_token_limit": 0,
                                        "llm_compaction": False, "max_context_retries": 0, "task_continuity": False,
                                        "deferred_mcp_tools": False, "agent_goal_loop": False,
                                        "inspect_run_status": False, "memory_shadow": False}})
        await team.active[run["id"]]
        assert run["runtime_settings"]["max_steps"] == 48
        assert run["production"]["max_steps"] == 48
        assert run["runtime_settings"]["context_budget"] == 160000
        assert run["runtime_settings"]["auto_compact_token_limit"] == 320000
        assert run["runtime_settings"]["llm_compaction"] is True
        assert run["runtime_settings"]["task_continuity"] is True
        assert run["runtime_settings"]["deferred_mcp_tools"] is True
        assert run["runtime_settings"]["agent_goal_loop"] is True
        assert run["runtime_settings"]["memory_shadow"] is True
        assert "inspect_run_status" in svc.model.requests[0]["tools"]
        assert not team._ctx(run, "task", "designer").state.get("agent_goal_loop")
        assert {"history_search", "history_read", "task_note"} <= set(svc.model.requests[0]["tools"])
        assert run["runtime_settings"]["max_context_retries"] == 3
        assert team._ctx(run, "task", "designer").state["runtime_settings"]["max_parallel_tools"] == 4
        saved = svc.storage.find_run(run["id"])
        assert saved["tasks"][0]["diagnostics"]["peak_request_chars"] > 0
        assert any(e["type"] == "task.status" and "diagnostics" in e["data"] for e in saved["events"])

    asyncio.run(main())


def test_model_limits_validate_and_deduplicate(tmp_path):
    settings = Settings(tmp_path / "settings.json")
    with pytest.raises(ValueError, match="重复"):
        settings.update({"llm": {"model_limits": [
            {"pattern": "qwen", "context_window": 32_000, "max_output": 2_048},
            {"pattern": "QWEN", "context_window": 64_000, "max_output": 4_096}]}})
    with pytest.raises(ValueError):
        settings.update({"llm": {"model_limits": [
            {"pattern": "qwen", "context_window": 1, "max_output": 1_024}]}})
    saved = settings.update({"llm": {"model_limits": [
        {"pattern": "qwen", "context_window": 32_000, "max_output": 2_048}]}})
    assert saved["llm"]["model_limits"] == [
        {"pattern": "qwen", "context_window": 32_000, "max_output": 2_048,
         "vision": None, "tools": None, "reasoning": None}]
