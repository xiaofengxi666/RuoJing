"""Isolated catalog and handoff fixtures; no model service or real QA records."""
import asyncio
import copy
import json

import pytest

from conftest import call, reply, role_of, tool_results
from ruojing.library import (Library, MAX_CATALOG_SKILLS, MAX_PLANNING_SKILLS, SKILL_BUDGET, SkillInput,
                             catalog_for, context_prompt, planning_skill_prompt)
from ruojing.runtime.agent import Agent
from ruojing.runtime.handoff import REPORT_ITEMS, task_handoff
from ruojing.runtime.team import Team
from ruojing.runtime.tools import registry
from ruojing.skill_context import DETAILED_SKILLS, catalog_prompt, ranked_skills, skill_section
from ruojing.skillpacks import pack_skills


def fixture_skill(index, *, roles=None, name=None, description=None):
    return dict(id=f'fixture-{index}', name=name or f'制作规范 {index}',
                description=description or '隔离技能目录测试条目', instructions=f'BODY_{index}',
                roles=roles if roles is not None else ['web_engineer'], engines=[],
                enabled=True, activation='on_demand', builtin=False, version=1)


def test_team_catalog_does_not_starve_other_disciplines_when_engineering_fills_budget(tmp_path, monkeypatch):
    library = Library(tmp_path)
    engineering = [fixture_skill(index, name=f'平台跳跃 {index}', description='平台跳跃制作与实现') for index in range(75)]
    studio = [dict(item, enabled=True, activation='on_demand', builtin=True)
              for item in pack_skills() if item['id'].startswith('studio-')]
    monkeypatch.setattr(library, 'skills', lambda: copy.deepcopy(engineering + studio))
    project = dict(id='isolated-catalog', engine='web')
    snapshot = library.snapshot(project, '平台跳跃制作与实现', {})
    assert len(snapshot['skill_catalog']) == MAX_CATALOG_SKILLS
    assert snapshot['omitted_skills'] == len(engineering) + len(studio) - MAX_CATALOG_SKILLS
    assert {item['id'] for item in studio} <= {item['id'] for item in snapshot['skill_catalog']}
    assert {item['id'] for item in catalog_for(snapshot, 'qa')} == {
        'studio-scope-check', 'studio-vertical-slice', 'studio-playtest-report', 'studio-release-checklist'}
    assert snapshot['skill_catalog'] == library.snapshot(project, '平台跳跃制作与实现', {})['skill_catalog']
    individual = library.snapshot(project, '平台跳跃制作与实现', {}, role='web_engineer')
    assert len(individual['skill_catalog']) == MAX_CATALOG_SKILLS
    assert all(not item['roles'] or 'web_engineer' in item['roles'] for item in individual['skill_catalog'])
    crew = ['producer', 'qa']
    scoped = library.snapshot(project, '平台跳跃制作与实现', {}, team_roles=crew)
    assert {item['id'] for item in scoped['skill_catalog']} == {
        item['id'] for item in studio if not item['roles'] or set(crew).intersection(item['roles'])}
    assert scoped['omitted_skills'] == 0


def test_dsl_playtester_keeps_a_place_in_a_full_catalog_and_receives_the_playtest_method(tmp_path, monkeypatch):
    library = Library(tmp_path)
    skills = [item for item in library.skills() if not item.get('pack')]
    skills.extend(fixture_skill(index, roles=['dsl_engineer']) for index in range(MAX_CATALOG_SKILLS + 5))
    method = fixture_skill('playtest', roles=['playtester'])
    monkeypatch.setattr(library, 'skills', lambda: copy.deepcopy([*skills, method]))
    snapshot = library.snapshot(dict(id='p', engine='dsl'), '制作规范', {})
    playtest = context_prompt(snapshot, 'playtester')
    assert [item['id'] for item in catalog_for(snapshot, 'playtester')] == [method['id']]
    assert next(item['instructions'] for item in skills if item['id'] == 'game-qa') in playtest
    assert method['instructions'] not in playtest
    assert method['id'] not in context_prompt(snapshot, 'dsl_engineer')


