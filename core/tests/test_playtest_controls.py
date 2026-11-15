"""Reproduce invisible mobile controls with real browser input and hit testing."""
import asyncio

import pytest

from ruojing.config import Settings
from ruojing.engines.web import WebEngine
from ruojing.playtesting import Expectation, PlayScenario, PlayStep, check_expectation, run_scenario, scenario_key


TOUCH_GAME = """<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
<style>
body{margin:0;background:#142029;color:white}button{width:52px;height:52px}
#start{position:absolute;top:20px;left:20px}
#pad{position:absolute;top:140px;left:20px;opacity:0;pointer-events:none}
#pad.visible{opacity:1;pointer-events:auto}
#blocked,#cover{position:absolute;top:220px;left:20px;width:52px;height:52px}
#cover{z-index:10;background:gray}
#disabled{position:absolute;top:300px;left:20px}
#no-pointer{position:absolute;top:380px;left:20px;pointer-events:none}
#outside{position:absolute;top:460px;left:-100px}
</style>
<button id="start">开始</button><div id="pad"><button id="right">右</button></div>
<button id="blocked">被盖住</button><div id="cover"></div>
<button id="disabled" disabled>禁用</button><div id="no-pointer"><button id="ignored">不接收</button></div>
<button id="outside">屏幕外</button>
<script>
let phase='menu',x=0,moving=false;
start.onclick=()=>{phase='playing';if(FIX_TOUCH && matchMedia('(pointer:coarse)').matches)pad.classList.add('visible');};
right.addEventListener('pointerdown',()=>{moving=true;});
addEventListener('pointerup',()=>{moving=false;});addEventListener('pointercancel',()=>{moving=false;});
setInterval(()=>{if(phase==='playing'&&moving)x++;},20);
addEventListener('keydown',e=>{if(e.code==='ArrowRight'&&phase==='playing')x++;
  if(e.code==='KeyP')phase=phase==='playing'?'paused':phase==='paused'?'playing':phase;});
window.__ruojingInspect=()=>({phase,player:{x},touch:navigator.maxTouchPoints,
  coarse:matchMedia('(pointer:coarse)').matches,hover:matchMedia('(hover:hover)').matches});
</script>"""


def fixture_browser(tmp_path, fixed):
    browser = WebEngine(Settings(tmp_path / 'settings.json')).browser()
    if not browser:
        pytest.skip('需要已安装的 Chromium/Edge/Chrome')
    root = tmp_path / 'game'
    root.mkdir()
    (root / 'index.html').write_text(TOUCH_GAME.replace('FIX_TOUCH', 'true' if fixed else 'false'), 'utf-8')
    return browser, root


@pytest.mark.parametrize('device', ['desktop', 'mobile'])
def test_real_browser_device_profile_movement_and_p_pause(tmp_path, device):
    browser, root = fixture_browser(tmp_path, fixed=True)
    mobile = device == 'mobile'
    scenario = PlayScenario(name='设备与真实输入', device=device, steps=[
        dict(action='touch' if mobile else 'click', selector='#start', label='开始',
             expect=dict(area='start', value='playing')),
        dict(**(dict(action='touch', selector='#right', duration_ms=300) if mobile else
                dict(action='key', key='ArrowRight')), label='移动',
             expect=dict(area='controls', path='player.x', operator='greater_than', value=0)),
        dict(action='key', key='KeyP', label='P 暂停', expect=dict(area='controls', value='paused')),
        dict(action='key', key='KeyP', label='P 恢复', expect=dict(area='controls', value='playing')),
    ])
    result = asyncio.run(run_scenario(browser, root, tmp_path / 'evidence', scenario))
    assert result['ok'], result['errors'] or result['checks']
    state = result['initial']['state']
    assert state['touch'] == (1 if mobile else 0)
    assert state['coarse'] is mobile and state['hover'] is not mobile
    assert result['capture_environment']['touch_emulation_enabled'] is mobile
    assert result['initial']['device'] == dict(maxTouchPoints=state['touch'], pointerCoarse=mobile, hover=not mobile)
    controls = {c['id']: c for c in result['steps'][0]['observation']['controls']}
    assert controls['right']['interactable'] is mobile
    assert all(check['passed'] for check in result['checks'])


