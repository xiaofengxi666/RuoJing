import asyncio
import json

import pytest

from conftest import creator_client, reply
from ruojing.library import Library, LibraryConflict, SkillInput
from ruojing.skilldev import CandidateInput, EvaluationInput, gate
from ruojing.workspaces import WorkspaceSkillInput


def fields(text="先验证重开状态，再提交"):
    return dict(name="状态回归", description="Web 游戏状态变更", instructions=text,
                activation="always", engines=["web"], roles=["web_engineer"])


@pytest.mark.parametrize("resource", ["roles/web_engineer.md", "tool-guides.json", "lifecycle.json"])
def test_skill_evaluation_fingerprint_tracks_loaded_configuration(tmp_path, monkeypatch, resource):
    from ruojing import skilldev
    from ruojing.runtime import harness

    bundle = tmp_path / "bundle"
    harness.export_default(bundle, "fixture")
    monkeypatch.setattr(skilldev, "load_harness", lambda: harness.load_harness("fixture", directory=bundle))
    before, _ = skilldev.harness()
    path = bundle / resource
    if resource.endswith(".md"):
        path.write_text(path.read_text("utf-8") + "\n复核本轮移动输入。", encoding="utf-8")
    else:
        data = json.loads(path.read_text("utf-8"))
        if resource == "lifecycle.json":
            data["peer_review"]["enabled"] = not data["peer_review"]["enabled"]
        else:
            data["guides"]["read_file"]["instructions"] += "复核文件路径。"
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    after, _ = skilldev.harness()
    assert after["harness_sha"] != before["harness_sha"]
    assert after["sha256"] != before["sha256"]
    assert after["suite"] == before["suite"]


def test_skill_versions_restore_conflicts_and_frozen_snapshots(services):
    svc = services(lambda *_: reply("unused"))
    project = svc.storage.create_project("versions", "web", "2d")
    pid = project["id"]
    first = svc.workspaces.save_skill(pid, WorkspaceSkillInput(**fields("v1")))
    frozen = svc.context_snapshot(project, "test")
    second = svc.workspaces.save_skill(pid, WorkspaceSkillInput(**fields("v2"), expected_version=1), first["id"])
    restored = svc.workspaces.restore_skill(pid, first["id"], 1, 2)
    assert restored["version"] == 3 and restored["instructions"] == "v1"
    assert restored["origin"]["restored_from"] == 1
    assert [s["instructions"] for s in svc.workspaces.skill_versions(pid, first["id"])] == ["v1", "v2", "v1"]
    assert next(s for s in frozen["skills"] if s["id"] == first["id"])["version"] == 1
    with pytest.raises(LibraryConflict):
        svc.workspaces.restore_skill(pid, first["id"], 1, second["version"])
    other = svc.storage.create_project("other", "web", "2d")["id"]
    with pytest.raises(KeyError):
        svc.workspaces.skill_versions(other, first["id"])
    assert "skill_versions" not in svc.context_snapshot(project, "test")["workspace"]
    restarted = services(lambda *_: reply("unused"))
    assert restarted.workspaces.skill_versions(pid, first["id"])[1]["instructions"] == "v2"

    shared = svc.library.save("skills", SkillInput(**fields("shared1")))
    svc.library.save("skills", SkillInput(**fields("shared2"), expected_version=1), shared["id"])
    svc.library.toggle_skill(shared["id"], False)
    restored = svc.library.restore_skill(shared["id"], 1, 3)
    assert restored["enabled"] and restored["version"] == 4
    assert [s["version"] for s in Library(svc.settings.path.parent).skill_versions(shared["id"])] == [1, 2, 3, 4]
    svc.library.delete("skills", shared["id"], 4)
    assert len(svc.library.skill_versions(shared["id"])) == 4


def passing(case="fix", arm="candidate"):
    return dict(case=case, arm=arm, repetition=1, mode="live", replayed=False, success=True, run_status="completed",
                model_requests=2, model_responses=2, usage_complete=True,
                usage={"prompt_tokens": 100, "completion_tokens": 20}, skill_used=True,
                after={"passed": True, "checks": {"independent-win": True}})


@pytest.mark.parametrize("change", [dict(replayed=True), dict(mode="self-check"), dict(usage_complete=False),
    dict(skill_used=False), dict(timed_out=True), dict(error_type="TransportFailure"),
    dict(success=False), dict(after={"checks": {}}), dict(model_responses=0)])