def test_project_groups_reserve_catalog_space_without_duplicating_shared_methods(tmp_path, monkeypatch):
    library = Library(tmp_path)
    original = library.skills()
    extra = [fixture_skill(index, name='孤立的目录测试') for index in range(MAX_CATALOG_SKILLS + 10)]
    monkeypatch.setattr(library, 'skills', lambda: copy.deepcopy([*extra, *original]))
    project = dict(id='preset-project', engine='web')
    workspace = dict(project_id=project['id'], version=1, legacy=False, policy={'shared_skills': True}, skills=[],
                     skill_presets=['web-threejs', 'controls', 'interface'])
    snapshot = library.snapshot(project, '孤立的目录测试', {}, role='web_engineer', workspace=workspace)
    by_id = {item['id']: item for item in snapshot['skill_catalog']}
    assert len(by_id) == len(snapshot['skill_catalog']) == MAX_CATALOG_SKILLS
    assert 'gamedev-threejs-gltf-loading' in by_id
    assert by_id['gamedev-input-systems']['project_presets'] == ['controls', 'interface']
    assert all('web_engineer' in item['roles'] for item in by_id.values())
    workspace['skill_presets'] = ['interface']
    updated = library.snapshot(project, '孤立的目录测试', {}, role='web_engineer', workspace=workspace)
    assert 'gamedev-threejs-gltf-loading' not in {item['id'] for item in updated['skill_catalog']}
    assert next(item for item in updated['skill_catalog'] if item['id'] == 'gamedev-input-systems')['project_presets'] == ['interface']
    assert by_id['gamedev-input-systems']['project_presets'] == ['controls', 'interface']


@pytest.mark.parametrize('bound', [False, True])
def test_explicit_specialist_method_requires_a_matching_task_even_with_auto_direct_web(services, bound):
    from ruojing.capabilities import TeamInput

    def respond(messages, tools):
        tasks = [dict(id='build', title='实现', role='web_engineer', instructions='实现界面')]
        if results := tool_results(messages):
            assert '没有接手任务' in results[-1] and 'artist' in results[-1]
            tasks.insert(0, dict(id='art', title='原画', role='artist', instructions='确定场景色板', skill_ids=['game-art']))
            tasks[-1]['depends_on'] = ['art']
        return reply('', call('submit_plan', summary='界面制作', tasks=tasks))

    svc = services(respond)
    svc.settings.update({'agent': {'auto_direct_web': True}})
    project = svc.storage.create_project('指定美术岗位', 'web', '2d')
    options = dict(expert_roles=['artist', 'web_engineer'])
    if bound:
        profile = svc.library.save('teams', TeamInput(name='美术小组', description='制作场景', skill_ids=['game-art'],
                                   members=[dict(role=role) for role in ['producer', 'artist', 'web_engineer', 'qa']]))
        options = dict(team_id=profile['id'])

    async def plan():
        team = Team(svc)
        async def hold(run):
            await asyncio.Event().wait()
        team._execute = hold
        run = team.start(project['id'], '调整背景颜色', mode='auto', production_route='auto', skill_ids=['game-art'], **options)
        try:
            return await team._plan(run, project)
        finally:
            await team.cancel(run['id'])

    result = asyncio.run(plan())
    assert [task['role'] for task in result['tasks']] == ['artist', 'web_engineer']
    assert len(svc.model.requests) == 2


def test_explicit_review_skills_reach_automatic_checks_without_duplicate_tasks(services):
    def respond(messages, tools):
        return reply('', call('submit_plan', summary='调整交互', tasks=[
            dict(id='build', title='实现', role='web_engineer', instructions='调整交互')]))

    svc = services(respond)
    project = svc.storage.create_project('自动验收', 'web', '2d')
    methods = {role: svc.library.save('skills', SkillInput(name=role, description='独立验收方法',
                    instructions='检查重开', roles=[role]))['id'] for role in ['qa', 'playtester']}

    async def exercise():
        team = Team(svc)
        async def hold(run):
            await asyncio.Event().wait()
        team._execute = hold
        run = team.start(project['id'], '调整交互', skill_ids=list(methods.values()))
        try:
            team._adopt_plan(run, project, await team._plan(run, project))
            for role, identity in methods.items():
                checks = [task for task in run['tasks'] if task['role'] == role]
                assert len(checks) == 1
                assert identity in context_prompt(run['context'], role, skill_ids=checks[0].get('skill_ids'))
        finally:
            await team.cancel(run['id'])

    asyncio.run(exercise())
    assert len(svc.model.requests) == 1


