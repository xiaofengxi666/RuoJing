import asyncio
import json
from pathlib import Path

import httpx
import pytest

from ruojing.providers import model3d
from ruojing.modeling.gltf import write_glb
from ruojing.storage import content_revision

GLB = write_glb({"asset": {"version": "2.0"}}, None)
PNG = b"\x89PNG"


@pytest.fixture
def tripo(monkeypatch):
    """Route the provider's httpx client to a scripted handler and skip poll delays."""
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
    return model3d.Tripo({"api_key": "k"}), install


def task_handler(create_check, polls=("running", "success")):
    states = list(polls)

    def handle(request):
        path = request.url.path
        if request.method == "POST" and path == "/v3/files":
            return httpx.Response(200, json={"code": 0, "data": {"file_token": "file_abc"}})
        if request.method == "POST" and path.startswith("/v3/generation/"):
            return create_check(request)
        if request.method == "GET" and path == "/v3/tasks/task_1":
            status = states.pop(0) if len(states) > 1 else states[0]
            data = {"task_id": "task_1", "status": status}
            if status == "success":
                data["output"] = {"model_url": "https://cdn.example/model.glb"}
            return httpx.Response(200, json={"code": 0, "data": data})
        if request.method == "GET" and request.url.host == "cdn.example":
            return httpx.Response(200, content=GLB)
        return httpx.Response(404, json={"code": 404})

    return handle


def test_tripo_text_to_model_uses_v3_endpoints(tripo):
    provider, install = tripo

    def create(request):
        assert json.loads(request.content) == {"prompt": "a knight", "model": "tripo-v3.1"}
        return httpx.Response(200, json={"code": 0, "data": {"task_id": "task_1"}})

    calls = install(task_handler(create))
    from ruojing.providers.task_receipts import observe
    receipts = []
    with observe(receipts.append):
        assert asyncio.run(provider.generate(prompt="a knight")) == model3d.GeneratedModel(GLB, "task_1")
    assert [r["event"] for r in receipts] == ["provider.request", "provider.task"]
    assert receipts[1]["provider"] == "tripo" and receipts[1]["task_id"] == "task_1"
    assert receipts[1]["operation"] == "generation/text-to-model"
    assert receipts[0]["request_id"] == receipts[1]["request_id"]
    assert all(c.url.host in {"openapi.tripo3d.ai", "cdn.example"} for c in calls)
    assert [c.url.path for c in calls][:2] == ["/v3/generation/text-to-model", "/v3/tasks/task_1"]
    assert calls[0].headers["authorization"] == "Bearer k"
    assert "type" not in json.loads(calls[0].content)


def test_tripo_image_to_model_uploads_then_passes_input(tripo, tmp_path):
    provider, install = tripo
    image = tmp_path / "hero.png"
    image.write_bytes(b"\x89PNG")

    def create(request):
        assert request.url.path == "/v3/generation/image-to-model"
        assert json.loads(request.content) == {"input": "file_abc", "model": "tripo-v3.1"}
        return httpx.Response(200, json={"code": 0, "data": {"task_id": "task_1"}})

    calls = install(task_handler(create))
    assert asyncio.run(provider.generate(image=image)).data == GLB
    assert calls[0].url.path == "/v3/files" and b"hero.png" in calls[0].content


def test_tripo_image_to_model_retries_with_file_token_field(tripo, tmp_path):
    provider, install = tripo
    image = tmp_path / "hero.png"
    image.write_bytes(b"\x89PNG")
    bodies = []

    def create(request):
        body = json.loads(request.content)
        bodies.append(body)
        if "input" in body:
            return httpx.Response(400, json={"code": 2002, "message": "invalid parameter"})
        return httpx.Response(200, json={"code": 0, "data": {"task_id": "task_1"}})

    install(task_handler(create))
    assert asyncio.run(provider.generate(image=image)).data == GLB
    assert bodies == [{"input": "file_abc", "model": "tripo-v3.1"}, {"file_token": "file_abc", "model": "tripo-v3.1"}]


