"""Reliability contracts using isolated synthetic tasks and a local HTTP transport."""
import asyncio
from types import SimpleNamespace

import httpx
import pytest

from conftest import FakeModel, reply
from test_canvas_generation import creator, node, project, submit, wait_job  # noqa: F401
from test_canvas_workflows import configure, start, wait_workflow
from test_remote_recovery import remote, SECRET  # noqa: F401
from ruojing.canvas_generation import CanvasGenerationJobs
from ruojing.canvas_workflows import CanvasWorkflows, RetryIn
from ruojing.providers import video
from ruojing.usage import UsageLedger


@pytest.fixture
def remote_video(creator, monkeypatch):
    svc = creator.app.state.services
    svc.settings.update({"video": {"openai": {"base_url": "https://fixture.invalid/v1",
                         "api_key": "synthetic-only-key", "model": "synthetic-video"}}})
    state = {"fault": "poll", "calls": []}

    def response(request):
        state["calls"].append(request)
        if request.method == "POST":
            if state["fault"] == "submission":
                raise httpx.ReadTimeout("Synthetic lost submission response", request=request)
            if state["fault"] == "rejected":
                return httpx.Response(400, json={"error": "Synthetic rejection"})
            return httpx.Response(200, json={"id": "synthetic_video", "status": "queued"})
        if request.url.path.endswith("/content"):
            if state["fault"] == "download":
                return httpx.Response(503)
            return httpx.Response(200, content=b"\x00\x00\x00\x18ftypmp42synthetic-video-fixture")
        if state["fault"] == "poll":
            return httpx.Response(503)
        return httpx.Response(200, json={"id": "synthetic_video", "status": "failed" if state["fault"] == "terminal" else "completed"})

    original = httpx.AsyncClient
    monkeypatch.setattr(video.httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(response), **kw))

    async def tick(_):
        await asyncio.sleep(0)

    # Change this adapter's delay only, leaving application scheduling intact.
    monkeypatch.setattr(video, "asyncio", SimpleNamespace(sleep=tick))
    return state


def resume(client, pid, job_id):
    return client.post(f"/api/projects/{pid}/canvas/generations/{job_id}/resume")


@pytest.mark.parametrize("fault", ["poll", "download"])
def test_accepted_video_survives_restart_and_repeated_resume_without_new_submission(creator, remote_video, fault):
    remote_video["fault"] = fault
    pid, revision = project(creator, [node("target", "video", prompt="Synthetic original prompt")])
    first = wait_job(creator, pid, submit(creator, pid, revision).json()["id"])
    assert first["status"] == "interrupted" and first["resumable"]
    assert [r["event"] for r in first["provider_records"]] == ["provider.request", "provider.task"]
    assert first["provider_records"][-1]["task_id"] == "synthetic_video"
    svc = creator.app.state.services
    record = svc.storage.project_dir(pid) / "canvas-generations" / f"{first['id']}.json"
    assert "synthetic-only-key" not in record.read_text("utf-8")
    creator.app.state.canvas_generations = CanvasGenerationJobs(svc)
    creator.app.state.canvas_workflows = CanvasWorkflows(svc, creator.app.state.canvas_generations)
    doc = creator.get(f"/api/projects/{pid}/canvas").json()["doc"]
    doc["nodes"][0]["data"]["prompt"] = "A later unscheduled edit"
    assert creator.put(f"/api/projects/{pid}/canvas", json={"doc": doc, "expected_revision": revision}).status_code == 200
    remote_video["fault"] = None
    assert resume(creator, pid, first["id"]).status_code == 202
    assert resume(creator, pid, first["id"]).status_code == 202
    final = wait_job(creator, pid, first["id"])
    assert final["status"] == "completed" and len(final["assets"]) == 1
    assert final["version"] > first["version"] and not final["resumable"]
    assert final["input"] == first["input"]
    assert final["provider_records"] == first["provider_records"]
    assert resume(creator, pid, first["id"]).json()["status"] == "completed"
    assert sum(r.method == "POST" for r in remote_video["calls"]) == 1


