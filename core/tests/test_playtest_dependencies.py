import asyncio
import json
import shutil
import subprocess

import pytest

from ruojing.config import Settings
from ruojing.engines.dsl import DSL_DIR, DslEngine
from ruojing.engines.web import WebEngine
from ruojing.history import manifest_revision
from ruojing.playtest_assets import replay_scenario, source_manifest
from ruojing.playtest_dependencies import DependencyTrace, dependency_impact
from ruojing.playtesting import CDP


def test_dsl_device_mutations_against_real_browser(tmp_path):
    engine = DslEngine(Settings(tmp_path / "settings.json"))
    browser, compiler = engine.browser(), engine.compiler_cmd()
    if not browser or not compiler:
        pytest.skip("requires Chromium and the DSL compiler")
    game = tmp_path / "game"
    (game / "native/web").mkdir(parents=True)
    (game / "assets").mkdir()
    # The shipped compiler copies the native hook and these local resources to export/web.
    shutil.copyfile(DSL_DIR / "examples/native-extension/main.rj", game / "main.rj")
    (game / "native/web/reportScore.js").write_text("""
export function reportScore(value) {}
const device = innerWidth < 600 ? 'mobile' : 'desktop';
const script = await import('../../assets/' + device + '.js?v=1');
const image = new Image();
image.src = 'assets/' + device + '.svg';
await image.decode();
const badge = document.createElement('span');
badge.textContent = script.badge + image.naturalWidth;
document.body.append(image, badge);
""", encoding="utf-8")
    devices = ("desktop", "mobile")
    for device in devices:
        (game / f"assets/{device}.js").write_text("export const badge = 'route-';")
        (game / f"assets/{device}.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="16" height="12">'
                                                  '<rect width="100%" height="100%" fill="green"/></svg>')
        (tmp_path / f"{device}.json").write_text(json.dumps(dict(name="device route", device=device, seed=17,
            steps=[dict(action="inspect", label="gate", expect=dict(area="start", source="text",
                        operator="contains", value="route-16"))])))
    (game / "tuning.json").write_text('{"speed":1}')

    def build():
        subprocess.run([*compiler, "build", game, "--target", "web"],
                       capture_output=True, check=True, timeout=45)

    def replay(device, folder, *, trace=False):
        return asyncio.run(replay_scenario(browser, game, tmp_path / f"{device}.json", tmp_path / folder,
                                           trace_dependencies=trace))

    build()
    baseline = {device: replay(device, device, trace=True) for device in devices}
    for device, report in baseline.items():
        assert report["ok"], report["errors"]
        deps = report["dependencies"]
        assert deps["complete"], deps["issues"]
        assert f"export/web/assets/{device}.js" in deps["executed_scripts"]
        assert f"export/web/assets/{device}.svg" in deps["loaded"]
        assert report["entry"] == "export/web/index.html"

    def decisions():
        current = source_manifest(game, check_build=True)
        return [dependency_impact(baseline[d], current)["decision"] for d in devices]

    assert decisions() == ["unchanged", "unchanged"]
    for device in devices:
        other = next(d for d in devices if d != device)
        for extension in ("js", "svg"):
            asset = game / f"assets/{device}.{extension}"
            original = asset.read_text()
            asset.write_text(original.replace("route-", "bad-").replace('width="16"', 'width="8"'))
            # Editing only the authoring input leaves a stale DSL build.
            assert decisions() == ["rerun", "rerun"]
            build()
            assert decisions() == ["rerun" if d == device else "unaffected" for d in devices]
            assert not replay(device, f"{device}-{extension}-broken")["ok"]
            assert replay(other, f"{device}-{extension}-control")["ok"]
            asset.write_text(original)
            build()

    for name in ("main.rj", "export/web/index.html", "export/web/style.css", "tuning.json"):
        target = game / name
        saved = target.read_bytes()
        target.write_bytes(saved + b"\n")
        assert decisions() == ["rerun", "rerun"], name
        target.write_bytes(saved)
    (game / "assets/new.svg").write_text("<svg/>")
    assert decisions() == ["rerun", "rerun"]


def test_profiler_failure_preserves_real_play_and_requires_rerun(tmp_path, monkeypatch):
    browser = WebEngine(Settings(tmp_path / "settings.json")).browser()
    if not browser:
        pytest.skip("requires Chromium")
    game = tmp_path / "game"
    game.mkdir()
    (game / "index.html").write_text("<h1>ready</h1>")
    scenario = tmp_path / "scene.json"
    scenario.write_text(json.dumps(dict(name="ready", seed=1, steps=[dict(action="inspect", label="read")])))
    send = CDP.send

    async def unsupported(self, method, *args, **kwargs):
        if method == "Profiler.startPreciseCoverage":
            raise ValueError("unsupported")
        return await send(self, method, *args, **kwargs)

    monkeypatch.setattr(CDP, "send", unsupported)
    report = asyncio.run(replay_scenario(browser, game, scenario, tmp_path / "out", trace_dependencies=True))
    assert report["ok"] and not report["dependencies"]["complete"]
    assert dependency_impact(report, source_manifest(game))["decision"] == "rerun"
    assert dependency_impact({}, {})["decision"] == "rerun"


def test_response_must_match_bytes_and_listed_path():
    trace = DependencyTrace({"index.html": {"hash": "original"}})
    origin = "http://127.0.0.1:8000"
    trace.network(origin, "Network.requestWillBeSent", {"request": {"url": origin + "/index.html"}})
    trace.network(origin, "Network.responseReceived", {"response": {"url": origin + "/index.html", "status": 200}})
    trace.served("index.html", b"changed")
    trace.executed.add("index.html")
    assert not trace.report("index.html")["complete"]


def test_global_and_requested_but_unexecuted_files_still_invalidate(tmp_path):
    for name in ("index.html", "other.css", "tuning.json", "shared.js", "preload.js", "unused.js"):
        (tmp_path / name).write_text("original")
    files = source_manifest(tmp_path)
    trace = DependencyTrace(files)
    for name in ("index.html", "preload.js"):
        trace.served(name, b"original")
        trace.requested.add(name)
        trace.loaded.add(name)
    trace.executed.add("index.html")
    report = dict(kind="standalone_playtest", evidence_scope="standalone", ok=True, scenario={"seed": 1},
                  entry="index.html", revision=manifest_revision(files), dependencies=trace.report("index.html"))
    for name in files:
        path = tmp_path / name
        path.write_text("changed")
        result = dependency_impact(report, source_manifest(tmp_path))
        assert result["decision"] == ("unaffected" if name == "unused.js" else "rerun"), name
        path.write_text("original")
    (tmp_path / "unused.js").unlink()
    assert dependency_impact(report, source_manifest(tmp_path))["decision"] == "rerun"


def test_impact_cli_does_not_publish_a_result_during_an_edit(tmp_path, monkeypatch, capsys):
    from ruojing import playtest_cli

    report = tmp_path / "legacy.json"
    report.write_text("{}")
    snapshots = iter(({"index.html": {"hash": "first"}}, {"index.html": {"hash": "second"}}))
    monkeypatch.setattr(playtest_cli, "source_manifest", lambda *args, **kwargs: next(snapshots))
    assert playtest_cli.main(["impact", "--game", str(tmp_path), "--report", str(report)]) == 2
    captured = capsys.readouterr()
    assert not captured.out and "工程文件发生变化" in captured.err
