"""Offline recovery contracts with isolated storage and explicitly synthetic HTTP tasks."""
import asyncio
import copy
import json
from types import SimpleNamespace

import httpx
import pytest

from conftest import FakeModel, call, reply, tool_results
from test_canvas_generation import creator, PNG, node, project, submit, wait_job  # noqa: F401
from test_canvas_reliability import resume
from test_canvas_workflows import start, wait_workflow
from ruojing.canvas_generation import CanvasGenerationJobs
from ruojing.canvas_workflows import CanvasWorkflows
from ruojing.operations import OperationError
from ruojing.providers import image
from ruojing.providers.task_receipts import observe, reconnectable
from ruojing.runtime.rollout import JournalError, SessionJournal
from ruojing.runtime.team import Team

SECRET = "synthetic-image-key-only"


@pytest.fixture
def remote_image(monkeypatch):
    state = SimpleNamespace(provider="dashscope", fault=None, calls=[], count=1, reverse_outputs=False)

    def handle(request):
        state.calls.append(request)
        if request.method == "POST":
            if state.fault == "lost_response":
                raise httpx.ReadTimeout("Synthetic lost response", request=request)
            if state.fault in {"submit_503", "rejected"}:
                return httpx.Response(503 if state.fault == "submit_503" else 400, json={})
            if state.provider == "openai":
                return httpx.Response(200, json={"data": [{"url": "https://fixture.invalid/result/0.png"}]})
            if state.fault == "missing_receipt":
                return httpx.Response(200, json={})
            if state.provider == "dashscope":
                return httpx.Response(200, json={"output": {"task_id": "synthetic_image"}})
            return httpx.Response(200, json={"prompt_id": "synthetic_image"})
        if "/result/" in request.url.path or request.url.path == "/view":
            if state.fault == "download":
                return httpx.Response(503)
            name = request.url.params.get("filename") or request.url.path.rsplit("/", 1)[-1]
            index = int(name.rsplit("-", 1)[-1].split(".")[0])
            return httpx.Response(200, content=PNG + (bytes([index]) if index else b""),
                                  headers={"content-type": "image/png"})
        if state.fault == "poll":
            return httpx.Response(503)
        if state.provider == "dashscope":
            status = {"terminal": "FAILED", "unknown": "UNKNOWN"}.get(state.fault, "SUCCEEDED")
            return httpx.Response(200, json={"output": {"task_status": status,
                "results": [{"url": f"https://fixture.invalid/result/{i}.png"} for i in range(state.count)]}})
        indices = list(range(state.count))
        if state.reverse_outputs:
            indices.reverse()
        entry = {"status": {"status_str": "error" if state.fault == "terminal" else "success", "completed": True},
                 "outputs": {str(i): {"images": [{"filename": f"synthetic-{i}.png"}]} for i in indices}}
        return httpx.Response(200, json={"synthetic_image": entry})

    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(handle), **kw))

    async def tick(_):
        await asyncio.sleep(0)

    monkeypatch.setattr(image, "asyncio", SimpleNamespace(sleep=tick))

    def setup(provider, svc=None):
        state.provider = provider
        config = {"base_url": "https://fixture.invalid"}
        config.update({"checkpoint": "synthetic-checkpoint", "workflow_path": ""} if provider == "comfyui"
                      else {"api_key": SECRET, "model": "synthetic-image"})
        if svc:
            svc.settings.update({"image": {"default": provider, provider: config}})
        return state, image.PROVIDERS[provider](config)

    return setup


def invoke(backend, records, *, reconnect=False, **kwargs):
    with observe(records.append, history=records, reconnect=reconnect):
        return asyncio.run(backend.generate(**{"prompt": "synthetic landscape", **kwargs}))


def posts(state):
    return [r for r in state.calls if r.method == "POST"]


@pytest.mark.parametrize("provider", ["dashscope", "comfyui"])
@pytest.mark.parametrize("fault", ["poll", "download"])
def test_adapter_reconnects_accepted_image_without_resubmission(remote_image, provider, fault):
    server, backend = remote_image(provider)
    server.fault = fault
    records = []
    with pytest.raises(httpx.HTTPStatusError) as error:
        invoke(backend, records)
    assert error.value.uncertain and reconnectable(records, kind="image")
    assert not reconnectable(records, kind="model3d") and not reconnectable(records, kind="video")
    assert SECRET not in json.dumps(records)
    original = copy.deepcopy(records)
    server.fault = None
    result = invoke(backend, records, reconnect=True)
    assert len(result) == 1 and result[0].data == PNG
    assert result[0].meta["provider_task_id"] == "synthetic_image"
    assert records == original and len(posts(server)) == 1


