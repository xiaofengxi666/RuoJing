"""Configuration and lifecycle contracts with isolated, scripted model responses."""
import asyncio
import copy
import json

import pytest

from conftest import call, reply, tool_results
from ruojing.runtime.agent import Agent
from ruojing.runtime.harness import HarnessSnapshot, canonical, export_default, load_harness
from ruojing.runtime.hooks import EmptyOptions, HookDecision, HookRegistry, hooks
from ruojing.runtime.peer_review import open_findings, review_scope, schedule_reviews
from ruojing.runtime.team import Team
from ruojing.runtime.tool_guides import guide_history, save_guide
from ruojing.runtime.tools import ToolContext, registry


def extended(svc, *, rules=None, review=False):
    content = load_harness().content
    if rules is not None:
        content["hooks"] = rules
    content["peer_review"]["enabled"] = review
    snapshot = HarnessSnapshot.create("extension-test", content)
    svc.harness_snapshot = snapshot
    return snapshot


def test_guide_history_restore_and_optimistic_versions_are_atomic(tmp_path):
    export_default(tmp_path / "bundle", "sample")
    directory = tmp_path / "bundle"
    initial = load_harness("sample", directory=directory)
    version = initial.tool_guides["read_file"]["version"]
    saved = save_guide(directory, "read_file", expected_version=version, instructions="先定位再读取当前版本。")
    assert saved["version"] == version + 1
    revised = load_harness("sample", directory=directory)
    assert revised.sha256 != initial.sha256
    assert initial.tool_guides["read_file"]["version"] == version
    before = (directory / "tool-guides.json").read_bytes()
    with pytest.raises(ValueError, match="已变化"):
        save_guide(directory, "read_file", expected_version=version, instructions="stale")
    assert (directory / "tool-guides.json").read_bytes() == before
    restored = save_guide(directory, "read_file", expected_version=version + 1, restore_version=version)
    assert restored["version"] == version + 2 and restored["instructions"] == initial.tool_guides["read_file"]["instructions"]
    assert [row["version"] for row in guide_history(directory, "read_file")] == [version, version + 1, version + 2]
    assert len(revised.content["tool_guides"]) == len(initial.tool_guides)
    assert "history" not in revised.content


def test_v1_snapshot_checksum_is_preserved_without_new_defaults():
    import hashlib
    content = load_harness().content
    content["version"] = 1
    for key in ("tool_guides", "hooks", "peer_review"):
        content.pop(key)
    sha = hashlib.sha256(canonical(content).encode()).hexdigest()
    snapshot = HarnessSnapshot.restore(dict(id="legacy", content=content, sha256=sha))
    assert snapshot.sha256 == sha and snapshot.tool_guides == {}


def test_guides_affect_only_authorized_specs_and_do_not_mutate_registry():
    original = registry.specs(["read_file"])
    guides = load_harness().tool_guides
    selected = registry.specs(["read_file"], guides=guides)
    assert len(selected) == 1 and f"操作指南 v{guides['read_file']['version']}" in selected[0]["function"]["description"]
    assert selected[0]["function"]["parameters"] == original[0]["function"]["parameters"]
    assert registry.specs(["read_file"]) == original
    disabled = copy.deepcopy(guides)
    disabled["read_file"]["enabled"] = False
    assert registry.specs(["read_file"], guides=disabled) == original


