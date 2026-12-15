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
    assert len(skills) == len(manifest['skills']) == 75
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
    # 移植或交接方法提供中文执行步骤，上游原文能按路径分页读取。
    for entry in manifest['skills']:
        if 'steps' in entry:
            item = by_id['gamedev-' + entry['path'].split('/')[-1]]
            assert all(step in item['instructions'] for step in entry['steps'])
            assert read_reference(item, 'SKILL.md').startswith('---')
    assert {role for item in skills for role in item['roles']} == ROLE_IDS
    assert by_id['gamedev-bevy-ecs']['engines'] == ['aot']
    assert by_id['gamedev-unreal-blueprints']['engines'] == ['unreal']
    assert '旧输入系统' in by_id['gamedev-unity-physics']['instructions']
    assert '只写 C++ 与 ini' in by_id['gamedev-unreal-cpp-gameplay']['instructions']
    assert by_id['gamedev-godot-physics']['engines'] == ['godot']
    # 近战多角色同屏命中频繁，按角色定格的说明以若境补充形式给出，不改上游正文。
    assert '各自的定格计时器' in by_id['gamedev-game-feel']['instructions']


def test_game_methods_reach_every_supported_expert_and_engine(services, record_testsuite_property):
    from ruojing import codex_market
    from ruojing.runtime.agent import Agent
    from ruojing.runtime.tools import ToolContext, registry

    svc = services(lambda *_: pytest.fail('目录与资料读取不应调用模型'))
    svc.library.toggle_pack_skills([item['id'] for item in pack_skills()], True)
    codex_market.install(svc.library, 'game-studio')
    methods = svc.library.skills()
    projects = {engine: svc.storage.create_project('方法目录', engine, svc.engines[engine].dimensions[0])
                for engine in ENGINE_IDS}

    async def check_method(item, role, engine):
        project = projects[engine]
        snapshot = svc.library.snapshot(project, item['id'], {}, role=role.id)
        scope = (item['id'], role.id, engine)
        if item['activation'] == 'always':
            assert item['instructions'] in context_prompt(snapshot, role.id), scope
            return
        assert item['id'] in {skill['id'] for skill in snapshot['skill_catalog']}, scope
        ctx = ToolContext(svc, project['id'], role=role.id, task_id='method', session_id='method', state=snapshot)
        agent = Agent(role, svc.model, registry, ctx, system=role.prompt)
        ok, result = await registry.call(ctx, 'use_skill', {'skill_id': item['id']}, agent.allowed_tools)
        assert ok and item['instructions'] in result.text, scope
        if item.get('pack') and 'SKILL.md' in item['references']:
            ok, result = await registry.call(ctx, 'use_skill', {'skill_id': item['id'], 'reference': 'SKILL.md'}, agent.allowed_tools)
            assert ok and read_reference(item, 'SKILL.md')[:200] in result.text, scope

    async def check_all():
        combinations = 0
        for item in methods:
            for identity in item['roles'] or svc.roles:
                role = svc.roles[identity]
                engines = (set(item['engines']) or ENGINE_IDS) & (set(role.engines) or ENGINE_IDS)
                assert engines, (item['id'], identity)
                for engine in sorted(engines):
                    await check_method(item, role, engine)
                    combinations += 1
        return combinations

    record_testsuite_property('game_methods', len(methods))
    record_testsuite_property('verified_skill_role_engine_combinations', asyncio.run(check_all()))


