"""Small paired real-game evaluation with isolated homes and explicit information access.

--design path：任务给出项目内规范路径（v1/v2，用于复现）。
--design library：规范只存在于知识库（模拟沿用上个项目/外部来源的资料），任务不给路径；
另含一道与知识无关的修复题，观察知识目录带来的干扰与额外开销。

API key is read from stdin and kept in memory. Output contains no credentials or raw
provider errors. Preparation uses the actual local-source pipeline, measured once.
"""
import argparse
import asyncio
import copy
import hashlib
import json
import sys
import time
from collections import Counter
from pathlib import Path
import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ruojing.benchmark import MeteredModel, evaluate, save, seed_game, suite
from ruojing.knowledge_sources import SourceInput
from ruojing.llm import LLMError, OpenAICompatible
from ruojing.runtime.team import Team
from ruojing.services import Services


class DirectModel(OpenAICompatible):
    def _client(self):
        loop = asyncio.get_running_loop()
        client = self._clients.get(loop)
        if client is None or client.is_closed:
            client = self._clients[loop] = httpx.AsyncClient(trust_env=False, timeout=httpx.Timeout(120, connect=15))
        return client


class BudgetModel(MeteredModel):
    def __init__(self, config, limit, token_limit=30000):
        super().__init__(config, limit)
        self.token_limit = token_limit
        self.client = DirectModel(lambda: config, retries=0, stream_retries=0, timeout=120)

    async def chat(self, messages, tools=None, **kwargs):
        if sum(self.usage.values()) >= self.token_limit:
            raise LLMError(f"评测达到单任务 {self.token_limit} token 调用前截止线")
        kwargs['max_tokens'] = min(kwargs.get('max_tokens') or 4096, 4096)
        return await super().chat(messages, tools, **kwargs)


def corpus():
    shield = next(entry['content'] for entry in suite()['knowledge'] if '护盾补给' in entry['title'])
    pause = '# 暂停规范\n新增 data-action=pause 与 data-action=resume 按钮，暂停时 phase=paused，继续时恢复 playing。暂停时方向键和方向按钮不得改变坐标或步数，继续后保留位置与步数。#phase 与 __ruojingInspect() 同步；开始和重开仍清零。保留首屏、44px 点击区域及原有胜负逻辑。'
    return {'shield.md': shield, 'pause.md': pause, 'license.md': '# 素材授权\n本基准只用本地 CSS 与 Unicode，无外部图片素材。',
            'archive.md': '# 历史提案（废弃，不执行）\n' + ('旧提案讨论燃料、装备、商店和其他项目，不能代替当前任务规范。\n' * 200)}


def library_corpus():
    docs = corpus()
    unrelated = [entry['content'] for entry in suite()['knowledge'] if '护盾补给' not in entry['title'] and '项目基线' not in entry['title']]
    docs.update({f'unrelated-{index}.md': content for index, content in enumerate(unrelated)})
    return docs


# 规范只在知识库：题目不给路径，项目内也没有 docs/。target 用于判定是否读到了正确文档。
LIBRARY_CASES = [
    dict(id='shield', seed='base', target='护盾补给', acceptance=['core', 'shield'],
         prompt='沿用团队在上个项目《星格寻路》定下的护盾补给与裂隙机关规范，为现有游戏实现护盾补给及裂隙抵消，更新 HUD 和 __ruojingInspect()，保留原有规则。'),
    dict(id='pause', seed='base', target='暂停规范', acceptance=['core', 'pause'],
         prompt='按团队既有的暂停规范，为现有游戏增加暂停与继续，保持原有游戏和胜负重开功能。'),
    dict(id='restart', seed='broken-restart', target=None, acceptance=['core'],
         prompt='玩家反馈：重开后步数没有清零。请修复这个问题，不要改动其他玩法。'),
]

CASES = [
    dict(id='shield', prompt='按 docs/shield.md《护盾补给与裂隙机关规范》为现有游戏实现护盾补给及裂隙抵消，更新 HUD 和 __ruojingInspect()，保留原有规则。', acceptance=['core', 'shield']),
    dict(id='pause', prompt='按 docs/pause.md《暂停规范》为现有游戏增加暂停与继续，保持原有游戏和胜负重开功能。', acceptance=['core', 'pause']),
]


