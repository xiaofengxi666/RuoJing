"""Offline restart scenarios with synthetic provider tasks; no paid service calls."""
import asyncio
import json

import httpx
import pytest

from conftest import call, reply, tool_results
from ruojing.modeling.gltf import write_glb
from ruojing.operations import OperationError
from ruojing.providers import model3d
from ruojing.providers.task_receipts import observe, reconnectable
from ruojing.runtime.rollout import JournalError, RecoveryRequired, SessionJournal, rollout_dir
from ruojing.runtime.team import Team
from ruojing.runtime.tools import registry

GLB = write_glb({"asset": {"version": "2.0"}}, None)
SECRET = "synthetic-provider-key-never-send"


class Remote:
    def __init__(self, provider):
        self.provider = provider
        self.posts, self.gets = [], []
        self.uploads = self.downloads = 0
        self.break_at = None
        self.download_status = 200
        self.submit_status = 200
        self.reject_input = False
        self.terminal_failure = False
        self.poll_error_stage = None

    def interrupt(self, point):
        if self.break_at == point:
            self.break_at = None
            raise asyncio.CancelledError

    def __call__(self, request):
        path = request.url.path
        if request.url.host == "fixture.invalid":
            self.downloads += 1
            return httpx.Response(self.download_status, content=GLB)
        if path == "/v3/files":
            self.uploads += 1
            return httpx.Response(200, json={"code": 0, "data": {"file_token": "synthetic-file"}})
        if request.method == "POST":
            body = json.loads(request.content)
            stage = ("image" if "image-to" in path else "text") if self.provider == "tripo" else body.get("mode", "image")
            self.posts.append(stage)
            self.interrupt(("post", stage))  # The server accepted work, but the response was lost.
            if self.reject_input and "input" in body:
                return httpx.Response(400, json={"code": 2003, "message": "use file_token"})
            if self.submit_status != 200:
                return httpx.Response(self.submit_status, text="submission response unavailable")
            return httpx.Response(200, json={"code": 0, "data": {"task_id": "synthetic-" + stage}}
                                  if self.provider == "tripo" else {"result": "synthetic-" + stage})
        stage = path.rsplit("synthetic-", 1)[1]
        self.gets.append(stage)
        self.interrupt(("get", stage))
        if self.poll_error_stage == stage:
            self.poll_error_stage = None
            return httpx.Response(503, text="synthetic polling interruption")
        if self.provider == "tripo":
            return httpx.Response(200, json={"code": 0, "data": {
                "status": "failed" if self.terminal_failure else "success",
                "output": {"model_url": "https://fixture.invalid/model.glb"}}})
        return httpx.Response(200, json={"status": "FAILED" if self.terminal_failure else "SUCCEEDED",
                                       "model_urls": {"glb": "https://fixture.invalid/model.glb"}})


@pytest.fixture
def remote(monkeypatch):
    original = httpx.AsyncClient

    def install(provider):
        server = Remote(provider)
        monkeypatch.setattr(model3d.httpx, "AsyncClient",
                            lambda **kw: original(transport=httpx.MockTransport(server), **kw))
        return server, model3d.PROVIDERS[provider]({"api_key": SECRET})
    return install


def invoke(provider, records, *, reconnect=False, **arguments):
    with observe(records.append, history=list(records) if reconnect else (), reconnect=reconnect):
        return asyncio.run(provider.generate(**arguments))


@pytest.mark.parametrize("provider,mode", [("tripo", "text"), ("tripo", "image"), ("meshy", "image")])
def test_restart_reuses_remote_task_without_post_or_upload(remote, tmp_path, provider, mode):
    server, backend = remote(provider)
    image = tmp_path / "fixture.png"
    image.write_bytes(b"synthetic image contents")
    args = {"image": image} if mode == "image" else {"prompt": "synthetic game prop"}
    records = []
    server.break_at = ("get", mode)
    with pytest.raises(asyncio.CancelledError):
        invoke(backend, records, **args)
    assert reconnectable(records)
    assert SECRET not in json.dumps(records) and "synthetic game prop" not in json.dumps(records)
    for _ in range(2):
        server.break_at = ("get", mode)
        with pytest.raises(asyncio.CancelledError):
            invoke(backend, records, reconnect=True, **args)
    result = invoke(backend, records, reconnect=True, **args)
    assert result == model3d.GeneratedModel(GLB, "synthetic-" + mode)
    assert server.posts == [mode] and server.uploads == (1 if (provider, mode) == ("tripo", "image") else 0)
    assert len(records) == 2


