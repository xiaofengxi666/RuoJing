"""One blind repair on a frozen two-crate level. Default: offline controls only."""
import argparse
import asyncio
import json
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ruojing import benchmark_snapshot
from ruojing.acceptance import contract_hash
from ruojing.benchmark import save
from ruojing.design_lab import credentials
from ruojing.game_production import RUBRIC, device_rubrics
from ruojing.playtest_assets import read_json, source_revision
from ruojing.playtesting import is_controlled_visual
from ruojing.tools.playtest import verify_playtest_files
from scripts.benchmark_rail_repair import CONTROLLER, LIMITS, run_maker
from scripts.benchmark_yard_oracle import Yard, change_map, mismatch
from scripts.benchmark_yard_repair import audit, collect, frozen_game, initial_state, prepare, repair_inputs, runtime_digest

TITLE = '潮汐联运'
FIRST_RUNTIME = 'd057ce498a0478c98b61098f851fd5e67c8fd27954e9792ec0a362fd3507cd0d'
INITIAL_REVISION = 'c584a18b6050dfddc790bbdfcb258924165f32cb0e3e5a1f0c3bfd8a9c35303a'
BOARD = ['#######', '# ..  #', '#  $  #', '#  $  #', '#@    #', '#######']
HOLDOUT = ['#######', '#  .. #', '# $$  #', '#     #', '#@    #', '#######']
ROUTES = {'original': ['URRR', 'RRULURDRU', 'URRUDDRUURUL', 'RRULURDRRULLDLU', 'RRURULDLU'],
          'holdout': ['URURR', 'UURDRUDRRULLDLU', 'URUDRULLUR', 'UURDRUDRU']}
PROMPT = ('基于现有《潮汐联运》做一款可交付的推箱解谜游戏。对照 game-design.json，自行寻找并修复关卡里的死局漏判。'
          '先用 play_game 从开始用方向键探索并复现实际问题，再用 edit_file 只改 src/main.js 的通用逻辑。'
          '保留地图、连推、调参开关、观测接口、素材和所有可行解，不按位置或路线写特例，无需新增音频。'
          '每次复验若发现回归，先修正再继续。最终版复走原问题，桌面和触屏各通关重开；'
          '两端都在局内推箱步骤标 purpose=core、capture=true，展示移动前后及结局，运行时自动送审双端视觉量表。')
TRAIN_STEP = '''    const tandem = pushing && s.crates.includes(destination);
    if (tandem && !s.charge) return s;
    if (pushing && tiles[tandem ? destination + offset : destination] === '#') return s;
    const crates = s.crates.map(index => tandem || index === position ? index + offset : index);
    const next = {position, crates, steps: s.steps + 1, pushes: s.pushes + Number(pushing),
      charge: s.charge - Number(tandem)};
'''


@dataclass(frozen=True)
class Challenge:
    title: str
    board: list[str]
    holdout: list[str]
    routes: dict[str, list[str]]
    charge: int
    initial: str
    misses: tuple[int, int]

    @property
    def prompt(self):
        return PROMPT.replace(TITLE, self.title)


TRAIN = Challenge(TITLE, BOARD, HOLDOUT, ROUTES, 1, INITIAL_REVISION, (102, 106))
DOUBLE = Challenge(
    '双潮盐港',
    ['#######', '#..   #', '#     #', '# $$  #', '#@    #', '#######'],
    ['#######', '#   ..#', '# $ $ #', '#     #', '#@    #', '#######'],
    {'original': ['URR', 'UDURDRUUDDRUU', 'RUULURDDRDRUURULL', 'URURRRDLDLUUDDLUU',
                  'UDURDRUURRDLLDLUURRUL', 'URDRUUDDRURULLDLURRUL'],
     'holdout': ['URRUL', 'UURDRUDRURUL', 'UDURURDRURULDLLLURR', 'UURURRRDLULLLDRDRUDRU',
                 'UDUUURDLDRRDRURULDLURLLUR', 'UURURRRDLULLLDRDRUDRLULURDRDRU']},
    2, '55dce22ee21cd2505ed31d53dab5253e83a529b6f5b010e050dbc80772192672', (170, 123))
CHALLENGES = {'train': TRAIN, 'double': DOUBLE}