def test_real_browser_diagnoses_transparent_and_blocked_mobile_controls(tmp_path):
    browser, root = fixture_browser(tmp_path, fixed=False)
    scenario = PlayScenario(name='手机隐藏方向键复现', device='mobile', steps=[
        dict(action='touch', selector='#start', label='开始'),
        dict(action='touch', selector='#right', duration_ms=300, label='按住右方向',
             expect=dict(area='controls', path='player.x', operator='changed')),
    ])
    result = asyncio.run(run_scenario(browser, root, tmp_path / 'evidence', scenario))
    assert not result['ok'] and result['errors']
    controls = {c['id']: c for c in result['steps'][0]['observation']['controls']}
    hidden = controls['right']
    assert hidden['width'] == hidden['height'] == 52
    assert hidden['opacity'] == 1 and hidden['effective_opacity'] == 0
    assert hidden['pointer_events'] == 'none' and not hidden['receives_pointer']
    assert not hidden['visible'] and not hidden['interactable']
    assert controls['blocked']['visible'] and not controls['blocked']['receives_pointer']
    assert controls['blocked']['hit_test']['id'] == 'cover'
    assert controls['disabled']['visible'] and not controls['disabled']['enabled']
    assert not controls['ignored']['receives_pointer']
    assert not controls['outside']['in_viewport'] and not controls['outside']['interactable']
    assert '目标不可交互' in result['errors'][0] and 'effective_opacity' in result['errors'][0]
    assert result['input_actions'] == ['touch']  # 隐藏按钮未派发触摸


MODAL_GAME = """<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
<style>body{margin:0}button{width:80px;height:48px;margin:8px}
#modal{position:fixed;inset:0;background:#123;animation:appear .3s}
#modal[hidden]{display:none}#ending{animation:grow .3s}
@keyframes appear{from{opacity:0}to{opacity:1}}
@keyframes grow{from{transform:scale(.8)}to{transform:scale(1)}}</style>
<button id="start">开始</button><button id="move">移动</button>
<button data-action="restart" id="toolbar">重开</button>
<div hidden><button data-action="restart" id="hidden">隐藏重开</button></div>
<div><button class="ambiguous">甲</button><button class="ambiguous">乙</button></div>
<div id="modal" hidden><button data-action="restart" id="ending">再来</button></div>
<script>
let phase='menu',x=0;
const modal=document.querySelector('#modal'),move=document.querySelector('#move');
const reset=()=>{phase='playing';x=0;modal.hidden=true;move.disabled=true;setTimeout(()=>{move.disabled=false;},250);};
document.querySelector('#start').onclick=reset;
document.querySelectorAll('[data-action=restart]').forEach(b=>b.onclick=reset);
document.querySelectorAll('.ambiguous').forEach((b,i)=>b.onclick=()=>{x=10+i;});
move.onclick=()=>{if(phase!=='playing'&&!BROKEN)return;x++;
  if(x===1){phase='won';if(!BROKEN){move.disabled=true;modal.hidden=false;}}};
window.__ruojingInspect=()=>({phase,x});
</script>"""


@pytest.mark.parametrize('device', ['desktop', 'mobile'])
def test_real_browser_uses_only_actionable_restart_and_records_blocked_guard(tmp_path, device):
    browser, root = fixture_browser(tmp_path, fixed=True)
    (root / 'index.html').write_text(MODAL_GAME.replace('BROKEN', 'false'), 'utf-8')
    action = 'touch' if device == 'mobile' else 'click'
    scenario = PlayScenario(name='弹窗重开与结算输入', device=device, steps=[
        dict(action=action, selector='#start', label='开始', expect=dict(area='start', value='playing')),
        dict(action=action, selector='#move', label='结算', expect=dict(area='ending', value='won')),
        dict(action=action, selector='#move', label='结算后不再移动', allow_blocked=True,
             expect=dict(area='controls', path='x', operator='unchanged')),
        dict(action=action, selector='[data-action=restart]', label='弹窗重开',
             expect=dict(area='restart', path='x', value=0)),
    ])
    result = asyncio.run(run_scenario(browser, root, tmp_path / 'evidence', scenario))
    assert result['ok'], result['errors'] or result['checks']
    assert result['input_actions'] == [action] * 3
    blocked = result['blocked_inputs'][0]
    assert blocked['step'] == 2 and not blocked['target']['enabled']
    assert blocked['target']['hit_test']['id'] == 'modal'
    ending = next(c for c in result['steps'][1]['observation']['controls'] if c['id'] == 'ending')
    assert ending['height'] >= 44 and ending['effective_opacity'] == 1
    assert result['steps'][3]['observation']['state'] == dict(phase='playing', x=0)


