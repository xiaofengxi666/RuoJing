"""Platform wire contracts and negative evidence gates; no SDK, login or device required."""
import asyncio
import json
import shutil
import sys
import zipfile
from pathlib import Path

import pytest

from conftest import creator_client, reply
from ruojing.config import Settings
from ruojing.engines.android import AndroidEngine
from ruojing.engines.base import BuildResult
from ruojing.engines.toolchain import capture, command
from ruojing.engines.wechat import WechatEngine
from ruojing.runtime.rollout import RecoveryRequired
from ruojing.runtime.tools import ToolContext, registry

PNG = bytes.fromhex('89504e470d0a1a0a') + b'controlled-screenshot'


def engine(cls, tmp_path):
    result = cls(Settings(tmp_path / 'settings.json'))
    root = tmp_path / 'game'
    result.scaffold(root, {'id': 'prj_fixture', 'name': '中文工程 Demo', 'dimension': '2d'})
    return result, root


@pytest.mark.parametrize('cls,entry', [(WechatEngine, 'app.js'), (AndroidEngine, 'app/build.gradle')])
def test_scaffold_preserves_edits_and_source_export_excludes_local_state(tmp_path, cls, entry):
    adapter, root = engine(cls, tmp_path)
    (root / entry).write_text('user edit', 'utf-8')
    adapter.scaffold(root, {'name': 'other', 'dimension': '2d'})
    assert (root / entry).read_text('utf-8') == 'user edit'
    for name in ('local.properties', 'project.private.config.json', 'release.jks'):
        (root / name).write_text('local-only', 'utf-8')
    (root / '.gradle').mkdir()
    (root / '.gradle/cache').write_text('cache')
    result = asyncio.run(adapter.export(root, 'source'))
    assert result.ok and result.details['verification'] == 'source_exported'
    with zipfile.ZipFile(root / result.artifacts[0]) as archive:
        assert entry in archive.namelist()
        assert not {'local.properties', 'project.private.config.json', 'release.jks', '.gradle/cache'} & set(archive.namelist())


def test_environment_read_is_passive_and_missing_tools_cannot_pass_runtime(tmp_path, monkeypatch):
    adapter, root = engine(WechatEngine, tmp_path)
    monkeypatch.setattr(adapter, 'node', lambda: None)
    monkeypatch.setattr(adapter, 'executable', lambda: None)
    monkeypatch.setattr(adapter, 'automator', lambda: None)
    async def forbidden(*args, **kwargs):
        pytest.fail('passive detection must not spawn or install anything')
    monkeypatch.setattr('ruojing.engines.wechat.run_process', forbidden)
    assert not adapter.environment()['ready']['run']
    assert asyncio.run(adapter.detect(root)).details['verification'] == 'environment_detected'
    assert not asyncio.run(adapter.run(root)).ok
    assert asyncio.run(adapter.open(root)).error_code == 'NOT_CONFIGURED'
    assert asyncio.run(adapter.export(root, 'source')).ok


@pytest.mark.skipif(not shutil.which('node'), reason='Node.js not installed')
def test_wechat_actual_syntax_validation_and_path_boundary(tmp_path):
    adapter, root = engine(WechatEngine, tmp_path)
    (root / 'data.json').write_text('[1,2,3]', 'utf-8')
    assert asyncio.run(adapter.validate(root)).ok
    (root / 'app.js').write_text('function (', 'utf-8')
    assert not asyncio.run(adapter.validate(root)).ok
    (root / 'project.config.json').write_text(json.dumps({'miniprogramRoot': '../..'}))
    result = asyncio.run(adapter.validate(root))
    assert not result.ok and result.error_code == 'INVALID_PROJECT'