def prepare_train(game, challenge=TRAIN):
    prepare(game)
    controller = game / CONTROLLER
    source = change_map(controller.read_text('utf8'), challenge.board)
    start = source.index('    if (pushing &&')
    end = source.index('    const stuck =', start)
    source = source[:start] + TRAIN_STEP + source[end:]
    source = source.replace('steps: 0, pushes: 0', 'steps: 0, pushes: 0, charge: tuning.train_limit')
    source = source.replace('inspect: s => ({steps:', 'inspect: s => ({charge: s.charge, steps:')
    source = source.replace("['移步', s.steps]", "['连推', s.charge]")
    source = source.replace('把两箱盐推到白环货位。', '方向键或点箭头，把盐箱推入白环。两箱相邻时可连推一次。')
    source = source.replace("playing: '盐仓'", "playing: s.charge ? '沿直线推两箱会用掉连推。' : '连推已用完，只能单推。'")
    if challenge.charge == 2:
        source = source.replace('两箱相邻时可连推一次。', '相邻两箱可连推，每格扣一次，共两次。')
    controller.write_text(source, encoding='utf8', newline='\n')
    for name in ('index.html', 'DESIGN.md', 'PLAN.md'):
        file = game / name
        file.write_text(file.read_text('utf8').replace('盐丘推箱', challenge.title), encoding='utf8', newline='\n')
    tuning = read_json(game / 'tuning.json')
    tuning['parameters'].append(dict(id='train_limit', name='连推次数', unit='次', value=challenge.charge, min=0, max=2, step=1))
    save(game / 'tuning.json', tuning)
    design = read_json(game / 'game-design.json')
    design['tuning_ids'].append('train_limit')
    design.update(core_fun='选择何时连推。两箱相邻时可沿直线同时推一格，扣一次连推、计一次推箱。被挡不扣。',
                  signature='连推余量决定可行走法。重开恢复次数；关掉死局开关仍可继续移动。',
                  outcome='两箱进白环获胜。开启判负时，推动后若再也不能全部入位，立即判负并说明。体力耗尽另行结算。')
    save(game / 'game-design.json', design)
    strategies = game / 'playtests/strategies.json'
    save(strategies, dict(version=1, idle=read_json(strategies)['idle']))
    revision = source_revision(game)
    if revision != challenge.initial:
        raise ValueError('Starting project differs from the pinned train challenge')
    return revision


def win_reset(page, start):
    if (not page.get('ok') or page.get('standalone') or page.get('evidence_scope') or is_controlled_visual(page)
            or page.get('blocked_inputs') or page.get('blocked_requests') or page.get('errors')
            or page.get('entry') != 'index.html' or page.get('device') not in {'desktop', 'mobile'}):
        return False
    press = 'touch' if page['device'] == 'mobile' else 'click'
    started = moved = won = False
    for step in page['steps']:
        action = step['action']
        state = (step.get('observation') or {}).get('state') or {}
        if action.get('action') == press and action.get('selector') in {'#start', '#restart'}:
            if mismatch([start], [state]):
                return False
            if won and action['selector'] == '#restart':
                return True
            started, moved, won = True, False, False
        elif started:
            if ((press == 'click' and action.get('action') == 'key' and (action.get('key') or '').startswith('Arrow'))
                    or action.get('action') == press and action.get('selector') in {'#up', '#down', '#left', '#right'}):
                moved = True
            if moved and state.get('phase') == 'won' and state.get('parked') == 2:
                won = True
    return False


def evidence(run, store, pid, initial, challenge=TRAIN):
    result = collect(run, store, pid, initial)
    task = run['tasks'][-1] if run.get('tasks') else {}
    qa = task.get('qa') or {}
    checks = qa.get('acceptance_results', [])
    start = initial_state(Yard(challenge.board, train_limit=challenge.charge))
    checksum = contract_hash(run['acceptance'])
    current = [verify_playtest_files(store, pid, row) for row in task.get('playtests', [])
               if row.get('revision') == result['final_revision'] and row.get('run_id') == run['id']
               and row.get('contract_hash') == checksum]
    result['winning_devices'] = sorted({page['device'] for page in current if win_reset(page, start)})
    result['observed_reviews'] = {device: {key: item['score'] for key, item in rubric.items()}
                                  for device, rubric in device_rubrics(current).items()}
    result['qa'] = result['qa'] and qa.get('contract_hash') == checksum
    visual = next((row for row in checks if row['id'] == 'production_visual'), {})
    result['visual'] = dict(status=visual.get('status', 'unverified'), scores=visual.get('scores', {}))
    result['budget'] = run.get('token_budget', {})
    result['sessions'] = len(run.get('tasks', []))
    return result