def test_video_committed_before_provenance_failure_is_reused_on_restart(creator, remote_video, monkeypatch):
    remote_video["fault"] = None
    svc = creator.app.state.services
    update = svc.storage.update_asset_meta

    def interrupted(*args, **kwargs):
        raise OSError("Synthetic provenance write interruption after asset commit")

    monkeypatch.setattr(svc.storage, "update_asset_meta", interrupted)
    pid, revision = project(creator, [node("target", "video", prompt="Synthetic video")])
    first = wait_job(creator, pid, submit(creator, pid, revision).json()["id"])
    assert first["status"] == "interrupted" and first["resumable"]
    asset_id = svc.storage.list_assets(pid)[0]["id"]
    before = len(remote_video["calls"])
    monkeypatch.setattr(svc.storage, "update_asset_meta", update)
    creator.app.state.canvas_generations = CanvasGenerationJobs(svc)
    creator.app.state.canvas_workflows = CanvasWorkflows(svc, creator.app.state.canvas_generations)
    assert resume(creator, pid, first["id"]).status_code == 202
    final = wait_job(creator, pid, first["id"])
    assert final["status"] == "completed" and final["assets"][0]["id"] == asset_id
    assert final["assets"][0]["meta"]["canvas_generation_job_id"] == first["id"]
    assert len(svc.storage.list_assets(pid)) == 1 and len(remote_video["calls"]) == before


def test_lost_submission_requires_exact_acknowledgement_and_preflights_entire_workflow(creator, remote_video):
    remote_video["fault"] = "submission"
    svc = creator.app.state.services
    svc.model = FakeModel(lambda *_: reply("Synthetic independent result"))
    pid, revision = project(creator, [node("target", "video", prompt="Synthetic video"), node("text", "text", prompt="Synthetic text")])
    first = wait_job(creator, pid, submit(creator, pid, revision).json()["id"])
    assert first["status"] == "interrupted" and not first["resumable"]
    assert resume(creator, pid, first["id"]).status_code == 409
    assert submit(creator, pid, revision, request="fresh").status_code == 409
    assert start(creator, pid, revision, ["text", "target"]).status_code == 400
    assert not svc.model.requests
    body = {"node_id": "target", "request_id": "fresh", "expected_revision": revision,
            "acknowledge_job_id": "gen_wrong_attempt"}
    endpoint = f"/api/projects/{pid}/canvas/generations"
    assert creator.post(endpoint, json=body).status_code == 409
    remote_video["fault"] = None
    body["acknowledge_job_id"] = first["id"]
    second = creator.post(endpoint, json=body)
    assert second.status_code == 202, second.text
    assert wait_job(creator, pid, second.json()["id"])["status"] == "completed"
    assert creator.post(endpoint, json=body).json()["id"] == second.json()["id"]
    assert sum(r.method == "POST" for r in remote_video["calls"]) == 2


def test_configuration_mismatch_stops_reconnect_before_network_and_restoring_it_recovers(creator, remote_video):
    pid, revision = project(creator, [node("target", "video", prompt="Synthetic video")])
    first = wait_job(creator, pid, submit(creator, pid, revision).json()["id"])
    before = len(remote_video["calls"])
    svc = creator.app.state.services
    svc.settings.update({"video": {"openai": {"model": "changed-synthetic-model"}}})
    assert resume(creator, pid, first["id"]).status_code == 202
    blocked = wait_job(creator, pid, first["id"])
    assert blocked["status"] == "interrupted" and blocked["resumable"]
    assert blocked["error_code"] == "REMOTE_RECOVERY_MISMATCH"
    assert len(remote_video["calls"]) == before
    svc.settings.update({"video": {"openai": {"model": "synthetic-video"}}})
    remote_video["fault"] = None
    resume(creator, pid, first["id"])
    assert wait_job(creator, pid, first["id"])["status"] == "completed"
    assert sum(r.method == "POST" for r in remote_video["calls"]) == 1


@pytest.mark.parametrize("fault", ["terminal", "rejected"])
def test_definite_video_failure_can_start_a_new_attempt(creator, remote_video, fault):
    remote_video["fault"] = fault
    pid, revision = project(creator, [node("target", "video", prompt="Synthetic video")])
    first = wait_job(creator, pid, submit(creator, pid, revision).json()["id"])
    assert first["status"] == "failed" and not first["resumable"]
    remote_video["fault"] = None
    second = submit(creator, pid, revision, request="retry-definite-failure")
    assert second.status_code == 202
    assert wait_job(creator, pid, second.json()["id"])["status"] == "completed"


def test_image_transport_uncertainty_is_not_lost(creator, monkeypatch):
    svc, _ = configure(creator, monkeypatch)

    async def uncertain(*args, **kwargs):
        error = httpx.ReadTimeout("Synthetic uncertain image response")
        error.operation_uncertain = True
        raise error

    monkeypatch.setattr(svc, "generate_image", uncertain)
    pid, revision = project(creator, [node("target", "image", prompt="Synthetic image")])
    result = wait_job(creator, pid, submit(creator, pid, revision).json()["id"])
    assert result["status"] == "interrupted" and not result["resumable"]
    assert submit(creator, pid, revision, request="unacknowledged-retry").status_code == 409


