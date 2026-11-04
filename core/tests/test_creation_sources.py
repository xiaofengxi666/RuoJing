"""Source lifecycle tests with explicitly synthetic Blender/vision adapters; no live GUI."""
import asyncio
import io
import json
from types import SimpleNamespace

import pytest
import httpx
from PIL import Image

from conftest import reply
from ruojing import asset_lineage, creation_sources
from ruojing.modeling.blender_rt import BlenderRT, BlenderRTError
from ruojing.modeling.gltf import write_glb
from ruojing.operations import OperationError
from ruojing.runtime.permissions import evaluate
from ruojing.runtime.tools import ToolContext, registry
from ruojing.storage import Storage
from ruojing.tools import builtin


class SyntheticBlender:
    base_url = "http://synthetic-blender.invalid:9877"

    def __init__(self):
        self.version = 0
        self.error = None
        self.observation = dict(schema=1, session="synthetic-session", scene="synthetic-scene", revision=0,
                                file_generation=0, mode="OBJECT", scope="local_gui_events", reason="synthetic")

    async def scene_state(self):
        return dict(self.observation)

    async def act(self, code, **kwargs):
        self.version += 1
        if self.error:
            return dict(ok=False, executed=True, error=self.error)
        return dict(ok=True, executed=True, stdout="synthetic edit", ms=1)

    async def plan(self, op, args):
        if op != "catalog":
            self.version += 1
        return dict(synthetic=True, op=op)

    async def export_glb(self, path, **kwargs):
        from pathlib import Path
        Path(path).write_bytes(write_glb({"asset": {"version": "2.0"},
                                        "extras": {"synthetic_fixture_version": self.version}}, None))

    async def doctor(self):
        return {"kind": "ok"}

    async def wait_until_idle(self):
        return None  # Synthetic adapter has no remote operation queue.

    async def capture_evidence(self, **kwargs):
        stream = io.BytesIO()
        Image.new("RGB", (8, 8), "blue").save(stream, format="PNG")
        return stream.getvalue(), {"fixture": "synthetic viewport"}


@pytest.fixture
def scene(services, monkeypatch):
    svc = services(lambda *_: reply("合成视口测试结论，仅用于自动化夹具"))
    svc.library.toggle_blender_rt(True, 1)
    pid = svc.storage.create_project("合成场景生命周期", "web", "3d")["id"]
    rt = SyntheticBlender()
    svc.scene_observer.client_factory = lambda: rt
    monkeypatch.setattr(builtin, "_rt_client", lambda ctx: rt)
    return svc, ToolContext(svc, pid, role="modeler"), rt


async def call(ctx, tool_name, **arguments):
    # Controlled adapters still use the normal per-call approval identity.
    parsed = registry._tools[tool_name].args.model_validate(arguments).model_dump()
    decision = evaluate(ctx, tool_name, parsed)
    ctx.approval_target = decision.target
    return await registry.call(ctx, tool_name, arguments, [tool_name])


async def export(ctx):
    ok, output = await call(ctx, "blender_rt_export", name="synthetic-model")
    assert ok, output.text
    return json.loads(output.text)


async def import_model(ctx, asset_id):
    ok, output = await call(ctx, "import_asset", asset_id=asset_id, target="assets/model.glb")
    assert ok, output.text
    return json.loads(output.text)