def test_compact_catalog_keeps_every_id_available_and_prioritizes_current_task():
    items = [fixture_skill(index, description=('通用制作说明，描述原型的实现方式。' * 20)[:300]) for index in range(60)]
    items[-1].update(name='交付检查', description='核对交付文件与发布验收证据。')
    before = copy.deepcopy(items)
    query = '核对交付文件与发布验收证据'
    assert ranked_skills(items, query)[0]['id'] == items[-1]['id']
    rendered = catalog_prompt(items, query)
    full = '\n'.join(f"- {item['id']}：{item['name']} — {item['description']}" for item in items)
    assert len(rendered) < len(full) * 0.4
    assert rendered.count(' — ') == DETAILED_SKILLS
    assert all(f"- {item['id']}：{item['name']}" in rendered for item in items)
    assert items == before
    # A short catalog keeps all descriptions, preserving ordinary task behavior.
    assert all(item['description'] in catalog_prompt(items[:3], '') for item in items[:3])


def test_task_skill_catalog_matches_runtime_selection_without_hiding_standing_rules(services):
    svc = services(lambda *_: reply('已完成'))
    project = svc.storage.create_project('隔离技能分配检查', 'web', '2d')
    selected, unrelated = fixture_skill('selected'), fixture_skill('unrelated')
    standing = {**fixture_skill('standing'), 'activation': 'always'}
    context = dict(skills=[standing], skill_catalog=[unrelated, selected])
    task = Team._task('build', 'web_engineer', '完成既定任务', '使用选定制作方法')
    task['skill_ids'] = [selected['id']]
    run = dict(id='run_studio_fixture', project_id=project['id'], context=context, tasks=[task],
               prompt='制作网页游戏', mode='team', plan_summary='隔离测试计划', usage={})
    before = copy.deepcopy(context)
    team = Team(svc)
    ctx = team._ctx(run, task['id'], task['role'])
    system = team._system(svc.roles['web_engineer'], project, run, task=task)
    assert selected['id'] in system and unrelated['id'] not in system
    assert standing['instructions'] in system
    assert [item['id'] for item in catalog_for(ctx.state, task['role'])] == [selected['id']]
    # Send the rendered system through the actual Agent request path, using the fixture model.
    agent = Agent(svc.roles['web_engineer'], svc.model, registry, ctx, system=system)
    result = asyncio.run(agent.run('执行隔离上下文检查'))
    assert result.status == 'completed'
    assert selected['id'] in svc.model.requests[0]['messages'][0]['content']
    assert unrelated['id'] not in svc.model.requests[0]['messages'][0]['content']
    assert context == before
    # No node selection retains the run catalog; explicit run-level empty selection stays empty.
    assert unrelated['id'] in team._system(svc.roles['web_engineer'], project, run, task={**task, 'skill_ids': []})
    assert context_prompt({'skills': []}, 'web_engineer', query='交付') == ''


@pytest.mark.parametrize('crew,owner', [(['motion_designer', 'web_engineer'], 'motion_designer'),
                                       (['web_engineer'], 'web_engineer')])
