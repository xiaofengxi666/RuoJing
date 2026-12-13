import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest

from ruojing.benchmark import MeteredModel, estimate_cost, evaluate, expected_seed_result, regression, run_case, scenarios, seed_game, seed_knowledge, self_check_case, suite, summarize, validate_task_inputs
from ruojing.llm import ChatResult, LLMError
from ruojing.services import Services


def test_runtime_measurements_count_task_steps_and_nonempty_shadow_samples():
    from ruojing.benchmark import run_observations
    from ruojing.harness.memory import compare
    memory = dict(id="example", kind="correction")
    run = dict(created_at="2026-11-25T00:00:00", tasks=[dict(steps=3), dict(steps=5), dict(status="skipped")],
               memory_evaluation=compare([], [memory], applied="classic"))
    row = run_observations(run, [dict(type="tool.started", data=dict(tool="inspect_run_status"))])
    assert (row["task_steps"], row["status_queries"], row["memory_shadow_runs"], row["memory_selection_changes"]) == (8, 1, 1, 1)
    for missing in ([], [{}], [dict(steps=True)], [dict(steps=3), dict(steps=-1)]):
        row = run_observations(dict(run, tasks=missing, memory_evaluation=compare([], [], applied="classic")), [])
        assert row["task_steps"] is None and row["memory_shadow_runs"] == 0


def test_stage_usage_and_regression_reuses_reflect_actual_events():
    from ruojing.benchmark import run_observations
    call = dict(role="qa", prompt_tokens=10, completion_tokens=3)
    run = dict(created_at="2026-11-25T00:00:00", tasks=[], session_model_calls={
        "task:review": [call, {**call, "mcp_discovery_round": True}], "task:recheck": [{**call, "completion_tokens": None}]})
    events = [dict(type=kind, data=data) for kind, data in [
        ("tool.started", {"tool": "play_game"}), ("playtest.executed", {}), ("playtest.executed", {}),
        ("tool.output_saved", {"synopsis": True}), ("tool.output_saved", {"synopsis": False}),
        ("tool.started", {"tool": "read_tool_output"}), ("tool.completed", {"tool": "read_tool_output"}),
        ("agent.compacted", {"history_sources": 7}), ("agent.compacted", {"history_error": "OSError"}),
        ("tool.started", {"tool": "history_search"}), ("tool.completed", {"tool": "history_search"}),
        ("tool.started", {"tool": "history_read"}), ("tool.started", {"tool": "task_note"}),
        ("tool.completed", {"tool": "mcp_list_tools", "model_output_chars": 9214}),
        ("tool.completed", {"tool": "mcp_list_tools", "replayed": True}),
        ("tool.started", {"tool": "mcp_call_tool"}), ("tool.completed", {"tool": "mcp_call_tool", "ok": False}),
        ("playtest.regression", {"source": "previous_task"}), ("playtest.regression", {"source": "current_task"}),
        ("playtest.regression", {"source": "fresh"}), ("agent.budget", {"kind": "web_wrap_up"})]]
    row = run_observations(run, events)
    assert row["stage_usage"]["qa"] == dict(sessions=2, requests=3, prompt_tokens=30, completion_tokens=None)
    assert (row["play_game_calls"], row["playtest_executions"], row["regression_reuses"], row["wrap_up_reminders"]) == (1, 2, 1, 1)
    assert (row["tool_outputs_saved"], row["tool_output_synopses"], row["read_tool_output_calls"]) == (2, 1, 1)
    assert (row["history_search_calls"], row["history_read_calls"], row["task_note_calls"]) == (1, 1, 1)
    assert (row["history_sources"], row["history_index_errors"]) == (7, 1)
    assert (row["mcp_discovery_rounds"], row["mcp_list_output_chars"], row["mcp_call_attempts"], row["mcp_call_errors"]) == (1, 9214, 1, 1)


def test_suite_fixed_tasks_and_seed_fault(tmp_path):
    spec = suite()
    assert {case['kind'] for case in spec['cases']} == {'create', 'feature', 'fix'}
    assert any(case.get('knowledge_case') and 'shield' in case['acceptance'] for case in spec['cases'])
    assert len(spec['sha256']) == 64 and suite()['sha256'] == spec['sha256']
    seed_game(tmp_path / 'good', 'base')
    seed_game(tmp_path / 'bad', 'broken-restart')
    seed_game(tmp_path / 'shield', 'shield-oracle')
    good = (tmp_path / 'good/src/main.js').read_text('utf-8')
    bad = (tmp_path / 'bad/src/main.js').read_text('utf-8')
    shield = (tmp_path / 'shield/src/main.js').read_text('utf-8')
    assert good != bad and 'shield' in shield
    assert 'moves = 0; render();' in good and 'moves = 0; render();' not in bad


