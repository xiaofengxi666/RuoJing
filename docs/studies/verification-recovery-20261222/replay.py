"""Reconstruct two sixth-round requests and the final iteration comparison. No inference."""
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
LIVE = HERE.parent / "verification-play-live-20261222"
ARCHIVE = ROOT / ".validation/f22"
sys.path[:0] = [str(ROOT / "core"), str(HERE.parent / "verification-budget-20261221")]

import measure
from ruojing.runtime import verification_next
from ruojing.runtime.evolution import rank_tuple
from ruojing.playtest_assets import source_revision

BOOK = measure.read(LIVE / "evidence.json")


class Capture(measure.Probe):
    async def chat(self, provider, messages, tools=None, **options):
        self.preserved = any(m["role"] == "tool" and m["content"] == self.page for m in messages)
        self.focused = any(m["role"] == "user" and isinstance(m["content"], str)
                           and "本轮优先用 play_game 实测" in m["content"] for m in messages)
        self.iteration = any(m["role"] == "user" and isinstance(m["content"], str)
                             and "核对本次改动和原有功能" in m["content"] for m in messages)
        return await super().chat(provider, messages, tools, **options)


def restore(case, root):
    folder = ARCHIVE / "runs" / case / "after"
    row = BOOK["samples"][case]
    info = measure.read(folder / "generation.json")
    game = (folder / info["game"]).resolve()
    assert game.is_relative_to(folder) and source_revision(game) == row["final"] == info["final"]
    project = game.parent
    dest = root / "projects" / project.name
    dest.mkdir(parents=True)
    for name in ("project.json", "assets.json"):
        shutil.copyfile(project / name, dest / name)
    for name in ("game", "history", "runtime"):
        shutil.copytree(project / name, dest / name)
    run = measure.read(project / "runs" / (info["run_id"] + ".json"))
    log, = (dest / "runtime/rollouts").glob("*/*.jsonl")
    revision = info["final"]
    if case == "stamp":
        # The actual final project had already reverted at shutdown. Restore only the
        # last successful write in the disposable copy and verify its pre-rollback ID.
        change, = run["champion"]["restores"]
        revision = change["from_revision"]
        assert revision == row["rollback"]["before"] and row["initial"] == change["restored_revision"]
        write, = [x["data"] for x in measure.rows(log) if x["type"] == "tool.completed" and x["data"]["key"] == "7:0"]
        content = json.loads(write["call"]["arguments"])["content"].encode()
        assert content == (LIVE / "stamp-before-rollback.html").read_bytes() and write["ok"]
        (dest / "game/index.html").write_bytes(content)
        run["retired_playtests"] = []
        run["champion"]["restores"] = []
        run.pop("delivery_revision", None)
        run.pop("version_id", None)
    assert source_revision(dest / "game") == revision
    return folder, game, row, dest, log, run, revision