def test_web_skill_addons_are_vendored_or_marked_unavailable():
    """技能正文引用的 three.js 扩展要么随工程离线提供，要么在若境补充中写明未本地化。"""
    from ruojing.engines.web import three_runtime_paths

    vendored = {path.removeprefix('addons/') for path in three_runtime_paths() if path.startswith('addons/')}
    web_skills = [item for item in pack_skills() if item['pack']['id'] == 'awesome-gamedev' and 'web' in item['engines']]
    assert web_skills
    for item in web_skills:
        text = item['instructions'] + ''.join(read_reference(item, path) for path in item['references'])
        notes = item['instructions'].split('\n\n', 1)[0]
        for addon in sorted(set(re.findall(r"three/addons/([\w/.]+\.js)", text))):
            if addon in vendored:
                continue
            # DRACOLoader → DRACO，meshopt_decoder.module → meshopt，与补充说明中的写法对应。
            token = re.split(r'[_.]', addon.rsplit('/', 1)[-1])[0].removesuffix('Loader')
            assert token.lower() in notes.lower(), f"{item['id']} 引用的 {addon} 既未本地化也未在若境补充中说明"
    # 正文推荐的克隆与环境光扩展已随 3D 工程提供，补充说明不再称其缺失。
    assert {'utils/SkeletonUtils.js', 'environments/RoomEnvironment.js'} <= vendored
    lighting = next(item for item in web_skills if item['id'] == 'gamedev-threejs-materials-lighting')
    assert 'RoomEnvironment 等扩展未本地化' not in lighting['instructions']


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
        assert {item['id'] for item in packs} == {item['id'] for item in pack_skills()}
        assert not any(item['enabled'] for item in packs)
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
    ('studio-vertical-slice', 'references/first-build-check.md', '最小可玩切片'),
    ('craft-action-combat', 'references/hit-and-defense.md', '动作战斗循环'),
    ('craft-action-combat', 'references/rig-integration.md', '动作战斗循环'),
    ('craft-hud-input-flow', 'references/keyboard-recovery.md', 'HUD、焦点与误触恢复'),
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
    assert len(skills) == len(manifest['skills']) == 8
    assert manifest['upstream_version'] == '1.3.0' and '1.3.0' in (pack / 'NOTICE').read_text('utf-8')
    for item, entry in zip(skills, manifest['skills']):
        assert item['pack']['license'] == 'MIT' and item['id'].startswith('studio-')
        assert item['category_label'] == manifest['categories'][item['category']]
        assert 1 <= len(item['name']) <= 80 and 1 <= len(item['description']) <= 300
        assert entry['source'] in item['instructions']
        assert set(item['roles']) <= ROLE_IDS and set(item['engines']) <= ENGINE_IDS
        assert 1 <= len(item['instructions']) <= 8000  # Can be copied into a custom Skill.
        assert not any(marker in item['instructions'] for marker in ('${CLAUDE_SKILL_DIR}', '$ARGUMENTS', 'AskUserQuestion', 'yaml-helper.sh'))
        cited = set(re.findall(r'references/[\w.-]+\.md', item['instructions']))
        assert cited == set(item['references'])
        for path in item['references']:
            assert read_reference(item, path)


def test_studio_genre_card_lists_exactly_the_bundled_sheets_and_their_sources_resolve():
    folder = ROOT / 'game_studios' / 'skills' / 'concept' / 'genre-card'
    skill = next(item for item in pack_skills() if item['id'] == 'studio-genre-card')
    # 正文的品类对照表与随包的品类表一一对应，专家不会被指向不存在的资料。
    listed = set(re.findall(r'^\| ([a-z][a-z-]+) \|', (folder / 'SKILL.md').read_text('utf-8'), re.M))
    sheets = {path.removeprefix('references/').removesuffix('.md') for path in skill['references']} - {'mashups'}
    assert listed == sheets and len(sheets) == 20
    assert 'references/mashups.md' in skill['references']
    # 品类表保持上游英文原文；出处编号能在随包的 sources.md 中查到，该文件不作为可读资料。
    sources = (folder / 'sources.md').read_text('utf-8')
    assert not any('sources' in path for path in skill['references'])
    for name in sorted(sheets):
        text = read_reference(skill, f'references/{name}.md')
        assert text.splitlines()[0] == f'# Chipset: {name}' and '## Choices that shape the pitch' in text
        assert len(text) <= REFERENCE_PAGE  # 一张表一页读完。
        assert all(f'**{key}**' in sources for key in re.findall(r'\[[a-z0-9-]+-\d+\]', text))
    notice = (ROOT / 'game_studios' / 'NOTICE').read_text('utf-8')
    assert 'Verbatim upstream files' in notice and 'hypothesis' in notice