def test_jump_tuning_method_reaches_the_selected_maker_but_not_the_planner(services, crew, owner):
    method = 'craft-jump-feel'
    query = '第一处断桥起跳太飘，调回落但保留原来的落点。'
    handoff = '断桥左缘长按到顶再松开，记录回落时间和是否仍到达对岸。'

    def script(messages, tools):
        if any(tool['function']['name'] == 'submit_plan' for tool in tools):
            listing = next(line for line in messages[0]['content'].splitlines() if line.startswith(f'- {method}（'))
            maker = 'motion_designer' if 'motion_designer' in listing else 'web_engineer'
            tasks = [dict(id='tune', role=maker, title='调校断桥跳跃', instructions=f'{handoff} 参考 {method}。')]
            if maker == 'motion_designer':
                tasks.append(dict(id='wire', role='web_engineer', title='接入调校', instructions='读取交接的路线', depends_on=['tune']))
            return reply('', call('submit_plan', summary='在同一处断桥比较回落', tasks=tasks))
        if tools and role_of(messages) == svc.roles[owner].title:
            outputs = tool_results(messages)
            if not outputs:
                return reply('', call('use_skill', skill_id=method))
            if len(outputs) == 1:
                return reply('', call('post_note', kind='handoff', text=handoff))
        return reply('已交接调校路线，未实测手感。')

    svc = services(script)
    project = svc.storage.create_project('断桥跳跃', 'web', '2d')
    svc.library.toggle_pack_skills([method, 'gamedev-godot-2d-movement'], True)
    local = svc.workspaces.save_skill(project['id'], SkillInput(name='姿势对齐', description='仅供动作师看关键姿势',
                                        instructions='复核关键姿势间隔', roles=['motion_designer']))

    async def exercise():
        team = Team(svc)
        run = team.start(project['id'], query, expert_roles=crew)
        svc.library.toggle_pack_skills([method], False)
        await team.active[run['id']]
        return run

    run = asyncio.run(exercise())
    assert run['status'] == 'completed', run['error']
    frozen = {item['id']: item for item in run['context']['skill_catalog']}
    assert (local['id'] in frozen) == ('motion_designer' in crew)
    assert 'gamedev-godot-2d-movement' not in frozen
    planner = svc.model.requests[0]
    listing = next(line for line in planner['messages'][0]['content'].splitlines() if line.startswith(f'- {method}（'))
    assert '按需可读' in listing and 'web_engineer' in listing
    assert ('motion_designer' in listing) == ('motion_designer' in crew)
    assert 'use_skill' not in planner['tools'] and skill_section(frozen[method]) not in planner['messages'][0]['content']
    assert [(entry['role'], entry['task_id'], entry['skill_id']) for entry in run['skill_loads']] == [(owner, 'tune', method)]
    received = dict(skill_id=method, version=frozen[method]['version'], via='tool')
    audit = run['session_model_calls']
    assert all(entry['skill_id'] != method for request in audit['plan'] for entry in request['skill_inputs'])
    assert received not in audit['task:tune'][0]['skill_inputs'] and received in audit['task:tune'][1]['skill_inputs']
    if owner == 'motion_designer':
        engineering = next(request for request in svc.model.requests if role_of(request['messages']) == svc.roles['web_engineer'].title)
        assert handoff in engineering['messages'][1]['content']


@pytest.mark.parametrize('specialist,method,companion,query', [
    ('systems_designer', 'craft-economy-pacing', 'gamedev-card-game', '升级要几趟回本，花掉库存后还能不能交货？'),
    ('level_designer', 'craft-first-room', 'gamedev-level-design', '首关岔路很容易错过，用白盒检查地标和恢复路线。'),
    ('narrative_designer', 'craft-choice-payoff', 'gamedev-dialogue-systems', '两条路线合流后，广场要留下不同后果。'),
    ('ux_designer', 'craft-hud-input-flow', 'gamedev-game-ui-ux', '从商店取消后焦点要回原物品，别让确认穿透到场景。'),
])
def test_specialist_methods_are_discoverable_with_all_packs_enabled(tmp_path, specialist, method, companion, query):
    library = Library(tmp_path)
    library.toggle_pack_skills([item['id'] for item in pack_skills()], True)
    makers = [specialist, 'web_engineer', 'playtester']
    snapshot = library.snapshot(dict(id='workshop', engine='web'), query, {}, team_roles=['producer', *makers])
    catalog = catalog_for(snapshot, specialist)
    assert companion in {item['id'] for item in catalog}
    assert method in {item['id'] for item in ranked_skills(catalog, query)[:DETAILED_SKILLS]}
    planner = planning_skill_prompt(snapshot, makers, query)
    assert any(line.startswith(f'- {method}（') and specialist in line for line in planner.splitlines())
    assert next(item['instructions'] for item in catalog if item['id'] == method) not in planner