def test_mobile_and_module_tasks_have_independent_inputs_and_assertions(tmp_path):
    spec = suite()
    cases = {item['id']: item for item in spec['cases']}
    assert len(cases) == 7 and spec['version'] == 6
    assert cases['fix-mobile-layout']['seed'] == 'broken-mobile-layout'
    seed_game(tmp_path / 'mobile', 'broken-mobile-layout')
    assert 'min-height:28px' in (tmp_path / 'mobile/style.css').read_text('utf-8')
    assert expected_seed_result({'checks': {'mobile/core/layout': False, 'mobile/core/touch-targets': False}}, 'broken-mobile-layout')
    assert not expected_seed_result({'checks': {'mobile/core/layout': False}}, 'broken-mobile-layout')
    seed_game(tmp_path / 'input', 'modular-input')
    seed_game(tmp_path / 'oracle', 'wasd-oracle')
    assert (tmp_path / 'input/src/main.js').read_bytes() == (tmp_path / 'oracle/src/main.js').read_bytes()
    assert "w: 'up'" not in (tmp_path / 'input/src/input.js').read_text('utf-8')
    assert "w: 'up'" in (tmp_path / 'oracle/src/input.js').read_text('utf-8')
    assert {step.key for scene in scenarios('desktop', ['wasd']) for step in scene.steps if step.action == 'key'} == {'KeyW', 'KeyA', 'KeyS', 'KeyD'}
    assert not scenarios('mobile', ['wasd'])
    result = asyncio.run(evaluate('unused', tmp_path / 'oracle', tmp_path / 'checks', ['module-contract']))
    assert result['checks']['contract/main-preserved']
    (tmp_path / 'oracle/src/main.js').write_text('// changed main module', encoding='utf-8')
    result = asyncio.run(evaluate('unused', tmp_path / 'oracle', tmp_path / 'checks', ['module-contract']))
    assert not result['passed']


def test_paused_touch_may_be_blocked_only_for_the_no_movement_check():
    [pause] = scenarios("mobile", ["pause"])
    [blocked] = [step for step in pause.steps if step.allow_blocked]
    assert (blocked.label, blocked.action, blocked.expect.path, blocked.expect.operator) == (
        "ignore-while-paused", "touch", "y", "unchanged")
    assert {step.expect.path: step.expect.value for step in pause.steps
            if step.label in {"paused-x", "paused-y", "keep-moves"}} == {"x": 1, "y": 0, "moves": 1}
    assert any(step.label == "win-after-resume" and step.expect.value == "won" for step in pause.steps)


def test_mobile_viewport_expansion_cannot_hide_layout_or_offscreen_controls(tmp_path, monkeypatch):
    async def expanded(_browser, _root, _folder, scenario):
        observation = dict(overflow=False, viewport=dict(width=441, height=953),
                           controls=[dict(x=0, y=850, width=64, height=48)])
        return dict(initial=observation, steps=[], ok=True,
                    checks=[dict(label=step.label, passed=True) for step in scenario.steps if step.expect])
    monkeypatch.setattr('ruojing.benchmark.run_scenario', expanded)
    result = asyncio.run(evaluate('unused', tmp_path, tmp_path / 'results', ['core']))
    assert result['checks']['desktop/core/layout']
    assert result['checks']['desktop/core/controls-in-viewport']
    assert not result['checks']['mobile/core/layout']
    assert not result['checks']['mobile/core/controls-in-viewport']


def test_module_self_check_rejects_always_passing_grader(tmp_path, monkeypatch):
    async def always_passes(*_):
        return dict(passed=True, checks={'contract/main-preserved': True}, scenarios=[])
    monkeypatch.setattr('ruojing.benchmark.evaluate', always_passes)
    case = next(item for item in suite()['cases'] if item['id'] == 'extend-input-module')
    record = asyncio.run(self_check_case(case, 'unused', tmp_path))
    assert record['oracle']['passed']
    assert not record['control']['expected_result_verified']
    assert not record['expected_result_verified']


