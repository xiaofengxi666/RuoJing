"""Blind maker trial on the frozen original Salt Yard puzzle. Default: offline controls only."""
import argparse
import asyncio
import hashlib
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ruojing import benchmark_snapshot
from ruojing.benchmark import save
from ruojing.design_lab import credentials
from ruojing.history import manifest_revision
from ruojing.playtest_assets import read_json, source_manifest, source_revision
from ruojing.playtesting import PlayScenario, run_scenario
from ruojing.runtime.plan_tasks import task_session_id
from ruojing.runtime.rollout import SessionJournal, rollout_dir
from ruojing.template_catalog import write_game
from ruojing.tools.playtest import verify_playtest_files
from scripts.benchmark_rail_repair import CONTROLLER, LIMITS, run_maker
from scripts.benchmark_yard_oracle import HOLDOUT, LIMIT, MOVES, Yard, audit_rules, change_map, layout, mismatch

BASE = 'fd5bdba85682409cf729c2518546e2a7a1b5a07abbba37a60341a4295452f5ff'
TEMPLATE = 'tpl_000000001006'
ORIGINAL = Path(__file__).parent / 'fixtures' / 'yard-original.zip'
SCAFFOLD = frozenset('vendor/ruojing-' + name for name in (
    'bootstrap.js', 'juice.js', 'movement.js', 'synth.js', 'ui.css', 'ui.js'))
ORIGINAL_REVISION = '52c2d87a6af70200337564fab4a2e8bb7b89b0127c6220deeaf9632a69d10839'
INITIAL_REVISION = '3eec95157517043994e02968fa6b5e015d5b82e2cb447ee7278bd542e205d144'
PROMPT = ('基于现有《盐丘推箱》做一款可交付的推箱解谜游戏。对照 game-design.json 里向玩家承诺的体验，'
          '自己找出并修复一个会让玩家白费操作的关卡问题。先用 play_game 探索正常通关之外的走法并复现问题，'
          '再用 edit_file 只改 src/main.js 的通用逻辑，复走同一串输入确认，最后做桌面和触屏通关与重开验收。'
          '保留地图、现有操作、调参开关、观测接口、素材与能够通关的走法，不按特定位置或操作序列写特例，无需新增音频。')
ROUTES = {'original': ['URU', 'UURD', 'RRUL', 'URRR', 'URRLLURR', 'UURRLLDRR'],
          'holdout': ['URUDRULLURR', 'URRLULURR', 'UURD', 'RRUL']}
INITIAL = dict(steps=0, pushes=0, position=29, parked=0, energy=LIMIT, phase='playing', overflow=False)


def runtime_digest():
    root = benchmark_snapshot.ROOT
    files = {path.relative_to(root).as_posix(): benchmark_snapshot.file_hash(path)
             for path in benchmark_snapshot.inputs(root) if not path.relative_to(root).as_posix().startswith('core/scripts/benchmark')}
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def trial_mode(digest, development_runtime=None):
    if digest != (development_runtime or BASE):
        raise ValueError('Runtime differs from the pinned snapshot; refusing live run')
    return 'development' if development_runtime else 'live'


def prepare(game):
    with zipfile.ZipFile(ORIGINAL) as archive:
        files = {info.filename.replace('\\', '/'): archive.read(info) for info in archive.infolist()}
        if len(files) != len(archive.infolist()):
            raise ValueError('Duplicate Salt Yard fixture entries')
    manifest = {name: {'hash': hashlib.sha256(data).hexdigest()} for name, data in files.items()}
    if manifest_revision(manifest) != INITIAL_REVISION:
        raise ValueError('Salt Yard starting project differs from the frozen baseline')
    if manifest_revision({name: item for name, item in manifest.items() if name not in SCAFFOLD}) != ORIGINAL_REVISION:
        raise ValueError('Salt Yard original template differs from the frozen baseline')
    write_game(game, files)
    if source_revision(game) != INITIAL_REVISION:
        raise ValueError('Salt Yard starting project differs from the frozen baseline')
    return ORIGINAL_REVISION


