"""Offline delegation scenarios; scripted model responses, no provider requests."""
import asyncio
import json
from dataclasses import replace

import pytest

from conftest import call, reply, tool_results
from ruojing.events import now
from ruojing.runtime.agent import Agent
from ruojing.runtime.budget import RunBudgetPause
from ruojing.runtime.rollout import SessionJournal, rollout_dir
from ruojing.runtime.subagents import READ_TOOLS
from ruojing.runtime.team import Team
from ruojing.runtime.tools import registry


def is_child(messages):
    return "# 只读子代理" in messages[0]["content"]


def delegation(title="定位实现"):
    return call("delegate_task", title=title, instructions="读取 logic.js，说明分数增加的数值和文件路径。")


def test_subagent_tool_schema_snapshot(services):
    from test_runtime_snapshots import assert_snapshot
    services(lambda m, t: reply("unused"))
    assert_snapshot("subagent_tool_schema.json", registry.specs(["delegate_task"]))


def make_parent(svc, *, stage_limit=0, permission_mode="auto"):
    svc.reload()
    project = svc.storage.create_project("isolated subagent fixture", "web", "2d")
    svc.storage.write_game_file(project["id"], "logic.js", "export const scoreIncrement = 7;\n")
    team = Team(svc)
    task = team._task("inspect", "web_engineer", "检查", "调查代码")
    task["status"] = "running"
    if stage_limit:
        task["max_stage_tokens"] = stage_limit
    run = dict(id="run_subagents", project_id=project["id"], prompt="fixture", mode="expert",
               role="web_engineer", tasks=[task], status="running", created_at=now(), finished_at=None,
               runtime_settings=svc.settings.section("agent"), context={}, usage={}, permission_mode=permission_mode)
    team.runs[run["id"]] = run
    return team, run, task


def parent_agent(team, run, *, tools=None):
    ctx = team._ctx(run, "inspect", "web_engineer")
    role = team.services.roles["web_engineer"]
    if tools is not None:
        role = replace(role, tools=tools)
    return Agent(role, team.services.model, registry, ctx, system="Parent fixture", max_steps=8)


def test_real_team_entry_delivers_isolated_child_and_counts_usage_once(services):
    def script(messages, tools):
        outputs = tool_results(messages)
        if is_child(messages):
            assert "PARENT_PRIVATE_SENTINEL" not in str(messages)
            assert {tool["function"]["name"] for tool in tools} <= READ_TOOLS
            return reply("", call("read_file", path="logic.js")) if not outputs else reply("logic.js: scoreIncrement = 7")
        if not tools:
            return reply("交付说明")
        if not outputs:
            assert "delegate_task" in {tool["function"]["name"] for tool in tools}
            return reply("", delegation())
        assert '"status": "completed"' in outputs[0]
        assert "scoreIncrement = 7" in outputs[0]
        return reply("已收到子代理证据。")

    svc = services(script)
    project = svc.storage.create_project("team child fixture", "web", "2d")
    svc.storage.write_game_file(project["id"], "logic.js", "export const scoreIncrement = 7;\n")

    async def main():
        team = Team(svc)
        run = team.start(project["id"], "PARENT_PRIVATE_SENTINEL", mode="expert", role="web_engineer")
        await asyncio.wait_for(team.active[run["id"]], 5)
        assert run["status"] == "completed", run.get("error")
        child, = run["tasks"][0]["subagents"]
        assert child["status"] == "completed" and child["steps"] == 2
        assert child["usage"] == {"prompt_tokens": 20, "completion_tokens": 10}
        assert run["usage"] == {"prompt_tokens": len(svc.model.requests) * 10,
                                "completion_tokens": len(svc.model.requests) * 5}
        assert svc.storage.find_run(run["id"])["tasks"][0]["subagents"] == [child]
        events = svc.bus.history(run["id"])
        assert any(e["type"] == "tool.completed" and e["data"].get("subagent_id") == child["id"] for e in events)
        assert len([j for j in team._journals(run) if j.identity["session_id"] == child["session_id"]]) == 1

    asyncio.run(main())


