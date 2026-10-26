"""Compare fresh Chromium processes with fresh contexts in one process; synthetic local fixture only."""
import argparse
import asyncio
import base64
import contextlib
import json
import platform
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from websockets.asyncio.client import connect
from ruojing.config import Settings
from ruojing.engines.base import _kill_tree
from ruojing.engines.web import WebEngine
from ruojing.playtest_diagnostics import tracked_profile
from ruojing.playtesting import CDP, PlayStep, _debug_port, _launch_args, _spawn_options, game_server, perform


@contextlib.asynccontextmanager
async def launched(browser, output, cleanup):
    process = None
    with tracked_profile(cleanup) as profile, (output / 'browser.log').open('wb') as log:
        try:
            started = time.perf_counter()
            process = await asyncio.create_subprocess_exec(*_launch_args(browser, profile),
                stdout=asyncio.subprocess.DEVNULL, stderr=log, **_spawn_options())
            port = await _debug_port(Path(profile), process, browser, output / 'browser.log')
            endpoint = f'ws://127.0.0.1:{port[0]}{port[1]}'
            async with connect(endpoint, proxy=None) as socket:
                control = CDP(socket)
                try:
                    version = await control.send('Browser.getVersion', session=False)
                    startup = time.perf_counter() - started
                    yield endpoint, startup, version['product']
                finally:
                    with contextlib.suppress(Exception):
                        await control.send('Browser.close', session=False)
                    await control.close()
        finally:
            if process and process.returncode is None:
                try:
                    await asyncio.wait_for(process.wait(), 3)
                except TimeoutError:
                    _kill_tree(process.pid)
                    await process.wait()


async def case(endpoint, origin, version, output):
    started = time.perf_counter()
    async with connect(endpoint, max_size=16_000_000, proxy=None) as socket:
        cdp = CDP(socket)  # Fresh event/error collector for every case.
        cdp.origin = origin
        context = None
        try:
            context = (await cdp.send('Target.createBrowserContext', {'disposeOnDetach': True}, session=False))['browserContextId']
            await cdp.send('Browser.setDownloadBehavior', {'behavior': 'deny', 'browserContextId': context}, session=False)
            target = await cdp.send('Target.createTarget', {'url': 'about:blank', 'browserContextId': context}, session=False)
            session = await cdp.send('Target.attachToTarget', {'targetId': target['targetId'], 'flatten': True}, session=False)
            cdp.session = session['sessionId']
            for domain in ('Page', 'Runtime', 'Network'):
                await cdp.send(domain + '.enable')
            await cdp.send('Fetch.enable', {'patterns': [{'urlPattern': '*'}]})
            await cdp.send('Emulation.setDeviceMetricsOverride', {'width': 1440, 'height': 900, 'deviceScaleFactor': 1, 'mobile': False})
            await cdp.send('Page.navigate', {'url': origin + '/index.html'})
            for _ in range(100):
                if await cdp.evaluate('window.fixtureReady === true'):
                    break
                await asyncio.sleep(.05)
            else:
                raise ValueError('fixture did not load')
            loaded = time.perf_counter()
            observed = await cdp.evaluate('({initial:window.initialStorage, version:window.fixtureVersion, state:window.count})')
            assert observed == {'initial': [None, None, '', False], 'version': version, 'state': 0}, observed
            await perform(cdp, PlayStep(action='click', selector='#go', label='increment', duration_ms=150))
            assert await cdp.evaluate('window.count') == 1
            image = await cdp.send('Page.captureScreenshot', {'format': 'png'})
            (output / 'frame.png').write_bytes(base64.b64decode(image['data']))
            assert not cdp.errors and not cdp.blocked, (cdp.errors, cdp.blocked)
            assert [entry['text'] for entry in cdp.console_logs] == [f'case-{version}']
        finally:
            try:
                if context:
                    await cdp.send('Target.disposeBrowserContext', {'browserContextId': context}, session=False)
            finally:
                await cdp.close()
    return dict(seconds=time.perf_counter() - started, setup_navigation_seconds=loaded - started,
                storage_isolated=True, module_version=version, logs_isolated=True)


DOCUMENT = '''<!doctype html><style>button{margin:50px;padding:20px}</style><button id="go">increment</button>
<script type="module">import {version} from './version.js';
window.initialStorage=[localStorage.getItem('fixture'),sessionStorage.getItem('fixture'),document.cookie,('fixtureState' in window)];
localStorage.setItem('fixture','used');sessionStorage.setItem('fixture','used');document.cookie='fixture=used;path=/';
window.fixtureState=true;window.count=0;window.fixtureVersion=version;
document.querySelector('#go').onclick=()=>{window.count++;document.querySelector('#go').textContent=window.count;};
console.log('case-'+version);window.fixtureReady=true;</script>'''


async def benchmark(browser, output, rounds, cases):
    output.mkdir(parents=True, exist_ok=False)
    game = output / 'fixture'
    game.mkdir()
    (game / 'index.html').write_text(DOCUMENT, encoding='utf-8')
    measurements = []
    version = 0
    with game_server(game) as origin:
        for repeat in range(rounds):
            for mode in (('fresh', 'shared') if repeat % 2 == 0 else ('shared', 'fresh')):
                folder = output / f'{repeat}-{mode}'
                folder.mkdir()
                record = dict(round=repeat, mode=mode, cases=[], startups=[], cleanups=[])
                start = time.perf_counter()
                if mode == 'shared':
                    cleanup = {}
                    async with launched(browser, folder, cleanup) as (endpoint, startup, product):
                        record['startups'].append(startup)
                        for index in range(cases):
                            version += 1
                            (game / 'version.js').write_text(f'export const version={version};', encoding='utf-8')
                            target = folder / str(index)
                            target.mkdir()
                            record['cases'].append(await case(endpoint, origin, version, target))
                    record['cleanups'].append(cleanup)
                else:
                    for index in range(cases):
                        version += 1
                        (game / 'version.js').write_text(f'export const version={version};', encoding='utf-8')
                        target = folder / str(index)
                        target.mkdir()
                        cleanup = {}
                        async with launched(browser, target, cleanup) as (endpoint, startup, product):
                            record['startups'].append(startup)
                            record['cases'].append(await case(endpoint, origin, version, target))
                        record['cleanups'].append(cleanup)
                record.update(total_seconds=time.perf_counter() - start, browser=product)
                measurements.append(record)
                print(json.dumps({key: record[key] for key in ('round', 'mode', 'total_seconds') }), flush=True)
    median = {mode: statistics.median(item['total_seconds'] for item in measurements if item['mode'] == mode)
              for mode in ('fresh', 'shared')}
    result = dict(platform=platform.platform(), rounds=rounds, cases_per_round=cases, measurements=measurements,
        median_batch_seconds=median, median_saving_seconds=median['fresh'] - median['shared'],
        median_saving_percent=100 * (1 - median['shared'] / median['fresh']),
        note='Synthetic fixture; includes shared first startup and all cleanup. Fresh context/page/collector in both modes. '
             'No production pooling; process crash and concurrent long scenes require separate evaluation.')
    (output / 'result.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(json.dumps({key: value for key, value in result.items() if key != 'measurements'}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--browser')
    parser.add_argument('--rounds', type=int, default=4, choices=range(2, 11))
    parser.add_argument('--cases', type=int, default=4, choices=range(2, 13))
    args = parser.parse_args()
    browser = args.browser or WebEngine(Settings()).browser()
    if not browser:
        parser.error('Chromium is required')
    asyncio.run(asyncio.wait_for(benchmark(browser, args.output.resolve(), args.rounds, args.cases), 600))
