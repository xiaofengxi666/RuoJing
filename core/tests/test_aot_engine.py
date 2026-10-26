import asyncio
import html
import json
import os
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from pydantic import BaseModel

from ruojing.config import Settings
from ruojing.engines.aot import AOTEngine, WASM_TARGET, WINDOWS_TARGET, _snapshot
from ruojing.engines.base import BuildResult
from ruojing.runtime.tools import ToolContext, ToolFailure, ToolRegistry
from ruojing.storage import PathError


def engine(tmp_path: Path) -> AOTEngine:
    return AOTEngine(Settings(tmp_path / "settings.json"))


def scaffold(tmp_path: Path) -> AOTEngine:
    instance = engine(tmp_path)
    instance.scaffold(tmp_path, {"name": "AOT Demo", "dimension": "2d"})
    return instance


def test_aot_scaffold_has_one_core_and_two_thin_hosts(tmp_path):
    instance = scaffold(tmp_path)
    for relative in ("src/lib.rs", "src/main.rs", "web/main.js", "web/index.html", "web/smoke.mjs"):
        assert (tmp_path / relative).is_file()
    assert instance.dimensions == ("2d",)
    assert instance.preview_path(tmp_path) is None
    public = instance.public()
    assert set(public["targets"]) == {"web", "windows"}
    for status in public["targets"].values():
        assert set(status) == {"supported", "configured", "connection", "available", "detail", "actions"}
        assert set(status["actions"]) == {"validate", "run", "export"}
        assert status["connection"] == "not_required"
    assert "rj_demo" in (tmp_path / "src/lib.rs").read_text("utf-8")
    assert "WebAssembly.instantiate" in (tmp_path / "web/main.js").read_text("utf-8")


def test_aot_rejects_unrequested_target_instead_of_falling_back(tmp_path):
    instance = scaffold(tmp_path)
    result = asyncio.run(instance.export(tmp_path, "android"))
    assert not result.ok and result.action == "export"
    assert result.target == "android" and result.error_code == "AOT_UNSUPPORTED_TARGET"
    assert "不会静默" in result.log


def test_aot_compile_failure_keeps_structured_result(tmp_path, monkeypatch):
    instance = scaffold(tmp_path)
    monkeypatch.setattr(instance, "_require_target", lambda *_: "")

    async def failed_process(*_, **__):
        return 1, "controlled compiler failure"

    monkeypatch.setattr("ruojing.engines.aot.run_process", failed_process)
    result = asyncio.run(instance.export(tmp_path, "web"))
    assert not result.ok and result.error_code == "AOT_BUILD_FAILED"
    assert result.target == "web" and not result.artifacts
    assert result.usage["processes"] == 1 and result.usage["elapsed_ms"] >= 0
    assert "controlled compiler failure" in result.log


def test_aot_missing_source_is_not_reported_as_toolchain_failure(tmp_path, monkeypatch):
    instance = scaffold(tmp_path)
    (tmp_path / "src/lib.rs").unlink()
    monkeypatch.setattr(instance, "_require_target", lambda *_: "")
    result = asyncio.run(instance.export(tmp_path, "windows"))
    assert not result.ok and result.error_code == "AOT_INVALID_PROJECT"
    assert "src/lib.rs" in result.log


def test_aot_snapshot_requires_actual_platform_and_integer_state():
    value = _snapshot('noise\nRUOJING_AOT {"platform":"web","hash":1,"score":2,"ticks":240,"player_x":3,"player_y":4}', "web")
    assert value["hash"] == 1
    with pytest.raises(ValueError):
        _snapshot('RUOJING_AOT {"platform":"windows"}', "web")


@pytest.mark.parametrize("payload", ["[]", "null", "1", "true", '{"platform":"web","hash":true}'])
def test_aot_rejects_malformed_runtime_evidence(payload):
    with pytest.raises(ValueError):
        _snapshot("RUOJING_AOT " + payload, "web")