@pytest.mark.parametrize("status", ["failed", "banned", "cancelled"])
def test_tripo_terminal_failures_raise(tripo, status):
    provider, install = tripo
    install(task_handler(lambda r: httpx.Response(200, json={"code": 0, "data": {"task_id": "task_1"}}),
                         polls=(status,)))
    with pytest.raises(model3d.Model3DError, match=status):
        asyncio.run(provider.generate(prompt="x"))


def test_tripo_rejected_submission_and_missing_url_raise(tripo):
    provider, install = tripo
    install(task_handler(lambda r: httpx.Response(403, json={"code": 1002, "message": "insufficient credits"})))
    with pytest.raises(model3d.Model3DError, match="insufficient credits"):
        asyncio.run(provider.generate(prompt="x"))

    def no_url(request):
        if request.url.path == "/v3/tasks/task_1":
            return httpx.Response(200, json={"code": 0, "data": {"status": "success", "output": {}}})
        return httpx.Response(200, json={"code": 0, "data": {"task_id": "task_1"}})

    install(no_url)
    with pytest.raises(model3d.Model3DError, match="没有返回模型地址"):
        asyncio.run(provider.generate(prompt="x"))


def meshy_handler(created_ids):
    def handle(request):
        path = request.url.path
        if request.method == "POST":
            body = json.loads(request.content)
            created_ids.append(body.get("mode", "image"))
            return httpx.Response(200, json={"result": {"preview": "pre_1", "refine": "ref_1", "image": "img_1"}[
                body.get("mode", "image")]})
        if request.method == "GET" and path.startswith("/openapi/"):
            return httpx.Response(200, json={"status": "SUCCEEDED", "model_urls": {"glb": "https://cdn.example/m.glb"}})
        return httpx.Response(200, content=GLB)

    return handle


def test_meshy_reports_the_textured_task_id(tripo, tmp_path):
    _, install = tripo
    provider = model3d.Meshy({"api_key": "k"})
    created = []
    install(meshy_handler(created))
    # 文生 3D 的 preview 没有贴图，绑骨必须引用 refine 任务
    assert asyncio.run(provider.generate(prompt="a knight")) == model3d.GeneratedModel(GLB, "ref_1")
    assert created == ["preview", "refine"]
    image = tmp_path / "hero.png"
    image.write_bytes(PNG)
    assert asyncio.run(provider.generate(image=image)).task_id == "img_1"


def test_generate_model_records_provider_task_id(services, monkeypatch):
    svc = services([])
    pid = svc.storage.create_project("任务 id", "godot", "3d")["id"]
    svc.settings.update({"model3d": {"tripo": {"api_key": "k"}}})
    monkeypatch.setattr(svc.blender, "executable", lambda: None)

    async def fake_generate(self, *, prompt="", image=None):
        return model3d.GeneratedModel(GLB, "task_1")

    monkeypatch.setattr(model3d.Tripo, "generate", fake_generate)
    asset = asyncio.run(svc.generate_model(pid, prompt="a knight", provider="tripo"))
    assert asset["meta"]["provider_task_id"] == "task_1"
    assert asset["meta"]["provider_glb_sha256"] == content_revision(GLB)
    assert svc.storage.asset_path(pid, asset).read_bytes() == GLB

    async def local_generate(self, *, prompt="", image=None):
        return model3d.GeneratedModel(GLB)

    monkeypatch.setattr(model3d.Tripo, "generate", local_generate)
    asset = asyncio.run(svc.generate_model(pid, prompt="a knight", provider="tripo"))
    assert "provider_task_id" not in asset["meta"] and "provider_glb_sha256" not in asset["meta"]