@pytest.mark.parametrize("stage", ["preview", "refine"])
def test_meshy_text_reconnects_each_paid_stage_once(remote, stage):
    server, backend = remote("meshy")
    records = []
    server.break_at = ("get", stage)
    with pytest.raises(asyncio.CancelledError):
        invoke(backend, records, prompt="synthetic prop")
    assert reconnectable(records)
    gets_before = len(server.gets)
    result = invoke(backend, records, reconnect=True, prompt="synthetic prop")
    assert result.task_id == "synthetic-refine" and server.posts == ["preview", "refine"]
    if stage == "refine":
        assert server.gets[gets_before:] == ["refine"]  # No dependency on an expired preview.


@pytest.mark.parametrize("provider,stage", [("tripo", "text"), ("meshy", "preview"), ("meshy", "refine")])
def test_lost_post_response_requires_manual_resolution(remote, provider, stage):
    server, backend = remote(provider)
    records = []
    server.break_at = ("post", stage)
    with pytest.raises(asyncio.CancelledError):
        invoke(backend, records, prompt="synthetic prop")
    assert not reconnectable(records)
    posts = list(server.posts)
    with pytest.raises(OperationError, match="不一致"):
        invoke(backend, records, reconnect=True, prompt="synthetic prop")
    assert server.posts == posts


@pytest.mark.parametrize("change", ["prompt", "image", "config", "recipe"])
def test_reconnect_validates_original_inputs_and_configuration(remote, tmp_path, change):
    server, backend = remote("tripo")
    image = tmp_path / "fixture.png"
    image.write_bytes(b"original synthetic input")
    args = {"image": image} if change == "image" else {"prompt": "original synthetic prop"}
    records = []
    server.break_at = ("get", "image" if change == "image" else "text")
    with pytest.raises(asyncio.CancelledError):
        invoke(backend, records, **args)
    if change == "image":
        image.write_bytes(b"changed synthetic input")
    elif change == "prompt":
        args["prompt"] = "different prop"
    elif change == "config":
        backend.config = {"api_key": "another-synthetic-account"}
    else:
        backend.generation_recipe = {"model": "changed recipe"}
    gets = list(server.gets)
    with pytest.raises(OperationError, match="不一致") as error:
        invoke(backend, records, reconnect=True, **args)
    assert error.value.uncertain and server.gets == gets and len(server.posts) == 1


@pytest.mark.parametrize("provider", ["tripo", "meshy"])
def test_failed_download_can_resume_but_terminal_task_failure_is_final(remote, provider):
    server, backend = remote(provider)
    records = []
    server.download_status = 503
    with pytest.raises(httpx.HTTPStatusError) as error:
        invoke(backend, records, prompt="synthetic prop")
    assert error.value.uncertain and reconnectable(records)
    server.download_status = 200
    assert invoke(backend, records, reconnect=True, prompt="synthetic prop").data == GLB
    assert server.posts == (["text"] if provider == "tripo" else ["preview", "refine"])
    server.terminal_failure = True
    with pytest.raises(model3d.Model3DError) as error:
        invoke(backend, records, reconnect=True, prompt="synthetic prop")
    assert not error.value.uncertain and error.value.error_code == "REMOTE_TASK_FAILED"


def test_tripo_explicit_rejection_then_compatible_submission_is_reconnectable(remote, tmp_path):
    server, backend = remote("tripo")
    image = tmp_path / "fixture.png"
    image.write_bytes(b"synthetic image")
    server.reject_input = True
    records = []
    assert invoke(backend, records, image=image).data == GLB
    assert reconnectable(records)
    assert invoke(backend, records, reconnect=True, image=image).data == GLB
    assert server.posts == ["image", "image"] and server.uploads == 1


@pytest.mark.parametrize("provider", ["tripo", "meshy"])
def test_server_submission_error_is_uncertain_and_cannot_auto_resubmit(remote, provider):
    server, backend = remote(provider)
    server.submit_status = 503
    records = []
    with pytest.raises(model3d.Model3DError) as error:
        invoke(backend, records, prompt="synthetic prop")
    assert error.value.uncertain and not reconnectable(records)
    assert len(server.posts) == 1


def make_service(services, monkeypatch):
    svc = services(lambda m, t: reply("synthetic prop ready") if tool_results(m)
                   else reply("", call("generate_3d_model", prompt="synthetic prop")))
    pid = svc.storage.create_project("synthetic recovery fixture", "web", "3d")["id"]
    svc.settings.update({"model3d": {"default": "tripo", "tripo": {"api_key": SECRET}}})
    monkeypatch.setattr(svc.blender, "executable", lambda: None)
    return svc, pid


