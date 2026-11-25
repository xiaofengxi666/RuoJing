"""Offline media workflow contracts; every generation provider is an isolated fixture."""
import asyncio
import copy
import json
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


def configure(client, monkeypatch, *, fail_once=False, delay=.01, image_gates=None):
    svc = client.app.state.services
    svc.settings.update({"image": {"default": "openai", "openai": {"api_key": "isolated-fixture"}},
                         "model3d": {"default": "tripo", "tripo": {"api_key": "isolated-fixture"}}})
    calls = []
    svc.model = FakeModel(lambda messages, tools: reply("Explicit synthetic workflow output"))

    async def image(pid, prompt, **kwargs):
        calls.append(("image", prompt))
        if image_gates and prompt in image_gates:
            await image_gates[prompt].wait()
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


def test_parallel_branches_fill_slots_and_unblock_dependents(creator, monkeypatch):
    roots = ["slow", "source", "other", "queued"]
    gates = {name: asyncio.Event() for name in roots}
    svc, calls = configure(creator, monkeypatch, image_gates=gates)
    svc.settings.update({"concurrency": {"tasks": 3, "image": 3}})
    nodes = [node(name, "image", prompt=name) for name in roots]
    nodes.extend([node("model", "model3d"), node("join", "text", prompt="Describe both images")])
    pid, revision = project(creator, nodes, [{"id": "use", "from": "source", "to": "model", "kind": "influence"},
        {"id": "join_slow", "from": "slow", "to": "join", "kind": "influence"},
        {"id": "join_source", "from": "source", "to": "join", "kind": "influence"}])
    wid = start(creator, pid, revision, [*roots, "model", "join"]).json()["id"]
    try:
        first = wait_workflow(creator, pid, wid, lambda wf: sum(s["status"] == "running" for s in wf["nodes"]) >= 3)
        assert {s["node_id"]: s["status"] for s in first["nodes"]} == {
            "slow": "running", "source": "running", "other": "running", "queued": "pending",
            "model": "pending", "join": "pending"}
        first_times = {step["node_id"]: step["timings"][0] for step in first["nodes"]}
        for name in roots:
            assert first_times[name]["ready_at"] == first_times[name]["queued_at"] == first["created_at"]
        assert first_times["queued"]["started_at"] is None
        assert first_times["join"]["ready_at"] is None
        creator.portal.call(gates["source"].set)
        waiting = wait_workflow(creator, pid, wid, lambda wf: any(
            step["node_id"] == "queued" and step["status"] == "running" for step in wf["nodes"]))
        waiting_times = {step["node_id"]: step["timings"][0] for step in waiting["nodes"]}
        ready_at = waiting_times["model"]["ready_at"]
        assert ready_at and ready_at == waiting_times["source"]["finished_at"]
        assert waiting_times["model"]["started_at"] is None and waiting_times["join"]["ready_at"] is None
        saved = json.loads((svc.storage.project_dir(pid) / "canvas-workflows" / f"{wid}.json").read_text("utf-8"))
        assert next(s for s in saved["nodes"] if s["node_id"] == "model")["timings"][0] == waiting_times["model"]
        creator.portal.call(creator.app.state.canvas_generations.wake_workflows, pid)
        assert creator.get(f"/api/projects/{pid}/canvas/workflows").json()[0]["version"] == waiting["version"]
        creator.portal.call(gates["queued"].set)
        partial = wait_workflow(creator, pid, wid, lambda wf: any(
            s["node_id"] == "model" and s["status"] == "completed" for s in wf["nodes"]))
        assert {s["node_id"] for s in partial["nodes"] if s["status"] == "running"} == {"slow", "other"}
        assert next(s for s in partial["nodes"] if s["node_id"] == "join")["status"] == "pending"
        assert not svc.model.requests
        source = next(job for job in creator.get(f"/api/projects/{pid}/canvas/generations").json()
                      if job["node_id"] == "source")
        assert [args["image_asset_id"] for kind, args in calls if kind == "model3d"] == [source["assets"][0]["id"]]
    finally:
        for gate in gates.values():
            creator.portal.call(gate.set)
    completed = wait_workflow(creator, pid, wid)
    assert completed["status"] == "completed"
    assert sorted(prompt for kind, prompt in calls if kind == "image") == sorted(roots)
    jobs = {job["node_id"]: job for job in creator.get(f"/api/projects/{pid}/canvas/generations").json()}
    assert jobs["join"]["input"]["images"] == [jobs[name]["assets"][0]["id"] for name in ("slow", "source")]
    for step in completed["nodes"]:
        timing, = step["timings"]
        assert timing["attempt"] == 1 and timing["outcome"] == "completed"
        assert timing["queued_at"] <= timing["ready_at"] <= timing["started_at"] <= timing["finished_at"]
        assert timing["finished_at"] == jobs[step["node_id"]]["finished_at"]
        if step["depends_on"]:
            assert timing["ready_at"] == max(jobs[parent]["finished_at"] for parent in step["depends_on"])