def test_edit_invalidates_export_and_import_before_next_qa(scene):
    svc, ctx, rt = scene

    async def run():
        first = await export(ctx)
        await import_model(ctx, first["asset_id"])
        revision = svc.storage.game_revision(ctx.project_id)
        before = svc.storage.read_game_bytes_snapshot(ctx.project_id, "assets/model.glb")[0]
        assert (await call(ctx, "blender_rt_do", code="synthetic edit"))[0]
        assert svc.storage.read_game_bytes_snapshot(ctx.project_id, "assets/model.glb")[0] == before
        assert svc.storage.game_revision(ctx.project_id) != revision
        assert asset_lineage.snapshot(svc.storage, ctx.project_id)[0]["status"] == "source_changed"
        ok, overview = await call(ctx, "read_project")
        assert ok
        recovery = json.loads(overview.text)["creation_state"]["recovery"][0]
        assert recovery["actions"] == ["blender_rt_see", "blender_rt_export", "read_file", "import_asset"]
        ok, output = await call(ctx, "import_asset", asset_id=first["asset_id"], target="assets/model.glb")
        assert not ok and output.error_code == "SCENE_EXPORT_STALE"
        ok, output = await call(ctx, "report_qa", passed=True, summary="合成旧证据")
        assert not ok and output.error_code == "ASSET_IMPORT_STALE"
        assert "blender_rt_export" in output.text
        second = await export(ctx)
        assert second["creation_source"]["revision"] != first["creation_source"]["revision"]
        await call(ctx, "read_file", path="assets/model.glb")
        await import_model(ctx, second["asset_id"])
        asset_lineage.require_current_imports(svc.storage, ctx.project_id)

    asyncio.run(run())


def test_readonly_capture_catalog_and_repeated_exports_preserve_revision(scene):
    svc, ctx, rt = scene

    async def run():
        first = await export(ctx)
        await import_model(ctx, first["asset_id"])
        revision = svc.storage.game_revision(ctx.project_id)
        assert (await call(ctx, "blender_rt_plan", op="catalog"))[0]
        assert (await call(ctx, "blender_rt_see", question="合成视口观察"))[0]
        second = await export(ctx)
        assert first["creation_source"] == second["creation_source"]
        assert svc.storage.game_revision(ctx.project_id) == revision

    asyncio.run(run())


@pytest.mark.parametrize("failure", ["execution", "transport", "unconfirmed"])
def test_failed_edit_requires_observation_then_new_export(scene, monkeypatch, failure):
    svc, ctx, rt = scene

    async def fail(*args, **kwargs):
        raise BlenderRTError("synthetic transport failure")

    async def unconfirmed(*args, **kwargs):
        return dict(ok=False, executed=True)

    async def run():
        first = await export(ctx)
        await import_model(ctx, first["asset_id"])
        if failure == "execution":
            rt.error = "synthetic partial edit"
        elif failure == "transport":
            monkeypatch.setattr(rt, "act", fail)
        else:
            monkeypatch.setattr(rt, "act", unconfirmed)
        ok, output = await call(ctx, "blender_rt_do", code="synthetic edit")
        assert not ok and output.uncertain
        assert creation_sources.snapshot(svc.storage, ctx.project_id)[0]["state"] == "unknown"
        ok, output = await call(ctx, "blender_rt_export", name="synthetic-model")
        assert not ok and output.error_code == "SCENE_STATE_UNKNOWN"
        ok, output = await call(ctx, "blender_rt_do", code="synthetic unobserved retry")
        assert not ok and output.error_code == "SCENE_STATE_UNKNOWN"
        assert (await call(ctx, "blender_rt_see", question="观察部分修改后的合成场景"))[0]
        assert creation_sources.snapshot(svc.storage, ctx.project_id)[0]["state"] == "ready"
        second = await export(ctx)
        await call(ctx, "read_file", path="assets/model.glb")
        await import_model(ctx, second["asset_id"])
        asset_lineage.require_current_imports(svc.storage, ctx.project_id)

    asyncio.run(run())


def test_cancellation_is_durable_and_blocks_concurrent_export(scene, monkeypatch):
    svc, ctx, rt = scene

    async def run():
        first = await export(ctx)
        await import_model(ctx, first["asset_id"])
        revision = svc.storage.game_revision(ctx.project_id)
        entered = asyncio.Event()

        async def wait(*args, **kwargs):
            entered.set()
            await asyncio.Event().wait()

        monkeypatch.setattr(rt, "act", wait)
        pending = asyncio.create_task(call(ctx, "blender_rt_do", code="synthetic pending edit"))
        await entered.wait()
        assert svc.storage.game_revision(ctx.project_id) != revision
        other = ToolContext(svc, ctx.project_id, role="modeler")
        ok, output = await call(other, "blender_rt_export", name="synthetic-model")
        assert not ok and output.error_code == "SCENE_BUSY"
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending
        restored = Storage(svc.storage.root.parent)
        assert creation_sources.snapshot(restored, ctx.project_id)[0]["state"] == "unknown"
        with pytest.raises(OperationError):
            asset_lineage.require_current_imports(restored, ctx.project_id)

    asyncio.run(run())