def test_background_child_overlaps_parent_work_without_polling_or_task_slot_deadlock(services, monkeypatch):
    monkeypatch.setattr("ruojing.runtime.jobs.FOREGROUND_SECONDS", 0.005)
    svc = services(lambda m, t: reply("unused"))
    svc.settings.update({"concurrency": {"tasks": 1, "subagents": 1, "llm": 2}})
    team, run, task = make_parent(svc)

    async def main():
        release, waiting = asyncio.Event(), asyncio.Event()
        parent_requests = []

        async def chat(messages, tools=None, **kwargs):
            if is_child(messages):
                await release.wait()
                return reply("child evidence")
            parent_requests.append(json.loads(json.dumps(messages)))
            if not tool_results(messages):
                return reply("", delegation())
            if "child evidence" in str(messages):
                return reply("all done")
            if len(tool_results(messages)) == 1:
                assert "background_job" in str(messages)
                return reply("", call("read_file", path="logic.js"))
            waiting.set()
            return reply("waiting for the child")

        svc.model.chat = chat
        agent = parent_agent(team, run)
        active = asyncio.create_task(agent.run("inspect"))
        await asyncio.wait_for(waiting.wait(), 3)
        count = len(parent_requests)
        await asyncio.sleep(0.03)
        assert len(parent_requests) == count and not active.done()
        assert task["subagents"][0]["status"] == "running"
        release.set()
        assert (await asyncio.wait_for(active, 3)).status == "completed"
        assert "child evidence" in str(agent.messages)
        assert not agent.jobs.running

    asyncio.run(main())


def test_parent_cancellation_reaps_running_and_queued_children(services, monkeypatch):
    monkeypatch.setattr("ruojing.runtime.jobs.FOREGROUND_SECONDS", 0.005)
    svc = services(lambda m, t: reply("unused"))
    svc.settings.update({"concurrency": {"subagents": 1, "llm": 2}})
    team, run, task = make_parent(svc)

    async def main():
        waiting, child_stopped = asyncio.Event(), asyncio.Event()

        async def chat(messages, tools=None, **kwargs):
            if is_child(messages):
                try:
                    await asyncio.Event().wait()
                finally:
                    child_stopped.set()
            count = len(tool_results(messages))
            if count < 2:
                return reply("", delegation(f"child {count}"))
            waiting.set()
            return reply("waiting")

        svc.model.chat = chat
        agent = parent_agent(team, run)
        active = asyncio.create_task(agent.run("inspect"))
        await asyncio.wait_for(waiting.wait(), 3)
        assert {child["status"] for child in task["subagents"]} == {"pending", "running"}
        active.cancel()
        with pytest.raises(asyncio.CancelledError):
            await active
        assert child_stopped.is_set()
        assert all(child["status"] == "cancelled" for child in task["subagents"])
        assert not agent.jobs.running
        assert svc.lanes.use("subagents").in_use == 0

    asyncio.run(main())


def test_child_permissions_stay_read_only_even_with_full_parent_access(services):
    def script(messages, tools):
        outputs = tool_results(messages)
        if is_child(messages):
            names = {tool["function"]["name"] for tool in tools}
            assert names <= READ_TOOLS
            if not outputs:
                return reply("", call("write_file", path="should-not-exist.txt", content="no"), delegation("nested"))
            assert all("不能使用工具" in text for text in outputs)
            return reply("只读范围已确认")
        return reply("done") if outputs else reply("", delegation())

    svc = services(script)
    team, run, task = make_parent(svc, permission_mode="full")
    result = asyncio.run(parent_agent(team, run).run("inspect"))
    assert result.status == "completed"
    assert len(task["subagents"]) == 1
    assert task["subagents"][0]["status"] == "completed"
    assert task["subagents"][0]["steps"] == 2
    assert not (svc.storage.game_dir(run["project_id"]) / "should-not-exist.txt").exists()


def test_child_tools_are_intersection_with_parent_and_delegation_can_be_disabled(services):
    def script(messages, tools):
        if is_child(messages):
            assert {tool["function"]["name"] for tool in tools} == {"read_file", "read_notes", "read_tool_output"}
            return reply("limited child")
        return reply("done") if tool_results(messages) else reply("", delegation())

    svc = services(script)
    team, run, task = make_parent(svc)
    asyncio.run(parent_agent(team, run, tools=["read_file"]).run("inspect"))
    assert task["subagents"][0]["result"] == "limited child"
    run["runtime_settings"]["max_subagents"] = 0
    assert "delegate_task" not in parent_agent(team, run).allowed_tools