def test_knowledge_seeding_and_comparison_summary(tmp_path):
    spec = suite()
    svc = Services.create(tmp_path / 'home')
    try:
        pid = svc.storage.create_project('knowledge-test', 'web', '2d')['id']
        other = svc.storage.create_project('untouched', 'web', '2d')['id']
        initial_policy = svc.workspaces.get(pid)['policy']
        assert seed_knowledge(svc, pid, spec, False) == []
        assert svc.workspaces.get(pid)['policy'] == initial_policy
        seeded = seed_knowledge(svc, pid, spec, True)
        assert svc.workspaces.get(pid)['policy'] == {**initial_policy, 'shared_knowledge': True}
        assert svc.workspaces.get(other)['policy'] == initial_policy
        assert len(seeded) == len(spec['knowledge'])
        case = next(c for c in spec['cases'] if c['id'] == 'add-shield-hazard')
        # Use the same project-policy-aware path as Team.start, not Library's
        # legacy fallback that permits global knowledge when no workspace exists.
        snap = svc.context_snapshot(svc.storage.get_project(pid), case['prompt'])
        # 项目约定常驻注入；护盾规范进入按需目录首位；无关的贸易与 Godot 知识被过滤。
        assert len(snap['knowledge']) == 1 and '项目交互与命名基准' in snap['knowledge'][0]['title']
        assert len(snap['knowledge_catalog']) == 1 and '护盾补给与裂隙机关规范' in snap['knowledge_catalog'][0]['title']
    finally:
        svc.preview.close()

    rows = [
        dict(mode='live', kind='feature', knowledge_mode='off', success=False, model_requests=12,
             usage=dict(prompt_tokens=10000, completion_tokens=2000), usage_complete=True,
             knowledge_reads_count=0, knowledge_read_chars=0, estimated_cost=0.1),
        dict(mode='live', kind='feature', knowledge_mode='on', success=True, model_requests=15,
             usage=dict(prompt_tokens=14000, completion_tokens=2500), usage_complete=True,
             knowledge_reads_count=2, knowledge_read_chars=3200, estimated_cost=0.14),
    ]
    totals = summarize(rows)
    comp = totals['knowledge_comparison']
    assert comp['success_rate_delta'] == 1.0
    assert comp['prompt_tokens_delta'] == 4000 and comp['completion_tokens_delta'] == 500
    assert comp['total_tokens_delta'] == 4500 and comp['knowledge_reads_delta'] == 2


def test_missing_after_checks_are_regressions_and_empty_denominators_are_unknown():
    assert regression(None, {})['rate'] is None
    result = regression({'checks': {'old-good': True, 'old-bad': False}}, {'checks': {'new-good': True}})
    assert result['rate'] == 1 and result['regressed_checks'] == ['old-good']
    assert summarize([{'mode': 'self-check'}])['success_rate'] is None
    rows = [dict(mode='live', kind='create', success=True, estimated_cost=None),
            dict(mode='live', kind='fix', success=False, estimated_cost=0.4,
                 regression=dict(eligible_checks=4, regressed_checks=['old-good']))]
    totals = summarize(rows)
    assert totals['success_rate'] == .5 and totals['regression_rate'] == 1
    assert totals['estimated_cost'] is None and totals['cost_coverage'] == 1
    assert estimate_cost({'prompt_tokens': 1000, 'completion_tokens': 200}, True, 2, 8) == .0036
    assert estimate_cost({'prompt_tokens': 1000}, False, 2, 8) is None


def test_model_budget_includes_failed_requests_and_missing_usage(monkeypatch):
    async def exercise():
        model = MeteredModel({}, 2)
        async def chat(*args, **kwargs):
            return ChatResult(content='ok', usage={'prompt_tokens': 12})
        monkeypatch.setattr(model.client, 'chat', chat)
        await model.chat([])
        assert not model.usage_complete
        async def fail(*args, **kwargs):
            raise LLMError('transport')
        monkeypatch.setattr(model.client, 'chat', fail)
        with pytest.raises(LLMError, match='transport'):
            await model.chat([])
        assert not model.request_limit_hit
        with pytest.raises(LLMError, match='上限') as refused:
            await model.chat([])
        assert model.request_limit_hit and refused.value.code == "benchmark_request_limit"
        assert model.calls == 2 and model.responses == 1
    asyncio.run(exercise())


@pytest.mark.parametrize("overrides,expected", [({}, 32768), ({"truncation_max_tokens": 12288}, 12288),
                                               ({"truncation_max_tokens": 0}, 8192)])
