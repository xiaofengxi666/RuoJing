"""Check the current first-play guidance against stored sources and new Edge observations."""
import argparse
import asyncio
from copy import deepcopy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE.parent / "verification-recovery-20261222"), str(ROOT / "core")]

from replay import measure, restore, source_revision
from ruojing.acceptance import contract_hash
from ruojing.runtime.agent_delivery import device_evidence
from ruojing.runtime.candidate_review import verdict
from ruojing.runtime.draft_context import compact_verification
from ruojing.runtime.free_delivery import _routes
from ruojing.runtime.maker_scope import increment_contract, select_plan
from ruojing.runtime.verification_next import first_play_focus, plan_verification
from ruojing.playtesting import PlayScenario
from ruojing.tools.playtest import record_playtest, verify_capture


def scenario(case, device, hints):
    # Fixed probes based on the task descriptions, never inferred success from the identifiers.
    steps = []

    def press(key, button, area, path, value, *, capture=False, at_ms=None):
        assert key in hints and "#" + button in hints and path in hints
        if case == "stamp":
            assert key + "→#" + button in hints
        entry = dict(action="key", key=key) if device == "desktop" else dict(action="touch", selector="#" + button)
        criterion = "gameplay" if case == "loom" else "undo" if button == "undo" else "target"
        steps.append(dict(**entry, label=button, capture=capture, duration_ms=100, at_ms=at_ms,
                          expect=dict(area=area, path=path, value=value, criterion_id=criterion)))

    press("Enter", "begin", "start", "phase", "playing", at_ms=0 if case == "loom" else None)
    if case == "loom":
        for n in (1, 2, 3):
            press("Space", "weave", "controls" if n == 1 else "progress", "hits", n,
                  at_ms=2000 * n - 1000, capture=n == 2)
        steps.append(dict(action="wait", duration_ms=1400, label="六秒自动结算", capture=True,
                          expect=dict(area="ending", path="phase", value="done", criterion_id="gameplay")))
        press("KeyR", "again", "restart", "phase", "playing", capture=True)
    else:
        press("KeyA", "mark", "progress", "count", 1)
        press("KeyS", "skip", "progress", "count", 2, capture=True)
        press("KeyS", "skip", "progress", "count", 3, capture=True)
        press("KeyZ", "undo", "progress", "count", 2, capture=True)
        if device == "desktop":
            press("KeyZ", "undo", "progress", "count", 2)
        press("KeyA", "mark", "progress", "count", 3)
        press("KeyZ", "undo", "progress", "count", 2, capture=True)
        press("KeyS", "skip", "progress", "count", 3)
        press("KeyA", "mark", "ending", "phase", "done", capture=True)
        if device == "desktop":
            press("KeyZ", "undo", "ending", "phase", "done")
        press("KeyR", "again", "restart", "phase", "playing", capture=True)
        if device == "desktop":
            press("KeyZ", "undo", "restart", "count", 0)
    return PlayScenario(name="首次试玩 " + case, device=device, steps=steps)


async def verify(case, root):
    _, original, row, dest, log, run, revision = restore(case, root)
    step = {"loom": 7, "stamp": 9}[case]
    history, snap = [(h, s) for h, s in measure.snapshots(log) if s["execution"]["step"] == step][-1]
    task, = run["tasks"]
    services = measure.Services.create(root, model=measure.Offline())
    try:
        # Keep the recorded goal, and independently apply today's increment criteria in this copy.
        if case == "stamp":
            run["maker_plan"] = select_plan(services.storage.get_project(dest.name), run)
            run["acceptance"] = increment_contract(run["maker_plan"], run["prompt"])
            assert set(run["maker_plan"]["goals"]) == {"restart", "undo"}
        budget = measure.RunTokenBudget(log.parent, 0)
        budget.data["entries"] = budget.data["entries"][:step - 1]
        team = measure.Team(services)
        team._budgets[run["id"]] = budget
        ctx = team._ctx(run, task["id"], "agent")
        ctx.report_usage = None
        measure.restore_state(ctx, snap["state"])
        agent = measure.Agent(team._roles(run)["agent"], services.model, measure.registry, ctx,
                              system=history[0]["content"])
        agent.execution = snap["execution"]
        agent.result = measure.AgentResult(**snap["result"])
        agent._enter_budget_phase("verify", announce=False)
        agent.allowed_tools = snap["allowed_tools"]
        agent.max_steps = snap["max_steps"]
        tools = agent._tool_specs()
        assert not list(_routes(ctx, revision))
        agent._verification_hint = await plan_verification(agent, tools)
        focus = first_play_focus(agent)
        assert focus == "play_game" and not agent.result.diagnostics.get("first_play_focus")
        saved = deepcopy(history)
        view, shown, _ = compact_verification(history, tools, ctx, agent.execution, focus=focus)
        assert [t["function"]["name"] for t in shown] == ["play_game"] and history == saved
        text = [m["content"] for m in view if m["role"] == "tool" and isinstance(m.get("content"), str)]
        hints = [line for message in text for line in message.partition("不能作验收结论。\n")[2].splitlines()]
        notice = agent._request_tail(shown, focus_play=True)[-1]["content"]
        assert "实测 desktop、mobile" in notice
        if case == "stamp":
            assert "expect.criterion_id=undo" in notice and "KeyZ" in notice
        info = dict(step=step, revision=revision, hints=hints, devices={})
        for device in run["acceptance"]["web_coverage"]["devices"]:
            spec = scenario(case, device, " ".join(hints).split())
            summary, _ = await record_playtest(ctx, spec)
            report = verify_capture(ctx, summary)
            assert report["ok"] and report["screenshots"] and report["revision"] == revision, report["errors"]
            assert report["run_id"] == run["id"] and report["contract_hash"] == contract_hash(run["acceptance"])
            assert all(check["passed"] for check in report["checks"])
            states = [s["observation"]["state"] for s in report["steps"]]
            if case == "loom":
                assert not device_evidence(device, [report])
                values = [s["hits"] for s in states]
                assert values == [0, 1, 2, 3, 3, 0]
            else:
                values = [[s["count"], s["score"], s["caption"]] for s in states[2:5]]
                assert values[0] == values[2] and values[0][:2] == [2, 2] and values[1][:2] == [3, 3]
            info["devices"][device] = dict(checks=len(report["checks"]), observed=values,
                                           actions=[a["action"]["action"] for a in report["steps"]])
        assert len(list(_routes(ctx, revision))) == 2
        if case == "stamp":
            task.update(engine_checks=ctx.state["engine_checks"], playtests=list(ctx.state["playtests"].values()))
            decision, _ = verdict(services.storage, run, task, revision)
            assert decision[0] == "completed", decision
            info["criteria"] = {item["id"]: item["status"] for item in task["qa"]["acceptance_results"]}
        assert first_play_focus(agent) is None
        assert source_revision(original) == row["final"] and source_revision(dest / "game") == revision
        assert len(budget.data["entries"]) == step - 1
        return info
    finally:
        services.preview.close()


async def main():
    data = {}
    for case in ("loom", "stamp"):
        with TemporaryDirectory(dir=ROOT / ".validation") as folder:
            data[case] = await verify(case, Path(folder))
            print(case, data[case]["devices"], flush=True)
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    options = parser.parse_args()
    result = asyncio.run(main())
    path = HERE / "observations.json"
    if options.save:
        path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    else:
        assert result == measure.read(path)
