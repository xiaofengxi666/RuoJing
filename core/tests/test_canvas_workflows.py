"""Offline media workflow contracts; every generation provider is an isolated fixture."""
import asyncio
import copy
import time
from pathlib import Path

import pytest

from conftest import FakeModel, reply
from test_canvas_generation import PNG, creator, node, project, submit  # noqa: F401
from ruojing.canvas_generation import CanvasGenerationJobs
from ruojing.canvas_workflows import CanvasWorkflows, StartIn
from ruojing.operations import OperationError


def start(client, pid, revision, ids, request="isolated-workflow"):
    return client.post(f"/api/projects/{pid}/canvas/workflows", json={
        "node_ids": ids, "request_id": request, "expected_revision": revision})


def wait_workflow(client, pid, wid, predicate=lambda workflow: workflow["status"] not in {"queued", "running", "cancelling"}):
    for _ in range(250):
        workflows = client.get(f"/api/projects/{pid}/canvas/workflows").json()
        workflow = next((item for item in workflows if item["id"] == wid), None)
        if workflow and predicate(workflow):
            return workflow
        time.sleep(.02)
    raise AssertionError("Isolated workflow did not reach the expected state")


def configure(client, monkeypatch, *, fail_once=False, delay=.01):
    svc = client.app.state.services
    svc.settings.update({"image": {"default": "openai", "openai": {"api_key": "isolated-fixture"}},
                         "model3d": {"default": "tripo", "tripo": {"api_key": "isolated-fixture"}}})
    calls = []
    svc.model = FakeModel(lambda messages, tools: reply("Explicit synthetic workflow output"))

    async def image(pid, prompt, **kwargs):
        calls.append(("image", prompt))
        await asyncio.sleep(delay)
        if fail_once and sum(kind == "image" for kind, _ in calls) == 1:
            raise OperationError("Isolated one-time provider failure")
        path = svc.storage.new_asset_path(pid, "image", ".png", "isolated_workflow")
        path.write_bytes(PNG)
        return [svc.storage.add_asset(pid, "image", path, name="Synthetic workflow image", source="test_fixture")]

    async def model(pid, **kwargs):
        calls.append(("model3d", kwargs))
        path = svc.storage.new_asset_path(pid, "model", ".glb", "isolated_metadata")
        path.write_bytes(b"isolated metadata fixture; rendering is covered separately")
        return svc.storage.add_asset(pid, "model", path, name="Synthetic model record", source="test_fixture")

    monkeypatch.setattr(svc, "generate_image", image)
    monkeypatch.setattr(svc, "generate_model", model)
    return svc, calls


def chain():
    # Reverse document order forces the workflow to follow consumed connections.
    return [node("model", "model3d"), node("image", "image"), node("text", "text", prompt="A labeled synthetic scene")], [
        {"id": "text_image", "from": "text", "to": "image", "kind": "influence"},
        {"id": "image_model", "from": "image", "to": "model", "kind": "influence"},
    ]


def test_preflight_checks_all_services_and_inputs_before_any_submission(creator, monkeypatch):
    svc, calls = configure(creator, monkeypatch)
    pid, revision = project(creator, [node("text", "text", prompt="fixture"), node("video", "video", prompt="fixture")])
    preview = creator.post(f"/api/projects/{pid}/canvas/workflows/preview", json={"node_ids": ["text", "video"], "expected_revision": revision})
    assert preview.status_code == 200 and not preview.json()["valid"]
    assert "视频生成" in preview.json()["issues"][0]["message"]
    assert start(creator, pid, revision, ["text", "video"]).status_code == 400
    assert not calls and not svc.model.requests
    assert creator.get(f"/api/projects/{pid}/canvas/generations").json() == []
    assert creator.get(f"/api/projects/{pid}/canvas/workflows").json() == []


