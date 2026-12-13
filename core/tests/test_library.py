import asyncio
import json

import pytest

pytestmark = pytest.mark.usefixtures("scripted_playtesting")

from conftest import enable_shared_context, FakeModel, call, reply, role_of, tool_results
from test_api import client
from ruojing.config import Settings
from ruojing.library import MAX_SELECTED_SKILLS, KnowledgeInput, Library, SkillInput, context_prompt
from ruojing.runtime.team import Team


def test_plugin_preview_and_install_enforce_the_same_host_version(tmp_path, monkeypatch):
    body = {"name": "Layout", "description": "Layout rules", "version": "5.0",
            "skills": [{"name": "Grid", "description": "Grid size", "instructions": "Use 24 px."}]}
    with client(tmp_path, monkeypatch) as http:
        url = "/api/extensions/plugins"
        for endpoint in (url + "/preview", url):
            response = http.post(endpoint, json={**body, "host_api_version": 2})
            assert response.status_code == 422 and "v2" in response.json()["detail"] and "v1" in response.json()["detail"]
        assert http.get(url).json() == []
        preview = http.post(url + "/preview", json=body).json()
        assert preview["host_api_version"] == 1 and preview["version"] == "5.0"
        installed = http.post(url, json=preview)
        assert installed.status_code == 201 and installed.json()["manifest_version"] == "5.0"