def test_planner_reads_two_genre_sheets_and_the_mashup_rules_within_the_reference_budget(services):
    from ruojing.runtime.tools import ToolContext, registry
    svc = services(lambda messages, tools: reply('已完成'))
    project = svc.storage.create_project('塔防卡牌', 'web', '2d')
    svc.library.toggle_pack_skills(['studio-genre-card'], True)
    snapshot = svc.library.snapshot(project, '做一个塔防加卡牌构筑的游戏', svc.settings)
    skill = next(item for item in snapshot['skill_catalog'] if item['id'] == 'studio-genre-card')

    def context(role):
        ctx = ToolContext(svc, project['id'], run_id=None, task_id='plan', role=role, session_id=f'task:{role}')
        ctx.state.update(skills=snapshot['skills'], skill_catalog=snapshot['skill_catalog'], skill_loads=[], skill_reference_reads=[])
        return ctx

    async def use(ctx, **args):
        return await registry.call(ctx, 'use_skill', json.dumps(args), ['use_skill'])

    async def main():
        producer = context('producer')
        ok, output = await use(producer, skill_id=skill['id'])
        assert ok and '# 品类决策卡' in output.text and '正文为适配若境的中文改编' in output.text
        for name in ('tower-defense', 'roguelike-deckbuilder'):
            ok, output = await use(producer, skill_id=skill['id'], reference=f'references/{name}.md')
            assert ok and f'# Chipset: {name}' in output.text and 'offset 设为' not in output.text
        ok, output = await use(producer, skill_id=skill['id'], reference='references/mashups.md')
        assert ok and f'offset 设为 {REFERENCE_PAGE}' in output.text
        ok, output = await use(producer, skill_id=skill['id'], reference='references/mashups.md', offset=REFERENCE_PAGE)
        assert ok and 'offset 设为' not in output.text
        assert sum(item['chars'] for item in producer.state['skill_reference_reads']) <= REFERENCE_BUDGET
        ok, output = await use(producer, skill_id=skill['id'], reference='sources.md')
        assert not ok and '没有这份资料' in output.text
        # 品类决策只交给规划与策划岗位，工程与美术不会看到或读到它。
        ok, output = await use(context('web_engineer'), skill_id=skill['id'], reference='references/tower-defense.md')
        assert not ok and '不在本次任务的目录中' in output.text
    asyncio.run(main())
    assert 'studio-genre-card' in context_prompt(snapshot, 'designer')
    assert 'studio-genre-card' not in context_prompt(snapshot, 'artist')


def test_craft_pack_is_original_attributed_and_readable():
    pack = ROOT / 'ruojing_craft'
    manifest = json.loads((pack / 'pack.json').read_text('utf-8'))
    # 若境原创：随若境自身的 Apache-2.0 分发，不附带第三方 LICENSE；
    # NOTICE 记录只参考过 guizang-game-skill 的设计，未复制其文字、代码或资产。
    notice = (pack / 'NOTICE').read_text('utf-8')
    assert 'not copies or translations' in notice and 'AGPL-3.0' in notice
    skills = [item for item in pack_skills() if item['pack']['id'] == manifest['id']]
    assert {item['upstream'] for item in skills} == {str(path.parent.relative_to(pack).as_posix())
                                                      for path in (pack / 'skills').rglob('SKILL.md')}
    for item in skills:
        assert item['pack']['original'] is True and item['pack']['license'] == 'Apache-2.0'
        assert item['id'].startswith('craft-')
        assert item['category_label'] == manifest['categories'][item['category']]
        assert item['instructions'].startswith('> 本 Skill 是若境原创的制作方法') and '来自' not in item['instructions'].split('\n', 1)[0]
        if item['id'] == 'craft-action-combat':
            assert '数值是调参起点' in item['instructions']
        assert set(item['roles']) <= ROLE_IDS and set(item['engines']) <= ENGINE_IDS
        assert 1 <= len(item['name']) <= 80 and 1 <= len(item['description']) <= 300
        assert len(item['instructions']) <= 8000  # Can be copied into a custom Skill.
        body = (pack / item['upstream'] / 'SKILL.md').read_text('utf-8')
        cited = set(re.findall(r'(?:references|assets)/[\w.-]+\.(?:md|json|js)\b', body))
        assert cited, item['id']
        assert cited == set(item['references'])
        for path in item['references']:
            assert read_reference(item, path)


