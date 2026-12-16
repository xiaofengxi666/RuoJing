"""Restart the real maker between device routes and inspect its next multimodal request."""
import asyncio
import base64
import hashlib
import json
from types import SimpleNamespace

import pytest

from conftest import call, reply
from ruojing.acceptance import contract_hash
from ruojing.mind_playthrough import FILE, Playthrough
from ruojing.runtime import mind_delivery
from ruojing.runtime.agent import Agent
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext
from ruojing.tools.playtest import used_playtest_pages
from test_mind_delivery import complete_prototype, example
from test_native_images import PNG, VISION


@pytest.fixture
def archived(services):
    svc = services(lambda *_: pytest.fail("reusing a route must not call a model"))
    svc.settings.update({"llm": {"model": "seer", "model_limits": VISION}})
    pid = svc.storage.create_project("同版归档", "web", "2d")["id"]
    revision = svc.storage.game_revision(pid)
    ctx = ToolContext(svc, pid, run_id="run_123456789abc", role="web_engineer", native_image_input=True)
    ctx.state.update(acceptance={"goal": "种树"}, playtests={}, single_agent=True, agent_game_gate=True,
                     game_production={"game_mind": True},
                     engine_checks={k: dict(ok=True, revision=revision) for k in ("validate", "run")})
    agent = SimpleNamespace(ctx=ctx, execution=dict(mind_opening=True), _call_scope=lambda: {"play_game"},
                            _elapsed=lambda: 1, max_task_seconds=600, _has_steering=lambda **_: False)

    def save(route, *, ok=True):
        rows = ctx.state["playtests"]
        identity = f"pt_{len(rows):032x}"
        folder = svc.storage.project_dir(pid) / "runtime/playtests" / identity
        folder.mkdir(parents=True)
        (folder / "shot.png").write_bytes(PNG)
        frame = dict(file="shot.png", step_index=-1, width=1, height=1, sha256=hashlib.sha256(PNG).hexdigest())
        row = dict(id=identity, run_id=ctx.run_id, revision=revision, contract_hash=contract_hash(ctx.state["acceptance"]),
                   device=route.device, scenario=route.model_dump(), ok=ok, screenshots=[frame], checks=[], errors=[])
        data = json.dumps(row).encode()
        (folder / "report.json").write_bytes(data)
        row["report_sha"] = hashlib.sha256(data).hexdigest()
        rows[identity] = row
        return row, folder

    return agent, revision, Playthrough.model_validate(example()), save


@pytest.mark.parametrize("file", ["report.json", "shot.png"])
def test_changed_or_missing_archive_is_not_reused(archived, file):
    agent, _, plan, save = archived
    route = plan.route("mobile")
    row, folder = save(route)
    (folder / file).write_bytes(b"changed")
    with pytest.raises(ValueError, match="无法核对"):
        asyncio.run(mind_delivery._restore_route(agent, route, row, attach=True))
    (folder / file).unlink()
    with pytest.raises(ValueError, match="无法核对"):
        asyncio.run(mind_delivery._restore_route(agent, route, row, attach=False))


def test_reuse_checks_scope_and_route_identity(archived):
    agent, revision, plan, save = archived
    route = plan.route("mobile")
    row, _ = save(route)
    ctx = agent.ctx
    assert mind_delivery._existing(ctx, revision, route) is row
    assert not mind_delivery._existing(ctx, "other", route)
    for change in [dict(run_id="other"), dict(contract_hash="different"), dict(device="desktop"),
                   dict(id="other"), dict(evidence_scope="choice_preview"), dict(scenario={})]:
        ctx.state["playtests"][row["id"]] = {**row, **change}
        assert not mind_delivery._existing(ctx, revision, route)


def test_reuse_respects_current_vision_and_play_permission(archived):
    agent, _, plan, save = archived
    route = plan.route("mobile")
    row, _ = save(route)

    def restore():
        return asyncio.run(mind_delivery._restore_route(agent, route, row, attach=True))

    assert restore()[0]["sha256"] == row["screenshots"][0]["sha256"]
    agent.ctx.native_image_input = False
    assert not restore()
    agent.ctx.native_image_input = True
    agent.ctx.output_model = "text-only"
    assert not restore()
    agent.ctx.output_model = "seer"
    agent.ctx.permission_mode = "ask"
    assert not restore()
    agent.ctx.permission_mode = "auto"
    agent._call_scope = lambda: set()
    assert not restore()