def test_generate_model_uses_single_fast_preview_and_writes_validation(services, monkeypatch):
    svc = services([])
    pid = svc.storage.create_project("生成模型预览", "godot", "3d")["id"]
    svc.settings.update({"model3d": {"tripo": {"api_key": "k"}}})
    monkeypatch.setattr(svc.blender, "executable", lambda: "blender")
    calls = []

    async def render(operation, **arguments):
        calls.append((operation, arguments))
        if operation == "inspect":
            return {"triangles": 3, "blender_version": "5.2.0"}
        assert operation == "views"
        out_dir = Path(arguments["out_dir"])
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "perspective.png").write_bytes(PNG)
        return {"views": {"perspective": str(out_dir / "perspective.png")}}

    async def fake_generate(self, *, prompt="", image=None):
        return model3d.GeneratedModel(GLB)

    monkeypatch.setattr(svc.blender, "call", render)
    monkeypatch.setattr(model3d.Tripo, "generate", fake_generate)
    asset = asyncio.run(svc.generate_model(pid, prompt="a knight", provider="tripo"))
    assert [operation for operation, _ in calls] == ["inspect", "views"]
    assert calls[1][1]["px"] == 384 and calls[1][1]["names"] == ["perspective"]
    assert asset["preview_url"].endswith("perspective.png")
    glb_path = svc.storage.asset_path(pid, asset)
    validation = json.loads(glb_path.with_name(glb_path.stem + "_validation.json").read_text("utf-8"))
    assert validation["source"] == "generated" and validation["deterministic"] is False
    assert validation["external_assets"] == 0 and validation["errors"] == []
    assert validation["checks"]["inspect"]["status"] == "passed"
    assert validation["checks"]["preview"]["status"] == "passed"
    assert validation["checks"]["external_assets"]["status"] == "passed"
    assert validation["stats"]["blender_version"] == "5.2.0"
    assert asset["meta"]["validation_report"]["url"].endswith("_validation.json")


def test_generate_model_auto_selects_configured_provider_when_default_is_parametric(services, monkeypatch):
    svc = services([])
    pid = svc.storage.create_project("自动选择", "web", "3d")["id"]
    svc.settings.update({"model3d": {"default": "parametric", "tripo": {"api_key": "k"}}})
    monkeypatch.setattr(svc.blender, "executable", lambda: None)

    async def fake_generate(self, *, prompt="", image=None):
        return model3d.GeneratedModel(GLB)

    monkeypatch.setattr(model3d.Tripo, "generate", fake_generate)
    asset = asyncio.run(svc.generate_model(pid, prompt="a character"))
    assert asset["source"] == "tripo"


def test_generate_model_reports_missing_generative_provider(services):
    svc = services([])
    pid = svc.storage.create_project("缺少服务", "web", "3d")["id"]
    svc.settings.update({"model3d": {"hunyuan3d_local": {"base_url": ""}}})
    with pytest.raises(model3d.Model3DError, match="未配置生成式 3D 服务"):
        asyncio.run(svc.generate_model(pid, prompt="a character"))


def tripo_rig_handler(reject_task_input: bool):
    """Tripo 绑骨链路：rig-check → rig → retarget；reject 时模拟任务 id 过期（提交被拒）。"""
    submitted = []

    def handle(request):
        path = request.url.path
        if request.method == "POST" and path == "/v3/files":
            return httpx.Response(200, json={"code": 0, "data": {"file_token": "file_glb"}})
        if request.method == "POST" and path.startswith("/v3/animations/"):
            endpoint, body = path.rsplit("/", 1)[1], json.loads(request.content)
            submitted.append((endpoint, body.get("input")))
            if reject_task_input and body.get("input") == "gen_1":
                return httpx.Response(400, json={"code": 2003, "message": "task expired"})
            return httpx.Response(200, json={"code": 0, "data": {"task_id": endpoint + "_1"}})
        if request.method == "GET" and path.startswith("/v3/tasks/"):
            output = {"rig-check_1": {"riggable": True, "rig_type": "biped"},
                      "retarget_1": {"model_url": "https://cdn.example/anim.glb"}}.get(path.rsplit("/", 1)[1], {})
            return httpx.Response(200, json={"code": 0, "data": {"status": "success", "output": output}})
        if request.method == "GET" and request.url.host == "cdn.example":
            return httpx.Response(200, content=GLB)
        return httpx.Response(404, json={"code": 404})

    return handle, submitted


