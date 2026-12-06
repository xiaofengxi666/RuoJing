"""原会话原地切模型升级开关：默认关闭；开启后在能力受限时保留上下文切更强模型，不重规划从头读工程。"""
import asyncio

import pytest

from conftest import call, reply, role_of, tool_results
from ruojing.config import Settings
from ruojing.llm import ChatResult
from ruojing.runtime.agent import STEP_LIMIT_PROMPT, Agent
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, registry
from test_team import passing_build


FUSION = dict(enabled=True, lead_model="leader", executor_model="economy")


def escalated(messages) -> bool:
    return any("已原地切换为更强模型" in (m.get("content") or "") for m in messages if m.get("role") == "user")


BUILD_ACCEPTANCE = dict(
    goal="实现模块",
    scope="increment",
    criteria=[dict(id="mod", description="存在 game_module.js", method="source_review",
                   procedure="读取 game_module.js 并核对导出")],
)


def qa_ok(messages):
    if not tool_results(messages):
        return reply("", call("read_file", path="game_module.js"), call("engine_validate"), call("engine_run"))
    return reply("", call("report_qa", passed=True, summary="验收通过", criterion_reviews=[
        dict(criterion_id="mod", status="passed", detail="已读取并核对 game_module.js", files=["game_module.js"]),
    ]))


def test_agent_reopen_model_escalation_sanitizes_native_history_and_is_idempotent(services):
    """原地切换模型时，移除旧模型的 _native_history 与 reasoning_content，并防止同一轮重复续跑。"""
    seen_requests = []

    def script(messages, tools):
        seen_requests.append(messages)
        if not tools or messages[-1].get("content") == STEP_LIMIT_PROMPT:
            return reply("总结：已完成部分写入")
        if escalated(messages):
            return reply("更强模型已在原上下文完成剩余工作")
        return ChatResult(
            content="",
            tool_calls=[call("write_file", path=f"mod{len(tool_results(messages))}.js", content="export const ok = 1;")],
            reasoning="economy internal thought",
            native_history={"google": [{"thought": True, "text": "signed"}], "openai_responses": [{"type": "reasoning"}]},
            usage={"prompt_tokens": 10, "completion_tokens": 5},
        )

    svc = services(script)
    svc.settings.update({"agent": {"max_continuations": 0}})
    pid = svc.storage.create_project("原地切模型清理", "web", "2d")["id"]
    ctx = ToolContext(svc, pid, role="web_engineer", run_id="run_esc", task_id="build",
                      state={"team_fusion": dict(FUSION), "fusion_supervision": False})

    first = asyncio.run(Agent(svc.roles["web_engineer"], svc.model, registry, ctx, system="sys", max_steps=2).run("写模块"))
    assert first.status == "incomplete" and first.termination_reason == "max_steps"
    assert all(req["model"] == "economy" for req in svc.model.requests)

    # 切到领导模型并在原会话续跑。
    ctx_next = ToolContext(svc, pid, role="web_engineer", run_id="run_esc", task_id="build",
                           state={"team_fusion": dict(FUSION), "fusion_supervision": True})
    reopen = {"round": 1, "limit": 1, "kind": "model_escalation", "from_model": "economy",
              "to_model": "leader", "task_reason": "max_steps"}
    before = len(svc.model.requests)
    second = asyncio.run(Agent(svc.roles["web_engineer"], svc.model, registry, ctx_next,
                               system="sys", max_steps=2, reopen=reopen).run("写模块"))
    assert second.status == "completed"
    assert second.diagnostics["session_resumes"] == 1
    assert second.diagnostics["session_model_switches"] == 1
    assert svc.model.requests[before]["model"] == "leader"
    sent = svc.model.requests[before]["messages"]
    assert all("_native_history" not in m and "reasoning_content" not in m for m in sent)
    assert all(m.get("content") != STEP_LIMIT_PROMPT for m in sent)
    assert any("economy → leader" in (m.get("content") or "") for m in sent if m["role"] == "user")
    # 同一轮重复调用直接返回已结束结果，不再发请求。
    total = len(svc.model.requests)
    again = asyncio.run(Agent(svc.roles["web_engineer"], svc.model, registry, ctx_next,
                              system="sys", max_steps=2, reopen=reopen).run("写模块"))
    assert again.status == "completed" and len(svc.model.requests) == total