@pytest.mark.parametrize("image_limit,provider_limit,other_ready", [(2, 1, True), (1, 0, False)])
def test_saturated_service_leaves_slots_for_other_branches_across_projects(
        creator, monkeypatch, image_limit, provider_limit, other_ready):
    gate = asyncio.Event()
    svc, calls = configure(creator, monkeypatch, image_gates={"held": gate})
    svc.settings.update({"concurrency": {"tasks": 1, "image": image_limit, "image_openai": provider_limit},
                         "image": {"dashscope": {"api_key": "fixture"}}})
    first, revision = project(creator, [node("held", "image", prompt="held")])
    assert submit(creator, first, revision, "held").status_code == 202
    second, revision = project(creator, [
        node("same", "image", prompt="same"), node("other", "image", provider="dashscope", prompt="other"),
        node("text", "text", prompt="independent text")])
    wid = start(creator, second, revision, ["same", "other", "text"]).json()["id"]
    try:
        state = wait_workflow(creator, second, wid, lambda wf: wf["nodes"][2]["status"] == "completed")
        assert state["nodes"][0]["status"] == "pending" and state["nodes"][0]["job_id"] is None
        assert state["nodes"][1]["status"] == ("completed" if other_ready else "pending")
    finally:
        creator.portal.call(gate.set)
    assert wait_workflow(creator, second, wid)["status"] == "completed"
    assert sorted(prompt for _, prompt in calls) == ["held", "other", "same"]


@pytest.mark.parametrize("shutdown", [False, True], ids=["cancel", "shutdown"])
def test_stop_reconciles_all_inflight_nodes_before_releasing_reservations(creator, monkeypatch, shutdown):
    names = ["first", "second", "pending"]
    gate = asyncio.Event()
    svc, calls = configure(creator, monkeypatch, image_gates={name: gate for name in names})
    pid, revision = project(creator, [node(name, "image", prompt=name) for name in names])
    wid = start(creator, pid, revision, names).json()["id"]
    manager = creator.app.state.canvas_workflows
    try:
        wait_workflow(creator, pid, wid, lambda _: len(calls) >= 2)
        if shutdown:
            creator.portal.call(manager.close)
            stopped = CanvasWorkflows(svc, CanvasGenerationJobs(svc)).list(pid)[0]
        else:
            assert creator.post(f"/api/projects/{pid}/canvas/workflows/{wid}/cancel").status_code == 200
            stopped = wait_workflow(creator, pid, wid)
        assert stopped["status"] == ("interrupted" if shutdown else "cancelled")
        assert {s["node_id"]: s["status"] for s in stopped["nodes"]} == {
            "first": "interrupted", "second": "interrupted", "pending": "pending" if shutdown else "cancelled"}
        for step in stopped["nodes"]:
            timing, = step["timings"]
            if step["node_id"] == "pending":
                assert timing["started_at"] is None and timing["ready_at"] <= timing["finished_at"]
                assert timing["outcome"] == stopped["status"]
            else:
                assert timing["outcome"] == "interrupted" and timing["started_at"] <= timing["finished_at"]
        assert stopped["requires_retry_confirmation"]
        assert not manager.jobs.running and not manager.jobs.reservations
        assert calls == [("image", "first"), ("image", "second")]
    finally:
        creator.portal.call(gate.set)