async def admission(case, root, *, control=False, damage=False):
    folder, original, row, dest, log, run, revision = restore(case, root)
    step = {"loom": 7, "stamp": 9}[case]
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
    assert old["number"] == step and not old["focus"] and "read_file" in old["tools"]
    read, = [c for c in next(m["tool_calls"] for m in reversed(history) if m.get("tool_calls"))
             if c["function"]["name"] == "read_file"]
    budget.page = next(m["content"] for m in reversed(history) if m.get("tool_call_id") == read["id"])
    if case == "loom":
        archive, = (dest / "runtime").glob("out_*.txt")
        assert len(archive.read_bytes().decode()) == 16166
        if damage:
            archive.write_bytes(archive.read_bytes() + b"!")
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
        assert ctx.services.storage.game_revision(dest.name) == revision
        agent = measure.Agent(team._roles(run)["agent"], services.model, measure.registry, ctx, system=history[0]["content"])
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
            ratio = entry["prompt_tokens"] / requests[i]["estimate"]
            assert .25 <= ratio <= 4 and entry["prompt_tokens"] == row["usage"][i][0]
            agent.token_factor = round(.7 * agent.token_factor + .3 * max(.5, min(2., ratio)), 3)
        agent._route_token_factors[model] = agent.token_factor
        tools = agent._tool_specs()
        agent._present_tools(tools)
        measure.drop_stale_reasoning(history)
        saved = json.dumps(history, ensure_ascii=False)
        agent._verification_hint = await verification_next.plan_verification(agent, tools)
        assert agent._verification_hint and verification_next.first_play_focus(agent) == "play_game"
        available = budget.verification_balance()["available"]
        # Use the same restored request in both arms. The control skips the
        # one-turn restriction without switching runtimes or changing the ledger.
        with patch.object(verification_next, "first_play_focus", return_value=None) if control else nullcontext():
            try:
                await agent._chat(history, tools, agent.result, "task")
            except measure.Admitted:
                pass
            else:
                raise AssertionError("Expected a local reservation")
        assert len(budget.data["entries"]) == step and budget.snapshot()["remaining"] >= 30000
        assert budget.preserved and saved == json.dumps(history, ensure_ascii=False)
        assert source_revision(original) == row["final"] and source_revision(dest / "game") == revision
        focused = not control and not damage
        assert budget.focused == focused and budget.iteration == (case == "stamp" and focused)
        assert budget.tools == (["play_game"] if focused else old["tools"])
        assert agent.result.diagnostics.get("first_play_focus") == (
            dict(step=step, tools=budget.tools) if focused else None)
        assert set(agent._call_scope()) == set(budget.tools)
        assert budget.cap == min(32768, available - budget.prompt)
        entry = budget.data["entries"][-1]
        assert entry["status"] == "inflight" and entry["phase"] == "verify"
        assert entry["output_limit"] == budget.cap and entry["prompt_tokens"] == budget.prompt
        return dict(step=step, before_tools=len(old["tools"]), after_tools=budget.tools,
                    preserved_chars=len(budget.page), available=available, original_cap=old["cap"],
                    revised_cap=budget.cap, input_estimate=budget.prompt, focused=budget.focused)
    finally:
        services.preview.close()


def finalize(root):
    _, original, row, dest, _, run, revision = restore("stamp", root)
    champion = run["champion"]
    last = champion["checkpoints"].pop()
    assert last["revision"] == revision and last["regressed"] and not last["critical_regression"]
    best = champion["best_metrics"]
    assert best["playtest_ok_count"] == 1 and not best["playtest_checks_passed"]
    assert rank_tuple(best) > rank_tuple(last["metrics"])
    services = measure.Services.create(root, model=measure.Offline())
    try:
        team = measure.Team(services)
        team._finalize_agent_champion(run)
        current = champion["checkpoints"][-1]
        assert current["id"] == last["id"] and current["revision"] == revision
        assert not current["regressed"] and not current["promoted"] and not champion["restores"]
        assert current["metrics"]["level"] == "runnable" and not current["metrics"]["delivery_passed"]
        assert rank_tuple(best, iteration=True) == rank_tuple(current["metrics"], iteration=True)
        assert source_revision(dest / "game") == revision and source_revision(original) == row["final"]
        assert run["status"] == "incomplete"
        return dict(original_revision=row["final"], retained_revision=revision,
                    previous_checks=best["playtest_checks_passed"], status=run["status"],
                    previous_rollback=True, revised_rollback=False, delivery=False)
    finally:
        services.preview.close()


async def compare():
    assert measure.source_hash(ARCHIVE / "after") == BOOK["source"]
    result = {}
    for case in ("loom", "stamp"):
        with TemporaryDirectory(dir=ARCHIVE.parent) as tmp:
            control = await admission(case, Path(tmp), control=True)
        with TemporaryDirectory(dir=ARCHIVE.parent) as tmp:
            focused = await admission(case, Path(tmp))
        assert control["available"] == focused["available"]
        assert control["preserved_chars"] == focused["preserved_chars"]
        assert control["input_estimate"] > focused["input_estimate"]
        result[case] = dict(focused, control_input=control["input_estimate"], control_cap=control["revised_cap"])
        print(case, result[case])
    with TemporaryDirectory(dir=ARCHIVE.parent) as tmp:
        damaged = await admission("loom", Path(tmp), damage=True)
        assert damaged["input_estimate"] == result["loom"]["control_input"]
        result["damaged"] = damaged
        print("damaged", damaged["focused"], len(damaged["after_tools"]))
    with TemporaryDirectory(dir=ARCHIVE.parent) as tmp:
        result["finalization"] = finalize(Path(tmp))
        print("finalization", result["finalization"])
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
