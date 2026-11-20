import asyncio
import json
from pathlib import Path

import pytest

from ruojing.player_strategies import StrategyPairArgs, hint_steps, route_observation
from ruojing.runtime.rollout import restore_state, saved_state
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, ToolFailure
from ruojing.tools.player_strategies import compare_player_strategies
from ruojing.tools.playtest import ExperienceArgs, report_experience
from conftest import call, reply, tool_results
from scripts.verify_player_strategies import request


def test_hint_policy_orders_commands_limits_inputs_and_never_guesses_from_button_names():
    screen = dict(lines=['按 A，再按 → 或点击「右」', '右', '按 Ctrl', '只是标题'], buttons=[dict(text='右', x=40, y=50)])
    assert [step.key for step in hint_steps(screen, 'desktop')] == ['KeyA', 'ArrowRight']
    assert [(step.action, step.x, step.y) for step in hint_steps(screen, 'mobile')] == [('touch', 40, 50)]
    assert not hint_steps({**screen, 'buttons': screen['buttons'] * 2}, 'mobile')
    assert len(hint_steps(dict(lines=['press Enter'] * 10, buttons=[]), 'desktop')) == 6
    assert not hint_steps(dict(lines=['press Ctrl', 'Space', '右'], buttons=screen['buttons']), 'desktop')


def test_bypass_requires_observable_goal_and_tutorial_not_just_a_matching_last_state():
    args = request('desktop')
    raw = dict(ok=True, errors=[], initial=dict(state=dict(phase='playing', tutorialDone=False)),
               steps=[], screenshots=[dict(step_index=-1, file='initial.png')])
    assert route_observation(raw, args, 'first_screen')['status'] == 'stalled'
    for index, (phase, tutorial) in enumerate([('playing', True), ('aboard', False)]):
        raw['steps'].append(dict(action=dict(action='key', label='key', key='Enter'), observation=dict(state=dict(phase=phase, tutorialDone=tutorial))))
        raw['screenshots'].append(dict(step_index=index, file=f'{index}.png'))
    assert route_observation(raw, args, 'goal_route')['status'] == 'reached'
    del raw['steps'][0]['observation']['state']['tutorialDone']
    assert route_observation(raw, args, 'goal_route')['status'] == 'unverified'
    with pytest.raises(ValueError):
        StrategyPairArgs(**{**args.model_dump(), 'device': 'mobile'})
    with pytest.raises(ValueError):
        StrategyPairArgs(**{**args.model_dump(), 'goal_route': [dict(action='key', label='fake', expect=dict(area='ending', value='win'))]})


def test_pair_budget_revision_and_no_qa_credit(services, monkeypatch):
    svc = services(None)
    store = svc.storage
    pid = store.create_project('固定两条路线', 'web', '2d')['id']
    store.write_game_file(pid, 'index.html', '<p>初始</p>')
    ctx = ToolContext(svc, pid, role='playtester')
    monkeypatch.setattr(svc.engine_for(ctx.project), 'browser', lambda: 'browser')

    async def change_project(*args, **kwargs):
        store.write_game_file(pid, 'index.html', '<p>新关卡</p>')
        return dict(ok=False, errors=['changed'], steps=[], screenshots=[])

    monkeypatch.setattr('ruojing.tools.player_strategies.run_scenario', change_project)
    with pytest.raises(ToolFailure, match='已改变'):
        asyncio.run(compare_player_strategies(ctx, request('desktop')))
    assert ctx.state['strategy_comparisons'] == [] and not ctx.state.get('playtests')
    ctx.state['strategy_comparisons'] = [dict(id='pair_a'), dict(id='pair_b')]
    with pytest.raises(ToolFailure, match='额度'):
        asyncio.run(compare_player_strategies(ctx, request('desktop')))
    restored = ToolContext(svc, pid)
    restore_state(restored, saved_state(ctx))
    assert restored.state['strategy_comparisons'] == ctx.state['strategy_comparisons']
    with pytest.raises(ToolFailure, match='证据'):
        asyncio.run(report_experience(ctx, ExperienceArgs(passed=True, summary='不能代替验收', evidence_ids=['pair_a'])))


@pytest.mark.parametrize('device', ['desktop', 'mobile'])
def test_real_player_does_not_use_occluded_offscreen_hidden_state_or_later_hints(services, device):
    args = request(device)

    def script(messages, tools):
        if not tool_results(messages):
            return reply('', call('compare_player_strategies', **args.model_dump()))
        return reply('', call('report_experience', passed=False, summary='首屏路线停在教学台，未验收其他玩法。',
                              issues=[dict(severity='minor', owner='designer', detail='核对教学线路是否必须。')]))

    svc = services(script)
    store = svc.storage
    project = store.create_project('渡口', 'web', '2d')
    pid = project['id']
    if not svc.engine_for(project).browser():
        pytest.skip('requires Chromium')
    store.write_game_bytes(pid, 'index.html', (Path(__file__).parents[1] / 'scripts/fixtures/harbor-routes.html').read_bytes())

    async def run_level():
        team = Team(svc)
        try:
            run = team.start(pid, '对照首屏与直奔目标两条路线。', mode='expert', role='playtester', quality='low')
            await team.active[run['id']]
            task = run['tasks'][0]
            pair, = task['strategy_comparisons']
            assert pair['comparable'] and pair['revision'] == store.game_revision(pid)
            assert not task.get('playtests') and not task['experience']['passed']
            version = store.history.get(pid, run['version_id'])
            assert not version['accepted'] and pair in version['evidence']['tasks'][0]['strategy_comparisons']
            first, directed = pair['routes']
            assert [first['status'], directed['status']] == ['stalled', 'bypass']
            for route, key in [(first, 'ArrowLeft'), (directed, 'ArrowRight')]:
                path = store.project_dir(pid) / route['report_url'].split(f'/files/{pid}/')[1]
                raw = json.loads(path.read_text('utf-8'))
                assert len(raw['steps']) == 1 and raw['capture_environment']['seed'] == 17
                if device == 'desktop':
                    assert raw['input_actions'] == ['key'] and raw['steps'][0]['action']['key'] == key
                else:
                    assert raw['input_actions'] == ['touch'] and raw['capture_environment']['touch_emulation_enabled']
                assert raw['evidence_scope'] == 'strategy_observation' and raw['run_id'] == run['id']
                assert all((path.parent / row['frame']).read_bytes().startswith(b'\x89PNG') for row in route['trace'])
                if route is first:
                    texts = ' '.join(raw['first_screen']['lines'])
                    assert '按 ←' in texts and all(hidden not in texts for hidden in ('按 →', '点击「向右」', '按 D', '按 ArrowRight'))
        finally:
            await team.shutdown()

    asyncio.run(run_level())