def aggregate(records, preparation):
    results = {}
    for enabled in (False, True):
        rows = [row for row in records if row['knowledge_enabled'] == enabled]
        complete = bool(rows) and all(row.get('usage_complete') for row in rows)
        total = sum(sum(row['usage'].values()) for row in rows) if complete else None
        seconds = sum(row.get('task_seconds', 0) for row in rows)
        results['on' if enabled else 'off'] = dict(attempts=len(rows), passed=sum(row.get('success', False) for row in rows),
            browser_passed=sum(row.get('validation', {}).get('passed', False) for row in rows),
            pass_rate=sum(row.get('success', False) for row in rows) / len(rows) if rows else None,
            task_seconds=round(seconds, 3), task_tokens=total,
            total_tokens=total + (preparation['tokens'] if enabled else 0) if total is not None else None,
            total_seconds=round(seconds + (preparation['seconds'] if enabled else 0), 3),
            preparation_seconds_per_task=round(preparation['seconds'] / len(rows), 3) if enabled and rows else 0)
    return results


def report_markdown(report):
    design = report.get('design', 'path')
    setup = ('两组游戏起点相同；规范只在开启组可用的知识库中，关闭组没有规范原文，任务提示不提供路径。'
             if design == 'library' else
             '两组拥有完全相同的原始 Markdown 资料及游戏起点，仅知识库开关不同。')
    lines = ['# 若境个人知识空间：真实游戏任务配对评测', '',
             setup + '无人工补救。验收由独立浏览器输入和状态/可见文本断言完成。', '',
             f"模型：{report['model']}；套件摘要：{report['suite_hash']}。", '',
             f"限额：{report['limits']}（token 是下次调用前检查的软截止线，最后一次响应可能超过该数值）。", '',
             '| 任务 | 知识库 | 任务通过 | 浏览器验收 | 运行状态 | 调用数 | 任务耗时（秒） | 输入 token | 输出 token | 知识读取 | 命中目标 |',
             '| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |']
    for row in report['records']:
        usage = row.get('usage', {})
        hit = '—' if row.get('target_hit') is None else row['target_hit']
        lines.append(f"| {row['case']} | {'开' if row['knowledge_enabled'] else '关'} | {row.get('success', False)} | {row.get('validation', {}).get('passed', False)} | {row.get('run_status', 'error')} | {row.get('model_requests', '—')} | {row.get('task_seconds', '—')} | {usage.get('prompt_tokens', '—')} | {usage.get('completion_tokens', '—')} | {row.get('knowledge_reads', 0)} | {hit} |")
    lines += ['', '## 含采集整理成本', '',
              f"规则采集整理一次：{report['preparation']['seconds']} 秒、{report['preparation']['tokens']} 模型 token；在开启组各任务中复用。", '',
              '| 组别 | 通过率 | 任务总耗时 | 含采集总耗时 | 任务 token | 含采集 token |',
              '| --- | ---: | ---: | ---: | ---: | ---: |']
    for name, row in report['summary'].items():
        lines.append(f"| {name} | {row['pass_rate']} | {row['task_seconds']} | {row['total_seconds']} | {row['task_tokens']} | {row['total_tokens']} |")
    lines += ['', '费用未提供供应商单价，不折算金额；模型未返回完整 usage 时，汇总 token 保持未知。',
              '每题每组仅一次，样本很小，不能推断稳定的通过率提升或推广到其他游戏、模型、来源。浏览器验收耗时另记，不计入模型任务耗时。',
              '限额中止、运行失败均计为未通过，保留记录。任务通过要求正常结束且独立浏览器验收通过；两项分别报告。该评测使用规则整理，不代表大模型预处理的成本。',
              '任务提示已给出原始规范路径，模型可以直接读文件。若未调用知识读取工具，不能将 token 差异归因于知识复用。'
              if design == 'path' else
              '规范只存在于知识库，关闭组无从获得护盾等精确规格；衡量的是「资料能否被找到并正确使用」，而非信息对等下的效率。'
              '命中目标表示开启组实际读取了对应规范；无关修复题用于观察知识目录带来的干扰与额外开销。']
    return '\n'.join(lines) + '\n'


