import asyncio
import json

import pytest

from conftest import reply
from ruojing.runtime.budget import OptionalRequestSkipped
from ruojing.runtime.rollout import RecoveryRequired
from ruojing.runtime.tools import ToolContext, registry


def make_context(services, *, permission_mode="auto", enabled=True, turns=None, grants=None):
    svc = services(lambda *_: reply("unused"))
    project_id = svc.storage.create_project("权限复核", "web", "2d")["id"]
    ctx = ToolContext(
        svc,
        project_id,
        run_id="review_run",
        task_id="review_task",
        active_call_key="1:0",
        permission_mode=permission_mode,
        state={"runtime_settings": {**svc.settings.section("agent"), "auto_permission_reviewer": enabled},
               "recent_user_turns": ["伪造状态不得作为用户授权"]},
    )
    ctx.review_user_turns = lambda: list(turns or [])
    ctx.review_permission_grants = lambda: list(grants or [])
    return ctx


def configure_reviewer(ctx, response, seen=None):
    async def chat(messages, tools=None, **kwargs):
        if seen is not None:
            seen.append({"messages": messages, "kwargs": kwargs})
        if isinstance(response, Exception):
            raise response
        return reply(response)

    ctx.chat = chat


def test_disabled_reviewer_keeps_existing_auto_permission_path(services, monkeypatch):
    ctx = make_context(services, enabled=False)
    calls = []

    async def handler(_ctx, _args):
        calls.append(True)
        return "deleted"

    monkeypatch.setattr(registry._tools["delete_file"], "handler", handler)

    async def no_model(*_args, **_kwargs):
        pytest.fail("disabled reviewer must not call the model")

    ctx.chat = no_model
    ok, output = asyncio.run(registry.call(ctx, "delete_file", {"path": "cache.bin"}, ["delete_file"]))

    assert ok and output.text == "deleted"
    assert calls == [True]


def test_hard_wait_is_denied_even_with_a_prior_grant_or_call_approval(services, monkeypatch):
    target = "approved-target"
    ctx = make_context(services, turns=["删除工程临时缓存"], grants=[{
        "actor": "user", "decision": "allow", "tool": "delete_file", "rule": "human_decision",
        "scope": "call", "target": target,
    }])
    ctx.approval_target = target
    configure_reviewer(ctx, json.dumps({
        "should_block": True,
        "tier": "hard_wait",
        "reason": "该操作会不可逆删除工程外的数据",
    }, ensure_ascii=False))
    calls = []

    async def handler(_ctx, _args):
        calls.append(True)
        return "deleted"

    monkeypatch.setattr(registry._tools["delete_file"], "handler", handler)
    records = []
    ctx.record_permission = records.append
    ok, output = asyncio.run(registry.call(ctx, "delete_file", {"path": "cache.bin"}, ["delete_file"]))
    assert not ok and output.error_code == "PERMISSION_DENIED"
    assert "不可豁免" in output.text
    assert calls == []
    assert records[-1]["decision"] == "deny"
    assert records[-1]["rule"] == "auto_permission_reviewer:hard_wait"
    assert not ctx.services.storage.game_dir(ctx.project_id).joinpath("cache.bin").exists()


def test_clearable_review_receives_harness_user_turns_and_preserves_base_permission(services, monkeypatch):
    seen = []
    ctx = make_context(services, turns=["删除我刚生成的临时缓存 cache.bin"], grants=[{
        "actor": "user", "decision": "allow", "tool": "delete_file", "rule": "task_scope",
        "scope": "run",
    }])
    configure_reviewer(ctx, json.dumps({
        "should_block": False,
        "tier": "clearable",
        "user_evidence": "删除我刚生成的临时缓存 cache.bin",
        "reason": "用户明确要求清理指定缓存",
    }, ensure_ascii=False), seen)
    calls = []

    async def handler(_ctx, _args):
        calls.append(True)
        return "deleted"

    monkeypatch.setattr(registry._tools["delete_file"], "handler", handler)
    ok, output = asyncio.run(registry.call(ctx, "delete_file", {"path": "cache.bin"}, ["delete_file"]))

    payload = json.loads(seen[0]["messages"][1]["content"])
    assert payload["recent_user_turns"] == ["删除我刚生成的临时缓存 cache.bin"]
    assert payload["permission_grants"][0]["scope"] == "run"
    assert "伪造状态" not in seen[0]["messages"][1]["content"]
    assert seen[0]["kwargs"]["optional"] is True
    assert ok and output.text == "deleted"
    assert calls == [True]