def test_reuse_latest_retry_and_idle_without_more_pages(archived):
    agent, revision, _, save = archived
    plan = Playthrough.model_validate(dict(example(), idle_ms=12300, idle_phase="done", seed=756))
    failed, _ = save(plan.route("mobile"), ok=False)
    desktop, _ = save(plan.route("desktop"))
    mobile, _ = save(plan.route("mobile"))
    idle, _ = save(plan.idle())
    agent.execution["mind_late_recheck"] = failed["id"]
    diag, images = dict(routes=[]), {}
    asyncio.run(mind_delivery._verify(agent, revision, plan, diag, images))
    assert diag["status"] == "played"
    assert [row["id"] for row in diag["routes"]] == [entry["id"] for entry in (mobile, desktop, idle)]
    frames = mind_delivery._paired_frames(images)
    assert len(frames) == 2
    assert all(entry["id"] in frame["label"] for entry, frame in zip((mobile, desktop), frames))
    assert used_playtest_pages(agent.ctx.state) == 4


@pytest.mark.parametrize("stop_after", [1, 2])
def test_delivery_resumes_with_the_original_device_frames(services, monkeypatch, stop_after):
    maker = []

    def script(messages, tools):
        if tools:
            maker.append(messages)
            if len(maker) == 1:
                return complete_prototype()
            if len(maker) == 2:
                return reply("初稿完成。")
            if len(maker) == 3:
                return reply("", call("write_file", path=FILE, content=json.dumps(example(), ensure_ascii=False)))
        return reply("请核对试玩结果")

    svc = services(script)
    svc.settings.update({"llm": {"model": "seer", "model_limits": VISION},
                         "agent": {"web_game_mind": True, "web_game_mind_draft": True, "native_image_input": True}})
    project = svc.storage.create_project("断点复验", "web", "2d")
    if not svc.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    team = Team(svc)
    checkpoint = Agent._checkpoint
    paused = False
    executions = []
    original = Agent._call

    async def count_plays(agent, request, key):
        result = await original(agent, request, key)
        if request.name == "play_game" and key.startswith("mind:"):
            executions.append([frame["sha256"] for frame in result[1].images])
        return result

    def pause_between_routes(agent):
        nonlocal paused
        checkpoint(agent)
        if not paused and len(executions) == stop_after:
            paused = True
            team.pause(agent.ctx.run_id)
            agent._check_pause()

    monkeypatch.setattr(Agent, "_call", count_plays)
    monkeypatch.setattr(Agent, "_checkpoint", pause_between_routes)

    async def work():
        run = team.start(project["id"], "从零做一个静音游戏，种两棵树。", mode="agent",
                         creation_stage="deliver", quality="high", game_wiki_enabled=False,
                         knowledge_enabled=False, generation_options={"image": False, "model3d": False})
        await team.active[run["id"]]
        assert run.get("pause_reason") == "user_pause", run.get("error")
        restarted = Team(svc)
        resumed = restarted.resume(run["id"])
        assert resumed["status"] == "queued", resumed.get("error")
        await restarted.active[run["id"]]
        return resumed

    run = asyncio.run(work())
    assert len(executions) == 2 and all(len(group) >= 2 for group in executions)
    delivery, = run["tasks"][0]["diagnostics"]["mind_delivery"]
    assert delivery["status"] == "played", delivery
    assert len(run["tasks"][0]["playtests"]) == 2
    assert run["status"] != "completed"  # Maker feedback cannot replace the independent review.
    feedback = maker[3]
    result = next(i for i, msg in enumerate(feedback) if "GameMind 自动试玩结果" in str(msg["content"]))
    hashes = [hashlib.sha256(base64.b64decode(part["image_url"]["url"].split(",", 1)[1])).hexdigest()
              for msg in feedback[result + 1:] if isinstance(msg["content"], list)
              for part in msg["content"] if part["type"] == "image_url"]
    assert hashes == executions[0][:2] + executions[1][:2]
