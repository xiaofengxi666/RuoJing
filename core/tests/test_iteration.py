import asyncio
import copy
import hashlib
import json

import pytest

from conftest import creator_client, reply
from ruojing.events import now
from ruojing.iteration import FeedbackIn, ValidationBrief, feedback_items, iteration_prompt, save_feedback
from ruojing.library import LibraryConflict
from ruojing.quality import quality_snapshot
from ruojing.runtime.team import Team
from ruojing.storage import Storage
from ruojing.submissions import RunInput


def brief(**overrides):
    return dict(question="资源不足时是否产生有意义的选择", features=["收集资源", "建造与防守"], excluded="商店与装备",
                keep_if="玩家主动尝试不同策略", change_if="玩家始终重复一个选择", max_tokens=None, **overrides)


def feedback(revision, **overrides):
    return dict(request_id="test-feedback", expected_revision=revision, reviewer="观察者", player="other", understanding="with_help",
                replay="yes", observations="第二波攻击时不理解防守入口", highlights="资源不足时开始权衡", decision="adjust",
                reason="先改善提示再观察策略", next_change="为防守按钮补充资源消耗提示", confirmed=True) | overrides


@pytest.fixture
def http(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path / "data"))
    with creator_client(monkeypatch) as client:
        yield client


def project(http):
    response = http.post("/api/projects", json=dict(name="原型", engine="web", dimension="2d", validation_brief=brief()))
    assert response.status_code == 200, response.text
    p = response.json()
    return p, "/api/projects/" + p["id"] + "/iterations"


@pytest.mark.parametrize("patch", [dict(features=[]), dict(features=["甲甲"] * 4), dict(features=["甲甲", " 甲甲 "]),
    dict(features=["  "]), dict(question=" "), dict(keep_if=""), dict(change_if=""), dict(max_tokens=True),
    dict(max_tokens=0), dict(max_tokens=1.5), dict(max_tokens=100000001)])
def test_validation_brief_rejects_invalid_scope_and_budget(patch):
    with pytest.raises(ValueError):
        ValidationBrief.model_validate(brief() | patch)


def test_run_input_rejects_forged_feedback_and_accepts_typed_brief():
    with pytest.raises(ValueError):
        RunInput(prompt="修改提示", iteration_feedback={"reviewer": "invented"})
    value = RunInput(prompt="验证玩法", creation_stage="prototype", validation_brief=brief())
    assert value.validation_brief.features == ["收集资源", "建造与防守"]
    with pytest.raises(ValueError):
        RunInput(prompt="验证玩法", creation_stage="unknown")


def test_feedback_is_authenticated_persistent_idempotent_and_bound_to_history(http):
    p, url = project(http)
    assert p["creation_stage"] == "prototype"
    store = http.app.state.services.storage
    revision = http.get(url).json()["current_revision"]
    body = feedback(revision)
    assert http.get(url, headers={"Authorization": ""}).status_code == 401
    assert http.post(url, json=body | {"confirmed": False}).status_code == 422
    assert http.post(url, json=body | {"reviewer": " "}).status_code == 422
    response = http.post(url, json=body)
    assert response.status_code == 201, response.text
    saved = response.json()
    assert saved["revision"] == revision
    version = store.history.get(p["id"], saved["version_id"])
    assert version["revision"] == revision and not version["accepted"]
    assert http.post(url, json=body).json()["id"] == saved["id"]
    assert len(http.get(url).json()["items"]) == 1
    assert len(store.memory.list(p["id"])) == 1
    assert store.memory.list(p["id"])[0]["feedback_id"] == saved["id"]
    assert http.post(url, json=body | {"reason": "另一个决定"}).status_code == 409
    reopened = Storage(store.root.parent)
    assert feedback_items(reopened, p["id"])[0]["id"] == saved["id"]
    draft = http.get(url + "/" + saved["id"] + "/draft")
    assert draft.status_code == 200 and saved["id"] in draft.json()["text"]
    assert draft.json()["feedback_id"] == saved["id"]
    assert "\n" in draft.json()["text"]
    assert store.list_runs(p["id"]) == []  # Saving feedback and drafting never invokes models.


def test_stale_feedback_does_not_authorize_new_version_and_restore_revalidates(http):
    p, url = project(http)
    store = http.app.state.services.storage
    revision = http.get(url).json()["current_revision"]
    saved = http.post(url, json=feedback(revision)).json()
    store.write_game_file(p["id"], "extra.txt", "changed")
    assert http.get(url).json()["items"][0]["stale"]
    assert http.get(url + "/" + saved["id"] + "/draft").status_code == 409
    assert http.post(url, json=feedback(revision, request_id="new")).status_code == 409
    assert http.post(url, json=feedback(revision)).json()["id"] == saved["id"]  # Safe retry of an already saved observation.
    store.history.restore(p["id"], saved["version_id"], store.game_revision(p["id"]))
    assert not http.get(url).json()["items"][0]["stale"]
    assert http.get(url + "/" + saved["id"] + "/draft").status_code == 200


def test_stop_decision_is_remembered_and_never_generates_a_task(http):
    p, url = project(http)
    revision = http.get(url).json()["current_revision"]
    assert http.post(url, json=feedback(revision, decision="stop")).status_code == 422
    assert http.get(url).json()["items"] == []
    saved = http.post(url, json=feedback(revision, decision="stop", next_change="")).json()
    assert http.get(url + "/" + saved["id"] + "/draft").status_code == 400
    store = http.app.state.services.storage
    assert store.memory.list(p["id"])[0]["kind"] == "rejected"
    other, other_url = project(http)
    assert other["id"] != p["id"]
    assert http.get(other_url + "/" + saved["id"] + "/draft").status_code == 400
    assert http.post(url, json=feedback(revision, request_id="invalid", next_change="")).status_code == 422


