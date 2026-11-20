"""DSL 引擎适配器：不依赖真实 Node——compiler_cmd 缺失时验证降级路径，
其余用假命令桩验证 JSON 解析、export 拒绝非 web 目标、export/ 写保护。"""
import asyncio
import json
import zipfile
from pathlib import Path

import pytest

from ruojing.engines.dsl import DslEngine, STARTER_RJ
from ruojing.storage import PathError, Storage


@pytest.fixture
def engine():
    return DslEngine({})


@pytest.mark.parametrize("dimension", ["2d", "3d"])
def test_scaffold_writes_rj(tmp_path: Path, engine: DslEngine, dimension):
    name = '测试 "游戏" {金币}'
    engine.scaffold(tmp_path, {"name": name, "dimension": dimension})
    text = (tmp_path / "main.rj").read_text(encoding="utf-8")
    assert text.startswith(f"game {json.dumps(name, ensure_ascii=False)} {dimension}\n")
    if dimension == "3d":
        assert "camera follow" in text and "spawn Ground" in text
    assert (tmp_path / "assets").is_dir()


def test_starter_rj_format_no_stray_braces():
    text = STARTER_RJ.format(name="x")
    assert "{score}" in text and "{{" not in text


def test_validate_missing_sources(tmp_path: Path, engine: DslEngine):
    result = asyncio.run(engine.validate(tmp_path))
    assert not result.ok and ".rj" in result.log


def test_validate_no_compiler(tmp_path: Path, engine: DslEngine, monkeypatch):
    (tmp_path / "main.rj").write_text("game x 2d", encoding="utf-8")
    monkeypatch.setattr(engine, "compiler_cmd", lambda: None)
    result = asyncio.run(engine.validate(tmp_path))
    assert not result.ok and result.error_code == "DSL_COMPILER_MISSING"


def test_validate_reports_diagnostics(tmp_path: Path, engine: DslEngine, monkeypatch):
    (tmp_path / "main.rj").write_text("game x 2d\nentity Bad {", encoding="utf-8")
    payload = {"ok": False, "diagnostics": [
        {"code": "RJD1101", "severity": "error", "message": "缺少 }", "file": "main.rj", "line": 2, "col": 12, "hint": "补全块"}]}

    async def fake_rjc(game_dir, args):
        return 1, payload, json.dumps(payload)
    monkeypatch.setattr(engine, "_rjc", fake_rjc)
    result = asyncio.run(engine.validate(tmp_path))
    assert not result.ok
    assert "RJD1101" in result.log and "缺少 }" in result.log and "提示" in result.log


def test_run_reports_success(tmp_path: Path, engine: DslEngine, monkeypatch):
    async def fake_rjc(game_dir, args):
        return 0, {"ok": True, "outputs": ["index.html", "src/main.js", "src/rj.js"]}, "{}"
    monkeypatch.setattr(engine, "_rjc", fake_rjc)
    monkeypatch.setattr("ruojing.engines.dsl.vendor_three", lambda out: True)
    result = asyncio.run(engine.run(tmp_path))
    assert result.ok and "3 个生成文件" in result.log and "冒烟" in result.log


def test_export_rejects_unknown_target(tmp_path: Path, engine: DslEngine):
    result = asyncio.run(engine.export(tmp_path, target="unity"))
    assert not result.ok and result.error_code == "UNSUPPORTED_OPERATION"
    assert "web、godot" in result.log


def _godot_stub(engine: DslEngine, monkeypatch, *, compare=None, trace=None, executable="godot"):
    """假编译器：build 写出 Godot 工程文件，trace/compare 返回给定结果；记录调用顺序。"""
    calls = []

    async def fake_rjc(game_dir, args):
        calls.append(args[0])
        if args[0] == "build":
            out = Path(args[args.index("--out") + 1])
            (out / "scripts").mkdir(parents=True, exist_ok=True)
            (out / "project.godot").write_text("config_version=5", encoding="utf-8")
            (out / "scripts" / "main.gd").write_text("extends Node", encoding="utf-8")
            return 0, {"ok": True, "target": args[args.index("--target") + 1], "outputs": ["project.godot", "scripts/main.gd"]}, "{}"
        if args[0] == "trace":
            payload = trace or {"ok": True, "frames": 500}
            if payload.get("ok"):
                Path(args[args.index("--out") + 1]).write_text("{}", encoding="utf-8")
                Path(args[args.index("--script-out") + 1]).write_text("{}", encoding="utf-8")
            return (0 if payload.get("ok") else 1), payload, json.dumps(payload)
        payload = compare or {"ok": True, "frames": 500, "maxDelta": 0}
        return (0 if payload.get("ok") else 1), payload, json.dumps(payload)

    async def fake_run(game_dir, seconds=8, action="run"):
        calls.append("godot-run")
        from ruojing.engines.base import BuildResult
        return BuildResult(True, action, "导入与运行均未报告错误。")

    async def fake_process(args, cwd=None, timeout=600, env=None, input=None):
        calls.append("godot-trace")
        assert args[-3] == "--" and args[-2].startswith("--rj-trace=")
        Path(args[-1].removeprefix("--rj-out=")).write_text("{}", encoding="utf-8")
        return 0, "Godot Engine v4"

    monkeypatch.setattr(engine, "_rjc", fake_rjc)
    monkeypatch.setattr(engine._godot, "executable", lambda: executable)
    monkeypatch.setattr(engine._godot, "run", fake_run)
    monkeypatch.setattr("ruojing.engines.dsl.run_process", fake_process)
    return calls


