import asyncio
import json

import pytest

from conftest import reply
from ruojing.config import Settings
from ruojing.runtime.agent import Agent
from ruojing.runtime.context import ContextWindow, estimate_tokens, request_size
from ruojing.runtime.tools import ToolContext, registry


MODEL = "gpt-6.3-astra"


def history(char="a", count=8):
    messages = [{"role": "system", "content": "rules"}, {"role": "user", "content": "goal"}]
    for i in range(count):
        messages.extend([{"role": "assistant", "content": "", "tool_calls": [
            {"id": str(i), "type": "function", "function": {"name": "read_file", "arguments": "{}"}}
        ]}, {"role": "tool", "tool_call_id": str(i), "content": char * 40_000}])
    return messages


def test_settings_and_frozen_runs(services, tmp_path):
    path = tmp_path / "legacy.json"
    path.write_text(json.dumps({"agent": {"context_budget": 48000}}))
    assert Settings(path).get("agent.auto_compact_token_limit") == 0
    path.write_text(json.dumps({"agent": {"context_budget": 160000, "window_scaled_limits": False}}))
    assert Settings(path).get("agent.auto_compact_token_limit") == 320_000
    path.write_text(json.dumps({"agent": {"auto_compact_token_limit": 200_000}}))
    assert Settings(path).get("agent.auto_compact_token_limit") == 200_000
    svc = services(lambda *_: reply())
    pid = svc.storage.create_project("预算", "web", "2d")["id"]
    legacy = ToolContext(svc, pid, state={"runtime_settings": {"context_budget": 160000}})
    current = ToolContext(svc, pid, output_model=MODEL)
    old = Agent(svc.roles["web_engineer"], svc.model, registry, legacy, system="s")
    new = Agent(svc.roles["web_engineer"], svc.model, registry, current, system="s")
    assert not old.context.fits(history(), [], model=MODEL)
    assert new.context.fits(history(), [], model=MODEL)
    assert new.context.token_threshold(1_050_000) == 320_000
    assert new.context.token_threshold(258_400, 8192) == 241_376
    assert new.context.fits(history("字"), [], model=MODEL)
    assert current.output_limits()[0] == 12000


@pytest.mark.parametrize("limit,count", [(200_000, 8), (320_000, 13)])
def test_token_based_compaction_and_fallback(services, limit, count):
    svc = services(lambda *_: reply())
    ctx = ToolContext(svc, svc.storage.create_project("中文", "web", "2d")["id"])
    window = ContextWindow(160000, auto_compact_token_limit=limit)
    assert window.token_threshold(1_050_000) == limit
    assert window.token_threshold(200_000, 64_000) == 134976
    assert window.token_threshold(128_000) == 0
    assert not window.fits(history(), [], model="unknown")
    assert not window.fits(history(), [], model=MODEL, reported_window=128000)
    assert not ContextWindow(160000, auto_compact_token_limit=0).fits(history(), [], model=MODEL)
    assert not ContextWindow(160000, model_limits=[dict(pattern="astra", context_window=128000)],
                             auto_compact_token_limit=limit).fits(history(), [], model=MODEL)
    # Identical character counts can carry very different token costs.
    ascii_history, messages = history(count=count), history("字", count)
    assert request_size(ascii_history, []) == request_size(messages, [])
    assert asyncio.run(window.compact(ascii_history, [], ctx, [], model=MODEL)) is None
    stats = asyncio.run(window.compact(messages, [], ctx, [], model=MODEL))
    assert stats["before_tokens"] > limit
    assert stats["after_tokens"] == estimate_tokens(messages) <= int(limit * 0.8)
    assert asyncio.run(window.compact(messages, [], ctx, [], model=MODEL)) is None
    assert not window.fits(ascii_history, [{"description": "字" * limit}], model=MODEL)
    window.token_factor = 3
    assert not window.fits(ascii_history, [], model=MODEL)


@pytest.mark.parametrize("force", [False, True])
def test_forced_or_serialized_history_overflow(services, force):
    svc = services(lambda *_: reply())
    ctx = ToolContext(svc, svc.storage.create_project("强制压缩", "web", "2d")["id"])
    window = ContextWindow(160000, auto_compact_token_limit=200_000)
    messages = history()
    if not force:
        messages[2]["_native_history"] = {"native": "a" * 2_000_000}
    stats = asyncio.run(window.compact(messages, [], ctx, [], model=MODEL, force=force))
    assert stats["after_chars"] < stats["before_chars"]
    assert window.fits(messages, [], model=MODEL)


def test_smaller_custom_threshold_still_reserves_room_for_the_fixed_prefix(services):
    svc = services(lambda *_: reply())
    ctx = ToolContext(svc, svc.storage.create_project("窗口", "web", "2d")["id"])
    window = ContextWindow(160000, auto_compact_token_limit=4000)
    messages = history(count=4)
    messages[0]["content"] = "说明" * 6000
    stats = asyncio.run(window.compact(messages, [], ctx, [], model=MODEL))
    assert stats["after_tokens"] < stats["before_tokens"]
    assert asyncio.run(window.compact(messages, [], ctx, [], model=MODEL)) is None