def test_aot_capabilities_distinguish_build_from_browser_readiness(tmp_path, monkeypatch):
    instance = engine(tmp_path)
    monkeypatch.setattr(instance, "cargo", lambda: "cargo")
    monkeypatch.setattr(instance, "node", lambda: "node")
    monkeypatch.setattr(instance, "browser", lambda: None)
    monkeypatch.setattr(instance, "_installed_targets", lambda: {WASM_TARGET, WINDOWS_TARGET})
    web = instance.public()["targets"]["web"]
    assert web["configured"] and not web["available"]
    assert web["actions"] == {"validate": True, "run": False, "export": True}
    monkeypatch.setattr(instance, "_installed_targets", lambda: {WINDOWS_TARGET})
    web = instance.public()["targets"]["web"]
    assert not web["configured"] and not any(web["actions"].values())
    result = asyncio.run(instance.export(tmp_path, "web"))
    assert not result.ok and result.error_code == "AOT_TOOLCHAIN_UNAVAILABLE"


@pytest.mark.parametrize("marker,passed", [("", False), (' data-aot-ready="false"', False),
                                          (' data-aot-ready="true"', True)])
def test_aot_browser_requires_initialized_core(tmp_path, monkeypatch, marker, passed):
    instance = engine(tmp_path)
    monkeypatch.setattr("ruojing.engines.web.WebEngine.browser", lambda _: "browser")

    async def document(_browser, url, _seconds):
        token = parse_qs(urlsplit(url).query)["__ruojing_smoke"][0]
        return (f'<html data-ruojing-smoke="{token}" data-ruojing-smoke-url="{html.escape(url)}"'
                f' data-ruojing-smoke-errors="0"{marker}></html>', "")

    monkeypatch.setattr("ruojing.playtesting.probe_document", document)
    result = asyncio.run(instance.smoke("http://127.0.0.1/index.html"))
    assert result.ok == passed
    assert result.error_code == (None if passed else "AOT_BROWSER_SMOKE_FAILED")


@pytest.mark.parametrize("failure,code", [("process", "AOT_RUNTIME_FAILED"),
    ("evidence", "AOT_RUNTIME_EVIDENCE_MISSING"), ("mismatch", "AOT_RUNTIME_MISMATCH")])
def test_aot_runtime_failure_keeps_both_builds(tmp_path, monkeypatch, failure, code):
    instance = scaffold(tmp_path)
    monkeypatch.setattr(instance, "_require_target", lambda *_: "")

    async def export(_root, target):
        return BuildResult(True, "export", artifacts=[f"build/{target}/artifact"], usage={"processes": 1})

    async def process(args, **_kwargs):
        native = args[-1] == "--smoke"
        if not native and failure == "process":
            return 1, "WASM execution failed"
        if not native and failure == "evidence":
            return 0, "RUOJING_AOT []"
        value = dict(platform="windows" if native else "web", hash=1, score=1, ticks=240, player_x=80, player_y=16)
        if not native and failure == "mismatch":
            value["hash"] = 2
        return 0, "RUOJING_AOT " + json.dumps(value)

    monkeypatch.setattr(instance, "export", export)
    monkeypatch.setattr("ruojing.engines.aot.run_process", process)
    result = asyncio.run(instance.run(tmp_path))
    assert not result.ok and result.error_code == code
    assert result.artifacts == ["build/web/artifact", "build/windows/artifact"]
    assert result.usage["processes"] == 4