@pytest.mark.parametrize('skill_id, role, prompt, reference', [
    ('gamedev-platformer', 'dsl_engineer', '在横版平台关卡调短按与长按的跳高', 'references/feel-tuning.md'),
    ('craft-first-room', 'architect', '用白盒做温室首关', 'references/blockout-route.md'),
    ('craft-jump-feel', 'motion_designer', '调一次起跳的到顶时间与落点', 'references/jump-lab.md'),
    ('craft-puzzle-clues', 'designer', '让光束谜题的错解给出线索', 'references/inference-map.md'),
    ('craft-choice-payoff', 'dsl_engineer', '为两个渡船抉择在同一场景兑现后果', 'references/branch-ledger.md'),
    ('craft-economy-pacing', 'systems_designer', '比较首购与扩容的回本回合', 'references/upgrade-ledger.md'),
    ('craft-first-room', 'level_designer', '白盒验证岔口视距与错路恢复', 'references/blockout-route.md'),
    ('craft-choice-payoff', 'narrative_designer', '验证确认、取消和返场后的分支回响', 'references/branch-ledger.md'),
    ('craft-hud-input-flow', 'ux_designer', '让工坊取消后回到原焦点', 'references/keyboard-recovery.md'),
    ('craft-event-mix', 'sound_designer', '给装船配乐换状态并设计同组确认音', 'references/ferry-score.md'),
    ('craft-keyframe-readability', 'artist', '交接船工精灵与按钮的锚点', 'references/harbor-sprite-family.md'),
    ('craft-anime-stylized-art', 'artist', '确定二次元科幻箱庭的视觉基调与色板', 'references/style-directions.md'),
    ('craft-anime-stylized-art', 'modeler', '按二次元剪影与布线标准交付主角模型', 'references/character-asset-spec.md'),
    ('craft-choice-payoff', 'narrative_designer', '写船工第一次装货的引导', 'references/dockhand-copy.md'),
    ('craft-fun-diagnosis', 'designer', '诊断同一路线为何重复无聊', 'references/fork-card.md'),
    ('craft-first-minute', 'ux_designer', '复盘首局黄金 60 秒的误触', 'references/minute-log.md'),
    ('craft-style-audit', 'artist', '排查夜景浮标白边的风格偏差', 'references/style-pairs.md'),
    ('craft-visual-staging', 'motion_designer', '编排落桥演出及跳过后的镜头', 'references/beat-sheet.md'),
    ('craft-adaptive-balance', 'systems_designer', '演算三次失败后的动态难度冷却', 'assets/assist-step.js'),
    ('craft-finish-pass', 'architect', '排查重开后的旧回调残留', 'references/seam-check.md'),
    ('craft-low-poly-prop', 'modeler', '核查静态系缆桩的交付规格', 'references/mooring-check.md'),
    ('craft-web-3d-production', 'modeler', '复核台灯铰链和烘焙残影', 'references/desk-lamp-review.md'),
    ('craft-web-3d-production', 'web_engineer', '接入可旋转的台灯并验证拖动', 'references/desk-lamp-review.md'),
    ('craft-douyin-mini-game', 'web_engineer', '把 H5 首局迁到抖音并接入激励视频与侧边栏复访', 'references/platform-apis.md'),
    ('craft-wechat-mini-game', 'web_engineer', '把首局接入微信激励视频、好友排行与隐私指引', 'references/platform-apis.md'),
    ('craft-kuaishou-mini-game', 'web_engineer', '把 H5 首局迁到快手并接入激励视频与录屏分享', 'references/platform-apis.md'),
])
def test_production_specialists_receive_enabled_method_only_after_loading(services, skill_id, role, prompt, reference):
    from conftest import call, tool_results
    from ruojing.runtime.team import Team

    def script(messages, tools):
        results = tool_results(messages)
        if not results:
            return reply('', call('use_skill', skill_id=skill_id))
        if len(results) == 1:
            return reply('', call('use_skill', skill_id=skill_id, reference=reference))
        return reply('专业方法已读取')

    svc = services(script)
    project = svc.storage.create_project('制作片段', 'dsl' if role == 'dsl_engineer' else 'web',
                                         '3d' if role == 'modeler' else '2d')
    method = svc.library.toggle_skill(skill_id, True)

    async def main():
        team = Team(svc)
        run = team.start(project['id'], prompt, 'expert', role)
        svc.library.toggle_skill(skill_id, False)
        await team.active[run['id']]
        return run

    run = asyncio.run(main())
    initial = svc.model.requests[0]['messages'][0]['content']
    assert skill_id in initial and method['instructions'] not in initial
    assert method['instructions'] in tool_results(svc.model.requests[1]['messages'])[0]
    assert read_reference(method, reference) in tool_results(svc.model.requests[2]['messages'])[1]
    assert [(entry['skill_id'], entry['path']) for entry in run['skill_reference_reads']] == [(skill_id, reference)]
    assert [(entry['role'], entry['skill_id']) for entry in run['skill_loads']] == [(role, skill_id)]
    for other in ROLE_IDS - set(method['roles']):
        assert skill_id not in context_prompt(run['context'], other)
    fresh = svc.library.snapshot(project, prompt, svc.settings, role=role)
    assert skill_id not in context_prompt(fresh, role)