@pytest.mark.usefixtures("scripted_playtesting")
def test_fusion_escalates_in_session_on_max_steps_without_replan_and_caps_at_one(services):
    """混合模式下经济模型触达步数上限时，在原会话切领导模型继续，无需制作人重规划。"""
    def script(messages, tools):
        role = role_of(messages)
        done = tool_results(messages)
        if role.startswith("制作人"):
            assert not any("重新规划" in (m.get("content") or "") for m in messages), "不应进入制作人重规划"
            return reply("", call("submit_plan", summary="单任务计划", tasks=[
                dict(id="build", role="web_engineer", title="实现页面", instructions="生成 game_module.js",
                     required_artifacts=["game_module.js"]),
            ], acceptance=BUILD_ACCEPTANCE))
        if role.startswith("QA"):
            return qa_ok(messages)
        if not tools or messages[-1].get("content") == STEP_LIMIT_PROMPT:
            return reply("经济模型步数已用完")
        if escalated(messages):
            if not any("game_module.js" in item for item in done):
                return reply("", call("write_file", path="game_module.js", content="export const ok = true;"))
            if not any("校验通过" in item or '"ok": true' in item for item in done):
                return reply("", call("engine_validate"))
            return reply("领导模型已在原会话完成")
        # 经济模型只读不写、甚至无进展也会在开启开关时原地升级到领导模型。
        return reply("", call("list_files"))

    svc = services(script)
    svc.build = passing_build
    svc.settings.update({
        "llm": {"team_fusion": FUSION},
        "agent": {"max_steps": 6, "max_continuations": 0, "max_session_resumes": 0,
                  "max_replans": 1, "session_resume_escalate_model": True},
    })
    pid = svc.storage.create_project("混合原地升级", "web", "2d")["id"]
    svc.ensure_scaffold(pid)
    svc.storage.update_project(pid, production_route="auto")

    async def main():
        team = Team(svc)
        run = team.start(pid, "调整移动速度并保留重开", mode="team", quality="low", production_route="auto")
        await team.active[run["id"]]
        return run

    run = asyncio.run(main())
    assert run["status"] == "completed", run["error"]
    assert run["recovery"]["replans"] == 0
    assert run["recovery"]["session_resumes"] == 1
    assert run["recovery"]["session_model_switches"] == 1
    assert len(run["fusion_escalations"]) == 1 and run["fusion_escalations"][0]["in_session"] is True
    build = next(t for t in run["tasks"] if t["id"] == "build")
    assert build["fusion_escalated"] is True
    assert build["model_switches"][0]["from_model"] == "economy"
    assert build["model_switches"][0]["to_model"] == "leader"
    assert build["diagnostics"]["session_model_switches"] == 1
    # 同一会话内先由 economy 调用，再切到 leader 调用，且无 replan 会话。
    models_used = [call_rec["model"] for call_rec in run["session_model_calls"]["task:build"]]
    assert "economy" in models_used and "leader" in models_used
    assert models_used.index("economy") < models_used.index("leader")
    assert not any(sid.startswith("replan:") for sid in run["session_model_calls"])


@pytest.mark.usefixtures("scripted_playtesting")
@pytest.mark.parametrize("failure_kind", ["model_length", "missing_artifacts", "empty_response"])
def test_fusion_escalates_in_session_for_length_missing_artifacts_and_empty_response(services, failure_kind):
    def script(messages, tools):
        role = role_of(messages)
        done = tool_results(messages)
        if role.startswith("制作人"):
            return reply("", call("submit_plan", summary="单任务", tasks=[
                dict(id="build", role="web_engineer", title="实现页面", instructions="写入 game_module.js",
                     required_artifacts=["game_module.js"]),
            ], acceptance=BUILD_ACCEPTANCE))
        if role.startswith("QA"):
            return qa_ok(messages)
        if escalated(messages):
            if failure_kind == "missing_artifacts":
                assert any("game_module.js" in (m.get("content") or "") for m in messages if m["role"] == "user")
            if failure_kind == "empty_response":
                # 空 assistant 占位消息已被移除，不送入升级后的模型。
                assert all(not (m["role"] == "assistant" and not m.get("content") and not m.get("tool_calls"))
                           for m in messages)
            if not any("game_module.js" in item for item in done):
                return reply("", call("write_file", path="game_module.js", content="export const fixed = true;"))
            if not any("校验通过" in item or '"ok": true' in item for item in done):
                return reply("", call("engine_validate"))
            return reply("领导模型已完成交付")
        if failure_kind == "model_length":
            return ChatResult(content="截断片段", finish_reason="length", usage={"prompt_tokens": 10, "completion_tokens": 5})
        if failure_kind == "missing_artifacts":
            return reply("我已完成（但漏写了文件）")
        return ChatResult(content="", finish_reason="stop", usage={"prompt_tokens": 10, "completion_tokens": 0})

    svc = services(script)
    svc.build = passing_build
    svc.settings.update({
        "llm": {"team_fusion": FUSION},
        "agent": {"max_steps": 6, "max_continuations": 0, "max_replans": 0, "session_resume_escalate_model": True},
    })
    pid = svc.storage.create_project(f"esc-{failure_kind}", "web", "2d")["id"]
    svc.ensure_scaffold(pid)
    svc.storage.update_project(pid, production_route="auto")

    async def main():
        team = Team(svc)
        run = team.start(pid, "调整移动速度并保留重开", mode="team", quality="low", production_route="auto")
        await team.active[run["id"]]
        return run

    run = asyncio.run(main())
    assert run["status"] == "completed", run["error"]
    assert run["recovery"]["session_model_switches"] == 1
    build = next(t for t in run["tasks"] if t["id"] == "build")
    assert build["model_switches"][0]["reason"] == failure_kind
    models_used = [rec["model"] for rec in run["session_model_calls"]["task:build"]]
    assert models_used[0] == "economy" and models_used[-1] == "leader"


