"""Isolated synthetic run records for evidence grouping and candidate lifecycle tests."""
import copy
import json

import pytest

from conftest import creator_client, reply
from ruojing.cli import execute, parser
from ruojing.failure_patterns import analyze
from ruojing.library import LibraryConflict


def save_fixture(svc, pid, suffix, *, status="failed", tasks=None):
    run = dict(id="run_fixture_" + suffix, project_id=pid, status=status, prompt="受控测试任务",
        created_at="2026-10-25T12:00:" + suffix[-2:].zfill(2), finished_at="2026-10-25T12:10:" + suffix[-2:].zfill(2),
        harness_sha="test-harness", error="", tasks=tasks if tasks is not None else [
            dict(id="task1", title="受控制作", role="web_engineer", status="failed",
                 termination_reason="repeated_tool_errors", error="RAW_EVIDENCE_MARKER")])
    svc.storage.save_run(run)
    return run


def test_grouping_keeps_sources_and_separates_projects_active_and_cancelled_runs(services):
    svc = services(lambda *_: reply("must not be called"))
    pid = svc.storage.create_project("patterns", "web", "2d")["id"]
    other = svc.storage.create_project("other", "web", "2d")["id"]
    first = save_fixture(svc, pid, "01")
    second = save_fixture(svc, pid, "02", status="completed")
    save_fixture(svc, pid, "03", status="running")
    save_fixture(svc, pid, "04", status="cancelled")
    save_fixture(svc, other, "05")
    report = analyze(svc.storage, pid)
    assert report["scanned_runs"] == 2 and len(report["patterns"]) == 1
    pattern = report["patterns"][0]
    assert pattern["run_count"] == pattern["occurrences"] == 2
    assert {fact["run_id"] for fact in pattern["evidence"]} == {first["id"], second["id"]}
    assert pattern["status"] == "hypothesis" and "RAW_EVIDENCE_MARKER" not in pattern["draft"]["instructions"]
    assert pattern["digest"] == analyze(svc.storage, pid)["patterns"][0]["digest"]
    assert svc.model.requests == []


def test_repair_rounds_and_acceptance_issues_are_attributed_without_claiming_resolution(services):
    svc = services(lambda *_: reply("unused"))
    pid = svc.storage.create_project("repairs", "web", "2d")["id"]
    issue = dict(severity="major", owner="web_engineer", detail="手机按钮过小")
    save_fixture(svc, pid, "01", status="completed", tasks=[
        dict(id="old", role="web_engineer", status="superseded", termination_reason="missing_artifacts", error="缺少文件"),
        dict(id="qa1", role="qa", status="completed", qa={"passed": False, "issues": [issue, issue]}),
        dict(id="qa2", role="qa", status="completed", qa={"passed": True, "issues": []}),
    ])
    patterns = {item["category"]: item for item in analyze(svc.storage, pid)["patterns"]}
    assert set(patterns) == {"artifacts", "acceptance"}
    assert patterns["acceptance"]["occurrences"] == 1 and patterns["acceptance"]["role"] == "web_engineer"
    assert patterns["artifacts"]["evidence"][0]["task_status"] == "superseded"
    assert all(item["status"] == "hypothesis" for item in patterns.values())


def test_same_timestamp_run_order_does_not_change_evidence_identity(services, monkeypatch):
    svc = services(lambda *_: reply("unused"))
    pid = svc.storage.create_project("stable", "web", "2d")["id"]
    first = save_fixture(svc, pid, "01")
    second = save_fixture(svc, pid, "02")
    second["created_at"] = first["created_at"]
    svc.storage.save_run(second)
    before = analyze(svc.storage, pid)
    original = svc.storage.list_runs
    monkeypatch.setattr(svc.storage, "list_runs", lambda *args, **kwargs: list(reversed(original(*args, **kwargs))))
    assert analyze(svc.storage, pid) == before


