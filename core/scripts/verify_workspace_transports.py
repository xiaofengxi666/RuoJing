"""Run against the disposable workspace fixture with the optional MCP SDK installed."""
import argparse
import asyncio
import json
import os
import subprocess
import sys

sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parents[1]))

from ruojing.client import CoreClient
from ruojing.mcp_client import exchange


async def verify(pid):
    core = CoreClient()
    options = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}
    command = [sys.executable, '-m', 'ruojing.cli', 'submit', pid, '检查配色文件', '--mode', 'expert', '--role', 'designer', '--request-id', 'transport-cli']
    first = json.loads(subprocess.check_output(command, encoding='utf-8', **options))
    second = json.loads(subprocess.check_output(command, encoding='utf-8', **options))
    assert first['id'] == second['id'] and first['submission']['channel'] == 'cli'
    config = dict(transport='stdio', command=sys.executable, args=['-m', 'ruojing.mcp_server'], env={})
    listing = await exchange(config, 'tools/list')
    tools = {tool['name']: tool for tool in listing['tools']}
    assert tools['get_workspace']['annotations']['readOnlyHint']
    assert tools['submit_task']['annotations']['destructiveHint']
    result = await exchange(config, 'tools/call', {'name': 'get_workspace', 'arguments': {'project_id': pid}})
    assert not result.get('isError'), result
    context = json.loads(result['content'][0]['text'])
    assert context['project_id'] == pid
    args = dict(project_id=pid, prompt='检查配色文件', request_id='transport-mcp', mode='expert', role='designer', review_plan=False)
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
    im = core.request('POST', f'/api/projects/{pid}/messages', dict(prompt='检查配色文件', mode='expert', role='designer', request_id='im-message-1'))
    for identity in (first['id'], run['id'], im['id']):
        for _ in range(100):
            item = core.request('GET', '/api/runs/' + identity)
            if item['status'] in {'completed', 'incomplete', 'failed', 'cancelled'}:
                break
            await asyncio.sleep(.1)
        assert item['status'] == 'completed', item['error']
        assert item['context']['workspace']['project_id'] == pid
    return dict(protocol=listing['protocol'], tools=list(tools), cli_idempotent=True, mcp_idempotent=True,
                authenticated_im=True, all_runs_completed=True, reports_consistent=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('project_id')
    args = parser.parse_args()
    print(json.dumps(asyncio.run(verify(args.project_id)), ensure_ascii=False))