def test_workflow_orders_influence_edges_and_freezes_inputs_without_changing_canvas(creator, monkeypatch):
    svc, calls = configure(creator, monkeypatch, delay=.15)
    nodes, edges = chain()
    pid, revision = project(creator, nodes, edges)
    preview = creator.post(f"/api/projects/{pid}/canvas/workflows/preview", json={"node_ids": ["model", "image", "text"], "expected_revision": revision}).json()
    assert preview["valid"] and [step["node_id"] for step in preview["nodes"]] == ["text", "image", "model"]
    first = start(creator, pid, revision, ["model", "image", "text"])
    assert first.status_code == 202, first.text
    wid = first.json()["id"]
    assert start(creator, pid, revision, ["text", "model", "image"]).json()["id"] == wid
    doc = creator.get(f"/api/projects/{pid}/canvas").json()["doc"]
    doc["nodes"][0]["data"]["prompt"] = "A later unscheduled edit"
    updated = creator.put(f"/api/projects/{pid}/canvas", json={"doc": doc, "expected_revision": revision})
    assert updated.status_code == 200
    completed = wait_workflow(creator, pid, wid)
    assert completed["status"] == "completed", completed
    assert [kind for kind, _ in calls] == ["image", "model3d"]
    assert "Explicit synthetic workflow output" in calls[0][1]
    assert calls[1][1]["prompt"] == ""
    assert calls[1][1]["image_asset_id"]
    assert len(svc.model.requests) == 1
    saved = creator.get(f"/api/projects/{pid}/canvas").json()
    assert saved["revision"] == updated.json()["revision"]
    assert saved["doc"]["nodes"][0]["data"]["prompt"] == "A later unscheduled edit"
    assert saved["doc"]["nodes"][0]["data"]["asset_id"] is None
    assert "snapshot" not in completed


def test_retry_reuses_successes_continues_independent_branch_and_preserves_lineage(creator, monkeypatch):
    svc, calls = configure(creator, monkeypatch, fail_once=True)
    nodes, edges = chain()
    nodes.append(node("independent", "text", prompt="Independent synthetic branch"))
    pid, revision = project(creator, nodes, edges)
    initial = start(creator, pid, revision, [n["id"] for n in nodes]).json()
    failed = wait_workflow(creator, pid, initial["id"])
    assert {step["node_id"]: step["status"] for step in failed["nodes"]} == {
        "text": "completed", "independent": "completed", "image": "failed", "model": "blocked"}
    previous = next(step["job_id"] for step in failed["nodes"] if step["node_id"] == "image")
    retry = {"request_id": "isolated-retry"}
    endpoint = f"/api/projects/{pid}/canvas/workflows/{initial['id']}/retry"
    assert creator.post(endpoint, json=retry).status_code == 202
    assert creator.post(endpoint, json=retry).status_code == 202
    completed = wait_workflow(creator, pid, initial["id"])
    assert completed["status"] == "completed", completed
    assert completed["attempt"] == 2
    assert len(svc.model.requests) == 2
    assert [kind for kind, _ in calls] == ["image", "image", "model3d"]
    job = next(item for item in creator.get(f"/api/projects/{pid}/canvas/generations").json() if item["node_id"] == "image")
    assert job["previous_job_id"] == previous
    assert job["previous_job_ids"] == [previous, None]


def test_selection_uses_unselected_existing_outputs_and_rejects_missing_inputs(creator, monkeypatch):
    svc, calls = configure(creator, monkeypatch)
    nodes, edges = chain()
    pid, revision = project(creator, nodes, edges)
    assert start(creator, pid, revision, ["image", "model"]).status_code == 400
    doc = creator.get(f"/api/projects/{pid}/canvas").json()["doc"]
    doc["nodes"][2]["data"]["output_text"] = "A previously completed external input"
    revision = creator.put(f"/api/projects/{pid}/canvas", json={"doc": doc, "expected_revision": revision}).json()["revision"]
    response = start(creator, pid, revision, ["image", "model"])
    assert response.status_code == 202, response.text
    assert wait_workflow(creator, pid, response.json()["id"])["status"] == "completed"
    assert not svc.model.requests
    assert calls[0][1] == "A previously completed external input"