def decision_receipt(folder, game, messages, tools):
    feedback = repair_inputs(messages, tools)
    if feedback is None:
        return None
    revision = source_revision(game)
    snapshot = folder / 'decisions' / revision / CONTROLLER
    snapshot.parent.mkdir(parents=True, exist_ok=True)
    if not snapshot.exists():
        shutil.copyfile(game / CONTROLLER, snapshot)
    if (benchmark_snapshot.file_hash(snapshot) != benchmark_snapshot.file_hash(game / CONTROLLER)
            or revision != source_revision(game)):
        raise ValueError('Controller changed while recording a decision')
    return dict(feedback, revision=revision, controller_sha256=benchmark_snapshot.file_hash(snapshot))


def correction(trial, passed):
    """Only count a newly broken control, seen by an editable decision, followed by a new tested revision."""
    trace = trial.get('repair_trace') or {}
    baseline = trace.get('baseline') or {}
    walk = trace.get('walk', [])
    pushes = trace.get('push', [])
    decisions = [call['repair_feedback'] for call in trial.get('calls', [])
                 if call.get('status') == 'completed' and call.get('repair_feedback') is not None]
    edits = set(trace.get('edit_steps', []))
    if (not walk or walk[0]['status'] != 'baseline' or walk[0]['revision'] != trial.get('initial_revision')
            or baseline.get('revision') != walk[0]['revision'] or baseline.get('kind') != 'train'
            or baseline.get('status') not in {'failed', 'passed'}):
        return dict(status='unverified')
    before = {item['case'] for item in baseline['failures']}
    for number, row in enumerate(walk[1:], 1):
        step = row['after_step']
        check = pushes[number - 1] if number <= len(pushes) else {}
        if step not in edits or row['revision'] == baseline['revision']:
            continue
        introduced = ['walk'] if row['status'] == 'early_loss' else []
        if (check.get('status') == 'failed' and check.get('revision') == row['revision']
                and check.get('kind') == baseline['kind'] and check.get('puzzle') == baseline.get('puzzle')
                and check.get('paths') == baseline.get('paths')):
            introduced.extend(item['case'] for item in check['failures']
                              if item['case'] in baseline['paths'] and item['case'] not in before)
        if not introduced:
            continue
        outcome = dict(status='regression', cases=introduced, after_step=step, revision=row['revision'])
        for later in walk[number + 1:]:
            edit = later['after_step']
            if (edit not in edits or not step < edit <= len(decisions)
                    or later['revision'] in {row['revision'], baseline['revision']}):
                continue
            feedback = decisions[edit - 1]
            if (feedback['can_edit'] and feedback.get('revision') == row['revision']
                    and number in feedback['rounds'] and not any(
                        number in earlier['rounds'] for earlier in decisions[:step])):
                outcome.update(status='passed' if passed else 'edited_not_passed', edit_step=edit,
                               next_revision=later['revision'], feedback_round=number)
                break
        return outcome
    return dict(status='not_exercised')


def reviewed_both_devices(trial):
    visual = trial.get('visual') or {}
    scores = visual.get('scores', {})
    if visual.get('status') != 'passed' or set(scores) != {'desktop', 'mobile'}:
        return False
    for device, rubric in scores.items():
        values = {key: item.get('score') for key, item in rubric.items()}
        if (set(values) != set(RUBRIC) or any(type(value) is not int or value not in (1, 2) for value in values.values())
                or sum(values.values()) < 8 or values != trial.get('observed_reviews', {}).get(device)):
            return False
    return True


def delivery_passed(trial, revision, initial_revision=INITIAL_REVISION):
    trace = trial.get('repair_trace') or {}
    walk = trace.get('walk') or [{}]
    push = trace.get('push') or [{}]
    budget = trial.get('budget') or {}
    usage = sum(trial['usage'].values())
    return bool(trial.get('sessions') == 1 and trial['run_status'] == 'completed' and trial['qa'] and trial['replayed']
                and trial.get('winning_devices') == ['desktop', 'mobile']
                and (trace.get('baseline') or {}).get('revision') == trial['initial_revision'] == initial_revision
                and trace.get('termination') == 'verified_delivery' and trace.get('edit_steps')
                and trial['final_revision'] == revision == walk[-1].get('revision') == push[-1].get('revision')
                and walk[-1].get('status') == 'preserved' and push[-1].get('status') == 'passed'
                and push[-1].get('kind') == 'train' and reviewed_both_devices(trial) and not trial.get('timed_out')
                and trial['usage_complete'] and 0 < trial['requests'] == trial.get('responses') == len(trial['calls']) <= LIMITS['requests']
                and 0 < usage == budget.get('used') == sum(budget.get('phase_used', {}).values()) <= LIMITS['tokens']
                and budget.get('unknown_requests') == 0 and trial['seconds'] <= LIMITS['seconds'])


