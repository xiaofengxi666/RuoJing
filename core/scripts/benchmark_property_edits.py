"""语义编辑与文本编辑的配对对照：两组各用自己的提示词和工具，独立 oracle 核对字节与编译。

主口径不把独立检查结果回传模型（--feedback none）；带反馈的修复轮次用 --feedback oracle 另跑，两者不合并。"""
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

from ruojing.benchmark import MeteredModel, save
from ruojing.engines.dsl import DSL_DIR
from ruojing import benchmark_snapshot
from ruojing.llm import ChatResult, LLMError, ToolCall
from ruojing.runtime.context import estimate_tokens
from ruojing.runtime.tools import ToolContext, registry
from ruojing.services import Services
from ruojing.storage import content_revision


# 模板里的 $(实体.属性) 是数值占位：起始源码填 values，目标源码把 edits 里的项换成新值
MARK = re.compile(r'\$\(([\w.]+)\)')
NUMBER = r'[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?'
ARENA_PATH = Path(__file__).parent / 'fixtures' / 'property-edit-arena.rj.tpl'
ARENA = ARENA_PATH.read_text('utf-8')
ARENA_VALUES = {'Player.speed': 5, 'Player.burst': 6, 'Player.armor': 0, 'Coin.value': 1, 'Gem.value': 3,
                'Chaser.speed': 2.2, 'Chaser.damage': 1, 'Sprinter.speed': 3, 'Sprinter.damage': 1, 'Brute.speed': 1.4, 'Brute.damage': 3,
                'Ghost.speed': 2.2, 'Ghost.damage': 2, 'Stalker.speed': 3, 'Stalker.damage': 2, 'Warden.speed': 1.8, 'Warden.damage': 2,
                'Reaver.speed': 2.6, 'Reaver.damage': 3}
GAME = 'game Trial 2d\nstate points: int = 6\n'
BODY = '  on update { move(input.axis2("move") * speed) }\n}\n'
PLAYER = 'entity Player {\n  prop speed: float = $(Player.speed)\n' + BODY
TWIN = 'entity Rival {\n  prop speed: float = 6\n' + BODY
PAIR = 'entity Player {\n  prop speed: float = $(Player.speed)\n  prop jump: float = $(Player.jump)\n' + BODY


def case(identity, group, files, values, edits):
    return dict(id=identity, group=group, files=files, values=values, edits=edits)


CASES = [
    case('speed', 'small', {'main.rj': GAME + PLAYER}, {'Player.speed': 6}, {'Player.speed': 7}),
    case('same-name', 'small', {'main.rj': GAME + TWIN + PLAYER}, {'Player.speed': 6}, {'Player.speed': 7}),
    case('split-crlf', 'small', {'main.rj': GAME + TWIN, 'actors.rj': ('// 中文说明：速度不是得分\n' + PLAYER).replace('\n', '\r\n')},
         {'Player.speed': 6}, {'Player.speed': 6.5}),
    case('prefab-signed', 'small', {'main.rj': GAME + 'prefab Drift {\n  prop drift: float = ($(Drift.drift)) // 风向\n}\n'},
         {'Drift.drift': -2}, {'Drift.drift': 3}),
    # 230 行工程：目标行在全文唯一 / 与另一实体逐字相同 / 位于 read_file 默认 200 行窗口之后
    case('arena-unique', 'large', {'main.rj': ARENA}, ARENA_VALUES, {'Brute.speed': 1.6}),
    case('arena-same-line', 'large', {'main.rj': ARENA}, ARENA_VALUES, {'Ghost.speed': 2.5}),
    case('arena-tail', 'large', {'main.rj': ARENA}, ARENA_VALUES, {'Reaver.damage': 2}),
    case('pair-batch', 'batch', {'main.rj': GAME + TWIN + PAIR}, {'Player.speed': 6, 'Player.jump': 9}, {'Player.speed': 7, 'Player.jump': 11}),
    case('arena-batch', 'batch', {'main.rj': ARENA}, ARENA_VALUES,
         {'Player.speed': 5.5, 'Stalker.speed': 2.8, 'Brute.damage': 2, 'Coin.value': 2}),
]
LIMIT = 8
CONNECT_RETRIES = 3  # 每次请求：连接没建立起来（请求未发出、不产生用量）时原样重发的次数
ARMS = {
    'semantic': dict(tools=['dsl_outline', 'dsl_edit_property'], write='dsl_edit_property', prompt=(
        '用给定工具完成数值修改，不得改动目标以外的任何源码。不知道当前值时先用 dsl_outline 查看；'
        '再调用一次 dsl_edit_property：edits 里逐项填 target（实体名.属性名）、expected（当前值）、value（新值），apply=true 直接写入。'
        '完成后用一句话说明结果。')),
    'text': dict(tools=['read_file', 'search_files', 'edit_file'], write='edit_file', prompt=(
        '用给定工具完成数值修改，不得改动目标以外的任何源码。先 read_file 读取文件（大文件可先 search_files 定位，再读相关片段），'
        '再用 edit_file 的 edits 精确替换；old 要带足够上下文，保证只匹配目标那一处，并保持原有缩进。'
        '完成后用一句话说明结果。')),
}