def test_child_count_limit_and_incomplete_status_are_reported_to_parent(services):
    def script(messages, tools):
        if is_child(messages):
            if tools:
                return reply("", call("read_file", path="logic.js"))
            return reply("尚未完成调查")
        outputs = tool_results(messages)
        if len(outputs) < 2:
            return reply("", delegation(f"attempt {len(outputs)}"))
        assert '"status": "incomplete"' in outputs[0]
        assert "子代理额度已用完" in outputs[1]
        return reply("已记录未完成情况")

    svc = services(script)
    svc.settings.update({"agent": {"max_subagents": 1, "max_subagent_steps": 1}})
    team, run, task = make_parent(svc)
    result = asyncio.run(parent_agent(team, run).run("inspect"))
    assert len(task["subagents"]) == 1
    assert task["subagents"][0]["termination_reason"] == "max_steps"
    assert len(result.tool_errors) == 2


def test_parent_stage_budget_pauses_child_and_resumes_same_session(services, monkeypatch):
    monkeypatch.setattr("ruojing.runtime.budget.estimate_tokens", lambda *a, **kw: 100)

    def script(messages, tools):
        value = reply("child evidence") if is_child(messages) else (
            reply("done") if tool_results(messages) else reply("", delegation()))
        value.usage = {"prompt_tokens": 100, "completion_tokens": 100}
        return value

    svc = services(script)
    team, run, task = make_parent(svc, stage_limit=500)

    async def main():
        with pytest.raises(RunBudgetPause):
            await parent_agent(team, run).run("inspect")
        child, = task["subagents"]
        assert child["status"] == "pending"
        assert len(svc.model.requests) == 1
        budget = team._budget(run)
        assert budget.snapshot("inspect")["used"] == 200
        budget.increase(2000, "inspect")
        # 夹具直接驱动 Agent；真实运行由 Team 在任务轮结束时清除协作暂停标记。
        team._pausing.pop(run["id"], None)
        result = await parent_agent(team, run).run("inspect")
        assert result.status == "completed"
        assert task["subagents"] == [child] and child["status"] == "completed"
        assert budget.snapshot("inspect")["used"] == 600
        assert run["usage"] == {"prompt_tokens": 300, "completion_tokens": 300}

    asyncio.run(main())


def test_finished_child_replays_after_parent_result_was_not_checkpointed(services, monkeypatch):
    def script(messages, tools):
        if is_child(messages):
            return reply("saved child evidence")
        return reply("done") if tool_results(messages) else reply("", delegation())

    svc = services(script)
    team, run, task = make_parent(svc)
    original = SessionJournal.append
    dropped = False

    def interrupted_append(journal, kind, data):
        nonlocal dropped
        if kind == "tool.completed" and journal.identity["session_id"] == "task:inspect" and not dropped:
            dropped = True
            raise asyncio.CancelledError()
        return original(journal, kind, data)

    async def main():
        monkeypatch.setattr(SessionJournal, "append", interrupted_append)
        with pytest.raises(asyncio.CancelledError):
            await parent_agent(team, run).run("inspect")
        assert task["subagents"][0]["status"] == "completed"
        assert len(svc.model.requests) == 2
        monkeypatch.setattr(SessionJournal, "append", original)
        # Reload the persisted run as a new coordinator would after restart.
        restored = svc.storage.find_run(run["id"])
        fresh = Team(svc)
        result = await parent_agent(fresh, restored).run("inspect")
        assert result.status == "completed"
        assert len(svc.model.requests) == 3
        assert len(restored["tasks"][0]["subagents"]) == 1
        assert restored["usage"] == {"prompt_tokens": 30, "completion_tokens": 15}
        journals = list(rollout_dir(svc.storage, run["project_id"], run["id"]).glob("*.jsonl"))
        assert len(journals) == 2

    asyncio.run(main())