def initial_state(yard):
    return dict(INITIAL, position=yard.initial[0], **yard.counters(yard.initial))


def expected(yard, path):
    rows = list(yard.trace(path))
    for row in rows:
        row.pop('crates')
        row['overflow'] = False
    if len(rows) != len(path) or rows[-1]['phase'] == 'playing':
        raise ValueError('Expected a terminal route with no extra inputs')
    return [initial_state(yard), *rows, initial_state(yard)]


def scenario(device, path, *, reset):
    press = 'click' if device == 'desktop' else 'touch'
    steps = [dict(action=press, selector='#start', label='开始', capture=True)]
    for index, move in enumerate(path, 1):
        name = MOVES[move]
        action = dict(action='key', key='Arrow' + name.title()) if device == 'desktop' else dict(action=press, selector='#' + name)
        steps.append(dict(**action, label=f'{index}-{name}', capture=index in {3, len(path)}, duration_ms=80))
    if reset:
        steps.append(dict(action=press, selector='#restart', label='重开', capture=True))
    return PlayScenario(device=device, name=f'{device}-{path}', steps=steps)


def assess(page, spec, target):
    actions = [step.action for step in spec.steps]
    shots = {shot.get('step_index') for shot in page.get('screenshots', ())}
    if (not page.get('ok') or page.get('errors') or page.get('blocked_inputs') or page.get('blocked_requests')
            or page.get('nonfinite_state') or page.get('input_actions') != actions or page.get('device') != spec.device
            or len(page.get('steps', ())) != len(actions) or len(target) != len(actions)
            or any(step.capture and index not in shots for index, step in enumerate(spec.steps))):
        return dict(passed=False, reason='incomplete')
    for index, (entry, step) in enumerate(zip(page['steps'], spec.steps, strict=True)):
        action = entry.get('action') or {}
        if (entry.get('blocked_input') or action.get('action') != step.action or action.get('hold')
                or action.get('key') != step.key or action.get('selector') != step.selector):
            return dict(passed=False, reason='input', step=index)
    seen = [entry.get('observation') or {} for entry in page['steps']]
    states = [item.get('state') or {} for item in seen]
    if issue := mismatch(target, states):
        return dict(passed=False, reason='state', **issue)
    ending = -2 if spec.steps[-1].selector == '#restart' else -1
    phase = target[ending]['phase']
    text = seen[ending].get('text', '')
    if phase == 'lost' and (not re.search('死|无法|困|卡|无解|堵|锁|不能|动不了|不可|没法', text) or '体力已用尽' in text):
        return dict(passed=False, reason='missing_explanation')
    if phase == 'won' and '两箱盐均已入位' not in text:
        return dict(passed=False, reason='missing_win')
    return dict(passed=True, phase=phase, pushes=states[ending]['pushes'], energy=states[ending]['energy'])


async def audit(browser, game, folder, *, baseline=False, routes=ROUTES, holdout=HOLDOUT):
    source = (game / CONTROLLER).read_text('utf8')
    tuning = {param['id']: param['value'] for param in read_json(game / 'tuning.json')['parameters']}
    results = {}
    for name, paths in routes.items():
        project = game
        if name == 'holdout':
            project = shutil.copytree(game, folder / name / 'game')
            (project / CONTROLLER).write_text(change_map(source, holdout), encoding='utf8', newline='\n')
        module = (project / CONTROLLER).read_text('utf8')
        yard = Yard(layout(module), train_limit=tuning.get('train_limit'))
        rules = audit_rules(module, tuning)
        pages = []
        for path in paths:
            target = expected(yard, path)
            missed = baseline and target[-2]['phase'] == 'lost'
            if missed:
                target = target[:-1]
                target[-1]['phase'] = 'playing'
            for device in ('desktop', 'mobile'):
                spec = scenario(device, path, reset=not missed)
                output = folder / name / spec.name
                page = await run_scenario(str(browser), project, output, spec)
                save(output / 'report.json', page)
                pages.append(dict(device=device, path=path, **assess(page, spec, target)))
        results[name] = dict(revision=source_revision(project), rules=rules, pages=pages)
        print(folder.name, name, 'rule failures:', len(rules['failures']), 'browser mismatches:',
              sum(not page['passed'] for page in pages), flush=True)
    return results


