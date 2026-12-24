"""Rebuild round eight loom requests 10 with the current runtime. No inference."""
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
ARCHIVE = ROOT / ".validation/f22c"
sys.path[:0] = [str(ROOT / "core"), str(HERE.parent / "verification-budget-20261221")]

import measure
from ruojing.runtime import draft_context, verification_next
from ruojing.playtest_assets import source_revision

CASE, STEP = "loom", 10


class Capture(measure.Probe):
    async def chat(self, provider, messages, tools=None, **options):
        self.notice = next(m["content"] for m in reversed(messages) if m["role"] == "user")
        self.hints = [m["content"] for m in messages if m["role"] == "tool" and "__ruojingInspect 字段" in m["content"]]
        return await super().chat(provider, messages, tools, **options)


def restore(root):
    folder = ARCHIVE / "runs" / CASE / "after"
    info = measure.read(folder / "generation.json")
    game = (folder / info["game"]).resolve()
    assert game.is_relative_to(folder) and source_revision(game) == info["final"]
    project = game.parent
    dest = root / "projects" / project.name
    dest.mkdir(parents=True)
    for name in ("project.json", "assets.json"):
        shutil.copyfile(project / name, dest / name)
    for name in ("game", "history", "runtime"):
        shutil.copytree(project / name, dest / name)
    run = measure.read(project / "runs" / (info["run_id"] + ".json"))
    log, = (dest / "runtime/rollouts").glob("*/*.jsonl")
    return folder, info, dest, log, run


def without_edit_replay(body, args):
    """Control arm: the previous rule dropped a written page after any edit_file."""
    return None


async def admission(root, *, control=False):
    folder, info, dest, log, run = restore(root)
    history, snap = [(h, s) for h, s in measure.snapshots(log) if s["execution"]["step"] == STEP][-1]
    assert snap["execution"]["budget_phase"] == "verify"
    task, = run["tasks"]
    shutil.copyfile(log.parent / "budget.json", root / "budget.json")
    budget = Capture(root, 0)
    raw = info["usage"]["prompt_tokens"] + info["usage"]["completion_tokens"]
    assert budget.snapshot()["used"] == raw and budget.data["limit"] == 200000
    requests = [r for r in measure.rows(folder / "requests.jsonl") if r["event"] == "request"]
    assert len(requests) == len(budget.data["entries"]) == info["calls"]
    budget.data["entries"] = budget.data["entries"][:STEP - 1]
    old = requests[STEP - 1]
    assert old["number"] == STEP and not old["focus"] and "read_file" in old["tools"]
    services = measure.Services.create(root, model=measure.Offline())
    model = info["model"]
    try:
        services.settings.update(dict(llm=dict(base_url="https://api.modelarts-maas.com/v2", protocol="openai",
            model=model, vision_model=model, max_tokens=32768, temperature=.2,
            model_limits=[dict(pattern=model, vision=True, context_window=1048576, max_output=32768)])))
        team = measure.Team(services)
        team._budgets[run["id"]] = budget
        ctx = team._ctx(run, task["id"], "agent")
        ctx.report_usage = None
        measure.restore_state(ctx, snap["state"])
        agent = measure.Agent(team._roles(run)["agent"], services.model, measure.registry, ctx, system=history[0]["content"])
        agent._transcript = SimpleNamespace(messages=history)
        agent.execution = snap["execution"]
        agent.result = measure.AgentResult(**snap["result"])
        agent._started, agent._elapsed_base = time.monotonic(), agent.execution["elapsed_seconds"]
        agent._enter_budget_phase("verify", announce=False)
        agent.allowed_tools = snap["allowed_tools"]
        agent.max_steps = snap["max_steps"]
        tools = agent._tool_specs()
        agent._present_tools(tools)
        measure.drop_stale_reasoning(history)
        saved = json.dumps(history, ensure_ascii=False)
        agent._verification_hint = await verification_next.plan_verification(agent, tools)
        assert verification_next.first_play_focus(agent) == "play_game"
        arm = patch.object(draft_context, "_literal_edit", without_edit_replay) if control else nullcontext()
        with arm:
            try:
                await agent._chat(history, tools, agent.result, "task")
            except measure.Admitted:
                pass
            else:
                raise AssertionError("Expected a local reservation")
        assert saved == json.dumps(history, ensure_ascii=False)
        assert source_revision(dest / "game") == info["final"]
        focused = budget.tools == ["play_game"]
        assert focused != control and set(agent._call_scope()) == set(budget.tools)
        if focused:
            assert "本次仅可调用 play_game" in budget.notice and len(budget.hints) == 1
        return dict(step=STEP, tools=budget.tools, focused=focused, hints=budget.hints,
                    old_tools=len(old["tools"]), old_estimate=old["estimate"], estimate=budget.prompt,
                    original_next=["read_file"])
    finally:
        services.preview.close()


async def compare():
    result = {}
    for arm in ("control", "current"):
        with TemporaryDirectory(dir=ARCHIVE.parent) as tmp:
            result[arm] = await admission(Path(tmp), control=arm == "control")
        print(arm, {k: v for k, v in result[arm].items() if k != "hints"})
    print(result["current"]["hints"])
    return result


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
        assert result == measure.read(path)