def test_stop_after_upstream_receipt_preserves_the_childs_slot_wait(creator, monkeypatch):
    _, calls = configure(creator, monkeypatch)
    jobs = creator.app.state.canvas_generations
    release = asyncio.Event()

    async def hold_scheduler(_pid):
        await release.wait()

    monkeypatch.setattr(jobs, "wait_for_workflow_update", hold_scheduler)
    pid, revision = project(creator, [node("image", "image", prompt="image"), node("model", "model3d")],
                            [{"id": "use", "from": "image", "to": "model"}])
    wid = start(creator, pid, revision, ["image", "model"]).json()["id"]
    try:
        active = wait_workflow(creator, pid, wid, lambda wf: wf["nodes"][0]["status"] == "running")
        job = creator.portal.call(jobs.wait, pid, active["nodes"][0]["job_id"])
        assert job["status"] == "completed"
        assert creator.post(f"/api/projects/{pid}/canvas/workflows/{wid}/cancel").status_code == 200
    finally:
        creator.portal.call(release.set)
    child = wait_workflow(creator, pid, wid)["nodes"][1]
    timing, = child["timings"]
    assert child["status"] == timing["outcome"] == "cancelled"
    assert timing["ready_at"] == job["finished_at"] and timing["ready_at"] <= timing["finished_at"]
    assert timing["started_at"] is None and calls == [("image", "image")]


def test_batch_waits_for_project_capacity_shared_with_single_jobs(creator, monkeypatch):
    single_ids = [f"single{i}" for i in range(12)]
    gate = asyncio.Event()
    svc, calls = configure(creator, monkeypatch, image_gates={name: gate for name in single_ids})
    svc.settings.update({"concurrency": {"tasks": 16, "image": 16}})
    pid, revision = project(creator, [node(name, "image", prompt=name) for name in [*single_ids, "batch", "abandoned"]])
    try:
        for name in single_ids:
            assert submit(creator, pid, revision, nid=name, request=name).status_code == 202
        assert submit(creator, pid, revision, nid="batch", request="over-capacity").status_code == 429
        wid = start(creator, pid, revision, ["batch"]).json()["id"]
        waiting = wait_workflow(creator, pid, wid, lambda wf: wf["status"] != "queued")
        assert waiting["status"] == "running" and waiting["nodes"][0]["status"] == "pending"
        assert waiting["nodes"][0]["job_id"] is None
        other = start(creator, pid, revision, ["abandoned"], request="stop-in-queue").json()["id"]
        wait_workflow(creator, pid, other, lambda wf: wf["status"] == "running")
        assert creator.post(f"/api/projects/{pid}/canvas/workflows/{other}/cancel").status_code == 200
        assert wait_workflow(creator, pid, other)["nodes"][0]["status"] == "cancelled"
    finally:
        creator.portal.call(gate.set)
    assert wait_workflow(creator, pid, wid)["status"] == "completed"
    assert calls.count(("image", "batch")) == 1
    assert ("image", "abandoned") not in calls


def test_multiple_workflows_share_project_capacity(creator, monkeypatch):
    gate, first_finished = asyncio.Event(), asyncio.Event()
    first_ids = [f"first{i}" for i in range(8)]
    second_ids = [f"second{i}" for i in range(8)]
    gates = {name: gate for name in first_ids + second_ids}
    gates[first_ids[0]] = first_finished
    svc, calls = configure(creator, monkeypatch, image_gates=gates)
    svc.settings.update({"concurrency": {"tasks": 16, "image": 16}})
    pid, revision = project(creator, [node(name, "image", prompt=name) for name in first_ids + second_ids])
    first = start(creator, pid, revision, first_ids, request="first-workflow").json()
    second = start(creator, pid, revision, second_ids, request="second-workflow").json()

    try:
        first_state = wait_workflow(creator, pid, first["id"], lambda _: len(calls) == 12)
        second_state = wait_workflow(creator, pid, second["id"], lambda wf: wf["status"] == "running")
        assert sum(step["status"] == "running" for step in first_state["nodes"]) == 8
        assert sum(step["status"] == "running" for step in second_state["nodes"]) == 4
        creator.portal.call(first_finished.set)
        refilled = wait_workflow(creator, pid, second["id"], lambda _: len(calls) >= 13)
        assert sum(step["status"] == "running" for step in refilled["nodes"]) == 5
        assert creator.portal.call(creator.app.state.canvas_generations.available_slots, pid) == 0
    finally:
        creator.portal.call(first_finished.set)
        creator.portal.call(gate.set)

    assert wait_workflow(creator, pid, first["id"])["status"] == "completed"
    assert wait_workflow(creator, pid, second["id"])["status"] == "completed"
    assert sorted(prompt for kind, prompt in calls if kind == "image") == sorted(first_ids + second_ids)