def test_meter_sends_effective_retry_output_cap(monkeypatch, overrides, expected):
    import httpx
    from test_llm import client, event

    _, requests = client(monkeypatch, [httpx.Response(200, text=event({"content": "ok"}, "stop"))])
    meter = MeteredModel({"base_url": "http://localhost/v1", "model": "test", "max_tokens": 8192, **overrides}, 1)
    asyncio.run(meter.chat([], max_tokens=32768, escalate_output=True))
    assert requests[0]["max_tokens"] == expected


def test_cache_pricing_uses_reported_hit_tokens_and_keeps_missing_usage_unknown(monkeypatch):
    model = MeteredModel({"model": "priced"}, 2)
    async def cached(*args, **kwargs):
        return ChatResult(content="ok", usage={"prompt_tokens": 1000, "completion_tokens": 100,
            "prompt_cache_hit_tokens": 600, "prompt_cache_miss_tokens": 400})
    monkeypatch.setattr(model.client, "chat", cached)
    asyncio.run(model.chat([]))
    buckets, price = model.costs(2, 8, cached_input_price=.04)
    assert buckets['priced']['cached_tokens'] == 600 and price == .001624
    assert model.costs(1, 4, cached_input_price=.02)[1] == price / 2
    assert estimate_cost(model.usage, True, 2, 8, cached_input_price=.04) is None
    assert estimate_cost(model.usage, True, 2, 8, cached_input_price=.04, cached_tokens=1001) is None


def test_browser_crash_cannot_reduce_oracle_denominator(tmp_path, monkeypatch):
    async def crash(*args):
        return dict(initial={}, steps=[], checks=[], errors=['browser crash'], ok=False)
    monkeypatch.setattr('ruojing.benchmark.run_scenario', crash)
    result = asyncio.run(evaluate('browser', tmp_path, tmp_path / 'results', ['core']))
    assert not result['passed']
    assert len(result['checks']) >= 30
    assert result['evaluated'] is False
    assert not any(result['checks'].values())


@pytest.mark.parametrize("failure", ["assertion", "runtime", "missing", "incomplete", "unknown"])
def test_browser_metrics_separate_errors_assertions_and_incomplete_scenes(tmp_path, monkeypatch, failure):
    async def browser(_browser, _root, _folder, scenario):
        observation = dict(overflow=False, viewport=dict(width=390, height=844),
                           controls=[dict(x=0, y=0, width=48, height=48)])
        checks = [dict(label=step.label, passed=not (failure == "assertion" and step.label == "lose"))
                  for step in scenario.steps if step.expect and not (failure == "missing" and step.label == "lose")]
        result = dict(initial=observation, steps=[dict(observation=observation) for _ in scenario.steps], checks=checks,
                      errors=["ReferenceError: broken"] if failure == "runtime" else [], ok=False)
        if failure == "incomplete":
            result["steps"].pop()
        if failure == "unknown":
            result.pop("errors")
        return result

    monkeypatch.setattr('ruojing.benchmark.run_scenario', browser)
    result = asyncio.run(evaluate('unused', tmp_path, tmp_path / 'results', ['core']))
    assert not result['passed'] and result['metrics_version'] == 2
    assert not expected_seed_result(result, "base")
    for device, scene in zip(("desktop", "mobile"), result["scenarios"]):
        assert not scene["ok"]
        assert result["checks"][f"{device}/core/runtime"] == (failure not in {"runtime", "unknown"})
        assert scene["runtime_errors"] == (1 if failure == "runtime" else None if failure == "unknown" else 0)
        assert scene["failed_assertions"] == (["lose"] if failure == "assertion" else [])
        assert scene["unverified_assertions"] == (["lose"] if failure == "missing" else [])
    if failure == "assertion":
        before = {"checks": {key: True for key in result["checks"]}}
        assert regression(before, result)["regressed_checks"] == ["desktop/core/lose", "mobile/core/lose"]


def test_restart_seed_rejects_runtime_errors_or_unverified_reset_checks():
    checks = {f"{device}/core/{label}": False for device in ("desktop", "mobile")
              for label in ("reset-moves", "runtime")}
    assert not expected_seed_result({"checks": checks}, "broken-restart")
    checks.update({f"{device}/core/runtime": True for device in ("desktop", "mobile")})
    assert expected_seed_result({"checks": checks}, "broken-restart")
    assert not expected_seed_result({"checks": checks, "scenarios": [
        {"unverified_assertions": ["reset-moves"]}]}, "broken-restart")