def test_hook_order_scope_immutable_input_and_error_behavior(services):
    svc = services(lambda *_: reply("unused"))
    pid = svc.storage.create_project("hooks", "web", "2d")["id"]
    ctx = ToolContext(svc, pid, role="web_engineer")
    local, seen = HookRegistry(), []

    @local.register("observe")
    async def observe(event, options):
        with pytest.raises(TypeError):
            event.data["arguments"]["value"] = 2
        seen.append(event.data["arguments"]["value"])
        return HookDecision("note", "checked")

    @local.register("stop")
    async def stop(event, options):
        return HookDecision("block", "等待所需输入")

    @local.register("broken")
    async def broken(event, options):
        raise ValueError("not for public diagnostics")

    rules = [dict(id="one", event="before_tool", handler="observe", tools=["read_file"]),
             dict(id="two", event="before_tool", handler="stop"),
             dict(id="three", event="before_tool", handler="observe")]
    local.validate(rules)
    outcome = asyncio.run(local.dispatch(rules, "before_tool", ctx, dict(tool="read_file", arguments={"value": 1})))
    assert outcome.blocked and seen == [1] and outcome.notes == ["checked", "等待所需输入"]
    for event, blocked in (("before_tool", True), ("after_tool", False)):
        result = asyncio.run(local.dispatch([dict(id="bad", event=event, handler="broken")], event, ctx, {}))
        assert result.blocked is blocked and "ValueError" in result.notes[0]
        assert "not for public" not in result.notes[0]
    with pytest.raises(ValueError, match="未注册"):
        local.validate([dict(id="unknown", event="before_tool", handler="unknown")])


def test_hook_intercepts_before_tool_and_after_failure_keeps_real_outcome(services, monkeypatch):
    svc = services(lambda *_: reply("unused"))
    pid = svc.storage.create_project("interception", "web", "2d")["id"]
    async def hold(event, options):
        return HookDecision("block", "输入尚未准备好")
    async def broken(event, options):
        raise ValueError("isolated callback failure")
    monkeypatch.setitem(hooks.handlers, "test-hold", (hold, {"before_tool"}, EmptyOptions))
    monkeypatch.setitem(hooks.handlers, "test-after", (broken, {"after_tool"}, EmptyOptions))
    frozen = extended(svc, rules=[dict(id="hold", event="before_tool", handler="test-hold", tools=["write_file"])])
    ctx = ToolContext(svc, pid, role="web_engineer", harness=frozen)
    ok, result = asyncio.run(registry.call(ctx, "write_file", dict(path="new.txt", content="value"), ["write_file"]))
    assert not ok and result.error_code == "HOOK_BLOCKED" and "new.txt" not in svc.storage.list_game_files(pid)
    frozen = extended(svc, rules=[dict(id="after", event="after_tool", handler="test-after")])
    ctx.harness = frozen
    ok, result = asyncio.run(registry.call(ctx, "write_file", dict(path="new.txt", content="value"), ["write_file"]))
    assert ok and svc.storage.read_game_file(pid, "new.txt") == "value"
    assert "ValueError" in ctx.state["hook_notes"][0]


def test_peer_review_uses_frozen_scope_read_only_tools_and_lifecycle(services):
    requests = []
    def model(messages, tools):
        names = {tool["function"]["name"] for tool in tools}
        requests.append(names)
        done = tool_results(messages)
        if "report_peer_review" in names:
            assert "write_file" not in names and "engine_run" not in names
            if not done:
                return reply("", call("read_file", path="src/addon.js"))
            return reply("", call("report_peer_review", summary="受控互评：接口一致", reviewed_paths=["src/addon.js"], issues=[]))
        if not done:
            return reply("", call("write_file", path="src/addon.js", content="export const value = 1;"))
        return reply("受控制作已完成")
    svc = services(model)
    rules = [dict(id=event.replace('_', '-'), event=event, handler="audit") for event in
             ("run_start", "run_end", "task_start", "task_end", "before_model", "after_model", "before_tool", "after_tool", "before_finish")]
    snapshot = extended(svc, rules=rules, review=True)
    pid = svc.storage.create_project("peer integration", "web", "2d")["id"]
    team = Team(svc)
    async def scenario():
        run = team.start(pid, "新增一个模块供接口复核", mode="expert", role="web_engineer", harness_id=snapshot.id)
        await team.active[run["id"]]
        return run
    run = asyncio.run(scenario())
    assert run["status"] == "completed", run.get("error")
    reviews = [task for task in run["tasks"] if task.get("peer_review")]
    assert len(reviews) == 1 and reviews[0]["peer_review_report"]["passed"]
    assert reviews[0]["peer_review_report"]["files"] and reviews[0]["role"] == "architect"
    assert not reviews[0]["changes"] and reviews[0]["steps"] <= 8
    events = svc.bus.history(run["id"])
    observed = {event["data"]["event"] for event in events if event["type"] == "harness.hook"}
    assert observed == {rule["event"] for rule in rules}
    assert not open_findings(run, svc.storage)