def test_active_run_and_project_lease_block_feedback(http):
    from ruojing.runtime.rollout import RunLease
    p, url = project(http)
    store = http.app.state.services.storage
    revision = store.game_revision(p["id"])
    run = dict(id="run_fixture", project_id=p["id"], status="awaiting_approval", created_at=now())
    store.save_run(run)
    assert http.post(url, json=feedback(revision)).status_code == 409
    store.save_run(run | {"status": "cancelled"})
    lease = RunLease(store.project_dir(p["id"]) / "runtime" / "project")
    try:
        assert http.post(url, json=feedback(revision)).status_code == 409
    finally:
        lease.close()
    assert http.post(url, json=feedback(revision)).status_code == 201


def test_disabled_memory_does_not_collect_feedback(http):
    p, url = project(http)
    http.app.state.services.settings.update({"memory": {"enabled": False}})
    saved = http.post(url, json=feedback(http.get(url).json()["current_revision"]))
    assert saved.status_code == 201
    assert http.app.state.services.storage.memory.list(p["id"]) == []


@pytest.mark.parametrize('limit, expected', [(None, 6000), (4000, 4000), (20000, 10000)])
def test_stage_brief_feedback_and_budget_are_frozen_in_real_submission(services, limit, expected):
    svc = services(lambda *_: reply("完成"))
    pid = svc.storage.create_project("iteration", "web", "2d", creation_stage="prototype")["id"]
    svc.storage.write_game_file(pid, "index.html", "<h1>play</h1>")
    saved = save_feedback(svc.storage, pid, FeedbackIn(**feedback(svc.storage.game_revision(pid))))
    svc.settings.update({"agent": {"max_run_tokens": 6000}})

    async def scenario():
        team = Team(svc)
        async def hold(_):
            await asyncio.Event().wait()
        team._execute = hold
        body = RunInput(prompt="调整提示并复验", mode="expert", role="web_engineer", quality="high", feedback_id=saved["id"],
                        validation_brief=brief() | {"max_tokens": 10000}, max_run_tokens=limit)
        run = team.gateway.submit(pid, body, request_id="iteration")
        try:
            assert run["creation_stage"] == "prototype"
            assert run["runtime_settings"]["max_run_tokens"] == expected
            assert svc.settings.get('agent.max_run_tokens') == 6000
            assert not run["production"]["polish"] and run["quality"] == "high"
            assert run["iteration_feedback"]["id"] == saved["id"]
            assert team.gateway.submit(pid, body, request_id="iteration") is run
            original = copy.deepcopy(run["validation_brief"])
            body.validation_brief.question = "已经修改的问题"
            svc.storage.update_project(pid, creation_stage="deliver", validation_brief=None)
            assert run["validation_brief"] == original
            assert "验证玩法" in team._system(team._roles(run)["web_engineer"], svc.storage.get_project(pid), run)
            assert "不能把自动运行通过" in iteration_prompt(run)
            from ruojing.tools.builtin import read_project, NoArgs
            context = await read_project(team._ctx(run, "test", "web_engineer"), NoArgs())
            assert context["iteration"]["creation_stage"] == "prototype"
            assert context["iteration"]["validation_brief"] == original
            version = svc.storage.history.capture(pid, kind="run_end", label="验证目标", run=run)
            assert version["evidence"]["validation_brief"] == original
            assert version["evidence"]["feedback_id"] == saved["id"]
        finally:
            await team.cancel(run["id"])
    asyncio.run(scenario())


def test_tiny_validation_budget_pauses_before_model_call(services):
    svc = services(lambda *_: reply("不能发出此请求"))
    pid = svc.storage.create_project("budget", "web", "2d")["id"]
    async def scenario():
        team = Team(svc)
        run = team.start(pid, "验证移动", mode="expert", role="web_engineer", creation_stage="prototype",
                         validation_brief=brief() | {"max_tokens": 1})
        await team.active[run["id"]]
        assert run["status"] == "interrupted", run["error"]
        assert run["pause_reason"] == "run_token_budget"
        assert svc.model.requests == []
    asyncio.run(scenario())


def test_legacy_requests_and_quality_keep_their_previous_behavior(services):
    svc = services(lambda *_: reply("完成"))
    pid = svc.storage.create_project("legacy", "web", "2d")["id"]
    assert "creation_stage" not in svc.storage.get_project(pid)
    assert quality_snapshot("high", svc.settings)["polish"]
    assert not quality_snapshot("high", svc.settings, stage="prototype")["polish"]
    async def scenario():
        team = Team(svc)
        async def hold(_):
            await asyncio.Event().wait()
        team._execute = hold
        legacy = dict(prompt="原有请求", mode="expert", role="web_engineer", team_id=None, skill_ids=None,
                      quality=None, review_plan=False, goal_mode=False, knowledge_enabled=True,
                      attachments=[], workflow="auto", workflow_steps=[], production_route=None)
        body = RunInput(**legacy)
        expected = hashlib.sha256(json.dumps(legacy, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        run = team.gateway.submit(pid, body, request_id="legacy")
        try:
            assert run["submission"]["fingerprint"] == expected
            assert "creation_stage" not in run
            assert team.gateway.submit(pid, body, request_id="legacy") is run
        finally:
            await team.cancel(run["id"])
    asyncio.run(scenario())
