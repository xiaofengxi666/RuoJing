import asyncio
import html
import json
import shutil
import subprocess
from urllib.parse import parse_qs, urlsplit

import pytest

from ruojing.config import Settings
from ruojing.engines import create_engines
from ruojing.engines.base import BuildResult
from ruojing.engines.web import WebEngine


@pytest.mark.parametrize("engine_id", ["cocos", "unity", "unreal"])
def test_unimplemented_runtime_cannot_pass_by_only_validating(tmp_path, monkeypatch, engine_id):
    engine = create_engines(Settings(tmp_path / "settings.json"))[engine_id]

    async def validate(_):
        pytest.fail("run must not substitute static validation for actual execution")

    monkeypatch.setattr(engine, "validate", validate)
    result = asyncio.run(engine.run(tmp_path))
    assert result.action == "run" and not result.ok
    assert "暂未实现" in result.log


@pytest.mark.parametrize("failure", ["unreachable", "not_executed", "wrong_token", "wrong_url", "error", "no_error_count", "process"])
def test_web_smoke_requires_current_page_execution_evidence(tmp_path, monkeypatch, failure):
    engine = WebEngine(Settings(tmp_path / "settings.json"))
    monkeypatch.setattr(engine, "browser", lambda: "browser")

    async def process(args, **kwargs):
        probe = args[-1]
        token = parse_qs(urlsplit(probe).query)["__ruojing_smoke"][0]
        if failure == "unreachable":
            return 0, '<html><body>ERR_CONNECTION_REFUSED</body></html>'
        if failure == "not_executed":
            # A literal marker in script source cannot certify JavaScript execution.
            return 0, f'<html><script>var source=\'<html data-ruojing-smoke="{token}">\';</script></html>'
        marker = "stale-token" if failure == "wrong_token" else token
        page_url = "http://other.invalid/" if failure == "wrong_url" else probe
        errors = "1" if failure == "error" else "0"
        error_attribute = "" if failure == "no_error_count" else f' data-ruojing-smoke-errors="{errors}"'
        dom = (f'<html data-ruojing-smoke="{marker}" data-ruojing-smoke-url="{html.escape(page_url)}"'
               f'{error_attribute}><body>game</body></html>')
        return (1 if failure == "process" else 0), dom

    monkeypatch.setattr("ruojing.engines.web.run_process", process)
    result = asyncio.run(engine.smoke("http://localhost/play/prj_x/index.html"))
    assert result.action == "run" and not result.ok
    assert result.log


def test_web_smoke_accepts_a_loaded_page_and_preserves_query_parameters(tmp_path, monkeypatch):
    engine = WebEngine(Settings(tmp_path / "settings.json"))
    monkeypatch.setattr(engine, "browser", lambda: "browser")

    async def process(args, **kwargs):
        probe = args[-1]
        query = parse_qs(urlsplit(probe).query)
        assert query["difficulty"] == ["hard"]
        assert len(query["__ruojing_smoke"]) == 1
        token = query["__ruojing_smoke"][0]
        assert token != "old"
        return 0, (f'<html data-ruojing-smoke="{token}" data-ruojing-smoke-url="{html.escape(probe)}"'
                   ' data-ruojing-smoke-errors="0"><body>game</body></html>')

    monkeypatch.setattr("ruojing.engines.web.run_process", process)
    result = asyncio.run(engine.smoke("http://localhost/play/prj_x/index.html?difficulty=hard&__ruojing_smoke=old"))
    assert result.ok and result.action == "run"


def test_services_do_not_upgrade_failed_page_execution_to_success(services, monkeypatch):
    svc = services(lambda m, t: None)
    pid = svc.storage.create_project("runtime", "web", "2d")["id"]
    svc.ensure_scaffold(pid)
    engine = svc.engines["web"]

    async def validate(_):
        return BuildResult(True, "validate", "syntax valid")

    async def smoke(_):
        return BuildResult(False, "run", "page did not execute")

    monkeypatch.setattr(engine, "validate", validate)
    monkeypatch.setattr(engine, "smoke", smoke)
    result = asyncio.run(svc.build(pid, "run"))
    assert not result["ok"] and result["action"] == "run"
    assert "page did not execute" in result["log"]
    assert "页面加载并运行无报错" not in result["log"]


def test_web_smoke_uses_separate_temporary_profiles(tmp_path, monkeypatch):
    from pathlib import Path

    engine = WebEngine(Settings(tmp_path / "settings.json"))
    monkeypatch.setattr(engine, "browser", lambda: "browser")
    profiles = []

    async def process(args, **kwargs):
        profile = Path(next(arg.split("=", 1)[1] for arg in args if arg.startswith("--user-data-dir=")))
        assert profile.is_dir() and "--no-sandbox" not in args
        profiles.append(profile)
        return 1, "controlled failure"

    monkeypatch.setattr("ruojing.engines.web.run_process", process)
    for _ in range(2):
        assert not asyncio.run(engine.smoke("http://localhost/index.html")).ok
    assert profiles[0] != profiles[1] and all(not path.exists() for path in profiles)


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_preview_hook_marks_loaded_execution_and_keeps_errors_without_console_transport():
    from ruojing.preview import CONSOLE_HOOK

    hook = CONSOLE_HOOK.replace("PARENT_ORIGIN", '"http://localhost"').removeprefix("<script>").removesuffix("</script>")
    harness = r"""
const vm = require('node:vm');
const input = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
const attributes = {}, listeners = {}, timers = [];
const page = {
  URLSearchParams,
  location: {search: '?__ruojing_smoke=probe', href: 'http://localhost/game?__ruojing_smoke=probe'},
  document: {documentElement: {setAttribute: (name, value) => {attributes[name] = value;}}},
  addEventListener: (name, callback) => {listeners[name] = callback;},
  setTimeout: callback => timers.push(callback),
  fetch: () => Promise.reject(new Error('logging endpoint unavailable')),
  console: {error: () => {}, warn: () => {}}
};
page.window = page;
page.parent = page;
vm.runInNewContext(input.hook, page);
if (attributes['data-ruojing-smoke']) throw Error('marked before load');
page.console.error('game error before load');
listeners.load();
if (attributes['data-ruojing-smoke']) throw Error('marked before callback executed');
timers.forEach(callback => callback());
listeners.unhandledrejection({reason: new Error('game error after load')});
listeners.error({target: {src: 'missing-image.png'}});
process.stdout.write(JSON.stringify(attributes));
"""
    result = subprocess.run([shutil.which("node"), "-e", harness], input=json.dumps({"hook": hook}),
                            text=True, capture_output=True, timeout=15)
    assert result.returncode == 0, result.stderr
    attributes = json.loads(result.stdout)
    assert attributes["data-ruojing-smoke"] == "probe"
    assert attributes["data-ruojing-smoke-url"] == "http://localhost/game?__ruojing_smoke=probe"
    assert attributes["data-ruojing-smoke-errors"] == "3"
