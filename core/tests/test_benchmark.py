import asyncio
from types import SimpleNamespace

import pytest

from ruojing.benchmark import MeteredModel, estimate_cost, evaluate, regression, run_case, seed_game, suite, summarize
from ruojing.llm import ChatResult, LLMError


def test_suite_fixed_tasks_and_seed_fault(tmp_path):
    spec = suite()
    assert {case['kind'] for case in spec['cases']} == {'create', 'feature', 'fix'}
    assert len(spec['sha256']) == 64 and suite()['sha256'] == spec['sha256']
    seed_game(tmp_path / 'good', 'base')
    seed_game(tmp_path / 'bad', 'broken-restart')
    good = (tmp_path / 'good/src/main.js').read_text('utf-8')
    bad = (tmp_path / 'bad/src/main.js').read_text('utf-8')
    assert good != bad
    assert 'moves = 0; render();' in good and 'moves = 0; render();' not in bad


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
