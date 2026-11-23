import asyncio
import json

from conftest import call, creator_client, reply, tool_results
from ruojing.cli import execute, parser
from ruojing.runtime.team import Team
from ruojing.submissions import RunInput
from ruojing.usage import UsageLedger

DRAFT = dict(skill=dict(name='配色回归验收', description='修改关卡或界面后复核配色', activation='always',
                        instructions='1. 读取 palette.json\n2. 确认主题仍为蓝色', roles=['designer', 'not_a_role']),
             reason='本轮验证了配色检查方法')


def test_cache_coverage_and_wire_attempts_preserve_missing_fields():
    from ruojing.usage import add, bucket, cache_rate, network_attempts_text
    b = bucket()
    add(b, dict(status="completed", prompt_tokens=57608, completion_tokens=176, cached_tokens=35200,
                network_attempts=2))
    add(b, dict(status="completed", prompt_tokens=13851, completion_tokens=None))
    assert cache_rate(b) == "61.1%" and b["cache_covered_prompt_tokens"] == 57608 and b["prompt_tokens"] == 71459
    assert b["unknown_calls"] == 1 and network_attempts_text(b) == "2（另有 1 次调用未知）"
    for value, expected in [(0, "0%"), (None, "—"), (101, "—")]:
        b = bucket()
        add(b, dict(status="completed", prompt_tokens=100, completion_tokens=1, cached_tokens=value))
        assert cache_rate(b) == expected and network_attempts_text(b) == "—"


def scripted(answer):
    def script(messages, tools):
        if '沉淀「专属技能」' in messages[0]['content']:
            return reply(answer() if callable(answer) else answer)
        return reply('完成')
    return script


def finish_run(svc, pid, prompt='检查配色'):
    async def scenario():
        team = Team(svc)
        run = team.gateway.submit(pid, RunInput(prompt=prompt, mode='expert', role='designer'), channel='cli', request_id=prompt)
        await asyncio.gather(*list(team.active.values()))
        return svc.storage.find_run(run['id'])
    return asyncio.run(scenario())


def test_distill_uses_run_time_edits_and_early_events_from_this_project(services):
    from ruojing.runtime.tools import ToolContext
    from ruojing.skill_distill import distill
    from ruojing.task_changes import record_change

    def act(messages, tools):
        if '沉淀「专属技能」' in messages[0]['content']:
            return reply('{"skill": null, "reason": "仅用于核对提炼材料"}')
        if not tool_results(messages):
            return reply('', call('write_file', path='palette.js',
                                  content='const palette = "HISTORICAL_BLUE";\nconst api_key = "PRIVATE_VALUE";'))
        return reply('已交付')

    svc = services(act)
    pid = svc.storage.create_project('本轮证据', 'web', '2d')['id']
    run = finish_run(svc, pid)
    [task] = run['tasks']
    assert run['status'] == 'completed'
    assert 'HISTORICAL_BLUE' in svc.storage.read_game_file(pid, 'palette.js')
    svc.storage.write_game_file(pid, 'palette.js', 'const palette = "LATER_RED";')
    ctx = ToolContext(svc, pid, run_id=run['id'], task_id=task['id'], role='designer', active_tool='write_file')
    record_change(ctx, pid, '.env', None, b'SECRET_FILE_CONTENT')

    def event(kind, data, **extra):
        return dict(seq=run['events'][-1]['seq'] + 1, type=kind, project_id=pid, run_id=run['id'],
                    task_id=task['id'], data=data) | extra

    run['events'].append(event('tool.completed', dict(tool='engine_validate', ok=False, error_code='BAD_PALETTE')))
    run['events'].append(event('tool.completed', dict(tool='engine_validate', ok=True, output='PASSED_ON_BLUE')))
    run['events'].append(event('tool.completed', dict(tool='read_file', ok=True, output='PRIVATE_TOOL_OUTPUT')))
    run['events'].append(event('tool.completed', dict(tool='engine_validate', ok=True, output='FOREIGN_OUTPUT'),
                               project_id='another-project'))
    for _ in range(501):
        run['events'].append(event('log', {}))
    run['notes'] = [dict(kind='note', text='长' * 20000)]
    svc.storage.save_run(run)
    assert len(svc.storage.find_run(run['id'])['events']) == 500
    result = asyncio.run(distill(svc, UsageLedger(svc.storage), pid, run['id']))
    record = svc.model.requests[-1]['messages'][0]['content'].split('# 运行记录\n', 1)[1]
    assert result['draft'] is None and len(record) <= 12000
    assert all(value in record for value in ('palette.js', 'HISTORICAL_BLUE', 'write_file', 'BAD_PALETTE', 'PASSED_ON_BLUE'))
    assert all(value not in record for value in ('LATER_RED', 'PRIVATE_VALUE', 'SECRET_FILE_CONTENT',
                                                  'PRIVATE_TOOL_OUTPUT', 'FOREIGN_OUTPUT'))