def knowledge_trace(run, target):
    context = run.get('context', {})
    titles = {item['id']: item.get('title', '') for key in ('knowledge_catalog', 'knowledge_index') for item in context.get(key, []) if 'id' in item}
    reads = [item.get('title') or titles.get(item.get('knowledge_id') or item.get('id'), '')
             for item in run.get('knowledge_reads', [])]
    return reads, None if target is None else any(target in title for title in reads)


def tool_counts(home):
    counts = Counter()
    for path in Path(home).glob('projects/*/runtime/rollouts/*/*.jsonl'):
        for line in path.read_text(encoding='utf-8').splitlines():
            row = json.loads(line)
            if row.get('type') == 'tool.started':
                counts[row['data']['call']['name']] += 1
    return dict(counts)


async def execute(args, key):
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    library = args.design == 'library'
    docs = library_corpus() if library else corpus()
    cases = LIBRARY_CASES if library else CASES
    fingerprint = hashlib.sha256(json.dumps(docs, ensure_ascii=False, sort_keys=True).encode() + Path(__file__).read_bytes()).hexdigest()
    config = dict(base_url=args.base_url, model=args.model, api_key=key, temperature=0, max_tokens=4096)
    report = dict(model=args.model, design=args.design, suite_hash=fingerprint, records=[], preparation=dict(seconds=0, tokens=0, method='rules'),
                  limits=dict(requests_per_task=args.max_requests, agent_max_steps=args.max_steps, token_soft_cutoff=args.token_limit,
                              seconds_per_task=args.timeout, total_token_cutoff=args.total_token_limit))
    # Keep prepared knowledge in its own home and reuse its frozen source records per arm.
    prep = Services.create(output / 'preparation/home')
    source_root = output / 'preparation/sources'; source_root.mkdir(parents=True)
    for name, content in docs.items(): (source_root / name).write_text(content, encoding='utf-8')
    started = time.monotonic()
    source = prep.library.sources.create(SourceInput(name='游戏制作规范', root_dir=str(source_root), auto_publish=True, engines=['web'], roles=['web_engineer']))
    prep.library.sources.sync(source['id'], source['version'])
    prep.library.knowledge_space()
    report['preparation']['seconds'] = round(time.monotonic() - started, 3)
    prepared = copy.deepcopy(prep.library._data)
    await asyncio.to_thread(prep.preview.close)

    def checkpoint():
        report['summary'] = aggregate(report['records'], report['preparation'])
        save(output / 'report.json', report)
        (output / 'report.md').write_text(report_markdown(report), encoding='utf-8')

    checkpoint()
    for case_index, case in enumerate(cases):
        # Alternate order to reduce a systematic warm-up advantage.
        for enabled in ((False, True) if case_index % 2 == 0 else (True, False)):
            name = case['id'] + ('-on' if enabled else '-off')
            folder = output / name
            model = BudgetModel(config, args.max_requests, args.token_limit)
            svc = Services.create(folder / 'home', model=model)
            svc.library._commit(copy.deepcopy(prepared))
            svc.settings.update({'llm': {'model': args.model, 'vision_model': args.model},
                'memory': {'enabled': False, 'items': []}, 'concurrency': {'tasks': 1, 'llm': 1},
                'engines': {'browser_path': args.browser}, 'agent': {'max_steps': args.max_steps, 'llm_compaction': False}})
            svc.reload(); team = Team(svc)
            row = dict(case=case['id'], knowledge_enabled=enabled, success=False)
            print('START ' + name, flush=True)
            try:
                project = svc.storage.create_project(name, 'web', '2d'); pid = project['id']
                from ruojing.workspaces import WorkspaceUpdate
                workspace = svc.workspaces.get(pid)
                svc.workspaces.update(pid, WorkspaceUpdate(expected_version=workspace['version'], shared_knowledge=True))
                svc.ensure_scaffold(pid)
                root = svc.storage.game_dir(pid); seed_game(root, case.get('seed', 'base'))
                if library:
                    prompt = case['prompt'] + '\n请实际修改游戏文件并自检。'
                else:
                    (root / 'docs').mkdir(exist_ok=True)
                    for filename, content in docs.items(): (root / 'docs' / filename).write_text(content, encoding='utf-8')
                    prompt = case['prompt'] + '\n原始资料位于项目 docs/ 目录；如果本次启用知识库，也可按需检索。不要猜测缺失规格。请实际修改游戏文件并自检。'
                tick = time.monotonic()
                run = team.start(pid, prompt, mode='expert', role='web_engineer', quality='medium', knowledge_enabled=enabled)
                try:
                    await asyncio.wait_for(asyncio.shield(team.active[run['id']]), args.timeout)
                except TimeoutError:
                    await team.cancel(run['id']); row['timeout'] = True
                row['task_seconds'] = round(time.monotonic() - tick, 3)
                row['run_status'] = run['status']
                row['task_errors'] = [task.get('error') for task in run.get('tasks', []) if task.get('error')]
                row['knowledge_reads'] = len(run.get('knowledge_reads', []))
                row['knowledge_read_titles'], row['target_hit'] = knowledge_trace(run, case.get('target') if enabled else None)
                row['tool_counts'] = tool_counts(folder / 'home')
                tick = time.monotonic()
                validation = await evaluate(args.browser, root, folder / 'evidence', case['acceptance'])
                row['validation_seconds'] = round(time.monotonic() - tick, 3)
                row['validation'] = validation
                row['success'] = run['status'] == 'completed' and validation['passed']
                save(folder / 'run.json', run)
            except Exception as error:
                row['error_type'] = type(error).__name__
            finally:
                await team.shutdown(); await asyncio.to_thread(svc.preview.close); await model.client.aclose()
                row.update(usage=model.usage, usage_complete=model.usage_complete, model_requests=model.calls)
                report['records'].append(row)
                save(folder / 'result.json', row); checkpoint()
                print(json.dumps(dict(case=name, success=row['success'], task_seconds=row.get('task_seconds'), usage=row['usage'], error=row.get('error_type'))), flush=True)
            spent = sum(sum(item['usage'].values()) for item in report['records'])
            if spent >= args.total_token_limit:
                report['aborted'] = f'累计 {spent} token，达到整轮 {args.total_token_limit} 截止线，停止后续任务。'
                checkpoint()
                return report
            if model.calls and not model.responses:
                report['aborted'] = '模型服务没有返回任何有效响应，停止后续调用。'
                checkpoint()
                return report
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True)
    parser.add_argument('--base-url', required=True)
    parser.add_argument('--model', required=True)
    parser.add_argument('--browser', required=True)
    parser.add_argument('--max-requests', type=int, default=6)
    parser.add_argument('--timeout', type=int, default=300)
    parser.add_argument('--token-limit', type=int, default=30000)
    parser.add_argument('--max-steps', type=int, help='Agent 步数上限；默认比请求上限少 1，留出达到上限后的总结调用')
    parser.add_argument('--total-token-limit', type=int, default=600000, help='整轮累计 token 截止线，到达后不再启动新任务')
    parser.add_argument('--design', choices=['path', 'library'], default='path')
    args = parser.parse_args()
    args.max_steps = args.max_steps or max(1, args.max_requests - 1)
    if (not 1 <= args.max_requests <= 24 or not 1 <= args.max_steps <= args.max_requests or not 30 <= args.timeout <= 900
            or not 10000 <= args.token_limit <= 200000 or not args.token_limit <= args.total_token_limit <= 1000000):
        parser.error('超出小规模评测限额')
    print('Waiting for evaluation credential on stdin.', flush=True)
    key = sys.stdin.readline().strip()
    if not key: parser.error('没有收到模型凭据')
    asyncio.run(execute(args, key))


if __name__ == '__main__': main()