def test_gate_does_not_accept_replay_unknown_unused_or_missing_checks(change):
    candidate = {**passing(), **change}
    assert not gate([passing(arm="baseline"), candidate], [("fix", 1, arm) for arm in ("baseline", "candidate")])["eligible"]


def test_gate_keeps_complete_denominator_and_checks_regression():
    base = passing(arm="baseline")
    candidate = passing()
    expected = [("fix", 1, arm) for arm in ("baseline", "candidate")]
    assert not gate([], [])["eligible"]
    assert gate([base, candidate], expected)["eligible"]
    assert not gate([{**base, "run_status": "interrupted", "success": False}, candidate], expected)["eligible"]
    assert not gate([{**base, "run_status": "failed", "request_limit_hit": True}, candidate], expected)["eligible"]
    assert not gate([candidate], expected)["eligible"]
    assert not gate([base, candidate, candidate], expected)["eligible"]
    base["after"]["checks"]["old-passing-check"] = True
    assert not gate([base, candidate], expected)["eligible"]


def test_candidates_isolated_real_runner_contract_publish_and_rollback(services, monkeypatch):
    svc = services(lambda *_: reply("unused"))
    project = svc.storage.create_project("evolution", "web", "2d")
    svc.settings.update({"llm": {"base_url": "http://localhost:9999/v1"}})
    pid = project["id"]
    old = svc.workspaces.save_skill(pid, WorkspaceSkillInput(**fields("original")))
    item = svc.skilldev.create(pid, CandidateInput(skill=WorkspaceSkillInput(**fields("candidate")),
        target_id=old["id"], expected_version=1))
    assert "candidate" not in json.dumps(svc.context_snapshot(project, "task"))
    with pytest.raises(ValueError, match="真实 A/B"):
        svc.skilldev.publish(pid, item["id"], 1)
    monkeypatch.setattr(svc.engines["web"], "browser", lambda: "test-browser")
    folders, seen = [], []
    async def runner(case, spec, output, browser, cfg, args, *, skill, on_model_call):
        folders.append(output)
        seen.append(skill["instructions"])
        assert args.max_run_tokens == 10000 and args.max_requests == 2
        assert output != svc.storage.game_dir(pid)
        return passing(case["id"])
    monkeypatch.setattr("ruojing.benchmark.run_case", runner)
    async def exercise():
        running = svc.skilldev.start(pid, item["id"], EvaluationInput(expected_version=1, max_requests=2, max_run_tokens=10000))
        assert running["status"] == "evaluating"
        with pytest.raises(LibraryConflict):
            svc.skilldev.start(pid, item["id"], EvaluationInput(expected_version=2))
        await asyncio.gather(*list(svc.skilldev.jobs.values()))
    asyncio.run(exercise())
    assert len(folders) == len(set(folders)) == 10 and seen == ["original", "candidate"] * 5
    evaluated = svc.skilldev.list(pid)[0]
    assert evaluated["gate"]["eligible"] and evaluated["status"] == "evaluated"
    report = svc.skilldev.report(pid, item["id"])
    assert len(report["harness"]["holdout"]) == 4 and len(report["records"]) == 10
    assert svc.workspaces.get(pid)["skills"][0]["instructions"] == "original"
    released = svc.skilldev.publish(pid, item["id"], evaluated["version"])
    assert released["instructions"] == "candidate" and released["version"] == 2
    assert svc.skilldev.list(pid)[0]["status"] == "published"
    assert released["origin"]["candidate_id"] == item["id"]
    with pytest.raises(LibraryConflict):
        svc.skilldev.publish(pid, item["id"], evaluated["version"])
    assert svc.workspaces.restore_skill(pid, old["id"], 1, 2)["instructions"] == "original"
    assert svc.workspaces.get(pid)["skill_candidates"][0]["status"] == "published"


