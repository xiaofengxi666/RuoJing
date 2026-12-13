import asyncio
import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from conftest import call, reply
from ruojing.game_production import RUBRIC
from ruojing.playtesting import PlayScenario, planned_captures
from ruojing.runtime.starter_regression import _push_issue, _witness, outcome_route, photographed_outcomes, review_outcomes
from ruojing.runtime.team import Team
from ruojing.starter_push import probe_pushes, push_identity, replay_targets
from ruojing.starter_train import train_fork
from ruojing.tools.playtest import PLAYTEST_PAGE_LIMIT, verify_playtest_files
from scripts.benchmark_train_repair import (BOARD, CONTROLLER, DOUBLE, HOLDOUT, TRAIN, correction, decision_receipt,
                                            delivery_passed, evidence, prepare_train, win_reset)
from scripts.benchmark_yard_oracle import Yard, audit_rules, change_map
from scripts.benchmark_yard_repair import expected, initial_state, scenario
from test_yard_repair_benchmark import page_for
from yard_repair_control import reference_source


SEARCH = '''const solved = new Map();
function canFinish(start, game) {
  const key = state => [state.position, ...[...state.crates].sort(), state.charge].join(':');
  const queue = [start];
  const seen = new Set([key(start)]);
  for (const state of queue) {
    if (parked(state) === docks.size || solved.get(key(state))) {
      solved.set(key(start), true);
      return true;
    }
    if (solved.has(key(state))) continue;
    for (const action of Object.keys(directions)) {
      const next = game.step(state, action, true);
      if (!seen.has(key(next))) {
        seen.add(key(next));
        queue.push(next);
      }
    }
  }
  for (const item of seen) solved.set(item, false);
  return false;
}'''


def fixed(source):
    start = source.index('function deadlockedCrate(')
    stop = source.index('\n\nmount({', start)
    body = source[:start] + SEARCH + source[stop:]
    return (body.replace('step(s, id)', 'step(s, id, probing = false)')
            .replace('    const stuck =', '    if (probing) return next;\n    const stuck =')
            .replace('crates.some(deadlockedCrate)', 'pushing && !canFinish(next, this)')
            .replace('木箱卡在墙角。', '无法全部送达。'))


@pytest.mark.parametrize('board', [BOARD, HOLDOUT, [row[::-1] for row in BOARD]])
def test_same_physical_position_needs_different_decisions(board):
    yard = Yard(board, train_limit=1)
    routes = train_fork(board, 30)
    assert len(routes) == 6
    for name, path, state, pushes, phase in routes:
        trace = list(yard.trace(path, strict=name != 'disabled'))
        assert len(trace) == len(path)
        assert trace[-1] == dict(phase=phase, steps=len(path), position=state[0], crates=sorted(state[1]),
                                 energy=30 - len(path), parked=len(state[1] & yard.goals), pushes=pushes, charge=state[2])
    assert routes[1][2][:2] == routes[2][2][:2]
    assert routes[1][2][2] == 0 and routes[2][2][2] == 1
    assert routes[1][1] == routes[-1][1] and routes[3][1].startswith(routes[2][1])
    assert routes[4][1].startswith(routes[0][1])
    assert not train_fork(board, 4)


def test_spent_route_is_a_replay_obligation_even_on_a_wall_with_docks(tmp_path):
    prepare_train(tmp_path)
    squares, spent = replay_targets(tmp_path, push_identity(tmp_path))
    yard = Yard(BOARD, train_limit=1)
    assert spent == {'RRULURDRU': 0}
    path, = spent
    states = expected(yard, path)[:-1]
    states[-1]['phase'] = 'playing'
    page = page_for(scenario('desktop', path, reset=False), states)
    page['scenario'] = dict(seed=17)
    assert not _witness(page, squares)
    witness = _witness(page, squares, spent)
    assert witness['inputs'][-1]['state']['charge'] == 0
    page['steps'][-1]['observation']['state']['charge'] = 1
    assert not _witness(page, squares, spent)


