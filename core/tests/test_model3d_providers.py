import asyncio
import json

import httpx
import pytest

from ruojing.providers import model3d

GLB = b"glTF\x02\x00\x00\x00fake"
PNG = bytes([0x89]) + b"PNG"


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
    assert asyncio.run(provider.generate(prompt="a knight")) == model3d.GeneratedModel(GLB, "task_1")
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
    assert svc.storage.asset_path(pid, asset).read_bytes() == GLB

    async def local_generate(self, *, prompt="", image=None):
        return model3d.GeneratedModel(GLB)

    monkeypatch.setattr(model3d.Tripo, "generate", local_generate)
    asset = asyncio.run(svc.generate_model(pid, prompt="a knight", provider="tripo"))
    assert "provider_task_id" not in asset["meta"]
