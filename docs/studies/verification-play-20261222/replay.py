"""Reconstruct two post-read verification requests. Stop at local reservation, before inference."""
import argparse
import asyncio
import json
import shutil
import sys
import time
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
LIVE = HERE.parent / "flash-recovery-live-20261221"
sys.path[:0] = [str(ROOT / "core"), str(HERE.parent / "verification-budget-20261221")]

import measure
from ruojing.runtime import verification_next

# Do not substitute the interrupted wind run in f21d.
CASES = {"loom": ("f21d", 6, ["Space", "hits", "inGolden"], {"play_game"}),
         "wind": ("f21e", 5, ["KeyF", "KeyC", "power", "busy"], {"engine_validate", "engine_run", "play_game"})}


class Capture(measure.Probe):
    async def chat(self, provider, messages, tools=None, **opts):
        marker = "源码候选，仅供 play_game 实测，不能作验收结论。\n"
        self.preserved = any(msg["role"] == "tool" and msg.get("content") == self.page for msg in messages)
        self.hints = [line for msg in messages if msg["role"] == "tool" and isinstance(msg.get("content"), str)
                      for line in msg["content"].partition(marker)[2].splitlines()
                      if line.startswith(("按钮 ", "键码 ", "__ruojingInspect 字段 ", "phase 值 "))]
        self.focused = any(msg["role"] == "user" and isinstance(msg.get("content"), str)
                           and "优先用 play_game 实测 desktop、mobile" in msg["content"] for msg in messages)
        return await super().chat(provider, messages, tools, **opts)