@pytest.mark.parametrize('device', ['desktop', 'mobile'])
def test_win_reset_requires_input_and_a_replenished_tandem_push(device):
    yard = Yard(BOARD, train_limit=1)
    start = initial_state(yard)
    for path, won in [('RRURULDLU', True), ('RRULURDRU', False)]:
        page = page_for(scenario(device, path, reset=True), expected(yard, path))
        page['entry'] = 'index.html'
        assert win_reset(page, start) == won
        assert not win_reset(dict(page, evidence_scope='choice_preview'), start)
        assert not win_reset(dict(page, steps=page['steps'][:-1]), start)
        page['steps'][-1]['observation']['state']['charge'] = 0
        assert not win_reset(page, start)


@pytest.mark.parametrize('board,branches,misses', [(BOARD, 388, 102), (HOLDOUT, 405, 106)])
def test_blind_train_controls_are_discriminating(tmp_path, board, branches, misses):
    prepare_train(tmp_path)
    module = tmp_path / CONTROLLER
    source = change_map(module.read_text('utf8'), board)
    module.write_text(source, encoding='utf8')
    tuning = {item['id']: item['value'] for item in json.loads((tmp_path / 'tuning.json').read_text('utf8'))['parameters']}
    puzzle = push_identity(tmp_path)
    assert puzzle
    first = audit_rules(source, tuning)
    assert sum(first['pushes'].values()) == branches and len(first['failures']) == misses
    assert all(item['actual'] == 'playing' and item['expected'] == 'lost' for item in first['failures'])
    original = asyncio.run(probe_pushes(tmp_path, puzzle))
    assert [issue['case'] for issue in original['failures']] == ['spent']
    module.write_text(reference_source(source), encoding='utf8')
    broken = asyncio.run(probe_pushes(tmp_path, puzzle))
    assert {issue['case'] for issue in broken['failures']} >= {'fresh', 'rescue'}
    module.write_text(fixed(source), encoding='utf8')
    good = asyncio.run(probe_pushes(tmp_path, puzzle))
    assert good['paths'] == broken['paths'] == original['paths'] and good['status'] == 'passed'
    result = audit_rules(fixed(source), tuning)
    assert result['guards'] == 6 and result['passed'], result['failures'][:2]


def capped(source):
    return fixed(source).replace('!canFinish(next, this)', '!canFinish({...next, charge: Math.min(next.charge, 1)}, this)')


@pytest.mark.parametrize('board,branches,misses', [(DOUBLE.board, 862, 170), (DOUBLE.holdout, 632, 123)])
def test_double_charge_requires_both_thresholds_and_unchanged_winning_routes(tmp_path, board, branches, misses):
    prepare_train(tmp_path, DOUBLE)
    module = tmp_path / CONTROLLER
    source = change_map(module.read_text('utf8'), board)
    tuning = {item['id']: item['value'] for item in json.loads((tmp_path / 'tuning.json').read_text('utf8'))['parameters']}
    yard = Yard(board, train_limit=2)
    routes = train_fork(board, 30, 2)
    assert len(routes) == 12
    for name, path, state, pushes, phase in routes:
        trace = list(yard.trace(path, strict=not name.endswith('disabled')))
        assert len(trace) == len(path)
        assert trace[-1] == dict(phase=phase, steps=len(path), position=state[0], crates=sorted(state[1]),
                                 energy=30 - len(path), parked=len(state[1] & yard.goals), pushes=pushes, charge=state[2])
    for index, charge in [(1, 1), (7, 0)]:
        spent, fresh = routes[index][2], routes[index + 1][2]
        assert spent[:2] == fresh[:2] and (spent[2], fresh[2]) == (charge, charge + 1)
    for candidate, cases, failures in [(source, {'spent', 'last_spent'}, misses),
                                       (capped(source), {'fresh', 'rescue'}, 6), (fixed(source), set(), 0)]:
        module.write_text(candidate, encoding='utf8')
        report = asyncio.run(probe_pushes(tmp_path, push_identity(tmp_path)))
        assert {item['case'] for item in report['failures']} == cases
        if 'last_spent' in cases:
            issue = _push_issue(dict(report, failures=report['failures'][1:]))
            assert report['paths']['last_rescue'] in issue and report['paths']['last_spent'] in issue
        audit = audit_rules(candidate, tuning)
        assert sum(audit['pushes'].values()) == branches and audit['guards'] == 6
        assert len(audit['failures']) == failures
        if 'fresh' in cases:
            assert all(item['expected'] == 'playing' and item['actual'] == 'lost' for item in audit['failures'])


