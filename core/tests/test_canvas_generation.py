"""Isolated creation-node tests; provider adapters are fixtures and never call paid services."""
import asyncio
import base64
import json
import time

import httpx
import pytest

from conftest import FakeModel, creator_client, reply
from ruojing.canvas_generation import generation_input
from ruojing.operations import OperationError
from ruojing.providers import task_receipts, video

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC")


@pytest.fixture
def creator(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path / "isolated-creation-fixture"))
    monkeypatch.delenv("RUOJING_ORDERS_DIR", raising=False)
    with creator_client(monkeypatch) as client:
        client.app.state.services.settings.update({"llm": {"api_key": "isolated-fixture-key"}})
        yield client


def node(id, kind, **data):
    return dict(id=id, type=kind, name="测试节点 " + id, x=10, y=20, data=data)


def project(creator, nodes, edges=()):
    pid = creator.post("/api/projects", json={"name": "Isolated creation fixture", "engine": "web", "dimension": "3d"}).json()["id"]
    result = creator.put(f"/api/projects/{pid}/canvas", json={"doc": {"nodes": nodes, "edges": list(edges)}})
    assert result.status_code == 200, result.text
    return pid, result.json()["revision"]


def wait_job(creator, pid, id):
    for _ in range(150):
        jobs = creator.get(f"/api/projects/{pid}/canvas/generations").json()
        job = next((j for j in jobs if j["id"] == id), None)
        if job and job["status"] not in {"queued", "running"}:
            return job
        time.sleep(.02)
    raise AssertionError("Fixture generation did not finish")


def submit(creator, pid, revision, nid="target", request="fixture-request"):
    return creator.post(f"/api/projects/{pid}/canvas/generations", json={"node_id": nid, "request_id": request, "expected_revision": revision})


def test_four_node_types_and_workbench_settings_roundtrip(creator):
    pid, _ = project(creator, [node("text", "text", prompt="编写提示词"), node("image", "image", size="1536x1024"),
        node("video", "video", seconds=12), node("model", "model3d", mode="text", workbench={"wireframe": True, "view": "front", "exposure": 1.3})])
    doc = creator.get(f"/api/projects/{pid}/canvas").json()["doc"]
    assert [n["type"] for n in doc["nodes"]] == ["text", "image", "video", "model3d"]
    assert doc["nodes"][3]["data"]["workbench"] == dict(wireframe=True, grid=True, view="front", exposure=1.3, auto_rotate=False)
    assert all(n["data"]["candidates"] == [] and n["data"]["job_id"] is None for n in doc["nodes"])


