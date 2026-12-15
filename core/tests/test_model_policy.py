import asyncio

import pytest

from conftest import reply
from ruojing.config import Settings
from ruojing.llm import LLMError, OpenAICompatible
from ruojing.model_policy import ModelCapabilityError, ModelContextError, prepare_request
from ruojing.runtime.agent import Agent
from ruojing.runtime.budget import RunTokenBudget
from ruojing.runtime.tools import ToolContext, registry


def config(**capabilities):
    return dict(model="example-model", base_url="https://example.test/v1", max_tokens=4096,
                model_limits=[dict(pattern="MODEL", context_window=32000, max_output=1024, **capabilities)])


@pytest.mark.parametrize("caps,messages,tools,effort", [
    ({"tools": False}, [], [{"type": "function"}], None),
    ({"tools": False}, [{"role": "tool", "content": "ok"}], None, None),
    ({"tools": False}, [{"role": "assistant", "tool_calls": [{}]}], None, None),
    ({"vision": False}, [{"content": [{"type": "image_url"}]}], None, None),
    ({"vision": False}, [{"content": [{"type": "input_image"}]}], None, None),
    ({"reasoning": False}, [], None, "high"),
])
def test_explicit_incompatible_requests_fail_before_dispatch(caps, messages, tools, effort):
    with pytest.raises(ModelCapabilityError):
        prepare_request(config(**caps), messages, tools, reasoning_effort=effort)
    # A real adapter rejects the same request before checking credentials or opening a connection.
    model = OpenAICompatible(lambda: config(**caps))
    with pytest.raises(LLMError) as caught:
        asyncio.run(model.chat(messages, tools, reasoning_effort=effort))
    assert caught.value.code == "model_capability"
    assert not model._clients


def test_builtin_window_and_user_override_apply_before_dispatch():
    messages = [{"role": "user", "content": "x" * 30_000}]
    cfg = {"model": "moonshot-v1-8k", "max_tokens": 4096}
    assert 256 <= prepare_request(cfg, messages)[0] < 1000
    cfg["model_limits"] = [{"pattern": "moonshot", "context_window": 4096}]
    with pytest.raises(ModelContextError, match="4096"):
        prepare_request(cfg, messages)
    assert prepare_request(cfg, messages, model="unmatched")[0] == 4096


def test_unknown_capabilities_stay_compatible_and_output_limits_take_the_minimum():
    cfg = config()
    cfg["model_limits"].append(dict(pattern="example", max_output=256, tools=False))
    assert prepare_request(cfg, [], [{}], max_tokens=3000) == (1024, "auto")
    assert prepare_request(cfg, [], [{}], max_tokens=500) == (500, "auto")
    cfg["max_tokens"] = 800
    assert prepare_request(cfg, [], [{}]) == (800, "auto")
    assert prepare_request(config(reasoning=False), []) == (1024, "off")
    assert prepare_request(config(vision=False), [{"content": "image_url is plain text"}]) == (1024, "auto")
    assert prepare_request(config(tools=False), [], [{}], model="other") == (4096, "auto")


@pytest.mark.parametrize("mode", ["ultra", "persistent"])
def test_responses_mode_settings_and_actual_model_routing(tmp_path, mode):
    settings = Settings(tmp_path / "settings.json")
    llm = dict(base_url="https://api.openai.com/v1", model="gpt-6.3-astra", protocol="openai_responses",
               reasoning_effort=mode)
    settings.update({"llm": llm})
    assert Settings(settings.path).get("llm.reasoning_effort") == mode
    assert prepare_request(llm, [])[1] == mode
    assert prepare_request(llm, [], reasoning_effort="off")[1] == "off"
    assert prepare_request(llm, [], model="gpt-6.3-astra-preview")[1] == "auto"
    for other in ("gpt-6.2-astra", "gpt-6.1-sol", "gpt-6.2-sol"):
        assert prepare_request(llm, [], model=other)[1] == ("ultra" if mode == "ultra" else "auto")
    for patch in ({"protocol": "openai"}, {"protocol": "google"}, {"protocol": "anthropic"},
                  {"base_url": "https://api.openai.com.example/v1"}, {"model": "gpt-6.1-terra"}):
        assert prepare_request({**llm, **patch}, [])[1] == "auto"
        with pytest.raises(ValueError, match="Responses"):
            settings.update({"llm": {**llm, **patch}})
    for flag in ("reasoning", "tools"):
        limits = [dict(pattern="gpt-6.3", context_window=32000, max_output=2048, **{flag: False})]
        with pytest.raises(ModelCapabilityError):
            prepare_request({**llm, "model_limits": limits}, [])
        with pytest.raises(ValueError, match="Responses"):
            settings.update({"llm": {**llm, "model_limits": limits}})
    assert settings.get("llm.reasoning_effort") == mode
    settings.update({"llm": {"model": "gpt-6.2-astra"}})
    assert settings.get("llm.reasoning_effort") == ("ultra" if mode == "ultra" else "auto")
    settings.update({"llm": {"protocol": "openai"}})
    assert settings.get("llm.reasoning_effort") == "auto"


def test_agent_and_tool_reject_before_budget_reservation(services, tmp_path):
    svc = services(lambda *_: pytest.fail("must not dispatch"))
    svc.settings.update({"llm": config(tools=False, vision=False)})
    pid = svc.storage.create_project("capabilities", "web", "2d")["id"]
    budget = RunTokenBudget(tmp_path / "budget", 100000)
    ctx = ToolContext(svc, pid, token_budget=budget)
    result = asyncio.run(Agent(svc.roles["web_engineer"], svc.model, registry, ctx, system="sys").run("work"))
    assert result.termination_reason == "model_capability" and result.status == "failed"
    assert not result.model_calls and not budget.data["entries"]
    with pytest.raises(LLMError) as caught:
        asyncio.run(ctx.chat([{"role": "user", "content": [{"type": "image_url"}]}]))
    assert caught.value.code == "model_capability" and not budget.data["entries"]


def test_injected_model_obeys_output_and_reasoning_constraints(services):
    svc = services(lambda *_: reply("done"))
    cfg = config(reasoning=False)
    cfg.update(model="deepseek-flash", base_url="https://api.deepseek.com/v1")
    cfg["model_limits"][0]["pattern"] = "deepseek"
    svc.settings.update({"llm": cfg})
    pid = svc.storage.create_project("output", "web", "2d")["id"]
    result = asyncio.run(Agent(svc.roles["designer"], svc.model, registry, ToolContext(svc, pid), system="sys").run("work"))
    assert result.status == "completed"
    assert svc.model.requests[0]["max_tokens"] == 1024
    assert svc.model.requests[0]["reasoning_effort"] == "off"


@pytest.mark.parametrize("patch", [{"tools": "false"}, {"vision": 0}, {"reasoning": 1},
                                  {"context_window": "32000"}, {"max_output": 1024.5},
                                  {"tool_output_tokens": 255}, {"tool_output_tokens": 12001}, {"tool_output_tokens": "1024"}])
def test_capabilities_and_limits_have_strict_types(services, patch):
    svc = services(lambda *_: reply())
    cfg = config()
    cfg["model_limits"][0].update(patch)
    with pytest.raises(ValueError):
        svc.settings.update({"llm": cfg})