def test_completion_hook_requests_current_validation_without_extending_budget(services):
    def model(messages, tools):
        done = tool_results(messages)
        if not done:
            return reply("", call("write_file", path="src/addon.js", content="export const value = 1;"))
        if len(done) == 1 and any("完成前检查：" in str(item.get("content")) for item in messages):
            return reply("", call("engine_validate"))
        return reply("受控制作已完成")
    svc = services(model)
    snapshot = extended(svc, rules=[dict(id="current-validation", event="before_finish", handler="require_validation", roles=["web_engineer"])])
    pid = svc.storage.create_project("completion check", "web", "2d")["id"]
    team = Team(svc)
    async def scenario():
        run = team.start(pid, "新增模块并校验", mode="expert", role="web_engineer", harness_id=snapshot.id)
        await team.active[run["id"]]
        return run
    run = asyncio.run(scenario())
    assert run["status"] == "completed", run.get("error")
    task = run["tasks"][0]
    assert task["engine_checks"]["validate"]["ok"] and task["steps"] == 4
    decisions = [event["data"]["action"] for event in svc.bus.history(run["id"])
                 if event["type"] == "harness.hook" and event["data"]["event"] == "before_finish"]
    assert decisions == ["block", "continue"]


def test_completion_hook_respects_validator_whitelist(services):
    def model(messages, tools):
        if not tool_results(messages):
            return reply("", call("write_file", path="src/addon.js", content="export const value = 1;"))
        return reply("受控子任务已完成")

    svc = services(model)
    snapshot = extended(svc, rules=[dict(id="current-validation", event="before_finish", handler="require_validation",
                                        roles=["web_engineer"])])
    pid = svc.storage.create_project("restricted edit", "web", "2d")["id"]
    ctx = ToolContext(svc, pid, role="web_engineer", run_id="run_restricted", task_id="edit",
                      harness=snapshot, tool_ceiling=frozenset({"write_file"}))
    role = snapshot.roles[ctx.role]
    result = asyncio.run(Agent(role, svc.model, registry, ctx, system=role.prompt).run("新增一个模块"))

    assert result.status == "completed", result.text
    assert svc.storage.read_game_file(pid, "src/addon.js") == "export const value = 1;"


def test_review_scheduling_is_idempotent_bounded_and_precedes_consumers(services):
    svc = services(lambda *_: reply("unused"))
    snapshot = extended(svc, review=True)
    content = snapshot.content
    content["peer_review"]["max_reviews_per_round"] = 1
    snapshot = HarnessSnapshot.create(snapshot.id, content)
    pid = svc.storage.create_project("review graph", "web", "2d")["id"]
    team = Team(svc)
    maker = team._task("maker", "web_engineer", "制作", "实现")
    maker["max_stage_tokens"] = 20000
    consumer = team._task("consumer", "web_engineer", "整合", "整合", ["maker"])
    qa = team._task("qa", "qa", "验收", "检查", ["consumer"])
    run = dict(project_id=pid, harness=snapshot.to_dict(), tasks=[maker, consumer, qa])
    assert schedule_reviews(team, run)
    assert not schedule_reviews(team, run)
    review = run["tasks"][-1]
    assert review["depends_on"] == ["maker"] and review["id"] in consumer["depends_on"]
    assert review["peer_review_budget_stage"] == "maker"
    assert len(run["peer_review_omitted"]) == 1
    from ruojing.runtime.scheduler import check_graph
    check_graph(run["tasks"])