def test_audio_generation_flows_from_text_through_rule_and_into_the_design_package(creator, monkeypatch):
    import io
    import json
    import wave
    import zipfile

    svc = creator.app.state.services
    svc.settings.update({"game_audio": {"sfx": {"provider": "custom", "base_url": "https://audio.invalid/generate"}}})
    audio_bytes = io.BytesIO()
    with wave.open(audio_bytes, "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(8000)
        output.writeframes(b"\0\0" * 800)
    generated = []

    async def generate_audio(pid, body):
        generated.append(body)
        path = svc.storage.new_asset_path(pid, "audio", ".wav", "coin_chime")
        path.write_bytes(audio_bytes.getvalue())
        return svc.storage.add_asset(pid, "audio", path, name="金币音效", source="game_audio",
                                     prompt=body.prompt, meta={"kind": body.kind})

    monkeypatch.setattr(svc, "generate_game_audio", generate_audio)
    nodes = [
        node("brief", "text", output_text="清脆短促的金币拾取提示音。"),
        node("audio", "audio", prompt="高频、愉悦、不过分刺耳", audio_kind="sfx", seconds=0.75),
        node("rule", "rule", when="玩家拾取金币", then="分数加一并播放金币音效"),
        node("game", "game", summary="收集金币", goal="达到 10 分后获胜"),
    ]
    edges = [
        {"id": "brief_audio", "from": "brief", "to": "audio", "kind": "influence"},
        {"id": "audio_rule", "from": "audio", "to": "rule", "kind": "influence"},
        {"id": "rule_game", "from": "rule", "to": "game", "kind": "influence"},
    ]
    pid, revision = project(creator, nodes, edges)

    submitted = submit(creator, pid, revision, nid="audio")
    assert submitted.status_code == 202, submitted.text
    job = wait_job(creator, pid, submitted.json()["id"])
    assert job["status"] == "completed"
    assert job["input"]["type"] == "audio"
    assert job["input"]["audio_kind"] == "sfx"
    assert job["input"]["seconds"] == 0.75
    assert job["input"]["prompt"] == "清脆短促的金币拾取提示音。\n\n高频、愉悦、不过分刺耳"
    assert generated[0].prompt == job["input"]["prompt"]
    assert generated[0].kind == "sfx" and generated[0].seconds == 0.75

    doc_url = f"/api/projects/{pid}/canvas"
    saved = creator.get(doc_url).json()
    saved["doc"]["nodes"][1]["data"].update(asset_id=job["assets"][0]["id"], candidates=[job["assets"][0]["id"]])
    updated = creator.put(doc_url, json={"doc": saved["doc"], "expected_revision": revision})
    assert updated.status_code == 200, updated.text
    packaged = creator.post(doc_url + "/design-package", json={
        "game_id": "game", "expected_revision": updated.json()["revision"],
        "node_ids": [item["id"] for item in nodes], "prompt": "制作金币收集玩法并接入音效",
    })
    assert packaged.status_code == 200, packaged.text
    with zipfile.ZipFile(io.BytesIO(packaged.content)) as archive:
        manifest = json.loads(archive.read("design.json"))
        audio_node = next(item for item in manifest["nodes"] if item["type"] == "audio")
        assert audio_node["data"] == {"asset_id": job["assets"][0]["id"], "audio_kind": "sfx"}
        assert any(edge["from"] == "audio" and edge["to"] == "rule" for edge in manifest["edges"])
        assert len(manifest["assets"]) == 1
        member = manifest["assets"][0]["file"]
        assert archive.read(member) == audio_bytes.getvalue()


def test_audio_input_only_uses_completed_text_outputs(creator):
    import base64

    from fastapi import HTTPException

    pid, _ = project(creator, [node("image", "image"), node("audio", "audio", prompt="一声清晰的叮咚")])
    doc = creator.get(f"/api/projects/{pid}/canvas").json()["doc"]
    uploaded = creator.post(f"/api/projects/{pid}/uploads", json={
        "name": "fixture.png", "data": base64.b64encode(PNG).decode(),
    })
    assert uploaded.status_code == 200, uploaded.text
    doc["nodes"][0]["data"]["asset_id"] = uploaded.json()["id"]
    doc["edges"] = [{"id": "image_audio", "from": "image", "to": "audio", "kind": "influence"}]
    with pytest.raises(HTTPException, match="音频生成接收文本"):
        generation_input(creator.app.state.services.storage, pid, doc, doc["nodes"][1])


def test_text_generation_uses_upstream_output_and_records_usage_without_changing_design(creator):
    svc = creator.app.state.services
    svc.model = FakeModel(lambda messages, tools: reply("Clearly labeled fixture story"))
    pid, revision = project(creator, [node("source", "text", output_text="参考设定：漂浮岛"), node("target", "text", prompt="写一个简短故事")],
                            [{"id": "edge", "from": "source", "to": "target", "kind": "influence"}])
    submitted = submit(creator, pid, revision)
    assert submitted.status_code == 202, submitted.text
    job = wait_job(creator, pid, submitted.json()["id"])
    assert job["status"] == "completed" and job["text"] == "Clearly labeled fixture story"
    assert len(svc.model.requests) == 1
    prompt = svc.model.requests[0]["messages"][-1]["content"]
    assert "漂浮岛" in prompt and "简短故事" in prompt
    unchanged = creator.get(f"/api/projects/{pid}/canvas").json()
    assert unchanged["revision"] == revision
    assert unchanged["doc"]["nodes"][1]["data"]["output_text"] == ""
    assert job["input"] == dict(version=1, type="text", prompt=prompt, provider="", size=None, seconds=None, mode=None, images=[])
    assert job["previous_job_id"] is None


def test_repeated_submission_and_page_reload_do_not_duplicate_generation(creator, monkeypatch):
    svc = creator.app.state.services
    svc.settings.update({"image": {"default": "openai", "openai": {"api_key": "fixture-only"}}})
    calls = []

    async def generate(pid, prompt, **kwargs):
        calls.append(prompt)
        await asyncio.sleep(.1)
        path = svc.storage.new_asset_path(pid, "image", ".png", "isolated_fixture")
        path.write_bytes(PNG)
        return [svc.storage.add_asset(pid, "image", path, name="Isolated generated fixture", source="test_fixture", meta={"fixture": True})]

    monkeypatch.setattr(svc, "generate_image", generate)
    pid, revision = project(creator, [node("target", "image", prompt="Fixture landscape")])
    first = submit(creator, pid, revision)
    assert first.status_code == 202, first.text
    second = submit(creator, pid, revision, request="another-click")
    assert second.status_code == 202 and second.json()["id"] == first.json()["id"]
    saved = creator.get(f"/api/projects/{pid}/canvas").json()["doc"]
    saved["nodes"][0]["data"]["prompt"] = "A later user edit"
    assert creator.put(f"/api/projects/{pid}/canvas", json={"doc": saved, "expected_revision": revision}).status_code == 200
    finished = wait_job(creator, pid, first.json()["id"])
    assert finished["status"] == "completed" and len(finished["assets"]) == 1
    assert submit(creator, pid, revision).json()["id"] == first.json()["id"]
    assert creator.get(f"/api/projects/{pid}/canvas/generations").json()[0]["id"] == first.json()["id"]
    assert len(calls) == 1
    assert creator.get(f"/api/projects/{pid}/canvas").json()["doc"]["nodes"][0]["data"]["prompt"] == "A later user edit"
    assert finished["input"]["prompt"] == "Fixture landscape"
    asset = creator.get(f"/api/projects/{pid}/assets").json()[0]
    assert asset["meta"]["canvas_generation_input"] == finished["input"]
    assert asset["meta"]["canvas_generation_job_id"] == finished["id"]
    assert asset["meta"]["fixture"] is True


def test_regeneration_records_previous_job_and_roundtrips_text_provenance(creator):
    svc = creator.app.state.services
    svc.model = FakeModel(lambda messages, tools: reply("Isolated result"))
    pid, revision = project(creator, [node("target", "text", prompt="First isolated prompt")])
    first = wait_job(creator, pid, submit(creator, pid, revision).json()["id"])
    doc = creator.get(f"/api/projects/{pid}/canvas").json()["doc"]
    doc["nodes"][0]["data"].update(job_id=first["id"], applied_job_id=first["id"], output_text=first["text"],
                                 result_input=first["input"], prompt="Second isolated prompt")
    saved = creator.put(f"/api/projects/{pid}/canvas", json={"doc": doc, "expected_revision": revision})
    assert saved.status_code == 200, saved.text
    second = wait_job(creator, pid, submit(creator, pid, saved.json()["revision"], request="regeneration").json()["id"])
    assert second["previous_job_id"] == first["id"]
    assert second["input"]["prompt"] == "Second isolated prompt"
    # Simulate a refresh before the client saves the new job ID: the persisted
    # canvas still names the old job, and the new record supplies its lineage.
    unchanged = creator.get(f"/api/projects/{pid}/canvas").json()["doc"]["nodes"][0]["data"]
    assert unchanged["job_id"] == first["id"]
    assert unchanged["result_input"] == first["input"]
    assert creator.get(f"/api/projects/{pid}/canvas/generations").json()[0]["id"] == second["id"]


def test_model_generation_receives_linked_project_image(creator, monkeypatch):
    svc = creator.app.state.services
    svc.settings.update({"model3d": {"default": "tripo", "tripo": {"api_key": "fixture-only"}}})
    pid, revision = project(creator, [node("source", "image"), node("target", "model3d", prompt="Fixture character")],
                            [{"id": "e", "from": "source", "to": "target", "kind": "influence"}])
    uploaded = creator.post(f"/api/projects/{pid}/uploads", json={"name": "isolated-reference.png", "data": base64.b64encode(PNG).decode()}).json()
    doc = creator.get(f"/api/projects/{pid}/canvas").json()["doc"]
    doc["nodes"][0]["data"]["asset_id"] = uploaded["id"]
    revision = creator.put(f"/api/projects/{pid}/canvas", json={"doc": doc, "expected_revision": revision}).json()["revision"]
    calls = []

    async def generate(pid, **kwargs):
        calls.append(kwargs)
        # Asset storage fixture only; rendering is separately exercised with a real GLB in browser acceptance.
        path = svc.storage.new_asset_path(pid, "model", ".glb", "isolated_metadata_fixture")
        path.write_bytes(b"isolated metadata fixture, not a renderable model")
        return svc.storage.add_asset(pid, "model", path, name="Isolated model metadata", source="test_fixture")

    monkeypatch.setattr(svc, "generate_model", generate)
    submitted = submit(creator, pid, revision)
    job = wait_job(creator, pid, submitted.json()["id"])
    assert job["status"] == "completed"
    assert calls[0]["image_asset_id"] == uploaded["id"] and calls[0]["provider"] == "tripo"
    assert job["assets"][0]["kind"] == "model"
    assert job["input"]["images"] == [uploaded["id"]]
    assert job["input"]["mode"] == "image"
    assert job["input"]["provider"] == ""
    assert svc.storage.get_asset(pid, job["assets"][0]["id"])["meta"]["canvas_generation_input"] == job["input"]


@pytest.mark.parametrize("kind,mode", [("model3d", "text"), ("model3d", "image"), ("video", None)])
def test_selected_reference_or_text_mode_ignores_unfinished_image_connections(creator, kind, mode):
    data = {"prompt": "Isolated reference-selection fixture"}
    if mode:
        data["mode"] = mode
    pid, _ = project(creator, [node("source", "image"), node("target", kind, **data)],
                     [{"id": "e", "from": "source", "to": "target", "kind": "influence"}])
    doc = creator.get(f"/api/projects/{pid}/canvas").json()["doc"]
    expected_images = []
    if mode != "text":
        uploaded = creator.post(f"/api/projects/{pid}/uploads", json={"name": "explicit-fixture-reference.png", "data": base64.b64encode(PNG).decode()}).json()
        doc["nodes"][1]["data"]["reference_asset_id"] = uploaded["id"]
        expected_images = [uploaded["id"]]
    snapshot = generation_input(creator.app.state.services.storage, pid, doc, doc["nodes"][1])
    assert snapshot["images"] == expected_images
    assert snapshot["prompt"] == data["prompt"]


def test_missing_upstream_output_and_unconfigured_service_do_not_create_jobs(creator):
    pid, revision = project(creator, [node("source", "text"), node("target", "image", prompt="fixture")],
                            [{"id": "e", "from": "source", "to": "target"}])
    result = submit(creator, pid, revision)
    assert result.status_code == 400 and "上游文本" in result.text
    assert creator.get(f"/api/projects/{pid}/canvas/generations").json() == []
    video_pid, video_revision = project(creator, [node("target", "video", prompt="A fixture camera movement")])
    result = submit(creator, video_pid, video_revision)
    assert result.status_code == 400 and "视频生成" in result.text
    assert creator.get(f"/api/projects/{video_pid}/canvas/generations").json() == []


def test_interrupted_job_is_reported_without_resubmitting(creator):
    pid, revision = project(creator, [node("target", "text", prompt="fixture")])
    manager = creator.app.state.canvas_generations
    manager._save(pid, dict(id="gen_fixture-request", node_id="target", type="text", status="running", created_at="2026-11-04T00:00:00Z", assets=[], text="", error=""))
    jobs = creator.get(f"/api/projects/{pid}/canvas/generations").json()
    assert jobs[0]["status"] == "interrupted"
    assert submit(creator, pid, revision).json()["status"] == "interrupted"
    assert not manager.running


def test_generation_nodes_do_not_become_game_modification_tasks(creator):
    pid, revision = project(creator, [node("text", "text", prompt="fixture"), node("rule", "rule", when="开始", then="显示标题")])
    plan = creator.post(f"/api/projects/{pid}/canvas/compile", json={"expected_revision": revision})
    assert plan.status_code == 200, plan.text
    assert plan.json()["node_ids"] == ["rule"]


@pytest.mark.parametrize("with_reference", [False, True])
def test_video_adapter_submits_polls_and_downloads_without_live_network(monkeypatch, tmp_path, with_reference):
    calls = []
    fixture_bytes = b"\x00\x00\x00\x18ftypmp42isolated-container-header-fixture"

    def response(request):
        calls.append(request)
        if request.method == "POST":
            assert request.headers["content-type"].startswith("multipart/form-data;")
            assert b"Fixture video" in request.content
            assert (b"input_reference" in request.content) == with_reference
            return httpx.Response(200, json={"id": "video_fixture", "status": "queued"})
        if request.url.path.endswith("/content"):
            return httpx.Response(200, content=fixture_bytes, headers={"content-type": "video/mp4"})
        return httpx.Response(200, json={"id": "video_fixture", "status": "completed"})

    original = httpx.AsyncClient
    monkeypatch.setattr(video.httpx, "AsyncClient", lambda **kwargs: original(transport=httpx.MockTransport(response), **kwargs))
    async def tick(_):
        return None
    monkeypatch.setattr(video.asyncio, "sleep", tick)
    image = tmp_path / "isolated-reference.png"
    image.write_bytes(PNG)
    content, suffix, task_id = asyncio.run(video.generate({"base_url": "https://fixture.invalid/v1", "api_key": "fixture-only", "model": "fixture-video-model"}, "Fixture video", size="1280x720", seconds=8, image=image if with_reference else None))
    assert content == fixture_bytes and suffix == ".mp4" and task_id == "video_fixture"
    assert [r.method for r in calls] == ["POST", "GET", "GET"]


def test_pixverse_recovers_https_first_frame_after_session_renewal(monkeypatch):
    config = {"base_url": "https://gateway.invalid/v1/media", "api_key": "first-session",
              "account": "fixture-account", "model": "v6"}
    options = {"size": "1280x720", "seconds": 4, "provider": "pixverse",
               "reference_url": "https://images.invalid/frame.jpg"}
    calls, records = [], []
    mp4 = bytes(4) + b"ftypmp42"

    def respond(request):
        calls.append(request.method)
        if request.url.host == "cdn.invalid":
            assert "authorization" not in request.headers
            return httpx.Response(200, content=mp4)
        assert request.headers["authorization"] == "Bearer " + config["api_key"]
        if request.method == "POST":
            body = json.loads(request.content)
            assert (body["model"], body["image"]) == ("pixverse/pixverse-v6-it2v", options["reference_url"])
            return httpx.Response(200, json={"task_id": "fixture-task"})
        assert request.url.path.endswith("/generations/fixture-task")
        if len(calls) == 2:
            raise asyncio.CancelledError
        return httpx.Response(200, json={"status": "succeeded", "url": "https://cdn.invalid/file.mp4"})

    original = httpx.AsyncClient
    monkeypatch.setattr(video.httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(respond), **kw))
    with task_receipts.observe(records.append), pytest.raises(asyncio.CancelledError):
        asyncio.run(video.generate(config, "fixture", **options))
    assert task_receipts.reconnectable(records, kind="video") and records[0]["mode"] == "image"
    config["api_key"] = "renewed-session"
    with task_receipts.observe(records.append, history=records, reconnect=True):
        with pytest.raises(OperationError, match="不一致"):
            asyncio.run(video.generate(config, "fixture", **{**options, "reference_url": "https://images.invalid/changed.jpg"}))
        result = asyncio.run(video.generate(config, "fixture", **options))
    assert calls == ["POST", "GET", "GET", "GET"]
    assert result == (mp4, ".mp4", "fixture-task")
