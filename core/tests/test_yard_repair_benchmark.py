import json
import shutil

import pytest

from ruojing.template_catalog import catalog
from scripts.benchmark_yard_oracle import HOLDOUT, Yard, audit_rules, change_map, layout, mismatch, simulator
from scripts.benchmark_yard_repair import (BASE, CONTROLLER, INITIAL, ROUTES, TEMPLATE, assess, expected, frozen_game,
                                           prepare, repair_inputs, scenario, trial_mode, witness)
from yard_repair_control import reference_source


@pytest.fixture(scope='module')
def original(tmp_path_factory):
    game = tmp_path_factory.mktemp('yard')
    prepare(game)
    params = json.loads((game / 'tuning.json').read_text('utf8'))['parameters']
    return (game / CONTROLLER).read_text('utf8'), {row['id']: row['value'] for row in params}


@pytest.mark.parametrize('hidden', [False, True])
def test_shipped_yard_recognizes_deadlocks_and_preserves_winning_pushes(original, hidden):
    _, files, _ = next(catalog([TEMPLATE]))
    source = files[CONTROLLER].decode().replace('\r\n', '\n')
    params = {row['id']: row['value'] for row in json.loads(files['tuning.json'])['parameters']}
    assert layout(source) == layout(original[0]) and params == original[1]
    result = audit_rules(change_map(source, HOLDOUT) if hidden else source, params)
    assert result['passed'], result['failures'][:3]