def test_dsl_puzzle_method_respects_custom_crew_activation_and_read_only_playtest(services):
    svc = services(lambda *_: reply('未执行试玩'))
    team = Team(svc)
    project = svc.storage.create_project('灯阵谜题', 'dsl', '2d')
    query, method = '谜题线索是否足以推断下一步？', 'craft-puzzle-clues'
    profile = dict(members=[dict(role=role) for role in ('producer', 'dsl_engineer', 'playtester', 'qa')])
    task = team._task('walk', 'playtester', '试玩灯阵', '先按线索尝试，再验证一个合理错解')

    def run_for(selection=None):
        snapshot = svc.library.snapshot(project, query, svc.settings, selection)
        return dict(id='puzzle_run', project_id=project['id'], mode='team', prompt=query, tasks=[task], context={**snapshot, 'team': profile})

    assert method not in team._roster(project, run_for())
    svc.library.toggle_pack_skills([method], True)
    automatic, explicit, empty = run_for(), run_for([method]), run_for([])
    for run, label in ((automatic, '按需可读'), (explicit, '随任务提供')):
        listing = next(line for line in team._roster(project, run).splitlines() if line.startswith(f'- {method}（'))
        assert label in listing and all(role in listing for role in ('dsl_engineer', 'playtester', 'qa'))
        assert all(role not in listing for role in ('web_engineer', 'artist', 'producer'))
    assert '派工可参考的制作方法' not in team._roster(project, empty)
    assert skill_section(explicit['context']['skills'][0]) in context_prompt(explicit['context'], 'playtester')
    ctx = team._ctx(automatic, 'walk', 'playtester')
    agent = Agent(svc.roles['playtester'], svc.model, registry, ctx, system=context_prompt(automatic['context'], 'playtester'))
    assert {'play_game', 'report_experience', 'use_skill'} <= set(agent.allowed_tools)
    assert not {'write_file', 'edit_file'} & set(agent.allowed_tools)
    ok, output = asyncio.run(registry.call(ctx, 'use_skill', {'skill_id': method}, agent.allowed_tools))
    assert ok and skill_section(automatic['context']['skill_catalog'][0]) in output.text


def test_planning_shortlist_ranks_feasible_frozen_methods_without_spending_the_catalog():
    scope = ['motion_designer', 'web_engineer']
    pinned = dict(fixture_skill('pinned', roles=['motion_designer']), instructions='基' * 512)
    filler = [fixture_skill(index, roles=scope, description='跳跃') for index in range(MAX_PLANNING_SKILLS + 3)]
    target = dict(fixture_skill('arc', roles=scope, name='跳跃落点', description='校准断桥跳跃落点'),
                  instructions='测' * (SKILL_BUDGET - len(pinned['instructions']) + 1))
    hidden = fixture_skill('absent', roles=['artist'], name='断桥跳跃落点')
    off_topic = fixture_skill('unrelated', roles=[], name='音轨', description='处理混音')
    context = dict(skills=[pinned], skill_catalog=[hidden, off_topic, *filler, target])
    before = copy.deepcopy(context)
    board = planning_skill_prompt(context, scope, '断桥跳跃落点')
    rows = [line for line in board.splitlines() if line.startswith('- ')]
    assert len(rows) == MAX_PLANNING_SKILLS and rows[0].startswith(f"- {target['id']}（")
    assert 'web_engineer' in rows[0] and 'motion_designer' not in rows[0]
    assert hidden['id'] not in board and off_topic['id'] not in board and target['instructions'] not in board
    assert context == before and len(catalog_for(context, 'web_engineer')) > MAX_PLANNING_SKILLS
    fallback = planning_skill_prompt(context, scope, '')
    assert pinned['id'] in fallback and '随任务提供' in fallback and target['id'] not in fallback