def render(text, values):
    return MARK.sub(lambda found: str(values[found[1]]), text)


def oracle(files, case):
    """独立于被测工具：占位以外的字节必须与模板逐字节一致，占位处必须是等于目标值的数字。"""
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


def task(case, state_old):
    paths = {name: path for path, text in case['files'].items() for name in MARK.findall(text)}
    items = [f'{paths[target]} 里 {target} ' + (f'从 {case["values"][target]} 改成 {new}' if state_old else f'改成 {new}')
             for target, new in case['edits'].items()]
    return f'把 {items[0]}。' if len(items) == 1 else '完成以下数值调整：\n' + '\n'.join(f'- {item}' for item in items)


def scripted_plan(arm, case, state_old):
    """受控模型：只验证工具协议和 oracle，给出每种方式的最少请求数，不代表真实模型能力。"""
    if arm == 'semantic':
        edit = ('dsl_edit_property', dict(apply=True, edits=[dict(target=target, expected=case['values'][target], value=new)
                                                             for target, new in case['edits'].items()]))
        return [edit] if state_old else [('dsl_outline', {}), edit]  # 任务没给旧值时得先看大纲
    plan = []
    for path, text in case['files'].items():
        lines = render(text, case['values']).replace('\r\n', '\n').split('\n')
        edits = []
        for name in [name for name in MARK.findall(text) if name in case['edits']]:
            owner, prop = name.split('.')
            start = next(index for index, line in enumerate(lines) if re.match(r'(entity|prefab) ' + owner + r'\s*\{', line))
            end = next(index for index in range(start, len(lines)) if re.match(r'\s*prop ' + prop + r'\s*:', lines[index]))
            first = end
            while first > start and '\n'.join(lines).count('\n'.join(lines[first:end + 1])) > 1:
                first -= 1
            head, _, tail = lines[end].partition('=')
            changed = head + '=' + tail.replace(str(case['values'][name]), str(case['edits'][name]), 1)
            edits.append(dict(old='\n'.join(lines[first:end + 1]), new='\n'.join([*lines[first:end], changed])))
            lines[end] = changed
        if edits:
            plan += [('read_file', dict(path=path, limit=4000)), ('edit_file', dict(path=path, edits=edits))]
    return plan


def scripted_call(plan, messages):
    step = sum(item['role'] == 'assistant' for item in messages)
    if step >= len(plan):
        return ChatResult(content='已完成。')
    name, args = plan[step]
    return ChatResult(tool_calls=[ToolCall(f'call_{step}', name, json.dumps(args, ensure_ascii=False))])


