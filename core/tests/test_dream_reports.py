import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest

from conftest import creator_client, reply
from ruojing.always_on import AlwaysOn, ScheduleInput
from ruojing.cli import execute, parser
from ruojing.runtime.team import Team
from ruojing.submissions import RunInput
from ruojing.workspaces import WorkspaceUpdate


def seed(svc, pid, notes, stamp='2026-10-01T00:00:00.000+00:00'):
    """Collect attributable team notes as auto memories, then pin deterministic creation times."""
    for index, (kind, text) in enumerate(notes):
        svc.storage.memory.collect(dict(id=f'run_{index}', project_id=pid, status='completed', steering=[], tasks=[],
                                        notes=[dict(kind=kind, text=text, task_id='t1')]))
    path = svc.storage.memory.path(pid)
    items = json.loads(path.read_text('utf-8'))
    base = datetime.fromisoformat(stamp)
    for index, item in enumerate(items):
        item['created_at'] = item['updated_at'] = (base + timedelta(minutes=index)).isoformat()
    path.write_text(json.dumps(items, ensure_ascii=False), 'utf-8')
    return items


def test_dream_merges_duplicates_keeps_user_intent_and_undoes(services):
    svc = services(lambda *_: reply('完成'))
    pid = svc.storage.create_project('dream', 'web', '2d')['id']
    old, new, issue, other = seed(svc, pid, [('decision', '主角使用蓝色像素风格，描边两像素'),
                                             ('decision', '主角使用蓝色像素风格，描边两像素。'),
                                             ('issue', '主角使用蓝色像素风格，描边两像素'),
                                             ('decision', '敌人移动速度随关卡递增')])
    manual = svc.storage.memory.add(pid, '敌人移动速度随关卡递增。')
    frozen = svc.storage.memory.retrieve(pid, '主角 敌人')
    batch = svc.storage.memory.dream(pid)
    merged = {c['memory_id']: c['merged_into'] for c in batch['changes']}
    # Newest duplicate survives; user-written memory wins over an auto one; kinds never mix.
    assert merged == {old['id']: new['id'], other['id']: manual['id']}
    items = {i['id']: i for i in svc.storage.memory.list(pid)}
    assert items[old['id']]['state'] == 'merged' and items[old['id']]['revision'] == 2
    assert items[issue['id']]['state'] == 'active' and items[manual['id']]['revision'] == 1
    assert {i['id'] for i in svc.storage.memory.retrieve(pid, '主角 敌人')} == {new['id'], issue['id'], manual['id']}
    assert {i['id'] for i in frozen} >= {old['id'], other['id']}  # Earlier snapshots are untouched.
    assert svc.storage.memory.dream(pid)['changes'] == []  # Idempotent.

    # The user re-activates one merged memory after the dream; undo must not overwrite that choice.
    svc.storage.memory.update(pid, other['id'], state='active', enabled=True)
    assert 'merged_into' not in svc.storage.memory.list(pid)[3]
    undone = svc.storage.memory.undo_dream(pid, batch['id'])
    assert undone['restored'] == [old['id']] and undone['skipped'] == [other['id']]
    restored = next(i for i in svc.storage.memory.list(pid) if i['id'] == old['id'])
    assert restored['state'] == 'active' and restored['revision'] == 3 and 'merged_into' not in restored
    assert restored['history'][-1]['state'] == 'merged' and restored['action'] == 'dream_undo'
    with pytest.raises(ValueError, match='已经回滚'):
        svc.storage.memory.undo_dream(pid, batch['id'])
    # Edited memories carry explicit intent and are never merged away by later dreams.
    svc.storage.memory.update(pid, old['id'], text='主角使用蓝色像素风格，描边两像素', expected_revision=3)
    assert all(c['memory_id'] != old['id'] for c in svc.storage.memory.dream(pid)['changes'])


def test_idle_dream_waits_for_quiet_memory_and_respects_workspace_toggle(services):
    svc = services(lambda *_: reply('完成'))
    a = svc.storage.create_project('A', 'web', '2d')['id']
    b = svc.storage.create_project('B', 'web', '2d')['id']
    stamp = datetime.now(timezone.utc)
    duplicates = [('decision', '关卡时长控制在三分钟'), ('decision', '关卡时长控制在三分钟。')]
    seed(svc, a, duplicates, stamp.isoformat())
    seed(svc, b, duplicates, stamp.isoformat())
    svc.workspaces.update(b, WorkspaceUpdate(expected_version=1, auto_dream=False))
    assert svc.workspaces.get(b)['auto_dream'] is False and 'auto_dream' not in svc.workspaces.get(b)['policy']
    scheduler = AlwaysOn(svc, Team(svc).gateway)
    scheduler.tick(stamp + timedelta(minutes=2))
    assert svc.storage.memory.dream_log(a)['batches'] == []  # Memory changed too recently.
    scheduler.tick(stamp + timedelta(minutes=2, seconds=30))  # Throttled between checks.
    scheduler.tick(stamp + timedelta(minutes=15))
    assert len(svc.storage.memory.dream_log(a)['batches']) == 1
    assert svc.storage.memory.dream_log(a)['batches'][0]['trigger'] == 'idle'
    assert svc.storage.memory.dream_log(b)['batches'] == []
    scheduler.tick(stamp + timedelta(minutes=30))
    assert len(svc.storage.memory.dream_log(a)['batches']) == 1  # Nothing changed since the last scan.