def test_user_pause_after_asset_submission_reconnects_same_task(services, monkeypatch, remote):
    server, _ = remote("tripo")
    svc, pid = make_service(services, monkeypatch)
    async def run():
        team = Team(svc)
        active = team.start(pid, "generate prop", "expert", "modeler")
        rid = active["id"]
        def pause_after_post(point):
            if point == ("post", "text"):
                team.pause(rid)
        monkeypatch.setattr(server, "interrupt", pause_after_post)
        await team.active[rid]
        assert active["status"] == "interrupted" and active["pause_reason"] == "user_pause"
        assert server.posts == ["text"] and not server.gets
        assert active["pending_calls"][0]["resumable"]
        restarted = Team(svc)
        await restarted.restore()
        assert not restarted.active and not server.gets
        resumed = restarted.resume(rid)
        await restarted.active[rid]
        assert resumed["status"] == "completed", resumed.get("error")
        assert server.posts == ["text"] and server.gets == ["text"] and server.downloads == 1
    asyncio.run(run())


@pytest.mark.parametrize("action", ["resume", "startup", "reconnect", "skip", "retry"])
def test_team_restart_reuses_committed_asset_and_honors_explicit_choices(services, monkeypatch, remote, action):
    server, _ = remote("tripo")
    svc, pid = make_service(services, monkeypatch)
    append = SessionJournal.append

    def interrupted(self, kind, data):
        if kind == "tool.completed" and data.get("call", {}).get("name") == "generate_3d_model":
            raise JournalError("synthetic interruption before completion commit")
        append(self, kind, data)

    async def main():
        monkeypatch.setattr(SessionJournal, "append", interrupted)
        team = Team(svc)
        run = team.start(pid, "generate synthetic prop", "expert", "modeler")
        await team.active[run["id"]]
        assert run["status"] == "interrupted" and len(run["pending_calls"]) == 1
        item = run["pending_calls"][0]
        assert item["resumable"] is True
        first_asset = svc.storage.list_assets(pid)[0]["id"]
        monkeypatch.setattr(SessionJournal, "append", append)
        # A changed default must not redirect recovery to a different paid backend.
        if action not in {"skip", "retry"}:
            svc.settings.update({"model3d": {"default": "meshy"}})
        restored = Team(svc)
        if action == "startup":
            await restored.restore()
        else:
            choices = [dict(session_id=item["session_id"], key=item["key"], decision=action)] if action in {"reconnect", "skip", "retry"} else []
            restored.resume(run["id"], choices)
        await restored.active[run["id"]]
        result = restored.get(run["id"])
        assert result["status"] == "completed", result.get("error")
        assert len(server.posts) == (2 if action == "retry" else 1)
        assert server.downloads == (2 if action == "retry" else 1)
        assets = svc.storage.list_assets(pid)
        assert len(assets) == (2 if action == "retry" else 1)
        assert any(a["id"] == first_asset for a in assets)

    asyncio.run(main())


def test_team_keeps_unknown_submission_pending_without_resubmitting(services, monkeypatch, remote):
    server, _ = remote("tripo")
    svc, pid = make_service(services, monkeypatch)
    server.submit_status = 503

    async def main():
        team = Team(svc)
        run = team.start(pid, "generate synthetic prop", "expert", "modeler")
        await team.active[run["id"]]
        item = run["pending_calls"][0]
        assert run["status"] == "interrupted" and not item.get("resumable")
        restored = Team(svc)
        for _ in range(2):
            assert restored.resume(run["id"])["status"] == "interrupted"
            assert not restored.active
        with pytest.raises(RecoveryRequired):
            restored.resume(run["id"], [dict(session_id=item["session_id"], key=item["key"], decision="reconnect")])
        assert server.posts == ["text"] and not server.gets

    asyncio.run(main())


