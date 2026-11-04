"""Isolated catalog and handoff fixtures; no model service or real QA records."""
import asyncio
import copy
import json

from conftest import reply
from ruojing.library import Library, MAX_CATALOG_SKILLS, catalog_for, context_prompt
from ruojing.runtime.agent import Agent
from ruojing.runtime.handoff import REPORT_ITEMS, task_handoff
from ruojing.runtime.team import Team
from ruojing.runtime.tools import registry
from ruojing.skill_context import DETAILED_SKILLS, catalog_prompt, ranked_skills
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
