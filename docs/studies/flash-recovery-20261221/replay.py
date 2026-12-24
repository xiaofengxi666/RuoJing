"""Compare request admission on the same four histories. Never consult a provider."""
import argparse
import asyncio
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ARCHIVE = ROOT / ".validation/f21c"
PREVIOUS = HERE.parent / "verification-flash-20261221"
FROZEN = ARCHIVE / "after"
REVISED = ROOT / ".validation/f21d/after"


def sample(measure, case):
    folder = ARCHIVE / "runs" / case / "after"
    info = measure.read(folder / "generation.json")
    project = (folder / info["game"]).resolve().parent
    assert project.is_relative_to(folder)
    log, = (project / "runtime/rollouts").glob("*/*.jsonl")
    run = measure.read(project / "runs" / (info["run_id"] + ".json"))
    task, = run["tasks"]
    return info, project, log, run, task


async def review_call(measure, root):
    """Replay only the original visual tool call, up to the local reservation boundary."""
    class ReviewProbe(measure.Probe):
        async def chat(self, provider, messages, tools=None, **options):
            self.effort = options["reasoning_effort"]
            self.model = options["model"]
            return await super().chat(provider, messages, tools, **options)

    info, project, log, run, task = sample(measure, "stamp")
    records = measure.rows(log)
    snap, = [r["data"] for r in records if r["type"] == "checkpoint"
             and r["data"]["execution"]["phase"] == "tools" and r["data"]["execution"]["step"] == 8
             and r["data"]["execution"]["next_call"] == 3]
    tool, = [r["data"] for r in records if r["type"] == "tool.completed" and r["data"]["key"] == "8:3"]
    assert tool["call"]["name"] == "review_playtest" and "视觉评审响应不完整" in tool["text"]
    svc = measure.Services.create(root, model=measure.Offline())
    try:
        svc.settings.update(dict(llm=dict(base_url="https://api.modelarts-maas.com/v2", protocol="openai",
                                          reasoning_effort="auto", model=info["model"], vision_model=info["model"])))
        team = measure.Team(svc)
        budget = team._budgets[run["id"]] = ReviewProbe(root, 0)
        last = budget.data["entries"].pop()
        assert len(budget.data["entries"]) == 8 and last["reply"]["finish_reason"] == "length"
        available = budget.snapshot()["remaining"] - 30000
        ctx = team._ctx(run, task["id"], "agent")
        ctx.report_usage = None
        measure.restore_state(ctx, snap["state"])
        ctx.budget_phase = snap["execution"]["budget_phase"]
        ctx.active_call_key, ctx.active_call_id, ctx.active_tool = tool["key"], tool["call"]["id"], tool["call"]["name"]
        try:
            await measure.review_playtest(ctx, measure.VisualReviewArgs.model_validate_json(tool["call"]["arguments"]))
        except measure.Admitted:
            assert budget.model == info["model"] and budget.cap == last["output_limit"] == 4000
            assert ctx.budget_phase == "verify" and budget.images and svc.storage.game_revision(project.name) == info["final"]
            return dict(effort=budget.effort, model=budget.model, available=available, input_estimate=budget.prompt,
                        output_limit=budget.cap, images=budget.images)
        raise AssertionError("No review reservation")
    finally:
        svc.preview.close()