def test_export_godot_runs_the_engine_and_matches_traces(tmp_path: Path, engine: DslEngine, monkeypatch):
    calls = _godot_stub(engine, monkeypatch)
    result = asyncio.run(engine.export(tmp_path, target="godot"))
    assert result.ok and result.target == "godot" and result.artifacts == ["build/godot.zip"]
    assert result.details == {"verification": "trace_matched"}
    assert result.usage["frames"] == 500
    assert calls == ["build", "godot-run", "trace", "godot-trace", "compare"]
    assert "逻辑轨迹一致" in result.log and "500 帧" in result.log
    with zipfile.ZipFile(tmp_path / "build" / "godot.zip") as zf:
        assert sorted(zf.namelist()) == ["project.godot", "scripts/main.gd"]


def test_export_godot_without_the_engine_is_marked_unverified(tmp_path: Path, engine: DslEngine, monkeypatch):
    calls = _godot_stub(engine, monkeypatch, executable=None)
    result = asyncio.run(engine.export(tmp_path, target="godot"))
    assert result.ok and result.artifacts == ["build/godot.zip"]
    assert result.details == {"verification": "generated_unverified"}
    assert "已生成，未验证" in result.log
    assert calls == ["build"]


def test_export_godot_fails_and_packages_nothing_when_traces_differ(tmp_path: Path, engine: DslEngine, monkeypatch):
    mismatch = {"frame": 31, "path": ".S.score", "a": 2, "b": 1}
    _godot_stub(engine, monkeypatch, compare={"ok": False, "frames": 500, "maxDelta": 0, "mismatch": mismatch})
    result = asyncio.run(engine.export(tmp_path, target="godot"))
    assert not result.ok and result.error_code == "DSL_TRACE_MISMATCH" and result.target == "godot"
    assert result.details["mismatch"] == mismatch and result.artifacts == []
    assert "第 31 帧" in result.log and ".S.score" in result.log
    assert not (tmp_path / "build" / "godot.zip").exists()


@pytest.mark.parametrize("skipped,label", [("extern", "extern fn"), ("model_playback", "modelPlaying")])
def test_export_godot_with_host_observations_reports_runtime_only(tmp_path: Path, engine: DslEngine, monkeypatch, skipped, label):
    calls = _godot_stub(engine, monkeypatch, trace={"ok": False, "skipped": skipped})
    result = asyncio.run(engine.export(tmp_path, target="godot"))
    assert result.ok and result.details == {"verification": "runtime_observed"}
    assert label in result.log and "未比对逻辑轨迹" in result.log
    assert calls == ["build", "godot-run", "trace"]
    assert (tmp_path / "build" / "godot.zip").is_file()


@pytest.mark.parametrize("structured", [False, True])
def test_export_godot_reports_a_refused_overwrite(tmp_path: Path, engine: DslEngine, monkeypatch, structured):
    async def fake_rjc(game_dir, args):
        payload = {"ok": False, "error": "RJD4002: generated file changed: scripts/main.gd"}
        if structured:
            payload["diagnostics"] = [{"code": "RJD4002", "severity": "error", "file": "scripts/main.gd",
                                       "message": "generated file changed", "hint": "restore or use a fresh directory"}]
        return 1, payload, json.dumps(payload)
    monkeypatch.setattr(engine, "_rjc", fake_rjc)
    result = asyncio.run(engine.export(tmp_path, target="godot"))
    assert not result.ok and result.error_code == "DSL_COMPILE_FAILED" and result.target == "godot"
    assert "RJD4002" in result.log and "scripts/main.gd" in result.log
    assert [d["code"] for d in result.diagnostics] == (["RJD4002"] if structured else [])


