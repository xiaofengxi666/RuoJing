"""GUI version propagation using explicitly synthetic scene observations."""
import asyncio
import json

import httpx
import pytest

from ruojing import asset_lineage, creation_sources
from ruojing.modeling.blender_rt import BlenderRT, BlenderRTError
from ruojing.storage import Storage
from test_creation_sources import call, export, import_model, scene  # noqa: F401


@pytest.mark.parametrize("change", [
    {"revision": 1, "reason": "scene_updated"},
    {"revision": 1, "reason": "undo"},
    {"revision": 1, "reason": "redo"},
    {"scene": "synthetic-other-scene"},
    {"session": "synthetic-restarted-session"},
    {"file_generation": 1},
])
def test_gui_change_is_seen_before_reusing_an_export(scene, monkeypatch, change):
    svc, ctx, rt = scene
    monkeypatch.setattr(svc.engines["web"], "browser", lambda: "synthetic-unused-browser")

    async def run():
        first = await export(ctx)
        await import_model(ctx, first["asset_id"])
        revision = svc.storage.game_revision(ctx.project_id)
        before = svc.storage.asset_path(ctx.project_id, svc.storage.get_asset(ctx.project_id, first["asset_id"])).read_bytes()
        rt.observation.update(change)
        ok, output = await call(ctx, "import_asset", asset_id=first["asset_id"], target="assets/model.glb")
        assert not ok and output.error_code == "SCENE_EXPORT_STALE"
        assert svc.storage.game_revision(ctx.project_id) != revision
        assert svc.storage.asset_path(ctx.project_id, svc.storage.get_asset(ctx.project_id, first["asset_id"])).read_bytes() == before
        ok, output = await call(ctx, "engine_run")
        assert not ok and output.error_code == "ASSET_IMPORT_STALE"
        fresh = await export(ctx)
        await call(ctx, "read_file", path="assets/model.glb")
        await import_model(ctx, fresh["asset_id"])
        asset_lineage.require_current_imports(svc.storage, ctx.project_id)

    asyncio.run(run())


def test_watcher_invalidates_imports_without_an_agent_tool_call(scene):
    svc, ctx, rt = scene

    async def run():
        first = await export(ctx)
        await import_model(ctx, first["asset_id"])
        svc.scene_observer.interval = 0.01
        svc.scene_observer.start()
        try:
            rt.observation["revision"] += 1
            deadline = asyncio.get_running_loop().time() + 1
            while asset_lineage.snapshot(svc.storage, ctx.project_id)[0]["status"] == "current":
                assert asyncio.get_running_loop().time() < deadline
                await asyncio.sleep(0.01)
            assert asset_lineage.snapshot(svc.storage, ctx.project_id)[0]["status"] == "source_changed"
        finally:
            await svc.scene_observer.close()

    asyncio.run(run())


@pytest.mark.parametrize("operation", ["blender_rt_export", "blender_rt_see"])
def test_manual_change_during_capture_does_not_publish_current_artifact(scene, monkeypatch, operation):
    svc, ctx, rt = scene
    method = "export_glb" if operation == "blender_rt_export" else "capture_evidence"
    original = getattr(rt, method)

    async def changed(*args, **kwargs):
        result = await original(*args, **kwargs)
        rt.observation["revision"] += 1
        return result

    monkeypatch.setattr(rt, method, changed)
    arguments = dict(name="synthetic-race") if operation == "blender_rt_export" else dict(question="合成竞态检查")
    ok, output = asyncio.run(call(ctx, operation, **arguments))
    assert not ok and output.error_code == "SCENE_CHANGED"
    assert not svc.storage.list_assets(ctx.project_id)


def test_expired_or_restarted_observation_is_not_current(scene, monkeypatch):
    svc, ctx, rt = scene

    async def run():
        first = await export(ctx)
        await import_model(ctx, first["asset_id"])
        before = svc.storage.game_revision(ctx.project_id)
        restored = Storage(svc.storage.root.parent)
        assert asset_lineage.snapshot(restored, ctx.project_id)[0]["status"] == "unknown"
        creation_sources.observe_scene(restored, ctx.project_id, creation_sources.channel_id(rt.base_url), rt.observation)
        assert restored.game_revision(ctx.project_id) == before
        monkeypatch.setattr(creation_sources, "OBSERVATION_TTL", 0.001)
        await asyncio.sleep(0.01)
        assert asset_lineage.snapshot(svc.storage, ctx.project_id)[0]["status"] == "unknown"
        monkeypatch.setattr(creation_sources, "OBSERVATION_TTL", 10)
        await svc.scene_observer.refresh_project(ctx.project_id)
        assert svc.storage.game_revision(ctx.project_id) == before

    asyncio.run(run())