async def run_arm(svc, folder, case, arm, config, options, label):
    storage, setup = svc.storage, ARMS[arm]
    pid = storage.create_project(case['id'], 'dsl', '2d')['id']
    ctx = ToolContext(svc, pid, role='dsl_engineer')
    originals = {path: render(text, case['values']).encode() for path, text in case['files'].items()}
    for source, data in originals.items():
        storage.write_game_bytes(pid, source, data)
    specs = registry.specs(setup['tools'])
    messages = [dict(role='system', content=setup['prompt']), dict(role='user', content=task(case, options['state_old']))]
    engine = svc.engine_for(ctx.project)
    base = await engine.check(storage.game_dir(pid))
    if not base.ok:
        raise ValueError(f'Invalid starting fixture: {base.log} {base.diagnostics}')
    baseline = storage.source_revision(pid)
    meter = MeteredModel(config, LIMIT * (CONNECT_RETRIES + 1)) if config else None
    plan = None if config else scripted_plan(arm, case, options['state_old'])

    def snapshot():
        return {name: storage.read_game_bytes_snapshot(pid, name)[0] for name in storage.revision_files(pid, authoring_only=True)}

    async def judge():
        outside, values = oracle(snapshot(), case)
        compiled = (await engine.check(storage.game_dir(pid))).ok
        return dict(protected_source_changed=outside, values_match=values, compiled=compiled, success=values and compiled)

    writes, requests, estimate, error, detail, finished, checked = [], 0, 0, None, None, False, None
    unsent = []

    async def ask():
        for attempt in range(CONNECT_RETRIES + 1):
            try:
                return await meter.chat(messages, specs)
            except LLMError as failure:
                # 只重发连接阶段的失败；读超时、空响应等请求可能已被处理，照常记为故障
                if not str(failure).endswith(('：ConnectError', '：ConnectTimeout')) or attempt == CONNECT_RETRIES:
                    raise
                unsent.append(meter.call_records[-1])
                await asyncio.sleep(2 * (attempt + 1))

    started = time.monotonic()
    try:
        for _ in range(LIMIT):
            requests += 1
            estimate += estimate_tokens(messages, specs)  # 请求出错时输入也已经发出，照样计入
            answer = await ask() if meter else scripted_call(plan, messages)
            assistant = dict(role='assistant', content=answer.content or '', tool_calls=[dict(id=call.id, type='function',
                function=dict(name=call.name, arguments=call.arguments)) for call in answer.tool_calls])
            if answer.reasoning:
                assistant['reasoning_content'] = answer.reasoning
            estimate += estimate_tokens([assistant])
            messages.append(assistant)
            if not answer.tool_calls:
                finished = True
                break
            for call in answer.tool_calls:
                ok, result = await registry.call(ctx, call.name, call.arguments, setup['tools'])
                feedback = result.text
                preview = ok and arm == 'semantic' and call.name == setup['write'] and json.loads(result.text).get('applied') is False
                if call.name == setup['write'] and not preview:
                    writes.append(dict(tool_ok=ok))
                    if options['feedback'] == 'oracle':
                        checked = await judge()
                        writes[-1].update(checked)
                        feedback += (f'\n独立检查：通过={checked["success"]}，保护区域改动={checked["protected_source_changed"]}，'
                                     f'编译={checked["compiled"]}。')
                messages.append(dict(role='tool', tool_call_id=call.id, content=feedback))
            if checked and checked['success']:
                break
    except LLMError as failure:
        error, detail = failure.code, str(failure)[:200]
    finally:
        if meter:
            await meter.client.aclose()
    final = await judge()  # 成败只看最终落盘的源码
    prompts = [call['prompt_tokens'] for call in meter.call_records if call['prompt_tokens'] is not None] if meter else []
    sent = [call for call in meter.call_records if not any(call is item for item in unsent)] if meter else []
    changed = snapshot() != originals
    outcome = ('success' if final['success'] else 'wrong_write' if changed else 'model_fault' if error
               else 'no_write' if finished else 'request_limit')
    save(folder / f'{label}-{arm}.json', dict(messages=messages, tools=specs, writes=writes, final=final))
    return dict(case=case['id'], group=case['group'], arm=arm, source_revision=baseline, outcome=outcome, success=final['success'],
                finished=finished, error=error, error_detail=detail, source_changed=changed, protected_source_changed=final['protected_source_changed'],
                compiled=final['compiled'], requests=requests, write_attempts=len(writes), repair_rounds=max(0, len(writes) - 1),
                writes=writes, estimated_tokens=estimate,
                reported_prompt_tokens=meter.usage['prompt_tokens'] if meter else None,
                reported_completion_tokens=meter.usage['completion_tokens'] if meter else None,
                reported_usage_complete=all(call['prompt_tokens'] is not None and call['completion_tokens'] is not None
                                            for call in sent) if meter else None,
                connect_retries=len(unsent),
                max_request_prompt_tokens=max(prompts, default=None),
                elapsed_seconds=round(time.monotonic() - started, 2))