@pytest.mark.parametrize('failure', ['', 'exit', 'token', 'page', 'errors', 'screenshot', 'report'])
def test_wechat_run_requires_live_page_and_current_report(tmp_path, monkeypatch, failure):
    adapter, root = engine(WechatEngine, tmp_path)
    monkeypatch.setattr(adapter, 'executable', lambda: 'cli')
    monkeypatch.setattr(adapter, 'node', lambda: 'node')
    monkeypatch.setattr(adapter, 'automator', lambda: 'automator')
    async def checked(_): return BuildResult(True, 'validate')
    monkeypatch.setattr(adapter, 'validate', checked)
    async def process(args, **kwargs):
        if args[0] == 'cli':
            assert args[1] == 'auto' and args[args.index('--project') + 1] == str(root)
            return 0, 'IDE opened'
        _, port, page, report, screenshot, token, seconds = args[2:]
        if failure != 'report':
            Path(report).write_text(json.dumps({'token': 'old' if failure == 'token' else token,
                'page': 'other' if failure == 'page' else page, 'ok': True,
                'errors': ['runtime failure'] if failure == 'errors' else []}))
        if failure != 'screenshot': Path(screenshot).write_bytes(PNG)
        return (1 if failure == 'exit' else 0), 'probe completed'
    monkeypatch.setattr('ruojing.engines.wechat.run_process', process)
    result = asyncio.run(adapter.run(root))
    assert result.ok is (not failure)
    assert result.details['verification'] == ('unverified' if failure else 'runtime_observed')


def test_wechat_open_is_not_runtime_and_preview_needs_new_qr(tmp_path, monkeypatch):
    adapter, root = engine(WechatEngine, tmp_path)
    monkeypatch.setattr(adapter, 'executable', lambda: 'cli')
    async def checked(_): return BuildResult(True, 'validate')
    async def process(*args, **kwargs): return 0, 'accepted'
    monkeypatch.setattr(adapter, 'validate', checked)
    monkeypatch.setattr('ruojing.engines.wechat.run_process', process)
    opened = asyncio.run(adapter.open(root))
    assert opened.ok and opened.action == 'open' and opened.details['verification'] == 'open_requested'
    result = asyncio.run(adapter.export(root, 'preview'))
    assert not result.ok and result.action == 'export'
    assert asyncio.run(adapter.export(root, 'windows')).error_code == 'UNSUPPORTED_TARGET'
    cfg = json.loads((root / 'project.config.json').read_text('utf-8'))
    cfg['compileType'] = 'game'
    (root / 'project.config.json').write_text(json.dumps(cfg))
    assert asyncio.run(adapter.run(root)).error_code == 'DEVICE_REVIEW_REQUIRED'


def apk_files(root):
    folder = root / 'app/build/outputs/apk/debug'
    folder.mkdir(parents=True, exist_ok=True)
    apk = folder / 'app-debug.apk'
    with zipfile.ZipFile(apk, 'w') as archive:
        archive.writestr('AndroidManifest.xml', 'binary manifest fixture')
    (folder / 'output-metadata.json').write_text(json.dumps({'elements': [{'outputFile': apk.name, 'filters': []}]}))
    return apk


@pytest.mark.parametrize('failure', ['', 'gradle', 'timeout', 'missing', 'escape', 'split'])
def test_android_build_requires_success_and_valid_scoped_artifact(tmp_path, monkeypatch, failure):
    adapter, root = engine(AndroidEngine, tmp_path)
    monkeypatch.setattr(adapter, 'sdk', lambda: tmp_path / 'sdk')
    monkeypatch.setattr(adapter, 'java', lambda: str(tmp_path / 'jdk/bin/java'))
    monkeypatch.setattr(adapter, 'executable', lambda: 'gradle')
    apk = apk_files(root)
    if failure == 'missing': apk.unlink()
    if failure in {'escape', 'split'}:
        (apk.parent / 'output-metadata.json').write_text(json.dumps({'elements': [
            {'outputFile': '../../../../../outside.apk' if failure == 'escape' else apk.name,
             'filters': [{'filterType': 'ABI'}] if failure == 'split' else []}]}))
    async def process(args, **kwargs):
        assert ':app:assembleDebug' in args and kwargs['env']['ANDROID_HOME'] == str(tmp_path / 'sdk')
        return (-1 if failure == 'timeout' else 1 if failure == 'gradle' else 0), 'Gradle result'
    monkeypatch.setattr('ruojing.engines.android.run_process', process)
    result = asyncio.run(adapter.validate(root))
    assert result.ok is (not failure)
    if not failure:
        assert result.details['verification'] == 'compiled'
        assert result.artifacts == [apk.relative_to(root).as_posix()]
    if failure == 'timeout': assert result.error_code == 'TIMEOUT'


