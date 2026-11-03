import asyncio
import json
import re

import pytest

from conftest import reply
from test_api import client
from ruojing.capabilities import ENGINE_IDS, ROLE_IDS
from ruojing.library import Library, context_prompt
from ruojing.skillpacks import REFERENCE_BUDGET, REFERENCE_PAGE, ROOT, pack_skills, read_reference


def test_bundled_pack_is_complete_attributed_and_adapted():
    pack = ROOT / 'awesome_gamedev'
    manifest = json.loads((pack / 'pack.json').read_text('utf-8'))
    # Apache-2.0 再分发：随附许可证全文与上游 NOTICE。
    assert 'Apache License' in (pack / 'LICENSE').read_text('utf-8')
    assert 'awesome-gamedev-agent-skills' in (pack / 'NOTICE').read_text('utf-8')
    all_skills = pack_skills()
    assert len({item['id'] for item in all_skills}) == len(all_skills)
    skills = [item for item in all_skills if item['pack']['id'] == manifest['id']]
    assert len(skills) == len(manifest['skills']) == 52
    assert len({item['id'] for item in skills}) == len(skills)
    for item in skills:
        assert item['id'].startswith('gamedev-') and item['pack']['license'] == 'Apache-2.0'
        assert set(item['roles']) <= ROLE_IDS and set(item['engines']) <= ENGINE_IDS
        assert 1 <= len(item['name']) <= 80 and 1 <= len(item['description']) <= 300
        assert re.search(r'[一-鿿]', item['name'] + item['description'])
        # 去掉上游英文 frontmatter，正文前附加若境使用约定。
        assert item['instructions'].startswith('> 本 Skill 来自 awesome-gamedev-agent-skills') and '\n---\nname:' not in item['instructions']
        # 正文引用的资料都随包提供，并在使用约定中列出读取方式。
        cited = set(re.findall(r'(?<![\w-])(?:references|assets)/[\w.-]+\.(?:md|json)', item['instructions']))
        assert cited <= set(item['references']) | {'assets/player-idle.png'}
        for path in item['references']:
            assert f'`{path}`' in item['instructions'] and read_reference(item, path)
    by_id = {item['id']: item for item in skills}
    # 与若境引擎规范冲突的技能不收录；收录的附带对应引擎的适配说明。
    for excluded in ('gamedev-router', 'gamedev-phaser-core', 'gamedev-unreal-blueprints', 'gamedev-unity-input-system', 'gamedev-pygame-core'):
        assert excluded not in by_id
    assert '旧输入系统' in by_id['gamedev-unity-physics']['instructions']
    assert '只写 C++ 与 ini' in by_id['gamedev-unreal-cpp-gameplay']['instructions']
    assert by_id['gamedev-godot-physics']['engines'] == ['godot']


def test_reference_reads_are_limited_to_listed_files():
    item = next(item for item in pack_skills() if item['references'])
    for path in ('../../../../pack.json', 'SKILL.md', item['references'][0].replace('/', '\\')):
        with pytest.raises(ValueError):
            read_reference(item, path)
    with pytest.raises(ValueError):
        read_reference({**item, 'references': ['../../pack.json']}, '../../pack.json')