def test_cycles_are_rejected_but_ignored_image_connections_do_not_create_dependencies(creator, monkeypatch):
    configure(creator, monkeypatch)
    nodes = [node("a", "text", prompt="fixture"), node("b", "image", prompt="fixture")]
    edges = [{"id": "ab", "from": "a", "to": "b", "kind": "influence"}, {"id": "ba", "from": "b", "to": "a", "kind": "influence"}]
    pid, revision = project(creator, nodes, edges)
    response = creator.post(f"/api/projects/{pid}/canvas/workflows/preview", json={"node_ids": ["a", "b"], "expected_revision": revision})
    assert not response.json()["valid"] and "循环" in str(response.json()["issues"])
    nodes, edges = chain()
    nodes[0]["data"].update(mode="text", prompt="A text-only fixture model")
    pid, revision = project(creator, nodes, edges)
    response = start(creator, pid, revision, ["model"])
    assert response.status_code == 202, response.text
    completed = wait_workflow(creator, pid, response.json()["id"])
    assert completed["status"] == "completed" and completed["nodes"][0]["depends_on"] == []


def test_cancel_stops_pending_nodes_and_requires_acknowledgement_for_uncertain_retry(creator, monkeypatch):
    svc, calls = configure(creator, monkeypatch, delay=.8)
    nodes, edges = chain()
    pid, revision = project(creator, nodes, edges)
    response = start(creator, pid, revision, ["text", "image", "model"])
    wid = response.json()["id"]
    wait_workflow(creator, pid, wid, lambda wf: any(s["node_id"] == "image" and s["status"] == "running" for s in wf["nodes"]))
    assert submit(creator, pid, revision, nid="model", request="conflicting-single-job").status_code == 409
    assert start(creator, pid, revision, ["model"], request="conflicting-workflow").status_code == 400
    cancel = creator.post(f"/api/projects/{pid}/canvas/workflows/{wid}/cancel")
    assert cancel.status_code == 200
    stopped = wait_workflow(creator, pid, wid)
    assert stopped["status"] == "cancelled" and stopped["uncertain"]
    assert "计费" in stopped["error"] and "退款" in stopped["error"]
    assert [kind for kind, _ in calls] == ["image"]
    assert next(step for step in stopped["nodes"] if step["node_id"] == "model")["status"] == "cancelled"
    endpoint = f"/api/projects/{pid}/canvas/workflows/{wid}/retry"
    assert creator.post(endpoint, json={"request_id": "retry-after-stop"}).status_code == 409
    accepted = creator.post(endpoint, json={"request_id": "retry-after-stop", "acknowledge_uncertain": True})
    assert accepted.status_code == 202, accepted.text
    completed = wait_workflow(creator, pid, wid)
    assert completed["status"] == "completed", completed
    assert len(svc.model.requests) == 1


def test_state_polling_uses_cached_history_and_returns_small_unchanged_response(creator, monkeypatch):
    configure(creator, monkeypatch)
    pid, revision = project(creator, [node("text", "text", prompt="Isolated fixture")])
    response = start(creator, pid, revision, ["text"])
    wait_workflow(creator, pid, response.json()["id"])
    endpoint = f"/api/projects/{pid}/canvas/generations/state"
    first = creator.get(endpoint).json()
    assert first["changed"] and first["jobs"] and first["workflows"] and not first["active"]
    original = Path.read_text
    reads = []

    def read(path, *args, **kwargs):
        if path.parent.name in {"canvas-generations", "canvas-workflows"}:
            reads.append(str(path))
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read)
    for _ in range(3):
        unchanged = creator.get(endpoint, params={"since": first["revision"]})
        assert unchanged.json() == {"revision": first["revision"], "changed": False, "active": False}
        assert len(unchanged.content) < 150
    assert not reads
    restored = CanvasGenerationJobs(creator.app.state.services)
    assert len(restored.list(pid)) == 1 and len(reads) == 1
    restored.list(pid)
    assert len(reads) == 1


def test_restart_reconciles_completed_output_and_never_resubmits_unknown_jobs(creator, monkeypatch):
    svc, calls = configure(creator, monkeypatch)
    nodes, edges = chain()
    pid, revision = project(creator, nodes, edges)
    response = start(creator, pid, revision, ["text", "image", "model"])
    wid = response.json()["id"]
    wait_workflow(creator, pid, wid)
    manager = creator.app.state.canvas_workflows
    interrupted = copy.deepcopy(manager._records[pid][wid])
    interrupted["status"] = "running"
    interrupted["nodes"][0]["status"] = "running"
    manager._save(pid, interrupted)
    jobs = CanvasGenerationJobs(svc)
    restored = CanvasWorkflows(svc, jobs)
    result = restored.list(pid)[0]
    assert result["status"] == "completed"
    assert all(step["status"] == "completed" for step in result["nodes"])
    assert not result["uncertain"] and not restored.running
    assert len(svc.model.requests) == 1 and len(calls) == 2
    assert not jobs.reservations