def test_task_input_validation_preserves_knowledge_ablation_and_case_selection():
    spec = suite()
    for knowledge in ("off", "on", "compare"):
        args = SimpleNamespace(mode="live", case=["add-shield-hazard"], knowledge=knowledge)
        assert validate_task_inputs(spec, args)[0]["required_knowledge"]
    args = SimpleNamespace(mode="live", case=["fix-restart"], knowledge="off",
                           compare_agent_settings={"auto_direct_web": True})
    assert validate_task_inputs(spec, args)[0]["id"] == "fix-restart"


def test_live_runner_cannot_accept_models_unverified_completion(tmp_path, monkeypatch):
    async def claims_done(*args, **kwargs):
        return ChatResult(content='已经完成，全部功能通过。', usage={'prompt_tokens': 30, 'completion_tokens': 8})
    async def oracle(*args):
        return {'passed': False, 'checks': {'desktop/core/win': False}, 'scenarios': []}
    monkeypatch.setattr('ruojing.llm.OpenAICompatible.chat', claims_done)
    monkeypatch.setattr('ruojing.benchmark.evaluate', oracle)
    args = SimpleNamespace(max_requests=4, timeout=10, currency='CNY', input_price=None, output_price=None)
    spec = suite()
    result = asyncio.run(run_case(spec['cases'][0], spec, tmp_path, 'unused-browser', {'model': 'test-model'}, args))
    assert result['mode'] == 'live' and not result['success']
    assert result['model_requests'] <= 4
    assert not result['after']['passed']
    assert (tmp_path / 'result.json').is_file() and (tmp_path / 'run.json').is_file()


@pytest.mark.parametrize("case_id, new_game", [("create-grid", True), ("add-pause", False)])
def test_live_runner_preserves_agent_quality_and_generation_choices(tmp_path, monkeypatch, case_id, new_game):
    import json
    async def claims_done(*args, **kwargs):
        return ChatResult(content='已经完成', usage={'prompt_tokens': 30, 'completion_tokens': 8})
    async def oracle(browser, root, output, acceptance):
        before = output.name == 'before'
        if before:
            assert root == tmp_path / 'game'
            assert (root / 'index.html').is_file()
        return {'passed': before, 'checks': {'desktop/core/win': before}, 'scenarios': []}
    monkeypatch.setattr('ruojing.llm.OpenAICompatible.chat', claims_done)
    monkeypatch.setattr('ruojing.benchmark.evaluate', oracle)
    args = SimpleNamespace(max_requests=4, timeout=10, currency='CNY', input_price=None, output_price=None,
        execution_mode='agent', production_route='engine', quality='high', creation_stage='deliver',
        generation_options={'image': False, 'model3d': False})
    spec = suite()
    case = next(case for case in spec['cases'] if case['id'] == case_id)
    result = asyncio.run(run_case(case, spec, tmp_path, 'unused', {'model': 'test'}, args))
    run = json.loads((tmp_path / 'run.json').read_text('utf-8'))
    assert run['mode'] == result['execution_mode'] == 'agent'
    assert run['quality'] == result['quality'] == 'high'
    assert run['generation_options'] == result['generation_options'] == args.generation_options
    assert bool(run.get('agent_game_gate')) is new_game
    assert not result['success']


def test_skill_trial_uses_live_prompt_and_independent_oracle_in_isolated_home(tmp_path, monkeypatch):
    import json
    seen, calls = [], []
    async def model(self, messages, tools=None, **kwargs):
        seen.append(json.dumps(messages, ensure_ascii=False))
        return ChatResult(content="全部通过", usage={"prompt_tokens": 20, "completion_tokens": 4})
    async def oracle(*args):
        return {"passed": False, "checks": {"independent-win": False}, "scenarios": []}
    monkeypatch.setattr("ruojing.llm.OpenAICompatible.chat", model)
    monkeypatch.setattr("ruojing.benchmark.evaluate", oracle)
    args = SimpleNamespace(max_requests=4, timeout=10, currency="CNY", input_price=None, output_price=None, max_run_tokens=100000)
    skill = dict(name="trial", description="trial", instructions="CANDIDATE_MARKER", activation="always")
    spec = suite()
    result = asyncio.run(run_case(spec["cases"][0], spec, tmp_path, "unused", {"model": "test"}, args,
                                  skill=skill, on_model_call=calls.append))
    assert any("CANDIDATE_MARKER" in prompt for prompt in seen)
    assert result["skill_used"] and not result["success"] and result["mode"] == "live" and not result["replayed"]
    assert len(calls) == result["model_requests"] and calls == result["model_calls"]
    saved_run = json.loads((tmp_path / "run.json").read_text("utf-8"))
    for key in ("harness_id", "harness_sha", "runtime_sha", "tool_schema_sha"):
        assert result[key] == saved_run[key]
    assert json.loads((tmp_path / "home/settings.json").read_text("utf-8"))["llm"]["api_key"] == ""


