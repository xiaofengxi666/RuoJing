import asyncio
import json
import re
from types import SimpleNamespace

import pytest

from conftest import FakeModel
from ruojing.llm import ChatResult, OpenAICompatible, ToolCall
from scripts import benchmark_property_edit_production as production
from scripts.benchmark_property_edit_production import ARMS, CASES, execute, oracle, render


def options():
    return SimpleNamespace(temperature=0.4, max_steps=8, max_requests=12, max_run_tokens=100000, max_output_tokens=2000, timeout=120)


def scripted(messages, tools):
    """有语义工具就一次写入，没有就读文件后文本替换；只用来验证对照流程和判定，不代表模型能力。"""
    names = {item['function']['name'] for item in tools}
    task = next(item['content'] for item in messages if item['role'] == 'user')
    case = next(item for item in CASES if item['request'] in task)
    done = [item for item in messages if item['role'] == 'tool']
    if 'dsl_edit_property' in names and not done:
        edits = [dict(target=target, expected=case['values'][target], value=value) for target, value in case['edits'].items()]
        return ChatResult(tool_calls=[ToolCall('call_0', 'dsl_edit_property', json.dumps(dict(edits=edits, apply=True)))])
    if 'dsl_edit_property' not in names and not done:
        return ChatResult(tool_calls=[ToolCall('call_0', 'read_file', json.dumps(dict(path='main.rj', limit=400)))])
    if 'dsl_edit_property' not in names and len(done) == 1:
        lines = render(case['files']['main.rj'], case['values']).split('\n')
        edits = []
        for target, value in case['edits'].items():
            owner, _, prop = target.rpartition('.')
            start = next(i for i, line in enumerate(lines) if line.startswith(f'entity {owner} ')) if owner else 0
            index = next(i for i in range(start, len(lines)) if re.match(rf'\s*(prop|state) {prop}\s*:', lines[i]))
            head, _, _ = lines[index].partition('= ')
            edits.append(dict(old=lines[index], new=f'{head}= {value}'))
        return ChatResult(tool_calls=[ToolCall('call_1', 'edit_file', json.dumps(dict(path='main.rj', edits=edits), ensure_ascii=False))])
    if len(done) == (1 if 'dsl_edit_property' in names else 2):
        return ChatResult(tool_calls=[ToolCall('call_validate', 'engine_validate', '{}')])
    return ChatResult(content='已完成数值调整，未做浏览器验收。')


def test_oracle_accepts_only_the_requested_values():
    case = next(item for item in CASES if item['id'] == 'easier-run')
    done = {'main.rj': render(case['files']['main.rj'], {**case['values'], **case['edits']}).encode()}
    assert oracle(done, case) == (False, True)
    partial = {'main.rj': render(case['files']['main.rj'], {**case['values'], 'goal': 5}).encode()}
    assert oracle(partial, case) == (False, False)
    extra = {'main.rj': done['main.rj'].replace(b'state combo: int = 0', b'state combo: int = 1')}
    assert oracle(extra, case) == (True, False)


def test_production_pairs_differ_only_in_the_semantic_tool(tmp_path):
    model = FakeModel(scripted)
    report = asyncio.run(execute(tmp_path / 'run', model=model, seed=3, args=options()))
    assert report['completed_pairs'] == len(CASES) and {row['arm'] for row in report['records']} == set(ARMS)
    assert sum(row['model_requests'] for row in report['records']) == len(model.requests)
    behavior = [r for r in report['records'] if r['case'] == 'ruby-pickup-score']
    assert len(behavior) == 2 and all(r['pickup_before'] == {'Ruby': [4], 'Coin': [1]}
                                      and r['pickup_after'] == {'Ruby': [8], 'Coin': [1]} for r in behavior)
    assert all(row['success'] and not row['protected_source_changed'] for row in report['records']), report['records']
    full = [row for row in report['records'] if row['arm'] == 'full']
    off = [row for row in report['records'] if row['arm'] == 'off']
    assert {row['first_write_tool'] for row in full} == {'dsl_edit_property'}
    assert {row['first_write_tool'] for row in off} == {'edit_file'} and not any('dsl_edit_property' in row['tools'] for row in off)
    assert report['summary']['full']['used_semantic_edit'] == report['summary']['full']['applied_semantic_edit'] == len(CASES)
    assert report['summary']['off']['used_semantic_edit'] == 0
    # 两组的 harness 只差 dsl_edit_property 一项工具
    harness = {arm: json.loads((tmp_path / 'run' / f'harness-{arm}.json').read_text('utf-8')) for arm in ARMS}
    tools = {arm: harness[arm]['content']['roles']['dsl_engineer']['tools'] for arm in ARMS}
    assert set(tools['full']) - set(tools['off']) == {'dsl_edit_property'} and set(tools['off']) < set(tools['full'])
    prompts = [request for request in model.requests if request['tools']]
    assert any('dsl_edit_property' in request['tools'] for request in prompts)
    assert any('dsl_edit_property' not in request['tools'] and 'edit_file' in request['tools'] for request in prompts)
    # 两组都带完整的角色说明和 DSL 引擎指南；off 组不再提到不存在的工具，其余提示相同
    system = {arm: [request['messages'][0]['content'] for request in prompts
                    if ('dsl_edit_property' in request['tools']) == (arm == 'full')] for arm in ARMS}
    assert all('# 你的角色：若境 DSL 游戏程序' in text and 'input.axis2' in text for texts in system.values() for text in texts)
    assert all('dsl_edit_property' in text for text in system['full'])
    assert not any('dsl_edit_property' in text for text in system['off'])
    content = {arm: harness[arm]['content'] for arm in ARMS}
    assert {key: value for key, value in content['full'].items() if key not in {'roles', 'guides'}} == \
        {key: value for key, value in content['off'].items() if key not in {'roles', 'guides'}}
    assert {key for key in content['full']['guides'] if content['full']['guides'][key] != content['off']['guides'][key]} == {'dsl/2d', 'dsl/3d'}


