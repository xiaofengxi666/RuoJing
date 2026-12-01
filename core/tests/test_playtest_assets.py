import asyncio
import json

import pytest

from ruojing import playtest_assets as assets
from ruojing.config import Settings
from ruojing.engines.web import WebEngine
from ruojing.playtest_assets import ScenarioAsset, compare_performance, export_scenario, load_scenario, replay_scenario, source_revision
from ruojing.playtest_cli import main
from ruojing.playtesting import PlayScenario, ReplayScenario
from ruojing.storage import Storage


def scenario():
    return PlayScenario(name='按钮计数', seed=17, steps=[
        dict(action='wait', duration_ms=1200, label='采样'),
        dict(action='click', selector='#go', label='计数', expect=dict(area='progress', path='count', value=1))])


def test_export_load_excludes_old_pass_evidence_and_refuses_overwrite(tmp_path):
    report = tmp_path / 'report.json'
    destination = tmp_path / 'scenario.json'
    report.write_text(json.dumps(dict(ok=True, scenario=scenario().model_dump(), revision='old', id='pt_old',
                                     screenshots=[{'file':'old.png'}], performance={'available':True})))
    export_scenario(report, destination)
    loaded = load_scenario(destination)
    assert loaded.source_revision == 'old' and loaded.scenario == scenario()
    assert set(json.loads(destination.read_text('utf-8'))) == {'schema_version', 'scenario', 'source_revision', 'source_evidence_id'}
    with pytest.raises(FileExistsError):
        export_scenario(report, destination)
    report.write_text(json.dumps(dict(ok=False, scenario=scenario().model_dump())))
    with pytest.raises(ValueError, match='已通过'):
        export_scenario(report, tmp_path / 'bad.json')
    destination.write_text(scenario().model_dump_json(), encoding='utf-8')
    assert load_scenario(destination).scenario == scenario()


@pytest.mark.parametrize('version', [True, '1', 1.0, 2])
def test_unknown_or_coerced_schema_versions_are_rejected(version):
    with pytest.raises(ValueError):
        ScenarioAsset(schema_version=version, scenario=scenario())


def test_invalid_arbitrary_scripts_and_oversized_assets_are_rejected(tmp_path):
    path = tmp_path / 'bad.json'
    path.write_text(json.dumps(dict(name='注入脚本', steps=[dict(action='evaluate', label='伪造', script='count=1')])) )
    with pytest.raises(ValueError):
        load_scenario(path)
    path.write_bytes(b' ' * 256001)
    with pytest.raises(ValueError, match='字节限制'):
        load_scenario(path)


def test_extended_replays_keep_live_input_and_duration_limits():
    idle = dict(action='wait', duration_ms=152000, label='试炼倒计时')
    definition = dict(name='自然结算', steps=[idle])
    assert isinstance(ScenarioAsset(scenario=definition).scenario, ReplayScenario)
    with pytest.raises(ValueError):
        PlayScenario.model_validate(definition)
    for steps in ([{**idle, 'action': 'key'}], [{**idle, 'hold': ['KeyW']}], [idle, idle]):
        with pytest.raises(ValueError):
            ScenarioAsset(scenario={**definition, 'steps': steps})


def test_revision_matches_storage_including_vcs_metadata_files(tmp_path):
    storage = Storage(tmp_path)
    project = storage.create_project('revision fixture', 'web', '2d')
    root = storage.game_dir(project['id'])
    for name, data in [('index.html', 'hello'), ('src/a.js', 'let a=1;'), ('.git', 'worktree path'), ('build/x', 'generated')]:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data, encoding='utf-8')
    assert source_revision(root) == storage.game_revision(project['id'])


def test_replay_rejects_changes_during_run_and_outputs_inside_source(tmp_path, monkeypatch):
    root = tmp_path / 'game'
    root.mkdir()
    (root / 'index.html').write_text('first')
    path = tmp_path / 'scenario.json'
    path.write_text(ScenarioAsset(scenario=scenario()).model_dump_json(), encoding='utf-8')

    async def changed(browser, game, output, definition, *, production=False):
        (game / 'index.html').write_text('second')
        return dict(ok=True, errors=[])

    monkeypatch.setattr(assets, 'run_scenario', changed)
    with pytest.raises(ValueError, match='源码目录之外'):
        asyncio.run(replay_scenario('fixture', root, path, root / 'out'))
    report = asyncio.run(replay_scenario('fixture', root, path, tmp_path / 'out'))
    assert not report['ok'] and '源码发生变化' in report['errors'][0]
    assert report['evidence_scope'] == 'standalone'


def performance_report():
    return dict(ok=True, revision='a', scenario=scenario().model_dump(),
        capture_environment=dict(width=1440, height=900, device_scale_factor=1, seed=17),
        performance=dict(available=True, environment=dict(browser='same', host_id='same', rendering='default'),
                         frames=dict(sample_count=60, sufficient_sample=True, avg_frame_ms=16), metrics={}, metric_deltas={}))