def test_publication_rejects_stale_base_and_corrupt_report(services, monkeypatch):
    svc = services(lambda *_: reply("unused"))
    pid = svc.storage.create_project("stale", "web", "2d")["id"]
    svc.settings.update({"llm": {"base_url": "http://localhost:9999/v1"}})
    old = svc.workspaces.save_skill(pid, WorkspaceSkillInput(**fields()))
    item = svc.skilldev.create(pid, CandidateInput(skill=WorkspaceSkillInput(**fields("candidate")),
        target_id=old["id"], expected_version=1))
    monkeypatch.setattr(svc.engines["web"], "browser", lambda: "test-browser")
    async def runner(case, *args, **kwargs):
        return passing(case["id"])
    monkeypatch.setattr("ruojing.benchmark.run_case", runner)
    async def exercise():
        svc.skilldev.start(pid, item["id"], EvaluationInput(expected_version=1))
        await asyncio.gather(*list(svc.skilldev.jobs.values()))
    asyncio.run(exercise())
    item = svc.skilldev.list(pid)[0]
    from ruojing import skilldev
    identity, spec = skilldev.harness()
    with monkeypatch.context() as changed:
        changed.setattr(skilldev, "harness", lambda: ({**identity, "sha256": "changed"}, spec))
        with pytest.raises(LibraryConflict, match="评测条件"):
            svc.skilldev.publish(pid, item["id"], item["version"])
    svc.workspaces.save_skill(pid, WorkspaceSkillInput(**fields("concurrent edit"), expected_version=1), old["id"])
    with pytest.raises(LibraryConflict):
        svc.skilldev.publish(pid, item["id"], item["version"])
    assert svc.skilldev.list(pid)[0]["status"] == "evaluated"  # Failed transaction never marks it published.
    report = svc.skilldev.report(pid, item["id"])
    path = svc.skilldev._root(pid, item["id"]) / report["id"] / "report.json"
    report["candidate_hash"] = "changed"
    path.write_text(json.dumps(report), "utf-8")
    with pytest.raises(ValueError, match="校验失败"):
        svc.skilldev.publish(pid, item["id"], item["version"])


def test_candidate_api_auth_scope_and_history(services, monkeypatch):
    from ruojing.services import Services
    svc = services(lambda *_: reply("unused"))
    monkeypatch.setattr(Services, "create", lambda: svc)
    pid = svc.storage.create_project("api", "web", "2d")["id"]
    root = f"/api/projects/{pid}/workspace"
    with creator_client(monkeypatch) as client:
        candidate = client.post(root + "/skill-candidates", json={"skill": fields()})
        assert candidate.status_code == 201
        item = candidate.json()
        assert client.post(root + f"/skill-candidates/{item['id']}/publish", json={"expected_version": 1}).status_code == 422
        assert client.get(root + "/skill-candidates", headers={"Authorization": "invalid"}).status_code == 401
        active = client.post(root + "/skills", json=fields()).json()
        updated = client.put(root + "/skills/" + active["id"], json={**fields("next"), "expected_version": 1}).json()
        assert updated["version"] == 2
        assert len(client.get(root + f"/skills/{active['id']}/versions").json()) == 2
        assert client.post(root + f"/skills/{active['id']}/restore", json={"version": 1, "expected_version": 2}).json()["version"] == 3
        assert "skill_versions" not in client.get(f"/api/projects/{pid}/workspace").json()


def test_failed_evaluation_is_durable_not_publishable_and_does_not_leak_credentials(services, monkeypatch):
    svc = services(lambda *_: reply("unused"))
    pid = svc.storage.create_project("failed-eval", "web", "2d")["id"]
    svc.settings.update({"llm": {"base_url": "http://localhost:9999/v1", "api_key": "fixture-secret-marker"}})
    item = svc.skilldev.create(pid, CandidateInput(skill=WorkspaceSkillInput(**fields())))
    monkeypatch.setattr(svc.engines["web"], "browser", lambda: "test-browser")
    async def failed(*args, **kwargs):
        raise RuntimeError("fixture-secret-marker")
    monkeypatch.setattr("ruojing.benchmark.run_case", failed)
    async def scenario():
        svc.skilldev.start(pid, item["id"], EvaluationInput(expected_version=1))
        await asyncio.gather(*list(svc.skilldev.jobs.values()))
    asyncio.run(scenario())
    item = svc.skilldev.list(pid)[0]
    assert item["status"] == "failed" and not item["gate"]["eligible"]
    report = svc.skilldev.report(pid, item["id"])
    assert report["error_type"] == "RuntimeError" and "fixture-secret-marker" not in json.dumps(report)
    with pytest.raises(ValueError):
        svc.skilldev.publish(pid, item["id"], item["version"])
    restarted = services(lambda *_: reply("unused"))
    assert restarted.skilldev.list(pid)[0]["status"] == "failed"
