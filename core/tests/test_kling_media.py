"""Exercise Kling's documented HTTP contracts without submitting a paid task."""
import asyncio
import base64
import io
import json
from types import SimpleNamespace

import httpx
import pytest
from PIL import Image

from ruojing.providers import kling
from ruojing.providers.image import KlingImages
from test_canvas_generation import creator, node, project, submit, wait_job  # noqa: F401


def picture_bytes(fmt="PNG"):
    output = io.BytesIO()
    Image.new("RGB", (360, 480), "red").save(output, format=fmt)
    return output.getvalue()


@pytest.fixture
def remote(creator, monkeypatch):
    connection = {"base_url": "https://kling.invalid", "api_key": "fixture-kling-key"}
    state = SimpleNamespace(calls=[], kind="image", count=1, status="succeeded", submit_status=200,
                            download_status=200, processing=False)

    def handle(request):
        state.calls.append(request)
        if request.url.host == "cdn.invalid":
            assert "authorization" not in request.headers
            content = picture_bytes() if state.kind == "image" else b"\x00\x00\x00\x18ftypmp42fixture"
            return httpx.Response(state.download_status, content=content)
        assert request.url.host == "kling.invalid"
        assert request.headers["authorization"] == "Bearer fixture-kling-key"
        if request.method == "POST":
            return httpx.Response(state.submit_status, json={"code": 0, "data": {"id": "1234567", "status": "submitted"}})
        assert request.url.path == "/tasks" and dict(request.url.params) == {"task_ids": "1234567"}
        if state.processing:
            state.processing = False
            return httpx.Response(200, json={"code": 0, "data": [{"id": "1234567", "status": "processing"}]})
        outputs = [{"type": state.kind, "url": f"https://cdn.invalid/output-{i}"} for i in range(state.count)]
        task = {"id": "1234567", "status": state.status, "message": "fixture failure", "outputs": outputs}
        return httpx.Response(200, json={"code": 0, "data": [{"id": "other", "status": "failed"}, task]})

    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(handle), **kw))
    monkeypatch.setattr(kling, "asyncio", SimpleNamespace(sleep=lambda _: asyncio.sleep(0)))
    patch = {kind: {"default": "kling", "kling": connection} for kind in ("image", "video")}
    saved = creator.put("/api/settings", json=patch)
    assert saved.status_code == 200 and "fixture-kling-key" not in saved.text
    assert saved.json()["video"]["kling"]["api_key"] == "***"
    return state


def upload(creator, pid):
    response = creator.post(f"/api/projects/{pid}/uploads", json={
        "name": "reference.webp", "data": base64.b64encode(picture_bytes("WEBP")).decode("ascii")})
    assert response.status_code == 200, response.text
    return response.json()["id"]


def test_image_api_and_reference_batch(creator, remote, tmp_path):
    remote.processing = True
    pid, _ = project(creator, [])
    providers = creator.get("/api/providers").json()
    for kind in ("image", "video"):
        assert any(p["id"] == "kling" and p["configured"] for p in providers[kind])
    result = creator.post(f"/api/projects/{pid}/images", json={"prompt": "Red landscape", "size": "1536x1024"})
    assert result.status_code == 200, result.text
    asset = result.json()
    assert asset["source"] == "kling" and asset["meta"]["provider_task_id"] == "1234567"
    with Image.open(creator.app.state.services.storage.asset_path(pid, asset)) as image:
        assert image.size == (1536, 1024)
    request = remote.calls[0]
    body = json.loads(request.content)
    assert request.url.path == "/image-generation/kling-4.0"
    assert body["settings"] == {"aspect_ratio": "3:2", "n": 1}
    assert [item["type"] for item in body["contents"]] == ["prompt"]
    assert "Red landscape" in body["contents"][0]["text"]

    source_id = upload(creator, pid)
    edited = creator.post(f"/api/projects/{pid}/images", json={"prompt": "Paint a portrait", "reference_asset_id": source_id})
    assert edited.status_code == 200 and edited.json()["meta"]["reference_asset_id"] == source_id

    reference = tmp_path / "source.webp"
    reference.write_bytes(picture_bytes("WEBP"))
    remote.count = 2
    remote.calls.clear()
    adapter = KlingImages(creator.app.state.services.settings.get("image.kling"))
    batch = asyncio.run(adapter.generate("Paint a portrait", reference=reference, size="720x1280", n=2))
    body = json.loads(remote.calls[0].content)
    assert body["settings"] == {"aspect_ratio": "9:16", "n": 2}
    assert body["contents"][1]["type"] == "refer_image"
    assert base64.b64decode(body["contents"][1]["url"]).startswith(b"\x89PNG")
    assert [image.meta["provider_result_index"] for image in batch] == [0, 1]
    assert all(image.meta["provider_result_count"] == 2 for image in batch)