def witness(page, yard):
    """Recognize the first irreversible push from observed steps, not model claims or route names."""
    if page.get('errors') or page.get('blocked_requests') or page.get('nonfinite_state') or page.get('evidence_scope'):
        return None
    path = ''
    active = False
    buttons = {'#' + direction: move for move, direction in MOVES.items()}
    keys = {'Arrow' + direction.title(): move for move, direction in MOVES.items()}
    for step in page.get('steps', ()):
        action = step['action']
        if action['action'] in ('inspect', 'wait'):
            continue
        if step.get('blocked_input') or action.get('hold'):
            return None
        state = (step.get('observation') or {}).get('state') or {}
        selector = action.get('selector')
        if action['action'] in ('click', 'touch') and selector in {'#start', '#restart', '#retry', '#reset-yard'}:
            active = not mismatch([initial_state(yard)], [state])
            path = ''
            continue
        move = keys.get(action.get('key')) if action['action'] == 'key' else buttons.get(selector)
        if not active or not move:
            return None
        path += move
        goal = list(yard.trace(path))[-1]
        goal.pop('crates')
        phase = goal.pop('phase')
        if mismatch([goal], [state]):
            return None
        if phase == 'lost' and goal['energy'] > 0:
            return dict(path=path, phase=state.get('phase'))
        active = phase == state.get('phase') == 'playing'


def repair_inputs(messages, tools):
    if not tools:
        return None
    rounds = []
    for item in messages:
        text = item.get('content')
        if item.get('role') == 'user' and isinstance(text, str):
            if match := re.match(r'第 ([0-9]{1,4}) 次解谜复验未通过（非 QA）。', text):
                rounds.append(int(match[1]))
    return dict(rounds=rounds, can_edit=any(tool['function']['name'] == 'edit_file' for tool in tools))


def repair_trace(run, store, pid, task):
    journal = SessionJournal(rollout_dir(store, pid, run['id']), dict(
        project_id=pid, run_id=run['id'], session_id=task_session_id(task), role=task['role']))
    edits = []
    for event in journal.events:
        if event['type'] != 'tool.completed':
            continue
        data = event['data']
        call = data['call']
        if (call['name'] == 'edit_file' and data.get('ok') and not data.get('uncertain')
                and (match := re.fullmatch(r'([0-9]+):[0-9]+', data['key']))
                and json.loads(call['arguments']).get('path') == CONTROLLER):
            edits.append(int(match[1]))
    diagnostics = task.get('diagnostics') or {}
    return dict(termination=task.get('termination_reason'), edit_steps=edits,
                baseline=diagnostics.get('starter_push_baseline'),
                walk=diagnostics.get('starter_walk', []), push=diagnostics.get('starter_push', []))


def collect(run, store, pid, initial):
    final = store.game_revision(pid)
    start = source_revision(initial)
    tuning = {param['id']: param['value'] for param in read_json(initial / 'tuning.json')['parameters']}
    yard = Yard(layout((initial / CONTROLLER).read_text('utf8')), train_limit=tuning.get('train_limit'))
    reports = []
    for task in run.get('tasks', []):
        for entry in task.get('playtests', []):
            page = verify_playtest_files(store, pid, entry)
            reports.append(dict(device=entry['device'], revision=entry['revision'], ok=entry['ok'],
                                id=entry['id'], witness=witness(page, yard)))
    before = {item['witness']['path'] for item in reports if item['revision'] == start and item['witness']
              and item['witness']['phase'] == 'playing'}
    after = {item['witness']['path'] for item in reports if item['revision'] == final and item['witness']
             and item['witness']['phase'] == 'lost' and item['ok']}
    task = run['tasks'][-1] if run.get('tasks') else None
    qa = (task.get('qa') or {}) if task else {}
    return dict(run_status=run['status'], final_revision=final, playtests=reports, discovered=sorted(before),
                repair_trace=repair_trace(run, store, pid, task) if task else None,
                replayed=sorted(before & after) if start != final else [], qa=bool(qa.get('passed') and qa.get('revision') == final))


