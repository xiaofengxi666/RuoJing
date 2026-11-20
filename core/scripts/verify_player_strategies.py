"""Exercise both production policies in Chromium and save a version visible in project history."""
import argparse
import asyncio
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ruojing.benchmark import save
from ruojing.player_strategies import StrategyPairArgs
from ruojing.runtime.tools import ToolContext, registry
from ruojing.services import Services


def request(device):
    action = dict(action='key', key='ArrowRight') if device == 'desktop' else dict(action='touch', selector='#right')
    return StrategyPairArgs(name='末班渡船', seed=17, device=device, goal=dict(path='phase', value='aboard'),
                            tutorial=dict(path='tutorialDone', value=True), goal_route=[dict(**action, label='直接向右到渡口')])


async def exercise(output, svc=None):
    output.mkdir(parents=True, exist_ok=False)
    owns_services = svc is None
    svc = svc or Services.create(output / 'home')
    try:
        store = svc.storage
        pid = store.create_project('末班渡船 · 路线对照', 'web', '2d')['id']
        store.write_game_bytes(pid, 'index.html', Path(__file__).with_name('fixtures').joinpath('harbor-routes.html').read_bytes())
        revision = store.game_revision(pid)
        ctx = ToolContext(svc, pid, run_id='run_harbor_fixture', task_id='routes', role='playtester')
        for device, left, right in [('desktop', 'key', 'key'), ('mobile', 'touch', 'touch')]:
            ok, result = await registry.call(ctx, 'compare_player_strategies', request(device).model_dump(), svc.roles['playtester'].tools)
            if not ok:
                raise ValueError(result.text)
            pair = ctx.state['strategy_comparisons'][-1]
            first, directed = pair['routes']
            if not (pair['revision'] == revision and pair['comparable'] and [first['status'], directed['status']] == ['stalled', 'bypass'] and
                    [row['action'].get('action') for row in first['trace']] == [None, left] and
                    [row['action'].get('action') for row in directed['trace']] == [None, right] and
                    [(row['goal'], row['tutorial']) for row in first['trace']] == [('playing', False), ('playing', True)] and
                    [(row['goal'], row['tutorial']) for row in directed['trace']] == [('playing', False), ('aboard', False)]):
                raise ValueError(f'Unexpected browser observations: {pair}')
        task = dict(id='routes', title='教学台与渡口', role='playtester', strategy_comparisons=ctx.state['strategy_comparisons'])
        run = dict(id=ctx.run_id, project_id=pid, status='incomplete', tasks=[task], summary='两种程序化玩家，未执行独立 QA。')
        version = store.history.capture(pid, kind='run_end', label='桌面与手机的实测路线', run=run)
        if version['accepted'] or version['evidence']['tasks'][0]['strategy_comparisons'] != task['strategy_comparisons']:
            raise ValueError('策略观察必须进入版本历史且不能单独使验收通过')
        svc.refresh_preview(pid)
        manifest = dict(project_id=pid, version_id=version['id'], revision=revision, pairs=task['strategy_comparisons'])
        save(output / 'manifest.json', manifest)
        return manifest
    finally:
        if owns_services:
            await asyncio.to_thread(svc.preview.close)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    result = asyncio.run(exercise(parser.parse_args().output))
    for pair in result['pairs']:
        print(pair['device'], *(route['status'] for route in pair['routes']), pair['report_url'])