@pytest.mark.parametrize("failure", ["process", "legacy", "screenshot", "checks", "state"])
def test_aot_window_failure_cannot_reuse_core_or_stale_screenshot_evidence(tmp_path, monkeypatch, failure):
    instance = scaffold(tmp_path)
    monkeypatch.setattr(instance, "_require_target", lambda *_: "")
    screenshot = tmp_path / "build/windows/window-smoke.bmp"
    screenshot.parent.mkdir(parents=True)
    screenshot.write_bytes(b"stale" * 20)

    async def export(_root, target):
        return BuildResult(True, "export", artifacts=[f"build/{target}/artifact"], usage={"processes": 1})

    async def process(args, **_kwargs):
        window = "--window-smoke" in args
        native = "--smoke" in args or window
        value = dict(platform="windows" if native else "web", hash=1, score=1, ticks=240, player_x=80, player_y=104)
        if not window:
            return 0, "RUOJING_AOT " + json.dumps(value)
        assert not screenshot.exists(), "stale evidence must be removed before probing"
        if failure != "screenshot":
            screenshot.write_bytes(b"BM" + bytes(60))
        value.update(paints=1, checks=["movement", "collection", "pause", "restart", "collision", "focus_release", "render"])
        if failure == "checks":
            value["checks"].remove("restart")
        if failure == "state":
            value["hash"] = 2
        if failure == "legacy":
            value.pop("paints")
        return (1 if failure == "process" else 0), "RUOJING_AOT_WINDOW " + json.dumps(value)

    monkeypatch.setattr(instance, "export", export)
    monkeypatch.setattr("ruojing.engines.aot.run_process", process)
    result = asyncio.run(instance.run(tmp_path))
    assert not result.ok and result.error_code == "AOT_NATIVE_WINDOW_FAILED"
    assert result.target == "windows" and result.usage["processes"] == 5
    assert result.artifacts == ["build/web/artifact", "build/windows/artifact"]


def test_aot_open_existing_requires_bridge_sources(services):
    svc = services(lambda *_: None)
    with pytest.raises(PathError, match="工程入口"):
        svc.storage.create_project("invalid", "aot", "2d", source_directory=str(Path(__file__).parent))


def test_aot_failed_browser_keeps_delivery_metadata_and_failed_qa_check(services, monkeypatch):
    from ruojing.runtime.rollout import RecoveryRequired
    from ruojing.tools.builtin import engine_run, RunArgs

    svc = services(lambda *_: None)
    pid = svc.storage.create_project("browser failure", "aot", "2d")["id"]
    svc.ensure_scaffold(pid)

    async def run(_root):
        preview = _root / "build/web/index.html"
        preview.parent.mkdir(parents=True, exist_ok=True)
        preview.write_text("<!doctype html><html></html>", encoding="utf-8")
        return BuildResult(True, "run", "native and WASM passed", target="all",
                           artifacts=["build/web/index.html", "build/windows/game.exe"], usage={"processes": 4})

    async def smoke(_url):
        return BuildResult(False, "run", "browser failed", error_code="AOT_BROWSER_SMOKE_FAILED")

    monkeypatch.setattr(svc.engines["aot"], "run", run)
    monkeypatch.setattr(svc.engines["aot"], "smoke", smoke)
    ctx = ToolContext(svc, pid)
    with pytest.raises(RecoveryRequired) as approval:
        asyncio.run(engine_run(ctx, RunArgs()))
    ctx.approval_target = approval.value.approval_target
    with pytest.raises(ToolFailure) as caught:
        asyncio.run(engine_run(ctx, RunArgs()))
    assert caught.value.error_code == "AOT_BROWSER_SMOKE_FAILED"
    assert caught.value.artifacts == ["build/web/index.html", "build/windows/game.exe"]
    assert caught.value.usage["processes"] == 4
    check = ctx.state["engine_checks"]["run"]
    assert not check["ok"] and check["target"] == "all"
    assert check["revision"] == svc.storage.game_revision(pid)


def test_tool_failure_preserves_delivery_metadata(services):
    svc = services(lambda *_: None)
    pid = svc.storage.create_project("metadata", "aot", "2d")["id"]
    registry = ToolRegistry()

    class Args(BaseModel):
        pass

    @registry.register("controlled_failure", "test", Args)
    async def controlled_failure(_ctx, _args):
        raise ToolFailure("failed", error_code="AOT_BUILD_FAILED", artifacts=["build/web/index.html"],
                          usage={"elapsed_ms": 12}, uncertain=True)

    ok, output = asyncio.run(registry.call(ToolContext(svc, pid), "controlled_failure", {}, ["controlled_failure"]))
    assert not ok
    assert output.error_code == "AOT_BUILD_FAILED"
    assert output.artifacts == ["build/web/index.html"]
    assert output.usage == {"elapsed_ms": 12} and output.uncertain


