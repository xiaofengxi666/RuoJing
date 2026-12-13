import asyncio
import json

import pytest

from conftest import call, reply, tool_results
from ruojing.model_policy import estimate_text_tokens, estimate_tokens
from ruojing.runtime.agent import Agent
from ruojing.runtime.agent_delivery import game_contract
from ruojing.runtime.budget import RunTokenBudget
from ruojing.runtime.roles import Role
from ruojing.runtime.rollout import SessionJournal
from ruojing.runtime.starter_context import COMPONENT, HINT, OPTIONAL, PUZZLE_HINT, REQUIRED, TOOLS, _starter_files
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, ToolOutput, registry
from ruojing.template_catalog import catalog, write_game
from scripts.benchmark_yard_repair import PROMPT, TEMPLATE, collect, prepare, scenario
from yard_repair_control import reference_edits


def test_first_request_can_play_then_edit_and_replay_without_a_read_turn(services, tmp_path):
    trial = scenario("desktop", "URU", reset=False).model_dump()
    trial["steps"][-1]["expect"] = dict(area="progress", path="pushes", value=2)
    initial = tmp_path / "initial"
    prepare(initial)
    edits = reference_edits((initial / "src/main.js").read_text("utf8"))
    actions = [call("play_game", **trial),
               call("edit_file", path="src/main.js", edits=edits),
               call("play_game", **trial)]

    def script(messages, tools):
        index = len(service.model.requests) - 1
        response = reply("", actions[index]) if index < len(actions) else reply("结束受控回放。")
        response.usage = dict(prompt_tokens=estimate_tokens(messages, tools),
                              completion_tokens=estimate_text_tokens(response.content or actions[index].arguments) + 20)
        return response

    service = services(script)
    service.settings.update(dict(agent=dict(max_run_tokens=150000, budget_cost_weighted=False, max_task_seconds=360),
                                 llm=dict(max_tokens=4096)))
    project = service.storage.create_project("探索回放", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    pid = project["id"]
    prepare(service.storage.game_dir(pid))

    async def run_trial():
        team = Team(service)
        run = team.start(pid, PROMPT, mode="agent", creation_stage="deliver", quality="low", knowledge_enabled=False,
                         game_wiki_enabled=False, generation_options={"image": False, "model3d": False})
        await team.active[run["id"]]
        return run

    run = asyncio.run(run_trial())
    task = run["tasks"][0]
    assert task["diagnostics"]["starter_context"] == dict(status="ready", reads=5)
    first = service.model.requests[0]["messages"]
    offered = service.model.requests[0]["tools"]
    assert {*TOOLS, "engine_validate", "engine_run", "discover_tools"} <= set(offered)
    assert not {"generate_game_audio", "engine_export", "write_file"}.intersection(offered)
    assert "## 3D（three.js）" not in first[0]["content"] and "### 游戏状态观测" in first[0]["content"]
    budget = task["diagnostics"]["prompt_budget"]
    assert budget["tool_count"] == len(offered) and budget["system_and_tools_tokens"] < 14000
    assert len(tool_results(first)) == 6 and HINT in first[-1]["content"]
    assert PUZZLE_HINT in first[-1]["content"]
    assert not any(answer in first[-1]["content"] for answer in ("盐丘", "URU", "货位", "strict_corners", "deadlockedCrate"))
    assert any("function deadlockedCrate" in item for item in tool_results(first))
    assert all("function deadlockedCrate" not in str(item["content"]) for item in first if item["role"] != "tool")
    calls, = [item["tool_calls"] for item in first if item["role"] == "assistant"]
    assert [item["id"] for item in calls] == [item["tool_call_id"] for item in first if item["role"] == "tool"]
    assert [json.loads(item["function"]["arguments"]).get("path") for item in calls] == [None, *REQUIRED, *OPTIONAL]
    assert all(phase["step"] > 3 for phase in task["diagnostics"].get("budget_phases", []))
    probes = task["diagnostics"]["starter_walk"]
    assert [(row["status"], row["step"], row["energy"]) for row in probes] == [("baseline", 30, 0), ("preserved", 30, 0)]
    reports = task["playtests"]
    assert not {row["id"] for row in probes}.intersection(row["id"] for row in reports)
    assert len(reports) == 2 and all(item["ok"] for item in reports)
    assert reports[0]["revision"] != reports[1]["revision"]
    assert reports[0]["scenario"] == reports[1]["scenario"]
    proof = collect(run, service.storage, pid, initial)
    assert proof["discovered"] == proof["replayed"] == ["URU"]
    assert not proof["qa"]
    assert run["status"] != "completed"


@pytest.mark.parametrize("template", [TEMPLATE, "tpl_000000001003", "tpl_000000001010"])
def test_stock_mount_in_different_games(tmp_path, template):
    _, files, _ = next(catalog([template]))
    write_game(tmp_path, files)
    assert _starter_files(tmp_path) == REQUIRED + OPTIONAL


@pytest.mark.parametrize("name,content", [
    ("vendor/" + COMPONENT, "custom"), ("index.html", '<script src="another.js"></script>'),
    ("src/main.js", "mount({});"), ("tuning.json", ""), ("game-design.json", "x" * 8193),
    ("quality-routes.json", "{}"), ("playtests/balance.json", "{}"),
])
def test_custom_or_separately_verified_project_is_not_preloaded(tmp_path, name, content):
    prepare(tmp_path)
    (tmp_path / name).write_text(content, encoding="utf8")
    assert not _starter_files(tmp_path)


def maker(services):
    service = services(lambda *_: reply("结束"))
    project = service.storage.create_project("开工检查", "web", "2d")
    prepare(service.storage.game_dir(project["id"]))
    state = dict(acceptance=game_contract(project, dict(mode="agent", prompt=PROMPT)),
                 single_agent=True, agent_game_gate=True)
    ctx = ToolContext(service, project["id"], role="agent", state=state)
    role = Role("agent", "制作", "", "", sorted(TOOLS))
    return Agent(role, service.model, registry, ctx, system="制作")


@pytest.mark.parametrize("reason", ["scope", "verify", "subagent", "steered", "new_game", "routes", "continue", "no_read"])
def test_starter_only_for_the_makers_original_exploratory_repair(services, reason):
    agent = maker(services)
    if reason == "scope":
        agent.allowed_tools.remove("read_file")
    elif reason == "verify":
        agent.ctx.budget_phase = "verify"
    elif reason == "subagent":
        agent.ctx.subagent_id = "child"
    elif reason == "steered":
        agent.ctx.steering = lambda: [dict(seq=1, id="update", text="取消修复，只看说明")]
    elif reason == "new_game":
        agent.ctx.state["acceptance"]["goal"] = "做一款游戏并试玩"
    elif reason == "continue":
        agent.ctx.review_user_turns = lambda: ["继续"]
    elif reason == "no_read":
        agent.ctx.review_user_turns = lambda: ["试玩并修复游戏，不要读取现有试玩路线。"]
    else:
        agent.ctx.state["game_production"] = dict(choice_routes={"seed": 123, "metric": "steps"}, gates=[])
    result = asyncio.run(agent.run(PROMPT))
    assert "starter_context" not in result.diagnostics
    assert not tool_results(agent.messages) and not agent.ctx.state.get("file_revisions")


def test_preload_leaves_a_small_build_allowance_for_the_first_decision(services, tmp_path):
    agent = maker(services)
    agent.ctx.token_budget = RunTokenBudget(tmp_path, 16000, verification_reserve=0.2, repair_reserve=0.15)
    result = asyncio.run(agent.run(PROMPT))
    assert result.status == "completed" and len(agent.model.requests) == 1
    assert not tool_results(agent.messages) and "starter_context" not in result.diagnostics


def test_read_preload_resumes_without_duplicate_project_read_or_provider_request(services, monkeypatch):
    agent = maker(services)
    agent.ctx.run_id = "run_preload"
    append = SessionJournal.append
    completed = []

    def interrupt(journal, kind, data):
        append(journal, kind, data)
        if kind == "tool.completed":
            completed.append(data["key"])
            if len(completed) == 1:
                raise asyncio.CancelledError

    monkeypatch.setattr(SessionJournal, "append", interrupt)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(agent.run(PROMPT))
    assert not agent.model.requests
    result = asyncio.run(agent.run(PROMPT))
    assert result.diagnostics["starter_context"]["status"] == "ready"
    assert len(completed) == len(set(completed)) == len(tool_results(agent.messages)) == 6
    assert len(agent.model.requests) == len(result.model_calls) == 1


@pytest.mark.parametrize("fault,status", [("denied", "incomplete"), ("stale", "stale")])
def test_preload_cannot_claim_success_after_denial_or_intervening_edit(services, monkeypatch, fault, status):
    agent = maker(services)
    original = agent._call

    async def intercept(request, key):
        if fault == "denied" and request.name == "read_project":
            return False, ToolOutput("无权读取", error_code="PERMISSION_DENIED")
        result = await original(request, key)
        if json.loads(request.arguments).get("path") == "src/main.js":
            agent.ctx.services.storage.write_game_bytes(agent.ctx.project_id, "src/main.js", b"updated")
        return result

    monkeypatch.setattr(agent, "_call", intercept)
    result = asyncio.run(agent.run(PROMPT))
    assert result.diagnostics["starter_context"]["status"] == status
    assert "starter_focus" not in agent.execution
    assert HINT not in str(agent.messages)
    if fault == "denied":
        assert tool_results(agent.messages) == ["无权读取"] and not agent.ctx.state.get("file_revisions")


def test_controller_repair_defers_authorized_tools_and_restores_after_steering(services):
    agent = maker(services)
    agent.allowed_tools.extend(["list_files", "write_file", "engine_validate"])
    guide = agent.ctx.services.engine_for(agent.ctx.project).guide("2d")
    agent.system = "保留前缀\n" + guide + "\n保留后缀"
    initial = agent.allowed_tools.copy()

    def choose(messages, tools):
        if len(agent.model.requests) == 1:
            return reply("", call("discover_tools", query="list_files"), call("list_files"))
        return reply("结束")

    agent.model.script = choose
    asyncio.run(agent.run(PROMPT))
    first, second = agent.model.requests
    assert "list_files" not in first["tools"] and "list_files" in second["tools"]
    assert "不能使用工具 list_files" in tool_results(second["messages"])[-1]
    assert "write_file" not in agent._call_scope()
    assert "## 3D（three.js）" not in agent.messages[0]["content"]
    agent._enter_budget_phase("verify", announce=False)
    assert not {"discover_tools", "edit_file", "write_file"}.intersection(agent._call_scope())
    agent._enter_budget_phase("repair", announce=False)
    assert "discover_tools" in agent.allowed_tools and "write_file" in agent.optional_tools
    agent.ctx.steering = lambda: [dict(seq=1, id="new", text="现在需要调整样式")]
    assert agent._receive_steering()
    assert agent.allowed_tools == initial and "write_file" in agent._call_scope()
    assert agent.messages[0]["content"] == agent.system


@pytest.mark.parametrize("reason", ["broader", "ceiling", "other_file"])
def test_preload_does_not_narrow_broader_or_restricted_requests(services, reason):
    agent = maker(services)
    agent.allowed_tools.append("list_files")
    if reason == "ceiling":
        agent.ctx.tool_ceiling = frozenset(agent.allowed_tools)
    elif reason == "broader":
        agent.ctx.state["acceptance"]["goal"] = PROMPT.replace("只改", "不只改")
    else:
        agent.ctx.state["acceptance"]["goal"] = PROMPT.replace("main.js", "main.js.map")
    result = asyncio.run(agent.run(PROMPT))
    assert result.diagnostics["starter_context"]["status"] == "ready"
    assert "starter_focus" not in agent.execution
    assert "list_files" in agent.model.requests[0]["tools"] and "discover_tools" not in agent.allowed_tools


def test_no_puzzle_method_for_an_unrelated_repair(services):
    agent = maker(services)
    agent.ctx.state["acceptance"]["goal"] = "做一款赛车游戏，先试玩，修复操控问题。"
    asyncio.run(agent.run("赛车"))
    note = agent.model.requests[0]["messages"][-1]["content"]
    assert HINT in note and PUZZLE_HINT not in note


@pytest.mark.parametrize("repair", [False, True])
def test_walk_regression_requires_an_actual_new_version_and_recheck(services, repair):
    agent = maker(services)
    if not agent.ctx.services.engine_for(agent.ctx.project).browser():
        pytest.skip("Chromium unavailable")
    agent.ctx.run_id = "run_walk"
    trial = scenario("desktop", "RRUL", reset=False).model_dump()
    trial["steps"][-1]["expect"] = dict(area="ending", path="phase", value="lost")
    original = "stuck || effort(next) >= tuning.effort_limit"
    changed = original + " - 3"
    actions = [call("play_game", **trial), call("edit_file", path="src/main.js", edits=[dict(old=original, new=changed)])]
    if repair:
        actions.append(call("edit_file", path="src/main.js", edits=[dict(old=changed, new=original + " - 0")]))

    def script(messages, tools):
        index = len(agent.model.requests) - 1
        if index == 2:
            assert "第 27 步还有 3 点" in messages[-1]["content"]
        return reply("", actions[index]) if index < len(actions) else reply("结束")

    agent.model.script = script
    result = asyncio.run(agent.run(PROMPT))
    statuses = [row["status"] for row in result.diagnostics["starter_walk"]]
    assert statuses == ["baseline", "early_loss"] + (["preserved"] if repair else [])
    assert len(agent.ctx.state["playtests"]) == 1 and len(agent.ctx.state["choice_previews"]) == len(statuses)
    if repair:
        assert "failure" not in agent.execution["starter_walk"]
    else:
        assert result.status == "incomplete" and result.termination_reason == "starter_regression"