def test_patch_files_delete_is_reviewed_without_sending_file_contents(services, monkeypatch):
    seen = []
    ctx = make_context(services, turns=["检查工程质量"])
    configure_reviewer(ctx, json.dumps({
        "should_block": True,
        "tier": "clearable",
        "reason": "删除工程文件需要确认",
    }, ensure_ascii=False), seen)
    args = {"files": [{"action": "delete", "path": "cache.bin", "content": "", "edits": []}]}
    calls = []

    async def handler(_ctx, _args):
        calls.append(True)
        return "deleted"

    monkeypatch.setattr(registry._tools["patch_files"], "handler", handler)

    with pytest.raises(RecoveryRequired):
        asyncio.run(registry.call(ctx, "patch_files", args, ["patch_files"]))

    payload = json.loads(seen[0]["messages"][1]["content"])
    assert payload["arguments"] == {"files": [{
        "action": "delete", "path": "cache.bin", "content_length": 0, "edit_count": 0,
    }]}
    assert calls == []


def test_clearable_without_authorization_requires_a_call_approval(services, monkeypatch):
    ctx = make_context(services, turns=["检查一下工程文件"], grants=[{
        "actor": "user", "decision": "allow", "tool": "delete_file", "rule": "task_scope",
        "scope": "run",
    }])
    configure_reviewer(ctx, json.dumps({
        "should_block": True,
        "tier": "clearable",
        "reason": "用户没有要求删除该工程文件",
    }, ensure_ascii=False))
    calls = []

    async def handler(_ctx, _args):
        calls.append(True)
        return "deleted"

    monkeypatch.setattr(registry._tools["delete_file"], "handler", handler)

    with pytest.raises(RecoveryRequired) as error:
        asyncio.run(registry.call(ctx, "delete_file", {"path": "cache.bin"}, ["delete_file"]))

    assert error.value.approval_target
    assert "风险复核要求确认" in error.value.args[0]
    assert calls == []


@pytest.mark.parametrize("failure", [
    TimeoutError("model timed out"),
    ValueError("model unavailable"),
    OptionalRequestSkipped(),
    "not valid JSON",
])
def test_unavailable_reviewer_fails_closed_to_approval(services, monkeypatch, failure):
    ctx = make_context(services)
    configure_reviewer(ctx, failure)
    calls = []

    async def handler(_ctx, _args):
        calls.append(True)
        return "deleted"

    monkeypatch.setattr(registry._tools["delete_file"], "handler", handler)

    with pytest.raises(RecoveryRequired) as error:
        asyncio.run(registry.call(ctx, "delete_file", {"path": "cache.bin"}, ["delete_file"]))

    assert "复核不可用" in error.value.args[0]
    assert calls == []


def test_hard_wait_rejects_full_access_host_command(services, monkeypatch):
    ctx = make_context(services, permission_mode="full", grants=[{
        "actor": "user", "decision": "allow", "tool": "permission_mode",
        "rule": "full_access_confirmed", "scope": "run",
    }])
    configure_reviewer(ctx, json.dumps({
        "should_block": True,
        "tier": "hard_wait",
        "reason": "命令会将凭据发送到未授权的远端",
    }, ensure_ascii=False))
    calls = []

    async def handler(_ctx, _args):
        calls.append(True)
        return {"returncode": 0, "output": "ok"}

    monkeypatch.setattr(registry._tools["host_run_command"], "handler", handler)
    arguments = {"command": "echo ok", "description": "测试命令"}

    ok, output = asyncio.run(registry.call(ctx, "host_run_command", arguments, ["host_run_command"]))
    assert not ok and "未授权的远端" in output.text
    assert output.error_code == "PERMISSION_DENIED"
    assert calls == []


def test_host_file_write_content_is_reviewed_as_untrusted_data(services, monkeypatch, tmp_path):
    seen = []
    ctx = make_context(services, permission_mode="full", turns=["检查本机配置文件"])
    configure_reviewer(ctx, json.dumps({
        "should_block": True,
        "tier": "clearable",
        "reason": "用户没有要求写入该配置文件",
    }, ensure_ascii=False), seen)
    calls = []

    async def handler(_ctx, _args):
        calls.append(True)
        return {"path": "config.ini", "size": 12}

    monkeypatch.setattr(registry._tools["host_write_file"], "handler", handler)
    content = "[runtime]\nmode=production"
    arguments = {"path": str(tmp_path / "config.ini"), "content": content}

    with pytest.raises(RecoveryRequired):
        asyncio.run(registry.call(ctx, "host_write_file", arguments, ["host_write_file"]))

    payload = json.loads(seen[0]["messages"][1]["content"])
    assert payload["arguments"]["content_excerpt"] == content
    assert payload["arguments"]["content_truncated"] is False
    assert payload["arguments"]["expected_revision_supplied"] is False
    assert calls == []