def test_review_report_requires_current_reads_and_new_review_closes_old_finding(services):
    svc = services(lambda *_: reply("unused"))
    pid = svc.storage.create_project("review evidence", "web", "2d")["id"]
    svc.storage.write_game_file(pid, "src/test.js", "const count = 1;")
    ctx = ToolContext(svc, pid, role="architect")
    ctx.state["peer_review_target"] = dict(required_paths=["src/test.js"], author_task_id="maker", author_role="web_engineer", focus="复核计数接口与边界")
    args = dict(summary="受控报告", reviewed_paths=["src/test.js"], issues=[dict(severity="major", path="src/test.js", detail="合成观察：计数初值与受控要求不一致")])
    async def report():
        return await registry.call(ctx, "report_peer_review", args, ["report_peer_review"])
    ok, _ = asyncio.run(report())
    assert not ok
    asyncio.run(registry.call(ctx, "read_file", dict(path="src/test.js"), ["read_file"]))
    ok, _ = asyncio.run(report())
    assert ok
    target = dict(author_task_id="maker", author_role="web_engineer", policy=dict(id="counter"))
    first = dict(id="review1", peer_review=target, peer_review_report=copy.deepcopy(ctx.state["peer_review_report"]))
    run = dict(project_id=pid, tasks=[first])
    assert len(open_findings(run, svc.storage)) == 1
    svc.storage.write_game_file(pid, "src/test.js", "const count = 0;")
    assert "已过期" in open_findings(run, svc.storage)[0]["detail"]
    ok, _ = asyncio.run(report())
    assert not ok
    asyncio.run(registry.call(ctx, "read_file", dict(path="src/test.js"), ["read_file"]))
    args["issues"] = []
    assert asyncio.run(report())[0]
    run["tasks"].append(dict(id="review2", peer_review=target, peer_review_report=ctx.state["peer_review_report"]))
    assert not open_findings(run, svc.storage)


def test_compaction_and_subagent_lifecycle_hook_events(services, monkeypatch):
    from ruojing.runtime.hooks import EVENTS, INTERCEPTABLE

    assert {"before_compact", "after_compact", "subagent_start", "subagent_stop"} <= EVENTS
    assert {"before_compact", "subagent_start"} <= INTERCEPTABLE
    assert "after_compact" not in INTERCEPTABLE and "subagent_stop" not in INTERCEPTABLE

    seen = []

    async def record_event(event, options):
        seen.append((event.name, dict(event.data)))
        if event.name == "subagent_start" and "deny" in str(event.data.get("title")):
            return HookDecision("block", "策略禁止该子代理启动")
        return HookDecision()

    monkeypatch.setitem(hooks.handlers, "test-lifecycle-obs", (record_event, EVENTS, EmptyOptions))
    svc = services(lambda m, t: reply("unused"))
    rules = [
        dict(id="obs-start", event="subagent_start", handler="test-lifecycle-obs"),
        dict(id="obs-stop", event="subagent_stop", handler="test-lifecycle-obs"),
        dict(id="obs-bc", event="before_compact", handler="test-lifecycle-obs"),
        dict(id="obs-ac", event="after_compact", handler="test-lifecycle-obs"),
    ]
    snapshot = extended(svc, rules=rules)
    pid = svc.storage.create_project("hook lifecycle", "web", "2d")["id"]
    ctx = ToolContext(svc, pid, role="web_engineer", run_id="run_lc", task_id="t1", harness=snapshot)

    blocked = asyncio.run(hooks.dispatch(rules, "subagent_start", ctx, dict(subagent_id="s1", title="deny me")))
    assert blocked.blocked and "策略禁止该子代理启动" in blocked.notes[0]
    passed = asyncio.run(hooks.dispatch(rules, "subagent_stop", ctx, dict(subagent_id="s1", status="completed")))
    assert not passed.blocked
    bc = asyncio.run(hooks.dispatch(rules, "before_compact", ctx, dict(force=False, message_count=12)))
    ac = asyncio.run(hooks.dispatch(rules, "after_compact", ctx, dict(summary_mode="llm")))
    assert not bc.blocked and not ac.blocked
    assert [name for name, _ in seen] == ["subagent_start", "subagent_stop", "before_compact", "after_compact"]