@pytest.mark.parametrize("unreadable", [False, True], ids=["available-records", "one-unreadable-record"])
def test_scheduler_error_reconciles_inflight_jobs_before_retry(creator, monkeypatch, unreadable):
    fail_dispatch, draining, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
    names = ["first", "second", "pending"]
    _, calls = configure(creator, monkeypatch, image_gates={name: release for name in names})
    jobs = creator.app.state.canvas_generations
    wait_job = jobs.wait
    get_job = jobs.get

    async def fail_while_waiting(pid):
        await fail_dispatch.wait()
        raise RuntimeError("Isolated scheduler failure")

    async def wait_during_cleanup(pid, job_id):
        draining.set()
        await release.wait()
        return await wait_job(pid, job_id)

    async def close_during_cleanup():
        closing = asyncio.create_task(creator.app.state.canvas_workflows.close())
        await asyncio.sleep(0)
        release.set()
        await closing

    monkeypatch.setattr(jobs, "wait_for_workflow_update", fail_while_waiting)
    monkeypatch.setattr(jobs, "wait", wait_during_cleanup)
    pid, revision = project(creator, [node(name, "image", prompt=name) for name in names])
    wid = start(creator, pid, revision, names).json()["id"]
    retry = f"/api/projects/{pid}/canvas/workflows/{wid}/retry"
    try:
        running = wait_workflow(creator, pid, wid, lambda _: len(calls) == 2)
        first_job_id = running["nodes"][0]["job_id"]
        if unreadable:
            def read_job(project_id, job_id):
                if job_id == first_job_id:
                    raise PermissionError("Isolated temporarily locked job record")
                return get_job(project_id, job_id)

            monkeypatch.setattr(jobs, "get", read_job)
        creator.portal.call(fail_dispatch.set)
        wait_workflow(creator, pid, wid, lambda _: draining.is_set())
        response = creator.post(retry, json={"request_id": "during-cleanup", "acknowledge_uncertain": True})
        assert response.status_code == 202
        assert response.json()["status"] == "cancelling" and response.json()["attempt"] == 1
        creator.portal.call(close_during_cleanup)
    finally:
        monkeypatch.setattr(jobs, "get", get_job)
        creator.portal.call(release.set)

    stopped = wait_workflow(creator, pid, wid)
    assert stopped["status"] == "interrupted" and stopped["requires_retry_confirmation"]
    assert [step["status"] for step in stopped["nodes"]] == ["interrupted", "interrupted", "pending"]
    assert stopped["nodes"][0]["job_id"] == first_job_id
    assert creator.post(retry, json={"request_id": "after-cleanup"}).status_code == 409
    assert calls == [("image", "first"), ("image", "second")]
    assert not jobs.running and not jobs.reservations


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
    histories = {step["node_id"]: step["timings"] for step in completed["nodes"]}
    for before in failed["nodes"]:
        history = histories[before["node_id"]]
        assert history[:1] == before["timings"]
        assert [t["attempt"] for t in history] == ([1] if before["status"] == "completed" else [1, 2])
    assert histories["model"][0]["outcome"] == "blocked" and histories["model"][0]["finished_at"]
    assert histories["model"][0]["ready_at"] is None and histories["model"][0]["started_at"] is None
    assert histories["image"][0]["outcome"] == "failed"
    assert histories["image"][1]["queued_at"] == histories["image"][1]["ready_at"]
    assert histories["model"][1]["ready_at"] == histories["image"][1]["finished_at"]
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
    finished = wait_workflow(creator, pid, wid)
    manager = creator.app.state.canvas_workflows
    interrupted = copy.deepcopy(manager._records[pid][wid])
    interrupted["status"] = "running"
    interrupted["nodes"][0]["status"] = "running"
    interrupted["nodes"][0]["timings"][0].update(finished_at=None, outcome=None)
    manager._save(pid, interrupted)
    monkeypatch.setattr("ruojing.canvas_workflows.now", lambda: "2099-01-01T00:00:00.000+00:00")
    jobs = CanvasGenerationJobs(svc)
    restored = CanvasWorkflows(svc, jobs)
    result = restored.list(pid)[0]
    assert result["status"] == "completed"
    assert all(step["status"] == "completed" for step in result["nodes"])
    assert result["nodes"][0]["timings"] == finished["nodes"][0]["timings"]
    assert not result["uncertain"] and not restored.running
    assert len(svc.model.requests) == 1 and len(calls) == 2
    assert not jobs.reservations


