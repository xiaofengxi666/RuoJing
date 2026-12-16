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
    assert [row["run_id"] for row in before["patterns"][0]["evidence"]] == [second["id"], first["id"]]
    svc.storage.rebuild_run_index()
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
    from unittest.mock import patch
    with patch.object(svc.storage, "_load_run_file", wraps=svc.storage._load_run_file) as read:
        report = analyze(svc.storage, pid)
    assert [call.args[0].stem for call in read.call_args_list] == ["run_fixture_04", "run_fixture_03"]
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


def test_mobile_failure_opens_old_tie_and_new_regression_in_the_same_project(services, monkeypatch):
    from ruojing.benchmark import expected_check_names
    from ruojing.services import Services
    from ruojing.skilldev import digest, gate, harness
    from ruojing.storage import _write_json
    svc = services(lambda *_: reply("unused"))
    monkeypatch.setattr(Services, "create", lambda: svc)
    pid = svc.storage.create_project("mobile", "web", "2d")["id"]
    other = svc.storage.create_project("other", "web", "2d")["id"]
    issue = dict(severity="major", owner="web_engineer", detail="手机页面溢出，触控目标过小")
    tasks = [dict(id="qa", role="qa", status="completed", qa=dict(issues=[issue]))]
    save_fixture(svc, pid, "01", tasks=tasks)
    pattern, = analyze(svc.storage, pid)["patterns"]
    candidate = svc.skilldev.create_from_failure(pid, pattern["id"], pattern["digest"])
    cid = candidate["id"]
    workspace = svc.workspaces.get(pid)
    item = workspace["skill_candidates"][0]
    identity, spec = harness()
    case = "fix-mobile-layout"
    expected = [(case, 1, arm) for arm in ("baseline", "candidate")]
    names = expected_check_names(next(c["acceptance"] for c in spec["cases"] if c["id"] == case))
    limits = dict(max_requests=8, max_run_tokens=80000)
    failures = ["mobile/core/layout", "mobile/core/touch-targets"]
    for eid, baseline_passes in (("eval_old", False), ("eval_new", True)):
        records = []
        for _, rep, arm in expected:
            checks = dict.fromkeys(names, True)
            if arm == "candidate" or not baseline_passes:
                checks.update(dict.fromkeys(failures, False))
            records.append(dict(case=case, arm=arm, repetition=rep, mode="live", engine="web", before_revision="seed",
                run_status="completed", model_requests=2, model_responses=2, usage_complete=True,
                usage=dict(prompt_tokens=100, completion_tokens=20), success=all(checks.values()), skill_used=True,
                suite_sha=identity["suite"], web_runtime_sha=identity["web_runtime_sha"],
                **{k: identity[k] for k in ("runtime_sha", "tool_schema_sha", "harness_sha")},
                after=dict(evaluated=True, checks=checks)))
        decision = gate(records, expected, spec=spec, identity=identity, limits=limits)
        report = dict(id=eid, records=records, expected=expected, harness=identity, limits=limits,
                      baseline_hash=digest(None), candidate_hash=digest(item["skill"]),
                      gate=decision if baseline_passes else {"eligible": False})
        _write_json(svc.skilldev._root(pid, cid) / eid / "report.json", report)
        item["evaluations"].append(dict(id=eid, checksum=digest(report), status="evaluated", engine="web",
            finished_at=eid, verdict=decision["delivery_effect"]["verdict"]))
    item.update(active_evaluation="eval_new", status="evaluated")
    svc.workspaces.save(pid, workspace)
    save_fixture(svc, pid, "02", tasks=tasks)
    save_fixture(svc, pid, "03", tasks=[dict(id="art", role="artist", error="missing art", status="failed")])
    path = f"/api/projects/{pid}/workspace"
    with creator_client(monkeypatch) as client:
        patterns = client.get(path + "/failure-patterns").json()["patterns"]
        mobile = next(p for p in patterns if p["role"] == "web_engineer")
        assert mobile["digest"] != pattern["digest"]
        assert {e["verdict"] for e in mobile["comparisons"]} == {"持平", "退化"}
        assert not next(p for p in patterns if p["role"] == "artist")["comparisons"]
        report_path = path + f"/skill-candidates/{cid}/report"
        old = client.get(report_path, params={"evaluation_id": "eval_old"}).json()
        assert old["candidate_hash"] == digest(item["skill"]) and old["id"] == "eval_old"
        assert old["gate"] == {"eligible": False}
        pair, = old["derived_delivery"]["delivery_pairs"]
        assert pair["verdict"] == "持平" and not (pair["gained_checks"] or pair["regressed_checks"])
        for arm in ("baseline", "candidate"):
            assert pair[arm]["failed_checks"] == failures and pair[arm]["passed_checks"] == 38
            assert pair[arm]["requests"] == 2 and pair[arm]["total_tokens"] == 120
        assert client.get(report_path).json()["gate"]["delivery_pairs"][0]["regressed_checks"] == failures
        assert client.get(report_path, params={"evaluation_id": "eval_foreign"}).status_code == 404
        assert client.get(report_path.replace(pid, other), params={"evaluation_id": "eval_old"}).status_code == 404
    assert svc.model.requests == []