def test_truncated_text_keeps_partial_content_and_usage_without_running_descendants(creator, monkeypatch):
    svc, calls = configure(creator, monkeypatch)
    partial = reply("Explicit synthetic partial output")
    partial.finish_reason = "length"
    partial.usage = {"prompt_tokens": 17, "completion_tokens": 23}
    svc.model = FakeModel(lambda *_: partial)
    pid, revision = project(creator, [node("text", "text", prompt="Synthetic prompt", output_text="Prior complete output"),
        node("image", "image")], [{"id": "dependency", "from": "text", "to": "image"}])
    started = start(creator, pid, revision, ["text", "image"])
    result = wait_workflow(creator, pid, started.json()["id"])
    assert [step["status"] for step in result["nodes"]] == ["incomplete", "blocked"]
    assert not calls and not result["requires_retry_confirmation"]
    job = creator.get(f"/api/projects/{pid}/canvas/generations").json()[0]
    assert job["status"] == "incomplete" and job["text"] == partial.content
    assert job["finish_reason"] == "length" and job["error_code"] == "MODEL_OUTPUT_TRUNCATED"
    assert creator.get(f"/api/projects/{pid}/canvas").json()["revision"] == revision
    call = UsageLedger(svc.storage).list(pid)[0]
    assert call["status"] == "incomplete" and call["finish_reason"] == "length"
    assert (call["prompt_tokens"], call["completion_tokens"]) == (17, 23)


def test_workflow_retry_reconnects_original_video_and_reuses_completed_siblings(creator, remote_video):
    svc = creator.app.state.services
    svc.model = FakeModel(lambda *_: reply("Synthetic completed sibling"))
    pid, revision = project(creator, [node("text", "text", prompt="Synthetic text"), node("video", "video", prompt="Synthetic video")])
    first = start(creator, pid, revision, ["text", "video"])
    wid = first.json()["id"]
    interrupted = wait_workflow(creator, pid, wid)
    assert interrupted["uncertain"] and not interrupted["requires_retry_confirmation"]
    job_id = interrupted["nodes"][1]["job_id"]
    assert resume(creator, pid, job_id).status_code == 409  # The workflow owns the continuation.
    remote_video["fault"] = None
    endpoint = f"/api/projects/{pid}/canvas/workflows/{wid}/retry"
    assert creator.post(endpoint, json={"request_id": "synthetic-reconnect"}).status_code == 202
    assert creator.post(endpoint, json={"request_id": "synthetic-reconnect"}).status_code == 202
    completed = wait_workflow(creator, pid, wid)
    assert completed["status"] == "completed" and completed["attempt"] == 2
    assert completed["nodes"][1]["job_id"] == job_id
    assert completed["nodes"][0]["timings"] == interrupted["nodes"][0]["timings"]
    first_wait, second_wait = completed["nodes"][1]["timings"]
    assert [first_wait] == interrupted["nodes"][1]["timings"]
    assert first_wait["outcome"] == "interrupted" and second_wait["outcome"] == "completed"
    assert first_wait["finished_at"] <= second_wait["queued_at"] <= second_wait["started_at"] <= second_wait["finished_at"]
    receipt = creator.get(f"/api/projects/{pid}/canvas/generations/{job_id}").json()
    assert receipt["workflow_attempt"] == 2 and receipt["finished_at"] == second_wait["finished_at"]
    assert len(svc.model.requests) == 1
    assert sum(r.method == "POST" for r in remote_video["calls"]) == 1


def test_queued_reconnect_cancellation_preserves_remote_uncertainty(creator, remote_video):
    pid, revision = project(creator, [node("target", "video", prompt="Synthetic video")])
    first = wait_job(creator, pid, submit(creator, pid, revision).json()["id"])
    jobs = creator.app.state.canvas_generations

    async def cancel_before_start():
        jobs.resume(pid, first["id"])
        jobs.cancel(pid, first["id"])
        return await jobs.wait(pid, first["id"])

    result = creator.portal.call(cancel_before_start)
    assert result["status"] == "interrupted" and result["resumable"]
    assert sum(r.method == "POST" for r in remote_video["calls"]) == 1