def test_craft_mooring_post_builds_and_meets_its_delivery_manifest(services):
    from ruojing.asset_delivery import DeliveryManifest, MANIFEST, inspect_models
    from ruojing.tools.builtin import ParametricArgs

    svc = services(lambda *_: reply())
    method = next(item for item in pack_skills() if item['id'] == 'craft-low-poly-prop')
    args = ParametricArgs.model_validate_json(read_reference(method, 'assets/mooring-post.json'))
    manifest = read_reference(method, 'assets/mooring-delivery.json')
    target = DeliveryManifest.model_validate_json(manifest).models[0].target
    if not svc.blender.executable():
        pytest.skip('需要本机 Blender 才能核对导出后的 GLB')
    pid = svc.storage.create_project('系缆桩实测夹具', 'web', '3d')['id']

    async def measure():
        asset = await svc.build_parametric(pid, args.spec, args.name)
        assert not asset['meta']['geometry_report']['hard']
        svc.import_asset(pid, asset['id'], target)
        svc.storage.write_game_file(pid, MANIFEST, manifest)
        return await inspect_models(svc, pid)

    checks = asyncio.run(measure())['models'][0]['checks']
    assert checks['triangle_budget']['actual'] == 52
    assert checks['material_budget']['actual'] == 2
    assert checks['dimensions']['actual'] == pytest.approx([0.60, 0.86, 0.44])
    assert checks['collision_proxies']['status'] == 'passed'
    assert all(check['status'] == 'passed' for name, check in checks.items() if name != 'runtime')


def test_craft_regression_sample_runs_against_shipped_game(tmp_path):
    from ruojing.config import Settings
    from ruojing.engines.web import WebEngine
    from ruojing.playtesting import PlayScenario, run_scenario

    method = next(item for item in pack_skills() if item['id'] == 'craft-regression-route')
    scenario = PlayScenario.model_validate_json(read_reference(method, 'assets/tile-tray.json'))
    browser = WebEngine(Settings(tmp_path / 'settings.json')).browser()
    if not browser:
        pytest.skip('需要已安装的 Chromium/Edge/Chrome')
    root = ROOT.parent / 'examples' / 'tile-stack' / 'game'
    result = asyncio.run(run_scenario(browser, root, tmp_path / 'evidence', scenario))
    assert result['ok'], result['errors']
    assert [check['actual'] for check in result['checks'] if check['source'] == 'state'] == ['playing', 1, 1, 2]
    assert [row['step'] for row in result['blocked_inputs']] == [2]


