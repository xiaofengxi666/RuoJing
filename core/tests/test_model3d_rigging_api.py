"""Tripo / Meshy 绑骨与动画接口的请求流程（MockTransport，不消耗真实额度）。"""
import asyncio
import json

import httpx
import pytest

from ruojing.providers import model3d

GLB = b"glTF-anim"


@pytest.fixture
def api(monkeypatch):
    original_client = httpx.AsyncClient
    calls = []

    def install(handler):
        def respond(request):
            calls.append(request)
            return handler(request)

        monkeypatch.setattr(model3d.httpx, "AsyncClient",
                            lambda **kwargs: original_client(transport=httpx.MockTransport(respond), **kwargs))
        return calls

    async def no_sleep(_):
        return None

    monkeypatch.setattr(model3d.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(model3d.Meshy, "_action_cache", {})
    return install


def body(request):
    return json.loads(request.content)


def tripo_server(outputs, check=None):
    """按端点返回任务 id；任务查询按 id 返回对应输出。"""
    created = {}

    def handle(request):
        path = request.url.path
        if request.method == "POST" and path == "/v3/files":
            return httpx.Response(200, json={"code": 0, "data": {"file_token": "file_glb"}})
        if request.method == "POST" and path.startswith("/v3/animations/"):
            kind = path.rsplit("/", 1)[1]
            task_id = f"{kind}_{sum(k.rsplit('_', 1)[0] == kind for k in created) + 1}"
            created[task_id] = body(request)
            return httpx.Response(200, json={"code": 0, "data": {"task_id": task_id}})
        if request.method == "GET" and path.startswith("/v3/tasks/"):
            task_id = path.rsplit("/", 1)[1]
            output = (check or {"riggable": True, "rig_type": "biped"}) if task_id.startswith("rig-check") \
                else outputs.get(task_id, {})
            return httpx.Response(200, json={"code": 0, "data": {"task_id": task_id, "status": "success",
                                                                 "output": output, "credits_consumed": 10}})
        if request.url.host == "cdn.example":
            return httpx.Response(200, content=GLB + request.url.path.encode())
        return httpx.Response(404, json={"code": 404})

    return handle, created


def test_tripo_rigs_by_task_id_and_retargets_in_batches(api):
    outputs = {"retarget_1": {"model_urls": [f"https://cdn.example/{i}.glb" for i in range(5)]},
               "retarget_2": {"model_url": "https://cdn.example/last.glb"}}
    handler, created = tripo_server(outputs)
    calls = api(handler)
    motions = ["idle", "walk", "run", "jump", "attack", "hurt", "death"]
    result = asyncio.run(model3d.Tripo({"api_key": "k"}).animate(
        model3d.RigSource(task_id="task_gen"), rig_type=None, motions=motions))
    assert created["rig-check_1"] == {"input": "task_gen"}
    assert created["rig_1"] == {"input": "task_gen", "model": "v1.0-20240301", "rig_type": "biped", "spec": "tripo",
                                "out_format": "glb"}
    assert created["retarget_1"]["animations"] == ["preset:idle", "preset:walk", "preset:run", "preset:jump",
                                                   "preset:slash"]
    assert created["retarget_2"] == {"input": "rig_1", "out_format": "glb", "bake_animation": True,
                                     "animation": "preset:hurt"}
    assert [f.motions for f in result.files] == [["idle"], ["walk"], ["run"], ["jump"], ["attack"], ["hurt"]]
    assert result.files[-1].data == GLB + b"/last.glb"
    assert result.unsupported == ["death"] and result.rig_type == "biped"
    assert result.task_ids == ["rig-check_1", "rig_1", "retarget_1", "retarget_2"] and result.credits == 30
    assert not any(c.url.path == "/v3/files" for c in calls)


def test_tripo_uploads_glb_and_uses_recommended_rig(api, tmp_path):
    glb = tmp_path / "wolf.glb"
    glb.write_bytes(b"glTF")
    handler, created = tripo_server({"retarget_1": {"model_urls": {"preset:quadruped:walk": "https://cdn.example/w.glb"}}},
                                    check={"riggable": True, "rig_type": "quadruped"})
    api(handler)
    result = asyncio.run(model3d.Tripo({"api_key": "k"}).animate(
        model3d.RigSource(glb=glb), rig_type=None, motions=["idle", "walk"]))
    assert created["rig-check_1"] == {"input": "file_glb"}
    assert created["rig_1"]["model"] == "v2.5-20260210" and created["rig_1"]["rig_type"] == "quadruped"
    assert result.rig_type == "quadruped" and result.unsupported == ["idle"]
    assert [f.motions for f in result.files] == [["walk"]]


def test_tripo_refuses_unriggable_models_and_unknown_outputs(api):
    handler, _ = tripo_server({}, check={"riggable": False})
    api(handler)
    tripo = model3d.Tripo({"api_key": "k"})
    with pytest.raises(model3d.Model3DError, match="无法自动绑骨"):
        asyncio.run(tripo.animate(model3d.RigSource(task_id="t"), rig_type=None, motions=["idle"]))
    handler, _ = tripo_server({"retarget_1": {"model_urls": ["a", "b", "c"]}})
    api(handler)
    with pytest.raises(model3d.Model3DError, match="无法识别"):
        asyncio.run(tripo.animate(model3d.RigSource(task_id="t"), rig_type="biped", motions=["idle", "walk"]))
    with pytest.raises(model3d.Model3DError, match="没有这些动作的预设"):
        asyncio.run(tripo.animate(model3d.RigSource(task_id="t"), rig_type="serpentine", motions=["idle"]))


LIBRARY = {"idle": [{"action_id": 7, "name": "Idle_02"}, {"action_id": 0, "name": "Idle"}],
           "walking": {"result": [{"action_id": 30, "name": "Walking"}]},
           "attack": {"data": [{"action_id": 92, "name": "Double Combo Attack"}]}}


def meshy_server(created):
    def handle(request):
        path = request.url.path
        if path == "/openapi/v1/animations/library":
            return httpx.Response(200, json=LIBRARY.get(request.url.params["search"], []))
        if request.method == "POST":
            created[path] = body(request)
            return httpx.Response(200, json={"result": {"/openapi/v1/rigging": "rig_9",
                                                        "/openapi/v1/animations": "anim_9"}[path]})
        if path == "/openapi/v1/rigging/rig_9":
            return httpx.Response(200, json={"status": "SUCCEEDED", "consumed_credits": 5,
                                             "result": {"rigged_character_glb_url": "https://cdn.example/r.glb"}})
        if path == "/openapi/v1/animations/anim_9":
            return httpx.Response(200, json={"status": "SUCCEEDED", "consumed_credits": 6,
                                             "result": {"animation_glb_url": "https://cdn.example/a.glb"}})
        if request.url.host == "cdn.example":
            return httpx.Response(200, content=GLB)
        return httpx.Response(404, json={})

    return handle


def test_meshy_resolves_library_actions_and_returns_one_multi_clip_file(api, tmp_path):
    created = {}
    calls = api(meshy_server(created))
    meshy = model3d.Meshy({"api_key": "k"})
    result = asyncio.run(meshy.animate(model3d.RigSource(task_id="ref_1"), rig_type=None,
                                       motions=["idle", "walk", "attack", "death"], height=1.4))
    assert created["/openapi/v1/rigging"] == {"height_meters": 1.4, "input_task_id": "ref_1"}
    assert created["/openapi/v1/animations"] == {"rig_task_id": "rig_9", "action_ids": [0, 30, 92]}  # 精确匹配优先
    assert [(f.data, f.motions) for f in result.files] == [(GLB, ["idle", "walk", "attack"])]
    assert result.unsupported == ["death"] and result.credits == 11 and result.task_ids == ["rig_9", "anim_9"]
    searches = [c.url.params["search"] for c in calls if c.url.path.endswith("/library")]
    assert searches == ["idle", "walking", "attack", "dying", "death", "die"]  # 命中即停，不再试后面的候选词

    glb = tmp_path / "hero.glb"
    glb.write_bytes(b"glTF")
    asyncio.run(meshy.animate(model3d.RigSource(glb=glb), rig_type="biped", motions=["idle"]))
    assert created["/openapi/v1/rigging"]["model_url"].startswith("data:")
    assert len([c for c in calls if c.url.path.endswith("/library")]) == len(searches)  # 动作 id 已缓存


def test_meshy_and_local_backends_reject_unsupported_rigs(api):
    api(meshy_server({}))
    with pytest.raises(model3d.Model3DError, match="只支持人形"):
        asyncio.run(model3d.Meshy({"api_key": "k"}).animate(model3d.RigSource(task_id="t"), rig_type="quadruped",
                                                           motions=["walk"]))
    with pytest.raises(model3d.Model3DError, match="没找到这些动作"):
        asyncio.run(model3d.Meshy({"api_key": "k"}).animate(model3d.RigSource(task_id="t"), rig_type=None,
                                                           motions=["shoot"]))
    with pytest.raises(model3d.Model3DError, match="不支持自动绑骨"):
        asyncio.run(model3d.Hunyuan3DLocal({"base_url": "http://x"}).animate(
            model3d.RigSource(task_id="t"), rig_type=None, motions=["idle"]))


def test_meshy_library_errors_are_reported_not_cached(api):
    api(lambda request: httpx.Response(401, json={"message": "Invalid API key"}))
    meshy = model3d.Meshy({"api_key": "bad"})
    with pytest.raises(model3d.Model3DError, match="HTTP 401"):
        asyncio.run(meshy.animate(model3d.RigSource(task_id="t"), rig_type=None, motions=["idle"]))
    assert "idle" not in model3d.Meshy._action_cache
