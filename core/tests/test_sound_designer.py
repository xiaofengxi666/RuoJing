import asyncio

import pytest

from conftest import call, reply, role_of, tool_results
from test_api import client
from test_team import passing_build
from ruojing.capabilities import ENGINE_IDS, ROLE_IDS, engineer_for
from ruojing.runtime.team import Team


def test_sound_designer_is_available_for_teams_skills_and_mcp(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        roles = {role['id']: role for role in http.get('/api/roles').json()}
        assert roles['sound_designer']['name'] == '音效师'
        assert not roles['sound_designer']['engines']
        skill = http.post('/api/skills', json=dict(name='音效规范', description='声音反馈',
            instructions='限制重复音效并支持静音', roles=['sound_designer']))
        assert skill.status_code == 201, skill.text
        for engine in sorted(ENGINE_IDS):
            response = http.post('/api/teams', json=dict(name=f'{engine} 音效团队', description='音效协作',
                engine=engine, skill_ids=[skill.json()['id']], members=[{'role': role} for role in
                    ('producer', 'sound_designer', engineer_for(engine), 'qa')]))
            assert response.status_code == 201, response.text
            assert 'sound_designer' in {member['role'] for member in response.json()['members']}
        # Selecting every visible role must still fit the Skill and MCP schemas.
        response = http.post('/api/skills', json=dict(name='全员规范', description='团队约定',
            instructions='遵守接口约定', roles=sorted(roles)))
        assert response.status_code == 201, response.text
        response = http.post('/api/extensions/mcp', json=dict(name='音频服务', description='可选工具',
            url='http://localhost:8123/mcp', roles=sorted(roles)))
        assert response.status_code == 201, response.text
        assert set(response.json()['roles']) == ROLE_IDS


@pytest.mark.parametrize('engine', sorted(ENGINE_IDS))
def test_sound_designer_can_write_in_expert_mode_with_the_engine_guide(services, engine, monkeypatch):
    def script(messages, tools):
        if not tools or tool_results(messages):
            return reply('已交付音频接入说明')
        return reply('', call('write_file', path='AUDIO.md', content='# 音效\n收集事件：collect'))

    svc = services(script)
    project = svc.storage.create_project('音效', engine, '2d' if engine != 'unreal' else '3d')
    runtime = Team(svc)
    guide = svc.engine_for(project).guide(project['dimension'])
    assert guide in runtime._system(svc.roles['sound_designer'], project)
    assert '- sound_designer（' in runtime._roster(project, None)

    async def run_expert():
        run = runtime.start(project['id'], '整理音频接入说明', mode='expert', role='sound_designer')
        await runtime.active[run['id']]
        if engine == 'godot':
            from ruojing.engines.base import BuildResult

            async def validate_candidate(directory):
                assert (directory / 'AUDIO.md').read_text('utf-8').endswith('collect')
                return BuildResult(True, 'validate', '受控音效说明验收')

            assert run['status'] == 'interrupted'
            [pending] = run['pending_calls']
            assert pending['tool'] == 'engine_validate'
            assert not (svc.storage.game_dir(project['id']) / 'AUDIO.md').exists()
            monkeypatch.setattr(svc.engine_for(project), 'validate_playable', validate_candidate)
            run = runtime.resume(run['id'], [dict(session_id=pending['session_id'], key=pending['key'], decision='retry')])
            await runtime.active[run['id']]
        return run

    run = asyncio.run(run_expert())
    assert run['status'] == 'completed', run['error']
    assert run['tasks'][0]['role'] == 'sound_designer'
    assert (svc.storage.game_dir(project['id']) / 'AUDIO.md').read_text('utf-8').endswith('collect')


@pytest.mark.usefixtures('scripted_playtesting')
@pytest.mark.parametrize('deliver_audio', [True, False])
def test_audio_handoff_precedes_integration_and_missing_output_blocks_it(services, deliver_audio):
    def script(messages, tools):
        role = role_of(messages)
        if not tools:
            return reply('制作结果')
        if role.startswith('制作人'):
            return reply('', call('submit_plan', summary='制作并接入音效', tasks=[
                dict(id='audio', role='sound_designer', title='制作音频模块', instructions='交付 collect 接口',
                     required_artifacts=['src/audio.js']),
                dict(id='build', role='web_engineer', title='接入音效', instructions='读取模块并接入', depends_on=['audio'])]))
        if role.startswith('音效设计'):
            if deliver_audio and not tool_results(messages):
                return reply('', call('write_file', path='src/audio.js', content='export function collect() {}'))
            return reply('交接：音频事件接口为 collect()')
        if role.startswith('HTML5'):
            assert '音频事件接口为 collect()' in messages[1]['content']
            if not tool_results(messages):
                return reply('', call('read_file', path='src/audio.js'))
            assert 'export function collect()' in tool_results(messages)[0]
            return reply('已读取音频模块')
        if role.startswith('QA'):
            return reply('', call('engine_validate'), call('engine_run'),
                         call('report_qa', passed=True, summary='工程检查通过', issues=[]))
        raise AssertionError(role)

    svc = services(script)
    svc.build = passing_build
    svc.settings.update({'agent': {'max_replans': 0}})
    project = svc.storage.create_project('声音反馈', 'web', '2d')

    async def run_team():
        runtime = Team(svc)
        run = runtime.start(project['id'], '为收集事件添加音效', quality='medium')
        await runtime.active[run['id']]
        return run

    run = asyncio.run(run_team())
    tasks = {task['id']: task for task in run['tasks']}
    if deliver_audio:
        assert run['status'] == 'completed', run['error']
        assert tasks['audio']['status'] == tasks['build']['status'] == 'completed'
    else:
        assert run['status'] == 'incomplete'
        assert tasks['audio']['termination_reason'] == 'missing_artifacts'
        assert tasks['build']['status'] == 'skipped'