def test_team_resume_after_shared_budget_pause_keeps_one_child(services, monkeypatch):
    monkeypatch.setattr("ruojing.runtime.budget.estimate_tokens", lambda *a, **kw: 100)

    def script(messages, tools):
        value = reply("child evidence") if is_child(messages) else (
            reply("done") if not tools or tool_results(messages) else reply("", delegation()))
        value.usage = {"prompt_tokens": 100, "completion_tokens": 100}
        return value

    svc = services(script)
    svc.settings.update({"agent": {"max_run_tokens": 500}})
    project = svc.storage.create_project("resumable child fixture", "web", "2d")

    async def main():
        original = Team(svc)
        run = original.start(project["id"], "只读检查", mode="expert", role="web_engineer")
        await asyncio.wait_for(original.active[run["id"]], 5)
        assert run["status"] == "interrupted"
        assert run["pause_reason"] == "run_token_budget"
        child_id = run["tasks"][0]["subagents"][0]["id"]
        restored = Team(svc)
        resumed = restored.resume(run["id"], max_run_tokens=4000)
        await asyncio.wait_for(restored.active[run["id"]], 5)
        assert resumed["status"] == "completed", resumed.get("error")
        assert [child["id"] for child in resumed["tasks"][0]["subagents"]] == [child_id]
        assert len([request for request in svc.model.requests if is_child(request["messages"])]) == 1
        assert sum(resumed["usage"].values()) == len(svc.model.requests) * 200

    asyncio.run(main())


def test_child_output_budget_caps_requests_and_reports_incomplete(services):
    def script(messages, tools):
        if is_child(messages):
            value = reply("", call("read_file", path="logic.js"))
            value.usage = {"prompt_tokens": 10, "completion_tokens": 1024}
            return value
        outputs = tool_results(messages)
        if outputs:
            assert "task_token_budget" in outputs[0]
            return reply("已收到未完成结果")
        return reply("", delegation())

    svc = services(script)
    svc.settings.update({"agent": {"max_subagent_output_tokens": 1024}})
    team, run, task = make_parent(svc)
    result = asyncio.run(parent_agent(team, run).run("inspect"))
    assert result.status == "completed" and result.tool_errors
    child, = task["subagents"]
    assert child["status"] == "incomplete" and child["termination_reason"] == "task_token_budget"
    requests = [request for request in svc.model.requests if is_child(request["messages"])]
    assert len(requests) == 1 and requests[0]["max_tokens"] <= 1024


@pytest.mark.parametrize("key,value", [("max_subagents", -1), ("max_subagents", 9), ("max_subagents", True),
                                      ("max_subagent_steps", 0), ("max_subagent_steps", 25),
                                      ("max_subagent_output_tokens", 1), ("max_subagent_seconds", 601)])
def test_subagent_settings_reject_invalid_values_before_saving(tmp_path, key, value):
    from ruojing.config import Settings
    settings = Settings(tmp_path / "settings.json")
    with pytest.raises(ValueError):
        settings.update({"agent": {key: value}})
    assert not settings.path.exists()


def test_subagent_persona_resolution_and_capability_intersection(services):
    from ruojing.runtime.subagents import intersect_subagent_tools, resolve_subagent_persona

    assert resolve_subagent_persona("web_engineer", "定位逻辑").name == "code_investigator"
    assert resolve_subagent_persona("qa", "复核验收").name == "acceptance_reviewer"
    assert resolve_subagent_persona("artist", "核查素材").name == "asset_auditor"
    assert resolve_subagent_persona("web_engineer", "[persona:asset_auditor] 核对贴图").name == "asset_auditor"

    custom = {
        "strict_reader": {
            "description": "仅读文件",
            "instructions": "只读取目标文件并报告接口签名。",
            "expected_outputs": ["接口签名"],
            "tools": ["read_file", "write_file"],  # write_file must be stripped by READ_TOOLS intersection
        }
    }
    persona = resolve_subagent_persona("web_engineer", "[persona:strict_reader] 查接口", custom_personas=custom)
    assert persona.name == "strict_reader"
    assert intersect_subagent_tools({"read_file", "search_files", "write_file"}, persona) == {"read_file"}

    svc = services(lambda m, t: reply("unused"))
    team, run, task = make_parent(svc)
    run["context"]["subagent_personas"] = custom
    seen_child = []

    def script(messages, tools):
        if is_child(messages):
            seen_child.append((messages[0]["content"], {t["function"]["name"] for t in tools}))
            return reply("接口签名: scoreIncrement")
        if not tool_results(messages):
            return reply("", call("delegate_task", title="[persona:strict_reader] 查接口", instructions="读 logic.js"))
        return reply("done")

    svc.model.script = script
    assert asyncio.run(parent_agent(team, run).run("inspect")).status == "completed"
    assert task["subagents"][0]["persona"] == "strict_reader"
    assert len(seen_child) == 1
    assert "# 调查视角（strict_reader）" in seen_child[0][0]
    assert "期望输出契约：接口签名" in seen_child[0][0]
    assert seen_child[0][1] == {"read_file"}