def test_usage_summary_splits_runs_tasks_models_and_ledger(services):
    svc = services(lambda *_: reply('完成'))
    pid = svc.storage.create_project('usage', 'web', '2d')['id']
    run = finish_run(svc, pid)
    ledger = UsageLedger(svc.storage)
    ledger.record(pid, 'skill_distill', dict(model='qwen-max', status='completed', prompt_tokens=100,
                                             completion_tokens=40, elapsed_ms=900), run_id=run['id'])
    ledger.record(pid, 'skill_distill', dict(model='qwen-max', status='failed', prompt_tokens=None,
                                             completion_tokens=None, elapsed_ms=10), run_id=run['id'])
    summary = ledger.summary(pid)
    [row] = summary['runs']
    assert row['run_id'] == run['id'] and row['channel'] == 'cli' and row['status'] == 'completed'
    calls = [c for calls in run['session_model_calls'].values() for c in calls]
    assert row['calls'] == len(calls) and row['prompt_tokens'] == sum(c['prompt_tokens'] for c in calls)
    assert {t['label'] for t in row['tasks']} <= {t['title'] for t in run['tasks']} | {'制作人规划', '交付总结'}
    assert summary['models']['qwen-max'] == dict(calls=2, failed=1, prompt_tokens=100, completion_tokens=40,
                                                 cached_tokens=0, cache_creation_tokens=0, unknown_calls=1,
                                                 network_attempts=0, unknown_attempt_calls=2, cache_reported_calls=0, cache_covered_prompt_tokens=0,
                                                 elapsed_ms=910, costs=dict(currencies={}, unpriced_calls=2,
                                                                           reasons={"price_missing": 2}))
    assert summary['totals']['calls'] == row['calls'] + 2
    assert summary['extra'][0]['status'] == 'failed' and summary['run_count'] == 1


def test_usage_keeps_legacy_history_and_concurrent_calls_beyond_500(services):
    from concurrent.futures import ThreadPoolExecutor

    svc = services(lambda *_: reply('unused'))
    pid = svc.storage.create_project('ledger', 'web', '2d')['id']
    ledger = UsageLedger(svc.storage)
    call = dict(model='meter', status='completed', prompt_tokens=10, completion_tokens=2)
    old = [dict(call, purpose='legacy', sequence=i) for i in range(500)]
    ledger.path(pid).write_text(json.dumps(old), encoding='utf-8')

    def append(i):
        UsageLedger(svc.storage).record(pid, 'skill_evaluation', call, sequence=i)

    with ThreadPoolExecutor(max_workers=4) as workers:
        list(workers.map(append, range(500, 510)))
    reopened = UsageLedger(svc.storage)
    rows = reopened.list(pid)
    assert rows[:500] == old
    assert sorted(r['sequence'] for r in rows[500:]) == list(range(500, 510))
    summary = reopened.summary(pid, limit=2)
    assert summary['extra'] == rows[-2:][::-1]
    assert summary['totals']['calls'] == summary['models']['meter']['calls'] == 510
    assert summary['totals']['prompt_tokens'] == 5100