def test_meter_records_each_failed_or_cached_call_without_credentials(monkeypatch):
    rows = []
    model = MeteredModel({"model": "test", "api_key": "private-marker"}, 2, on_call=rows.append)
    async def cached(*args, **kwargs):
        return ChatResult(content="ok", usage={"prompt_tokens": 20, "completion_tokens": 3,
            "prompt_tokens_details": {"cached_tokens": 12}})
    async def failure(*args, **kwargs):
        raise LLMError("private-marker")
    async def scenario():
        monkeypatch.setattr(model.client, "chat", cached)
        await model.chat([])
        monkeypatch.setattr(model.client, "chat", failure)
        with pytest.raises(LLMError):
            await model.chat([])
    asyncio.run(scenario())
    assert len(rows) == 2 and rows[0]["cached_tokens"] == 12
    assert rows[1]["status"] != "completed" and rows[1]["prompt_tokens"] is None
    assert "private-marker" not in json.dumps(rows)


@pytest.mark.parametrize("fault,enabled,limit,attempts,code,status", [
    ("gateway", True, 2, 2, "model_error", 502),
    ("timeout", True, 2, 2, "model_error", None),
    ("gateway", False, 2, 1, "model_error", 502),
    ("gateway", True, 1, 1, "model_error", 502),
    ("quota", True, 2, 1, "quota_exceeded", 429),
    ("auth", True, 2, 1, "model_error", 401),
    ("long_wait", True, 2, 1, "rate_limited", 429),
    ("stream", True, 2, 1, "incomplete_stream", None),
    ("malformed", True, 2, 1, "invalid_stream", None),
    ("twice", True, 3, 2, "model_error", 502),
])
def test_meter_records_wire_attempts_and_only_retries_before_output(monkeypatch, fault, enabled, limit, attempts, code, status):
    from ruojing.llm import tracked_chat
    meter = MeteredModel({"base_url": "http://localhost/v1", "model": "test", "api_key": "private-marker"},
                         limit, retry_transient=enabled)
    sent, waits, callbacks, logical = [], [], [], {}

    def respond(request):
        sent.append(request.content)
        if len(sent) == 2 and fault != "twice":
            data = {"choices": [{"delta": {"content": "done"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 20, "completion_tokens": 3}}
            return httpx.Response(200, text="data: " + json.dumps(data) + "\n\n")
        if fault == "timeout":
            raise httpx.ConnectTimeout("private-marker", request=request)
        if fault == "stream":
            return httpx.Response(200, text='data: {"choices":[{"delta":{"reasoning_content":"partial"}}]}\n\n')
        if fault == "malformed":
            return httpx.Response(200, text="data: invalid\n\n")
        body = "insufficient_quota" if fault == "quota" else "private-marker"
        return httpx.Response(status, text=body, headers={"Retry-After": "61" if fault == "long_wait" else "1"})

    async def sleep(delay):
        waits.append(delay)

    async def run():
        monkeypatch.setattr(asyncio, "sleep", sleep)
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
            monkeypatch.setattr(meter.client, "_client", lambda: http)
            if attempts == 2 and fault != "twice":
                result = await tracked_chat(logical, meter, [], on_retry=callbacks.append)
                assert result.content == "done" and result.retries == 1
                assert meter.usage == {"prompt_tokens": 20, "completion_tokens": 3}
            else:
                with pytest.raises(LLMError) as caught:
                    await tracked_chat(logical, meter, [], on_retry=callbacks.append)
                assert caught.value.code == code

    asyncio.run(run())
    assert meter.calls == len(sent) == len(meter.call_records) == attempts
    assert logical["network_attempts"] == attempts and all(c["network_attempts"] == 1 for c in meter.call_records)
    assert set(logical["prompt_fingerprints"]) == {"system", "tools", "model"}
    assert all(c["prompt_fingerprints"] == logical["prompt_fingerprints"] for c in meter.call_records)
    first = meter.call_records[0]
    assert first["request_number"] == 1 and first["error_type"] == "LLMError"
    assert first["error_code"] == code and first.get("http_status") == status
    assert first["prompt_tokens"] is None and first["completion_tokens"] is None
    assert meter.request_limit_hit is (limit == 1)
    assert not meter.usage_complete and meter.costs(1, 1)[1] is None
    assert "private-marker" not in json.dumps(meter.call_records)
    assert len(waits) == len(callbacks) == attempts - 1
    if fault == "timeout":
        assert first["transport_error"] == "ConnectTimeout"
    if fault == "long_wait":
        assert first["retry_after_seconds"] == 61
    if attempts == 2:
        retry = meter.call_records[1]
        assert retry["request_number"] == 2 and retry["retry_of"] == 1 and sent[0] == sent[1]
        if status == 502:
            assert first["retry_after_seconds"] == 1 and waits == [1]


def test_mixed_model_prices_and_failures_cannot_be_counted_as_free(monkeypatch):
    async def chat(self, messages, tools=None, **kwargs):
        if kwargs.get("model") == "failed":
            raise LLMError("service unavailable")
        return ChatResult("done", usage=dict(prompt_tokens=1000, completion_tokens=200))

    monkeypatch.setattr('ruojing.llm.OpenAICompatible.chat', chat)
    model = MeteredModel({"model": "primary"}, 4)

    async def main():
        await model.chat([])
        await model.chat([], model="small")
        buckets, cost = model.costs(2, 8)
        assert buckets["primary"]["estimated_cost"] == .0036
        assert buckets["small"]["estimated_cost"] is None and cost is None
        buckets, cost = model.costs(2, 8, {"small": {"input": 1, "output": 2}})
        assert cost == .005 and buckets["small"]["requests"] == 1
        with pytest.raises(LLMError):
            await model.chat([], model="failed")
        buckets, cost = model.costs(2, 8, {"small": {"input": 1, "output": 2}, "failed": {"input": 1, "output": 2}})
        assert not buckets["failed"]["usage_complete"] and cost is None
    asyncio.run(main())


def test_markdown_separates_run_status_from_browser_verdict():
    """预算暂停的修复任务：结果 False，但同一行要能看出浏览器断言其实已通过。"""
    from ruojing.benchmark import markdown
    record = dict(case="fix-restart", kind="fix", mode="live", success=False, run_status="interrupted",
                  pause_reason="run_token_budget", after=dict(passed=True, checks={"a": True, "b": True}),
                  usage=dict(prompt_tokens=100, completion_tokens=10), usage_complete=True, model_requests=2)
    report = dict(suite=dict(id="web-grid-v1", sha256="x"), mode="live", status="completed",
                  summary=dict(attempts=1, success_rate=0.0), records=[record, dict(case="new", kind="create", mode="live")])
    rows = [line for line in markdown(report).splitlines() if line.startswith("| fix-restart") or line.startswith("| new")]
    assert "| False | interrupted（run_token_budget） | 通过 2/2 |" in rows[0]
    assert "| False | — | — |" in rows[1]


def test_markdown_reports_scene_errors_assertion_failures_and_missing_input_separately():
    from ruojing.benchmark import markdown
    after = dict(metrics_version=2, passed=False, checks={"desktop/core/lose": False, "desktop/core/runtime": True},
                 scenarios=[dict(ok=False, runtime_ok=True, runtime_errors=0,
                                 failed_assertions=["lose"], unverified_assertions=[])])
    record = dict(case="add-shield-hazard", kind="feature", mode="live", arm="baseline", after=after,
                  task_input=dict(required_knowledge=["护盾规范"], missing_knowledge=["护盾规范"], complete=False))
    report = dict(suite=dict(id="web-grid-v1", sha256="x"), mode="live",
                  summary=dict(attempts=1, success_rate=0.0), records=[record])
    text = markdown(report)
    assert "| 场景通过 | 运行错误 | 行为断言失败 | 未验证断言 |" in text
    assert "| add-shield-hazard | baseline | 0/1 | 0 | 1 | 0 |" in text
    assert "add-shield-hazard / baseline：护盾规范" in text
    after["scenarios"][0]["runtime_errors"] = None
    assert "| 0/1 | 未知 | 1 | 0 |" in markdown(report)