def test_craft_skill_loads_on_demand_from_a_frozen_role_scoped_catalog(services):
    from conftest import call, tool_results
    from ruojing.runtime.team import Team

    skill_id = 'craft-action-combat'
    reference = 'references/enemies-and-difficulty.md'

    def script(messages, tools):
        results = tool_results(messages)
        if not results:
            return reply('', call('use_skill', skill_id=skill_id))
        if len(results) == 1:
            return reply('', call('use_skill', skill_id=skill_id, reference=reference))
        return reply('已完成')

    svc = services(script)
    project = svc.storage.create_project('近战遭遇', 'web', '3d')
    svc.library.toggle_skill(skill_id, True)
    snapshot = svc.library.snapshot(project, '制作近战遭遇', svc.settings)
    skill = next(item for item in snapshot['skill_catalog'] if item['id'] == skill_id)
    assert skill_id not in {item['id'] for item in snapshot['skills']}
    for role in skill['roles']:
        prompt = context_prompt(snapshot, role)
        assert skill_id in prompt and skill['instructions'] not in prompt
    assert skill_id not in context_prompt(snapshot, 'artist')

    async def main():
        team = Team(svc)
        run = team.start(project['id'], '制作近战遭遇', 'expert', 'web_engineer')
        svc.library.toggle_skill(skill_id, False)
        await team.active[run['id']]
        return run

    run = asyncio.run(main())
    assert run['status'] == 'completed'
    assert skill_id in svc.model.requests[0]['messages'][0]['content']
    assert skill['instructions'] not in svc.model.requests[0]['messages'][0]['content']
    results = tool_results(svc.model.requests[-1]['messages'])
    assert skill['instructions'] in results[0]
    assert read_reference(skill, reference) in results[1]
    assert [(item['skill_id'], item['role']) for item in run['skill_loads']] == [(skill_id, 'web_engineer')]
    assert [(item['skill_id'], item['path']) for item in run['skill_reference_reads']] == [(skill_id, reference)]
    saved = svc.storage.find_run(run['id'])
    assert saved['skill_loads'] == run['skill_loads']
    assert saved['skill_reference_reads'] == run['skill_reference_reads']
    fresh = svc.library.snapshot(project, '制作近战遭遇', svc.settings)
    assert skill_id not in {item['id'] for item in fresh['skill_catalog']}