@pytest.mark.parametrize('selector,guard,broken', [('.ambiguous', False, False), ('#missing', True, False), ('#move', True, True)])
def test_real_browser_rejects_ambiguous_missing_and_moving_guard_targets(tmp_path, selector, guard, broken):
    browser, root = fixture_browser(tmp_path, fixed=True)
    (root / 'index.html').write_text(MODAL_GAME.replace('BROKEN', 'true' if broken else 'false'), 'utf-8')
    steps = []
    if broken:
        steps = [dict(action='click', selector='#start', label='开始'), dict(action='click', selector='#move', label='结算')]
    steps.append(dict(action='click', selector=selector, label='反例', allow_blocked=guard,
                      expect=dict(area='controls', path='x', operator='unchanged')))
    result = asyncio.run(run_scenario(browser, root, tmp_path / 'evidence', PlayScenario(name='负例不能放过', steps=steps)))
    assert not result['ok']
    if broken:
        assert not result['errors'] and not result['checks'][-1]['passed']
        assert result['steps'][-1]['observation']['state']['x'] == 2
        assert result['input_actions'] == ['click'] * 3
    else:
        assert result['errors'] and not result['input_actions']
        assert '选择器' in result['errors'][0]


def test_guard_validation_observations_and_default_scenario_identity():
    base = dict(action='click', selector='#move', label='结算冻结',
                expect=dict(area='controls', path='x', operator='unchanged'))
    for update in (dict(action='key'), dict(selector=''), dict(expect=None),
                   dict(expect=dict(area='controls', path='x', operator='equals', value=0)),
                   dict(expect=dict(area='controls', source='text', operator='unchanged'))):
        with pytest.raises(ValueError, match='allow_blocked'):
            PlayStep(**{**base, **update, 'allow_blocked': True})
    expectation = Expectation(area='controls', path='x', operator='unchanged')
    assert not check_expectation(expectation, {}, {})['passed']
    assert not check_expectation(expectation, {'state': {'x': 0}}, {'state': {'x': False}})['passed']
    assert check_expectation(expectation, {'state': {'x': 0}}, {'state': {'x': 0}})['passed']
    old = dict(name='旧场景', steps=[base])
    new = PlayScenario(**old).model_dump()
    legacy = {**new, 'steps': [{k: v for k, v in s.items() if k not in {'allow_blocked', 'selector_index'}} for s in new['steps']]}
    assert scenario_key(new) == scenario_key(legacy)
    guarded = {**new, 'steps': [{**new['steps'][0], 'allow_blocked': True}]}
    assert scenario_key(new) != scenario_key(guarded)
    indexed = {**new, 'steps': [{**new['steps'][0], 'selector_index': 0}]}
    assert scenario_key(new) != scenario_key(indexed)
    with pytest.raises(ValueError, match='selector_index'):
        PlayStep(action='inspect', label='无输入', selector_index=0)


@pytest.mark.parametrize('index,valid', [(1, True), (2, False)])
def test_real_browser_explicit_selector_index_never_guesses(tmp_path, index, valid):
    browser, root = fixture_browser(tmp_path, fixed=True)
    (root / 'index.html').write_text(MODAL_GAME.replace('BROKEN', 'false'), 'utf-8')
    scenario = PlayScenario(name='显式消除目标歧义', steps=[dict(action='click', selector='.ambiguous', selector_index=index,
        label='指定候选', expect=dict(area='controls', path='x', value=11))])
    result = asyncio.run(run_scenario(browser, root, tmp_path / 'evidence', scenario))
    assert result['ok'] is valid
    if valid:
        assert result['input_actions'] == ['click'] and result['checks'][0]['actual'] == 11
    else:
        assert 'selector_index' in result['errors'][0] and not result['input_actions']