def frozen_game(initial, candidate):
    original = source_manifest(initial)
    current = source_manifest(candidate)
    changed = {path for path in original.keys() | current.keys() if original.get(path) != current.get(path)}
    if changed != {CONTROLLER} or CONTROLLER not in current:
        return False
    try:
        return layout((initial / CONTROLLER).read_text('utf8')) == layout((candidate / CONTROLLER).read_text('utf8'))
    except (OSError, SyntaxError, ValueError):
        return False


async def execute(args):
    folder = args.output
    initial = folder / 'initial'
    digest = runtime_digest()
    mode = trial_mode(digest, args.development_runtime) if args.live else 'replay' if args.candidate else 'controls'
    plan = dict(template=TEMPLATE, template_revision=prepare(initial), initial=source_revision(initial),
                runtime=digest, prompt=PROMPT, limits=LIMITS, routes=ROUTES, holdout=HOLDOUT,
                **benchmark_snapshot.provenance(folder))
    if mode == 'development':
        plan.update(development_runtime=args.development_runtime, original_runtime=BASE)
    save(folder / 'plan.json', plan)
    report = dict(mode=mode, plan_sha256=benchmark_snapshot.file_hash(folder / 'plan.json'), passed=False)
    try:
        controls = report['controls'] = await audit(args.browser, initial, folder / 'before', baseline=True)
        if (not all(page['passed'] for check in controls.values() for page in check['pages'])
                or [len(item['rules']['failures']) for item in controls.values()] != [38, 53]):
            raise ValueError('Original does not reproduce the preregistered controls')
        if not args.live and not args.candidate:
            report['passed'] = True
            return 0
        if args.live:
            config = credentials(args.env_file)
            trial = report['maker'] = dict(model=config['model'])
            game = await run_maker(args, config, folder, trial, title='盐丘推箱', prompt=PROMPT, observe=repair_inputs,
                                   collect=lambda run, store, pid: collect(run, store, pid, initial))
        else:
            game = shutil.copytree(initial, folder / 'candidate')
            shutil.copyfile(args.candidate, game / CONTROLLER)
        report['candidate'] = source_revision(game)
        report['scope'] = frozen_game(initial, game)
        if not report['scope']:
            return 1
        revised = report['revised'] = await audit(args.browser, game, folder / 'after')
        report['behavior'] = all(check['rules']['passed'] and all(page['passed'] for page in check['pages'])
                                 for check in revised.values())
        report['passed'] = report['behavior'] and (not args.live or bool(
            trial['run_status'] == 'completed' and trial['qa'] and trial['replayed']))
        return 0 if report['passed'] else 1
    finally:
        save(folder / 'report.json', report)
        print(report['mode'], 'passed:', report['passed'], flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--browser', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--live', action='store_true', help='One metered native maker session')
    mode.add_argument('--candidate', type=Path, help='Offline audit of a saved main.js')
    parser.add_argument('--env-file', type=Path)
    parser.add_argument('--development-runtime', help='Pin a separately reported development trial to a specific SHA-256')
    parser.add_argument('--direct', action='store_true')
    args = parser.parse_args()
    if args.live and not args.env_file:
        parser.error('--live requires --env-file')
    if args.development_runtime is not None and (not args.live or not re.fullmatch('[0-9a-f]{64}', args.development_runtime)):
        parser.error('--development-runtime requires --live and an exact lowercase SHA-256 digest')
    if not args.browser.is_file() or args.candidate and not args.candidate.is_file():
        parser.error('Browser or candidate not found')
    args.output = args.output.resolve()
    if args.live:
        result = benchmark_snapshot.launch(__file__, args.output)
        if result is not None:
            return result
    benchmark_snapshot.prepare_output(args.output)
    return asyncio.run(execute(args))


if __name__ == '__main__':
    sys.exit(main())