@pytest.mark.parametrize("first_frame", [False, True])
def test_video_reconnect_keeps_provider_after_default_changes(creator, remote, first_frame):
    remote.kind = "video"
    remote.download_status = 503
    pid, revision = project(creator, [node("target", "video", prompt="Moving clouds", seconds=12, size="720x1280")])
    endpoint = f"/api/projects/{pid}/canvas"
    if first_frame:
        doc = creator.get(endpoint).json()["doc"]
        doc["nodes"][0]["data"]["reference_asset_id"] = upload(creator, pid)
        revision = creator.put(endpoint, json={"doc": doc, "expected_revision": revision}).json()["revision"]
    started = submit(creator, pid, revision)
    assert started.status_code == 202, started.text
    before = wait_job(creator, pid, started.json()["id"])
    assert before["status"] == "interrupted" and before["resumable"], before
    request = remote.calls[0]
    body = json.loads(request.content)
    assert body["settings"]["duration"] == 12 and body["settings"]["resolution"] == "720p"
    if first_frame:
        assert request.url.path == "/image-to-video/kling-4.0"
        assert body["contents"][0] == {"type": "prompt", "text": "Moving clouds"}
        assert body["contents"][1]["type"] == "first_frame"
        with Image.open(io.BytesIO(base64.b64decode(body["contents"][1]["url"]))) as frame:
            assert frame.size == (720, 1280)
    else:
        assert request.url.path == "/text-to-video/kling-4.0" and body["prompt"] == "Moving clouds"
        assert body["settings"]["aspect_ratio"] == "9:16"
    assert creator.put("/api/settings", json={"video": {"default": "openai"}}).status_code == 200
    remote.download_status = 200
    assert creator.post(f"{endpoint}/generations/{before['id']}/resume").status_code == 202
    after = wait_job(creator, pid, before["id"])
    assert after["status"] == "completed", after
    assert after["assets"][0]["source"] == "video.kling"
    assert after["assets"][0]["meta"]["provider_task_id"] == "1234567"
    assert sum(call.method == "POST" for call in remote.calls) == 1


def test_terminal_failure_is_reported_without_downloading(creator, remote):
    remote.status = "failed"
    pid, revision = project(creator, [node("target", "image", prompt="landscape", provider="kling")])
    job = wait_job(creator, pid, submit(creator, pid, revision).json()["id"])
    assert job["status"] == "failed" and job["error_code"] == "REMOTE_TASK_FAILED"
    assert "fixture failure" in job["error"] and not job["resumable"]
    assert [request.method for request in remote.calls] == ["POST", "GET"]


@pytest.mark.parametrize("status, expected", [(401, "failed"), (504, "interrupted")])
def test_rejected_or_unconfirmed_submission(creator, remote, status, expected):
    remote.submit_status = status
    pid, revision = project(creator, [node("target", "video", prompt="Moving clouds", provider="kling")])
    job = wait_job(creator, pid, submit(creator, pid, revision).json()["id"])
    assert job["status"] == expected and not job["resumable"]
    assert [request.method for request in remote.calls] == ["POST"]
    events = [record["event"] for record in job["provider_records"]]
    assert ("provider.rejected" in events) == (status == 401)