def test_library_crud_version_conflicts_and_restart(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        builtins = [item for item in http.get('/api/skills').json() if not item.get('pack')]
        assert len(builtins) == 9 and all(item['builtin'] for item in builtins)
        on_demand = {'steam-release', 'taptap-release', 'minigame-release'}
        assert all(item['activation'] == ('on_demand' if item['id'] in on_demand else 'always') for item in builtins)
        versions = {'game-art': 4, 'minigame-release': 2, 'steam-release': 1, 'taptap-release': 1}
        assert all(item['version'] == versions.get(item['id'], 3) for item in builtins)
        assert http.patch('/api/skills/web-game', json={'enabled': False}).json()['enabled'] is False
        from ruojing.capabilities import ENGINE_IDS
        body = dict(name='项目测试方法', description='专属检查流程', instructions='先检查存档重开', roles=['qa'], engines=sorted(ENGINE_IDS))
        item = http.post('/api/skills', json=body).json()
        assert item['version'] == 1 and not item['builtin']
        assert item['engines'] == sorted(ENGINE_IDS)
        changed = http.put(f"/api/skills/{item['id']}", json={**body, 'instructions': '检查键盘', 'expected_version': 1}).json()
        assert changed['version'] == 2
        assert http.put(f"/api/skills/{item['id']}", json={**body, 'expected_version': 1}).status_code == 409
        assert http.delete(f"/api/skills/{item['id']}?version=1").status_code == 409
        assert http.put('/api/skills/web-game', json={**body, 'expected_version': 1}).status_code == 404
        assert http.post('/api/skills', json={**body, 'roles': ['unknown']}).status_code == 422
        assert http.post('/api/skills', json={**body, 'activation': 'sometimes'}).status_code == 422
        too_long = http.post('/api/skills', json={**body, 'instructions': '规' * 6000, 'activation': 'always'})
        assert too_long.status_code == 422 and '常驻 Skill 超出上限' in too_long.json()['detail']
        assert {s['activation'] for s in http.get('/api/skills').json()} == {'always', 'on_demand'}
        assert http.patch('/api/skills/missing', json={'enabled': False}).status_code == 404
    restarted = Library(tmp_path)
    assert not next(item for item in restarted.skills() if item['id'] == 'web-game')['enabled']
    assert next(s for s in restarted.skills() if s['id'] == item['id'])['instructions'] == '检查键盘'
    with client(tmp_path, monkeypatch) as http:
        assert http.delete(f"/api/skills/{item['id']}?version=2").status_code == 200


def test_taptap_release_skill_is_loaded_on_demand_for_a_publish_request(services):
    svc = services(lambda messages, tools: reply('已完成'))
    project = svc.storage.create_project('TapTap Android 项目', 'android', '2d')
    skill = next(item for item in svc.library.skills() if item['id'] == 'taptap-release')

    assert skill['enabled'] and skill['activation'] == 'on_demand'
    assert 'taptap-cli' in skill['instructions'] and 'Spark' in skill['instructions']
    snapshot = svc.library.snapshot(project, '准备 TapTap 发布', svc.settings, role='producer')
    assert 'taptap-release' in {item['id'] for item in snapshot['skill_catalog']}


def test_steam_release_skill_is_loaded_on_demand_for_a_publish_request(services):
    svc = services(lambda messages, tools: reply('已完成'))
    project = svc.storage.create_project('Steam Windows 项目', 'godot', '3d')
    skill = next(item for item in svc.library.skills() if item['id'] == 'steam-release')

    assert skill['enabled'] and skill['activation'] == 'on_demand'
    assert all(term in skill['instructions'] for term in ('SteamPipe', 'AppID', 'BuildID', 'config.vdf'))
    snapshot = svc.library.snapshot(project, '准备发布到 Steam', svc.settings, role='producer')
    assert 'steam-release' in {item['id'] for item in snapshot['skill_catalog']}


def test_minigame_release_skill_covers_platform_readiness_without_claiming_upload_support(services):
    svc = services(lambda messages, tools: reply('已完成'))
    project = svc.storage.create_project('Cocos 小游戏项目', 'cocos', '2d')
    skill = next(item for item in svc.library.skills() if item['id'] == 'minigame-release')

    assert skill['enabled'] and skill['activation'] == 'on_demand'
    assert all(name in skill['instructions'] for name in ('微信小游戏', '抖音小游戏', '快手小游戏'))
    assert '不要调用上传或发布 CLI 命令' in skill['instructions']
    snapshot = svc.library.snapshot(project, '准备抖音小游戏发布', svc.settings, role='producer')
    assert 'minigame-release' in {item['id'] for item in snapshot['skill_catalog']}


def test_knowledge_publication_history_scope_and_delete(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        body = dict(title='像素资源规范', content='统一 32 像素网格', tags=['美术', '美术'])
        assert http.post('/api/knowledge', json={**body, 'status': 'published'}).status_code == 422
        assert http.post('/api/knowledge', json={**body, 'project_id': 'missing'}).status_code == 422
        item = http.post('/api/knowledge', json=body).json()
        assert item['status'] == 'draft' and item['tags'] == ['美术']
        published = http.put(f"/api/knowledge/{item['id']}", json={**body, 'status': 'published', 'source': '美术规范 v1', 'expected_version': 1}).json()
        assert published['version'] == 2 and published['history'][0]['status'] == 'draft'
        assert http.put(f"/api/knowledge/{item['id']}", json={**body, 'expected_version': 1}).status_code == 409
        archived = http.put(f"/api/knowledge/{item['id']}", json={**body, 'status': 'archived', 'expected_version': 2}).json()
        assert archived['version'] == 3 and len(archived['history']) == 2
        assert http.delete(f"/api/knowledge/{item['id']}?version=2").status_code == 409
        assert http.delete(f"/api/knowledge/{item['id']}?version=3").status_code == 200
        assert http.get('/api/knowledge').json() == []


@pytest.mark.parametrize('patch', [
    {'concurrency': {'llm': 0}}, {'concurrency': {'tasks': 17}}, {'agent': {'max_steps': -1}},
    {'llm': {'temperature': 5}}, {'llm': {'max_tokens': 1.2}}, {'llm': {'base_url': 'not-a-url'}},
    {'creation': {'dimension': '4d'}}, {'appearance': {'theme': 'rainbow'}}, {'llm': None},
    {'memory': {'items': [{'id': 'a', 'text': '  '}] }},
    {'memory': {'items': [{'id': 'a', 'text': '相同'}, {'id': 'b', 'text': '相同'}]}},
])
def test_invalid_settings_leave_disk_and_runtime_unchanged(tmp_path, monkeypatch, patch):
    with client(tmp_path, monkeypatch) as http:
        assert http.put('/api/settings', json={'llm': {'api_key': 'test-secret'}}).status_code == 200
        before = (tmp_path / 'settings.json').read_bytes()
        assert http.put('/api/settings', json=patch).status_code == 422
        assert (tmp_path / 'settings.json').read_bytes() == before
        assert http.app.state.services.settings.get('llm.api_key') == 'test-secret'


def test_preferences_and_memories_persist_without_resetting_active_lanes(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        lanes = http.app.state.services.lanes
        body = {'creation': {'engine': 'godot', 'dimension': '3d'}, 'appearance': {'theme': 'dark'},
                'memory': {'items': [{'id': 'one', 'text': '  使用中文界面  ', 'enabled': True}]}}
        saved = http.put('/api/settings', json=body).json()
        assert saved['creation']['engine'] == 'godot' and saved['creation']['mode'] == 'agent'
        assert saved['memory']['items'][0]['text'] == '使用中文界面'
        assert http.app.state.services.lanes is lanes
    restored = Settings(tmp_path / 'settings.json')
    assert restored.get('appearance.theme') == 'dark'
    assert restored.get('memory.items')[0]['text'] == '使用中文界面'


def test_run_freezes_context_and_passes_it_to_the_actual_model(services):
    loaded = {}
    def script(messages, tools):
        # 自动模式：正文不在提示词里，专家按目录用 use_skill 加载。
        if not tool_results(messages):
            return reply('', call('use_skill', skill_id=loaded['id']))
        return reply('已完成')
    svc = services(script)
    project = svc.storage.create_project('测试游戏', 'web', '2d')
    enable_shared_context(svc, project['id'])
    other = svc.storage.create_project('另一项目', 'web', '2d')
    svc.settings.update({'memory': {'items': [{'id': 'one', 'text': '始终提供中文操作说明', 'enabled': True},
                                              {'id': 'two', 'text': '不应引用这条暂停记忆', 'enabled': False}]}})
    skill_body = dict(name='碰撞规范', description='检查碰撞', instructions='输出碰撞调试结果', roles=['web_engineer'], engines=['web'])
    skill = svc.library.save('skills', SkillInput(**skill_body))
    loaded['id'] = skill['id']
    knowledge = svc.library.save('knowledge', KnowledgeInput(title='像素规范', content='角色采用 32 像素网格', source='已核验文档', status='published', project_id=project['id']))
    svc.library.save('knowledge', KnowledgeInput(title='其他项目机密', content='不适用内容', source='另一文档', status='published', project_id=other['id']))
    svc.library.save('knowledge', KnowledgeInput(title='草稿规范', content='未完成'))
    svc.library.save('knowledge', KnowledgeInput(title='归档规范', content='旧规范', status='archived'))
    async def main():
        team = Team(svc)
        run = team.start(project['id'], '制作像素游戏', 'expert', 'web_engineer')
        svc.settings.update({'memory': {'enabled': False}})
        svc.library.save('skills', SkillInput(**{**skill_body, 'instructions': '运行中修改的正文'}, expected_version=1), skill['id'])
        svc.library.toggle_skill(skill['id'], False)
        svc.library.save('knowledge', KnowledgeInput(title='像素规范', content='新的规范', status='archived', expected_version=1), knowledge['id'])
        await team.active[run['id']]
        next_snapshot = svc.library.snapshot(project, '制作像素游戏', svc.settings)
        assert not next_snapshot['memories'] and not next_snapshot['knowledge']
        assert skill['id'] not in {item['id'] for item in next_snapshot['skill_catalog']}
        return run
    run = asyncio.run(main())
    assert run['status'] == 'completed'
    first = svc.model.requests[0]
    text = first['messages'][0]['content']
    assert '始终提供中文操作说明' in text and '角色采用 32 像素网格' in text
    assert f"- {skill['id']}：碰撞规范 — 检查碰撞" in text and '输出碰撞调试结果' not in text
    assert 'use_skill' in first['tools']
    assert '不应引用' not in text and '其他项目机密' not in text and '草稿规范' not in text and '归档规范' not in text
    # 运行开始后的修改与停用都不影响本次加载到的版本。
    output = tool_results(svc.model.requests[1]['messages'])[0]
    assert '输出碰撞调试结果' in output and '运行中修改的正文' not in output
    assert [(item['skill_id'], item['version'], item['role']) for item in run['skill_loads']] == [(skill['id'], 1, 'web_engineer')]
    assert run['context']['knowledge'][0]['version'] == 1
    saved = svc.storage.find_run(run['id'])
    assert saved['context'] == run['context'] and saved['skill_loads'] == run['skill_loads']
    requests = [r['skill_inputs'] for calls in saved['session_model_calls'].values() for r in calls
                if r['role'] == 'web_engineer' and r['status'] == 'completed']
    always = dict(skill_id='web-game', version=3, via='system')
    on_demand = dict(skill_id=skill['id'], version=1, via='tool')
    assert requests[:2] == [[always], [always, on_demand]]
    assert skill['id'] not in context_prompt(run['context'], 'artist')


def test_skill_request_requires_the_complete_body_and_the_matching_tool_call():
    from ruojing.skill_context import request_skill_inputs, skill_section
    frozen = dict(id='rules', version=2, name='输入', instructions='起步。失焦后清除按键。', roles=['web_engineer'])
    section = skill_section(frozen)
    snapshot = dict(skills=[], skill_catalog=[frozen])

    def invoke(name, **arguments):
        return dict(role='assistant', tool_calls=[dict(id='reused', function=dict(name=name, arguments=json.dumps(arguments)))])

    def output(body):
        return dict(role='tool', tool_call_id='reused', content=body)

    messages = [dict(role='system', content='目录里列出 rules'), invoke('use_skill', skill_id='rules')]
    assert request_skill_inputs(snapshot, 'web_engineer', messages) == []
    messages += [output(section[:-3]), invoke('use_skill', skill_id='rules', reference='notes.md'), output(section),
                 invoke('read_file', path='SKILL.md'), output(section)]
    assert request_skill_inputs(snapshot, 'web_engineer', messages) == []
    messages += [invoke('use_skill', skill_id='rules'), output(skill_section(dict(frozen, version=1)))]
    assert request_skill_inputs(snapshot, 'web_engineer', messages) == []
    messages += [invoke('use_skill', skill_id='rules'), output(section), invoke('read_file', path='next.md')]
    assert request_skill_inputs(snapshot, 'web_engineer', messages) == [dict(skill_id='rules', version=2, via='tool')]
    assert request_skill_inputs(snapshot, 'artist', messages) == []


@pytest.mark.parametrize('selection, expected, catalog', [
    # 自动模式：内置 Skill 照旧整段注入，用户与插件 Skill 进目录（此处没有）；显式选择不提供目录。
    ({}, {'game-design', 'web-game', 'game-art', 'game-modeling', 'game-qa'}, set()),
    ({'skill_ids': None}, {'game-design', 'web-game', 'game-art', 'game-modeling', 'game-qa'}, set()),
    ({'skill_ids': []}, set(), None),
    ({'skill_ids': ['web-game', 'web-game']}, {'web-game'}, None),
])
def test_run_skill_selection_api_preserves_automatic_and_explicit_modes(tmp_path, monkeypatch, selection, expected, catalog):
    with client(tmp_path, monkeypatch) as http:
        http.app.state.services.model = FakeModel(lambda messages, tools: reply('已完成'))
        project = http.post('/api/projects', json={'name': '选择 Skill', 'engine': 'web', 'dimension': '2d'}).json()
        result = http.post(f"/api/projects/{project['id']}/runs", json={
            'prompt': '制作网页游戏', 'mode': 'expert', 'role': 'web_engineer', **selection,
        })
        assert result.status_code == 200, result.text
        run = result.json()
        assert {item['id'] for item in run['context']['skills']} == expected
        assert len(run['context']['skills']) == len(expected)
        if catalog is None:
            assert 'skill_catalog' not in run['context']
        else:
            assert {item['id'] for item in run['context']['skill_catalog']} == catalog
        assert run['skill_ids'] == (None if selection.get('skill_ids') is None else list(dict.fromkeys(selection['skill_ids'])))


def test_use_skill_only_loads_frozen_applicable_entries_within_budget(services):
    from ruojing.library import SKILL_BUDGET, PluginInput, pinned_chars
    from ruojing.runtime.tools import ToolContext, registry
    svc = services(lambda messages, tools: reply('已完成'))
    project = svc.storage.create_project('按需加载', 'web', '2d')
    big = [svc.library.save('skills', SkillInput(name=f'长规范 {index}', description='长指令', instructions='规' * 7000,
                                                 roles=['web_engineer'])) for index in range(4)]
    art = svc.library.save('skills', SkillInput(name='美术专用', description='只给原画师', instructions='ART_ONLY', roles=['artist']))
    rule = svc.library.save('skills', SkillInput(name='项目规则', description='常驻', instructions='ALWAYS_RULE', activation='always'))
    # 插件清单即使声明常驻，也固定按需加载。
    plugin = svc.library.install_plugin(PluginInput(name='插件包', description='第三方方法', skills=[
        SkillInput(name='插件规范', description='插件提供', instructions='PLUGIN_RULE', activation='always')]))
    assert next(item for item in svc.library.skills() if item['id'] == f"{plugin['id']}-0")['activation'] == 'on_demand'
    snapshot = svc.library.snapshot(project, '制作网页', svc.settings)
    # 常驻（内置与标记常驻的自定义）整段注入，按需的只进目录。
    assert {item['id'] for item in snapshot['skills']} == {'game-design', 'web-game', 'game-art', 'game-modeling', 'game-qa', rule['id']}
    assert {item['id'] for item in snapshot['skill_catalog']} == {*(item['id'] for item in big), art['id'], f"{plugin['id']}-0"}
    late = svc.library.save('skills', SkillInput(name='运行后新增', description='不在目录', instructions='LATE'))
    ctx = ToolContext(svc, project['id'], run_id=None, task_id='build', role='web_engineer', session_id='task:build')
    ctx.state.update(skills=snapshot['skills'], skill_catalog=snapshot['skill_catalog'], skill_loads=[])
    pinned = pinned_chars(snapshot, 'web_engineer')
    assert pinned > 0

    async def use(skill_id):
        return await registry.call(ctx, 'use_skill', json.dumps({'skill_id': skill_id}), ['use_skill'])

    async def main():
        for item_id in ('godot-game', art['id'], late['id'], 'missing'):
            ok, output = await use(item_id)
            assert not ok and '不在本次任务的目录中' in output.text
        for item_id in ('web-game', rule['id']):
            ok, output = await use(item_id)
            assert ok and '无需加载' in output.text
        results = [await use(item['id']) for item in big]
        assert [ok for ok, _ in results] == [True, True, True, False]
        assert '接近上限' in results[3][1].text and f'剩余 {SKILL_BUDGET - pinned - 3 * 7000} 字' in results[3][1].text
        assert 'PLUGIN_RULE' in (await use(f"{plugin['id']}-0"))[1].text
        # 重复加载不重复计费、不重复记录。
        assert (await use(big[0]['id']))[0]
    asyncio.run(main())
    assert [item['skill_id'] for item in ctx.state['skill_loads']] == [*(item['id'] for item in big[:3]), f"{plugin['id']}-0"]


def test_skill_activation_defaults_legacy_data_and_always_budget(tmp_path):
    from ruojing.library import ALWAYS_BUDGET
    library = Library(tmp_path)
    reserved = max(sum(len(item['instructions']) for item in library.skills()
                       if item['enabled'] and item['activation'] == 'always' and 'qa' in item['roles']
                       and (not item['engines'] or engine in item['engines'])) for engine in ('web', 'godot'))
    body = dict(name='常驻规则', description='每次生效', instructions='规' * (ALWAYS_BUDGET - reserved), roles=['qa'], activation='always')
    assert library.save('skills', SkillInput(name='默认', description='未指定', instructions='按需'))['activation'] == 'on_demand'
    first = library.save('skills', SkillInput(**body))
    # qa 已有内置常驻正文；再加一条会超出，保存被拒绝且不落盘。
    with pytest.raises(ValueError, match='常驻 Skill 超出上限'):
        library.save('skills', SkillInput(**{**body, 'name': '第二条'}))
    assert len(Library(tmp_path).entries('skills')) == 2
    # 改为按需即可保存；不适用的引擎、专家与停用的条目不计入。
    second = library.save('skills', SkillInput(**{**body, 'name': '第二条', 'activation': 'on_demand'}))
    library.save('skills', SkillInput(**{**body, 'name': '只给原画', 'roles': ['artist']}))
    library.save('skills', SkillInput(**{**body, 'name': 'Godot 工程', 'roles': ['godot_engineer'], 'engines': ['godot']}))
    with pytest.raises(ValueError, match='常驻 Skill 超出上限'):
        library.save('skills', SkillInput(**{**body, 'activation': 'always', 'expected_version': 1}), second['id'])
    library.toggle_skill(first['id'], False)
    library.save('skills', SkillInput(**{**body, 'name': '第二条', 'expected_version': 1}), second['id'])
    # 重新启用会超出上限：拒绝，且停用状态保持不变。
    with pytest.raises(ValueError, match='常驻 Skill 超出上限'):
        library.toggle_skill(first['id'], True)
    assert not next(item for item in Library(tmp_path).skills() if item['id'] == first['id'])['enabled']
    assert library.toggle_skill(second['id'], False)['enabled'] is False
    # 旧版数据没有 activation 字段时按需加载。
    data = json.loads((tmp_path / 'library.json').read_text('utf-8'))
    for item in data['skills']:
        item.pop('activation')
    (tmp_path / 'library.json').write_text(json.dumps(data, ensure_ascii=False), 'utf-8')
    assert {item['activation'] for item in Library(tmp_path).skills() if not item['builtin']} == {'on_demand'}
    on_demand = {'steam-release', 'taptap-release', 'minigame-release'}
    assert {item['activation'] for item in Library(tmp_path).skills()
            if item['builtin'] and not item.get('pack') and item['id'] not in on_demand} == {'always'}
    assert all(next(item for item in Library(tmp_path).skills() if item['id'] == skill_id)['activation'] == 'on_demand'
               for skill_id in on_demand)


def test_skill_loads_survive_restart_without_reloading(services):
    def script(messages, tools):
        return reply('已完成') if tool_results(messages) else reply('', call('use_skill', skill_id=custom['id']))

    svc = services(script)
    pid = svc.storage.create_project('重启后保留加载记录', 'web', '2d')['id']
    enable_shared_context(svc, pid)
    custom = svc.library.save('skills', SkillInput(name='存档规范', description='检查存档', instructions='SAVE_RULE'))

    async def scenario():
        ready = asyncio.Event()
        original = svc.model.chat

        async def wait_after_load(messages, *args, **kwargs):
            if tool_results(messages):
                ready.set()
                await asyncio.Event().wait()
            return await original(messages, *args, **kwargs)

        svc.model.chat = wait_after_load
        team = Team(svc)
        run = team.start(pid, '制作网页游戏', 'expert', 'web_engineer')
        await asyncio.wait_for(ready.wait(), 2)
        await team.shutdown()
        assert run['status'] == 'interrupted'
        new_svc = services(script)
        restarted = Team(new_svc)
        await restarted.restore()
        await asyncio.gather(*list(restarted.active.values()))
        result = restarted.get(run['id'])
        assert result['status'] == 'completed', result['error']
        # 已完成的 use_skill 从日志回放，不再请求模型重新加载，记录也不重复。
        assert len(new_svc.model.requests) == 1
        assert 'SAVE_RULE' in tool_results(new_svc.model.requests[0]['messages'])[0]
        assert [item['skill_id'] for item in result['skill_loads']] == [custom['id']]
        assert new_svc.storage.find_run(run['id'])['skill_loads'] == result['skill_loads']

    asyncio.run(scenario())


@pytest.mark.parametrize('skill_ids, disabled, expected_status, detail', [
    (['missing'], None, 400, '不存在'),
    (['web-game'], 'web-game', 400, '已停用'),
    (['godot-game'], None, 400, '当前引擎'),
    (['game-modeling'], None, 400, '当前专家'),
    ('web-game', None, 422, ''),
    (['web-game'] * (MAX_SELECTED_SKILLS + 1), None, 422, ''),
])
def test_invalid_explicit_skill_selection_does_not_start_a_run(tmp_path, monkeypatch, skill_ids, disabled,
                                                              expected_status, detail):
    with client(tmp_path, monkeypatch) as http:
        project = http.post('/api/projects', json={'name': '选择校验', 'engine': 'web', 'dimension': '2d'}).json()
        if disabled:
            http.patch(f'/api/skills/{disabled}', json={'enabled': False})
        result = http.post(f"/api/projects/{project['id']}/runs", json={
            'prompt': '制作网页游戏', 'mode': 'expert', 'role': 'web_engineer', 'skill_ids': skill_ids,
        })
        assert result.status_code == expected_status, result.text
        assert detail in result.text
        assert http.app.state.team.runs == {}
        assert http.get(f"/api/projects/{project['id']}/runs").json() == []


@pytest.mark.parametrize('source_role', ['godot_engineer', 'dsl_engineer', 'engine_engineer'])
def test_explicit_skills_use_the_actual_engine_adapted_expert(services, source_role):
    svc = services(lambda messages, tools: reply('已完成'))
    project = svc.storage.create_project('网页项目', 'web', '2d')

    async def main():
        team = Team(svc)
        run = team.start(project['id'], '制作网页游戏', 'expert', source_role, skill_ids=['web-game'])
        await team.active[run['id']]
        return run

    run = asyncio.run(main())
    assert run['status'] == 'completed' and run['role'] == 'web_engineer'
    assert '## Skill：网页小游戏' in svc.model.requests[0]['messages'][0]['content']


def test_selected_skill_snapshot_reaches_planner_and_worker_without_other_skills(services):
    def script(messages, tools):
        if role_of(messages).startswith('制作人'):
            return reply('制定计划', call('submit_plan', summary='完成网页需求', tasks=[{
                'id': 'build', 'role': 'web_engineer', 'title': '制作网页', 'instructions': '实现需求',
            }]))
        if role_of(messages).startswith('QA'):
            if not tool_results(messages):
                return reply('', call('engine_validate'), call('engine_run'))
            return reply('验收通过', call('report_qa', passed=True, summary='验收通过', issues=[]))
        return reply('已完成')

    async def passing_build(pid, action, target=None):
        return dict(ok=True, action=action, log='测试适配器通过', artifacts=[], url=None)

    svc = services(script)
    svc.build = passing_build
    project = svc.storage.create_project('选择隔离', 'web', '2d')
    chosen_body = dict(name='所选规范', description='所有专家都能使用', instructions='SELECTED_SKILL_VERSION_ONE')
    chosen = svc.library.save('skills', SkillInput(**chosen_body))
    svc.library.save('skills', SkillInput(name='未选规范', description='不应注入', instructions='UNSELECTED_SKILL_RULE'))

    async def main():
        team = Team(svc)
        run = team.start(project['id'], '制作网页游戏', skill_ids=[chosen['id']])
        svc.library.save('skills', SkillInput(**{**chosen_body, 'instructions': 'SELECTED_SKILL_VERSION_TWO'},
                                              expected_version=1), chosen['id'])
        svc.library.toggle_skill(chosen['id'], False)
        await team.active[run['id']]
        return run

    run = asyncio.run(main())
    assert run['status'] == 'completed', run['error']
    assert [item['id'] for item in run['context']['skills']] == [chosen['id']]
    assert run['context']['skills'][0]['version'] == 1
    agent_requests = [request for request in svc.model.requests if role_of(request['messages'])]
    assert any(role_of(request['messages']).startswith('制作人') for request in agent_requests)
    assert any(role_of(request['messages']).startswith('HTML5') for request in agent_requests)
    for request in agent_requests:
        text = request['messages'][0]['content']
        assert 'SELECTED_SKILL_VERSION_ONE' in text
        assert 'SELECTED_SKILL_VERSION_TWO' not in text and 'UNSELECTED_SKILL_RULE' not in text
        assert '## Skill：网页小游戏' not in text
    assert svc.storage.find_run(run['id'])['context'] == run['context']
    assert svc.storage.find_run(run['id'])['skill_ids'] == [chosen['id']]


def test_explicit_selection_keeps_context_budget_and_other_reference_types(tmp_path):
    library = Library(tmp_path)
    settings = Settings(tmp_path / 'settings.json')
    project = {'id': 'test', 'engine': 'web'}
    skills = [library.save('skills', SkillInput(name=f'规范 {index}', description='长指令', instructions='规' * 8000,
                                              roles=['web_engineer'])) for index in range(4)]
    selection = [item['id'] for item in reversed(skills)]
    snapshot = library.snapshot(project, '制作网页', settings, selection)
    assert [item['id'] for item in snapshot['skills']] == selection[:3]
    assert snapshot['omitted_skills'] == 1

    settings.update({'memory': {'items': [{'id': 'one', 'text': '保留中文界面', 'enabled': True}]}})
    library.save('knowledge', KnowledgeInput(title='知识规范', content='保留知识', source='已核验规范',
                                             status='published', project_id=project['id']))
    empty = library.snapshot(project, '制作网页', settings, [])
    assert empty['skills'] == [] and empty['omitted_skills'] == 0
    assert empty['memories'][0]['text'] == '保留中文界面'
    assert empty['knowledge'][0]['content'] == '保留知识'


def test_knowledge_catalog_bounds_relevance_and_scope(tmp_path):
    from ruojing.library import MAX_CATALOG_KNOWLEDGE, PINNED_KNOWLEDGE_BUDGET
    library = Library(tmp_path)
    for index in range(MAX_CATALOG_KNOWLEDGE + 3):
        library.save('knowledge', KnowledgeInput(title=f'通用规范 {index}', content=f'碰撞规则 {index}', source='文档', status='published'))
    target = library.save('knowledge', KnowledgeInput(title='碰撞设计', content='## 检测\n碰撞检测规则\n## 响应\n' + '反弹' * 7000,
                                                      source='测试规范', status='published'))
    godot = library.save('knowledge', KnowledgeInput(title='碰撞层', content='Godot 碰撞层', source='文档', status='published', engines=['godot']))
    library.save('knowledge', KnowledgeInput(title='食谱', content='番茄炒蛋', source='食谱文档', status='published'))
    long_rule = library.save('knowledge', KnowledgeInput(title='项目长规范', content='规' * PINNED_KNOWLEDGE_BUDGET, source='用户要求',
                                                         status='published', project_id='test'))
    art_rule = library.save('knowledge', KnowledgeInput(title='配色约定', content='主色使用暖橙', source='用户要求',
                                                        status='published', project_id='test', roles=['artist']))
    rule = library.save('knowledge', KnowledgeInput(title='项目约定', content='按钮使用圆角', source='用户要求',
                                                    status='published', project_id='test'))
    snapshot = library.snapshot({'id': 'test', 'engine': 'web'}, '请实现碰撞', Settings(tmp_path / 'settings.json'))
    # 本项目知识在预算内整段注入；超出预算的转入目录并排在最前，不会被丢弃。
    assert [item['id'] for item in snapshot['knowledge']] == [rule['id'], art_rule['id']]
    catalog = snapshot['knowledge_catalog']
    assert [item['id'] for item in catalog[:2]] == [long_rule['id'], target['id']]
    # 全局知识只收录与需求相关、适用于当前引擎的；目录有条数上限，舍弃数如实记录。
    assert len(catalog) == MAX_CATALOG_KNOWLEDGE and snapshot['omitted_knowledge'] == 5
    assert godot['id'] not in {item['id'] for item in catalog} and all(item['title'] != '食谱' for item in catalog)
    # 目录冻结完整正文供按需读取，提示词只列标题与摘要。
    assert catalog[1]['content'] == target['content'] and catalog[1]['digest'] == '检测 / 响应'
    assert all('history' not in item for item in [*snapshot['knowledge'], *catalog])
    text = context_prompt(snapshot, 'web_engineer')
    assert '按钮使用圆角' in text and '主色使用暖橙' not in text and '反弹' not in text and '规' * 200 not in text
    assert f"- {long_rule['id']} v1「本项目」：项目长规范 — " in text
    assert f"- {target['id']} v1：碰撞设计 — 检测 / 响应（{len(target['content'])} 字）" in text
    assert '主色使用暖橙' in context_prompt(snapshot, 'artist')
    json.dumps(snapshot, ensure_ascii=False)
    # 单专家模式只冻结适用于该专家的知识，不让读不到的条目占用目录名额。
    solo = library.snapshot({'id': 'test', 'engine': 'web'}, '请实现碰撞', Settings(tmp_path / 'settings.json'), role='web_engineer')
    assert [item['id'] for item in solo['knowledge']] == [rule['id']]
    assert art_rule['id'] not in {item['id'] for item in solo['knowledge_catalog']}


def test_knowledge_tools_read_frozen_applicable_entries_within_budget(services):
    from ruojing.library import KNOWLEDGE_PAGE, KNOWLEDGE_READ_BUDGET
    from ruojing.runtime.tools import ToolContext, registry
    svc = services(lambda messages, tools: reply('已完成'))
    project = svc.storage.create_project('按需查阅', 'web', '2d')
    levels = svc.library.save('knowledge', KnowledgeInput(
        title='关卡数值', content='## 第一关\n' + '敌人' * 3000 + '\n## 第五关\nBOSS 血量 900\n' + '平台' * 3000,
        source='策划案', status='published'))
    art = svc.library.save('knowledge', KnowledgeInput(title='关卡配色', content='关卡使用暖色', source='美术规范',
                                                       status='published', roles=['artist']))
    rule = svc.library.save('knowledge', KnowledgeInput(title='项目约定', content='按钮使用圆角', source='用户要求',
                                                        status='published', project_id=project['id']))
    snapshot = svc.library.snapshot(project, '制作关卡', svc.settings)
    assert [item['id'] for item in snapshot['knowledge']] == [rule['id']]
    assert {item['id'] for item in snapshot['knowledge_catalog']} == {levels['id'], art['id']}
    svc.library.save('knowledge', KnowledgeInput(title='关卡数值', content='运行中修改', source='策划案', status='published',
                                                 expected_version=1), levels['id'])
    ctx = ToolContext(svc, project['id'], task_id='build', role='web_engineer', session_id='task:build')
    ctx.state.update(knowledge=snapshot['knowledge'], knowledge_catalog=snapshot['knowledge_catalog'], knowledge_reads=[])

    async def use(name, context=ctx, **args):
        return await registry.call(context, name, json.dumps(args), [name])

    async def main():
        for item_id in (art['id'], 'missing'):
            ok, output = await use('read_knowledge', knowledge_id=item_id)
            assert not ok and '不在本次任务的目录中' in output.text
        ok, output = await use('read_knowledge', knowledge_id=rule['id'])
        assert ok and '无需读取' in output.text
        ok, output = await use('search_knowledge', query='BOSS 血量')
        assert ok and output.text.startswith(f"- {levels['id']} v1「关卡数值」") and art['id'] not in output.text
        # 长文档按关注点节选，读到的是运行开始时冻结的版本。
        ok, output = await use('read_knowledge', knowledge_id=levels['id'], focus='BOSS 血量')
        assert ok and 'BOSS 血量 900' in output.text and '运行中修改' not in output.text and '按「BOSS 血量」节选' in output.text
        ok, output = await use('read_knowledge', knowledge_id=levels['id'])
        assert ok and f'续读请用 start={KNOWLEDGE_PAGE}' in output.text
        # 重复读取同一段不重复计入预算、不重复记录。
        assert (await use('read_knowledge', knowledge_id=levels['id']))[0]
        assert len(ctx.state['knowledge_reads']) == 2
        used, start = sum(item['chars'] for item in ctx.state['knowledge_reads']), 1
        while used + KNOWLEDGE_PAGE <= KNOWLEDGE_READ_BUDGET:
            assert (await use('read_knowledge', knowledge_id=levels['id'], start=start))[0]
            used, start = used + KNOWLEDGE_PAGE, start + 1
        ok, output = await use('read_knowledge', knowledge_id=levels['id'], start=start)
        assert not ok and f'剩余 {KNOWLEDGE_READ_BUDGET - used} 字' in output.text
        # 预算按专家会话计算；并行任务共享同一份读取记录。
        other = ToolContext(svc, project['id'], task_id='fix', role='web_engineer', session_id='task:fix', state=dict(ctx.state))
        assert (await use('read_knowledge', other, knowledge_id=levels['id'], start=start))[0]
    asyncio.run(main())
    reads = ctx.state['knowledge_reads']
    assert {(item['knowledge_id'], item['version'], item['role']) for item in reads} == {(levels['id'], 1, 'web_engineer')}
    assert reads[-1]['session_id'] == 'task:fix' and reads[0]['ranges'] != reads[1]['ranges']


def test_run_reads_knowledge_on_demand_and_records_survive_restart(services):
    def script(messages, tools):
        if tool_results(messages):
            return reply('已完成')
        return reply('', call('read_knowledge', knowledge_id=guide['id']))

    svc = services(script)
    pid = svc.storage.create_project('按需读取知识', 'web', '2d')['id']
    enable_shared_context(svc, pid)
    guide = svc.library.save('knowledge', KnowledgeInput(
        title='存档规范', content='# 存档规范\n## 存储\n写入 SAVE_SLOT_KEY 键\n## 版本\n存档带版本号',
        source='技术文档', status='published'))

    async def scenario():
        ready = asyncio.Event()
        original = svc.model.chat

        async def wait_after_read(messages, *args, **kwargs):
            if tool_results(messages):
                ready.set()
                await asyncio.Event().wait()
            return await original(messages, *args, **kwargs)

        svc.model.chat = wait_after_read
        team = Team(svc)
        run = team.start(pid, '制作存档功能', 'expert', 'web_engineer')
        await asyncio.wait_for(ready.wait(), 2)
        first = svc.model.requests[0]
        # 提示词只有目录，正文要读取才出现。
        assert f"- {guide['id']} v1：存档规范" in first['messages'][0]['content']
        assert 'SAVE_SLOT_KEY' not in first['messages'][0]['content']
        assert {'search_knowledge', 'read_knowledge'} <= set(first['tools'])
        await team.shutdown()
        assert run['status'] == 'interrupted'
        new_svc = services(script)
        restarted = Team(new_svc)
        await restarted.restore()
        await asyncio.gather(*list(restarted.active.values()))
        result = restarted.get(run['id'])
        assert result['status'] == 'completed', result['error']
        # 已完成的读取从日志回放，不再请求模型，记录也不重复。
        assert len(new_svc.model.requests) == 1
        assert 'SAVE_SLOT_KEY' in tool_results(new_svc.model.requests[0]['messages'])[0]
        assert [(item['knowledge_id'], item['role']) for item in result['knowledge_reads']] == [(guide['id'], 'web_engineer')]
        assert new_svc.storage.find_run(run['id'])['knowledge_reads'] == result['knowledge_reads']

    asyncio.run(scenario())


def test_legacy_knowledge_without_scope_applies_everywhere(tmp_path):
    (tmp_path / 'library.json').write_text(json.dumps({'skills': [], 'disabled_builtin': [], 'knowledge': [dict(
        id='kn_old', title='旧版碰撞文档', content='碰撞使用 AABB', source='旧文档', tags=[], project_id=None,
        status='published', version=1, created_at='2026-01-01T00:00:00', updated_at='2026-01-01T00:00:00', history=[])]}), 'utf-8')
    library = Library(tmp_path)
    assert library.knowledge()[0]['roles'] == [] and library.knowledge()[0]['engines'] == []
    snapshot = library.snapshot({'id': 'test', 'engine': 'godot'}, '实现碰撞', Settings(tmp_path / 'settings.json'))
    assert [item['id'] for item in snapshot['knowledge_catalog']] == ['kn_old']
    # 旧版运行快照里按需求截取的知识照旧整段渲染。
    legacy = {'knowledge': [dict(id='kn_old', title='旧版碰撞文档', version=1, source='旧文档', content='片段',
                                 truncated=True, passages=[{'start': 0, 'end': 2}])]}
    assert '片段\n（按本次需求检索的原文片段' in context_prompt(legacy, 'qa')


def test_model_test_uses_draft_and_keeps_secrets_private(tmp_path, monkeypatch):
    from ruojing.llm import ChatResult, OpenAICompatible
    async def fake_chat(self, messages, *args, **kwargs):
        assert self._config()['api_key'] == 'test-secret'
        assert self._config()['model'] == 'draft-model'
        return ChatResult(content='OK')
    monkeypatch.setattr(OpenAICompatible, 'chat', fake_chat)
    with client(tmp_path, monkeypatch) as http:
        http.put('/api/settings', json={'llm': {'base_url': 'https://example.test/v1', 'api_key': 'test-secret'}})
        result = http.post('/api/settings/model/test', json={'base_url': 'https://example.test/v1', 'api_key': '***', 'model': 'draft-model'})
        assert result.status_code == 200 and result.json()['ok']
        assert 'test-secret' not in result.text
        assert http.get('/api/settings').json()['llm']['model'] == 'qwen-plus'
        async def fail(*args, **kwargs):
            raise RuntimeError('private provider response test-secret')
        monkeypatch.setattr(OpenAICompatible, 'chat', fail)
        result = http.post('/api/settings/model/test', json={'base_url': 'https://example.test/v1', 'api_key': '***', 'model': 'draft-model'})
        assert result.status_code == 400 and 'test-secret' not in result.text


@pytest.mark.parametrize('target,status', [
    ('https://saved.example.test/v1', 200),
    ('https://saved.example.test/v1/', 200),
    ('https://different.example.test/v1', 422),
    ('https://saved.example.test/another-service', 422),
])
def test_model_test_only_reuses_masked_key_for_its_saved_endpoint(tmp_path, monkeypatch, target, status):
    from ruojing.llm import ChatResult, OpenAICompatible
    called = []
    async def fake_chat(self, *args, **kwargs):
        called.append(self._config()['base_url'])
        assert self._config()['api_key'] == 'saved-private-key'
        return ChatResult(content='OK')
    monkeypatch.setattr(OpenAICompatible, 'chat', fake_chat)
    with client(tmp_path, monkeypatch) as http:
        http.put('/api/settings', json={'llm': {'base_url': 'https://saved.example.test/v1/', 'api_key': 'saved-private-key'}})
        before = (tmp_path / 'settings.json').read_bytes()
        response = http.post('/api/settings/model/test', json={'base_url': target, 'api_key': '***', 'model': 'draft-model'})
        assert response.status_code == status
        assert called == ([target] if status == 200 else [])
        assert 'saved-private-key' not in response.text
        if status == 422:
            assert '重新填写' in response.json()['detail']
        assert (tmp_path / 'settings.json').read_bytes() == before


def test_expert_model_test_reuses_only_the_matching_role_connection_key(tmp_path, monkeypatch):
    from ruojing.llm import ChatResult, OpenAICompatible
    called = []

    async def fake_chat(self, *args, **kwargs):
        called.append(self._config())
        return ChatResult(content='OK')

    monkeypatch.setattr(OpenAICompatible, 'chat', fake_chat)
    with client(tmp_path, monkeypatch) as http:
        http.put('/api/settings', json={'llm': {'expert_connections': [
            {'role': 'web_engineer', 'base_url': 'https://expert.example.test/v1',
             'api_key': 'expert-private-key', 'model': 'expert-model'}]}})
        before = (tmp_path / 'settings.json').read_bytes()
        response = http.post('/api/settings/model/test', json={
            'role': 'web_engineer', 'base_url': 'https://expert.example.test/v1/',
            'api_key': '***', 'model': 'draft-model'})
        assert response.status_code == 200 and response.json()['model'] == 'draft-model'
        assert called[0]['api_key'] == 'expert-private-key'
        assert called[0]['base_url'] == 'https://expert.example.test/v1/'
        assert 'expert-private-key' not in response.text
        assert (tmp_path / 'settings.json').read_bytes() == before

        response = http.post('/api/settings/model/test', json={
            'role': 'qa', 'base_url': 'https://expert.example.test/v1',
            'api_key': '***', 'model': 'draft-model'})
        assert response.status_code == 422
        assert len(called) == 1


def test_restore_knowledge_appends_version_and_rejects_stale_edits(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        original = dict(title='碰撞规范', content='使用圆形碰撞体', source='游戏设计文档', status='published', tags=['物理'])
        item = http.post('/api/knowledge', json=original).json()
        endpoint = f"/api/knowledge/{item['id']}"
        changed = http.put(endpoint, json={**original, 'content': '改用矩形碰撞体', 'expected_version': 1}).json()
        assert changed['version'] == 2
        assert http.post(f'{endpoint}/restore', json={'version': 1, 'expected_version': 1}).status_code == 409
        restored = http.post(f'{endpoint}/restore', json={'version': 1, 'expected_version': 2}).json()
        assert restored['version'] == 3 and restored['content'] == original['content']
        assert restored['status'] == 'published' and restored['tags'] == ['物理']
        assert [entry['version'] for entry in restored['history']] == [1, 2]
        assert restored['history'][1]['content'] == changed['content']
        assert http.post(f'{endpoint}/restore', json={'version': 999, 'expected_version': 3}).status_code == 422
        assert http.post('/api/knowledge/missing/restore', json={'version': 1, 'expected_version': 1}).status_code == 404
    stored = Library(tmp_path).knowledge()[0]
    assert stored['version'] == 3 and stored['content'] == original['content']


def test_restore_rechecks_deleted_project_scope(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        project = http.post('/api/projects', json={'name': '临时项目', 'engine': 'web', 'dimension': '2d'}).json()
        original = dict(title='项目规范', content='仅供此项目使用', project_id=project['id'])
        item = http.post('/api/knowledge', json=original).json()
        endpoint = f"/api/knowledge/{item['id']}"
        http.put(endpoint, json={**original, 'project_id': None, 'expected_version': 1})
        assert http.delete(f"/api/projects/{project['id']}").status_code == 200
        assert http.post(f'{endpoint}/restore', json={'version': 1, 'expected_version': 2}).status_code == 422
        assert http.get('/api/knowledge').json()[0]['version'] == 2


def test_context_preview_matches_execution_rules_without_starting_a_run(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        project = http.post('/api/projects', json={'name': '像素游戏', 'engine': 'web', 'dimension': '2d'}).json()
        enable_shared_context(http.app.state.services, project['id'])
        other = http.post('/api/projects', json={'name': '另一个项目', 'engine': 'web', 'dimension': '2d'}).json()
        http.put('/api/settings', json={'llm': {'api_key': 'private-test-key'}, 'memory': {'items': [
            {'id': 'active', 'text': '界面使用中文'}, {'id': 'disabled', 'text': '此记忆已暂停', 'enabled': False}]}})
        http.patch('/api/skills/web-game', json={'enabled': False})
        knowledge = http.post('/api/knowledge', json=dict(title='像素规范', content='32 像素网格', source='美术手册',
                                                         status='published', project_id=project['id'])).json()
        http.post('/api/knowledge', json=dict(title='草稿', content='未审核'))
        http.post('/api/knowledge', json=dict(title='另一项目', content='不可引用', source='文档',
                                             status='published', project_id=other['id']))
        response = http.post('/api/context/preview', json={'project_id': project['id'], 'prompt': '制作像素游戏'})
        assert response.status_code == 200
        preview = response.json()
        assert [item['id'] for item in preview['knowledge']] == [knowledge['id']]
        assert [item['id'] for item in preview['memories']] == ['active']
        assert all(item['id'] not in {'web-game', 'godot-game'} for item in preview['skills'])
        expected = http.app.state.services.context_snapshot(project, '制作像素游戏')
        expected['project_memories'] = http.app.state.services.storage.memory.retrieve(project['id'], '制作像素游戏')
        assert {key: value for key, value in preview.items() if key != 'captured_at'} == {
            key: value for key, value in expected.items() if key != 'captured_at'}
        assert not http.app.state.team.runs and 'private-test-key' not in response.text
        assert http.post('/api/context/preview', json={'project_id': 'missing', 'prompt': '制作游戏'}).status_code == 404
        assert http.post('/api/context/preview', json={'project_id': project['id'], 'prompt': '   '}).status_code == 422


def test_quoted_engine_paths_and_masked_memories_do_not_mutate_settings(tmp_path):
    settings = Settings(tmp_path / 'settings.json')
    public = settings.update({'engines': {'blender_path': '  "C:\\Program Files\\Blender\\blender.exe"  '},
                              'memory': {'items': [{'id': 'one', 'text': '使用中文'}]}})
    assert public['engines']['blender_path'] == 'C:\\Program Files\\Blender\\blender.exe'
    public['memory']['items'][0]['text'] = '修改响应副本'
    public['memory']['items'].append({'id': 'two', 'text': '追加响应副本'})
    assert settings.get('memory.items') == [{'id': 'one', 'text': '使用中文', 'enabled': True}]
    assert Settings(tmp_path / 'settings.json').get('engines.blender_path') == public['engines']['blender_path']


def test_context_preview_excludes_unrelated_global_knowledge_but_keeps_project_rules(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        project = http.post('/api/projects', json={'name': '游戏', 'engine': 'web', 'dimension': '2d'}).json()
        http.post('/api/knowledge', json=dict(title='食谱', content='使用番茄炒蛋', source='食谱文档', status='published'))
        project_rule = http.post('/api/knowledge', json=dict(title='项目约定', content='所有按钮使用圆角',
            source='用户要求', status='published', project_id=project['id'])).json()
        global_preview = http.post('/api/context/preview', json={'project_id': None, 'prompt': '请增加跳跃高度'}).json()
        assert global_preview['knowledge'] == [] and global_preview['knowledge_catalog'] == []
        assert global_preview['omitted_knowledge'] == 0
        project_preview = http.post('/api/context/preview', json={'project_id': project['id'], 'prompt': '请增加跳跃高度'}).json()
        assert [item['id'] for item in project_preview['knowledge']] == [project_rule['id']]


def test_settings_defaults_and_export_preserve_credentials_on_roundtrip(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        http.put('/api/settings', json={'llm': {'api_key': 'llm-private-test', 'model': 'custom-model'},
                                       'image': {'openai': {'api_key': 'image-private-test'}},
                                       'memory': {'items': [{'id': 'one', 'text': '中文界面'}]}})
        defaults = http.get('/api/settings/defaults').json()
        assert defaults['llm']['api_key'] == '' and defaults['llm']['model'] == 'qwen-plus'
        assert defaults['memory']['items'] == []
        exported = http.get('/api/settings/export')
        assert exported.status_code == 200
        assert 'api_key' not in exported.text and 'private-test' not in exported.text
        assert exported.json()['memory']['items'][0]['text'] == '中文界面'
        assert http.put('/api/settings', json=exported.json()).status_code == 200
        settings = http.app.state.services.settings
        assert settings.get('llm.api_key') == 'llm-private-test'
        assert settings.get('image.openai.api_key') == 'image-private-test'
        assert settings.get('llm.model') == 'custom-model'
