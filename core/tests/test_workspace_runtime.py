import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest

from conftest import creator_client, reply
from ruojing.always_on import AlwaysOn, ScheduleInput, SchedulePatch
from ruojing.library import KnowledgeInput, LibraryConflict, SkillInput
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext
from ruojing.submissions import RunInput, TaskGateway
from ruojing.tools.builtin import available_mcps
from ruojing.workspaces import WorkspaceUpdate


def test_local_context_isolated_persistent_and_explicit_sharing(services):
    svc = services(lambda *_: reply('完成'))
    a = svc.storage.create_project('A', 'web', '2d')
    b = svc.storage.create_project('B', 'web', '2d')
    svc.settings.update({'memory': {'items': [{'id': 'global', 'text': '共享偏好', 'enabled': True}]}})
    global_skill = svc.library.save('skills', SkillInput(name='共享方法', description='共享', instructions='shared'))
    a_skill = svc.workspaces.save_skill(a['id'], SkillInput(name='A 方法', description='专属', instructions='A secret'))
    b_skill = svc.workspaces.save_skill(b['id'], SkillInput(name='B 方法', description='专属', instructions='B secret'))
    svc.library.save('knowledge', KnowledgeInput(title='公共规范', content='全局', source='fixture', status='published'))
    local = svc.library.save('knowledge', KnowledgeInput(title='A 规范', content='独立', source='fixture', status='published', project_id=a['id']))
    snap = svc.context_snapshot(a, '公共规范')
    assert [s['id'] for s in snap['skill_catalog']] == [a_skill['id']]
    assert snap['memories'] == []
    assert [k['id'] for k in snap['knowledge']] == [local['id']]
    assert not snap['knowledge_catalog'] and not snap['knowledge_index']
    assert b_skill['id'] not in json.dumps(snap)
    with pytest.raises(ValueError, match='不存在'):
        svc.context_snapshot(a, '任务', [b_skill['id']])
    explicit = svc.context_snapshot(a, '任务', [global_skill['id']])
    assert [s['id'] for s in explicit['skills']] == [global_skill['id']]
    assert not explicit['memories']
    assert available_mcps(ToolContext(svc, a['id'], role='qa')) == []
    current = svc.workspaces.get(a['id'])
    svc.workspaces.update(a['id'], WorkspaceUpdate(expected_version=current['version'], shared_skills=True, shared_memory=True))
    assert svc.context_snapshot(a, '任务')['memories'][0]['id'] == 'global'
    assert svc.context_snapshot(b, '任务')['memories'] == []
    assert snap['workspace']['policy']['shared_memory'] is False
    restarted = services(lambda *_: reply('完成'))
    assert restarted.workspaces.get(a['id'])['skills'][0]['instructions'] == 'A secret'
    assert (svc.storage.project_dir(a['id']) / 'workspace.json').is_file()


def test_legacy_policy_and_skill_conflicts(services):
    svc = services(lambda *_: reply('完成'))
    project = svc.storage.create_project('legacy', 'web', '2d')
    svc.workspaces.path(project['id']).unlink()
    legacy = svc.workspaces.get(project['id'])
    assert legacy['legacy'] and all(legacy['policy'].values())
    svc.workspaces.update(project['id'], WorkspaceUpdate(expected_version=1))
    assert not svc.workspaces.get(project['id'])['legacy']
    with pytest.raises(LibraryConflict):
        svc.workspaces.update(project['id'], WorkspaceUpdate(expected_version=1))
    skill = svc.workspaces.save_skill(project['id'], SkillInput(name='规则', description='规则', instructions='safe'))
    with pytest.raises(LibraryConflict):
        svc.workspaces.save_skill(project['id'], SkillInput(name='规则', description='规则', instructions='overwrite'), skill['id'])
    with pytest.raises(ValueError, match='常驻技能'):
        svc.workspaces.save_skill(project['id'], SkillInput(name='过长', description='规则', instructions='字' * 6001, activation='always'))