def test_preview_does_not_authorize_a_later_changed_canvas(creator, monkeypatch):
    svc, calls = configure(creator, monkeypatch)
    pid, revision = project(creator, [node("text", "text", prompt="Original isolated input")])
    preview = creator.post(f"/api/projects/{pid}/canvas/workflows/preview", json={"node_ids": ["text"], "expected_revision": revision}).json()
    assert preview["valid"]
    doc = creator.get(f"/api/projects/{pid}/canvas").json()["doc"]
    doc["nodes"][0]["data"]["prompt"] = "A later user edit"
    assert creator.put(f"/api/projects/{pid}/canvas", json={"doc": doc, "expected_revision": revision}).status_code == 200
    assert start(creator, pid, revision, ["text"]).status_code == 409
    assert not calls and not svc.model.requests


def test_shutdown_preserves_uncertain_progress_without_automatic_paid_retry(creator, monkeypatch):
    svc, calls = configure(creator, monkeypatch, delay=2)
    nodes, edges = chain()
    pid, revision = project(creator, nodes, edges)
    response = start(creator, pid, revision, ["text", "image", "model"])
    wid = response.json()["id"]
    wait_workflow(creator, pid, wid, lambda wf: any(step["node_id"] == "image" and step["status"] == "running" for step in wf["nodes"]))
    creator.portal.call(creator.app.state.canvas_workflows.close)
    restored = CanvasWorkflows(svc, CanvasGenerationJobs(svc))
    state = restored.list(pid)[0]
    assert state["status"] == "interrupted" and state["uncertain"]
    assert {step["node_id"]: step["status"] for step in state["nodes"]} == {"text": "completed", "image": "interrupted", "model": "pending"}
    assert len(svc.model.requests) == 1 and [kind for kind, _ in calls] == ["image"]
    assert not restored.running and not creator.app.state.canvas_generations.reservations


def test_shutdown_before_first_stage_releases_reservations_without_calling_providers(creator, monkeypatch):
    svc, calls = configure(creator, monkeypatch)
    pid, revision = project(creator, [node("text", "text", prompt="Isolated pending fixture")])
    manager = CanvasWorkflows(svc, CanvasGenerationJobs(svc))

    async def stop_before_running():
        result = manager.start(pid, StartIn(node_ids=["text"], request_id="never-started", expected_revision=revision))
        await manager.close()
        return manager._get(pid, result["id"])

    state = asyncio.run(stop_before_running())
    assert state["status"] == "interrupted" and state["nodes"][0]["status"] == "pending"
    assert not manager.jobs.reservations and not manager.running
    assert not svc.model.requests and not calls


def test_empty_provider_result_blocks_descendants_instead_of_reusing_an_old_output(creator, monkeypatch):
    svc, calls = configure(creator, monkeypatch)
    nodes, edges = chain()
    pid, revision = project(creator, nodes, edges)
    path = svc.storage.new_asset_path(pid, "image", ".png", "isolated_previous_result")
    path.write_bytes(PNG)
    asset = svc.storage.add_asset(pid, "image", path, name="Explicit previous fixture", source="test_fixture")
    doc = creator.get(f"/api/projects/{pid}/canvas").json()["doc"]
    next(node for node in doc["nodes"] if node["id"] == "image")["data"]["asset_id"] = asset["id"]
    revision = creator.put(f"/api/projects/{pid}/canvas", json={"doc": doc, "expected_revision": revision}).json()["revision"]

    async def empty_image(*args, **kwargs):
        return []

    monkeypatch.setattr(svc, "generate_image", empty_image)
    response = start(creator, pid, revision, ["text", "image", "model"])
    finished = wait_workflow(creator, pid, response.json()["id"])
    assert finished["status"] == "failed"
    assert {step["node_id"]: step["status"] for step in finished["nodes"]} == {"text": "completed", "image": "failed", "model": "blocked"}
    assert "未返回可用结果" in finished["nodes"][1]["error"]
    assert not calls