@pytest.mark.parametrize('path', ['URUDDRUU', 'URUDRDRUU'])
def test_boxes_competing_for_one_reachable_dock_are_a_joint_deadlock(path):
    _, files, _ = next(catalog([TEMPLATE]))
    module = change_map(files[CONTROLLER].decode().replace('\r\n', '\n'), HOLDOUT)
    tuning = {row['id']: row['value'] for row in json.loads(files['tuning.json'])['parameters']}
    play = simulator(module, tuning)
    states = list(Yard(HOLDOUT).trace(path))
    assert states[-2]['phase'] == 'playing' and states[-1]['phase'] == 'lost'
    assert states[-1]['energy'] > 0 and all(index // len(HOLDOUT[0]) == 1 for index in states[-1]['crates'])
    assert play(path) == states
    assert play(path, strict=False)[-1]['phase'] == 'playing'


def test_changed_runtime_requires_a_separate_pinned_development_trial():
    revision = 'a' * 64
    assert trial_mode(BASE) == 'live'
    with pytest.raises(ValueError, match='refusing'):
        trial_mode(revision)
    with pytest.raises(ValueError, match='refusing'):
        trial_mode(revision, 'b' * 64)
    assert trial_mode(revision, revision) == 'development'


def test_feedback_receipt_does_not_count_game_text_or_export_messages():
    text = '第 2 次解谜复验未通过（非 QA）。不应保存这段文字'
    messages = [dict(role=role, content=text) for role in ('tool', 'assistant', 'system')]
    messages.append(dict(role='user', content=[dict(type='text', text=text)]))
    tools = [dict(function=dict(name='play_game'))]
    assert repair_inputs(messages, tools) == dict(rounds=[], can_edit=False)
    messages.append(dict(role='user', content=text))
    assert repair_inputs(messages, tools) == dict(rounds=[2], can_edit=False)
    assert repair_inputs(messages, None) is None


def test_same_push_is_irreversible_in_original_and_winnable_along_the_wall_in_holdout(original):
    yard = Yard(layout(original[0]))
    unseen = Yard(HOLDOUT)
    assert yard.solve(yard.initial) == 'URRLLURR'
    assert list(yard.trace('URU'))[-1]['phase'] == 'lost'
    step = list(unseen.trace('URU'))[-1]
    assert step['phase'] == 'playing'
    state = (step['position'], frozenset(step['crates']))
    assert list(unseen.trace('URU' + unseen.solve(state)))[-1]['phase'] == 'won'
    for name, board in [('original', yard), ('holdout', unseen)]:
        assert {expected(board, path)[-2]['phase'] for path in ROUTES[name]} == {'won', 'lost'}


@pytest.mark.parametrize('hidden,counts,misses', [(False, (38, 48, 2), 38), (True, (64, 122, 2), 53)])
def test_natural_faults_and_shortest_prefix_enumeration(original, hidden, counts, misses):
    module, tuning = original
    if hidden:
        module = change_map(module, HOLDOUT)
    result = audit_rules(module, tuning)
    assert not result['passed']
    assert tuple(result['pushes'].values()) == counts
    assert len(result['failures']) == misses
    assert all(item['field'] == 'phase' and item['actual'] == 'playing' and item['phase'] == 'lost'
               for item in result['failures'])


def test_blanket_wall_loss_rejects_recoverable_positions(original):
    module, tuning = original
    overfixed = change_map(module, HOLDOUT).replace('return (wall(-1) || wall(1)) &&',
                                                    'return (wall(-1) || wall(1)) ||')
    result = audit_rules(overfixed, tuning)
    assert any(row['path'] == 'URU' and row['actual'] == 'lost' and row['expected'] == 'playing'
               for row in result['failures'])


@pytest.mark.parametrize('hidden', [False, True])
def test_forward_search_control_matches_reverse_oracle_on_both_boards(original, hidden):
    source, tuning = original
    module = reference_source(source)
    result = audit_rules(change_map(module, HOLDOUT) if hidden else module, tuning)
    assert result['passed'], result['failures'][:3]


def page_for(spec, states):
    return dict(ok=True, device=spec.device, input_actions=[step.action for step in spec.steps],
                screenshots=[dict(step_index=index) for index, step in enumerate(spec.steps) if step.capture],
                steps=[dict(action=step.model_dump(), observation=dict(state=row.copy(), text='箱子卡死' if row['phase'] == 'lost' else ''))
                       for step, row in zip(spec.steps, states, strict=True)])


@pytest.mark.parametrize('device', ['desktop', 'mobile'])
def test_evidence_needs_the_actual_inputs_and_state_not_the_step_count(original, device):
    yard = Yard(layout(original[0]))
    spec = scenario(device, 'URU', reset=False)
    states = expected(yard, 'URU')[:-1]
    states[-1]['phase'] = 'playing'
    page = page_for(spec, states)
    assert witness(page, yard) == dict(path='URU', phase='playing')
    assert witness(page, Yard(HOLDOUT)) is None
    assert witness(dict(page, evidence_scope='choice_preview'), yard) is None
    assert witness(dict(page, errors=['script error']), yard) is None
    wrong_input = page_for(spec, states)
    wrong_input['steps'][1]['action'].update(key='ArrowLeft', selector='#left')
    assert assess(wrong_input, spec, states)['reason'] == 'input'
    page['steps'][2]['observation']['state']['position'] += 1
    assert witness(page, yard) is None


def test_browser_must_show_the_loss_and_reset_the_whole_game(original):
    board = Yard(layout(original[0]))
    spec = scenario('mobile', 'URU', reset=True)
    states = expected(board, 'URU')
    page = page_for(spec, states)
    assert assess(page, spec, states)['passed']
    assert witness(page, board) == dict(path='URU', phase='lost')
    assert not assess(dict(page, screenshots=[]), spec, states)['passed']
    assert not assess(dict(page, blocked_inputs=[1]), spec, states)['passed']
    page['steps'][-1]['observation']['state']['energy'] = 27
    assert assess(page, spec, states)['field'] == 'energy'
    page['steps'][-1]['observation']['state'] = INITIAL
    page['steps'][-2]['observation']['text'] = '体力已用尽'
    assert assess(page, spec, states)['reason'] == 'missing_explanation'
    assert mismatch([dict(steps=1)], [dict(steps=True)])['field'] == 'steps'


def test_scope_rejects_no_change_board_edits_and_tuning_edits(tmp_path):
    game = tmp_path / 'original'
    prepare(game)
    candidate = shutil.copytree(game, tmp_path / 'candidate')
    assert not frozen_game(game, candidate)
    module = candidate / CONTROLLER
    original = module.read_text('utf8')
    module.write_text('invalid', encoding='utf8')
    assert not frozen_game(game, candidate)
    module.write_text(change_map(original, HOLDOUT), encoding='utf8')
    assert not frozen_game(game, candidate)
    module.write_text(original + '\n', encoding='utf8')
    assert frozen_game(game, candidate)
    (candidate / 'tuning.json').write_text('{}', encoding='utf8')
    assert not frozen_game(game, candidate)