@pytest.mark.parametrize("multiplier, expected", [("", 4), (" * 4", 8)])
def test_pickup_scores_observes_gameplay_independently_of_source_diff(tmp_path, multiplier, expected):
    from ruojing.engines.dsl import DslEngine

    item = next(c for c in CASES if c["id"] == "ruby-pickup-score")
    values = {**item["values"], "Ruby.value": 4 if not multiplier else 2}
    source = render(item["files"]["main.rj"], values).replace("other.value * 2", "other.value" + multiplier)
    (tmp_path / "main.rj").write_text(source, encoding="utf-8")
    assert oracle({"main.rj": source.encode()}, item)[0]  # Both change the original collision formula.
    observed = asyncio.run(production.pickup_scores(DslEngine({}), tmp_path, tmp_path / "trace.json"))
    assert observed == {"Ruby": [expected], "Coin": [1]}
    assert (observed == item["pickup_scores"]) == (expected == 8)


def test_write_report_distinguishes_preview_from_committed_edit():
    def event(kind, **data):
        return dict(type=kind, task_id='task', data=data)

    writes = production.observed_writes([
        event('tool.started', tool='dsl_edit_property', call_id='preview'),
        event('tool.completed', tool='dsl_edit_property', call_id='preview', ok=True),
        event('tool.started', tool='edit_file', call_id='write'),
        event('file.changed', path='main.rj'),
        event('tool.completed', tool='edit_file', call_id='write', ok=True),
    ])
    assert [entry['tool'] for entry in writes if entry['applied']] == ['edit_file']
    assert all(entry['ok'] for entry in writes)


@pytest.mark.parametrize('reported_cache', [0, 6])
def test_production_cache_requires_coverage_of_every_request(tmp_path, monkeypatch, reported_cache):
    fake = FakeModel(scripted)

    async def chat(client, messages, tools=None, **kwargs):
        reply = await fake.chat(messages, tools, **kwargs)
        reply.usage = {'prompt_tokens': 15, 'completion_tokens': 2}
        full = any(tool['function']['name'] == 'dsl_edit_property' for tool in tools or [])
        if full or not any(message['role'] == 'tool' for message in messages):
            reply.usage['prompt_tokens_details'] = {'cached_tokens': reported_cache}
        return reply

    monkeypatch.setattr(OpenAICompatible, 'chat', chat)
    config = dict(base_url='http://localhost/v1', model='fixture', api_key='')
    report = asyncio.run(execute(tmp_path / 'run', config, only={'more-lives'}, args=options()))
    rows = {row['arm']: row for row in report['records']}
    assert all(row['success'] and row['usage_complete'] and row['model_requests'] > 1 for row in rows.values())
    assert rows['full']['cached_prompt_tokens'] == reported_cache * rows['full']['model_requests']
    assert rows['off']['cached_prompt_tokens'] is None


@pytest.mark.parametrize(('complete', 'budget', 'reason'), [(False, 10000, 'incomplete_usage'), (True, 50, 'token_budget')])
def test_budget_and_usage_check_before_starting_another_pair(tmp_path, monkeypatch, complete, budget, reason):
    async def measured_arm(folder, case, arm, config, model, harnesses, args):
        success = arm == 'full'
        return dict(case=case['id'], arm=arm, success=success, outcome='success' if success else 'no_write',
                    reported_tokens=25, usage_complete=complete or not success, model_requests=2, elapsed_seconds=1)

    monkeypatch.setattr(production, 'run_arm', measured_arm)
    report = asyncio.run(execute(tmp_path / 'run', model=FakeModel(scripted), budget=budget, args=options()))
    assert report['completed_pairs'] == 1 and report['stop_reason'] == reason
    full = report['summary']['full']
    assert full['reported_tokens_per_success'] == (25 if complete else None)
    assert full['reported_tokens_lower_bound'] == 25
    assert report['summary']['off']['reported_tokens_per_success'] is None
