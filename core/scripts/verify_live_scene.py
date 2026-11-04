"""Isolated real Blender GUI -> source invalidation -> GLB -> Web verification.

GUI editor operations run from a Blender main-thread timer, outside bridge/tool
commands. This exercises real GUI events, not physical human mouse input. The
vision adapter explicitly supplies no visual judgement and calls no paid API.
Only processes and files created by this script are stopped or changed.
"""
import argparse
import asyncio
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import textwrap
import time
import traceback

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ruojing import asset_lineage, creation_sources, tools  # noqa: E402,F401
from ruojing.llm import ChatResult  # noqa: E402
from ruojing.modeling.blender_gui import BOOTSTRAP, bundled_addon  # noqa: E402
from ruojing.modeling.blender_rt import BlenderRT, BlenderRTError  # noqa: E402
from ruojing.runtime.permissions import evaluate  # noqa: E402
from ruojing.runtime.tools import ToolContext, registry  # noqa: E402
from ruojing.services import Services  # noqa: E402
from verify_creation_pipeline import HTML, JS, STYLE  # noqa: E402


class NoVisualJudgement:
    async def chat(self, *args, **kwargs):
        return ChatResult(content="隔离测试适配器：已取得真实 GUI 截图；未进行视觉语义评审，不代表模型质量通过。",
                          finish_reason="stop")


