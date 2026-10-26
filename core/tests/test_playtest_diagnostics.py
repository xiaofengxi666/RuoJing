import asyncio
from pathlib import Path

import pytest

from ruojing import playtest_diagnostics as diagnostics
from ruojing.playtest_diagnostics import PerformanceProbe, frame_statistics, profile_inventory, tracked_profile


def test_frame_statistics_are_bounded_and_do_not_call_short_samples_reliable():
    assert frame_statistics([None, True, '1', -1, float('nan'), float('inf')]) == dict(sample_count=0, sufficient_sample=False)
    small = frame_statistics([10, 20, 51])
    assert small['p95_frame_ms'] == 51 and small['long_frames'] == 1 and not small['sufficient_sample']
    bounded = frame_statistics([10000] * 100 + [16] * 300)
    assert bounded['sample_count'] == 300 and bounded['avg_frame_ms'] == 16 and bounded['sufficient_sample']


@pytest.mark.parametrize('mode', ['unsupported', 'timeout', 'malformed', 'finish_failure'])
def test_optional_probe_errors_are_diagnostics(mode, monkeypatch):
    monkeypatch.setattr(diagnostics, 'PROBE_TIMEOUT_SECONDS', .02)

    class Connection:
        async def send(self, method, params=None, **kwargs):
            if mode == 'timeout':
                await asyncio.Event().wait()
            if mode == 'unsupported':
                raise ValueError('Unsupported CDP command')
            if mode == 'malformed':
                return None
            if method == 'Browser.getVersion':
                return {'product': 'fixture-browser'}
            if method == 'Page.getFrameTree':
                return {'frameTree': {'frame': {'id': '1'}}}
            if method == 'Page.createIsolatedWorld':
                return {'executionContextId': 3}
            if method == 'Runtime.evaluate' and params.get('returnByValue'):
                raise RuntimeError('connection lost')
            return {}

    async def run():
        probe = PerformanceProbe(Connection())
        await probe.start()
        return await probe.finish()

    report = asyncio.run(run())
    assert report['mode'] == 'diagnostic_only' and not report['available'] and report['error']


def test_cleanup_success_and_failure_are_recorded_without_deleting_inventory(tmp_path, monkeypatch):
    result = {}
    with tracked_profile(result, directory=tmp_path) as directory:
        (Path(directory) / 'data').write_bytes(b'12345')
    assert result['profile_cleanup']['removed'] is True and not Path(directory).exists()

    class LockedDirectory:
        def __init__(self, **kwargs):
            self.name = str(tmp_path / 'ruojing-play-locked')
            Path(self.name).mkdir()

        def cleanup(self):
            raise PermissionError('busy')

    monkeypatch.setattr(diagnostics.tempfile, 'TemporaryDirectory', LockedDirectory)
    with tracked_profile(result) as directory:
        (Path(directory) / 'data').write_bytes(b'12345')
    assert result['profile_cleanup']['removed'] is False
    assert result['profile_cleanup']['bytes'] == 5
    assert result['profile_cleanup']['error'] == 'PermissionError'
    (tmp_path / 'unrelated').mkdir()
    inventory = profile_inventory(tmp_path)
    assert inventory['count'] == 1 and inventory['bytes'] == 5
    assert (Path(directory) / 'data').read_bytes() == b'12345'


def test_profile_inventory_does_not_follow_links(tmp_path):
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / 'secret').write_bytes(b'private')
    try:
        (tmp_path / 'ruojing-play-link').symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip('symlink creation not available')
    assert profile_inventory(tmp_path)['count'] == 0


def test_real_browser_cancellation_during_diagnostics_preserves_cleanup_and_logs(tmp_path, monkeypatch):
    import contextlib
    from ruojing import playtesting
    from ruojing.config import Settings
    from ruojing.engines.web import WebEngine
    browser = WebEngine(Settings(tmp_path / 'settings.json')).browser()
    if not browser:
        pytest.skip('Chromium unavailable')
    root = tmp_path / 'game'
    root.mkdir()
    (root / 'index.html').write_text('<p>ready</p><script>console.log("retained")</script>')
    observed = {}

    @contextlib.contextmanager
    def capture_profile(result):
        with tracked_profile(result, directory=tmp_path) as folder:
            try:
                yield folder
            finally:
                observed['result'] = result

    async def cancel():
        reached = asyncio.Event()

        async def finish(self):
            reached.set()
            await asyncio.Event().wait()

        monkeypatch.setattr(PerformanceProbe, 'finish', finish)
        monkeypatch.setattr(playtesting, 'tracked_profile', capture_profile)
        task = asyncio.create_task(playtesting.run_scenario(browser, root, tmp_path / 'out',
            playtesting.PlayScenario(name='取消检查', steps=[dict(action='inspect', label='ready')])))
        try:
            await asyncio.wait_for(reached.wait(), 25)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    asyncio.run(cancel())
    assert observed['result']['profile_cleanup']['removed']
    assert observed['result']['console_logs'][0]['text'] == 'retained'


@pytest.mark.parametrize('phase', ['start', 'finish'])
def test_real_browser_slow_diagnostics_do_not_consume_gameplay_timeout(tmp_path, monkeypatch, phase):
    from ruojing import playtesting
    from ruojing.config import Settings
    from ruojing.engines.web import WebEngine
    browser = WebEngine(Settings(tmp_path / 'settings.json')).browser()
    if not browser:
        pytest.skip('Chromium unavailable')
    root = tmp_path / 'game'
    root.mkdir()
    (root / 'index.html').write_text('<p>ready</p>')
    monkeypatch.setattr(playtesting, 'SCENARIO_TIMEOUT_SECONDS', 2)
    monkeypatch.setattr(diagnostics, 'PROBE_TIMEOUT_SECONDS', 2.1)
    send = playtesting.CDP.send

    async def slow_sampling(self, method, *args, **kwargs):
        if (phase == 'start' and method == 'Performance.enable') or (phase == 'finish' and method == 'Runtime.evaluate'
                and args and args[0].get('expression') == 'globalThis.__ruojingFrameSample()'):
            await asyncio.Event().wait()  # Production probe's own timeout must contain this.
        return await send(self, method, *args, **kwargs)

    monkeypatch.setattr(playtesting.CDP, 'send', slow_sampling)
    result = asyncio.run(playtesting.run_scenario(browser, root, tmp_path / 'out',
        playtesting.PlayScenario(name='慢诊断检查', steps=[dict(action='inspect', label='ready')])) )
    assert result['ok'], result['errors']
    assert not result['performance']['available'] and result['profile_cleanup']['removed']