@pytest.mark.parametrize('change', ['seed', 'environment', 'samples', 'missing_environment', 'failed', 'viewport'])
def test_comparison_requires_passed_fixed_conditions(change):
    before, after = performance_report(), performance_report()
    if change == 'seed':
        after['scenario']['seed'] = 18
    elif change == 'environment':
        after['performance']['environment']['browser'] = 'other'
    elif change == 'samples':
        after['performance']['frames']['sample_count'] = 59
    elif change == 'missing_environment':
        before['performance']['environment'] = after['performance']['environment'] = {}
    elif change == 'failed':
        after['ok'] = False
    else:
        after['capture_environment']['width'] = 500
    result = compare_performance(before, after)
    assert not result['comparable'] and result['reasons'] and not result['changes']


def test_comparison_reports_only_finite_numeric_deltas_and_clear_type_errors():
    before, after = performance_report(), performance_report()
    after['performance']['frames']['avg_frame_ms'] = 18
    before['performance']['metrics']['bad'] = after['performance']['metrics']['bad'] = float('nan')
    result = compare_performance(before, after)
    assert result['comparable'] and result['changes']['frames.avg_frame_ms']['delta'] == 2
    assert 'metrics.bad' not in result['changes']
    for bad in [[], dict(before, performance=None), dict(before, scenario=[]),
                dict(before, performance=dict(before['performance'], frames=7))]:
        with pytest.raises(ValueError):
            compare_performance(bad, after)


def test_cli_errors_and_inventory_exit_codes(tmp_path, capsys):
    assert main(['profiles', '--root', str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out)['count'] == 0
    assert main(['export', '--report', str(tmp_path / 'missing'), '--output', str(tmp_path / 'out')]) == 2
    assert capsys.readouterr().err


@pytest.mark.parametrize('passed,exit_code', [(True, 0), (False, 1)])
def test_cli_run_status_and_report_path(tmp_path, monkeypatch, capsys, passed, exit_code):
    from ruojing import playtest_cli

    async def replay(*args):
        return dict(ok=passed, revision='fresh', errors=[] if passed else ['assertion failed'])

    monkeypatch.setattr(playtest_cli, 'replay_scenario', replay)
    assert main(['run', '--browser', 'fixture', '--game', str(tmp_path), '--scenario', str(tmp_path / 'scenario.json'),
                 '--output', str(tmp_path / 'out')]) == exit_code
    result = json.loads(capsys.readouterr().out)
    assert result['ok'] is passed and result['revision'] == 'fresh' and result['report'].endswith('report.json')


def test_real_browser_replay_uses_current_revision_and_collects_diagnostics(tmp_path):
    browser = WebEngine(Settings(tmp_path / 'settings.json')).browser()
    if not browser:
        pytest.skip('Chromium unavailable')
    root = tmp_path / 'game'
    root.mkdir()
    source = '<button id="go">go</button><script>let count=0;go.onclick=()=>count+=INCREMENT;window.__ruojingInspect=()=>({count});</script>'
    (root / 'index.html').write_text(source.replace('INCREMENT', '1'))
    path = tmp_path / 'scenario.json'
    path.write_text(ScenarioAsset(scenario=scenario(), source_revision='old').model_dump_json(), encoding='utf-8')
    first = asyncio.run(replay_scenario(browser, root, path, tmp_path / 'first'))
    assert first['ok'], first['errors']
    assert first['performance']['available'], first['performance']
    assert first['performance']['frames']['sample_count'] >= 60
    assert first['profile_cleanup']['removed']
    assert first['evidence_scope'] == 'standalone' and first['revision'] != 'old'
    export_scenario(tmp_path / 'first/report.json', tmp_path / 'exported.json')
    (root / 'index.html').write_text(source.replace('INCREMENT', '2'))
    second = asyncio.run(replay_scenario(browser, root, tmp_path / 'exported.json', tmp_path / 'second'))
    assert not second['ok'] and second['revision'] != first['revision']
    assert second['checks'][0]['actual'] == 2
    assert json.loads((tmp_path / 'second/report.json').read_text('utf-8'))['ok'] is False


def test_real_browser_unsupported_diagnostics_do_not_fail_gameplay(tmp_path, monkeypatch):
    from ruojing.playtesting import CDP, run_scenario
    browser = WebEngine(Settings(tmp_path / 'settings.json')).browser()
    if not browser:
        pytest.skip('Chromium unavailable')
    root = tmp_path / 'game'
    root.mkdir()
    (root / 'index.html').write_text('<h1>ready</h1><script>console.log("kept")</script>')
    send = CDP.send

    async def unsupported(self, method, *args, **kwargs):
        if method == 'Performance.enable':
            raise RuntimeError('unsupported')
        return await send(self, method, *args, **kwargs)

    monkeypatch.setattr(CDP, 'send', unsupported)
    result = asyncio.run(run_scenario(browser, root, tmp_path / 'out', PlayScenario(name='文字检查', steps=[
        dict(action='inspect', label='标题', expect=dict(area='start', source='text', operator='contains', value='ready'))])))
    assert result['ok'] and not result['performance']['available']
    assert result['profile_cleanup']['removed'] and result['console_logs'][0]['text'] == 'kept'
