import asyncio
import json
from pathlib import Path

import pytest

from conftest import call, reply, tool_results
from ruojing.benchmark import scenarios, seed_game
from ruojing.delivery import current_delivery
from ruojing.playtesting import PlayScenario
from ruojing import project_baselines
from ruojing.runtime.team import Team
from ruojing.web_quality_benchmark import fixture_routes


def frozen_grid(service, *, saved_routes):
    store = service.storage
    project = store.create_project("回归前置", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    pid = project["id"]
    service.ensure_scaffold(pid)
    game = store.game_dir(pid)
    seed_game(game, "base")
    if saved_routes:
        fixture_routes(game)
    tuning = {"version": 1, "parameters": [dict(id=f"test_{index}", name=f"Test {index}", value=1, min=0, max=2, step=1)
                                            for index in range(4)]}
    store.write_game_file(pid, "tuning.json", json.dumps(tuning))
    original = store.read_game_file(pid, "src/main.js")
    baseline = PlayScenario(name="开局向下", device="mobile", steps=[
        dict(action="touch", selector="[data-action=start]", label="开始"),
        dict(action="touch", selector="[data-action=down]", label="向下移动", expect=dict(area="controls", path="y", value=1)),
    ])
    version = store.history.capture(pid, kind="run_end", label="可向下移动的原版")
    store.baselines.install_template(pid, version, [baseline])
    store.write_game_file(pid, "src/main.js", original.replace("if (phase !== 'playing')", "if (phase !== 'playing' || (x === 0 && dy === 1))"))
    return pid, original


@pytest.mark.parametrize("mode", ["saved", "manual", "reserved"])
def test_baseline_repair_rechecks_real_input_before_completing(services, monkeypatch, mode):
    saved = mode == "saved"
    reserved = mode != "manual"
    observations = []
    checks = [call("engine_validate"), call("engine_run")]
    checks.extend(call("play_game", **scenarios(device, ["core"])[0].model_dump()) for device in ("desktop", "mobile"))

    def script(messages, tools):
        count = len(tool_results(messages))
        if not count:
            first = reply("", call("read_file", path="src/main.js"))
            if reserved:
                first.usage = dict(prompt_tokens=2500, completion_tokens=100)
            return first
        if not observations:
            if not saved and count <= len(checks):
                return reply("", checks[count - 1])
            return reply("首版已交付")
        assert len(observations) == 1
        feedback = "\n".join(str(message["content"]) for message in messages if message["role"] == "user")
        assert "开局向下（mobile）" in feedback and "向下移动：y equals 1" in feedback and "实际 0" in feedback
        assert "write_file" in {tool["function"]["name"] for tool in tools}
        offset = count - 1 - (0 if saved else len(checks))
        if offset == 0:
            return reply("", call("read_file", path="src/main.js"))
        if offset == 1:
            return reply("", call("write_file", path="src/main.js", content=original))
        if not saved and offset - 2 < len(checks):
            return reply("", checks[offset - 2])
        return reply("从起点向下走，绕过中央障碍。")

    monkeypatch.setattr("ruojing.runtime.budget.estimate_tokens", lambda *args, **kwargs: 100)
    service = services(script)
    pid, original = frozen_grid(service, saved_routes=saved)
    team = Team(service)
    replay = project_baselines.replay_baseline

    async def observe(ctx, baseline):
        result = await replay(ctx, baseline)
        observations.append(result)
        if saved and len(observations) == 1:
            team.pause(ctx.run_id)
        return result

    monkeypatch.setattr(project_baselines, "replay_baseline", observe)

    async def execute():
        prompt = '做一款完整游戏。桌面、手机各走 A/B 路线，expect.path="x"。' if saved else "交付完整游戏并验证开始、操作、进展、结算和重开"
        run = team.start(pid, prompt, mode="agent", creation_stage="deliver", quality="low",
                         max_run_tokens=4000 if reserved else None)
        await team.active[run["id"]]
        if saved:
            assert run.get("pause_reason") == "user_pause", run["error"]
            run = team.resume(run["id"])
            assert run["id"] in team.active, run["error"]
            await team.active[run["id"]]
        return run

    run = asyncio.run(execute())
    task, = run["tasks"]
    assert run["status"] == task["status"] == "completed", run["error"]
    assert task["termination_reason"] == "verified_delivery"
    assert "项目回归基线已通过" in run["summary"] and "首版已交付" not in run["summary"]
    if saved:
        assert "绕过中央障碍" in run["summary"]
    assert [record["status"] for record in observations] == ["failed", "passed"]
    before, after = observations
    assert task["diagnostics"]["baseline_repair"]["revision"] == before["revision"]
    assert before["revision"] != after["revision"] == service.storage.game_revision(pid)
    assert list(run["baseline_results"].values()) == [after]
    assert all(row["revision"] == after["revision"] for row in task["experience"]["evidence"])
    assert len(task["experience"]["evidence"]) == (4 if saved else 2)
    assert {row["id"] for row in task["playtests"]}.isdisjoint(record["evidence_id"] for record in observations)
    if reserved:
        assert [item["phase"] for item in task["diagnostics"]["budget_phases"]] == ["verify", "repair"]
    if not saved:
        assert len(service.model.requests) == 1 + 2 * len(checks) + 2 + int(not reserved)
    events = service.bus.history(run["id"])
    assert not any(event["type"] == "agent.message" and event["data"].get("text") == "首版已交付" for event in events)
    assert current_delivery(service.storage, pid)["accepted"]


@pytest.mark.parametrize("problem", ["unchanged", "cosmetic", "unverified", "stale", "timeout"])
def test_baseline_refuses_unrepaired_or_unverified_delivery(services, scripted_playtesting, monkeypatch, problem):
    attempts = []

    def script(messages, tools):
        if problem == "cosmetic" and attempts and not tool_results(messages):
            return reply("", call("write_file", path="changes.txt", content="仅补说明"))
        return reply("首版已交付")

    service = services(script)
    pid, _ = frozen_grid(service, saved_routes=True)
    team = Team(service)
    if problem == "unchanged":
        game = service.storage.game_dir(pid)
        design = Path(__file__).resolve().parents[1] / "ruojing/game_starters/tpl_00000000100e/game/game-design.json"
        (game / "game-design.json").write_bytes(design.read_bytes())
        routes = json.loads((game / "quality-routes.json").read_text("utf-8"))
        for pair in routes.values():
            pair["A"][3].update(purpose="climax", label="路线高潮", capture=True)
        (game / "quality-routes.json").write_text(json.dumps(routes), "utf-8")

    async def build(project_id, action, target):
        return dict(ok=True, action=action, log="受控工程检查")

    monkeypatch.setattr(service, "build", build)

    async def replay(ctx, baseline):
        attempts.append(ctx.verification_revision)
        if problem == "timeout":
            raise TimeoutError
        result = dict(run_id=ctx.run_id, revision=ctx.verification_revision, baseline_revision=baseline["revision"],
                      evidence_id="pt_fixture", report_url="fixture.json", status="failed", detail="向下移动：y equals 1，实际 0")
        if problem == "unverified":
            result.update(status="unverified", detail="未找到浏览器")
        if problem == "stale":
            service.storage.write_game_file(pid, "revision.txt", "changed during playback")
            result.update(status="passed", detail="旧版通过")
        return result

    monkeypatch.setattr(project_baselines, "replay_baseline", replay)

    async def execute():
        run = team.start(pid, '做一款完整游戏。桌面、手机各走 A/B 路线，expect.path="x"。',
                         mode="agent", creation_stage="deliver", quality="high" if problem == "unchanged" else "low")
        await team.active[run["id"]]
        return run

    run = asyncio.run(execute())
    task, = run["tasks"]
    assert run["status"] == task["status"] == "incomplete", run["error"]
    assert task["termination_reason"] == ("task_time_budget" if problem == "timeout" else "baseline_delivery")
    assert len(attempts) == len(set(attempts)) == (2 if problem == "cosmetic" else 1)
    assert len(service.model.requests) == {"unchanged": 2, "cosmetic": 3}.get(problem, 1)
    assert ("baseline_repair" in task["diagnostics"]) == (problem in {"unchanged", "cosmetic"})
    if problem == "unchanged":
        detail = task["diagnostics"]["baseline_repair"]["detail"]
        assert "路线高潮" in detail and "climax_label" in detail
    assert "项目回归" in run["error"] and "首版已交付" not in run["summary"]
    assert not current_delivery(service.storage, pid)["accepted"]