async def until(predicate, *, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = predicate()
        if result:
            return result
        await asyncio.sleep(0.1)
    raise TimeoutError("Timed out waiting for the isolated GUI fixture")


def stop_owned(process):
    if process is not None and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


async def verify(output, *, observe_only=False, blender=None):
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    svc = Services.create(output / "state", model=NoVisualJudgement())
    if blender:
        svc.settings.update({"engines": {"blender_path": str(Path(blender).resolve())}})
        svc.reload()
    report = dict(scope="隔离真实 Blender GUI 事件、截图、导出及 Web 验证；非物理人工输入、非视觉质量验收", steps=[])
    gui = backend = None
    try:
        exe = svc.blender.executable()
        node = shutil.which("node")
        if not exe or not node:
            raise RuntimeError("Blender GUI and Node.js are required")
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            addon_port = reservation.getsockname()[1]
        env = os.environ.copy()
        for key in ("RUOJING_AUTH_TOKEN", "PYTHONPATH", "PYTHONHOME", "BLENDER_USER_SCRIPTS", "BLENDER_USER_CONFIG"):
            env.pop(key, None)
        config = dict(addon=str(bundled_addon()), port=addon_port, status=str(output / "gui-status.json"))

        def launch_gui(log_name):
            with (output / log_name).open("ab") as log:
                return subprocess.Popen([exe, "--factory-startup", "--disable-autoexec", "--window-geometry",
                    "100", "100", "960", "720", "--python", str(BOOTSTRAP), "--", json.dumps(config)],
                    cwd=output, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)

        gui = launch_gui("blender.log")
        await until(lambda: (output / "gui-status.json").is_file() or gui.poll() is not None, timeout=90)
        if gui.poll() is not None:
            raise RuntimeError("Isolated Blender exited; see blender.log")
        status = json.loads((output / "gui-status.json").read_text("utf-8"))
        if not status.get("ok"):
            raise RuntimeError(status)
        backend_config = output / "backend-config.json"
        backend_config.write_text("{}", "utf-8")
        env.update(DSH_BLENDER_CONFIG=str(backend_config), DSH_BLENDER_WORKDIR=str(output / "backend"),
                   DSH_BLENDER_ADDON_HOST="127.0.0.1", DSH_BLENDER_ADDON_PORT=str(addon_port),
                   DSH_BLENDER_ADDON_PROTOCOL="flat", DSH_BLENDER_EXE=exe)
        server = Path(__file__).resolve().parents[2] / "integrations/dsh-blender-plugin/runtime/server.mjs"
        with (output / "backend.log").open("ab") as log:
            backend = subprocess.Popen([node, str(server), "--port", "0"], cwd=output, env=env,
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                **({"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}))

        def backend_address():
            text = (output / "backend.log").read_text("utf-8", errors="replace")
            matches = re.findall(r"http://127\.0\.0\.1:(\d+)/", text)
            return f"http://127.0.0.1:{matches[-1]}" if matches else None

        rt = BlenderRT(await until(backend_address, timeout=30))
        await rt.doctor()
        svc.library.toggle_blender_rt(True, 1)
        svc.scene_observer.client_factory = lambda: rt
        svc.scene_observer.interval = 0.25
        pid = svc.storage.create_project("真实 GUI 来源集成验证", "web", "3d")["id"]
        svc.ensure_scaffold(pid)
        ctx = ToolContext(svc, pid, role="modeler")
        report.update(project_id=pid, blender=exe, backend_url=rt.base_url,
                      browser=svc.engine_for(ctx.project).browser(), poll_interval_s=svc.scene_observer.interval)
        if not observe_only:
            game_js = JS.replace("attached:!!model&&model.parent===scene", "attached:!!model&&model.parent===scene,"
                "modelWidth:model?new THREE.Box3().setFromObject(model).getSize(new THREE.Vector3()).x:0")
            for name, content in (("index.html", HTML.replace("宝箱", "模型")), ("style.css", STYLE), ("src/main.js", game_js)):
                svc.storage.write_game_file(pid, name, content)

        async def call(tool_name, *, expected=None, **arguments):
            parsed = registry._tools[tool_name].args.model_validate(arguments).model_dump()
            ctx.approval_target = evaluate(ctx, tool_name, parsed).target
            ok, value = await registry.call(ctx, tool_name, arguments, [tool_name])
            report["steps"].append(dict(tool=tool_name, ok=ok, error_code=value.error_code, expected=expected))
            if expected:
                assert not ok and value.error_code == expected, value.text
                return value
            if not ok:
                raise RuntimeError(value.text)
            try:
                return json.loads(value.text)
            except json.JSONDecodeError:
                return value.text

        async def check_game(label, width):
            ctx.role = "qa"
            await call("engine_validate")
            await call("engine_run")
            ctx.role = "playtester"
            playtest = await call("play_game", name=label, steps=[
                dict(action="inspect", label="GLB 加载完成", expect=dict(area="start", path="loaded", value=True)),
                dict(action="inspect", label="真实网格存在", expect=dict(area="start", path="meshCount", operator="greater_than", value=0)),
                dict(action="inspect", label="尺寸反映 GUI 场景", expect=dict(area="layout", path="modelWidth", operator="greater_than", value=width)),
                dict(action="click", selector="#turn", label="旋转模型", capture=True, expect=dict(area="controls", path="turns", value=1)),
                dict(action="inspect", label="模型已接入场景", expect=dict(area="layout", path="attached", value=True))])
            assert playtest["ok"], playtest.get("errors")
            ctx.role = "qa"
            await call("report_qa", passed=True, summary="隔离工程的真实加载、运行和交互验证通过；不包含视觉质量评审")
            ctx.role = "modeler"
            return playtest

        async def gui_operation(label, code):
            result_path = output / (label + ".json")
            # Scheduling is a bridge command; the later callback is deliberately
            # outside that command and executes the real editor operation.
            schedule = f'''
import bpy, json, traceback
def _scene_probe_callback(_code={code!r}, _path={str(result_path)!r}):
    result = {{"operation": {label!r}}}
    try:
        win = bpy.context.window_manager.windows[0]
        area = next(a for a in win.screen.areas if a.type == "VIEW_3D")
        region = next(r for r in area.regions if r.type == "WINDOW")
        with bpy.context.temp_override(window=win, area=area, region=region):
            exec(_code, {{"bpy": bpy}})
        obj = bpy.data.objects.get("SceneProbe")
        result.update(ok=True, scale_x=float(obj.scale.x) if obj else None, scene=bpy.context.scene.name)
    except Exception:
        result.update(ok=False, error=traceback.format_exc())
    with open(_path, "w", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False)
    return None
bpy.app.timers.register(_scene_probe_callback, first_interval=0.15)
'''
            result = await rt.act(textwrap.dedent(schedule))
            if not result.get("ok"):
                raise RuntimeError(result)
            await until(result_path.is_file, timeout=30)
            result = json.loads(result_path.read_text("utf-8"))
            assert result["ok"], result
            await asyncio.sleep(0.15)
            return result

        await call("blender_rt_do", code='''import bpy
bpy.ops.object.select_all(action='SELECT')
bpy.ops.object.delete(use_global=False)
bpy.ops.mesh.primitive_cube_add(size=2, location=(0, 0, 1))
bpy.context.object.name = 'SceneProbe'
bpy.context.scene.name = 'SourceProbeScene'
bpy.ops.ed.undo_push(message='probe baseline')
''')
        initial = await rt.scene_state()
        await asyncio.sleep(0.2)
        assert creation_sources.scene_token(await rt.scene_state()) == creation_sources.scene_token(initial)
        before = await call("blender_rt_export", name="source-probe-before")
        await call("import_asset", asset_id=before["asset_id"], target="assets/models/chest.glb")
        await call("blender_rt_see", question="隔离验证：只保存当前实际 GUI 视口")
        unchanged = await call("blender_rt_export", name="source-probe-unchanged")
        assert before["creation_source"] == unchanged["creation_source"], "Captures or exports changed source identity"
        report["initial_scene"] = initial
        report["readonly_stable"] = True
        svc.scene_observer.start()
        if not observe_only:
            report["baseline_playtest"] = await check_game("真实 GUI 修改前的模型", 1.9)
        revision = svc.storage.game_revision(pid)
        source = svc.storage.asset_path(pid, svc.storage.get_asset(pid, before["asset_id"]))
        source_bytes = source.read_bytes()

        moved = await gui_operation("manual-scale", '''bpy.data.objects['SceneProbe'].scale.x = 1.5
bpy.context.view_layer.update()
bpy.ops.ed.undo_push(message='probe scaled')''')
        assert moved["scale_x"] == 1.5
        await until(lambda: asset_lineage.snapshot(svc.storage, pid)[0]["status"] == "source_changed")
        assert source.read_bytes() == source_bytes and svc.storage.game_revision(pid) != revision
        changed = await rt.scene_state()
        assert changed["revision"] > initial["revision"]
        report["manual_change"] = dict(before=initial, after=changed, old_glb_unchanged=True, old_evidence_expired=True)
        await call("import_asset", expected="SCENE_EXPORT_STALE", asset_id=before["asset_id"], target="assets/models/chest.glb")
        if not observe_only:
            assert report["baseline_playtest"]["revision"] != svc.storage.game_revision(pid)
            await call("engine_run", expected="ASSET_IMPORT_STALE")
            await call("report_qa", expected="ASSET_IMPORT_STALE", passed=True, summary="验证旧结果不能再次通过")

        undo = await gui_operation("manual-undo", "bpy.ops.ed.undo()")
        undone_state = await rt.scene_state()
        assert undo["scale_x"] == 1.0 and undone_state["revision"] > changed["revision"], (undo, undone_state)
        redo = await gui_operation("manual-redo", "bpy.ops.ed.redo()")
        redone_state = await rt.scene_state()
        assert redo["scale_x"] == 1.5 and redone_state["revision"] > undone_state["revision"], (redo, redone_state)
        report["undo_redo"] = dict(undo=undo, redo=redo, versions=[changed, undone_state, redone_state])
        await gui_operation("scene-switch", "bpy.context.window.scene = bpy.data.scenes.new('OtherProbeScene')")
        other_scene = await rt.scene_state()
        assert other_scene["scene"] != redone_state["scene"]
        await gui_operation("scene-return", "bpy.context.window.scene = bpy.data.scenes['SourceProbeScene']")
        report["scene_switch"] = dict(other=other_scene, returned=await rt.scene_state())

        await call("blender_rt_see", question="隔离验证：保存修改后的实际 GUI 视口")
        after = await call("blender_rt_export", name="source-probe-after")
        await call("read_file", path="assets/models/chest.glb")
        await call("import_asset", asset_id=after["asset_id"], target="assets/models/chest.glb")
        assert source.read_bytes() == source_bytes
        assert svc.storage.asset_path(pid, svc.storage.get_asset(pid, after["asset_id"])).read_bytes() != source_bytes
        asset_lineage.require_current_imports(svc.storage, pid)
        report["recovered_export"] = after

        if not observe_only:
            report["playtest"] = await check_game("真实 GUI 编辑后的 GLB 加载与交互", 2.9)

        ctx.role = "modeler"
        pending = asyncio.create_task(call("blender_rt_do", code="import time\ntime.sleep(2)\nbpy.data.objects['SceneProbe'].location.x += 0.1"))
        await until(lambda: creation_sources.active(svc.storage, creation_sources.channel_id(rt.base_url)))
        await asyncio.sleep(0.2)
        pending.cancel()
        try:
            await pending
        except asyncio.CancelledError:
            pass
        assert creation_sources.snapshot(svc.storage, pid)[0]["state"] == "unknown"
        await call("blender_rt_export", expected="SCENE_STATE_UNKNOWN", name="uncertain-must-not-export")
        await call("blender_rt_see", question="隔离验证：取消后等待后端稳定并取得真实截图")
        assert creation_sources.snapshot(svc.storage, pid)[0]["state"] == "ready"
        report["cancel_recovered"] = True

        blend = output / "source-probe.blend"
        await gui_operation("save-isolated-blend", f"bpy.ops.wm.save_as_mainfile(filepath={str(blend)!r})")
        saved_state = await rt.scene_state()
        await gui_operation("reload-isolated-blend", f"bpy.ops.wm.open_mainfile(filepath={str(blend)!r}, use_scripts=False)")
        loaded_state = await rt.scene_state()
        assert creation_sources.scene_token(saved_state) != creation_sources.scene_token(loaded_state)
        report["file_reload"] = dict(before=saved_state, after=loaded_state)

        await svc.scene_observer.close()
        stop_owned(gui)
        (output / "gui-status.json").unlink()
        gui = launch_gui("blender-restarted.log")
        await until(lambda: (output / "gui-status.json").is_file() or gui.poll() is not None, timeout=90)
        if gui.poll() is not None:
            raise RuntimeError("Isolated Blender restart failed; see blender-restarted.log")
        assert json.loads((output / "gui-status.json").read_text("utf-8"))["ok"]
        restarted = await rt.scene_state()
        assert restarted["session"] != loaded_state["session"]
        await svc.scene_observer.refresh_project(pid)
        assert asset_lineage.snapshot(svc.storage, pid)[0]["status"] == "source_changed"
        report["blender_restart"] = dict(before=loaded_state, after=restarted)

        report.update(ok=True, observe_only=observe_only)
    except Exception as error:
        report.update(ok=False, error=str(error), traceback=traceback.format_exc())
    finally:
        await svc.scene_observer.close()
        svc.preview.close()
        stop_owned(backend)
        stop_owned(gui)
        (output / "result.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
    print(json.dumps(dict(ok=report["ok"], report=str(output / "result.json"), error=report.get("error")), ensure_ascii=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--observe-only", action="store_true")
    parser.add_argument("--blender")
    arguments = parser.parse_args()
    raise SystemExit(asyncio.run(verify(arguments.output, observe_only=arguments.observe_only, blender=arguments.blender)))