def test_distill_draft_save_provenance_and_failures(services, monkeypatch):
    answers = iter([json.dumps(DRAFT, ensure_ascii=False), json.dumps(dict(skill=None, reason='只是一次性修改')), '无法解析'])
    svc = services(scripted(lambda: next(answers)))
    from ruojing.services import Services
    monkeypatch.setattr(Services, 'create', lambda: svc)
    with creator_client(monkeypatch) as client:
        project = client.post('/api/projects', json=dict(name='技能', engine='web', dimension='2d')).json()
        other = client.post('/api/projects', json=dict(name='其他', engine='web', dimension='2d')).json()
        root = '/api/projects/' + project['id']
        run = finish_run(svc, project['id'])
        foreign = finish_run(svc, other['id'], '其他项目')
        result = client.post(root + '/workspace/skills/distill', json=dict(run_id=run['id'])).json()
        draft = result['draft']
        assert draft['name'] == '配色回归验收' and draft['roles'] == ['designer'] and draft['activation'] == 'always'
        assert result['source_run_id'] == run['id'] and result['usage']['prompt_tokens'] == 10
        assert '检查配色' in svc.model.requests[-1]['messages'][0]['content']  # Uses this project's run record.
        assert not svc.workspaces.get(project['id'])['skills']  # Draft only; nothing saved yet.
        skill = client.post(root + '/workspace/skills', json=dict(draft, source_run_id=run['id'])).json()
        assert skill['source_run_id'] == run['id']
        edited = client.put(root + '/workspace/skills/' + skill['id'],
                            json=dict(draft, instructions='改为按需复核', expected_version=1)).json()
        assert edited['source_run_id'] == run['id'] and edited['version'] == 2
        assert client.post(root + '/workspace/skills', json=dict(draft, source_run_id=foreign['id'])).status_code == 422
        assert client.post(root + '/workspace/skills/distill', json=dict(run_id=foreign['id'])).status_code == 404
        assert client.post(root + '/workspace/skills/distill', json=dict(run_id='run_missing')).status_code == 404
        empty = client.post(root + '/workspace/skills/distill', json=dict(run_id=run['id'])).json()
        assert empty['draft'] is None and empty['reason'] == '只是一次性修改'
        assert client.post(root + '/workspace/skills/distill', json=dict(run_id=run['id'])).status_code == 422
        usage = client.get(root + '/usage').json()
        assert [e['purpose'] for e in usage['extra']] == ['skill_distill'] * 3
        assert client.get('/api/projects/' + other['id'] + '/usage').json()['extra'] == []

    class Recorder:
        def __init__(self):
            self.calls = []

        def request(self, method, path, body=None):
            self.calls.append((method, path, body))
            return {}
    recorder = Recorder()
    for argv in (['usage', 'p'], ['distill', 'p', 'run_1']):
        execute(parser().parse_args(argv), recorder)
    assert recorder.calls == [('GET', '/api/projects/p/usage', None),
                              ('POST', '/api/projects/p/workspace/skills/distill', {'run_id': 'run_1'})]


def test_distill_requires_completed_run(services):
    from ruojing.skill_distill import distill
    svc = services(lambda *_: reply('完成'))
    pid = svc.storage.create_project('pending', 'web', '2d')['id']
    run = finish_run(svc, pid)
    run['status'] = 'failed'
    svc.storage.save_run(run)
    try:
        asyncio.run(distill(svc, UsageLedger(svc.storage), pid, run['id']))
    except ValueError as error:
        assert '已完成' in str(error)
    else:
        raise AssertionError('failed runs must not be distilled')
    assert UsageLedger(svc.storage).list(pid) == []  # Rejected before any model call.
