import pytest

from conftest import reply
from test_api import client
from ruojing.capabilities import ENGINE_IDS, engineer_for
from ruojing.runtime.team import Team


@pytest.mark.parametrize('role, name', [
    ('vfx_engineer', '特效工程师'),
    ('motion_designer', '动作设计师'),
    ('architect', '架构设计师'),
    ('systems_designer', '系统与数值策划'),
    ('level_designer', '关卡设计师'),
    ('narrative_designer', '互动叙事设计师'),
    ('ux_designer', '游戏交互设计师'),
])
def test_new_experts_are_listed_and_join_teams_for_every_engine(tmp_path, monkeypatch, role, name):
    with client(tmp_path, monkeypatch) as http:
        roles = {item['id']: item for item in http.get('/api/roles').json()}
        assert roles[role]['name'] == name
        assert not roles[role]['engines']
        for engine in sorted(ENGINE_IDS):
            response = http.post('/api/teams', json=dict(name=f'{engine} {name}', description='协作', engine=engine,
                members=[{'role': member} for member in ('producer', role, engineer_for(engine), 'qa')]))
            assert response.status_code == 201, response.text


@pytest.mark.parametrize('engine', sorted(ENGINE_IDS))
def test_new_experts_get_the_engine_guide_and_appear_in_the_roster(services, engine):
    svc = services(lambda messages, tools: reply('完成'))
    project = svc.storage.create_project('手感', engine, '2d' if engine != 'unreal' else '3d')
    runtime = Team(svc)
    guide = svc.engine_for(project).guide(project['dimension'])
    for role in ('vfx_engineer', 'motion_designer', 'architect'):
        assert guide in runtime._system(svc.roles[role], project)
        assert f'- {role}（' in runtime._roster(project, None)


def test_architect_prompt_requires_architecture_doc_and_diagrams(services):
    svc = services(lambda messages, tools: reply('完成'))
    prompt = svc.roles['architect'].prompt
    for term in ('ARCHITECTURE.md', 'Mermaid', '模块', '接口'):
        assert term in prompt


def test_designer_prompt_requires_ui_interaction_spec(services):
    svc = services(lambda messages, tools: reply('完成'))
    prompt = svc.roles['designer'].prompt
    assert '界面与交互规格' in prompt
    for term in ('安全区', '热区', '首屏引导'):
        assert term in prompt


def _failed_experience_run(project, issues):
    run = dict(id='r1', project_id=project['id'], prompt='做游戏', mode='team', plan_summary='方案', final_qa_id='qa',
               final_playtest_id='playtest', context={},
               tasks=[dict(id='qa', role='qa', title='验收', depends_on=['playtest'], qa=dict(passed=True, issues=[])),
                      dict(id='playtest', role='playtester', title='试玩', depends_on=[],
                           experience=dict(passed=False, summary='界面问题', issues=issues))])
    return run


def test_ui_spec_fix_goes_to_designer_before_engineer_implements_it(services):
    svc = services(lambda messages, tools: reply('完成'))
    project = svc.storage.create_project('界面', 'web', '2d')
    run = _failed_experience_run(project, [dict(severity='major', owner='designer', detail='GDD 未写首屏引导'),
                                           dict(severity='major', owner='web_engineer', detail='暂停按钮热区仅 20 像素')])
    assert Team(svc)._fix_round(run, project, 1)
    tasks = {task['id']: task for task in run['tasks']}
    assert tasks['fix1_designer']['depends_on'] == []
    assert tasks['fix1_web_engineer']['depends_on'] == ['fix1_designer']
    assert '热区' in tasks['fix1_web_engineer']['instructions']


def test_spec_only_fix_still_schedules_the_engineer(services):
    svc = services(lambda messages, tools: reply('完成'))
    project = svc.storage.create_project('界面', 'web', '2d')
    run = _failed_experience_run(project, [dict(severity='major', owner='designer', detail='GDD 缺少安全区规格')])
    assert Team(svc)._fix_round(run, project, 1)
    tasks = {task['id']: task for task in run['tasks']}
    assert tasks['fix1_web_engineer']['depends_on'] == ['fix1_designer']
    assert '安全区' in tasks['fix1_web_engineer']['instructions']


def test_missing_team_member_falls_back_to_the_engineer(services):
    svc = services(lambda messages, tools: reply('完成'))
    project = svc.storage.create_project('特效', 'web', '2d')
    run = _failed_experience_run(project, [dict(severity='major', owner='vfx_engineer', detail='命中闪白遮挡角色')])
    run['context']['team'] = dict(name='小队', description='', instructions='', members=[
        {'role': role, 'instructions': ''} for role in ('producer', 'web_engineer', 'playtester', 'qa')])
    assert Team(svc)._fix_round(run, project, 1)
    assert {task['role'] for task in run['tasks'] if task['id'].startswith('fix1')} == {'web_engineer'}


@pytest.mark.parametrize('with_engine_issue', [False, True])
def test_specialist_specs_reach_implementation_before_regression(services, with_engine_issue):
    svc = services(lambda messages, tools: reply('完成'))
    project = svc.storage.create_project('经营工坊', 'web', '2d')
    issues = [dict(severity='major', owner=owner, detail=detail) for owner, detail in (
        ('designer', '交货截止时点不清'), ('systems_designer', '扩容到账顺序错误'), ('ux_designer', '取消购买后焦点丢失'))]
    if with_engine_issue:
        issues.append(dict(severity='major', owner='web_engineer', detail='第二次确认仍然扣钱'))
    run = _failed_experience_run(project, issues)
    assert Team(svc)._fix_round(run, project, 1)
    tasks = {task['id']: task for task in run['tasks']}
    assert tasks['fix1_systems_designer']['depends_on'] == tasks['fix1_ux_designer']['depends_on'] == ['fix1_designer']
    implementation = tasks['fix1_web_engineer']
    assert set(implementation['depends_on']) == {'fix1_designer', 'fix1_systems_designer', 'fix1_ux_designer'}
    for path in ('GDD.md', 'BALANCE.md', 'UX.md'):
        assert path in implementation['instructions']
    assert all(issue['detail'] in implementation['instructions'] for issue in issues)
    assert implementation['id'] in tasks['qa1']['depends_on']


@pytest.mark.parametrize('generalist', [True, False])
def test_specialist_spec_issue_stays_with_available_makers(services, generalist):
    svc = services(lambda messages, tools: reply('完成'))
    project = svc.storage.create_project('小队', 'godot', '2d')
    run = _failed_experience_run(project, [dict(severity='major', owner='level_designer', detail='支路没有回到主线的出口')])
    members = ['producer', 'godot_engineer', 'qa'] + (['designer'] if generalist else [])
    run['context']['team'] = {'members': [{'role': role} for role in members]}
    assert Team(svc)._fix_round(run, project, 1)
    fixes = {task['role']: task for task in run['tasks'] if task['id'].startswith('fix1')}
    assert fixes.keys() == ({'designer', 'godot_engineer'} if generalist else {'godot_engineer'})
    assert fixes['godot_engineer']['depends_on'] == (['fix1_designer'] if generalist else [])