def test_mutating_plan_invalidates_exports(scene):
    svc, ctx, rt = scene

    async def run():
        first = await export(ctx)
        await import_model(ctx, first["asset_id"])
        assert (await call(ctx, "blender_rt_plan", op="shape_loft", args={}))[0]
        assert asset_lineage.snapshot(svc.storage, ctx.project_id)[0]["status"] == "source_changed"

    asyncio.run(run())


def test_shared_channel_changes_invalidate_other_projects_but_not_other_channels(scene):
    svc, ctx, rt = scene

    async def run():
        first = await export(ctx)
        await import_model(ctx, first["asset_id"])
        second_pid = svc.storage.create_project("另一合成项目", "web", "3d")["id"]
        with creation_sources.editing(svc.storage, second_pid, creation_sources.channel_id("http://other.invalid"), "fixture"):
            pass
        asset_lineage.require_current_imports(svc.storage, ctx.project_id)
        with creation_sources.editing(svc.storage, second_pid, creation_sources.channel_id(rt.base_url), "fixture"):
            pass
        assert asset_lineage.snapshot(svc.storage, ctx.project_id)[0]["status"] == "source_changed"
        assert all("project_id" not in row for row in creation_sources.snapshot(svc.storage, ctx.project_id))

    asyncio.run(run())


def test_failed_capture_does_not_clear_uncertainty(scene, monkeypatch):
    svc, ctx, rt = scene

    async def fail(**kwargs):
        raise BlenderRTError("synthetic capture failure")

    async def run():
        rt.error = "synthetic partial edit"
        await call(ctx, "blender_rt_do", code="synthetic edit")
        monkeypatch.setattr(rt, "capture_evidence", fail)
        assert not (await call(ctx, "blender_rt_see", question="失败的合成观察"))[0]
        assert creation_sources.snapshot(svc.storage, ctx.project_id)[0]["state"] == "unknown"

    asyncio.run(run())


def test_remote_pending_edit_cannot_be_cleared_by_a_screenshot(scene, monkeypatch):
    svc, ctx, rt = scene

    async def busy():
        raise BlenderRTError("synthetic remote operation still running")

    async def run():
        rt.error = "synthetic partial edit"
        await call(ctx, "blender_rt_do", code="synthetic edit")
        monkeypatch.setattr(rt, "wait_until_idle", busy)
        assert not (await call(ctx, "blender_rt_see", question="不能证明远程作业结束的合成观察"))[0]
        assert creation_sources.snapshot(svc.storage, ctx.project_id)[0]["state"] == "unknown"

    asyncio.run(run())


def test_idle_confirmation_polls_health_without_registering_a_host_ui():
    requests = []

    def handle(request):
        requests.append((request.method, request.url.path))
        return httpx.Response(200, json=dict(ok=True, blender_quiet=len(requests) > 1))

    rt = BlenderRT("http://synthetic.invalid", transport=httpx.MockTransport(handle))
    asyncio.run(rt.wait_until_idle(timeout_s=1))
    assert requests == [("GET", "/health")] * 2


@pytest.mark.parametrize("payload", [
    {"ok": True},
    {"ok": True, "blender_quiet": False},
    {"ok": True, "blender_quiet": "true"},
    {"ok": False, "blender_quiet": True},
])
def test_missing_or_busy_idle_observation_is_not_success(payload):
    rt = BlenderRT("http://synthetic.invalid", transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload)))
    with pytest.raises(BlenderRTError):
        asyncio.run(rt.wait_until_idle(timeout_s=0.01))