async def execute(args):
    folder = args.output
    initial = folder / 'initial'
    digest = runtime_digest()
    if args.live and args.runtime != digest:
        raise ValueError('Runtime changed before the metered trial')
    challenge = CHALLENGES[args.challenge]
    mode = ('live' if args.first_trial else 'development') if args.live else 'replay' if args.candidate else 'controls'
    plan = dict(title=challenge.title, prompt=challenge.prompt, initial=prepare_train(initial, challenge),
                runtime=digest, limits=LIMITS, mode=mode, challenge=args.challenge,
                routes=challenge.routes, holdout=challenge.holdout, quality='low', require_visual_review=True,
                **benchmark_snapshot.provenance(folder))
    if mode == 'development':
        plan['development_runtime'] = digest
        if challenge is TRAIN:
            plan['original_runtime'] = FIRST_RUNTIME
    save(folder / 'plan.json', plan)
    report = dict(mode=mode, plan_sha256=benchmark_snapshot.file_hash(folder / 'plan.json'), passed=False)
    try:
        checks = report['controls'] = await audit(args.browser, initial, folder / 'before', baseline=True,
                                                   routes=challenge.routes, holdout=challenge.holdout)
        if (tuple(len(row['rules']['failures']) for row in checks.values()) != challenge.misses
                or any((item.get('field'), item.get('expected'), item.get('actual')) != ('phase', 'lost', 'playing')
                       for row in checks.values() for item in row['rules']['failures'])
                or not all(page['passed'] for row in checks.values() for page in row['pages'])):
            raise ValueError('Starting controls did not reproduce')
        if not args.live and not args.candidate:
            report['passed'] = True
            return 0
        if args.live:
            config = credentials(args.env_file)
            target = urlsplit(config['base_url'])
            if (target.scheme, target.netloc, config['model']) != ('https', 'api.orange30.top', 'gpt-6.3-astra'):
                raise ValueError('Configured model or endpoint differs from this trial')
            trial = report['maker'] = dict(model=config['model'])
            game = await run_maker(args, config, folder, trial, title=challenge.title, prompt=challenge.prompt,
                                   observe_game=lambda game, messages, tools: decision_receipt(folder, game, messages, tools),
                                   require_visual_review=True,
                                   collect=lambda run, store, pid: evidence(run, store, pid, initial, challenge))
            save(folder / 'report.json', report)
        else:
            game = shutil.copytree(initial, folder / 'candidate')
            shutil.copyfile(args.candidate, game / CONTROLLER)
        revision = report['candidate'] = source_revision(game)
        report['scope'] = frozen_game(initial, game)
        if report['scope']:
            revised = report['revised'] = await audit(args.browser, game, folder / 'after',
                                                       routes=challenge.routes, holdout=challenge.holdout)
            report['behavior'] = all(item['rules']['passed'] and all(page['passed'] for page in item['pages'])
                                     for item in revised.values())
            report['passed'] = report['behavior'] and (not args.live or delivery_passed(trial, revision, challenge.initial))
        return 0 if report['passed'] else 1
    finally:
        if 'maker' in report:
            report['correction'] = correction(report['maker'], report['passed'])
        save(folder / 'report.json', report)
        print(report['mode'], 'passed:', report['passed'], 'correction:', report.get('correction', {}).get('status'), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--browser', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--challenge', choices=CHALLENGES, default='train')
    parser.add_argument('--first-trial', action='store_true', help='Record the inaugural double challenge, not a development run')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--live', action='store_true')
    mode.add_argument('--candidate', type=Path)
    parser.add_argument('--env-file', type=Path)
    parser.add_argument('--runtime')
    parser.add_argument('--direct', action='store_true')
    args = parser.parse_args()
    if args.first_trial and (not args.live or args.challenge != 'double'):
        parser.error('Only a new double challenge can be a live first trial')
    if not args.browser.is_file() or args.candidate and not args.candidate.is_file():
        parser.error('Browser or candidate not found')
    if args.live and not (args.env_file and args.runtime):
        parser.error('Live trial requires --env-file and --runtime')
    args.output = args.output.resolve()
    if args.live:
        result = benchmark_snapshot.launch(__file__, args.output)
        if result is not None:
            return result
    benchmark_snapshot.prepare_output(args.output)
    return asyncio.run(execute(args))


if __name__ == '__main__':
    sys.exit(main())