def test_double_charge_replay_checks_far_box_and_remaining_charge(tmp_path):
    prepare_train(tmp_path, DOUBLE)
    squares, spent = replay_targets(tmp_path, push_identity(tmp_path))
    assert set(spent.values()) == {0, 1}
    for path, charge in {'URR': 0, **spent}.items():
        states = expected(Yard(DOUBLE.board, train_limit=2), path)[:-1]
        states[-1]['phase'] = 'playing'
        page = dict(page_for(scenario('desktop', path, reset=False), states), scenario=dict(seed=17))
        witness = _witness(page, squares, spent)
        assert len(witness['inputs']) == len(states) and witness['inputs'][-1]['state']['charge'] == charge
        page['steps'][-1]['observation']['state']['charge'] = 2
        assert not _witness(page, squares, spent)


def win(device, challenge=TRAIN):
    path, first = ('RRURULDLU', 3) if challenge is TRAIN else ('RUULURDDRDRUURULL', 2)
    spec = scenario(device, path, reset=True).model_dump(exclude_defaults=True)
    for index, area, field, value in [(0, 'start', 'phase', 'playing'), (1, 'controls', 'steps', 1),
                                      (first, 'progress', 'pushes', 1), (-2, 'ending', 'phase', 'won'),
                                      (-1, 'restart', 'charge', challenge.charge)]:
        spec['steps'][index]['expect'] = dict(area=area, path=field, value=value)
    spec['steps'][first].update(purpose='core', capture=True)
    return call('play_game', **spec)


@pytest.mark.parametrize('device', ['desktop', 'mobile'])
def test_visual_contrast_uses_actual_deadlock_with_matching_charge_and_seed(device):
    yard = Yard(BOARD, train_limit=1)
    path = 'RRULURDRU'
    miss = expected(yard, path)[:-1]
    miss[-1]['phase'] = 'playing'
    opening = page_for(scenario('desktop', path, reset=False), miss)
    opening['scenario'] = dict(seed=123)
    witness = _witness(opening, set(), path)
    victory = PlayScenario.model_validate_json(win(device).arguments).model_copy(update=dict(seed=123))
    states = expected(yard, 'RRURULDLU')
    page = dict(page_for(victory, states), scenario=victory.model_dump())
    assert not photographed_outcomes(page, witness)
    assert not outcome_route(page, dict(witness, seed=42))
    assert not outcome_route(dict(page, evidence_scope='choice_preview'), witness)
    route = outcome_route(page, witness)
    assert route.seed == 123 and route.device == device
    assert len(planned_captures(route.steps)) <= 7
    assert all(step.action == ('touch' if device == 'mobile' else 'key') for step in route.steps[-len(path):])
    paired = dict(page_for(route, states + expected(yard, path)[1:-1]), scenario=route.model_dump())
    assert photographed_outcomes(paired, witness)
    assert not photographed_outcomes(paired, dict(witness, seed=42))
    altered = deepcopy(paired)
    altered['steps'][-1]['action']['action'] = 'inspect'
    assert not photographed_outcomes(altered, witness)
    assert not photographed_outcomes(dict(paired, screenshots=paired['screenshots'][:-1]), witness)
    paired['steps'][-1]['observation']['state']['charge'] = 1
    assert not photographed_outcomes(paired, witness)
    page['steps'][-1]['observation']['state']['charge'] = 0
    assert not outcome_route(page, witness)


