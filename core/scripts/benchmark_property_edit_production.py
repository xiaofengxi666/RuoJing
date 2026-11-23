"""生产配置下的数值编辑对照：同一批新任务，两组都走真实的单专家运行（完整角色提示、引擎指南和工具集）。

full 组保留 dsl_edit_property；off 组只从角色工具里去掉它，其余配置相同。记录模型在每个任务上实际调用了哪种写入工具、
最终源码是否只改了目标、含失败与重试在内的总 Token ÷ 成功数。独立判定不回传模型。"""
import argparse
import asyncio
from collections import Counter
import json
import os
from pathlib import Path
import random
import re
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from ruojing.benchmark import MeteredModel, save
from ruojing import benchmark_snapshot
from ruojing.config import DEFAULTS
from ruojing.engines.base import run_process
from ruojing.engines.dsl import DSL_DIR
from ruojing.runtime.harness import HarnessSnapshot
from ruojing.runtime.team import Team
from ruojing.services import Services
from ruojing.storage import content_revision
try:
    from scripts.benchmark_property_edits import MARK, NUMBER, render
except ImportError:  # 直接运行脚本时，scripts/ 本身在 sys.path 上
    from benchmark_property_edits import MARK, NUMBER, render

# 新样例与新任务：与固定工具对照（benchmark_property_edits.py）的 9 个用例不重叠
ISLES_PATH = Path(__file__).parent / 'fixtures' / 'property-edit-floating-isles.rj.tpl'
ISLES = ISLES_PATH.read_text('utf-8')
ISLES_VALUES = {'score': 0, 'lives': 3, 'goal': 6, 'timeLimit': 90, 'Player.speed': 6, 'Player.jump': 7,
                'Coin.value': 1, 'Coin.rate': 120, 'Ruby.value': 2, 'Ruby.rate': 90}


def case(identity, request, edits):
    return dict(id=identity, files={'main.rj': ISLES}, values=ISLES_VALUES, request=request, edits=edits)


# 任务用创作者的说法给出目标，不点名属性；oracle 只接受 edits 列出的数值变化
CASES = [
    case('jump-higher', '玩家跳得太低了，把跳跃力度从 7 调到 9。', {'Player.jump': 9}),
    case('more-lives', '初始生命改成 5 条。', {'lives': 5}),
    case('ruby-worth', '只把红宝石的基础分值属性从 2 改为 4，保留碰撞时的计分规则，其余源码原样保留。', {'Ruby.value': 4}),
    case('easier-run', '降低难度：时间限制从 90 秒放宽到 120 秒，目标分数从 6 降到 5。', {'timeLimit': 120, 'goal': 5}),
    case('tuning-pass', '手感调整：移动速度 6 改 7.5，跳跃 7 改 8，金币旋转速度 120 改 180。',
         {'Player.speed': 7.5, 'Player.jump': 8, 'Coin.rate': 180}),
    case('coin-ruby-rate', '金币和红宝石转得一样快，都改成 150。', {'Coin.rate': 150, 'Ruby.rate': 150}),
    {**case('ruby-pickup-score', '让玩家每拾取一颗红宝石从加 4 分变成加 8 分，金币仍然加 1 分。', {'Ruby.value': 4}),
     'pickup_scores': {'Ruby': [8], 'Coin': [1]}},
]
ARMS = ('full', 'off')
WRITE_TOOLS = ('dsl_edit_property', 'edit_file', 'write_file', 'patch_files', 'delete_file')
PICKUP_SCRIPT = ISLES_PATH.with_name('property-pickups.json')


async def pickup_scores(engine, game, trace_path):
    """Measure the score delta on the frame each collectible disappears."""
    compiler = engine.compiler_cmd()
    if compiler is None:
        raise ValueError('找不到 DSL 编译器')
    code, _ = await run_process([*compiler, 'trace', str(game), '--script', str(PICKUP_SCRIPT.resolve()),
                                 '--out', str(trace_path.resolve())], cwd=game, timeout=60)
    if code:
        return None
    frames = json.loads(trace_path.read_text('utf-8'))['frames']
    deltas = {'Ruby': [], 'Coin': []}
    for before, after in zip(frames, frames[1:]):
        if after['t'] < before['t']:  # Restart replaces the entities and resets the score.
            continue
        remaining = {entity['id'] for entity in after['E']}
        for entity in before['E']:
            if entity['type'] in deltas and entity['id'] not in remaining:
                deltas[entity['type']].append(after['S']['score'] - before['S']['score'])
    return deltas