def test_studio_batch_activation_is_independent_and_role_filtered(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        items = http.get('/api/skills').json()
        studio_ids = [item['id'] for item in items if item.get('pack', {}).get('id') == 'claude-code-game-studios']
        assert len(studio_ids) == 8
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


@pytest.mark.parametrize('preset, skill_id, query', [
    ('wechat-mini-game', 'craft-wechat-mini-game', '把 H5 首局迁到微信小游戏并接入激励视频和好友排行'),
    ('douyin-mini-game', 'craft-douyin-mini-game', '把首局迁到抖音小游戏并接入激励视频、录屏分享和侧边栏复访'),
    ('kuaishou-mini-game', 'craft-kuaishou-mini-game', '把首局迁到快手小游戏并接入激励视频和录屏分享'),
])
def test_minigame_presets_scope_skills_and_rank_in_planning(tmp_path, monkeypatch, preset, skill_id, query):
    from ruojing.library import planning_skill_prompt
    from ruojing.runtime.creation_policy import assignable_experts
    from ruojing.runtime.roles import load_roles

    with client(tmp_path, monkeypatch) as http:
        svc = http.app.state.services
        project = svc.storage.create_project('小游戏适配', 'web', '2d')
        other = svc.storage.create_project('其他项目', 'web', '2d')
        pid = project['id']
        ws = http.get(f'/api/projects/{pid}/workspace').json()
        resp = http.put(f'/api/projects/{pid}/workspace',
                        json={**ws['policy'], 'expected_version': ws['version'], 'skill_presets': [preset]})
        resp.raise_for_status()
        assert resp.json()['skill_presets'] == [preset]

        enabled_here = {item['id'] for item in http.get('/api/skills', params={'project_id': pid}).json() if item['enabled']}
        enabled_other = {item['id'] for item in http.get('/api/skills', params={'project_id': other['id']}).json() if item['enabled']}
        assert {skill_id, 'craft-short-video-mini-game-analysis', 'craft-hud-input-flow', 'craft-frame-budget'} <= enabled_here
        assert skill_id not in enabled_other

        makers = [expert.id for expert in assignable_experts(load_roles(), 'web')]
        snapshot = svc.context_snapshot(project, query, team_roles=['producer', *makers])
        lines = planning_skill_prompt(snapshot, makers, query).splitlines()
        shortlist = [line[2:].split('（', 1)[0] for line in lines if line.startswith('- ')]
        assert shortlist and shortlist[0] == skill_id


@pytest.mark.parametrize('skill_id, global_key', [
    ('craft-douyin-mini-game', 'tt'),
    ('craft-kuaishou-mini-game', 'ks'),
])
def test_douyin_and_kuaishou_touch_starters_run_cleanly(tmp_path, skill_id, global_key):
    import shutil
    import subprocess
    from pathlib import Path

    node = shutil.which('node')
    if not node:
        pytest.skip('Node.js not installed')
    skill = next(item for item in pack_skills() if item['id'] == skill_id)
    root = tmp_path / global_key
    root.mkdir()
    for name in ('project.config.json', 'game.json', 'game.js'):
        (root / name).write_text(read_reference(skill, 'assets/' + name), encoding='utf-8')
    fixture = Path(__file__).parent / 'fixtures' / 'minigame_touch.cjs'
    subprocess.run([node, str(fixture), global_key, str(root / 'game.js')], check=True, timeout=15)


def test_anime_game_preset_and_delivery_template(tmp_path, monkeypatch):
    from ruojing.asset_delivery import DeliveryManifest
    from ruojing.library import planning_skill_prompt
    from ruojing.runtime.creation_policy import assignable_experts
    from ruojing.runtime.roles import load_roles

    anime_skill = next(item for item in pack_skills() if item['id'] == 'craft-anime-stylized-art')
    manifest = DeliveryManifest.model_validate_json(read_reference(anime_skill, 'assets/hero-delivery.json'))
    assert manifest.models[0].role == 'character' and manifest.models[0].forward_axis == '+Z'
    assert {'architect', 'motion_designer', 'dsl_engineer', 'qa'} <= set(anime_skill['roles'])

    with client(tmp_path, monkeypatch) as http:
        svc = http.app.state.services
        project = svc.storage.create_project('二游切片', 'web', '3d')
        other = svc.storage.create_project('其他项目', 'web', '3d')
        pid = project['id']
        ws = http.get(f'/api/projects/{pid}/workspace').json()
        resp = http.put(f'/api/projects/{pid}/workspace',
                        json={**ws['policy'], 'expected_version': ws['version'], 'skill_presets': ['anime-game']})
        resp.raise_for_status()
        assert resp.json()['skill_presets'] == ['anime-game']

        enabled_here = {item['id'] for item in http.get('/api/skills', params={'project_id': pid}).json() if item['enabled']}
        enabled_other = {item['id'] for item in http.get('/api/skills', params={'project_id': other['id']}).json() if item['enabled']}
        assert {'craft-anime-stylized-art', 'craft-keyframe-readability', 'craft-event-vfx', 'craft-first-room'} <= enabled_here
        assert 'craft-anime-stylized-art' not in enabled_other

        query = '确定二次元科幻箱庭的视觉基调、色板与高识别度主角角色模型交付规范'
        makers = [expert.id for expert in assignable_experts(load_roles(), 'web')]
        snapshot = svc.context_snapshot(project, query, team_roles=['producer', *makers])
        lines = planning_skill_prompt(snapshot, makers, query).splitlines()
        shortlist = [line[2:].split('（', 1)[0] for line in lines if line.startswith('- ')]
        assert shortlist and shortlist[0] == 'craft-anime-stylized-art'


def test_all_skill_presets_and_expert_role_adaptations_are_consistent(tmp_path, monkeypatch):
    from ruojing.skillpacks import SKILL_PRESETS

    all_skills = pack_skills()
    by_id = {item['id']: item for item in all_skills}
    assert len(SKILL_PRESETS) >= 14
    for preset_id, skill_ids in SKILL_PRESETS.items():
        assert skill_ids, f'{preset_id} should not be empty'
        for sid in skill_ids:
            assert sid in by_id, f'preset {preset_id} references unknown skill {sid}'

    # Every built-in role has broad skill coverage across the bundled packs.
    coverage = {role: [s['id'] for s in all_skills if not s['roles'] or role in s['roles']] for role in ROLE_IDS}
    assert all(len(items) >= 7 for items in coverage.values()), {k: len(v) for k, v in coverage.items()}
    assert 'sound_designer' in by_id['gamedev-game-feel']['roles']
    assert 'sound_designer' in by_id['craft-action-combat']['roles']
    assert 'ux_designer' in by_id['gamedev-card-game']['roles']
    assert 'level_designer' in by_id['gamedev-platformer']['roles']
    assert 'artist' in by_id['gamedev-visual-novel']['roles']

    # Spot-check newly added genre/production presets scope cleanly to their workspace.
    with client(tmp_path, monkeypatch) as http:
        svc = http.app.state.services
        project = svc.storage.create_project('品类组合验证', 'web', '2d')
        other = svc.storage.create_project('隔离项目', 'web', '2d')
        pid = project['id']
        ws = http.get(f'/api/projects/{pid}/workspace').json()
        chosen = ['action-combat', 'card-roguelike', 'rpg-narrative', 'studio-production']
        resp = http.put(f'/api/projects/{pid}/workspace',
                        json={**ws['policy'], 'expected_version': ws['version'], 'skill_presets': chosen})
        resp.raise_for_status()
        assert resp.json()['skill_presets'] == chosen

        enabled_here = {item['id'] for item in http.get('/api/skills', params={'project_id': pid}).json() if item['enabled']}
        enabled_other = {item['id'] for item in http.get('/api/skills', params={'project_id': other['id']}).json() if item['enabled']}
        expected = {sid for preset in chosen for sid in SKILL_PRESETS[preset]}
        assert expected <= enabled_here
        assert not (expected & enabled_other)


def test_workspace_groups_cover_every_compatible_game_skill_and_recipient(tmp_path, monkeypatch):
    from ruojing.library import MAX_CATALOG_SKILLS
    from ruojing.skillpacks import SKILL_PRESETS

    methods = {item['id']: item for item in pack_skills()}
    seen, recipients = set(), set()
    with client(tmp_path, monkeypatch) as http:
        svc = http.app.state.services
        for engine in sorted(ENGINE_IDS):
            project = svc.storage.create_project('技能与岗位对照', engine, svc.engines[engine].dimensions[0])
            url = f"/api/projects/{project['id']}/workspace"
            workspace = http.get(url).json()
            assert workspace['skill_catalog_limit'] == MAX_CATALOG_SKILLS
            options = workspace['skill_preset_options']
            assert len(options) == len({option['id'] for option in options})
            enabled = set()
            for option in options:
                seen.add(option['id'])
                assert option['available'] and option['title'] and option['group']
                assert tuple(item['id'] for item in option['skills']) == SKILL_PRESETS[option['id']]
                for method in option['skills']:
                    original = methods[method['id']]
                    assert method['name'] == original['name'] and 'instructions' not in method
                    expected = {role.id for role in svc.roles.values() if (not role.engines or engine in role.engines)
                                and (not original['roles'] or role.id in original['roles'])}
                    assert set(method['roles']) == expected and expected, (engine, method)
                    recipients.update(expected)
                    enabled.add(method['id'])
            assert enabled == {key for key, skill in methods.items() if not skill['engines'] or engine in skill['engines']}
            chosen = [option['id'] for option in options]
            response = http.put(url, json={'expected_version': workspace['version'], 'skill_presets': chosen})
            response.raise_for_status()
            assert response.json()['skill_presets'] == chosen
            assert 'skill_preset_options' not in svc.workspaces.get(project['id'])
            local = http.get('/api/skills', params={'project_id': project['id']}).json()
            assert {item['id'] for item in local if item.get('pack') and item['enabled']} == enabled
        assert seen == SKILL_PRESETS.keys() and recipients == ROLE_IDS
        assert not any(item.get('project_presets') for item in svc.library.skills())


def test_incompatible_presets_are_rejected_and_legacy_selections_can_be_removed(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        svc = http.app.state.services
        project = svc.storage.create_project('旧版工作空间', 'godot', '2d')
        pid = project['id']
        url = f'/api/projects/{pid}/workspace'
        wrong = 'wechat-mini-game'
        workspace = svc.workspaces.get(pid)
        response = http.put(url, json={'expected_version': workspace['version'], 'skill_presets': ['godot-core', wrong]})
        assert response.status_code == 422 and '不适用于当前引擎' in response.text
        assert svc.workspaces.get(pid) == workspace
        svc.workspaces.save(pid, {**workspace, 'skill_presets': [wrong]})
        legacy = http.get(url).json()
        option = next(item for item in legacy['skill_preset_options'] if item['id'] == wrong)
        assert not option['available'] and not option['skills']
        assert not any(item.get('project_presets') for item in http.get('/api/skills', params={'project_id': pid}).json())
        assert not any(item.get('pack') for item in svc.context_snapshot(project, '检查 HUD')['skill_catalog'])
        http.put(url, json={'expected_version': legacy['version'], 'skill_presets': ['godot-core']}).raise_for_status()
        assert wrong not in {item['id'] for item in http.get(url).json()['skill_preset_options']}