@pytest.mark.parametrize("load_jobs_first", [False, True])
def test_unclean_restart_leaves_unobserved_phase_ends_unknown(creator, monkeypatch, load_jobs_first):
    svc, calls = configure(creator, monkeypatch)
    nodes = [node("active", "image", prompt="active"), node("queued", "image", prompt="queued"), node("child", "model3d")]
    pid, revision = project(creator, nodes, [{"id": "use", "from": "active", "to": "child"}])
    manager = creator.app.state.canvas_workflows
    # Stop after persisting dispatch intent and the queued job, before any coroutine runs.
    monkeypatch.setattr(manager, "_launch", lambda *_: None)
    monkeypatch.setattr(manager.jobs, "_launch", lambda *_: None)
    wid = start(creator, pid, revision, ["active", "queued", "child"]).json()["id"]
    record = manager._get(pid, wid)
    manager._start_step(pid, record, record["nodes"][0], record["snapshot"]["nodes"][0])
    jobs = CanvasGenerationJobs(svc)
    monkeypatch.setattr("ruojing.canvas_generation.now", lambda: "2099-01-01T00:00:00.000+00:00")
    monkeypatch.setattr("ruojing.canvas_workflows.now", lambda: "2099-01-01T00:00:00.000+00:00")
    if load_jobs_first:
        assert jobs.list(pid)[0]["finished_at"] is None
    paused = CanvasWorkflows(svc, jobs).list(pid)[0]
    assert paused["status"] == "interrupted"
    times = {step["node_id"]: step["timings"][0] for step in paused["nodes"]}
    assert times["active"]["started_at"]
    assert times["queued"]["ready_at"] and times["queued"]["started_at"] is None
    assert times["child"]["ready_at"] is None
    assert all(t["outcome"] == "interrupted" and t["finished_at"] is None for t in times.values())
    assert not calls


def test_legacy_workflow_only_records_time_for_new_attempts(creator, monkeypatch):
    svc, _ = configure(creator, monkeypatch, fail_once=True)
    nodes, edges = chain()
    pid, revision = project(creator, nodes, edges)
    wid = start(creator, pid, revision, ["text", "image", "model"]).json()["id"]
    assert wait_workflow(creator, pid, wid)["status"] == "failed"
    manager = creator.app.state.canvas_workflows
    record = manager._get(pid, wid)
    for step in record["nodes"]:
        del step["timings"]
        if step["job_id"]:
            job = manager.jobs.get(pid, step["job_id"])
            del job["workflow_attempt"], job["finished_at"]
            manager.jobs._save(pid, job)
    manager._save(pid, record)
    creator.app.state.canvas_workflows = CanvasWorkflows(svc, manager.jobs)
    endpoint = f"/api/projects/{pid}/canvas/workflows"
    legacy = creator.get(endpoint).json()[0]
    assert all(step["timings"] == [] for step in legacy["nodes"])
    assert creator.post(f"{endpoint}/{wid}/retry", json={"request_id": "timed-retry"}).status_code == 202
    completed = wait_workflow(creator, pid, wid)
    assert completed["status"] == "completed" and completed["nodes"][0]["timings"] == []
    image, model = (step["timings"][0] for step in completed["nodes"][1:])
    assert image["attempt"] == model["attempt"] == 2
    assert image["ready_at"] == image["queued_at"] and model["ready_at"] == image["finished_at"]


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