def oracle(files, case):
    """占位以外的字节必须与模板一致，目标处的数等于新值，未点名的占位保持原值。"""
    outside, values = set(files) != set(case['files']), True
    for path, text in case['files'].items():
        pattern, targets, position = '', [], 0
        for found in MARK.finditer(text):
            pattern += re.escape(text[position:found.start()])
            if found[1] in case['edits']:
                pattern += f'({NUMBER})'
                targets.append(case['edits'][found[1]])
            else:
                pattern += re.escape(str(case['values'][found[1]]))
            position = found.end()
        matched = re.fullmatch((pattern + re.escape(text[position:])).encode(), files.get(path, b''))
        if not matched:
            outside = True
            continue
        values &= all(float(group) == target for group, target in zip(matched.groups(), targets))
    return bool(outside), bool(values and not outside)


def harness_for(arm, base):
    """off 组模拟“没有这个工具”的自洽配置：去掉角色工具，同时去掉角色说明和引擎指南里教它用这个工具的段落。"""
    content = json.loads(json.dumps(base.content))
    if arm == 'off':
        role = content['roles']['dsl_engineer']
        role['tools'] = [tool for tool in role['tools'] if tool != 'dsl_edit_property']
        role['prompt'] = '\n'.join(line for line in role['prompt'].split('\n') if 'dsl_edit_property' not in line)
        for key in [key for key in content['guides'] if key.startswith('dsl/')]:
            guide = content['guides'][key].replace(' → 调整现有数值字面量可用 `dsl_edit_property` 一次提交', '')
            content['guides'][key] = '\n\n'.join(part for part in guide.split('\n\n') if 'dsl_edit_property' not in part)
    return HarnessSnapshot.create('default', content)


def observed_writes(events):
    writes, active = [], {}
    for event in events:
        kind, data, task = event['type'], event['data'], event.get('task_id')
        if kind == 'tool.started' and data['tool'] in WRITE_TOOLS:
            write = dict(tool=data['tool'], call_id=data['call_id'], ok=None, applied=False)
            writes.append(write)
            active[task] = write
        elif task in active:
            if kind == 'file.changed':
                active[task]['applied'] = True
            elif kind == 'tool.completed' and data['call_id'] == active[task]['call_id']:
                active.pop(task)['ok'] = data['ok']
    return writes


async def run_arm(folder, case, arm, config, model, harnesses, args):
    meter = MeteredModel(config, args.max_requests) if config else None
    previous_requests = 0 if meter else len(model.requests)
    svc = Services.create(folder / 'home', model=meter or model, harness_snapshot=harnesses[arm])
    svc.settings.update({'llm': {**({'base_url': config['base_url'], 'model': config['model']} if config else {}),
                                 'max_tokens': args.max_output_tokens, 'temperature': args.temperature},
                         'concurrency': {'tasks': 1, 'llm': 1},
                         'agent': {'max_steps': args.max_steps, 'max_run_tokens': args.max_run_tokens,
                                   'max_replans': 0, 'max_continuations': 0, 'max_session_resumes': 0}})
    svc.reload()
    team = Team(svc)
    row = dict(case=case['id'], arm=arm, success=False)
    started = time.monotonic()
    try:
        project = svc.storage.create_project(case['id'], 'dsl', '3d')
        pid = project['id']
        originals = {path: render(text, case['values']).encode() for path, text in case['files'].items()}
        for path, data in originals.items():
            svc.storage.write_game_bytes(pid, path, data)
        base = await svc.engine_for(project).check(svc.storage.game_dir(pid))
        if not base.ok:
            raise ValueError(f'Invalid starting fixture: {base.log}')
        if 'pickup_scores' in case:
            row['pickup_before'] = await pickup_scores(svc.engine_for(project), svc.storage.game_dir(pid),
                                                       folder / 'pickup-before.json')
            if row['pickup_before'] != {'Ruby': [4], 'Coin': [1]}:
                raise ValueError('拾取基线与题目不符')
        row['source_revision'] = svc.storage.source_revision(pid)
        run = team.start(pid, case['request'], mode='expert', role='dsl_engineer', quality='low', production_route='engine',
                         game_wiki_enabled=False,
                         creation_stage='prototype', generation_options={'image': False, 'model3d': False},
                         harness_snapshot=harnesses[arm])
        row.update(run_id=run['id'], harness_sha=run.get('harness_sha'))
        try:
            await asyncio.wait_for(asyncio.shield(team.active[run['id']]), args.timeout)
        except TimeoutError:
            await team.cancel(run['id'])
            row['timed_out'] = True
        events = list(svc.storage.iter_run_events(pid, run['id']))
        calls = [event['data'] for event in events if event['type'] == 'tool.started']
        row['tools'] = [call['tool'] for call in calls]
        row['writes'] = observed_writes(events)
        row['first_write_tool'] = next((item['tool'] for item in row['writes'] if item['applied']), None)
        files = {name: svc.storage.read_game_bytes_snapshot(pid, name)[0] for name in svc.storage.revision_files(pid, authoring_only=True)}
        outside, values = oracle(files, case)
        compiled = (await svc.engine_for(project).check(svc.storage.game_dir(pid))).ok
        source_success = values and compiled
        if 'pickup_scores' in case:
            observed = (await pickup_scores(svc.engine_for(project), svc.storage.game_dir(pid),
                                            folder / 'pickup-after.json')) if compiled else None
            row.update(pickup_after=observed, pickup_expected=case['pickup_scores'])
            source_success = compiled and observed == case['pickup_scores']
            outside, values = None, None  # The creator specified behavior, not its implementation.
        outcome = 'wrong_write' if files != originals else 'no_write'
        if source_success:
            outcome = 'success' if run['status'] == 'completed' else 'run_incomplete'
        row.update(run_status=run['status'], protected_source_changed=outside, values_match=values, compiled=compiled,
                   source_changed=files != originals, source_success=source_success, success=outcome == 'success', outcome=outcome)
        save(folder / 'run.json', run)
    except Exception as error:
        row['error_type'] = type(error).__name__
        row.setdefault('outcome', 'harness_error')
    finally:
        await team.shutdown()
        await asyncio.to_thread(svc.preview.close)
        if meter:
            await meter.client.aclose()
            models, _ = meter.costs(None, None)
            cache_counts = [usage['cached_tokens'] for usage in models.values()]
            cache_complete = meter.usage_complete and bool(cache_counts) and None not in cache_counts
            row.update(model_requests=meter.calls, usage=dict(meter.usage), usage_complete=meter.usage_complete,
                       cached_prompt_tokens=sum(cache_counts) if cache_complete else None,
                       reported_tokens=sum(meter.usage.values()))
        else:
            row.update(model_requests=len(model.requests) - previous_requests, usage=None, usage_complete=None, reported_tokens=None)
        row['elapsed_seconds'] = round(time.monotonic() - started, 2)
        save(folder / 'result.json', row)
    return row