@pytest.mark.parametrize('devices,expected', [
    ('serial1 device product:x\n', 'serial1'),
    ('serial1 device\nserial2 device\n', None),
    ('serial1 unauthorized\n', None), ('serial1 offline\n', None), ('', None),
])
def test_android_device_selection_never_guesses_among_devices(tmp_path, monkeypatch, devices, expected):
    adapter, root = engine(AndroidEngine, tmp_path)
    monkeypatch.setattr(adapter, 'sdk_tool', lambda name: 'adb' if name == 'adb' else None)
    async def process(*args, **kwargs): return 0, 'List of devices attached\n' + devices
    monkeypatch.setattr('ruojing.engines.android.run_process', process)
    if expected:
        assert asyncio.run(adapter.select_device(root)) == (expected, None)
    else:
        with pytest.raises(ValueError): asyncio.run(adapter.select_device(root))


@pytest.mark.parametrize('failure', ['', 'install', 'launch', 'pid', 'crash', 'foreground', 'screenshot'])
def test_android_runtime_checks_launch_process_foreground_and_screenshot(tmp_path, monkeypatch, failure):
    adapter, root = engine(AndroidEngine, tmp_path)
    apk = apk_files(root)
    monkeypatch.setattr(adapter, 'sdk_tool', lambda name: name)
    async def compiled(_): return BuildResult(True, 'validate', artifacts=[apk.relative_to(root).as_posix()])
    async def selected(_): return 'emulator-5554', None
    async def sleep(_): pass
    monkeypatch.setattr(adapter, 'validate', compiled)
    monkeypatch.setattr(adapter, 'select_device', selected)
    monkeypatch.setattr('ruojing.engines.android.asyncio.sleep', sleep)
    seen = []
    async def process(args, **kwargs):
        seen.append(args)
        if args[0] == 'aapt2':
            return 0, "package: name='com.ruojing.demo'\nlaunchable-activity: name='com.ruojing.demo.MainActivity'"
        assert args[:3] == ['adb', '-s', 'emulator-5554']
        if 'install' in args: return (1, 'INSTALL_FAILED') if failure == 'install' else (0, 'Success')
        if 'start' in args: return 0, 'Error: activity missing' if failure == 'launch' else 'Status: ok'
        if 'pidof' in args: return 0, '' if failure == 'pid' else '4281\n'
        if 'logcat' in args: return 0, 'FATAL EXCEPTION' if failure == 'crash' else 'running'
        if 'dumpsys' in args: return 0, 'mResumedActivity: { com.other/Main }' if failure == 'foreground' else 'mResumedActivity: { com.ruojing.demo/.MainActivity }'
        return 0, ''
    async def screenshot(args, path, **kwargs):
        assert args[:3] == ['adb', '-s', 'emulator-5554']
        assert kwargs['detach'] is True
        path.write_bytes(b'error' if failure == 'screenshot' else PNG)
        return 0, ''
    monkeypatch.setattr('ruojing.engines.android.run_process', process)
    monkeypatch.setattr('ruojing.engines.android.capture', screenshot)
    result = asyncio.run(adapter.run(root))
    assert result.ok is (not failure)
    assert result.action == 'run'
    assert any(path.endswith('.log') for path in result.artifacts)
    assert result.details['verification'] == ('unverified' if failure else 'runtime_observed')


def test_android_cancel_terminates_only_emulator_started_by_this_call(tmp_path, monkeypatch):
    adapter, root = engine(AndroidEngine, tmp_path)
    monkeypatch.setattr(adapter, 'sdk_tool', lambda name: name)
    killed = []
    class Process:
        pid = 1234
        returncode = None
        async def wait(self): self.returncode = 1
    process = Process()
    async def spawn(*args, **kwargs): return process
    async def kill(child): killed.append(child)
    async def run(args, **kwargs):
        if 'devices' in args: return 0, 'List of devices attached\n'
        if '-list-avds' in args: return 0, 'Test_Device\n'
        raise asyncio.CancelledError()
    monkeypatch.setattr('ruojing.engines.android.run_process', run)
    monkeypatch.setattr('ruojing.engines.android.start_process', spawn)
    monkeypatch.setattr('ruojing.engines.android.kill_tree', kill)
    with pytest.raises(asyncio.CancelledError): asyncio.run(adapter.select_device(root))
    assert killed == [process] and process.returncode == 1


