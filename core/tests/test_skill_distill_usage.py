import asyncio
import json

from conftest import creator_client, reply
from ruojing.cli import execute, parser
from ruojing.runtime.team import Team
from ruojing.submissions import RunInput
from ruojing.usage import UsageLedger

DRAFT = dict(skill=dict(name='配色回归验收', description='修改关卡或界面后复核配色', activation='always',
                        instructions='1. 读取 palette.json\n2. 确认主题仍为蓝色', roles=['designer', 'not_a_role']),
             reason='本轮验证了配色检查方法')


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
                                                 elapsed_ms=910, costs=dict(currencies={}, unpriced_calls=2,
                                                                           reasons={"price_missing": 2}))
    assert summary['totals']['calls'] == row['calls'] + 2
    assert summary['extra'][0]['status'] == 'failed' and summary['run_count'] == 1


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
