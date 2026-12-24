"""Rebuild the two round-seven focused requests with the current runtime. No inference."""
import argparse
import asyncio
import json
import shutil
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
LIVE = HERE.parent / "verification-recovery-live-20261222"
ARCHIVE = ROOT / ".validation/f22b"
sys.path[:0] = [str(ROOT / "core"), str(HERE.parent / "verification-budget-20261221")]

import measure
from ruojing.runtime import verification_next
from ruojing.playtest_assets import source_revision

BOOK = measure.read(LIVE / "evidence.json")
STEPS = {"loom": 8, "stamp": 9}
CONTINUE = "用 offset 继续读取"


class Capture(measure.Probe):
    async def chat(self, provider, messages, tools=None, **options):
        self.tool_text = [m["content"] for m in messages if m["role"] == "tool" and isinstance(m["content"], str)]
        self.notice = next(m["content"] for m in reversed(messages) if m["role"] == "user")
        return await super().chat(provider, messages, tools, **options)


def restore(case, root):
    folder = ARCHIVE / "runs" / case / "after"
    info = measure.read(folder / "generation.json")
    game = (folder / info["game"]).resolve()
    assert game.is_relative_to(folder) and source_revision(game) == BOOK["samples"][case]["final"]
    project = game.parent
    dest = root / "projects" / project.name
    dest.mkdir(parents=True)
    for name in ("project.json", "assets.json"):
        shutil.copyfile(project / name, dest / name)
    for name in ("game", "history", "runtime"):
        shutil.copytree(project / name, dest / name)
    run = measure.read(project / "runs" / (info["run_id"] + ".json"))
    log, = (dest / "runtime/rollouts").glob("*/*.jsonl")
    return folder, dest, log, run


async def admission(case, root):
    folder, dest, log, run = restore(case, root)
    row, step = BOOK["samples"][case], STEPS[case]
    history, snap = [(h, s) for h, s in measure.snapshots(log) if s["execution"]["step"] == step][-1]
    assert snap["execution"]["budget_phase"] == "verify"
    task, = run["tasks"]
    shutil.copyfile(log.parent / "budget.json", root / "budget.json")
    budget = Capture(root, 0)
    assert budget.snapshot()["used"] == row["raw"] and budget.data["limit"] == 200000
    requests = [r for r in measure.rows(folder / "requests.jsonl") if r["event"] == "request"]
    assert len(requests) == len(budget.data["entries"]) == row["calls"]
    budget.data["entries"] = budget.data["entries"][:step - 1]
    old = requests[step - 1]
    assert old["number"] == step and old["focus"] and "read_file" not in old["tools"]
    # The original request still told the model to page on with offset.
    old_hint = sum(CONTINUE in m["content"] for m in history if m["role"] == "tool" and isinstance(m["content"], str))
    assert old_hint >= 1
    services = measure.Services.create(root, model=measure.Offline())
    model = BOOK["model"]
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
        agent.result.diagnostics.pop("first_play_focus", None)
        agent._started, agent._elapsed_base = time.monotonic(), agent.execution["elapsed_seconds"]
        agent._enter_budget_phase("verify", announce=False)
        agent.allowed_tools = snap["allowed_tools"]
        agent.max_steps = snap["max_steps"]
        tools = agent._tool_specs()
        agent._present_tools(tools)
        measure.drop_stale_reasoning(history)
        saved = json.dumps(history, ensure_ascii=False)
        agent._verification_hint = await verification_next.plan_verification(agent, tools)
        assert verification_next.first_play_focus(agent) == {"loom": "play_game", "stamp": "engine_validate"}[case]
        try:
            await agent._chat(history, tools, agent.result, "task")
        except measure.Admitted:
            pass
        else:
            raise AssertionError("Expected a local reservation")
        # The transcript itself, including the original tool results, is never rewritten.
        assert saved == json.dumps(history, ensure_ascii=False)
        assert budget.tools == old["tools"]
        assert set(agent._call_scope()) == set(budget.tools) and "read_file" not in agent._call_scope()
        new_hint = sum(CONTINUE in text for text in budget.tool_text)
        assert new_hint == 0 and "本次仅可调用" in budget.notice and "翻页已暂停" in budget.notice
        hidden = [n for n in ("read_file", "read_tool_output") if n in budget.notice and n not in budget.tools]
        return dict(step=step, tools=budget.tools, old_continuation_hints=old_hint,
                    new_continuation_hints=new_hint, hidden_tools_named_in_notice=hidden,
                    old_estimate=old["estimate"], new_estimate=budget.prompt, denied_raw=row["focus_results"][0]["raw"])
    finally:
        services.preview.close()


async def compare():
    result = {}
    for case in STEPS:
        with TemporaryDirectory(dir=ARCHIVE.parent) as tmp:
            result[case] = await admission(case, Path(tmp))
        print(case, result[case])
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