def test_binary_capture_does_not_decode_screenshot(tmp_path):
    target = tmp_path / 'screen.png'
    code, log = asyncio.run(capture([sys.executable, '-c', "import sys; sys.stdout.buffer.write(bytes(range(256)))"], target))
    assert code == 0 and target.read_bytes() == bytes(range(256))


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows vendor batch CLIs')
def test_windows_batch_arguments_reject_shell_expansion_and_support_spaces(tmp_path):
    from ruojing.engines.base import run_process
    batch = tmp_path / '工具 with spaces.cmd'
    batch.write_text('@echo off\necho %~1\n', 'ascii')
    code, log = asyncio.run(run_process(command(str(batch), 'value with spaces')))
    assert code == 0 and log.strip() == 'value with spaces'
    for value in ['x & echo injected', '%PATH%', 'x\nexit', 'x"']:
        with pytest.raises(ValueError): command(str(batch), value)


@pytest.mark.parametrize('platform', ['wechat', 'android'])
def test_platform_project_settings_tools_and_capability_api(tmp_path, monkeypatch, platform):
    monkeypatch.setenv('RUOJING_HOME', str(tmp_path))
    with creator_client(monkeypatch) as http:
        project = http.post('/api/projects', json={'name': 'Platform', 'engine': platform, 'dimension': '2d'})
        assert project.status_code == 200
        pid = project.json()['id']
        env = http.get('/api/engines/toolchains')
        assert env.status_code == 200 and env.json()[platform]['execution_host'] == 'backend'
        assert http.get('/api/engines/toolchains', headers={'Authorization': ''}).status_code == 401
        assert http.put('/api/settings', json={'creation': {'engine': platform}, 'engines': {'android_avd': 'demo'}}).status_code == 200
        exported = http.post(f'/api/projects/{pid}/build', json={'action': 'export', 'target': 'source'}).json()
        assert exported['ok'] and exported['details']['verification'] == 'source_exported'
        downloaded = http.get(f'/api/projects/{pid}/artifact', params={'path': exported['artifacts'][0]})
        assert downloaded.status_code == 200 and downloaded.content[:2] == b'PK'
        statuses = http.get('/api/capabilities/status').json()['capabilities']
        status = next(row for row in statuses if row['id'] == 'engine.' + platform)
        assert status['operations']['open'] and status['last_execution']['operation'] == 'export'
        assert not any(record['operation'] == 'run' for record in status['executions'])


def test_native_open_keeps_existing_execution_permission_gate(services):
    svc = services(lambda *_: reply('unused'))
    pid = svc.storage.create_project('wx', 'wechat', '2d')['id']
    ctx = ToolContext(svc, pid, role='engine_engineer')
    with pytest.raises(RecoveryRequired):
        asyncio.run(registry.call(ctx, 'engine_open', {}, ['engine_open']))


@pytest.mark.parametrize('platform', ['wechat', 'android'])
def test_platform_fallback_plan_uses_platform_engineer_without_mandatory_assets(platform):
    from ruojing.runtime.team import default_plan
    plan = default_plan({'engine': platform, 'dimension': '2d'}, '创建一个记事应用')
    assert [task['role'] for task in plan['tasks']] == ['designer', 'engine_engineer', 'qa']
    assert plan['tasks'][1]['depends_on'] == ['design']
    assert 'engine_detect' in plan['tasks'][1]['instructions']


def test_missing_device_tools_preserve_compiled_apk_for_manual_review(tmp_path, monkeypatch):
    adapter, root = engine(AndroidEngine, tmp_path)
    apk = apk_files(root)
    async def compiled(_): return BuildResult(True, 'validate', artifacts=[apk.relative_to(root).as_posix()])
    monkeypatch.setattr(adapter, 'validate', compiled)
    monkeypatch.setattr(adapter, 'sdk_tool', lambda _: None)
    result = asyncio.run(adapter.run(root))
    assert not result.ok and result.error_code == 'NOT_CONFIGURED'
    assert result.artifacts == [apk.relative_to(root).as_posix()]
    assert result.details['verification'] == 'unverified'