@pytest.mark.parametrize("provider", ["dashscope", "comfyui", "openai"])
@pytest.mark.parametrize("fault", ["lost_response", "submit_503", "rejected"])
def test_submission_certainty_controls_reconnect(remote_image, provider, fault):
    server, backend = remote_image(provider)
    server.fault = fault
    records = []
    with pytest.raises((httpx.HTTPError, image.ImageError)) as error:
        invoke(backend, records)
    assert bool(getattr(error.value, "uncertain", False)) == (fault != "rejected")
    assert not reconnectable(records, kind="image")
    if fault != "rejected":
        with pytest.raises(OperationError, match="输入或服务商配置"):
            invoke(backend, records, reconnect=True)
        assert len(posts(server)) == 1


@pytest.mark.parametrize("provider", ["dashscope", "comfyui"])
def test_terminal_failure_is_definite_but_missing_receipt_is_unknown(remote_image, provider):
    server, backend = remote_image(provider)
    server.fault = "terminal"
    with pytest.raises(image.ImageError) as error:
        invoke(backend, [])
    assert error.value.error_code == "REMOTE_TASK_FAILED" and not error.value.uncertain
    server.fault = "missing_receipt"
    records = []
    with pytest.raises(image.ImageError) as error:
        invoke(backend, records)
    assert error.value.uncertain and not reconnectable(records)


def test_dashscope_unknown_preserves_recovery(remote_image):
    server, backend = remote_image("dashscope")
    server.fault = "unknown"
    records = []
    with pytest.raises(image.ImageError) as error:
        invoke(backend, records)
    assert error.value.error_code == "REMOTE_TASK_UNKNOWN" and error.value.uncertain
    server.fault = None
    assert invoke(backend, records, reconnect=True)[0].data == PNG
    assert len(posts(server)) == 1


@pytest.mark.parametrize("provider", ["dashscope", "comfyui"])
@pytest.mark.parametrize("change", ["prompt", "size", "n", "config"])
def test_changed_recipe_stops_before_network(remote_image, provider, change):
    server, backend = remote_image(provider)
    records = []
    invoke(backend, records)
    before = len(server.calls)
    kwargs = {"prompt": "changed synthetic prompt"} if change == "prompt" else {change: 2 if change == "n" else "512x512"}
    if change == "config":
        backend.config["checkpoint" if provider == "comfyui" else "model"] = "changed-synthetic-model"
        kwargs = {}
    with pytest.raises(OperationError) as error:
        invoke(backend, records, reconnect=True, **kwargs)
    assert error.value.error_code == "REMOTE_RECOVERY_MISMATCH"
    assert error.value.uncertain and len(server.calls) == before


def test_comfyui_batch_is_bound_to_the_original_task(remote_image, monkeypatch):
    server, backend = remote_image("comfyui")
    server.count = 3
    records = []
    assert len(invoke(backend, records, n=3)) == 3
    graph = json.loads(posts(server)[0].content)["prompt"]
    assert graph["5"]["inputs"]["batch_size"] == 3

    def no_new_workflow(*args, **kwargs):
        raise AssertionError("Recovery must not regenerate seed or workflow")

    monkeypatch.setattr(backend, "_workflow", no_new_workflow)
    assert len(invoke(backend, records, reconnect=True, n=3)) == 3
    assert len(posts(server)) == 1


def test_custom_comfyui_workflow_content_change_blocks_recovery(remote_image, tmp_path):
    server, backend = remote_image("comfyui")
    template = tmp_path / "synthetic-workflow.json"
    original = json.dumps({"synthetic": {"inputs": {"text": "{{prompt}}", "count": "{{n}}", "seed": "{{seed}}"}}})
    template.write_text(original, encoding="utf-8")
    backend.config["workflow_path"] = str(template)
    records = []
    invoke(backend, records, n=2)
    assert json.loads(posts(server)[0].content)["prompt"]["synthetic"]["inputs"]["count"] == 2
    before = len(server.calls)
    template.write_text(original.replace("synthetic", "changed"), encoding="utf-8")
    with pytest.raises(OperationError) as error:
        invoke(backend, records, reconnect=True, n=2)
    assert error.value.error_code == "REMOTE_RECOVERY_MISMATCH" and len(server.calls) == before
    template.write_text(original, encoding="utf-8")
    invoke(backend, records, reconnect=True, n=2)
    assert len(posts(server)) == 1


