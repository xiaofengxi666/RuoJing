"""Frontend adapters must preserve Core's snapshots, conflicts and approval gates."""
import asyncio
import ast
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from conftest import call, creator_client, reply, role_of, tool_results
from ruojing.cli import execute, parser
from ruojing.client import CoreClient
from ruojing.library import SkillInput
from ruojing.runtime.rollout import JournalError, SessionJournal
from ruojing.runtime.team import Team
from ruojing.services import Services
from ruojing.submissions import RunInput


class ApiCore(CoreClient):
    """Exercise the production routes and gateway through the isolated ASGI service."""
    def __init__(self, http):
        self.http = http

    def request(self, method, path, body=None):
        response = self.http.request(method, path, json=body)
        if not response.is_success:
            raise ValueError(f"{response.status_code}: {response.json()['detail']}")
        return response.json()


def adapter(channel, core):
    if channel == "cli":
        return lambda argv: execute(parser().parse_args(argv), core)
    pytest.importorskip("mcp")
    from ruojing.mcp_server import create_server
    server = create_server(core)

    def invoke(name, **arguments):
        content = asyncio.run(server.call_tool(name, arguments))
        return json.loads(content[0].text)
    return invoke


def wait_run(http, rid, predicate):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        run = http.get('/api/runs/' + rid).json()
        if predicate(run):
            return run
        time.sleep(.02)
    raise AssertionError(run)


def test_mcp_direct_submission_declares_full_task_contract_without_optional_sdk():
    source = Path(__file__).resolve().parents[1] / 'ruojing' / 'mcp_server.py'
    function = next(node for node in ast.walk(ast.parse(source.read_text('utf-8')))
                    if isinstance(node, ast.FunctionDef) and node.name == 'submit_task')
    names = {arg.arg for arg in [*function.args.args, *function.args.kwonlyargs]}
    assert set(RunInput.model_fields) <= names
    assert {'permission_mode', 'full_access_confirmed'} <= names


def test_mcp_discovery_exposes_full_task_contract_and_write_annotations():
    pytest.importorskip('mcp')
    from ruojing.mcp_server import create_server
    tools = {tool.name: tool for tool in asyncio.run(create_server(object()).list_tools())}
    assert set(RunInput.model_fields) <= tools['submit_task'].inputSchema['properties'].keys()
    assert tools['submit_task'].inputSchema['properties']['mode']['enum'] == ['auto', 'team', 'expert']
    assert 'expected_revision' in tools['update_memory'].inputSchema['required']
    assert 'expected_version' in tools['set_schedule_enabled'].inputSchema['required']
    for name in ('decide_plan', 'resume_run', 'create_schedule', 'update_memory', 'undo_dream', 'distill_skill'):
        assert tools[name].annotations.readOnlyHint is False
    for name in ('list_runs', 'list_schedules', 'list_dreams', 'get_memories'):
        assert tools[name].annotations.readOnlyHint is True


def test_cli_preserves_every_task_field_for_submission_and_scheduling():
    class Capture:
        def submit(self, pid, task, **metadata):
            return task

        def request(self, method, path, body=None):
            return body['task']

    options = ['p', '检查配色', '--mode', 'expert', '--role', 'designer', '--team-id', 'team_x',
               '--skill', 'skill_a', '--skill', 'skill_b', '--quality', 'low', '--goal-mode',
               '--review-plan', '--no-knowledge', '--file', 'palette.json', '--asset', 'ast_x']
    task = execute(parser().parse_args(['submit', *options]), Capture())
    scheduled = execute(parser().parse_args(['schedule', *options, '--name', '回归',
                        '--at', '2026-10-16T09:00:00+08:00']), Capture())
    assert task == scheduled == RunInput(prompt='检查配色', mode='expert', role='designer', team_id='team_x',
        skill_ids=['skill_a', 'skill_b'], quality='low', goal_mode=True, review_plan=True, knowledge_enabled=False,
        attachments=[dict(kind='file', ref='palette.json'), dict(kind='asset', ref='ast_x')]).model_dump()
    assert execute(parser().parse_args(['submit', 'p', '自动匹配技能']), Capture())['skill_ids'] is None
    assert execute(parser().parse_args(['submit', 'p', '不加载技能', '--no-skills']), Capture())['skill_ids'] == []
    full = execute(parser().parse_args(['submit', 'p', '访问可信主机目录',
        '--permission-mode', 'full', '--confirm-full-access']), Capture())
    assert full['permission_mode'] == 'full' and full['full_access_confirmed'] is True
    with pytest.raises(ValidationError, match='明确确认'):
        execute(parser().parse_args(['submit', 'p', '访问可信主机目录', '--permission-mode', 'full']), Capture())
    assert task['permission_mode'] == scheduled['permission_mode'] == 'auto'
    assert task['full_access_confirmed'] == scheduled['full_access_confirmed'] is False