def test_extra_capture_respects_page_ceiling_and_cannot_feed_itself():
    yard = Yard(BOARD, train_limit=1)
    missed = expected(yard, 'URRR')[:-1]
    missed[-1]['phase'] = 'playing'
    opening = dict(page_for(scenario('desktop', 'URRR', reset=False), missed), scenario={})
    witness = _witness(opening, {26})
    victory = PlayScenario.model_validate_json(win('desktop').arguments)
    page = dict(page_for(victory, expected(yard, 'RRURULDLU')), scenario=victory.model_dump())
    attempts = []

    async def fail_capture(request, key):
        attempts.append(key)
        return False, SimpleNamespace(artifacts=[])

    state = dict(used_playtest_pages=PLAYTEST_PAGE_LIMIT)
    agent = SimpleNamespace(ctx=SimpleNamespace(state=state), execution={}, result=SimpleNamespace(artifacts=[]),
                            _call_scope=lambda: {'play_game'}, _call=fail_capture, _checkpoint=lambda: None,
                            max_task_seconds=360, _elapsed=lambda: 0)
    assert asyncio.run(review_outcomes(agent, 'revision', [page], witness)) is None
    assert not attempts
    state['used_playtest_pages'] = 0
    for identity in ('first', 'second'):
        assert asyncio.run(review_outcomes(agent, 'revision', [dict(page, id=identity)], witness)) is None
    assert attempts == ['delivery-outcomes:revision:desktop']


@pytest.mark.parametrize('challenge,loss,regression,frame_label', [(TRAIN, 'URRR', reference_source, '3-up'),
                                                                   (DOUBLE, 'URR', capped, '2-up')])
