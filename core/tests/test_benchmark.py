import asyncio
from types import SimpleNamespace

import pytest

from ruojing.benchmark import MeteredModel, estimate_cost, evaluate, regression, run_case, seed_game, seed_knowledge, suite, summarize
from ruojing.llm import ChatResult, LLMError
from ruojing.services import Services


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


def test_knowledge_seeding_and_comparison_summary(tmp_path):
    spec = suite()
    svc = Services.create(tmp_path / 'home')
    try:
        pid = svc.storage.create_project('knowledge-test', 'web', '2d')['id']
        assert seed_knowledge(svc, pid, spec, False) == []
        seeded = seed_knowledge(svc, pid, spec, True)
        assert len(seeded) == len(spec['knowledge'])
        case = next(c for c in spec['cases'] if c['id'] == 'add-shield-hazard')
        snap = svc.library.snapshot(svc.storage.get_project(pid), case['prompt'], svc.settings)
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
        with pytest.raises(LLMError, match='上限'):
            await model.chat([])
        assert model.calls == 2 and model.responses == 1
    asyncio.run(exercise())


def test_browser_crash_cannot_reduce_oracle_denominator(tmp_path, monkeypatch):
    async def crash(*args):
        return dict(initial={}, steps=[], checks=[], errors=['browser crash'], ok=False)
    monkeypatch.setattr('ruojing.benchmark.run_scenario', crash)
    result = asyncio.run(evaluate('browser', tmp_path, tmp_path / 'results', ['core']))
    assert not result['passed']
    assert len(result['checks']) >= 30
    assert not any(result['checks'].values())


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
    assert json.loads((tmp_path / "home/settings.json").read_text("utf-8"))["llm"]["api_key"] == ""


def test_meter_records_each_failed_or_cached_call_without_credentials(monkeypatch):
    import json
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