def test_newly_launched_gui_invalidates_exports_but_reuse_does_not(scene, monkeypatch):
    svc, ctx, rt = scene
    connected = True

    async def diagnostics(**kwargs):
        return {"ok": connected, "addon": {"kind": "ok" if connected else "blender-unreachable", "tcp": connected},
                "config": {"addon": "127.0.0.1:19876"}}

    def spawn(port):
        nonlocal connected
        assert creation_sources.snapshot(svc.storage, ctx.project_id)[0]["state"] == "editing"
        connected = True
        svc.blender_gui._child = SimpleNamespace(pid=123, poll=lambda: None)

    monkeypatch.setattr(rt, "diagnostics", diagnostics, raising=False)
    monkeypatch.setattr(svc.blender_gui, "_spawn", spawn)
    monkeypatch.setattr(svc.blender_gui, "_boot_status", lambda: {})

    async def run():
        nonlocal connected
        first = await export(ctx)
        await import_model(ctx, first["asset_id"])
        revision = svc.storage.game_revision(ctx.project_id)
        assert (await call(ctx, "blender_rt_start"))[0]
        assert svc.storage.game_revision(ctx.project_id) == revision
        connected = False
        assert (await call(ctx, "blender_rt_start"))[0]
        assert asset_lineage.snapshot(svc.storage, ctx.project_id)[0]["status"] == "source_changed"

    asyncio.run(run())


@pytest.mark.parametrize("failure", ["bootstrap", "cancel"])
def test_interrupted_gui_launch_keeps_old_exports_uncertain(scene, monkeypatch, failure):
    svc, ctx, rt = scene
    spawned = False

    async def diagnostics(**kwargs):
        if spawned and failure == "cancel":
            raise asyncio.CancelledError()
        return {"ok": False, "addon": {"kind": "blender-unreachable", "tcp": False},
                "config": {"addon": "127.0.0.1:19876"}}

    def spawn(port):
        nonlocal spawned
        spawned = True
        svc.blender_gui._child = SimpleNamespace(pid=123, poll=lambda: None)

    monkeypatch.setattr(rt, "diagnostics", diagnostics, raising=False)
    monkeypatch.setattr(svc.blender_gui, "_spawn", spawn)
    monkeypatch.setattr(svc.blender_gui, "_boot_status",
                        lambda: {"error": "synthetic bootstrap failure"} if failure == "bootstrap" else {})

    async def run():
        first = await export(ctx)
        await import_model(ctx, first["asset_id"])
        if failure == "cancel":
            with pytest.raises(asyncio.CancelledError):
                await call(ctx, "blender_rt_start")
        else:
            ok, output = await call(ctx, "blender_rt_start")
            assert not ok and output.uncertain
        assert creation_sources.snapshot(svc.storage, ctx.project_id)[0]["state"] == "unknown"
        with pytest.raises(OperationError):
            asset_lineage.require_current_imports(svc.storage, ctx.project_id)

    asyncio.run(run())


def test_scene_change_during_vision_does_not_publish_current_review(scene, monkeypatch):
    svc, ctx, rt = scene

    async def chat(*args, **kwargs):
        with creation_sources.editing(svc.storage, ctx.project_id, creation_sources.channel_id(rt.base_url), "fixture"):
            pass
        return reply("旧合成截图的结论")

    monkeypatch.setattr(ctx, "chat", chat)
    ok, output = asyncio.run(call(ctx, "blender_rt_see", question="合成竞态观察"))
    assert not ok and output.error_code == "SCENE_CHANGED"
    assert output.artifacts


def test_read_project_explains_tracked_source_scope(scene):
    svc, ctx, rt = scene

    async def run():
        await export(ctx)
        ok, output = await call(ctx, "read_project")
        assert ok
        source = json.loads(output.text)["creation_state"]["scene_sources"][0]
        assert source["scope"] == "blender_live_scene" and source["state"] == "ready"

    asyncio.run(run())


def test_abandoned_inflight_record_is_unknown_after_restart(scene):
    svc, ctx, rt = scene
    key = creation_sources.channel_id(rt.base_url)
    with creation_sources.editing(svc.storage, ctx.project_id, key, "synthetic in-flight edit"):
        restarted = Storage(svc.storage.root.parent)
        assert creation_sources.snapshot(restarted, ctx.project_id)[0]["state"] == "unknown"
        with pytest.raises(OperationError) as error:
            with creation_sources.capturing(restarted, ctx.project_id, key):
                pass
        assert error.value.error_code == "SCENE_STATE_UNKNOWN"