def test_missing_observation_keeps_overview_available_but_blocks_delivery(scene, monkeypatch):
    svc, ctx, rt = scene
    monkeypatch.setattr(svc.engines["web"], "browser", lambda: "synthetic-unused-browser")
    original = rt.scene_state

    async def unavailable():
        raise BlenderRTError("synthetic disconnected observer")

    async def run():
        first = await export(ctx)
        await import_model(ctx, first["asset_id"])
        monkeypatch.setattr(rt, "scene_state", unavailable)
        ok, output = await call(ctx, "read_project")
        assert ok and json.loads(output.text)["creation_state"]["model_imports"][0]["status"] == "unknown"
        ok, output = await call(ctx, "engine_run")
        assert not ok and output.error_code == "SCENE_STATE_UNKNOWN"
        monkeypatch.setattr(rt, "scene_state", original)
        await svc.scene_observer.refresh_project(ctx.project_id)
        asset_lineage.require_current_imports(svc.storage, ctx.project_id)

    asyncio.run(run())


def test_gui_observation_does_not_clear_an_uncertain_tool_write(scene):
    svc, ctx, rt = scene

    async def run():
        rt.error = "synthetic partial write"
        assert not (await call(ctx, "blender_rt_do", code="synthetic edit"))[0]
        rt.observation["revision"] += 1
        await svc.scene_observer.refresh_project(ctx.project_id)
        ok, output = await call(ctx, "blender_rt_export", name="synthetic")
        assert not ok and output.error_code == "SCENE_STATE_UNKNOWN"
        assert (await call(ctx, "blender_rt_see", question="合成恢复观察"))[0]
        assert (await call(ctx, "blender_rt_export", name="synthetic"))[0]

    asyncio.run(run())


@pytest.mark.parametrize("failure", ["error", "cancel"])
def test_interrupted_post_write_observation_is_durable(scene, monkeypatch, failure):
    svc, ctx, rt = scene
    original = rt.scene_state

    async def interrupted():
        if rt.version:
            if failure == "cancel":
                raise asyncio.CancelledError()
            raise BlenderRTError("synthetic post-write observation failure")
        return await original()

    monkeypatch.setattr(rt, "scene_state", interrupted)

    async def run():
        if failure == "cancel":
            with pytest.raises(asyncio.CancelledError):
                await call(ctx, "blender_rt_do", code="synthetic confirmed write")
        else:
            ok, output = await call(ctx, "blender_rt_do", code="synthetic confirmed write")
            assert not ok and output.uncertain and output.error_code == "SCENE_STATE_UNKNOWN"
        assert rt.version == 1  # The mutation completed before observation failed.
        monkeypatch.setattr(rt, "scene_state", original)
        await svc.scene_observer.refresh_project(ctx.project_id)
        assert creation_sources.snapshot(svc.storage, ctx.project_id)[0]["state"] == "unknown"
        restored = Storage(svc.storage.root.parent)
        assert creation_sources.snapshot(restored, ctx.project_id)[0]["state"] == "unknown"

    asyncio.run(run())


@pytest.mark.parametrize("imported", [False, True])
def test_unused_or_removed_live_asset_does_not_gate_engine_dependencies(scene, monkeypatch, imported):
    svc, ctx, rt = scene

    async def unexpected():
        raise AssertionError("No live observation is needed for an unused/removed dependency")

    async def run():
        first = await export(ctx)
        if imported:
            await import_model(ctx, first["asset_id"])
            (svc.storage.game_dir(ctx.project_id) / "assets/model.glb").unlink()
        monkeypatch.setattr(rt, "scene_state", unexpected)
        await svc.scene_observer.refresh_imports(ctx.project_id)
        asset_lineage.require_current_imports(svc.storage, ctx.project_id)

    asyncio.run(run())


def test_edit_mode_must_be_settled_before_export(scene):
    svc, ctx, rt = scene
    rt.observation["mode"] = "EDIT_MESH"
    ok, output = asyncio.run(call(ctx, "blender_rt_export", name="synthetic"))
    assert not ok and output.error_code == "SCENE_EDIT_MODE"
    assert not svc.storage.list_assets(ctx.project_id)


VALID = dict(schema=1, session="synthetic", scene="synthetic", revision=0, file_generation=0,
             mode="OBJECT", scope="local_gui_events")


def test_scene_endpoint_reads_the_addon_version_without_a_host_ui_request():
    paths = []

    def handle(request):
        paths.append((request.method, request.url.path))
        return httpx.Response(200, json=dict(ok=True, state=VALID))

    rt = BlenderRT("http://synthetic.invalid", transport=httpx.MockTransport(handle))
    assert asyncio.run(rt.scene_state()) == VALID
    assert paths == [("GET", "/scene/state")]


@pytest.mark.parametrize("payload", [[], {}, {"ok": False, "state": VALID}, {"ok": True, "state": {}},
    {"ok": True, "state": {**VALID, "revision": True}}, {"ok": True, "state": {**VALID, "session": ""}},
    {"ok": True, "state": {**VALID, "schema": True}},
    {"ok": True, "state": {**VALID, "schema": 2}}])
def test_incomplete_scene_protocol_is_not_an_observation(payload):
    rt = BlenderRT("http://synthetic.invalid", transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload)))
    with pytest.raises(BlenderRTError):
        asyncio.run(rt.scene_state())