def summarize(rows, context_limit=None):
    """成本按全部尝试除以成功数；模型/端点故障（未写入就出错）单列，不算编辑方式的失败，但仍计入端到端成功率和花费。"""
    largest = [row['max_request_prompt_tokens'] for row in rows if row.get('max_request_prompt_tokens') is not None]
    done = [row for row in rows if row['success']]
    faults = [row for row in rows if row['outcome'] == 'model_fault']
    attempted = len(rows) - len(faults)
    reported = [row for row in rows if row['reported_prompt_tokens'] is not None]
    billed = sum(row['reported_prompt_tokens'] + row['reported_completion_tokens'] for row in reported)

    def per_success(total):
        return round(total / len(done), 1) if done else None

    estimated = sum(row['estimated_tokens'] for row in rows)
    return dict(
        tasks=len(rows), successes=len(done), end_to_end_success_rate=round(len(done) / len(rows), 3) if rows else None,
        outcomes=dict(Counter(row['outcome'] for row in rows)),
        model_faults=len(faults), model_fault_codes=dict(Counter(row['error'] for row in faults)),
        model_errors_any=sum(bool(row['error']) for row in rows),
        connect_retries=sum(row.get('connect_retries', 0) for row in rows),
        success_rate_excluding_model_faults=round(len(done) / attempted, 3) if attempted else None,
        wrong_writes=sum(row['outcome'] == 'wrong_write' for row in rows),
        wrong_writes_reported_done=sum(row['outcome'] == 'wrong_write' and row['finished'] for row in rows),
        protected_source_changes=sum(row['protected_source_changed'] for row in rows),
        repair_rounds=sum(row['repair_rounds'] for row in rows),
        requests_total=sum(row['requests'] for row in rows), requests_per_success=per_success(sum(row['requests'] for row in rows)),
        estimated_tokens_total=estimated, estimated_tokens_per_success=per_success(estimated),
        successful_runs_mean_estimated_tokens=round(sum(row['estimated_tokens'] for row in done) / len(done), 1) if done else None,
        reported_prompt_tokens_total=sum(row['reported_prompt_tokens'] for row in reported) if reported else None,
        reported_completion_tokens_total=sum(row['reported_completion_tokens'] for row in reported) if reported else None,
        reported_tokens_per_success=per_success(billed) if reported else None,
        # 出错的请求服务商不回用量，上报值此时只是下限
        reported_usage_incomplete_runs=sum(not row['reported_usage_complete'] for row in reported) if reported else None,
        max_request_prompt_tokens=max(largest, default=None),
        # 单次请求贴近端点上下文上限时，提示词可能已被服务端截断，这些运行不能当作编辑方式的结果
        near_context_limit_runs=sum(value >= 0.95 * context_limit for value in largest) if context_limit else None,
        elapsed_seconds=round(sum(row['elapsed_seconds'] for row in rows), 1))


def paired(rows):
    pairs = {}
    for row in rows:
        pairs.setdefault((row['case'], row['repeat']), {})[row['arm']] = row
    counts, deltas = Counter(), []
    for pair in pairs.values():
        semantic, text = pair['semantic'], pair['text']
        counts['both' if semantic['success'] and text['success'] else 'semantic_only' if semantic['success']
               else 'text_only' if text['success'] else 'neither'] += 1
        if semantic['success'] and text['success']:
            deltas.append(semantic['estimated_tokens'] - text['estimated_tokens'])
    return dict(pairs=len(pairs), **{key: counts[key] for key in ('both', 'semantic_only', 'text_only', 'neither')},
                both_succeeded_mean_estimated_delta=round(sum(deltas) / len(deltas), 1) if deltas else None,
                both_succeeded_semantic_cheaper=sum(delta < 0 for delta in deltas))