async def replay(case, root, evidence, *, enable):
    archive, step, expected, actions = CASES[case]
    folder = ROOT / ".validation" / archive / "runs" / case / "after"
    info = measure.read(folder / "generation.json")
    project = (folder / info["game"]).resolve().parent
    assert project.is_relative_to(folder)
    run = measure.read(project / "runs" / (info["run_id"] + ".json"))
    task, = run["tasks"]
    log, = (project / "runtime/rollouts").glob("*/*.jsonl")
    history, snap = [(h, s) for h, s in measure.snapshots(log) if s["execution"]["step"] == step][-1]
    assert snap["execution"]["budget_phase"] == "verify"
    assert snap["result"]["diagnostics"]["budget_phases"][-1] == dict(phase="verify", step=step - 1)
    batch = next(m["tool_calls"] for m in reversed(history) if m.get("tool_calls"))
    read, = [c for c in batch if c["function"]["name"] == "read_file"]
    page = next(m["content"] for m in reversed(history) if m.get("tool_call_id") == read["id"])
    dest = root / "projects" / project.name
    dest.mkdir(parents=True)
    for name in ("project.json", "assets.json"):
        shutil.copyfile(project / name, dest / name)
    for name in ("game", "runtime/visual", "runtime/playtests"):
        if (project / name).exists():
            shutil.copytree(project / name, dest / name)
    shutil.copyfile(log.parent / "budget.json", root / "budget.json")
    budget = Capture(root, 0)
    budget.page = page
    requests = [row for row in measure.rows(folder / "requests.jsonl") if row["event"] == "request"]
    assert len(budget.data["entries"]) == len(requests) == info["calls"] == evidence["calls"]
    assert budget.snapshot()["used"] == evidence["raw"] and budget.data["limit"] == 200000
    # Restore only completed requests strictly before the chosen sample, in this disposable copy.
    budget.data["entries"] = budget.data["entries"][:step - 1]
    available = budget.snapshot()["remaining"] - 30000
    assert available == budget.verification_balance()["available"]
    svc = measure.Services.create(root, model=measure.Offline())
    model = info["model"]
    try:
        svc.settings.update(dict(llm=dict(base_url="https://api.modelarts-maas.com/v2", protocol="openai",
            model=model, vision_model=model, max_tokens=32768, temperature=.2,
            model_limits=[dict(pattern=model, vision=True, context_window=1048576, max_output=32768)])))
        assert svc.storage.game_revision(project.name) == info["final"] == evidence["final"]
        team = measure.Team(svc)
        team._budgets[run["id"]] = budget
        ctx = team._ctx(run, task["id"], "agent")
        ctx.report_usage = None
        measure.restore_state(ctx, snap["state"])
        assert not ctx.state.get("playtests")
        agent = measure.Agent(team._roles(run)["agent"], svc.model, measure.registry, ctx, system=history[0]["content"])
        agent._transcript = SimpleNamespace(messages=history)
        agent.execution = snap["execution"]
        agent.result = measure.AgentResult(**snap["result"])
        agent._started, agent._elapsed_base = time.monotonic(), agent.execution["elapsed_seconds"]
        agent._enter_budget_phase("verify", announce=False)
        assert set(snap["allowed_tools"]) <= ctx.tool_ceiling
        agent.allowed_tools = snap["allowed_tools"]
        agent.max_steps = snap["max_steps"]
        for i, entry in enumerate(budget.data["entries"]):
            assert entry["status"] == "completed" and json.loads(entry["session"])[-1] == "agent"
            assert entry["prompt_tokens"] == evidence["usage"][i][0]
            ratio = entry["prompt_tokens"] / requests[i]["estimate"]
            assert .25 <= ratio <= 4
            agent.token_factor = round(.7 * agent.token_factor + .3 * max(.5, min(2., ratio)), 3)
        agent._route_token_factors[model] = agent.token_factor
        tools = agent._tool_specs()
        measure.drop_stale_reasoning(history)
        original = json.dumps(history, ensure_ascii=False)
        agent._verification_hint = await verification_next.plan_verification(agent, tools)
        assert verification_next.first_play_focus(agent) in actions
        # Keep the parser, plan, estimator, history and every setting identical in both arms.
        control = nullcontext() if enable else patch.object(verification_next, "first_play_focus", return_value=None)
        with control:
            try:
                await agent._chat(history, tools, agent.result, "task")
            except measure.Admitted:
                pass
            else:
                raise AssertionError("Missing reservation")
        assert original == json.dumps(history, ensure_ascii=False)
        assert svc.storage.game_revision(project.name) == info["final"]
        assert len(budget.data["entries"]) == step and budget.snapshot()["remaining"] >= 30000
        last = budget.data["entries"][-1]
        assert last["status"] == "inflight" and last["phase"] == "verify"
        assert last["prompt_tokens"] == budget.prompt and last["output_limit"] == budget.cap >= 256
        assert all(key in " ".join(budget.hints).split() for key in expected), (case, budget.hints)
        assert not budget.images and budget.focused == enable and budget.preserved, (case, budget.tools, budget.focused)
        old = requests[step - 1]
        assert old["number"] == step and not old["images"] and old["cap"] < 32768
        assert budget.prompt + budget.cap == available
        if enable:
            assert set(budget.tools) == actions
            assert agent.result.diagnostics["first_play_focus"] == dict(step=step, tools=budget.tools)
        else:
            assert budget.tools == old["tools"] and "read_file" in budget.tools
        meta = dict(revision=info["final"], step=step, read=json.loads(read["function"]["arguments"])["path"],
                    page_chars=len(page), available=available, calibration=budget.factor, candidates=budget.hints,
                    recorded=dict(uncalibrated_input=old["estimate"], actual_input=evidence["usage"][step - 1][0],
                                  output_limit=old["cap"], tools=old["tools"]))
        return meta, dict(input_estimate=budget.prompt, output_limit=budget.cap, tools=budget.tools, focus=enable,
                          page_preserved=budget.preserved)
    finally:
        svc.preview.close()


async def compare():
    data = measure.read(LIVE / "evidence.json")
    results = {}
    for case in CASES:
        with TemporaryDirectory(dir=ROOT / ".validation") as tmp:
            base, control = await replay(case, Path(tmp) / "control", data["samples"][case], enable=False)
            same, focused = await replay(case, Path(tmp) / "focused", data["samples"][case], enable=True)
        assert base == same and focused["input_estimate"] < control["input_estimate"]
        results[case] = dict(**base, control=control, focused=focused)
        print(case, base["step"], base["available"], control["input_estimate"], focused["input_estimate"],
              focused["tools"])
    return dict(model=data["model"], limit=200000, repair_reserve=30000, samples=results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Create the evidence file once")
    args = parser.parse_args()
    result = asyncio.run(compare())
    path = HERE / "evidence.json"
    if args.write:
        with path.open("x", encoding="utf8", newline="\n") as stream:
            json.dump(result, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
    elif path.exists():
        assert result == measure.read(path), "Replay changed"
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False))