def test_whitebox_revision_restore_preserves_provenance_and_frozen_use(services):
    svc = services(lambda *_: reply('完成'))
    project = svc.storage.create_project('whitebox', 'web', '2d')
    memory = svc.storage.memory.add(project['id'], '棋盘必须蓝色')
    frozen = svc.storage.memory.retrieve(project['id'], '棋盘')
    changed = svc.storage.memory.update(project['id'], memory['id'], text='棋盘必须红色', expected_revision=1)
    assert changed['revision'] == 2 and changed['history'][0]['text'] == '棋盘必须蓝色'
    assert frozen[0]['text'] == '棋盘必须蓝色' and 'history' not in frozen[0]
    with pytest.raises(LibraryConflict):
        svc.storage.memory.update(project['id'], memory['id'], text='过时修改', expected_revision=1)
    restored = svc.storage.memory.update(project['id'], memory['id'], restore_revision=1, expected_revision=2)
    assert restored['revision'] == 3 and restored['source'] == 'user' and restored['text'] == frozen[0]['text']
    assert restored['restored_from'] == 1
    other = svc.storage.create_project('other', 'web', '2d')
    with pytest.raises(KeyError):
        svc.storage.memory.update(other['id'], memory['id'], text='cross project', expected_revision=3)


def test_gateway_retries_restart_and_channel_namespace(services):
    svc = services(lambda *_: reply('完成'))
    project = svc.storage.create_project('gateway', 'web', '2d')
    async def scenario():
        team = Team(svc)
        gateway = TaskGateway(svc, team)
        body = RunInput(prompt='分析需求', mode='expert', role='designer')
        first = gateway.submit(project['id'], body, channel='cli', request_id='msg:1')
        assert gateway.submit(project['id'], body, channel='cli', request_id='msg:1')['id'] == first['id']
        with pytest.raises(LibraryConflict):
            gateway.submit(project['id'], body.model_copy(update={'prompt': '不同内容'}), channel='cli', request_id='msg:1')
        second = gateway.submit(project['id'], body, channel='im', request_id='msg:1')
        assert second['id'] != first['id']
        await asyncio.gather(*list(team.active.values()))
        restarted = TaskGateway(svc, Team(svc))
        assert restarted.submit(project['id'], body, channel='cli', request_id='msg:1')['id'] == first['id']
        assert len(svc.storage.list_runs(project['id'])) == 2
    asyncio.run(scenario())


def test_scheduler_replays_claim_without_duplicate_and_bounds_missed_ticks(services):
    svc = services(lambda *_: reply('完成'))
    project = svc.storage.create_project('scheduled', 'web', '2d')
    stamp = datetime.now(timezone.utc)
    async def scenario():
        team = Team(svc)
        gateway = TaskGateway(svc, team)
        scheduler = AlwaysOn(svc, gateway)
        body = ScheduleInput(name='周期维护', start_at=stamp, interval_seconds=60, max_runs=2,
                             task=RunInput(prompt='分析需求', mode='expert', role='designer'))
        job = scheduler.create(project['id'], body)
        # Simulate death after the run was saved but before the schedule acknowledged it.
        jobs = scheduler.list(project['id'])
        jobs[0]['pending'] = dict(request_id=job['id'] + ':1', task=job['task'], at=stamp.isoformat())
        scheduler.persist(project['id'], jobs)
        first = gateway.submit(project['id'], body.task, channel='automation', request_id=job['id'] + ':1')
        scheduler.tick(stamp)
        assert scheduler.list(project['id'])[0]['run_count'] == 1
        assert len(svc.storage.list_runs(project['id'])) == 1
        scheduler.tick(stamp + timedelta(days=30))
        assert len(svc.storage.list_runs(project['id'])) == 1  # Running job never overlaps itself.
        await team.active[first['id']]
        scheduler.tick(stamp + timedelta(days=30))  # Observe completion.
        scheduler.tick(stamp + timedelta(days=30))  # Coalesce backlog to one new occurrence.
        assert len(svc.storage.list_runs(project['id'])) == 2
        await asyncio.gather(*list(team.active.values()))
        scheduler.tick(stamp + timedelta(days=31))
        final = scheduler.list(project['id'])[0]
        assert final['run_count'] == 2 and not final['enabled'] and len(final['history']) == 2
        with pytest.raises(ValueError, match='次数上限'):
            scheduler.patch(project['id'], job['id'], SchedulePatch(enabled=True, expected_version=final['version']))
    asyncio.run(scenario())