def test_only_the_played_web_output_is_part_of_play_evidence(tmp_path: Path):
    storage = Storage(tmp_path)
    pid = storage.create_project("d", "dsl", "2d")["id"]
    storage.write_game_file(pid, "main.rj", "game d 2d")
    game = storage.game_dir(pid)
    source, evidence = storage.source_revision(pid), storage.game_revision(pid)
    (game / "export" / "godot" / "scripts").mkdir(parents=True)
    (game / "export" / "godot" / "scripts" / "main.gd").write_text("extends Node", encoding="utf-8")
    # 导出另一个引擎的工程不改变源码修订，也不使 Web 试玩证据失效
    assert storage.source_revision(pid) == source and storage.game_revision(pid) == evidence
    (game / "export" / "web").mkdir(parents=True)
    (game / "export" / "web" / "index.html").write_text("<html/>", encoding="utf-8")
    assert storage.source_revision(pid) == source and storage.game_revision(pid) != evidence
    with pytest.raises(PathError):
        storage.write_game_file(pid, "export/godot/scripts/main.gd", "hack")


def test_export_web_zips_output(tmp_path: Path, engine: DslEngine, monkeypatch):
    async def fake_rjc(game_dir, args):
        out = Path(args[-1])
        (out / "src").mkdir(parents=True)
        (out / "index.html").write_text("<html/>", encoding="utf-8")
        (out / "src" / "main.js").write_text("//", encoding="utf-8")
        (out / "notes.txt").write_text("not generated by the build", encoding="utf-8")
        (out / "src/main.js.map").write_text("private source map", encoding="utf-8")
        return 0, {"ok": True, "dimension": "2d", "outputs": ["index.html", "src/main.js", "src/main.js.map"]}, "{}"
    monkeypatch.setattr(engine, "_rjc", fake_rjc)
    monkeypatch.setattr("ruojing.engines.dsl.vendor_three", lambda out: True)
    result = asyncio.run(engine.export(tmp_path))
    assert result.ok and result.artifacts == ["build/web.zip"]
    with zipfile.ZipFile(tmp_path / "build" / "web.zip") as zf:
        assert sorted(zf.namelist()) == ["index.html", "src/main.js"]


def test_export_dir_write_rejected(tmp_path: Path):
    storage = Storage(tmp_path)
    pid = storage.create_project("d", "dsl", "2d")["id"]
    storage.write_game_file(pid, "main.rj", "game d 2d")
    with pytest.raises(PathError):
        storage.write_game_file(pid, "export/web/index.html", "hack")
    # 非 dsl 工程不受影响
    pid2 = storage.create_project("w", "web", "2d")["id"]
    storage.write_game_file(pid2, "export/x.js", "ok")


def test_real_godot_export_matches_the_web_logic_trace(tmp_path: Path):
    """真实链路：打包后的编译器 + 本机 Godot 4。缺任何一个就跳过，不把未执行当作通过。"""
    from ruojing.engines.dsl import DSL_DIR
    from ruojing.engines.godot import GodotEngine
    engine = DslEngine({})
    if not GodotEngine({}).executable() or not engine.node() or not (DSL_DIR / "dist" / "rjc.mjs").is_file():
        pytest.skip("需要 Godot 4、Node 和已构建的 dsl/dist/rjc.mjs")
    for name in ("trace-2d", "trace-3d", "trace-anim", "trace-tree"):
        game = tmp_path / name
        game.mkdir()
        (game / "main.rj").write_text((DSL_DIR / "test-data" / f"{name}.rj").read_text(encoding="utf-8"), encoding="utf-8")
        result = asyncio.run(engine.export(game, target="godot"))
        assert result.ok, result.log
        assert result.details == {"verification": "trace_matched"} and result.usage["frames"] == 500
        with zipfile.ZipFile(game / "build" / "godot.zip") as zf:
            assert {"project.godot", "scenes/main.tscn", "scripts/main.gd", "scripts/rj.gd"} <= set(zf.namelist())