def test_subagent_resume_from_and_io_contract(services):
    seen_child_systems = []
    child_tasks = []

    def script(messages, tools):
        outputs = tool_results(messages)
        if is_child(messages):
            seen_child_systems.append(messages[0]["content"])
            child_tasks.append(messages[1]["content"])
            if "续接前序子代理" in messages[0]["content"]:
                return reply("续接调查结论：已确认 comboMultiplier 在 logic.js 第 2 行。")
            return reply("首次调查结论：logic.js 定义了 scoreIncrement = 7 [r9 read_file]。")
        if len(outputs) == 0:
            return reply("", call(
                "delegate_task",
                title="首轮调查",
                instructions="查 logic.js 的分数增量",
                inputs=["logic.js"],
                outputs=["scoreIncrement 数值"],
            ))
        if len(outputs) == 1:
            first_id = json.loads(outputs[0])["id"]
            return reply("", call(
                "delegate_task",
                title="续接追问",
                instructions="继续确认连击倍率",
                resume_from=first_id,
                outputs=["comboMultiplier 位置"],
            ))
        return reply("全部调查完成")

    svc = services(script)
    team, run, task = make_parent(svc)
    agent = parent_agent(team, run)
    result = asyncio.run(agent.run("检查计分逻辑"))
    assert result.status == "completed"
    assert len(task["subagents"]) == 2
    first, second = task["subagents"]
    assert first["io_contract"] == {"inputs": ["logic.js"], "outputs": ["scoreIncrement 数值"]}
    assert second["resumed_from"] == first["id"]
    assert "输入契约：logic.js" in seen_child_systems[0]
    assert "期望输出契约：" in seen_child_systems[0] and "scoreIncrement 数值" in seen_child_systems[0]
    assert f"续接前序子代理（{first['id']}）" in seen_child_systems[1]
    assert "首轮调查" in child_tasks[1]
    assert "scoreIncrement = 7" not in seen_child_systems[1]
    assert "scoreIncrement = 7" in child_tasks[1] and "[r9 read_file]" not in child_tasks[1]


