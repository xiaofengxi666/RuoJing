import asyncio
import json

import pytest

from ruojing.llm import LLMError
from scripts import benchmark_property_edits
from scripts.benchmark_property_edits import ARMS, CASES, execute, oracle, paired, render, scripted_call, scripted_plan, summarize


def sample(name):
    return next(item for item in CASES if item['id'] == name)


def expected_files(case):
    return {path: render(text, {**case['values'], **case['edits']}).encode() for path, text in case['files'].items()}


def test_oracle_accepts_only_the_target_values_and_untouched_bytes():
    case = sample('same-name')
    files = expected_files(case)
    assert oracle(files, case) == (False, True)
    # 数值的另一种写法仍算命中；缩进、同名属性、多余文件都算越界
    assert oracle({'main.rj': files['main.rj'].replace(b'= 7\n', b'= 7.0\n')}, case) == (False, True)
    assert oracle({'main.rj': files['main.rj'].replace(b'  prop speed: float = 7', b'   prop speed: float = 7')}, case) == (True, False)
    assert oracle({'main.rj': files['main.rj'].replace(b'= 6\n', b'= 7\n')}, case) == (True, False)
    assert oracle({**files, 'notes.rj': b''}, case) == (True, False)
    untouched = {path: render(text, case['values']).encode() for path, text in case['files'].items()}
    assert oracle(untouched, case) == (False, False)
    batch = sample('arena-batch')
    done = expected_files(batch)
    assert oracle(done, batch) == (False, True)
    # 批量只改对一部分不算成功；非目标数值被动过算越界
    partial = {'main.rj': render(batch['files']['main.rj'], {**batch['values'], 'Player.speed': 5.5}).encode()}
    assert oracle(partial, batch) == (False, False)
    assert oracle({'main.rj': done['main.rj'].replace(b'prop wobble: float = 0.2', b'prop wobble: float = 0.3')}, batch) == (True, False)


def test_large_fixture_is_realistic_and_crlf_case_keeps_its_line_endings():
    arena = render(sample('arena-tail')['files']['main.rj'], sample('arena-tail')['values'])
    lines = arena.splitlines()
    assert len(lines) >= 200 and lines.index('  prop damage: int = 3', 200) > 200
    assert arena.count('  prop speed: float = 2.2\n') == 2 and arena.count('  prop speed: float = 1.4\n') == 1
    assert b'\r\n' in render(sample('split-crlf')['files']['actors.rj'], sample('split-crlf')['values']).encode()


def row(arm, outcome, tokens, *, requests=2, error=None, finished=True, prompt=None, case='speed', repeat=0):
    return dict(case=case, repeat=repeat, arm=arm, outcome=outcome, success=outcome == 'success', error=error, finished=finished,
                protected_source_changed=outcome == 'wrong_write', repair_rounds=0, requests=requests, estimated_tokens=tokens,
                reported_prompt_tokens=prompt, reported_completion_tokens=None if prompt is None else 10,
                reported_usage_complete=error is None, max_request_prompt_tokens=prompt, elapsed_seconds=1)


def test_cost_counts_every_attempt_and_model_faults_are_listed_apart():
    rows = [row('semantic', 'success', 1000, prompt=900), row('semantic', 'model_fault', 400, error='empty_response', finished=False, prompt=300),
            row('semantic', 'wrong_write', 600, prompt=500), row('semantic', 'no_write', 200, prompt=100)]
    result = summarize(rows)
    assert result['successes'] == 1 and result['tasks'] == 4 and result['end_to_end_success_rate'] == 0.25
    assert result['model_faults'] == 1 and result['model_fault_codes'] == {'empty_response': 1}
    assert result['success_rate_excluding_model_faults'] == 0.333
    # 失败和故障花掉的也摊到成功上；只看成功任务的均值另列
    assert result['estimated_tokens_per_success'] == 2200 and result['successful_runs_mean_estimated_tokens'] == 1000
    assert result['reported_tokens_per_success'] == 1840 and result['reported_usage_incomplete_runs'] == 1
    assert result['wrong_writes'] == result['wrong_writes_reported_done'] == result['protected_source_changes'] == 1
    assert result['max_request_prompt_tokens'] == 900 and result['near_context_limit_runs'] is None
    assert summarize(rows, 930)['near_context_limit_runs'] == 1
    empty = summarize([row('text', 'model_fault', 300, error='empty_response', finished=False)])
    assert empty['estimated_tokens_per_success'] is None and empty['success_rate_excluding_model_faults'] is None
    assert empty['reported_tokens_per_success'] is None
    pairs = paired([row('semantic', 'success', 900), row('text', 'success', 1500),
                    row('semantic', 'success', 900, case='b'), row('text', 'wrong_write', 100, case='b')])
    assert pairs == dict(pairs=2, both=1, semantic_only=1, text_only=0, neither=0,
                         both_succeeded_mean_estimated_delta=-600, both_succeeded_semantic_cheaper=1)