def test_candidate_is_inactive_idempotent_and_keeps_immutable_evidence(services):
    svc = services(lambda *_: reply("unused"))
    project = svc.storage.create_project("candidate", "web", "2d")
    pid = project["id"]
    save_fixture(svc, pid, "01")
    pattern = analyze(svc.storage, pid)["patterns"][0]
    candidate = svc.skilldev.create_from_failure(pid, pattern["id"], pattern["digest"])
    version = svc.workspaces.get(pid)["version"]
    duplicate = svc.skilldev.create_from_failure(pid, pattern["id"], pattern["digest"])
    assert candidate["id"] == duplicate["id"] and svc.workspaces.get(pid)["version"] == version
    assert candidate["status"] == "draft" and candidate["evaluations"] == []
    assert candidate["skill"]["source_run_id"] is None
    assert candidate["source_evidence"]["evidence"][0]["harness_sha"] == "test-harness"
    assert svc.workspaces.get(pid)["skills"] == []
    assert "RAW_EVIDENCE_MARKER" not in json.dumps(svc.context_snapshot(project, "test"))
    with pytest.raises(ValueError, match="真实 A/B"):
        svc.skilldev.publish(pid, candidate["id"], candidate["version"])
    before = copy.deepcopy(candidate["source_evidence"])
    save_fixture(svc, pid, "02")
    with pytest.raises(LibraryConflict, match="证据已变化"):
        svc.skilldev.create_from_failure(pid, pattern["id"], pattern["digest"])
    assert svc.skilldev.list(pid)[0]["source_evidence"] == before
    current = analyze(svc.storage, pid)["patterns"][0]
    updated = svc.skilldev.create_from_failure(pid, current["id"], current["digest"])
    assert updated["id"] != candidate["id"] and updated["source_evidence"]["run_count"] == 2
    assert svc.model.requests == []


def test_bounds_environment_failures_and_explicit_omission_counts(services, monkeypatch):
    svc = services(lambda *_: reply("unused"))
    pid = svc.storage.create_project("bounded", "web", "2d")["id"]
    for number in range(1, 5):
        save_fixture(svc, pid, str(number).zfill(2))
    monkeypatch.setattr("ruojing.failure_patterns.MAX_RUNS", 2)
    monkeypatch.setattr("ruojing.failure_patterns.MAX_EVIDENCE", 1)
    report = analyze(svc.storage, pid)
    assert report["scanned_runs"] == report["omitted_runs"] == 2
    assert report["patterns"][0]["evidence_omitted"] == 1
    save_fixture(svc, pid, "05", tasks=[dict(id="env", role="artist", status="incomplete",
        termination_reason="capability_unavailable", error="图片服务未配置")])
    pattern = next(item for item in analyze(svc.storage, pid)["patterns"] if item["category"] == "environment")
    assert pattern["draft"] is None
    with pytest.raises(ValueError, match="先检查配置"):
        svc.skilldev.create_from_failure(pid, pattern["id"], pattern["digest"])


def test_workspace_endpoints_and_cli_share_evidence_identity(services, monkeypatch):
    from ruojing.services import Services
    svc = services(lambda *_: reply("unused"))
    monkeypatch.setattr(Services, "create", lambda: svc)
    pid = svc.storage.create_project("api", "web", "2d")["id"]
    other = svc.storage.create_project("other", "web", "2d")["id"]
    save_fixture(svc, pid, "01")
    root = f"/api/projects/{pid}/workspace"
    with creator_client(monkeypatch) as client:
        response = client.get(root + "/failure-patterns")
        assert response.status_code == 200
        pattern = response.json()["patterns"][0]
        path = root + f"/failure-patterns/{pattern['id']}/candidate"
        assert client.post(path, json={"expected_digest": "0" * 64}).status_code == 409
        response = client.post(path, json={"expected_digest": pattern["digest"]})
        assert response.status_code == 201 and response.json()["status"] == "draft"
        assert client.get(f"/api/projects/{other}/workspace/failure-patterns").json()["patterns"] == []
        assert client.post(f"/api/projects/{other}/workspace/failure-patterns/{pattern['id']}/candidate",
                           json={"expected_digest": pattern["digest"]}).status_code == 404
        item = client.get(root + "/skill-candidates").json()[0]
        assert item["source_evidence"]["digest"] == pattern["digest"]
        assert len(item["evaluation_scope"]["holdout"]) == 4
    calls = []
    class Client:
        def request(self, *args):
            calls.append(args)
    execute(parser().parse_args(["failure-patterns", pid]), Client())
    execute(parser().parse_args(["failure-candidate", pid, pattern["id"], "--digest", pattern["digest"]]), Client())
    assert calls == [("GET", root + "/failure-patterns"),
                     ("POST", path, {"expected_digest": pattern["digest"]})]