@pytest.mark.parametrize("reject", [False, True])
def test_tripo_rig_prefers_task_id_and_falls_back_to_upload(tripo, tmp_path, reject):
    provider, install = tripo
    handler, submitted = tripo_rig_handler(reject)
    calls = install(handler)
    glb = tmp_path / "hero.glb"
    glb.write_bytes(GLB)
    result = asyncio.run(provider.animate(model3d.RigSource("gen_1", glb), rig_type=None, motions=["idle"]))
    uploads = [c for c in calls if c.url.path == "/v3/files"]
    if reject:
        assert result.input == "upload" and len(uploads) == 1
        assert submitted == [("rig-check", "gen_1"), ("rig-check", "file_glb"), ("rig", "file_glb"),
                             ("retarget", "rig_1")]
    else:
        assert result.input == "task_id" and not uploads
        assert submitted == [("rig-check", "gen_1"), ("rig", "gen_1"), ("retarget", "rig_1")]
    assert [f.motions for f in result.files] == [["idle"]]


def test_tripo_rig_upload_failure_is_not_retried(tripo, tmp_path):
    provider, install = tripo
    handler, submitted = tripo_rig_handler(False)

    def broken(request):
        if request.url.path == "/v3/animations/rig-check":
            submitted.append(("rig-check", json.loads(request.content).get("input")))
            return httpx.Response(400, json={"code": 2003, "message": "bad model"})
        return handler(request)

    install(broken)
    glb = tmp_path / "hero.glb"
    glb.write_bytes(GLB)
    with pytest.raises(model3d.Model3DError, match="bad model"):
        asyncio.run(provider.animate(model3d.RigSource(None, glb), rig_type=None, motions=["idle"]))
    assert submitted == [("rig-check", "file_glb")]


@pytest.mark.parametrize("reject", [False, True])
def test_meshy_rig_prefers_task_id_and_falls_back_to_data_uri(tripo, tmp_path, reject):
    _, install = tripo
    provider = model3d.Meshy({"api_key": "k"})
    model3d.Meshy._action_cache.clear()
    rigging = []

    def handle(request):
        path = request.url.path
        if path == "/openapi/v1/animations/library":
            return httpx.Response(200, json=[{"action_id": 7, "name": "idle"}])
        if request.method == "POST" and path == "/openapi/v1/rigging":
            body = json.loads(request.content)
            rigging.append(body)
            if reject and "input_task_id" in body:
                return httpx.Response(404, json={"message": "Task not found"})
            return httpx.Response(202, json={"result": "rig_1"})
        if request.method == "POST" and path == "/openapi/v1/animations":
            return httpx.Response(202, json={"result": "anim_1"})
        if request.method == "GET" and path == "/openapi/v1/rigging/rig_1":
            return httpx.Response(200, json={"status": "SUCCEEDED", "consumed_credits": 5})
        if request.method == "GET" and path == "/openapi/v1/animations/anim_1":
            return httpx.Response(200, json={"status": "SUCCEEDED", "consumed_credits": 3,
                                             "result": {"animation_glb_url": "https://cdn.example/anim.glb"}})
        if request.url.host == "cdn.example":
            return httpx.Response(200, content=GLB)
        return httpx.Response(404, json={"message": "?"})

    install(handle)
    glb = tmp_path / "hero.glb"
    glb.write_bytes(GLB)
    result = asyncio.run(provider.animate(model3d.RigSource("ref_1", glb), rig_type=None, motions=["idle"]))
    assert rigging[0] == {"height_meters": 1.7, "input_task_id": "ref_1"}
    if reject:
        assert len(rigging) == 2 and result.input == "upload"
        # glb 不能被猜成 image/png 发出去
        assert rigging[1]["model_url"].startswith("data:application/octet-stream;base64,")
    else:
        assert len(rigging) == 1 and result.input == "task_id"
    assert result.credits == 8 and result.task_ids == ["rig_1", "anim_1"]