def test_resume_state_write_failure_keeps_existing_receipt_uncertain(creator, remote_video, monkeypatch):
    pid, revision = project(creator, [node("target", "video", prompt="Synthetic video")])
    first = wait_job(creator, pid, submit(creator, pid, revision).json()["id"])
    jobs = creator.app.state.canvas_generations
    save = jobs._save
    before = len(remote_video["calls"])

    def fail_running_save(pid, job):
        if job["status"] == "running":
            raise OSError("Synthetic state file temporarily unavailable")
        return save(pid, job)

    monkeypatch.setattr(jobs, "_save", fail_running_save)
    assert resume(creator, pid, first["id"]).status_code == 202
    failed_wait = wait_job(creator, pid, first["id"])
    assert failed_wait["status"] == "interrupted" and failed_wait["resumable"]
    assert len(remote_video["calls"]) == before
    assert submit(creator, pid, revision, request="unacknowledged-new-task").status_code == 409
    monkeypatch.setattr(jobs, "_save", save)
    remote_video["fault"] = None
    resume(creator, pid, first["id"])
    assert wait_job(creator, pid, first["id"])["status"] == "completed"
    assert sum(r.method == "POST" for r in remote_video["calls"]) == 1


@pytest.mark.parametrize("provider,stage", [("tripo", "text"), ("meshy", "preview"), ("meshy", "refine")])
def test_model_workflow_reuses_existing_receipts_after_default_provider_changes(creator, remote, monkeypatch, provider, stage):
    svc = creator.app.state.services
    svc.settings.update({"model3d": {"default": provider, provider: {"api_key": SECRET}}})
    monkeypatch.setattr(svc.blender, "executable", lambda: None)
    server, _ = remote(provider)
    server.poll_error_stage = stage
    pid, revision = project(creator, [node("model", "model3d", mode="text", prompt="Synthetic game prop")])
    initial = start(creator, pid, revision, ["model"])
    wid = initial.json()["id"]
    interrupted = wait_workflow(creator, pid, wid)
    assert interrupted["nodes"][0]["resumable"] and not interrupted["requires_retry_confirmation"]
    original_job = interrupted["nodes"][0]["job_id"]
    # The new default has no credentials. The frozen task still uses its original provider.
    svc.settings.update({"model3d": {"default": "meshy" if provider == "tripo" else "tripo"}})
    response = creator.post(f"/api/projects/{pid}/canvas/workflows/{wid}/retry", json={"request_id": "original-provider"})
    assert response.status_code == 202, response.text
    result = wait_workflow(creator, pid, wid)
    assert result["status"] == "completed", result
    assert result["nodes"][0]["job_id"] == original_job
    assert server.posts == (["text"] if provider == "tripo" else ["preview", "refine"])


@pytest.mark.parametrize("fault", ["poll", "submission"])
@pytest.mark.parametrize("stop", ["shutdown", "cancel"])
def test_restart_before_retry_dispatch_retains_the_original_unknown_job(creator, remote_video, fault, stop):
    remote_video["fault"] = fault
    pid, revision = project(creator, [node("video", "video", prompt="Synthetic video")])
    wid = start(creator, pid, revision, ["video"]).json()["id"]
    first = wait_workflow(creator, pid, wid)
    original = first["nodes"][0]["job_id"]
    manager = creator.app.state.canvas_workflows

    async def stop_before_retry_dispatch():
        manager.retry(pid, wid, RetryIn(request_id="queued-retry", acknowledge_uncertain=True))
        if stop == "shutdown":
            await manager.close()
        else:
            manager.cancel(pid, wid)
            await manager.running[pid, wid]

    creator.portal.call(stop_before_retry_dispatch)
    svc = creator.app.state.services
    creator.app.state.canvas_generations = CanvasGenerationJobs(svc)
    creator.app.state.canvas_workflows = CanvasWorkflows(svc, creator.app.state.canvas_generations)
    restored = creator.get(f"/api/projects/{pid}/canvas/workflows").json()[0]
    # Pending retries with no replacement still point to the accepted/unknown task.
    assert restored["nodes"][0]["job_id"] == original
    first_wait, stopped_wait = restored["nodes"][0]["timings"]
    assert [first_wait] == first["nodes"][0]["timings"]
    assert stopped_wait["started_at"] is None and stopped_wait["ready_at"] <= stopped_wait["finished_at"]
    assert stopped_wait["outcome"] == ("interrupted" if stop == "shutdown" else "cancelled")
    assert restored["requires_retry_confirmation"] is (fault == "submission")
    remote_video["fault"] = None
    endpoint = f"/api/projects/{pid}/canvas/workflows/{wid}/retry"
    response = creator.post(endpoint, json={"request_id": "after-restart", "acknowledge_uncertain": True})
    assert response.status_code == 202, response.text
    assert wait_workflow(creator, pid, wid)["status"] == "completed"
    assert sum(r.method == "POST" for r in remote_video["calls"]) == (2 if fault == "submission" else 1)