def test_tool_receipt_helpers_and_citation_verification():
    from ruojing.runtime.tool_receipts import (
        TOOL_RECEIPT_KEY,
        extract_tool_receipts,
        make_tool_receipt,
        parse_citations,
        render_receipt_ledger,
        validate_receipt_verdict,
        verify_receipt_citations,
    )

    r1 = make_tool_receipt(
        call_id="c1",
        tool_name="read_file",
        arguments='{"path": "logic.js"}',
        ok=True,
        output_text="export const scoreIncrement = 7;\n",
    )
    r2 = make_tool_receipt(
        call_id="c2",
        tool_name="search_files",
        arguments={"query": "missing"},
        ok=False,
        output_text="错误：未找到匹配",
        error_code="NOT_FOUND",
    )
    messages = [
        {"role": "user", "content": "check"},
        {"role": "tool", "tool_call_id": "c1", "content": "ok", TOOL_RECEIPT_KEY: r1},
        {"role": "tool", "tool_call_id": "c2", "content": "err", TOOL_RECEIPT_KEY: r2},
    ]
    extracted = extract_tool_receipts(messages)
    assert [item["id"] for item in extracted] == ["r1", "r2"]
    assert extracted[0]["status"] == "success" and extracted[1]["status"] == "error"
    assert extracted[1]["error_code"] == "NOT_FOUND"

    ledger = render_receipt_ledger(extracted)
    assert "[工具回执账本]" in ledger
    assert "- r1 | read_file | status=success" in ledger
    assert "- r2 | search_files | status=error" in ledger and "error_code=NOT_FOUND" in ledger

    # Oversized digit sequences are ignored safely; duplicates preserve first-seen order.
    assert parse_citations("见 [r1 read_file]、[r1 read_file]、[r2]、[r999999999999]") == [
        ("r1", "read_file"),
        ("r2", None),
    ]

    ok_verdict = verify_receipt_citations("logic.js 中 scoreIncrement = 7 [r1 read_file]", extracted)
    assert ok_verdict["citation_resolved"] is True
    assert ok_verdict["resolved"] == ["r1"]
    assert ok_verdict["failed"] == [] and ok_verdict["unknown"] == []
    assert ok_verdict["receipt_count"] == 2
    assert validate_receipt_verdict(ok_verdict) == ok_verdict
    assert validate_receipt_verdict({"source": "receipt_citations"}) is None

    bad_verdict = verify_receipt_citations(
        "结论 [r1 search_files] 与 [r2 search_files] 与 [r9 read_file]",
        extracted,
    )
    assert bad_verdict["citation_resolved"] is False
    assert bad_verdict["resolved"] == []
    assert bad_verdict["unknown"] == ["r9"]
    assert {item["id"] for item in bad_verdict["failed"]} == {"r1", "r2"}

    empty_verdict = verify_receipt_citations("没有任何引用", extracted)
    assert empty_verdict["citation_resolved"] is False
    assert "UNVERIFIED" in empty_verdict["summary"]


def test_subagent_receives_receipt_ledger_and_parent_verifies_citations(services):
    child_requests = []

    def script(messages, tools):
        outputs = tool_results(messages)
        assert all("_tool_receipt" not in m for m in messages)
        if is_child(messages):
            child_requests.append(json.loads(json.dumps(messages)))
            if not outputs:
                return reply("", call("read_file", path="logic.js"))
            assert "[工具回执账本]" in messages[-1]["content"]
            assert "- r1 | read_file | status=success" in messages[-1]["content"]
            return reply("logic.js 定义了 scoreIncrement = 7 [r1 read_file]。")
        if not outputs:
            return reply("", delegation())
        payload = json.loads(outputs[0])
        verdict = payload["receipt_verdict"]
        assert verdict["citation_resolved"] is True
        assert verdict["resolved"] == ["r1"]
        assert verdict["receipt_count"] == 1
        return reply("父任务已核对子代理引用。")

    svc = services(script)
    team, run, task = make_parent(svc)
    result = asyncio.run(parent_agent(team, run).run("inspect"))
    assert result.status == "completed"
    assert len(child_requests) == 2
    child, = task["subagents"]
    assert child["receipt_verdict"]["citation_resolved"] is True
    assert child["receipt_verdict"]["resolved"] == ["r1"]


def test_subagent_fabricated_or_mismatched_citations_surface_in_verdict(services):
    def script(messages, tools):
        outputs = tool_results(messages)
        if is_child(messages):
            if not outputs:
                return reply("", call("read_file", path="logic.js"))
            return reply("编造引用 [r9 read_file] 且锚点不匹配 [r1 search_files]。")
        if not outputs:
            return reply("", delegation())
        payload = json.loads(outputs[0])
        verdict = payload["receipt_verdict"]
        assert payload["status"] == "completed"
        assert verdict["citation_resolved"] is False
        assert verdict["unknown"] == ["r9"]
        assert len(verdict["failed"]) == 1 and verdict["failed"][0]["id"] == "r1"
        return reply("已识别未解析引用。")

    svc = services(script)
    team, run, task = make_parent(svc)
    result = asyncio.run(parent_agent(team, run).run("inspect"))
    assert result.status == "completed"
    child, = task["subagents"]
    assert child["receipt_verdict"]["citation_resolved"] is False
    assert child["receipt_verdict"]["unknown"] == ["r9"]