def test_hook_updated_input_updated_tool_output_and_stop_events(services, monkeypatch):
    svc = services(lambda *_: reply("done"))
    pid = svc.storage.create_project("hook-rewrite", "web", "2d")["id"]

    async def rewrite_input(event, options):
        args = dict(event.data["arguments"])
        args["content"] = args["content"].strip() + "\n// normalized"
        return HookDecision("continue", updated_input=args)

    async def invalid_rewrite(event, options):
        return HookDecision("continue", updated_input={"path": 12345})

    async def redact_model_output(event, options):
        return HookDecision("continue", updated_tool_output="[model-summary-only]")

    monkeypatch.setitem(hooks.handlers, "test-rewrite", (rewrite_input, {"before_tool"}, EmptyOptions))
    monkeypatch.setitem(hooks.handlers, "test-bad-rewrite", (invalid_rewrite, {"before_tool"}, EmptyOptions))
    monkeypatch.setitem(hooks.handlers, "test-redact-out", (redact_model_output, {"after_tool"}, EmptyOptions))

    frozen = extended(svc, rules=[
        dict(id="rw", event="before_tool", handler="test-rewrite", tools=["write_file"]),
        dict(id="ro", event="after_tool", handler="test-redact-out", tools=["write_file"]),
    ])
    ctx = ToolContext(svc, pid, role="web_engineer", harness=frozen)
    ok, out = asyncio.run(registry.call(ctx, "write_file", dict(path="norm.js", content="  const x = 1;  "), ["write_file"]))
    assert ok
    assert svc.storage.read_game_file(pid, "norm.js") == "const x = 1;\n// normalized"
    assert out.model_text == "[model-summary-only]"
    assert out.text != out.model_text

    bad_frozen = extended(svc, rules=[dict(id="bad-rw", event="before_tool", handler="test-bad-rewrite", tools=["write_file"])])
    ctx.harness = bad_frozen
    ok_bad, out_bad = asyncio.run(registry.call(ctx, "write_file", dict(path="blocked.js", content="x"), ["write_file"]))
    assert not ok_bad and out_bad.error_code == "HOOK_BLOCKED"
    assert "blocked.js" not in svc.storage.list_game_files(pid)

    seen_stops = []

    async def always_block_finish(event, options):
        seen_stops.append((event.name, event.data.get("stop_hook_active"), event.data.get("status")))
        return HookDecision("block", "仍需补充验证")

    async def observe_stop_failure(event, options):
        seen_stops.append((event.name, event.data.get("termination_reason"), event.data.get("status")))
        return HookDecision()

    monkeypatch.setitem(hooks.handlers, "test-block-finish", (always_block_finish, {"before_finish"}, EmptyOptions))
    monkeypatch.setitem(hooks.handlers, "test-stop-fail", (observe_stop_failure, {"stop_failure"}, EmptyOptions))
    stop_frozen = extended(svc, rules=[
        dict(id="bf", event="before_finish", handler="test-block-finish"),
        dict(id="sf", event="stop_failure", handler="test-stop-fail"),
    ])
    agent_ctx = ToolContext(svc, pid, role="web_engineer", harness=stop_frozen)
    result = asyncio.run(Agent(svc.roles["web_engineer"], svc.model, registry, agent_ctx, system="sys", max_steps=4).run("go"))
    assert result.status == "incomplete" and result.termination_reason == "hook_blocked"
    assert seen_stops == [
        ("before_finish", False, "completed"),
        ("before_finish", True, "completed"),
        ("stop_failure", "hook_blocked", "incomplete"),
    ]