def test_scheduler_pause_busy_workspace_and_other_projects_progress(services):
    svc = services(lambda *_: reply('完成'))
    a = svc.storage.create_project('A', 'web', '2d')
    b = svc.storage.create_project('B', 'web', '2d')
    stamp = datetime.now(timezone.utc)
    async def scenario():
        team = Team(svc)
        gateway = TaskGateway(svc, team)
        scheduler = AlwaysOn(svc, gateway)
        body = ScheduleInput(name='once', start_at=stamp, task=RunInput(prompt='分析需求', mode='expert', role='designer'))
        scheduler.create(a['id'], body)
        scheduler.create(b['id'], body)
        manual = gateway.submit(a['id'], body.task)
        scheduler.tick(stamp)
        assert scheduler.list(a['id'])[0]['run_count'] == 0
        assert scheduler.list(b['id'])[0]['run_count'] == 1
        jobs = scheduler.list(b['id'])
        team.get(jobs[0]['active_run_id'])['status'] = 'awaiting_approval'
        scheduler.tick(stamp)
        assert not scheduler.list(b['id'])[0]['enabled']
        team.get(jobs[0]['active_run_id'])['status'] = 'queued'
        await asyncio.gather(*list(team.active.values()))
        assert manual['status'] == 'completed'
    asyncio.run(scenario())


def test_workspace_api_auth_conflicts_preview_and_im(services, tmp_path, monkeypatch):
    svc = services(lambda *_: reply('完成'))
    from ruojing.services import Services
    monkeypatch.setattr(Services, 'create', lambda: svc)
    with creator_client(monkeypatch) as client:
        project = client.post('/api/projects', json=dict(name='API', engine='web', dimension='2d')).json()
        root = '/api/projects/' + project['id']
        context = client.get(root + '/workspace').json()
        assert not any(context['policy'].values())
        assert client.get(root + '/workspace', headers={'Authorization': ''}).status_code == 401
        assert client.put(root + '/workspace', json=dict(expected_version=1, shared_memory=True)).status_code == 200
        assert client.put(root + '/workspace', json=dict(expected_version=1)).status_code == 409
        memory = client.post(root + '/memories', json=dict(text='API 专属蓝色')).json()
        task = dict(prompt='分析需求', mode='expert', role='designer', request_id='event-12')
        first = client.post(root + '/messages', json=task).json()
        second = client.post(root + '/messages', json=task).json()
        assert first['id'] == second['id'] and first['submission']['channel'] == 'im'
        assert client.post(root + '/messages', json={**task, 'prompt': '另一个需求'}).status_code == 409
        assert client.post(root + '/messages', json={**task, 'request_id': None}).status_code == 422
        assert client.patch(root + '/memories/' + memory['id'], json=dict(text='修订', expected_revision=1)).status_code == 200
        assert client.patch(root + '/memories/' + memory['id'], json=dict(text='过时', expected_revision=1)).status_code == 409
        assert client.post(root + '/schedules', json=dict(name='bad', task=task, start_at='2026-10-15T12:00:00')).status_code == 422