def inspect_steps(measure, root, case):
    """Isolate the opening decision and the first-play context, holding the old replies fixed."""
    from ruojing.runtime.draft_context import compact_verification
    from ruojing.runtime.opening_progress import focus_entry, observe_batch

    _, project, log, run, task = sample(measure, case)
    steps = {s["execution"]["step"]: (h, s) for h, s in measure.snapshots(log)}
    svc = measure.Services.create(root, model=measure.Offline())
    try:
        team = measure.Team(svc)
        budget = measure.Probe(root, 0)
        entries = budget.data["entries"]
        assert all(json.loads(e["session"])[-1] != "tool" for e in entries)
        team._budgets[run["id"]] = budget
        ctx = team._ctx(run, task["id"], "agent")
        agent = measure.Agent(team._roles(run)["agent"], svc.model, measure.registry, ctx, system=steps[1][0][0]["content"])
        watch = steps[1][1]["execution"]["opening_watch"]
        reads = 0
        details = []
        for step in ([1, 2, 3] if case == "wind" else [7, 8, 9, 10]):
            history, snap = steps[step]
            measure.restore_state(ctx, snap["state"])
            budget.data["entries"] = entries[:step - 1]
            agent._transcript = SimpleNamespace(messages=list(history))
            agent.result = measure.AgentResult(**snap["result"])
            agent.execution = state = dict(snap["execution"])
            agent.allowed_tools = snap["allowed_tools"]
            if case == "wind":
                assert state.get("light_opening") and not state.get("budget_phase")
                assert watch == svc.storage.game_revision(project.name)
                state.update(opening_watch=watch, opening_reads=reads)
                if step > 1:
                    calls = [SimpleNamespace(id=c["id"], name=c["function"]["name"])
                             for c in history[-3]["tool_calls"]]
                    assert len(calls) == 2
                    observe_batch(agent, calls)
                    assert state.get("opening_watch") == watch
                    reads = state["opening_reads"]
                tools = focus_entry(agent, agent._tool_specs())
                names = {s["function"]["name"] for s in tools}
                row = dict(step=step, used=budget.snapshot()["used"], read_turns=reads)
                if step == 1:
                    schema, = [s["function"]["parameters"] for s in tools if s["function"]["name"] == "read_file"]
                    row["sources"] = schema["properties"].get("source", {}).get("enum", ["game"])
                    assert "template" not in row["sources"]
                if step == 3:
                    assert agent.result.diagnostics["opening_progress"]["budget"] == dict(step=3, read_turns=2)
                    assert names == {"write_file", "edit_file", "play_game"}
                    row["tools"] = sorted(names)
                else:
                    assert "read_file" in names
            else:
                assert state["budget_phase"] == "verify"
                agent._enter_budget_phase("verify", announce=False)
                agent.allowed_tools = snap["allowed_tools"]
                before = json.dumps(history, ensure_ascii=False)
                output, _, folded = compact_verification(history, agent._tool_specs(), ctx, state)
                assert before == json.dumps(history, ensure_ascii=False)
                texts = [m["content"] for m in output if m["role"] == "tool" and isinstance(m["content"], str)]
                hints = [t.split("不能作验收结论。\n", 1)[1] for t in texts if "源码候选" in t]
                assert len(hints) == 2 and folded == 3
                row = dict(step=step, hints=len(hints), shortened_pages=sum("旧页中段省略" in t for t in texts))
                if step == 7:
                    row["candidates"] = [line for hint in hints for line in hint.splitlines()]
            details.append(row)
        return details
    finally:
        svc.preview.close()


async def collect(frozen):
    source = FROZEN if frozen else REVISED
    sys.path[:0] = [str(source / "core"), str(HERE.parent / "verification-budget-20261221")]
    import measure

    data = measure.read(PREVIOUS / "evidence.json")
    assert Path(sys.modules[measure.Agent.__module__].__file__).resolve().is_relative_to(source / "core")
    reference = data if frozen else measure.read(HERE.parent / "flash-recovery-live-20261221/evidence.json")
    assert measure.source_hash(source) == reference["source"]
    requests, steps, review = {}, {}, None
    for case, row in data["samples"].items():
        with TemporaryDirectory(dir=ARCHIVE.parent) as tmp:
            root = Path(tmp)
            requests[case] = await measure.replay(case + "/after", row, root, archive=ARCHIVE)
            if not frozen and case in {"loom", "wind"}:
                steps[case] = inspect_steps(measure, root, case)
            if case == "stamp":
                review = await review_call(measure, root)
    return requests, steps, review


def compare():
    command = [sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).resolve()), "--baseline"]
    old, _, prior_review = json.loads(subprocess.check_output(command, cwd=ROOT))
    new, steps, review = asyncio.run(collect(False))
    assert prior_review == dict(review, effort="auto") and review["effort"] == "off"
    review.update(prior_effort=prior_review["effort"], images=len(review["images"]))
    print("stamp review", review)
    stops = json.loads((PREVIOUS / "stops.json").read_bytes())
    assert old.keys() == new.keys() == stops.keys()
    results = {}
    for case, prior in old.items():
        item, stop = new[case], stops[case]
        for field in ("phase", "remaining", "calibration", "minimum_output", "tools", "images", "files_folded"):
            assert prior[field] == item[field], (case, field)
        assert prior["input_estimate"] == stop["current_input"] and prior["admission"] == "build_budget"
        assert prior["phase"] == "verify" and prior["minimum_output"] == stop["minimum_output"] == 256
        assert item["remaining"] - 30000 == stop["available"]
        gap = item["input_estimate"] + item["minimum_output"] - stop["available"]
        assert (gap > 0) == (item["admission"] == "build_budget")
        results[case] = dict(available=stop["available"], prior_input=prior["input_estimate"],
                             revised_input=item["input_estimate"], minimum_output=item["minimum_output"],
                             missing=max(0, gap), admission=item["admission"], images=len(item["images"]))
        print(case, prior["input_estimate"], item["input_estimate"], gap, item["admission"])
    return dict(requests=results, steps=steps, review=review)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--write", action="store_true", help="Create the initial evidence file once")
    args = parser.parse_args()
    if args.baseline:
        print(json.dumps(asyncio.run(collect(True))))
    else:
        result = compare()
        path = HERE / "evidence.json"
        if args.write:
            with path.open("x", encoding="utf8", newline="\n") as output:
                json.dump(result, output, indent=2, ensure_ascii=False)
                output.write("\n")
        else:
            assert result == json.loads(path.read_bytes()), "Replay changed"
