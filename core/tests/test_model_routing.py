import asyncio
import json
from dataclasses import replace

import pytest
from pydantic import BaseModel

from conftest import call, reply
from ruojing.config import Settings
from ruojing.llm import OpenAICompatible
from ruojing.runtime.agent import Agent
from ruojing.runtime.context import SUMMARY_FIELDS, SUMMARY_INSTRUCTION
from ruojing.runtime.roles import Role
from ruojing.runtime.tools import ToolContext, ToolRegistry


def test_old_settings_and_partial_route_updates(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"llm": {"model": "default", "api_key": "test-key"}}), "utf-8")
    settings = Settings(path)
    assert set(settings.get("llm.role_models").values()) == {""}
    settings.update({"llm": {"role_models": {"producer": " big-model ", "qa": "small-model"}}})
    settings.update({"llm": {"role_models": {"producer": ""}}})
    restored = Settings(path)
    assert restored.get("llm.role_models") == dict(producer="", engineer="", qa="small-model", summary="", canvas="")
    assert restored.masked()["llm"]["api_key"] == "***"
    for invalid in ({"unknown": "x"}, {"qa": None}, {"qa": 123}, {"qa": "x" * 201}, {"qa": "bad\nname"}):
        before = path.read_bytes()
        with pytest.raises(ValueError):
            settings.update({"llm": {"role_models": invalid}})
        assert path.read_bytes() == before


def test_concurrent_roles_reach_the_provider_with_independent_models(services):
    svc = services(lambda m, t: reply("done"))
    svc.settings.update({"llm": {"base_url": "http://127.0.0.1/v1", "model": "default-model",
                                "role_models": dict(producer="plan-model", engineer="code-model", qa="qa-model", summary="summary-model")}})
    model = OpenAICompatible(lambda: svc.settings.section("llm"))
    svc.model = model
    observed = {}

    async def stream(url, headers, body, on_delta):
        await asyncio.sleep(0)
        observed[body["messages"][1]["content"]] = body["model"]
        return reply("done")

    model._stream = stream
    pid = svc.storage.create_project("routing", "web", "2d")["id"]

    async def run(role, purpose="task"):
        return await Agent(replace(svc.roles[role], tools=[]), model, ToolRegistry(), ToolContext(svc, pid),
                           system="s", model_purpose=purpose).run(f"{role}:{purpose}")

    async def main():
        await asyncio.gather(*(run(role) for role in ("producer", "web_engineer", "godot_engineer", "engine_engineer", "qa", "playtester", "designer")), run("producer", "summary"))
        svc.settings.update({"llm": {"role_models": {"qa": ""}}})
        await run("qa")

    asyncio.run(main())
    assert observed == {"producer:task": "plan-model", "web_engineer:task": "code-model", "godot_engineer:task": "code-model",
                        "engine_engineer:task": "code-model", "qa:task": "default-model", "playtester:task": "qa-model",
                        "designer:task": "default-model", "producer:summary": "summary-model"}
    assert svc.settings.get("llm.model") == "default-model"


def test_context_compaction_uses_summary_model_and_returns_to_role_model(services):
    reg = ToolRegistry()
    writes = []

    class Args(BaseModel):
        content: str

    @reg.register("write", "write", Args)
    async def write(ctx, args):
        writes.append(args.content)
        return "saved"

    def script(messages, tools):
        if messages[-1].get("content") == SUMMARY_INSTRUCTION:
            return reply(json.dumps({key: "state retained" for key in SUMMARY_FIELDS}))
        return reply("done") if len(writes) == 6 else reply("", call("write", content="x" * 6500))

    svc = services(script)
    svc.settings.update({"agent": {"context_budget": 16000}, "llm": {"role_models": {"engineer": "code", "summary": "compact"}}})
    pid = svc.storage.create_project("compact route", "web", "2d")["id"]
    role = Role("web_engineer", "engineer", "engineer", "", ["write"])
    result = asyncio.run(Agent(role, svc.model, reg, ToolContext(svc, pid), system="s").run("task"))
    assert result.status == "completed" and result.diagnostics["summary_calls"] > 0
    for request in svc.model.requests:
        summarizing = request["messages"][-1].get("content") == SUMMARY_INSTRUCTION
        assert request["model"] == ("compact" if summarizing else "code")
    assert svc.model.requests[-1]["model"] == "code"


def test_step_limit_summary_uses_summary_model_without_claiming_completion(services):
    svc = services(lambda messages, tools: reply("", call("read_project")) if tools else reply("仍有工作未完成"))
    svc.settings.update({"llm": {"role_models": {"engineer": "code", "summary": "compact"}}})
    pid = svc.storage.create_project("step summary", "web", "2d")["id"]
    from ruojing.runtime.tools import registry
    result = asyncio.run(Agent(svc.roles["web_engineer"], svc.model, registry, ToolContext(svc, pid), system="s", max_steps=1).run("task"))
    assert result.status == "incomplete" and result.termination_reason == "max_steps"
    assert [r["model"] for r in svc.model.requests] == ["code", "compact"]
    # 换了模型就没有可复用的缓存，总结请求不带工具定义。
    assert svc.model.requests[-1]["tools"] == []


def test_concurrent_task_tiers_preserve_manual_qa_and_summary_models(services):
    svc = services(lambda *_: reply("done"))
    svc.settings.update({"llm": {"role_models": {"engineer": "manual", "qa": "verify", "summary": "compact"},
        "task_models": {"routing": "route", "focused": "small", "complex": "strong"}}})
    pid = svc.storage.create_project("task tiers", "web", "2d")["id"]

    async def run(role, tier=None, purpose="task"):
        return await Agent(replace(svc.roles[role], tools=[]), svc.model, ToolRegistry(),
            ToolContext(svc, pid, state={"model_tier": tier}), system="s", model_purpose=purpose).run(f"{role}:{tier}:{purpose}")

    async def main():
        results = await asyncio.gather(run("web_engineer", "focused"), run("web_engineer", "complex"),
            run("web_engineer"), run("qa", "focused"), run("producer", "complex", "routing"),
            run("web_engineer", "complex", "summary"))
        assert [r.model_calls[0]["model"] for r in results] == ["small", "strong", "manual", "verify", "route", "compact"]
    asyncio.run(main())