@pytest.mark.parametrize("target", ["cocos", "unreal"])
@pytest.mark.parametrize("installed,build_ok", [(False, True), (True, True), (True, False)])
def test_native_exports_report_actual_verification_and_pack_assets(tmp_path, engine, monkeypatch, target, installed, build_ok):
    from ruojing.engines.base import BuildResult

    out = tmp_path / "export" / target
    sources = ({"assets/scripts/main.ts": "// compiled", "assets/resources/hero.glb": "model", "package.json": "{}"}
               if target == "cocos" else
               {"Source/Demo/RjGame.cpp": "// compiled", "Demo.uproject": "{}", "Config/DefaultEngine.ini": "",
                "Content/Imported/hero.glb": "model"})
    sources["README.md"] = "Exported project handoff instructions"
    if target == "unreal":
        sources["Tools/asset-manifest.json"] = json.dumps({"schema": 1, "target": "unreal", "assets": []})
    warning = {"code": "RJD4004", "severity": "warning", "message": "visual fallback", "hint": "check the material"}
    for name, content in {**sources, "Intermediate/cache.bin": "cache", "build/stale.bin": "stale"}.items():
        path = out / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    calls = []

    async def fake_compile(game_dir, action, actual_target):
        assert game_dir == tmp_path and actual_target == target
        return BuildResult(True, action, "compiled", diagnostics=[warning]), out

    async def fake_cocos_build(game_dir, platform, action):
        calls.append("cocos-build")
        assert game_dir == out and platform == "web-desktop"
        return BuildResult(build_ok, action, "build output")

    async def fake_process(args, **kwargs):
        calls.append("ue-build")
        assert args[1:4] == ["DemoEditor", "Win64", "Development"]
        return (0 if build_ok else 1), "build output"

    monkeypatch.setattr(engine, "_compile", fake_compile)
    monkeypatch.setattr(engine._cocos, "executable", lambda: "Creator.exe" if installed else None)
    monkeypatch.setattr(engine._cocos, "_build", fake_cocos_build)
    monkeypatch.setattr(engine._unreal, "_batch_file", lambda _: Path("Build.bat") if installed else None)
    monkeypatch.setattr("ruojing.engines.dsl.run_process", fake_process)
    result = asyncio.run(engine.export(tmp_path, target=target))
    assert result.diagnostics == [warning]
    archive = tmp_path / "build" / f"{target}.zip"
    assert len(calls) == int(installed)
    if installed and not build_ok:
        assert not result.ok and not archive.exists()
        assert result.error_code == {"cocos": "DSL_COCOS_BUILD_FAILED", "unreal": "DSL_UE_BUILD_FAILED"}[target]
    else:
        assert result.ok and result.target == target
        assert result.details["verification"] == ("build_passed" if installed else "generated_unverified")
        if not installed:
            assert "已生成，未验证" in result.log
        with zipfile.ZipFile(archive) as zf:
            assert set(zf.namelist()) == set(sources)


def test_dreamshader_zip_contains_only_current_compiler_outputs(tmp_path, engine, monkeypatch):
    if not engine.compiler_cmd():
        pytest.skip("requires the DSL compiler")
    monkeypatch.setattr(engine._unreal, "executable", lambda: None)
    (tmp_path / "main.rj").write_text("game Paint 3d\nmaterial Clay { color #abc }", encoding="utf-8")
    out = tmp_path / "export/unreal"
    plugin = out / "Plugins/DreamShader/DreamShader.uplugin"
    plugin.parent.mkdir(parents=True)
    plugin.write_text('{"EnabledByDefault":true}', encoding="utf-8")
    extra = out / "DShader/RuoJing/DreamShader/M_HandWritten.dss"
    extra.parent.mkdir(parents=True)
    extra.write_text("untouched", encoding="utf-8")
    result = asyncio.run(engine.export(tmp_path, "unreal"))
    assert result.ok and result.details["verification"] == "generated_unverified", result.log
    shaders = result.details["dreamshader"]
    assert shaders["verification"] == "generated_unverified" and len(shaders["sources"]) == 1
    with zipfile.ZipFile(tmp_path / "build/unreal.zip") as archive:
        assert [name for name in archive.namelist() if name.endswith(".dss")] == shaders["sources"]
        assert not any(name.startswith("Plugins/") for name in archive.namelist())
    descriptor = out / "Paint.uproject"
    project = json.loads(descriptor.read_text("utf-8"))
    entry = next(plugin for plugin in project["Plugins"] if plugin["Name"] == "DreamShader")
    assert entry == {"Name": "DreamShader", "Enabled": True, "Optional": True}
    entry["Enabled"] = False
    descriptor.write_text(json.dumps(project), encoding="utf-8")
    disabled = asyncio.run(engine.export(tmp_path, "unreal"))
    assert disabled.ok and "dreamshader" not in disabled.details
    with zipfile.ZipFile(tmp_path / "build/unreal.zip") as archive:
        assert not any(name.endswith(".dss") for name in archive.namelist())
    assert not (out / shaders["sources"][0]).exists() and extra.read_text("utf-8") == "untouched"