@pytest.mark.parametrize('channel', ['web', 'cli', 'im', 'mcp'])
def test_all_entries_freeze_same_project_context_and_reject_changed_retries(services, monkeypatch, channel):
    svc = services(lambda *_: reply('已核对'))
    monkeypatch.setattr(Services, 'create', lambda: svc)
    with creator_client(monkeypatch) as http:
        pid = http.post('/api/projects', json=dict(name='入口一致性', engine='web', dimension='2d')).json()['id']
        other = svc.storage.create_project('另一个项目', 'web', '2d')['id']
        svc.storage.write_game_file(pid, 'palette.json', '{"theme":"blue"}')
        skill = svc.workspaces.save_skill(pid, SkillInput(name='本项目配色', description='验收配色', instructions='仅使用蓝色'))
        foreign = svc.workspaces.save_skill(other, SkillInput(name='外部方法', description='外部', instructions='不得注入'))
        memory = svc.storage.memory.add(pid, '配色使用蓝色')
        task = dict(prompt='检查配色', mode='expert', role='designer', skill_ids=[skill['id']], quality='low',
                    goal_mode=True, review_plan=False, knowledge_enabled=False, attachments=[dict(kind='file', ref='palette.json')])
        core = ApiCore(http)
        invoke = adapter(channel, core) if channel in {'cli', 'mcp'} else None

        def submit(prompt='检查配色', selected=skill['id']):
            body = {**task, 'prompt': prompt, 'skill_ids': [selected]}
            if channel == 'cli':
                return invoke(['submit', pid, prompt, '--mode', 'expert', '--role', 'designer', '--skill', selected,
                    '--quality', 'low', '--goal-mode', '--no-knowledge', '--file', 'palette.json', '--request-id', 'same-request'])
            if channel == 'mcp':
                return invoke('submit_task', project_id=pid, request_id='same-request', **body)
            return core.request('POST', f'/api/projects/{pid}/' + ('messages' if channel == 'im' else 'runs'),
                                {**body, 'request_id': 'same-request'})

        # Reject a foreign skill before it can become a frozen reference.
        with pytest.raises(Exception, match='不存在'):
            submit(selected=foreign['id'])
        run = submit()
        assert submit()['id'] == run['id']
        with pytest.raises(Exception, match='409'):
            submit(prompt='改变需求')
        result = wait_run(http, run['id'], lambda r: r['status'] == 'completed')
        assert result['submission']['channel'] == channel
        assert result['quality'] == 'low' and result['goal_mode']
        assert result['context']['workspace']['project_id'] == pid
        assert result['context']['skills'][0]['id'] == skill['id']
        assert result['context']['project_memories'][0]['id'] == memory['id']
        assert result['attachments'][0]['ref'] == 'palette.json'
        assert foreign['id'] not in json.dumps(result['context'])
        assert len(svc.storage.list_runs(pid)) == 1


@pytest.mark.parametrize('channel', ['cli', 'mcp'])
def test_memory_and_schedule_changes_obey_core_versions(services, monkeypatch, channel):
    svc = services(lambda *_: reply('完成'))
    pid = svc.storage.create_project('版本一致性', 'web', '2d')['id']
    other = svc.storage.create_project('隔离项目', 'web', '2d')['id']
    monkeypatch.setattr(Services, 'create', lambda: svc)
    with creator_client(monkeypatch) as http:
        core = ApiCore(http)
        invoke = adapter(channel, core)
        memory = (invoke(['memory-add', pid, '蓝色']) if channel == 'cli'
                  else invoke('add_memory', project_id=pid, text='蓝色'))

        def edit(version, restore=False, target=pid):
            if channel == 'cli':
                return invoke(['memory-restore' if restore else 'memory-edit', target, memory['id'],
                    '--version', str(version), *(['--revision', '1'] if restore else ['--text', '红色'])])
            return invoke('update_memory', project_id=target, memory_id=memory['id'], expected_revision=version,
                          **({'restore_revision': 1} if restore else {'text': '红色'}))

        assert edit(1)['revision'] == 2
        with pytest.raises(Exception, match='409'):
            edit(1)
        with pytest.raises(Exception, match='404'):
            edit(2, target=other)
        assert edit(2, restore=True)['text'] == '蓝色'
        assert core.request('GET', f'/api/projects/{other}/memories')['items'] == []
        start = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        job = (invoke(['schedule', pid, '检查配色', '--mode', 'expert', '--role', 'designer', '--name', '回归', '--at', start,
                       '--every', '60', '--count', '2']) if channel == 'cli'
               else invoke('create_schedule', project_id=pid, schedule=dict(name='回归', start_at=start, interval_seconds=60,
                    max_runs=2, task=dict(prompt='检查配色', mode='expert', role='designer'))))

        def toggle(version, enabled):
            if channel == 'cli':
                return invoke(['schedule-resume' if enabled else 'schedule-pause', pid, job['id'], '--version', str(version)])
            return invoke('set_schedule_enabled', project_id=pid, schedule_id=job['id'], expected_version=version, enabled=enabled)

        assert not toggle(1, False)['enabled']
        with pytest.raises(Exception, match='409'):
            toggle(1, True)
        assert toggle(2, True)['enabled']
        if channel == 'cli':
            invoke(['schedule-delete', pid, job['id'], '--version', '3'])
        else:
            invoke('delete_schedule', project_id=pid, schedule_id=job['id'], expected_version=3)
        assert core.request('GET', f'/api/projects/{pid}/schedules') == []


