"""Run against the disposable workspace fixture with the optional MCP SDK installed."""
import argparse
import asyncio
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parents[1]))

from ruojing.client import CoreClient
from ruojing.mcp_client import exchange


async def verify(pid):
    core = CoreClient()
    options = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}

    def cli(*argv):
        return json.loads(subprocess.check_output([sys.executable, '-m', 'ruojing.cli', *argv], encoding='utf-8', **options))

    config = dict(transport='stdio', command=sys.executable, args=['-m', 'ruojing.mcp_server'], env={})

    async def mcp(name, **arguments):
        result = await exchange(config, 'tools/call', dict(name=name, arguments=arguments))
        assert not result.get('isError'), result
        return json.loads(result['content'][0]['text'])

    async def until(identity, predicate):
        for _ in range(100):
            item = core.request('GET', '/api/runs/' + identity)
            if predicate(item):
                return item
            await asyncio.sleep(.1)
        raise AssertionError(item)

    skill = core.request('POST', f'/api/projects/{pid}/workspace/skills',
                        dict(name='跨入口配色检查', description='验证指定技能与附件', instructions='读取 palette.json 并检查 theme 为 blue'))
    command = [sys.executable, '-m', 'ruojing.cli', 'submit', pid, '检查配色文件', '--mode', 'expert', '--role', 'designer',
               '--request-id', 'transport-cli', '--skill', skill['id'], '--quality', 'low', '--no-knowledge', '--file', 'palette.json']
    first = json.loads(subprocess.check_output(command, encoding='utf-8', **options))
    second = json.loads(subprocess.check_output(command, encoding='utf-8', **options))
    assert first['id'] == second['id'] and first['submission']['channel'] == 'cli'
    listing = await exchange(config, 'tools/list')
    tools = {tool['name']: tool for tool in listing['tools']}
    assert tools['get_workspace']['annotations']['readOnlyHint']
    assert tools['submit_task']['annotations']['destructiveHint']
    result = await exchange(config, 'tools/call', {'name': 'get_workspace', 'arguments': {'project_id': pid}})
    assert not result.get('isError'), result
    context = json.loads(result['content'][0]['text'])
    assert context['project_id'] == pid
    args = dict(project_id=pid, prompt='检查配色文件', request_id='transport-mcp', mode='expert', role='designer', review_plan=False,
                skill_ids=[skill['id']], quality='low', knowledge_enabled=False, attachments=[dict(kind='file', ref='palette.json')])
    result = await exchange(config, 'tools/call', {'name': 'submit_task', 'arguments': args})
    assert not result.get('isError'), result
    run = json.loads(result['content'][0]['text'])
    repeat = await exchange(config, 'tools/call', {'name': 'submit_task', 'arguments': args})
    assert json.loads(repeat['content'][0]['text'])['id'] == run['id']
    assert run['submission']['channel'] == 'mcp'
    # 成果汇报在 MCP 与 CLI 上读取到与 Web 相同的文件。
    assert tools['list_reports']['annotations']['readOnlyHint'] and tools['read_report']['annotations']['readOnlyHint']
    result = await exchange(config, 'tools/call', {'name': 'list_reports', 'arguments': {'project_id': pid}})
    assert not result.get('isError'), result
    name = json.loads(result['content'][0]['text'])['items'][0]['name']
    result = await exchange(config, 'tools/call', {'name': 'read_report', 'arguments': {'project_id': pid, 'name': name}})
    assert json.loads(result['content'][0]['text'])['content'].startswith('# 常驻任务汇报')
    assert tools['get_usage']['annotations']['readOnlyHint']
    result = await exchange(config, 'tools/call', {'name': 'get_usage', 'arguments': {'project_id': pid}})
    assert json.loads(result['content'][0]['text'])['totals']['calls'] > 0
    cli_report = json.loads(subprocess.check_output([sys.executable, '-m', 'ruojing.cli', 'report', pid, name], encoding='utf-8', **options))
    assert cli_report['content'].startswith('# 常驻任务汇报')
    task = {key: value for key, value in args.items() if key not in {'project_id', 'request_id'}}
    im = core.request('POST', f'/api/projects/{pid}/messages', {**task, 'request_id': 'im-message-1'})
    for identity in (first['id'], run['id'], im['id']):
        for _ in range(100):
            item = core.request('GET', '/api/runs/' + identity)
            if item['status'] in {'completed', 'incomplete', 'failed', 'cancelled'}:
                break
            await asyncio.sleep(.1)
        assert item['status'] == 'completed', item['error']
        assert item['context']['workspace']['project_id'] == pid
        assert item['context']['skills'][0]['id'] == skill['id']
        assert item['quality'] == 'low' and not item['knowledge_enabled']
        assert item['attachments'][0]['ref'] == 'palette.json'

    # A plan submitted over MCP can be revised there and approved over CLI.
    reviewed = await mcp('submit_task', project_id=pid, prompt='检查配色文件', request_id='transport-review', mode='team', review_plan=True)
    await until(reviewed['id'], lambda r: r['status'] == 'awaiting_approval')
    decision = await mcp('decide_plan', run_id=reviewed['id'], decision=dict(action='approve', feedback='保留蓝色配色'))
    assert decision['action'] == 'revise'
    waiting = await until(reviewed['id'], lambda r: r['status'] == 'awaiting_approval' and r['proposal']['round'] == 2)
    assert not waiting['tasks']
    cli('approve', reviewed['id'])
    await until(reviewed['id'], lambda r: r['status'] == 'completed')

    # Both adapters must honor the same compare-and-swap versions.
    memory = cli('memory-add', pid, '跨入口记忆使用蓝色')
    changed = await mcp('update_memory', project_id=pid, memory_id=memory['id'], expected_revision=1, text='跨入口记忆使用红色')
    assert changed['revision'] == 2
    stale = await exchange(config, 'tools/call', dict(name='update_memory', arguments=dict(project_id=pid,
        memory_id=memory['id'], expected_revision=1, text='过时写入')))
    assert stale.get('isError') and '409' in stale['content'][0]['text']
    restored = cli('memory-restore', pid, memory['id'], '--version', '2', '--revision', '1')
    assert restored['text'] == memory['text'] and restored['revision'] == 3
    schedule = await mcp('create_schedule', project_id=pid, schedule=dict(name='跨入口常驻管理', task=task,
        start_at=(datetime.now(timezone.utc) + timedelta(days=1)).isoformat(), interval_seconds=60, max_runs=2))
    paused = cli('schedule-pause', pid, schedule['id'], '--version', str(schedule['version']))
    assert not paused['enabled']
    resumed = await mcp('set_schedule_enabled', project_id=pid, schedule_id=schedule['id'], enabled=True, expected_version=paused['version'])
    assert resumed['enabled']
    cli('schedule-delete', pid, schedule['id'], '--version', str(resumed['version']))
    assert all(job['id'] != schedule['id'] for job in core.request('GET', f'/api/projects/{pid}/schedules'))
    return dict(protocol=listing['protocol'], tools=list(tools), cli_idempotent=True, mcp_idempotent=True,
                authenticated_im=True, all_runs_completed=True, reports_consistent=True, task_options_consistent=True,
                plan_revision_and_approval=True, memory_revision_conflict_and_restore=True, schedule_lifecycle=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('project_id')
    args = parser.parse_args()
    print(json.dumps(asyncio.run(verify(args.project_id)), ensure_ascii=False))