def summarize(rows):
    done = [row for row in rows if row['success']]
    reported = [row['reported_tokens'] for row in rows if row['reported_tokens'] is not None]
    complete = bool(rows) and len(reported) == len(rows) and all(row['usage_complete'] is True for row in rows)
    return dict(tasks=len(rows), successes=len(done), outcomes=dict(Counter(row['outcome'] for row in rows)),
                protected_source_changes=sum(bool(row.get('protected_source_changed')) for row in rows),
                first_write_tool=dict(Counter(str(row.get('first_write_tool')) for row in rows)),
                used_semantic_edit=sum('dsl_edit_property' in row.get('tools', []) for row in rows),
                applied_semantic_edit=sum(any(write['tool'] == 'dsl_edit_property' and write['applied']
                                              for write in row.get('writes', [])) for row in rows),
                requests_total=sum(row['model_requests'] for row in rows),
                reported_tokens_lower_bound=sum(reported) if reported else None,
                reported_tokens_total=sum(reported) if complete else None,
                reported_tokens_per_success=round(sum(reported) / len(done), 1) if done and complete else None,
                usage_incomplete_runs=sum(row.get('usage_complete') is False for row in rows),
                elapsed_seconds=round(sum(row['elapsed_seconds'] for row in rows), 1))


def paired(rows):
    pairs = {}
    for row in rows:
        pairs.setdefault((row['case'], row['repeat']), {})[row['arm']] = row
    both = [pair for pair in pairs.values() if len(pair) == 2 and pair['full']['success'] and pair['off']['success']
            and pair['full'].get('usage_complete') and pair['off'].get('usage_complete')]
    full = [pair['full']['reported_tokens'] for pair in both]
    off = [pair['off']['reported_tokens'] for pair in both]
    return dict(pairs=len(pairs), both_succeeded_with_complete_usage=len(both),
                mean_full=round(sum(full) / len(both), 1) if both else None, mean_off=round(sum(off) / len(both), 1) if both else None,
                full_lower=sum(a < b for a, b in zip(full, off)))


