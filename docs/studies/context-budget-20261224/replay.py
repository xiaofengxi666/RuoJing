"""Offline replay for a single native Web run with stable schemas and incremental checkpoints."""
import argparse
import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "core"))

from ruojing.config import DEFAULTS  # noqa: E402
from ruojing.runtime import context, read_progress  # noqa: E402


def records(path):
    with path.open(encoding="utf-8-sig") as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def load(path):
    """Recover the original pre- and post-compaction histories without opening project sources."""
    before, after, results, calls, compacted = {}, {}, {}, {}, {}
    messages = []
    for event in records(path):
        data = event["data"]
        if event["type"] == "tool.completed":
            calls[data["call"]["id"]] = data
        if event["type"] != "checkpoint":
            continue
        messages = messages[:data["base"]] + data["tail"]
        if data["execution"]["phase"] != "sample":
            continue
        step = data["execution"]["step"]
        before.setdefault(step, messages)
        after[step] = messages
        results[step] = data["result"]
        if data["result"]["diagnostics"]["context_compactions"] > len(compacted):
            compacted[step] = data["summary"]
    events = path.parents[3] / "runs" / (path.parent.name + ".events.jsonl")
    stats = [e["data"] for e in records(events) if e["type"] == "agent.compacted"]
    stats = dict(zip(compacted, stats, strict=True))
    # Only lengths and estimates matter to ContextWindow. Do not replay tool schemas or execute tools.
    overheads = {item["before_chars"] - context.request_size(before[s], []) for s, item in stats.items()}
    if len(overheads) != 1:
        raise ValueError("Expected a stable tool schema and no variable request tail.")
    length = overheads.pop() - 2
    result = results[max(results)]
    target = result["diagnostics"]["prompt_budget"]["tool_schema_tokens"]
    wide = round((target - (length + 4) / 4) / (1 / 1.5 - 1 / 4))
    tools = ["a" * (length - wide) + "字" * wide]
    assert context.estimate_tokens([], tools) == target
    assert all(context.request_size(after[s], tools) == item["after_chars"] for s, item in stats.items())
    routes = {m["model"] for m in result["model_calls"] if m["purpose"] == "task"}
    model, = routes
    return before, after, results, calls, stats, tools, model


class Memory:
    task_continuity_enabled = False
    quality_report_preview_enabled = True
    tool_output_synopsis_enabled = True
    delegate_task = None
    services = SimpleNamespace(redact=lambda value: value)

    def __init__(self):
        self.state = {"output_references": {}}

    def archive_text(self, value):
        store = self.state["output_references"]
        reference = f"out_{len(store):032x}"
        store[reference] = value
        return reference

    def archived_text(self, reference, limit):
        return self.state["output_references"][reference][:limit]


def observe(state, new, calls, diagnostics):
    batch = []
    for message in new:
        if message["role"] != "tool":
            continue
        data = calls[message["tool_call_id"]]
        if not data["ok"]:
            raise ValueError("This trace expects all tool calls to have succeeded.")
        call = SimpleNamespace(**data["call"])
        batch.append(call)
        version = None
        if call.name == "read_file":
            path = json.loads(call.arguments)["path"].lower()
            versions = data["state"].get("file_revisions", {})
            version = next((v for k, v in versions.items() if k.replace("\\", "/").lower().endswith("/" + path)), None)
        output = SimpleNamespace(model_text=None, text=data["text"], observation_digest=version)
        if page := read_progress.observe(state, call, output):
            message["_read_page"] = page
    state.update(successes=len(batch), failures=[])
    read_progress.finish_batch(state, batch, diagnostics)


async def compare(path, token_limit, *, fold_reads=True):
    before, after, results, calls, stats, tools, model = load(path)
    state, diagnostics = {}, {}
    agent = SimpleNamespace(execution=state, ctx=SimpleNamespace(budget_phase=None))
    ctx = Memory()
    window = context.ContextWindow(160000, auto_compact_token_limit=token_limit)
    messages = []
    totals = dict(token_limit=token_limit, fold_reads=fold_reads, calls=len(calls),
        original_compactions=len(stats), original_summary_stages=sum(
        row["summary_mode"] != "none" for row in stats.values()), compactions=0, summary_stages=0,
        original_input_estimate=0, input_estimate=0, peak_input_estimate=0, reminders=[], focused=[])
    for step, source in before.items():
        previous = after.get(step - 1, [])
        assert source[:len(previous)] == previous
        new = [dict(m) for m in source[len(previous):]]
        if step > 1:
            observe(state, new, calls, diagnostics)
        messages.extend(new)
        state["step"] = step
        if step in stats:
            # Hold the latest recorded calibration until the next measurement.
            window.token_factor = max(1, stats[step]["before_tokens"] / context.estimate_tokens(source, tools))
        # Keep schema size constant even on focused turns to isolate the budget changes.
        read_progress.focus(agent, [{"function": {"name": "write_file"}}])
        notice = read_progress.reminder(state)
        tail = [{"role": "user", "content": notice}] if notice else []
        if notice:
            totals["reminders"].append(step)
        if state.get("read_focus_step") == step:
            totals["focused"].append(step)
        event = await window.compact(messages, tools, ctx, results[step]["artifacts"], model=model,
                                     request_tail=tail, output_tokens=8192, fold_reads=fold_reads,
                                     read_index=read_progress.index(state))
        if event:
            totals["compactions"] += 1
            totals["summary_stages"] += int(event["summary_mode"] != "none")
        if step == max(before):
            break  # The time limit interrupted the last step before a main request.
        actual = (read_progress.fold_visible(messages)[0] if fold_reads else messages) + tail
        cost = context.estimate_tokens(actual, tools, window.token_factor)
        totals["original_input_estimate"] += context.estimate_tokens(after[step], tools, window.token_factor)
        totals["input_estimate"] += cost
        totals["peak_input_estimate"] = max(cost, totals["peak_input_estimate"])
    print(json.dumps({**totals, **diagnostics}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rollout", type=Path)
    parser.add_argument("--tokens", type=int, default=DEFAULTS["agent"]["auto_compact_token_limit"])
    parser.add_argument("--no-fold", action="store_true", help="Keep duplicate pages in the model input.")
    options = parser.parse_args()
    asyncio.run(compare(options.rollout, options.tokens, fold_reads=not options.no_fold))
