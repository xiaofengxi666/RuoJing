import asyncio
import json
import sys

import httpx
import pytest

from conftest import call, reply, role_of, tool_results
from test_api import client
from test_team import passing_build
from ruojing.capabilities import MCPInput, ROLE_IDS, TeamInput
from ruojing.library import Library, SkillInput
from ruojing.llm import ToolCall
from ruojing.mcp_client import exchange
from ruojing.runtime.team import Team
from ruojing.runtime.agent import Agent
from ruojing.runtime.tools import registry
from ruojing.runtime.tools import ToolContext, ToolFailure
from ruojing.tools.builtin import MCPCallArgs, MCPListArgs, PlanArgs, mcp_call_tool, mcp_list_tools, submit_plan

pytestmark = pytest.mark.usefixtures("scripted_playtesting")


def team_body(**patch):
    return dict(name='轻量团队', description='制作网页游戏', engine='web', instructions='先完成核心循环',
                members=[{'role': role, 'instructions': f'{role} 专属要求'} for role in ('producer', 'web_engineer', 'qa')],
                **patch)


def test_team_presets_are_engine_checked_before_persistence(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        assert http.get('/api/skills/presets?engine=unknown').status_code == 422
        options = http.get('/api/skills/presets?engine=web').json()
        ids = {option['id'] for option in options}
        assert 'web-threejs' in ids and 'godot-3d' not in ids
        for invalid in ('godot-3d', 'unknown'):
            assert http.post('/api/teams', json=team_body(skill_presets=[invalid])).status_code == 422
        created = http.post('/api/teams', json=team_body(skill_presets=['web-threejs', 'web-threejs']))
        assert created.status_code == 201 and created.json()['skill_presets'] == ['web-threejs']
        assert Library(tmp_path).entries('teams')[0]['skill_presets'] == ['web-threejs']
        team_id = created.json()['id']
        svc = http.app.state.services
        web = svc.storage.create_project('组合查询', 'web', '3d')['id']
        godot = svc.storage.create_project('其他引擎', 'godot', '3d')['id']
        for params in [{'team_id': team_id}, {'team_id': team_id, 'project_id': web}]:
            catalog = http.get('/api/skills', params=params).json()
            scene = next(item for item in catalog if item['id'] == 'gamedev-threejs-scene-setup')
            assert scene['enabled'] and scene['team_presets'] == ['web-threejs']
        assert http.get('/api/skills', params={'project_id': godot, 'team_id': team_id}).status_code == 422
        assert http.get('/api/skills', params={'team_id': 'missing'}).status_code == 422
        assert not any(item.get('team_presets') for item in http.get('/api/skills', params={'project_id': web}).json())


@pytest.mark.parametrize('selection', [None, [], ['gamedev-puzzle']])
def test_team_presets_are_scoped_frozen_and_distinct_from_pinned_skills(services, selection):
    from ruojing.skillpacks import SKILL_PRESETS
    from ruojing.workspaces import WorkspaceUpdate

    svc = services(lambda *_: pytest.fail('只检查提交时的快照'))
    pid = svc.storage.create_project('组合接手', 'web', '2d')['id']
    svc.workspaces.update(pid, WorkspaceUpdate(expected_version=1, skill_presets=['interface']))
    profile = svc.library.save('teams', TeamInput(**team_body(skill_presets=['puzzle', 'web-threejs'])))

    async def capture():
        team = Team(svc)
        run = team.start(pid, '检查谜题线索', team_id=profile['id'], skill_ids=selection)
        try:
            snapshot = run['context']
            catalog = {item['id']: item for item in snapshot.get('skill_catalog', [])}
            assert len(catalog) == len(snapshot.get('skill_catalog', []))
            if selection == []:
                assert not snapshot['skills'] and not catalog
                return
            expected = set(SKILL_PRESETS['puzzle'] + SKILL_PRESETS['web-threejs']) - set(selection or ())
            assert expected <= catalog.keys()
            if selection:
                assert [item['id'] for item in snapshot['skills']] == selection
                assert not set(selection).intersection(catalog)
            else:
                shared = catalog['craft-hud-input-flow']
                assert shared['project_presets'] == ['interface'] and shared['team_presets'] == ['puzzle']
            ctx = team._ctx(run, 'build', 'web_engineer')
            ok, result = await registry.call(ctx, 'use_skill', {'skill_id': 'gamedev-threejs-scene-setup'}, ['use_skill'])
            assert ok and catalog['gamedev-threejs-scene-setup']['instructions'] in result.text
            svc.library.delete('teams', profile['id'], profile['version'])
            assert snapshot['team']['skill_presets'] == ['puzzle', 'web-threejs']
            assert not any(item.get('team_presets') for item in svc.context_snapshot(svc.storage.get_project(pid), '谜题')['skill_catalog'])
            assert not any(item.get('pack') and item['enabled'] for item in svc.library.skills())
        finally:
            await team.cancel(run['id'])

    asyncio.run(capture())


def test_team_crud_validation_conflict_and_restart(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        body = team_body()
        item = http.post('/api/teams', json=body)
        assert item.status_code == 201, item.text
        item = item.json()
        assert http.post('/api/teams', json={**body, 'members': body['members'][:-1]}).status_code == 422
        assert http.post('/api/teams', json={**body, 'engine': 'godot'}).status_code == 422
        assert http.post('/api/teams', json={**body, 'skill_ids': ['missing']}).status_code == 422
        assert http.put(f"/api/teams/{item['id']}", json={**body, 'expected_version': 9}).status_code == 409
        saved = http.put(f"/api/teams/{item['id']}", json={**body, 'expected_version': 1, 'name': '更新后的团队'}).json()
        assert saved['version'] == 2
        assert Library(tmp_path).entries('teams')[0]['name'] == '更新后的团队'
        assert http.delete(f"/api/teams/{item['id']}?version=1").status_code == 409
        assert http.delete(f"/api/teams/{item['id']}?version=2").status_code == 200


@pytest.mark.parametrize('selection,expected', [(None, ['web-game']), ([], []), (['game-qa'], ['web-game', 'game-qa'])])
def test_run_selection_with_bound_team_methods(services, selection, expected):
    svc = services(lambda *_: pytest.fail('只检查提交时的快照'))
    profile = svc.library.save('teams', TeamInput(**team_body(skill_ids=['web-game'])))
    project = svc.storage.create_project('自定义制作组', 'web', '2d')

    async def capture():
        team = Team(svc)
        run = team.start(project['id'], '调校操作', team_id=profile['id'], skill_ids=selection)
        try:
            assert run['skill_ids'] == [item['id'] for item in run['context']['skills']] == expected
            roster = team._roster(project, run)
            assert ('派工可参考的制作方法' in roster) == bool(expected)
            assert all(identity in roster for identity in expected)
        finally:
            await team.cancel(run['id'])

    asyncio.run(capture())


@pytest.mark.parametrize('with_sound_designer', [False, True])
def test_team_snapshot_and_fallback_preserve_members_without_claiming_acceptance(services, with_sound_designer):
    def script(messages, tools):
        role = role_of(messages)
        if role.startswith('QA'):
            return reply('', call('report_qa', passed=True, summary='通过', issues=[])) if tool_results(messages) else reply('', call('engine_validate'), call('engine_run'))
        if '音效设计与制作' in messages[1]['content'].splitlines()[0] and not tool_results(messages):
            calls = [call('write_file', path='src/audio.js', content='export function play() {}'),
                     call('write_file', path='AUDIO.md', content='# 音频接口\nplay()')]
            if not with_sound_designer:
                calls.append(call('engine_validate'))
            return reply('', *calls)
        if role.startswith('HTML5') and 'GDD.md' in messages[1]['content'] and not tool_results(messages):
            return reply('', call('write_file', path='GDD.md', content='# 原型'))
        return reply('完成')
    svc = services(script)
    svc.build = passing_build
    skill = svc.library.save('skills', SkillInput(name='团队规范', description='要求', instructions='团队绑定技能指令', roles=['web_engineer']))
    body = team_body(skill_ids=[skill['id']])
    if with_sound_designer:
        body['members'].append({'role': 'sound_designer', 'instructions': '保持声音克制'})
    profile = svc.library.save('teams', TeamInput(**body))
    project = svc.storage.create_project('示例', 'web', '2d')
    async def main():
        runtime = Team(svc)
        run = runtime.start(project['id'], '制作网页游戏', team_id=profile['id'])
        svc.library.delete('teams', profile['id'], 1)
        svc.library.toggle_skill(skill['id'], False)
        await runtime.active[run['id']]
        return run
    run = asyncio.run(main())
    # The scripted producer never submits a plan. Fallback tasks preserve team
    # membership, but cannot claim that the original requirements were verified.
    assert run['status'] == 'incomplete', run['error']
    assert run['acceptance']['criteria'][0]['method'] == 'human_review'
    assert run['acceptance']['criteria'][0]['required']
    assert 'requirements（unverified）' in run['error']
    expected_roles = {'web_engineer', 'playtester', 'qa'} | ({'sound_designer'} if with_sound_designer else set())
    assert {task['role'] for task in run['tasks']} == expected_roles
    audio = next(task for task in run['tasks'] if task['id'] == 'audio')
    build = next(task for task in run['tasks'] if task['id'] == 'build')
    assert audio['status'] == 'completed' and 'audio' in build['depends_on']
    assert (svc.storage.game_dir(project['id']) / 'src/audio.js').is_file()
    assert run['context']['team']['name'] == profile['name']
    systems = [request['messages'][0]['content'] for request in svc.model.requests]
    assert any('先完成核心循环' in system and 'producer 专属要求' in system for system in systems)
    assert any('团队绑定技能指令' in system and 'web_engineer 专属要求' in system for system in systems)
    assert svc.storage.find_run(run['id'])['context']['team'] == run['context']['team']


def test_team_rejects_unavailable_and_outside_members(services):
    svc = services(lambda m, t: reply('完成'))
    profile = svc.library.save('teams', TeamInput(**team_body()))
    project = svc.storage.create_project('示例', 'web', '2d')
    ctx = ToolContext(svc, project['id'], role='producer', state={'allowed_roles': ['producer', 'web_engineer', 'qa']})
    async def main():
        runtime = Team(svc)
        with pytest.raises(ValueError, match='只能'):
            runtime.start(project['id'], '制作游戏', 'expert', 'artist', team_id=profile['id'])
        with pytest.raises(ValueError, match='删除或停用'):
            runtime.start(project['id'], '制作游戏', team_id='missing')
        with pytest.raises(ToolFailure, match='未加入'):
            await submit_plan(ctx, PlanArgs(summary='方案', tasks=[dict(id='art', role='artist', title='美术', instructions='画图')]))
        await submit_plan(ctx, PlanArgs(summary='方案', tasks=[dict(id='game', role='godot_engineer', title='实现', instructions='实现')]))
        assert ctx.state['plan']['tasks'][0]['role'] == 'godot_engineer'
    asyncio.run(main())


def test_plugins_install_toggle_copy_and_remove(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        body = dict(name='测试插件', description='打包方法', version='2.1', skills=[dict(name='插件方法', description='说明', instructions='插件指令')])
        plugin = http.post('/api/extensions/plugins', json=body).json()
        method = next(item for item in http.get('/api/skills').json() if item.get('plugin_id') == plugin['id'])
        assert method['enabled'] and method['builtin']
        assert http.post('/api/extensions/plugins', json={**body, 'command': 'unexpected'}).status_code == 422
        copied = http.post('/api/skills', json=body['skills'][0]).json()
        assert http.patch(f"/api/extensions/plugins/{plugin['id']}", json={'enabled': False, 'expected_version': 1}).status_code == 200
        assert not next(item for item in http.get('/api/skills').json() if item['id'] == method['id'])['enabled']
        assert http.patch(f"/api/skills/{method['id']}", json={'enabled': True}).status_code == 422
        assert http.delete(f"/api/extensions/plugins/{plugin['id']}?version=2").status_code == 200
        assert any(item['id'] == copied['id'] for item in http.get('/api/skills').json())
        assert not any(item.get('plugin_id') for item in http.get('/api/skills').json())


def test_plugin_skill_can_be_enabled_from_disabled_manifest(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        body = dict(name='可选技能', description='按需启用', version='1', skills=[dict(name='方法', description='说明', instructions='指令', enabled=False)])
        plugin = http.post('/api/extensions/plugins', json=body).json()
        skill_id = f"{plugin['id']}-0"
        assert not next(item for item in http.get('/api/skills').json() if item['id'] == skill_id)['enabled']
        assert http.patch(f'/api/skills/{skill_id}', json={'enabled': True}).json()['enabled']
        assert next(item for item in Library(tmp_path).skills() if item['id'] == skill_id)['enabled']


def test_plugin_panel_project_type_and_tool_lifecycle(tmp_path, monkeypatch):
    definition = dict(name="开发面板", description="带有项目类型的插件", version="1",
        panels=[dict(key="status", name="状态", html="<p>状态</p>")],
        project_types=[dict(key="arcade", name="街机", engine="web", dimension="2d",
                            files={"index.html": "<p>街机游戏</p>", "src/settings.json": "{}"})],
        mcp_servers=[dict(name="示例工具", description="测试服务", url="http://localhost:8764/mcp")])
    with client(tmp_path, monkeypatch) as http:
        svc = http.app.state.services
        path = "/api/extensions/plugins"
        preview = http.post(path + "/preview", json=definition)
        assert preview.status_code == 200 and preview.json()["skills"] == []
        assert not http.get(path).json()
        bad = {**definition["project_types"][0], "files": {"../outside": "invalid"}}
        assert http.post(path, json={**definition, "project_types": [bad]}).status_code == 422
        item = http.post(path, json=preview.json()).json()
        plugin = path + "/" + item["id"]
        kind, = http.get("/api/extensions/project-types").json()
        assert kind["id"] == item["id"] + "/arcade"
        assert item["panels"] == definition["panels"]
        sid, = item["mcp_server_ids"]
        conn = next(m for m in http.get("/api/extensions/mcp").json() if m["id"] == sid)
        assert not conn["enabled"] and not conn["trusted"]
        enabled = http.put("/api/extensions/mcp/" + sid, json={**definition["mcp_servers"][0], "enabled": True, "expected_version": 1})
        enabled.raise_for_status()
        assert sid in [m["id"] for m in svc.library.enabled_mcps()]
        catalog = http.get("/api/extensions/computer-use").json()
        assert catalog["blender_enabled"] is False
        assert next(item for item in catalog["servers"] if item["id"] == sid) == {
            "id": sid, "name": "示例工具", "description": "测试服务"}
        details = dict(name="街机测试", engine="web", dimension="2d", plugin_type=kind["id"])
        project = http.post("/api/projects", json=details).json()
        game = svc.storage.game_dir(project["id"])
        assert (game / "index.html").read_text("utf-8") == "<p>街机游戏</p>"
        assert "starter_files" not in project
        version = http.patch(plugin, json={"enabled": False, "expected_version": item["version"]}).json()["version"]
        assert http.get("/api/extensions/project-types").json() == []
        assert sid not in [m["id"] for m in svc.library.enabled_mcps()]
        assert sid not in [item["id"] for item in http.get("/api/extensions/computer-use").json()["servers"]]
        assert http.post("/api/extensions/mcp/" + sid + "/test").status_code == 409
        assert http.post("/api/projects", json=details).status_code == 422
        version = http.patch(plugin, json={"enabled": True, "expected_version": version}).json()["version"]
        assert sid in [m["id"] for m in svc.library.enabled_mcps()]
        http.delete(plugin, params={"version": version}).raise_for_status()
        assert sid not in [m["id"] for m in http.get("/api/extensions/mcp").json()]
        assert (game / "src/settings.json").read_text("utf-8") == "{}"


def test_mcp_config_masks_secrets_preserves_and_clears_credentials(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        body = dict(name='服务', description='工具', url='http://localhost:8123/mcp', headers={'Authorization': 'Bearer local-test'}, env={'TOKEN': 'local-token'})
        result = http.post('/api/extensions/mcp', json=body)
        assert result.status_code == 201, result.text
        item = result.json()
        assert item['headers']['Authorization'] == '***' and item['env']['TOKEN'] == '***'
        assert 'local-test' not in http.get('/api/extensions/mcp').text
        changed = {**body, 'headers': item['headers'], 'env': item['env'], 'expected_version': 1, 'enabled': True}
        assert http.put(f"/api/extensions/mcp/{item['id']}", json={**changed, 'url': 'http://localhost:8124/mcp'}).status_code == 422
        assert http.put(f"/api/extensions/mcp/{item['id']}", json=changed).status_code == 200
        assert Library(tmp_path).entries('mcps')[0]['headers']['Authorization'] == 'Bearer local-test'
        assert http.put(f"/api/extensions/mcp/{item['id']}", json={**changed, 'expected_version': 2, 'headers': {}, 'env': {}}).status_code == 200
        assert Library(tmp_path).entries('mcps')[0]['headers'] == {}
        assert http.delete(f"/api/extensions/mcp/{item['id']}?version=3").status_code == 200


def test_mcp_stdio_discovery_calls_and_role_enforcement(tmp_path, services):
    server = tmp_path / 'server.py'
    # 服务把日志和空行打到 stdout 时，客户端应跳过而不是整次调用失败。
    server.write_text('''import sys,json
print('server starting...', flush=True)
for line in sys.stdin:
    msg=json.loads(line)
    if 'id' not in msg: continue
    print('', flush=True)
    method=msg['method']
    result={'protocolVersion':'2025-03-26','capabilities':{'tools':{}},'serverInfo':{'name':'test','version':'1'}} if method=='initialize' else {'tools':[{'name':'echo','description':'Echo','inputSchema':{'type':'object'},'annotations':{'readOnlyHint':True}}]} if method=='tools/list' else {'content':[{'type':'text','text':msg['params']['arguments']['text']}]}
    print(json.dumps({'jsonrpc':'2.0','id':msg['id'],'result':result}),flush=True)
''', encoding='utf-8')
    svc = services(lambda m, t: reply('完成'))
    item = svc.library.save('mcps', MCPInput(name='本地测试', description='回声工具', transport='stdio', command=sys.executable, args=[str(server)], enabled=True, trusted=True, roles=['qa']))
    project = svc.storage.create_project('示例', 'web', '2d')
    ctx = ToolContext(svc, project['id'], role='qa')
    from ruojing.workspaces import WorkspaceUpdate
    svc.workspaces.update(project['id'], WorkspaceUpdate(expected_version=1, shared_mcps=True))
    async def main():
        listing = await mcp_list_tools(ctx, MCPListArgs(server_id=item['id']))
        assert listing['tools'][0]['name'] == 'echo'
        result = await mcp_call_tool(ctx, MCPCallArgs(server_id=item['id'], name='echo', arguments={'text': 'hello'}))
        assert result['content'][0]['text'] == 'hello'
        def model_script(messages, tools):
            assert {'mcp_list_tools', 'mcp_call_tool'} <= {tool['function']['name'] for tool in tools}
            return reply('工具完成') if tool_results(messages) else reply('', ToolCall(id='mcp-echo', name='mcp_call_tool', arguments=json.dumps({'server_id': item['id'], 'name': 'echo', 'arguments': {'text': 'agent-call'}})))
        svc.model.script = model_script
        agent = Agent(svc.roles['qa'], svc.model, registry, ctx, system='MCP 工具测试')
        result = await agent.run('调用回声工具')
        assert result.status == 'completed' and not result.tool_errors
        assert 'agent-call' in svc.model.requests[-1]['messages'][-1]['content']
        ctx.role = 'artist'
        with pytest.raises(ToolFailure, match='不允许'):
            await mcp_call_tool(ctx, MCPCallArgs(server_id=item['id'], name='echo'))
        ctx.role = 'qa'
        svc.library.delete('mcps', item['id'], 1)
        with pytest.raises(ToolFailure):
            await mcp_list_tools(ctx, MCPListArgs(server_id=item['id']))
    asyncio.run(main())


def test_mcp_http_session_sse_pagination_and_cleanup(monkeypatch):
    seen = []
    def handle(request):
        seen.append(request)
        if request.method == 'DELETE':
            return httpx.Response(204)
        message = json.loads(request.content)
        method = message['method']
        if method == 'initialize':
            return httpx.Response(200, headers={'mcp-session-id': 'test-session'}, json={'jsonrpc': '2.0', 'id': 1, 'result': {'protocolVersion': '2025-03-26'}})
        assert request.headers['mcp-session-id'] == 'test-session'
        assert request.headers['mcp-protocol-version'] == '2025-03-26'
        if method == 'notifications/initialized':
            return httpx.Response(202)
        result = {'tools': [{'name': 'second'}]} if message['params'].get('cursor') else {'tools': [{'name': 'first'}], 'nextCursor': 'next'}
        return httpx.Response(200, headers={'content-type': 'text/event-stream'}, text='data: ' + json.dumps({'jsonrpc': '2.0', 'id': message['id'], 'result': result}) + '\n\n')
    original = httpx.AsyncClient
    monkeypatch.setattr('ruojing.mcp_client.httpx.AsyncClient', lambda **kwargs: original(transport=httpx.MockTransport(handle), **kwargs))
    result = asyncio.run(exchange(MCPInput(name='HTTP', description='test', url='http://localhost/mcp').model_dump(), 'tools/list'))
    assert [tool['name'] for tool in result['tools']] == ['first', 'second']
    assert seen[-1].method == 'DELETE'


def test_bundled_blender_mcp_is_preinstalled_once(tmp_path, monkeypatch):
    from ruojing import library as library_module
    monkeypatch.setattr(library_module, 'MCP_PRESETS', {})
    launcher = tmp_path / 'bundle' / 'mcp_server.py'
    launcher.parent.mkdir()
    launcher.write_text('# stub', 'utf-8')
    monkeypatch.setattr(library_module, 'mcp_for_blender', lambda: launcher)

    entries = Library(tmp_path).entries('mcps')
    assert [item['id'] for item in entries] == ['mcp-blender']
    item = entries[0]
    assert item['transport'] == 'stdio' and item['enabled'] is False and item['builtin'] is True
    assert item['command'] == sys.executable and item['args'] == [str(launcher)]
    assert item['env']['BLENDER_MCP_DISABLE_TELEMETRY'] == '1'
    assert set(item['roles']) <= ROLE_IDS

    # 同一目录重复打开不应重复写入，也不应改动版本号。
    assert [entry['version'] for entry in Library(tmp_path).entries('mcps')] == [1]
    Library(tmp_path).delete('mcps', 'mcp-blender', 1)
    assert Library(tmp_path).entries('mcps') == []


def test_bundled_blender_mcp_follows_the_current_launcher(tmp_path, monkeypatch):
    from ruojing import library as library_module
    monkeypatch.setattr(library_module, 'MCP_PRESETS', {})
    old = tmp_path / 'old' / 'mcp_server.py'
    old.parent.mkdir()
    old.write_text('# stub', 'utf-8')
    monkeypatch.setattr(library_module, 'mcp_for_blender', lambda: old)
    assert Library(tmp_path).entries('mcps')[0]['args'] == [str(old)]

    new = tmp_path / 'new' / 'mcp_server.py'
    new.parent.mkdir()
    new.write_text('# stub', 'utf-8')
    monkeypatch.setattr(library_module, 'mcp_for_blender', lambda: new)
    # 旧路径还在时不动配置；旧安装被删除后才跟随到新位置。
    assert Library(tmp_path).entries('mcps')[0]['args'] == [str(old)]
    old.unlink()
    refreshed = Library(tmp_path).entries('mcps')[0]
    assert refreshed['args'] == [str(new)] and refreshed['version'] == 2


def test_bundled_mcp_upgrade_keeps_existing_pinoc_and_records_removal(tmp_path, monkeypatch):
    from ruojing import library as library_module
    from ruojing.library import PluginInput

    with monkeypatch.context() as previous_release:
        previous_release.setattr(library_module, 'MCP_PRESETS', {})
        old = Library(tmp_path)
        args = ['--yes', '--prefer-offline', '--registry=https://registry.npmjs.org/',
                'mcp-remote@0.17.1', 'https://pinoc.mcp.viggle.ai/mcp',
                '--transport', 'http-only', '--auth-timeout', '45', '--ipv4']
        plugin = old.install_plugin(PluginInput(name='PINOC MCP', description='动作库', mcp_servers=[
            dict(name='PINOC MCP', description='动作库', transport='stdio', command='npx', args=args),
        ]))
        item_id, = plugin['mcp_server_ids']
        saved = old.save('mcps', MCPInput(name='PINOC MCP', description='动作库', transport='stdio',
                                         command='npx', args=args, enabled=True, expected_version=1), item_id)

    updated = Library(tmp_path)
    entries = {item['id']: item for item in updated.entries('mcps')}
    assert entries[item_id] == saved
    assert 'mcp-pinoc' not in entries
    for identity in ('mcp-godot', 'mcp-cocos', 'mcp-unreal', 'mcp-unity'):
        assert entries[identity]['version'] == 1
        assert entries[identity]['enabled'] is entries[identity]['trusted'] is False
    updated.delete('plugins', plugin['id'], plugin['version'])
    assert all(item['name'] != 'PINOC MCP' for item in Library(tmp_path).entries('mcps'))