def test_handoff_surfaces_late_failures_missing_files_and_old_evidence(tmp_path):
    (tmp_path / 'module.js').write_text('export const fixture = true;', encoding='utf-8')
    issues = [dict(severity='minor', owner='artist', detail=f'隔离样例的轻微问题 {index}') for index in range(20)]
    issues.append(dict(severity='blocker', owner='web_engineer', detail='隔离样例：结算按钮没有响应'))
    report = dict(passed=False, summary='很长的背景说明。' * 1000, issues=issues,
                  acceptance_results=[dict(id='restart', status='unverified', required=True, revision='old', detail='重开尚未验证')],
                  checks=dict(run=dict(ok=True, revision='old', log='冗长日志' * 10000)), contract_hash='old-contract')
    task = dict(id='maker', title='制作与检查', status='completed', result='自述完成',
                required_artifacts=['module.js', 'missing.js'], artifacts=['module.js'], qa=report)
    before = copy.deepcopy(task)
    rendered = task_handoff(task, '工程师', tmp_path, 'current', 'current-contract')
    old = json.dumps(report, ensure_ascii=False)[:3000]
    assert '结算按钮没有响应' not in old
    assert '结算按钮没有响应' in rendered
    assert rendered.index('结算按钮没有响应') < rendered.index('报告摘要')
    assert '必需产出 [缺失]：missing.js' in rendered
    assert '存在（未据此判断内容正确）' in rendered
    assert '历史版本或混合版本，需复验' in rendered
    assert '尚未匹配当前验收清单' in rendered
    assert 'unverified；版本待复验' in rendered
    assert f'另有 {len(issues) - REPORT_ITEMS} 项问题未展开' in rendered
    assert '冗长日志' not in rendered and len(rendered) < 3000
    assert task == before


def test_handoff_distinguishes_unassessed_current_and_legacy_reports(tmp_path):
    task = dict(id='design', title='设计接口', status='completed', result='接口已完成', artifacts=[])
    assert '验收报告：未评估' in task_handoff(task, '策划', tmp_path, 'v2', None)
    task['experience'] = dict(passed=True, revision='v2', contract_hash='contract',
                              summary='隔离试玩结果', unverified=['趣味性未评估'], evidence=[{'id': 'fixture-playtest'}])
    current = task_handoff(task, '体验官', tmp_path, 'v2', 'contract')
    assert '通过（当前版本' in current and '趣味性未评估' in current and 'fixture-playtest' in current
    task['experience'].pop('revision')
    assert '未提供版本证据，需核对' in task_handoff(task, '体验官', tmp_path, 'v2', 'contract')
    task['qa'] = dict(passed=True, checks=dict(validate=dict(ok=True, revision='v2'), run=dict(ok=True)))
    assert '部分证据缺少版本，需核对' in task_handoff(task, 'QA', tmp_path, 'v2', None)
    task['peer_review_report'] = dict(passed=False, files={'src/main.js': 'isolated-file-version'},
        issues=[dict(severity='major', owner='web_engineer', path='src/main.js', line=12, detail='隔离样例的接口差异')],
        limitations=['未实际运行'] * (REPORT_ITEMS + 1))
    review = task_handoff(task, '架构师', tmp_path, 'v2', None)
    assert 'web_engineer · src/main.js:12' in review and '复核文件：src/main.js' in review
    assert '另有 1 项未验证／限制未展开' in review
    task['status'] = 'skipped'
    task['fallback'] = '使用项目已有图标'
    assert '下游替代方案：使用项目已有图标' in task_handoff(task, '原画师', tmp_path, 'v2', None)


def test_team_brief_uses_handoff_facts_without_mutating_task_status(services, monkeypatch):
    svc = services(lambda *_: reply('unused'))
    project = svc.storage.create_project('隔离交接检查', 'web', '2d')
    team = Team(svc)
    upstream = team._task('design', 'designer', '交互规格', '编写规格', required_artifacts=['missing-interface.md'])
    upstream.update(status='completed', result='上游自述已经完成')
    task = team._task('build', 'web_engineer', '实现交互', '读取上游接口', ['design'])
    run = dict(id='run_handoff_fixture', project_id=project['id'], tasks=[upstream, task],
               prompt='制作原型', mode='team', plan_summary='完成交互')
    def no_revision_scan(_):
        raise AssertionError('No report or engine check needs a project revision scan')
    monkeypatch.setattr(svc.storage, 'game_revision', no_revision_scan)
    brief = team._brief(run, task)
    assert '必需产出 [缺失]：missing-interface.md' in brief and '验收报告：未评估' in brief
    assert upstream['status'] == 'completed' and task['status'] == 'pending'