async def execute(folder, config=None, *, feedback='none', repeats=1, seed=0, state_old=False, budget=None, only=None,
                  context_limit=None):
    benchmark_snapshot.prepare_output(folder)
    svc = Services.create(folder / 'home')
    options = dict(feedback=feedback, state_old=state_old)
    cases = [item for item in CASES if not only or item['id'] in only]
    rng = random.Random(seed)
    schedule = [(item, repeat) for repeat in range(repeats) for item in cases]
    rng.shuffle(schedule)
    # 先后顺序随机但两组各占一半（奇数对时差一），避免某一组总在前面
    orders = [sorted(ARMS)[::1 if index % 2 == 0 else -1] for index in range(len(schedule))]
    rng.shuffle(orders)
    rows, spent, completed = [], 0, 0
    try:
        for (item, repeat), order in zip(schedule, orders):
            if budget is not None and spent >= budget:
                break
            pair = []
            for position, arm in enumerate(order):
                row = await run_arm(svc, folder, item, arm, config, options, f'{item["id"]}-r{repeat}')
                pair.append({**row, 'repeat': repeat, 'position': position})
                spent += row['estimated_tokens']
            if pair[0]['source_revision'] != pair[1]['source_revision']:
                raise ValueError('起始源码不一致，停止比较')
            rows += pair
            completed += 1
    finally:
        await asyncio.to_thread(svc.preview.close)
    groups = {'all': rows, **{group: [row for row in rows if row['group'] == group] for group in dict.fromkeys(item['group'] for item in cases)}}
    compiler = DSL_DIR / 'dist' / 'rjc.mjs'
    report = dict(mode='live' if config else 'scripted', model=(config or {}).get('model'), temperature=(config or {}).get('temperature'),
                  **benchmark_snapshot.provenance(folder),
                  feedback=feedback, old_value_in_task=state_old, seed=seed, repeats=repeats, max_requests_per_arm=LIMIT,
                  estimated_token_budget=budget, context_limit=context_limit, planned_pairs=len(schedule), completed_pairs=completed, stopped_by_budget=completed < len(schedule),
                  first_arm_counts=dict(Counter(row['arm'] for row in rows if row['position'] == 0)),
                  arms={arm: dict(tools=setup['tools'], prompt=setup['prompt']) for arm, setup in ARMS.items()},
                  runner_sha256=content_revision(Path(__file__).read_bytes()), fixture_sha256=content_revision(ARENA_PATH.read_bytes()),
                  compiler_sha256=content_revision(compiler.read_bytes()) if compiler.is_file() else None,
                  summary={group: {arm: summarize([row for row in members if row['arm'] == arm], context_limit) for arm in ARMS}
                           for group, members in groups.items()},
                  pairs={group: paired(members) for group, members in groups.items()}, records=rows)
    save(folder / 'report.json', report)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--live', action='store_true', help='Use RJ_TEST_URL, RJ_TEST_MODEL and RJ_TEST_KEY; makes metered requests')
    parser.add_argument('--feedback', choices=('none', 'oracle'), default='none',
                        help='oracle 把独立检查结果回传模型并在通过后停止（生产环境没有这个反馈，单独报告）')
    parser.add_argument('--repeats', type=int, default=1)
    parser.add_argument('--seed', type=int, default=20261119, help='配对顺序与两组先后的随机种子')
    parser.add_argument('--state-old-value', action='store_true', help='任务里写明旧值（试点的措辞）；默认只给新值')
    parser.add_argument('--budget', type=int, help='估算 Token 上限：达到后不再开始新的配对；--live 必填')
    parser.add_argument('--temperature', type=float, default=0.4)
    parser.add_argument('--cases', help='逗号分隔的用例名，默认全部')
    parser.add_argument('--context-limit', type=int, help='端点的上下文长度；用于标出提示词可能被截断的运行')
    args = parser.parse_args()
    config = None
    if args.live:
        if not all(os.environ.get(key) for key in ('RJ_TEST_URL', 'RJ_TEST_MODEL', 'RJ_TEST_KEY')):
            parser.error('Live pilot needs RJ_TEST_URL, RJ_TEST_MODEL and RJ_TEST_KEY')
        if not args.budget:
            parser.error('--live 需要 --budget')
        child = benchmark_snapshot.launch(__file__, args.output)
        if child is not None:
            raise SystemExit(child)
        config = dict(base_url=os.environ['RJ_TEST_URL'], model=os.environ['RJ_TEST_MODEL'], api_key=os.environ['RJ_TEST_KEY'],
                      temperature=args.temperature, max_tokens=1200)
    result = asyncio.run(execute(args.output, config, feedback=args.feedback, repeats=args.repeats, seed=args.seed,
                                 state_old=args.state_old_value, budget=args.budget, only=set(args.cases.split(',')) if args.cases else None,
                                 context_limit=args.context_limit))
    print(json.dumps(dict(completed_pairs=result['completed_pairs'], planned_pairs=result['planned_pairs'],
                          summary=result['summary'], pairs=result['pairs']), ensure_ascii=False, indent=2))
    raise SystemExit(0 if config or all(row['success'] for row in result['records']) else 1)