def test_configuration_mismatch_remains_visible_and_can_recover_after_restoring_it(services, monkeypatch, remote):
    server, _ = remote("tripo")
    svc, pid = make_service(services, monkeypatch)
    server.poll_error_stage = "text"

    async def main():
        team = Team(svc)
        run = team.start(pid, "generate synthetic prop", "expert", "modeler")
        await team.active[run["id"]]
        svc.settings.update({"model3d": {"tripo": {"api_key": "changed-synthetic-account"}}})
        restored = Team(svc)
        restored.resume(run["id"])
        await restored.active[run["id"]]
        result = restored.get(run["id"])
        assert result["status"] == "interrupted"
        assert "不一致" in result["pending_calls"][0]["message"]
        assert server.posts == ["text"] and server.gets == ["text"]
        svc.settings.update({"model3d": {"tripo": {"api_key": SECRET}}})
        restored.resume(run["id"])
        await restored.active[run["id"]]
        assert restored.get(run["id"])["status"] == "completed"
        assert server.posts == ["text"] and server.gets == ["text", "text"]

    asyncio.run(main())


def test_journal_receipt_epochs_and_legacy_calls_require_explicit_decisions(tmp_path, remote):
    server, backend = remote("tripo")
    records = []
    invoke(backend, records, prompt="synthetic prop")
    identity = dict(project_id="synthetic", run_id="run_fixture", session_id="task:fixture", role="modeler")
    journal = SessionJournal(tmp_path, identity)
    started = dict(key="1:0", call={"name": "generate_3d_model", "arguments": "{}", "id": "synthetic-call"})
    journal.append("tool.started", started)
    for record in records:
        journal.append(record["event"], {**record, "key": "1:0"})
    journal = SessionJournal.existing(journal.path)
    assert journal.pending(registry)[0]["resumable"]
    journal.resolve("1:0", "reconnect")
    journal.append("tool.started", started)
    assert journal.can_reconnect("1:0")  # Interrupted reconnect keeps its original receipt epoch.
    # A new explicit approval may be required if the project changed. It must not turn reconnect into a fresh POST.
    journal.append("tool.approval_required", {**started, "approval_target": "synthetic-approval"})
    assert not journal.pending(registry)[0].get("resumable")
    journal.resolve("1:0@approval:synthetic-approval", "retry")
    journal.append("tool.started", started)
    assert journal.reconnecting("1:0") and journal.can_reconnect("1:0")
    journal.resolve("1:0", "retry")
    journal.append("tool.started", started)
    assert not journal.can_reconnect("1:0") and not journal.provider_records("1:0")
    journal.append("provider.task", {"key": "1:0", "provider": "tripo", "operation": "generation/text-to-model", "task_id": "legacy"})
    assert not journal.pending(registry)[0].get("resumable")
    with pytest.raises(RecoveryRequired):
        journal.resolve("1:0", "reconnect")


def test_altered_local_asset_is_downloaded_again_without_generating(services, monkeypatch, remote):
    server, _ = remote("tripo")
    svc, pid = make_service(services, monkeypatch)
    records = []
    with observe(records.append):
        asset = asyncio.run(svc.generate_model(pid, prompt="synthetic prop"))
    svc.storage.asset_path(pid, asset).write_bytes(b"modified synthetic model")
    with observe(records.append, history=records, reconnect=True):
        recovered = asyncio.run(svc.generate_model(pid, prompt="synthetic prop"))
    assert server.posts == ["text"] and server.downloads == 2
    assert recovered["id"] != asset["id"] and svc.storage.asset_path(pid, recovered).read_bytes() == GLB


@pytest.mark.parametrize("provider,stage", [("tripo", "text"), ("meshy", "preview"), ("meshy", "refine")])
def test_team_reconnects_pending_generation_after_polling_failure(services, monkeypatch, remote, provider, stage):
    server, _ = remote(provider)
    svc, pid = make_service(services, monkeypatch)
    svc.settings.update({"model3d": {"default": provider, provider: {"api_key": SECRET}}})
    server.poll_error_stage = stage

    async def main():
        team = Team(svc)
        run = team.start(pid, "generate synthetic prop", "expert", "modeler")
        await team.active[run["id"]]
        assert run["status"] == "interrupted" and run["pending_calls"][0]["resumable"]
        assert svc.storage.list_assets(pid) == []
        restored = Team(svc)
        restored.resume(run["id"])
        await restored.active[run["id"]]
        assert restored.get(run["id"])["status"] == "completed"
        assets = svc.storage.list_assets(pid)
        assert len(assets) == 1
        assert assets[0]["meta"]["provider_task_id"] == "synthetic-" + ("text" if provider == "tripo" else "refine")
        assert server.posts == (["text"] if provider == "tripo" else ["preview", "refine"])
        journals = [SessionJournal.existing(p) for p in rollout_dir(svc.storage, pid, run["id"]).glob("*.jsonl")]
        assert not any(j.pending(registry) for j in journals)

    asyncio.run(main())