def test_model_view_keeps_failures_and_blocked_controls_but_drops_echoed_evidence():
    import copy
    import json

    from ruojing.runtime.tools import MAX_OUTPUT
    from ruojing.tools.playtest import model_observation, model_view

    def check(step, passed, actual):
        return dict(step=step, label=f'步骤 {step}', area='progress', criterion_id=None, source='state', path='x',
                    operator='equals', value=3.0, actual=actual, previous=actual, passed=passed)

    def frame(index, state):
        return dict(file=f'frame-{index:02d}.png', label=f'画面 {index}', elapsed_ms=500, width=1440, height=900,
                    state=state, state_error='', step_index=index, url=f'/files/p/runtime/playtests/pt/frame-{index:02d}.png',
                    sha256='a' * 64)

    def control(identity, interactable, **changes):
        return {**dict(id=identity, tag='button', text=identity, x=10, y=20, width=48, height=48, display='block',
                       visibility='visible', opacity=1, effective_opacity=1, pointer_events='auto', visible=True,
                       enabled=True, in_viewport=True, receives_pointer=interactable, interactable=interactable,
                       hit_test=dict(tag='button' if interactable else 'div', id=identity if interactable else 'overlay',
                                     matches_target=interactable)), **changes}

    scenario = PlayScenario(name='完整流程', steps=[dict(action='key', key='ArrowRight', label=f'步骤 {i}',
        expect=dict(area='progress', path='x', value=3)) for i in range(20)]).model_dump()
    summary = dict(id='pt_' + 'a' * 32, name='完整流程', device='desktop', ok=False, revision='r' * 64,
        checks=[check(i, True, i) for i in range(18)] + [check(18, False, 4), check(19, True, 'x' * 500)],
        screenshots=[frame(i, dict(phase='playing', x=i)) for i in range(7)] + [frame(7, dict(log='y' * 500))],
        report_url='/files/p/runtime/playtests/pt/report.json', errors=['目标不可交互：#start'], blocked_requests=[],
        input_actions=['key'] * 20, directory='runtime/playtests/pt', scenario=scenario,
        capture_environment=dict(touch_emulation_enabled=False),
        performance=dict(mode='diagnostic_only', available=True, note='说明' * 40, environment=dict(platform='Windows'),
                         frames=dict(sample_count=300, avg_frame_ms=5.0), metrics=dict(JSHeapUsedSize=1), metric_deltas={}),
        blocked_inputs=[dict(step=3, label='冻结', target=control('move', False, enabled=False))], console_logs=[])
    observation = dict(state=dict(phase='won', x=2), stateError='', text='胜利', overflow=False, controls=[
        control('restart', True), control('dim', True, opacity=0.4, effective_opacity=0.4),
        control('start', False), control('pad', False, effective_opacity=0, visible=False)])
    original = copy.deepcopy((summary, observation))
    view, seen = model_view(summary), model_observation(observation)
    assert (summary, observation) == original
    assert {key: view[key] for key in ('id', 'ok', 'revision', 'errors', 'input_actions', 'directory',
                                       'blocked_inputs', 'capture_environment', 'console_logs')} == {
        key: summary[key] for key in ('id', 'ok', 'revision', 'errors', 'input_actions', 'directory',
                                      'blocked_inputs', 'capture_environment', 'console_logs')}
    assert 'scenario' not in view and 'report_url' not in view
    assert view['checks'][18] == summary['checks'][18]
    assert view['checks'][0] == dict(step=0, label='步骤 0', actual=0, passed=True)
    assert view['checks'][19] == dict(step=19, label='步骤 19', passed=True)
    assert view['screenshots'][0] == dict(file='frame-00.png', label='画面 0', step_index=0, state=dict(phase='playing', x=0))
    assert view['screenshots'][7] == dict(file='frame-07.png', label='画面 7', step_index=7)
    assert view['performance'] == dict(mode='diagnostic_only', available=True, frames=summary['performance']['frames'])
    controls = {item['id']: item for item in seen['controls']}
    assert controls['restart'] == dict(id='restart', tag='button', text='restart', x=10, y=20, width=48, height=48, interactable=True)
    assert controls['dim']['opacity'] == controls['dim']['effective_opacity'] == 0.4 and 'hit_test' not in controls['dim']
    assert controls['start'] == observation['controls'][2] and controls['pad'] == observation['controls'][3]
    assert {key: seen[key] for key in ('state', 'stateError', 'text', 'overflow')} == {
        key: observation[key] for key in ('state', 'stateError', 'text', 'overflow')}
    assert model_observation(None) is None
    before = len(json.dumps({**summary, 'last_observation': observation}, ensure_ascii=False))
    after = len(json.dumps({**view, 'last_observation': seen}, ensure_ascii=False))
    assert before > MAX_OUTPUT and after < MAX_OUTPUT // 2