@pytest.mark.parametrize("provider", ["dashscope", "comfyui"])
def test_canvas_restart_reconnects_original_image_despite_later_edits(creator, remote_image, provider):
    svc = creator.app.state.services
    server, _ = remote_image(provider, svc)
    server.fault = "poll"
    pid, revision = project(creator, [node("target", "image", prompt="Synthetic original prompt")])
    first = wait_job(creator, pid, submit(creator, pid, revision).json()["id"])
    assert first["status"] == "interrupted" and first["resumable"]
    creator.app.state.canvas_generations = CanvasGenerationJobs(svc)
    creator.app.state.canvas_workflows = CanvasWorkflows(svc, creator.app.state.canvas_generations)
    doc = creator.get(f"/api/projects/{pid}/canvas").json()["doc"]
    doc["nodes"][0]["data"]["prompt"] = "Later user edit"
    assert creator.put(f"/api/projects/{pid}/canvas", json={"doc": doc, "expected_revision": revision}).status_code == 200
    svc.settings.update({"image": {"default": "openai"}})
    server.fault = None
    assert resume(creator, pid, first["id"]).status_code == 202
    assert resume(creator, pid, first["id"]).status_code == 202
    final = wait_job(creator, pid, first["id"])
    assert final["status"] == "completed", final
    assert final["input"] == first["input"] and len(final["assets"]) == 1
    assert final["assets"][0]["source"] == provider and len(posts(server)) == 1


@pytest.mark.parametrize("provider", ["dashscope", "comfyui"])
def test_workflow_reuses_completed_sibling_and_original_image_provider(creator, remote_image, provider):
    svc = creator.app.state.services
    server, _ = remote_image(provider, svc)
    server.fault = "poll"
    svc.model = FakeModel(lambda *_: reply("Synthetic independent text"))
    pid, revision = project(creator, [node("text", "text", prompt="Synthetic text"), node("image", "image", prompt="Synthetic image")])
    wid = start(creator, pid, revision, ["text", "image"]).json()["id"]
    first = wait_workflow(creator, pid, wid)
    assert first["uncertain"] and not first["requires_retry_confirmation"]
    image_job = first["nodes"][1]["job_id"]
    svc.settings.update({"image": {"default": "openai"}})
    server.fault = None
    assert creator.post(f"/api/projects/{pid}/canvas/workflows/{wid}/retry", json={"request_id": "synthetic-reconnect"}).status_code == 202
    final = wait_workflow(creator, pid, wid)
    assert final["status"] == "completed", final
    assert final["nodes"][1]["job_id"] == image_job
    assert len(svc.model.requests) == 1 and len(posts(server)) == 1


@pytest.mark.parametrize("provider", ["dashscope", "comfyui"])
@pytest.mark.parametrize("interruption", ["poll", "completion_commit"])
def test_agent_restart_reconnects_or_reuses_committed_batch(services, monkeypatch, remote_image, provider, interruption):
    svc = services(lambda m, t: reply("synthetic done") if tool_results(m)
                   else reply("", call("generate_image", prompt="synthetic image", count=2)))
    pid = svc.storage.create_project("Synthetic image recovery", "web", "2d")["id"]
    server, _ = remote_image(provider, svc)
    server.count = 2
    append = SessionJournal.append

    def interrupted(self, kind, data):
        if kind == "tool.completed" and data.get("call", {}).get("name") == "generate_image":
            raise JournalError("Synthetic interruption before completion commit")
        return append(self, kind, data)

    async def main():
        if interruption == "poll":
            server.fault = "poll"
        else:
            monkeypatch.setattr(SessionJournal, "append", interrupted)
        team = Team(svc)
        run = team.start(pid, "generate synthetic image", "expert", "artist")
        await team.active[run["id"]]
        assert run["status"] == "interrupted", run.get("error")
        assert run["pending_calls"][0]["resumable"]
        before = len(server.calls)
        previous_ids = {asset["id"] for asset in svc.storage.list_assets(pid)}
        server.fault = None
        monkeypatch.setattr(SessionJournal, "append", append)
        svc.settings.update({"image": {"default": "openai"}})
        restored = Team(svc)
        restored.resume(run["id"])
        await restored.active[run["id"]]
        assert restored.get(run["id"])["status"] == "completed", restored.get(run["id"]).get("error")
        assets = svc.storage.list_assets(pid)
        assert len(assets) == 2 and len(posts(server)) == 1
        if interruption == "completion_commit":
            assert {a["id"] for a in assets} == previous_ids and len(server.calls) == before

    asyncio.run(main())