def test_pack_skills_default_off_toggle_in_batches_and_persist(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        items = http.get('/api/skills').json()
        packs = [item for item in items if item.get('pack')]
        assert len(packs) == 58 and not any(item['enabled'] for item in packs)
        assert {item['activation'] for item in packs} == {'on_demand'} and all(item['builtin'] for item in packs)
        assert http.patch('/api/skills/gamedev-platformer', json={'enabled': True}).json()['enabled'] is True
        godot = [item['id'] for item in packs if item['category'] == 'godot']
        changed = http.patch('/api/skills', json={'ids': godot, 'enabled': True}).json()
        assert {item['id'] for item in changed} == set(godot) and all(item['enabled'] for item in changed)
        assert http.patch('/api/skills', json={'ids': ['web-game'], 'enabled': False}).status_code == 422
        assert http.patch('/api/skills', json={'ids': [], 'enabled': True}).status_code == 422
        assert http.delete('/api/skills/gamedev-platformer?version=1').status_code == 404
        assert http.patch('/api/skills', json={'ids': godot[:2], 'enabled': False}).status_code == 200
    enabled = {item['id'] for item in Library(tmp_path).skills() if item.get('pack') and item['enabled']}
    assert enabled == {'gamedev-platformer', *godot[2:]}


def test_enabled_pack_skills_join_the_catalog_for_matching_engine_and_role(services):
    svc = services(lambda messages, tools: reply('已完成'))
    web = svc.storage.create_project('网页跳跃', 'web', '2d')
    godot = svc.storage.create_project('Godot 跳跃', 'godot', '2d')
    assert not any(item['id'].startswith('gamedev-') for item in svc.library.snapshot(web, '跳跃', svc.settings)['skill_catalog'])
    svc.library.toggle_pack_skills(['gamedev-platformer', 'gamedev-godot-2d-movement', 'gamedev-create-game-assets'], True)
    catalog = {item['id'] for item in svc.library.snapshot(web, '横版平台跳跃', svc.settings)['skill_catalog']}
    assert {'gamedev-platformer', 'gamedev-create-game-assets'} <= catalog and 'gamedev-godot-2d-movement' not in catalog
    snapshot = svc.library.snapshot(godot, '横版平台跳跃', svc.settings)
    assert 'gamedev-godot-2d-movement' in {item['id'] for item in snapshot['skill_catalog']}
    assert 'gamedev-godot-2d-movement' in context_prompt(snapshot, 'godot_engineer')
    assert 'gamedev-godot-2d-movement' not in context_prompt(snapshot, 'artist')
    assert 'gamedev-create-game-assets' in context_prompt(snapshot, 'artist')


def test_use_skill_reads_references_with_paging_and_budget(services):
    from ruojing.runtime.tools import ToolContext, registry
    svc = services(lambda messages, tools: reply('已完成'))
    project = svc.storage.create_project('行为树', 'web', '2d')
    svc.library.toggle_pack_skills(['gamedev-ai-behavior-trees-utility-ai', 'gamedev-platformer'], True)
    snapshot = svc.library.snapshot(project, '敌人行为树', svc.settings)
    skill = next(item for item in snapshot['skill_catalog'] if item['id'] == 'gamedev-ai-behavior-trees-utility-ai')
    ctx = ToolContext(svc, project['id'], run_id=None, task_id='build', role='web_engineer', session_id='task:build')
    ctx.state.update(skills=snapshot['skills'], skill_catalog=snapshot['skill_catalog'], skill_loads=[], skill_reference_reads=[])

    async def use(**args):
        return await registry.call(ctx, 'use_skill', json.dumps(args), ['use_skill'])

    async def main():
        ok, output = await use(skill_id=skill['id'])
        assert ok and 'references/behavior-tree-core.md' in output.text
        ok, output = await use(skill_id=skill['id'], reference='references/behavior-tree-core.md')
        full = read_reference(skill, 'references/behavior-tree-core.md')
        assert ok and full[:200] in output.text and f'offset 设为 {REFERENCE_PAGE}' in output.text
        ok, output = await use(skill_id=skill['id'], reference='references/behavior-tree-core.md', offset=REFERENCE_PAGE)
        assert ok and full[-200:] in output.text and 'offset 设为' not in output.text
        # 重复读取同一页不重复计入。
        assert (await use(skill_id=skill['id'], reference='references/behavior-tree-core.md'))[0]
        ok, output = await use(skill_id=skill['id'], reference='../pack.json')
        assert not ok and '没有这份资料' in output.text
        ok, output = await use(skill_id='gamedev-platformer', reference='references/behavior-tree-core.md')
        assert not ok and '没有这份资料' in output.text
        ok, output = await use(skill_id='gamedev-godot-physics', reference='references/bodies-and-queries.md')
        assert not ok and '不在本次任务的目录中' in output.text
        ok, output = await use(skill_id=skill['id'], reference='references/behavior-tree-core.md', offset=10 ** 6)
        assert not ok and '超出资料长度' in output.text
        for path in ('references/utility-ai-system.md', 'references/practical-examples.md'):
            await use(skill_id=skill['id'], reference=path)
        ok, output = await use(skill_id=skill['id'], reference='references/best-practices-and-pitfalls.md')
        assert not ok and '接近上限' in output.text
    asyncio.run(main())
    assert sum(item['chars'] for item in ctx.state['skill_reference_reads']) <= REFERENCE_BUDGET


@pytest.mark.parametrize('skill_id,reference,heading', [
    ('gamedev-threejs-gltf-loading', 'references/loaders-and-animation.md', 'three.js glTF Loading'),
    ('studio-story-readiness', 'references/handoff-checklist.md', '任务就绪与交接'),
])
def test_explicitly_selected_pack_skill_is_pinned_and_its_references_stay_readable(services, skill_id, reference, heading):
    from conftest import call, tool_results
    from ruojing.runtime.team import Team

    def script(messages, tools):
        if not tool_results(messages):
            return reply('', call('use_skill', skill_id=skill_id, reference=reference))
        return reply('已完成')
    svc = services(script)
    project = svc.storage.create_project('模型展示', 'web', '3d')
    with pytest.raises(ValueError, match='已停用'):
        svc.library.snapshot(project, '加载模型', svc.settings, skill_ids=[skill_id])
    svc.library.toggle_skill(skill_id, True)

    async def main():
        team = Team(svc)
        run = team.start(project['id'], '加载并播放角色模型动画', 'expert', 'web_engineer', skill_ids=[skill_id])
        await team.active[run['id']]
        return run
    run = asyncio.run(main())
    assert run['status'] == 'completed'
    assert [item['id'] for item in run['context']['skills']] == [skill_id]
    first = svc.model.requests[0]
    assert f'# {heading}' in first['messages'][0]['content'] and 'use_skill' in first['tools']
    assert '## Skill 资料' in tool_results(svc.model.requests[1]['messages'])[0]
    assert [(item['skill_id'], item['path']) for item in run['skill_reference_reads']] == [
        (skill_id, reference)]
    assert svc.storage.find_run(run['id'])['skill_reference_reads'] == run['skill_reference_reads']


def test_studio_pack_has_portable_attributed_content_and_readable_references():
    pack = ROOT / 'game_studios'
    manifest = json.loads((pack / 'pack.json').read_text('utf-8'))
    assert 'Copyright (c) 2026 Donchitos' in (pack / 'LICENSE').read_text('utf-8')
    assert manifest['homepage'] in (pack / 'NOTICE').read_text('utf-8')
    skills = [item for item in pack_skills() if item['pack']['id'] == manifest['id']]
    assert len(skills) == len(manifest['skills']) == 6
    for item, entry in zip(skills, manifest['skills']):
        assert item['pack']['license'] == 'MIT' and item['id'].startswith('studio-')
        assert entry['source'] in item['instructions']
        assert set(item['roles']) <= ROLE_IDS and set(item['engines']) <= ENGINE_IDS
        assert 1 <= len(item['instructions']) <= 8000  # Can be copied into a custom Skill.
        assert not any(marker in item['instructions'] for marker in ('${CLAUDE_SKILL_DIR}', '$ARGUMENTS', 'AskUserQuestion', 'yaml-helper.sh'))
        cited = set(re.findall(r'references/[\w.-]+\.md', item['instructions']))
        assert cited == set(item['references'])
        for path in item['references']:
            assert read_reference(item, path)


def test_studio_batch_activation_is_independent_and_role_filtered(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        items = http.get('/api/skills').json()
        studio_ids = [item['id'] for item in items if item.get('pack', {}).get('id') == 'claude-code-game-studios']
        assert len(studio_ids) == 6
        http.patch('/api/skills/gamedev-platformer', json={'enabled': True}).raise_for_status()
        response = http.patch('/api/skills', json={'ids': studio_ids, 'enabled': True})
        response.raise_for_status()
        assert {item['id'] for item in response.json()} == set(studio_ids)
        assert all(item['enabled'] and item['activation'] == 'on_demand' for item in response.json())

    library = Library(tmp_path)
    project = dict(engine='web', id='isolated-studio-catalog')
    snapshot = library.snapshot(project, '制作最小可玩切片', {})
    assert 'studio-production-brief' in context_prompt(snapshot, 'producer')
    assert 'studio-production-brief' not in context_prompt(snapshot, 'artist')
    assert 'studio-story-readiness' in context_prompt(snapshot, 'artist')
    before = context_prompt(snapshot, 'producer')
    library.toggle_pack_skills(studio_ids, False)
    assert context_prompt(snapshot, 'producer') == before  # Existing run snapshots stay frozen.
    fresh = library.snapshot(project, '制作最小可玩切片', {})
    assert not any(item['id'].startswith('studio-') for item in fresh['skill_catalog'])
    assert {item['id'] for item in library.skills() if item.get('pack') and item['enabled']} == {'gamedev-platformer'}