@pytest.mark.parametrize('outcome', ['completed', 'failed'])
def test_scheduled_runs_land_markdown_reports(services, outcome):
    def model(*_):
        if outcome == 'failed':
            raise RuntimeError('fixture failure')
        return reply('完成')
    svc = services(model)
    pid = svc.storage.create_project('reported', 'web', '2d')['id']

    async def scenario():
        team = Team(svc)
        scheduler = AlwaysOn(svc, team.gateway)
        stamp = datetime.now(timezone.utc)
        scheduler.create(pid, ScheduleInput(name='夜间验收', start_at=stamp, interval_seconds=3600, max_runs=2,
                                            task=RunInput(prompt='检查配色\n并记录问题', mode='expert', role='designer')))
        scheduler.tick(stamp)
        await asyncio.gather(*list(team.active.values()))
        scheduler.tick(stamp + timedelta(seconds=5))
        return scheduler

    scheduler = asyncio.run(scenario())
    job = scheduler.list(pid)[0]
    [entry] = scheduler.reports.list(pid)
    assert job['history'][0]['report'] == entry['name'] == job['last_report']
    assert entry['status'] == outcome and entry['occurrence'] == 1
    report = scheduler.reports.read(pid, entry['name'])['content']
    assert report.startswith('# 常驻任务汇报：夜间验收') and '> 检查配色\n> 并记录问题' in report
    assert ('已完成' if outcome == 'completed' else '失败') in report and '## 模型用量' in report
    assert ('下次执行' if outcome == 'completed' else '已暂停后续派发') in report
    for name in ('../memory.json', entry['name'].replace('.md', '.json'), 'index.json'):
        with pytest.raises(KeyError):
            scheduler.reports.read(pid, name)


def test_dream_and_report_api_cli(services, monkeypatch):
    svc = services(lambda *_: reply('完成'))
    from ruojing.services import Services
    monkeypatch.setattr(Services, 'create', lambda: svc)
    with creator_client(monkeypatch) as client:
        project = client.post('/api/projects', json=dict(name='API', engine='web', dimension='2d')).json()
        root = '/api/projects/' + project['id']
        seed(svc, project['id'], [('decision', '使用像素字体显示分数'), ('decision', '使用像素字体显示分数。')])
        assert client.get(root + '/memories/dreams').json() == dict(auto_dream=True, last_scan_at=None, batches=[])
        batch = client.post(root + '/memories/dream').json()
        assert len(batch['changes']) == 1
        states = {i['state'] for i in client.get(root + '/memories').json()['items']}
        assert states == {'active', 'merged'}
        assert client.post(root + '/memories/dreams/' + batch['id'] + '/undo').json()['restored']
        assert client.post(root + '/memories/dreams/' + batch['id'] + '/undo').status_code == 409
        assert client.post(root + '/memories/dreams/dream_000000000000/undo').status_code == 404
        assert client.get(root + '/memories/dreams').json()['batches'][0]['undone_at']
        assert client.patch(root + '/memories/x', json=dict(state='merged')).status_code == 422
        workspace = client.get(root + '/workspace').json()
        assert client.put(root + '/workspace', json=dict(expected_version=workspace['version'], auto_dream=False)).status_code == 200
        assert client.get(root + '/workspace').json()['auto_dream'] is False
        reports = client.get(root + '/reports').json()
        assert reports['items'] == [] and reports['directory'].endswith('reports')
        assert client.get(root + '/reports/20261015-000000-sched_abc-1.md').status_code == 404
        assert client.get(root + '/reports', headers={'Authorization': ''}).status_code == 401

    class Recorder:
        def __init__(self):
            self.calls = []

        def request(self, method, path, body=None):
            self.calls.append((method, path))
            return {}
    recorder = Recorder()
    for argv in (['dream', 'p/1'], ['dreams', 'p'], ['dream-undo', 'p', 'dream_1'], ['reports', 'p'], ['report', 'p', 'a.md']):
        execute(parser().parse_args(argv), recorder)
    assert recorder.calls == [('POST', '/api/projects/p%2F1/memories/dream'), ('GET', '/api/projects/p/memories/dreams'),
                              ('POST', '/api/projects/p/memories/dreams/dream_1/undo'), ('GET', '/api/projects/p/reports'),
                              ('GET', '/api/projects/p/reports/a.md')]