@pytest.mark.parametrize("provider", ["dashscope", "comfyui"])
def test_partial_batch_save_reuses_only_valid_committed_results(services, remote_image, monkeypatch, provider):
    svc = services(lambda *_: reply("synthetic"))
    pid = svc.storage.create_project("Synthetic partial batch", "web", "2d")["id"]
    server, _ = remote_image(provider, svc)
    server.count = 2
    add = svc.storage.add_asset
    saved = []

    def save_first_only(*args, **kwargs):
        if saved:
            raise OSError("Synthetic local save interruption")
        saved.append(add(*args, **kwargs))
        return saved[0]

    records = []
    monkeypatch.setattr(svc.storage, "add_asset", save_first_only)
    with observe(records.append), pytest.raises(OSError) as error:
        asyncio.run(svc.generate_image(pid, "synthetic batch", n=2))
    assert error.value.uncertain and reconnectable(records)
    assert len(svc.storage.list_assets(pid)) == 1
    before = len(server.calls)
    server.reverse_outputs = True
    monkeypatch.setattr(svc.storage, "add_asset", add)
    with observe(records.append, history=records, reconnect=True):
        assets = asyncio.run(svc.generate_image(pid, "synthetic batch", n=2))
    assert len(assets) == len(svc.storage.list_assets(pid)) == 2
    assert assets[0]["id"] == saved[0]["id"]
    assert len(posts(server)) == 1 and len(server.calls) > before
    before = len(server.calls)
    with observe(records.append, history=records, reconnect=True):
        assert asyncio.run(svc.generate_image(pid, "synthetic batch", n=2)) == assets
    assert len(server.calls) == before
    svc.storage.asset_path(pid, assets[1]).write_bytes(b"explicitly modified synthetic image")
    with observe(records.append, history=records, reconnect=True):
        repaired = asyncio.run(svc.generate_image(pid, "synthetic batch", n=2))
    assert repaired[0]["id"] == saved[0]["id"] and repaired[1]["id"] != assets[1]["id"]
    assert svc.storage.asset_path(pid, repaired[1]).read_bytes() == PNG + b"\x01"
    assert len(posts(server)) == 1 and len(svc.storage.list_assets(pid)) == 3


def test_sync_openai_download_failure_is_unknown_and_requires_confirmation(creator, remote_image):
    server, _ = remote_image("openai", creator.app.state.services)
    server.fault = "download"
    pid, revision = project(creator, [node("target", "image", prompt="Synthetic synchronous image")])
    first = wait_job(creator, pid, submit(creator, pid, revision).json()["id"])
    assert first["status"] == "interrupted" and not first["resumable"]
    assert resume(creator, pid, first["id"]).status_code == 409
    assert submit(creator, pid, revision, request="unconfirmed-retry").status_code == 409
    assert len(posts(server)) == 1


@pytest.mark.parametrize("provider", ["dashscope", "comfyui", "openai"])
def test_direct_call_retains_submission_uncertainty_on_local_save_failure(services, remote_image, monkeypatch, provider):
    svc = services(lambda *_: reply("synthetic"))
    pid = svc.storage.create_project("Synthetic direct generation", "web", "2d")["id"]
    server, _ = remote_image(provider, svc)

    def fail_save(*args, **kwargs):
        raise OSError("Synthetic local save failure")

    monkeypatch.setattr(svc.storage, "add_asset", fail_save)
    with pytest.raises(OSError) as error:
        asyncio.run(svc.generate_image(pid, "synthetic image"))
    assert error.value.uncertain and len(posts(server)) == 1
    last = svc.operations.view(f"image.{provider}", svc.settings.get(f"image.{provider}"), remote=True)["last_execution"]
    assert last["uncertain"] and not last["artifacts"]