@pytest.mark.skipif(os.environ.get("RUOJING_AOT_INTEGRATION") != "1",
                    reason="set RUOJING_AOT_INTEGRATION=1 to run real Rust/WASM/browser integration")
def test_real_aot_web_windows_and_browser_run(services):
    svc = services(lambda *_: None)
    project = svc.storage.create_project("AOT 双平台验证", "aot", "2d")
    svc.ensure_scaffold(project["id"])
    validated = asyncio.run(svc.build(project["id"], "validate"))
    assert validated["ok"], validated["log"]
    result = asyncio.run(svc.build(project["id"], "run", base_url="http://127.0.0.1"))
    assert result["ok"], result["log"]
    assert result["action"] == "run" and result["target"] == "all"
    assert "确定性状态一致" in result["log"] and "页面加载并运行无报错" in result["log"]
    assert result["url"] and result["url"].endswith("build/web/index.html")
    assert result["usage"]["processes"] >= 4 and result["usage"]["elapsed_ms"] > 0
    assert {"build/web/index.html", "build/web/game.wasm", "build/windows/game.exe"} <= set(result["artifacts"])
    game_dir = svc.storage.game_dir(project["id"])
    assert (game_dir / "build/web/game.wasm").stat().st_size > 0
    assert (game_dir / "build/windows/game.exe").stat().st_size > 0
    assert "Windows 原生窗口绘制" in result["log"]
    assert (game_dir / "build/windows/window-smoke.bmp").read_bytes().startswith(b"BM")
    for target, artifact in (("web", "build/web/index.html"), ("windows", "build/windows/game.exe")):
        exported = asyncio.run(svc.build(project["id"], "export", target))
        assert exported["ok"], exported["log"]
        assert exported["target"] == target and artifact in exported["artifacts"]


@pytest.mark.skipif(os.environ.get("RUOJING_AOT_INTEGRATION") != "1",
                    reason="real AOT QA/repair needs the Windows, Rust and browser toolchains")
def test_real_aot_qa_rejects_broken_revision_and_accepts_repaired_delivery(services):
    from ruojing.runtime.rollout import RecoveryRequired
    from ruojing.tools.builtin import NoArgs, RunArgs, QAArgs, engine_validate, engine_run, report_qa

    svc = services(lambda *_: None)
    pid = svc.storage.create_project("AOT QA 修复回归", "aot", "2d")["id"]
    svc.ensure_scaffold(pid)
    ctx = ToolContext(svc, pid, role="qa")
    source = svc.storage.game_dir(pid) / "src/lib.rs"
    original = source.read_text("utf-8")

    async def approved_check(handler, args):
        ctx.approval_target = None
        with pytest.raises(RecoveryRequired) as permission:
            await handler(ctx, args)
        # Simulate an explicit one-call approval in this isolated test project.
        ctx.approval_target = permission.value.approval_target
        return await handler(ctx, args)

    async def run():
        await approved_check(engine_validate, NoArgs())
        await approved_check(engine_run, RunArgs())
        await report_qa(ctx, QAArgs(passed=True, summary="双端运行及窗口检查通过"))
        assert ctx.state["qa"]["passed"]
        try:
            source.write_text(original + '\ncompile_error!("controlled regression");\n', "utf-8")
            with pytest.raises(ToolFailure):
                await report_qa(ctx, QAArgs(passed=True, summary="不能沿用旧版本通过结论"))
            with pytest.raises(ToolFailure) as failed:
                await approved_check(engine_validate, NoArgs())
            assert failed.value.error_code == "AOT_VALIDATION_FAILED"
            assert not ctx.state["engine_checks"]["validate"]["ok"]
        finally:
            source.write_text(original, "utf-8")
        await approved_check(engine_validate, NoArgs())
        await approved_check(engine_run, RunArgs())
        await report_qa(ctx, QAArgs(passed=True, summary="修复后重新构建、运行并复验窗口"))
        assert ctx.state["qa"]["passed"]
        assert all(ctx.state["engine_checks"][action]["revision"] == svc.storage.game_revision(pid)
                   for action in ("validate", "run"))

    asyncio.run(run())