@pytest.mark.parametrize('channel', ['cli', 'mcp'])
def test_plan_feedback_replans_before_explicit_approval(services, monkeypatch, channel):
    def script(messages, _):
        return reply('', call('submit_plan', summary='配色方案', tasks=[dict(id='palette', role='designer', title='配色', instructions='检查配色')]))
    svc = services(script)
    original = svc.model.chat

    async def chat(messages, *args, **kwargs):
        if not role_of(messages).startswith('制作人'):
            await asyncio.Event().wait()
        return await original(messages, *args, **kwargs)

    svc.model.chat = chat
    monkeypatch.setattr(Services, 'create', lambda: svc)
    with creator_client(monkeypatch) as http:
        pid = http.post('/api/projects', json=dict(name='审批', engine='web', dimension='2d')).json()['id']
        core = ApiCore(http)
        invoke = adapter(channel, core)
        run = core.submit(pid, dict(prompt='检查配色', review_plan=True), channel='web', request_id='plan')
        wait_run(http, run['id'], lambda r: r['status'] == 'awaiting_approval')
        decision = (invoke(['approve', run['id'], '--feedback', '保留蓝色']) if channel == 'cli' else
                    invoke('decide_plan', run_id=run['id'], decision=dict(action='approve', feedback='保留蓝色')))
        assert decision['action'] == 'revise'
        current = wait_run(http, run['id'], lambda r: r['status'] == 'awaiting_approval' and r['proposal']['round'] == 2)
        assert current['tasks'] == []
        if channel == 'cli':
            invoke(['approve', run['id']])
        else:
            invoke('decide_plan', run_id=run['id'], decision=dict(action='approve'))
        wait_run(http, run['id'], lambda r: r['status'] == 'running' and bool(r['tasks']))
        core.request('POST', f"/api/runs/{run['id']}/cancel", {})


@pytest.mark.parametrize('channel', ['cli', 'mcp'])
def test_resume_never_infers_a_decision_for_unconfirmed_writes(services, monkeypatch, tmp_path, channel):
    svc = services(lambda messages, _: reply('完成') if tool_results(messages) else
                   reply('', call('write_file', path='once.txt', content='once')))
    pid = svc.storage.create_project('恢复边界', 'web', '2d')['id']
    append = SessionJournal.append

    def fail(self, kind, data):
        if kind == 'tool.completed':
            raise JournalError('interrupted before recording result')
        append(self, kind, data)

    monkeypatch.setattr(SessionJournal, 'append', fail)

    async def start():
        team = Team(svc)
        run = team.start(pid, '写入一次', 'expert', 'web_engineer')
        await team.active[run['id']]
        assert run['status'] == 'interrupted' and run['pending_calls']
        return run

    run = asyncio.run(start())
    marker = svc.storage.game_dir(pid) / 'once.txt'
    stamp = marker.stat().st_mtime_ns
    monkeypatch.setattr(SessionJournal, 'append', append)
    monkeypatch.setattr(Services, 'create', lambda: svc)
    with creator_client(monkeypatch) as http:
        core = ApiCore(http)
        invoke = adapter(channel, core)
        unresolved = (invoke(['resume', run['id']]) if channel == 'cli' else invoke('resume_run', run_id=run['id']))
        assert unresolved['status'] == 'interrupted' and unresolved['pending_calls']
        assert marker.stat().st_mtime_ns == stamp
        pending = core.request('GET', '/api/runs/' + run['id'])['pending_calls'][0]
        resolutions = [dict(session_id=pending['session_id'], key=pending['key'], decision='skip')]
        if channel == 'cli':
            path = tmp_path / 'resolutions.json'
            path.write_text(json.dumps(resolutions), 'utf-8-sig')
            invoke(['resume', run['id'], '--resolutions-file', str(path)])
        else:
            invoke('resume_run', run_id=run['id'], resolutions=resolutions)
        wait_run(http, run['id'], lambda r: r['status'] == 'completed')
        assert marker.stat().st_mtime_ns == stamp