def test_distinct_projects_execute_concurrently_same_project_waits(services):
    svc = services(lambda *_: reply('完成'))
    a = svc.storage.create_project('parallel A', 'web', '2d')
    b = svc.storage.create_project('parallel B', 'web', '2d')
    async def scenario():
        both_entered, release = asyncio.Event(), asyncio.Event()
        entered = 0
        async def chat(*args, **kwargs):
            nonlocal entered
            entered += 1
            if entered == 2:
                both_entered.set()
            await release.wait()
            return reply('完成')
        svc.model.chat = chat
        team = Team(svc)
        first = team.start(a['id'], '检查 A', mode='expert', role='designer')
        queued = team.start(a['id'], '继续 A', mode='expert', role='designer')
        other = team.start(b['id'], '检查 B', mode='expert', role='designer')
        tasks = list(team.active.values())
        await asyncio.wait_for(both_entered.wait(), 3)
        assert first['status'] == other['status'] == 'running' and queued['status'] == 'queued'
        assert entered == 2
        release.set()
        await asyncio.gather(*tasks)
        assert all(run['status'] == 'completed' for run in (first, queued, other))
    asyncio.run(scenario())


def test_resident_worker_single_owner_shutdown_and_takeover(services):
    svc = services(lambda *_: reply('完成'))
    async def scenario():
        first = AlwaysOn(svc, Team(svc).gateway)
        second = AlwaysOn(svc, Team(svc).gateway)
        first.start()
        worker = first.worker
        first.start()
        assert first.worker is worker
        second.start()
        assert first.worker and second.worker is None and second.last_error
        await first.close()
        second.start()
        assert second.worker
        await second.close()
        assert worker.done() and second.lease is None
    asyncio.run(scenario())


def test_failed_occurrence_pauses_future_dispatches(services):
    def offline(*args):
        raise RuntimeError('fixture failure')
    svc = services(offline)
    project = svc.storage.create_project('failed', 'web', '2d')
    async def scenario():
        team = Team(svc)
        scheduler = AlwaysOn(svc, team.gateway)
        stamp = datetime.now(timezone.utc)
        scheduler.create(project['id'], ScheduleInput(name='failure', start_at=stamp, interval_seconds=60, max_runs=5,
            task=RunInput(prompt='检查配色', mode='expert', role='designer')))
        scheduler.tick(stamp)
        await asyncio.gather(*list(team.active.values()))
        scheduler.tick(stamp + timedelta(days=1))
        job = scheduler.list(project['id'])[0]
        assert not job['enabled'] and job['last_status'] == 'failed'
        scheduler.tick(stamp + timedelta(days=2))
        assert len(svc.storage.list_runs(project['id'])) == 1
    asyncio.run(scenario())


def test_blocked_claim_can_be_removed_but_running_claim_is_protected(services):
    svc = services(lambda *_: reply('完成'))
    project = svc.storage.create_project('pending', 'web', '2d')
    async def scenario():
        team = Team(svc)
        scheduler = AlwaysOn(svc, team.gateway)
        body = ScheduleInput(name='claim', start_at=datetime.now(timezone.utc),
                             task=RunInput(prompt='检查配色', mode='expert', role='designer'))
        job = scheduler.create(project['id'], body)
        jobs = scheduler.list(project['id'])
        jobs[0]['pending'] = dict(request_id='pending:1', task=job['task'], at=job['next_run_at'])
        scheduler.persist(project['id'], jobs)
        run = team.gateway.submit(project['id'], body.task, channel='automation', request_id='pending:1')
        with pytest.raises(ValueError, match='关联运行'):
            scheduler.delete(project['id'], job['id'], job['version'])
        await team.active[run['id']]
        scheduler.delete(project['id'], job['id'], job['version'])
        assert scheduler.list(project['id']) == []
        # Invalid skill/config before submission leaves a removable claim too.
        job = scheduler.create(project['id'], body)
        jobs = scheduler.list(project['id'])
        jobs[0]['pending'] = dict(request_id='never-submitted', task=job['task'], at=job['next_run_at'])
        scheduler.persist(project['id'], jobs)
        scheduler.delete(project['id'], job['id'], job['version'])
        assert scheduler.list(project['id']) == []
    asyncio.run(scenario())