def test_real_browser_loop_rejects_regression_and_reviews_both_devices(services, tmp_path, challenge, loss, regression,
                                                                      frame_label):
    initial = tmp_path / 'before'
    revision = prepare_train(initial, challenge)
    source = (initial / CONTROLLER).read_text('utf8')
    broken = regression(source)
    route = scenario('desktop', loss, reset=False).model_dump(exclude_defaults=True)
    route['steps'][-1]['expect'] = dict(area='ending', path='phase', value='lost')
    actions = [reply('', call('play_game', **route)),
               reply('', call('edit_file', path=CONTROLLER, edits=[dict(old=source, new=broken)])),
               reply('', call('edit_file', path=CONTROLLER, edits=[dict(old=broken, new=fixed(source))])),
               reply('', call('engine_validate'), call('engine_run'), call('play_game', **route),
                     win('desktop', challenge), win('mobile', challenge))]
    for action, (prompt, completion) in zip(actions, [(18620, 148), (20366, 716), (21106, 883), (27802, 147)], strict=True):
        action.usage = dict(prompt_tokens=prompt, completion_tokens=completion)
    calls = []

    def script(messages, tools):
        receipt = decision_receipt(tmp_path, service.storage.game_dir(pid), messages, tools)
        calls.append(dict(status='completed', repair_feedback=receipt))
        if len(calls) == 1:
            assert '末步最多七张' in messages[-1]['content'] and '胜负对照' in messages[-1]['content']
            assert all(path not in messages[-1]['content'] for paths in challenge.routes.values() for path in paths)
        if not tools:
            content = messages[0]['content']
            assert any(f'原路线复走 {len(loss)}' in part.get('text', '') for part in content)
            frame = next(part['text'].split(' ')[1].split('：')[0] for part in content
                         if part.get('text', '').startswith('当前截图 ') and frame_label in part['text'])
            rubric = {key: dict(score=2, frame=frame, reason='离线评审对照') for key in RUBRIC}
            review = reply(json.dumps(dict(observations='脚本对照', issues=[], limitations='非模型评审', production_rubric=rubric)))
            prompt, completion = [(15788, 1477), (6630, 1094)][len(calls) - 5]
            review.usage = dict(prompt_tokens=prompt, completion_tokens=completion)
            return review
        if len(calls) == 3:
            assert '开工版通过、本版新失败' in messages[-1]['content'] and '连推回归' in messages[-1]['content']
        if len(calls) > len(actions):
            return reply('提交已完成的验证。')
        return actions[len(calls) - 1]

    service = services(script)
    service.settings.update(dict(agent=dict(max_run_tokens=150000, budget_cost_weighted=False, max_task_seconds=360)))
    project = service.storage.create_project(challenge.title, 'web', '2d')
    if not service.engine_for(project).browser():
        pytest.skip('Chromium unavailable')
    pid = project['id']
    prepare_train(service.storage.game_dir(pid), challenge)

    async def run_case():
        team = Team(service)
        run = team.start(pid, challenge.prompt, mode='agent', creation_stage='deliver', quality='low', knowledge_enabled=False,
                         game_wiki_enabled=False, generation_options={'image': False, 'model3d': False}, require_visual_review=True)
        await team.active[run['id']]
        return run

    run = asyncio.run(run_case())
    proof = evidence(run, service.storage, pid, initial, challenge)
    no_qa = dict(run, tasks=[dict(run['tasks'][-1], qa=None)])
    interrupted = evidence(no_qa, service.storage, pid, initial, challenge)
    assert not interrupted['qa'] and interrupted['visual'] == dict(status='unverified', scores={})
    assert interrupted['winning_devices'] == ['desktop', 'mobile']
    assert interrupted['observed_reviews'] == {device: dict.fromkeys(RUBRIC, 2) for device in ('desktop', 'mobile')}
    proof.update(initial_revision=revision, calls=calls, usage_complete=True, usage=run['usage'], requests=len(calls),
                 responses=len(calls), seconds=120)
    assert proof['qa'], (run.get('error'), run['tasks'][-1].get('qa', {}).get('summary'), proof['repair_trace'])
    assert delivery_passed(proof, proof['final_revision'], revision) and proof['replayed'] == [loss]
    failed = calls[2]['repair_feedback']['revision']
    assert (tmp_path / 'decisions' / failed / CONTROLLER).read_text('utf8') == broken
    assert len(calls) == 6 and proof['budget']['phase_used'] == dict(build=89788, verify=24989, repair=0)
    reviewed = [verify_playtest_files(service.storage, pid, row) for row in run['tasks'][-1]['playtests'] if row.get('visual_review')]
    assert sorted(row['device'] for row in reviewed) == ['desktop', 'mobile']
    for report in reviewed:
        frames = set(report['visual_review']['rubric_frames'])
        phases = [report['steps'][shot['step_index']]['observation']['state']['phase'] for shot in report['screenshots']
                  if shot['file'] in frames and shot['step_index'] >= 0]
        assert phases[-3:] == ['playing', 'playing', 'lost'] and 'won' in phases
    assert not delivery_passed(dict(proof, winning_devices=['desktop']), proof['final_revision'], revision)
    for changes in [dict(seconds=361), dict(responses=5), dict(budget=dict(proof['budget'], used=1)),
                    dict(observed_reviews={})]:
        assert not delivery_passed(dict(proof, **changes), proof['final_revision'], revision)
    invalid = deepcopy(proof)
    invalid['visual']['scores']['mobile']['feedback']['score'] = None
    assert not delivery_passed(invalid, proof['final_revision'], revision)
    assert correction(proof, True)['status'] == 'passed'
    assert correction(proof, False)['status'] == 'edited_not_passed'
    for field, value in [('can_edit', False), ('rounds', []), ('rounds', [2]), ('revision', revision)]:
        invalid = deepcopy(proof)
        invalid['calls'][2]['repair_feedback'][field] = value
        assert correction(invalid, True)['status'] == 'regression'
    invalid = deepcopy(proof)
    invalid['repair_trace']['push'][0]['failures'] = [{'case': 'spent'}]
    assert correction(invalid, True)['status'] == 'not_exercised'
    invalid = deepcopy(proof)
    invalid['repair_trace']['edit_steps'] = [2]
    assert correction(invalid, True)['status'] == 'regression'
    invalid = deepcopy(proof)
    invalid['calls'][1]['repair_feedback']['rounds'] = [1]
    assert correction(invalid, True)['status'] == 'regression'
    invalid = deepcopy(proof)
    invalid['repair_trace']['walk'][-1]['revision'] = revision
    assert correction(invalid, True)['status'] == 'regression'