def test_complex_tier_escalates_in_session_for_agent_mode(services):
    """单智能体模式配置了 task_models.complex 时，也可在容量失败后原地切复杂模型继续。"""
    def script(messages, tools):
        if not tools or messages[-1].get("content") == STEP_LIMIT_PROMPT:
            return reply("步数耗尽")
        if escalated(messages):
            return reply("复杂模型已在原会话完成")
        return reply("", call("list_files"))

    svc = services(script)
    svc.settings.update({
        "llm": {"model": "base-model", "task_models": {"complex": "strong-complex"}},
        "agent": {"max_steps": 2, "max_continuations": 0, "session_resume_escalate_model": True},
    })
    pid = svc.storage.create_project("单智能体原地切模型", "web", "2d")["id"]

    async def main():
        team = Team(svc)
        run = team.start(pid, "检查工程", mode="agent", quality="low")
        await team.active[run["id"]]
        return run

    run = asyncio.run(main())
    assert run["status"] == "completed", run["error"]
    assert run["recovery"]["session_model_switches"] == 1
    session_id = f"task:{run['tasks'][0]['id']}"
    models_used = [rec["model"] for rec in run["session_model_calls"][session_id]]
    assert "base-model" in models_used and "strong-complex" in models_used


def test_in_session_escalation_default_off_and_respects_explicit_model_and_non_capacity_errors(services, tmp_path):
    settings = Settings(tmp_path / "settings.json")
    assert settings.get("agent.session_resume_escalate_model") is False
    with pytest.raises(ValueError):
        settings.update({"agent": {"session_resume_escalate_model": "yes"}})

    from ruojing.runtime.routing import in_session_escalation

    run = {"runtime": "native", "team_fusion": dict(FUSION), "fusion_escalations": []}
    llm_cfg = {"model": "base", "task_models": {"complex": "strong"}, "role_models": {}}
    # 显式画布节点模型覆盖不被自动切换。
    explicit = {"id": "t1", "role": "web_engineer", "status": "incomplete", "termination_reason": "max_steps",
                "model": "custom-pinned"}
    assert in_session_escalation(run, explicit, llm_cfg) is None
    # 工具重复错误循环与认证/限流/预算错误不作为原地切模型依据。
    for reason in ("repeated_tool_errors", "stalled_tool_errors", "quota_exceeded", "task_token_budget", "model_content_filter"):
        task = {"id": "t1", "role": "web_engineer", "status": "incomplete", "termination_reason": reason}
        assert in_session_escalation(run, task, llm_cfg) is None
    # QA / 互评 / 外部 CLI 运行时不切换。
    assert in_session_escalation(run, {"id": "qa", "role": "qa", "status": "incomplete", "termination_reason": "max_steps"}, llm_cfg) is None
    assert in_session_escalation({**run, "runtime": "codex"},
                                 {"id": "t1", "role": "web_engineer", "status": "incomplete", "termination_reason": "max_steps"},
                                 llm_cfg) is None
    # 混合模式已有一次升级后，第二项任务不再占用领导模型。
    used = {**run, "fusion_escalations": [{"task_id": "t0", "reason": "done", "at": "now"}]}
    assert in_session_escalation(used, {"id": "t1", "role": "web_engineer", "status": "incomplete",
                                        "termination_reason": "max_steps"}, llm_cfg) is None
    # 无更强模型配置时安全无操作。
    no_stronger = {"runtime": "native"}
    assert in_session_escalation(no_stronger, {"id": "t1", "role": "web_engineer", "status": "incomplete",
                                               "termination_reason": "max_steps"}, {"model": "base", "task_models": {}, "role_models": {}}) is None