@pytest.mark.parametrize(('feedback', 'state_old', 'semantic_requests'), [('none', False, 3), ('oracle', True, 1)])
def test_scripted_pairs_pass_with_separate_tools_and_no_hidden_feedback(tmp_path, feedback, state_old, semantic_requests):
    report = asyncio.run(execute(tmp_path / 'run', feedback=feedback, state_old=state_old, seed=7))
    assert report['mode'] == 'scripted' and report['completed_pairs'] == len(CASES) and not report['stopped_by_budget']
    assert all(item['success'] and not item['protected_source_changed'] and item['write_attempts'] == 1 for item in report['records'])
    assert abs(report['first_arm_counts']['semantic'] - report['first_arm_counts']['text']) <= 1
    assert not set(ARMS['semantic']['tools']) & set(ARMS['text']['tools'])
    assert {item['requests'] for item in report['records'] if item['arm'] == 'semantic'} == {semantic_requests}
    for arm, other in (('semantic', 'edit_file'), ('text', 'dsl_edit_property')):
        log = json.loads((tmp_path / 'run' / f'same-name-r0-{arm}.json').read_text('utf-8'))
        assert [item['function']['name'] for item in log['tools']] == ARMS[arm]['tools']
        assert other not in log['messages'][0]['content'] and ('从 6 改成 7' in log['messages'][1]['content']) == state_old
        assert any('独立检查' in item['content'] for item in log['messages']) == (feedback == 'oracle')


def test_budget_stops_before_starting_another_pair(tmp_path):
    report = asyncio.run(execute(tmp_path / 'run', repeats=2, budget=1, only={'speed', 'same-name'}))
    assert report['planned_pairs'] == 4 and report['completed_pairs'] == 1 and report['stopped_by_budget']
    assert len(report['records']) == 2 and {item['arm'] for item in report['records']} == {'semantic', 'text'}


def test_unsent_requests_are_resent_but_other_faults_end_the_run(tmp_path, monkeypatch):
    failures = {'semantic': ['无法连接 LLM 服务：ConnectTimeout', '无法连接 LLM 服务：ConnectError'], 'text': ['无法连接 LLM 服务：ReadTimeout']}

    class Meter:
        def __init__(self, config, limit):
            self.usage, self.call_records, self.client = dict(prompt_tokens=0, completion_tokens=0), [], self
            self.pending = None

        async def aclose(self):
            pass

        async def chat(self, messages, specs):
            arm = 'semantic' if specs[0]['function']['name'] == 'dsl_outline' else 'text'
            self.pending = failures[arm] if self.pending is None else self.pending
            if self.pending:
                self.call_records.append(dict(prompt_tokens=None, completion_tokens=None))
                raise LLMError(self.pending.pop(0))
            self.call_records.append(dict(prompt_tokens=100, completion_tokens=10))
            self.usage['prompt_tokens'] += 100
            self.usage['completion_tokens'] += 10
            return scripted_call(scripted_plan(arm, CASES[0], False), messages)

    async def no_wait(_):
        pass

    monkeypatch.setattr(benchmark_property_edits, 'MeteredModel', Meter)
    monkeypatch.setattr(benchmark_property_edits.asyncio, 'sleep', no_wait)
    report = asyncio.run(execute(tmp_path / 'run', dict(model='fake'), only={'speed'}))
    semantic, text = (next(item for item in report['records'] if item['arm'] == arm) for arm in ('semantic', 'text'))
    # 连接没建立的两次不算请求、不影响用量完整性；读超时可能已被处理，按故障结束
    assert semantic['success'] and semantic['connect_retries'] == 2 and semantic['requests'] == 3
    assert semantic['reported_usage_complete'] and semantic['reported_prompt_tokens'] == 300
    assert text['outcome'] == 'model_fault' and text['connect_retries'] == 0 and not text['reported_usage_complete']
    assert report['summary']['all']['semantic']['connect_retries'] == 2