async def execute(folder, config=None, *, model=None, repeats=1, seed=0, budget=None, only=None, args=None):
    benchmark_snapshot.prepare_output(folder)
    base = Services.create(folder / 'harness-home')
    try:
        harnesses = {arm: harness_for(arm, base.load_harness()) for arm in ARMS}
    finally:
        await asyncio.to_thread(base.preview.close)
    for arm, snapshot in harnesses.items():
        save(folder / f'harness-{arm}.json', snapshot.to_dict())
    cases = [item for item in CASES if not only or item['id'] in only]
    rng = random.Random(seed)
    schedule = [(item, repeat) for repeat in range(repeats) for item in cases]
    rng.shuffle(schedule)
    orders = [list(ARMS)[::1 if index % 2 == 0 else -1] for index in range(len(schedule))]
    rng.shuffle(orders)
    rows, spent, completed = [], 0, 0
    stop_reason = None
    for (item, repeat), order in zip(schedule, orders):
        if budget is not None and any(row['usage_complete'] is False for row in rows[-len(ARMS):]):
            stop_reason = 'incomplete_usage'
            break
        if budget is not None and spent >= budget:
            stop_reason = 'token_budget'
            break
        for position, arm in enumerate(order):
            target = folder / f'{item["id"]}-r{repeat}-{arm}'
            target.mkdir()
            print(f'{item["id"]} r{repeat} {arm}', flush=True)
            row = await run_arm(target, item, arm, config, model, harnesses, args)
            rows.append({**row, 'repeat': repeat, 'position': position})
            spent += row['reported_tokens'] or 0
        completed += 1
    compiler = DSL_DIR / 'dist' / 'rjc.mjs'
    report = dict(mode='live' if config else 'scripted', model=(config or {}).get('model'), temperature=args.temperature,
                  **benchmark_snapshot.provenance(folder),
                  seed=seed, repeats=repeats, token_budget=budget, planned_pairs=len(schedule), completed_pairs=completed,
                  stopped_by_budget=stop_reason == 'token_budget', stop_reason=stop_reason, max_steps=args.max_steps, max_requests=args.max_requests,
                  harness_sha={arm: snapshot.sha256 for arm, snapshot in harnesses.items()},
                  runner_sha256=content_revision(Path(__file__).read_bytes()), fixture_sha256=content_revision(ISLES_PATH.read_bytes()),
                  compiler_sha256=content_revision(compiler.read_bytes()) if compiler.is_file() else None,
                  pickup_script_sha256=content_revision(PICKUP_SCRIPT.read_bytes()),
                  cases=[{key: item[key] for key in ('id', 'request', 'pickup_scores' if 'pickup_scores' in item else 'edits')}
                         for item in cases],
                  summary={arm: summarize([row for row in rows if row['arm'] == arm]) for arm in ARMS},
                  pairs=paired(rows), records=rows)
    save(folder / 'report.json', report)
    return report


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument('--output', required=True, type=Path)
    result.add_argument('--live', action='store_true', help='用 RJ_TEST_URL 和 RJ_TEST_KEY 发起计费请求，RJ_TEST_MODEL 可覆盖项目默认模型')
    result.add_argument('--repeats', type=int, default=1)
    result.add_argument('--seed', type=int, default=20261120)
    result.add_argument('--budget', type=int, help='每对结束后检查上报 Token，达到阈值或用量缺失时停止开始新配对。--live 必填')
    result.add_argument('--cases', help='逗号分隔的用例名，默认全部')
    result.add_argument('--temperature', type=float, default=0.4)
    result.add_argument('--max-steps', type=int, default=16)
    result.add_argument('--max-requests', type=int, default=24)
    result.add_argument('--max-run-tokens', type=int, default=300000)
    result.add_argument('--max-output-tokens', type=int, default=4000)
    result.add_argument('--timeout', type=int, default=600)
    return result


if __name__ == '__main__':
    options = parser().parse_args()
    if not options.live:
        parser().error('只支持 --live；离线自检见 core/tests/test_property_edit_production.py')
    if not all(os.environ.get(key) for key in ('RJ_TEST_URL', 'RJ_TEST_KEY')):
        parser().error('需要 RJ_TEST_URL 和该网关的 RJ_TEST_KEY')
    if options.budget is None or options.budget < 1:
        parser().error('--live 需要正整数 --budget')
    child = benchmark_snapshot.launch(__file__, options.output)
    if child is not None:
        raise SystemExit(child)
    config = dict(base_url=os.environ['RJ_TEST_URL'], model=os.environ.get('RJ_TEST_MODEL') or DEFAULTS['llm']['model'],
                  api_key=os.environ['RJ_TEST_KEY'])
    result = asyncio.run(execute(options.output, config, repeats=options.repeats, seed=options.seed, budget=options.budget,
                                 only=set(options.cases.split(',')) if options.cases else None, args=options))
    print(json.dumps(dict(completed_pairs=result['completed_pairs'], planned_pairs=result['planned_pairs'],
                          summary=result['summary'], pairs=result['pairs']), ensure_ascii=False, indent=2))
