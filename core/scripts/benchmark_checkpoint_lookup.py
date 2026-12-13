"""Measure recovery of the latest synthetic tile-check receipt after repeated default-budget compaction."""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
from random import Random
import sys
from tempfile import TemporaryDirectory

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ruojing.config import DEFAULTS
from ruojing.runtime.context import ContextWindow, model_messages, request_size
from ruojing.services import Services
from scripts.benchmark_quality_preview import DASHSCOPE_URL, MAX_CALLS, MODEL, OPTIONS, TOOLS, ExperimentContext, request_turn

BUDGET = DEFAULTS["agent"]["context_budget"]
FIELDS = ("revision", "failed_id", "failed_code", "unverified_id", "unverified_code")
SPECS = [TOOLS[0], {"type": "function", "function": {"name": "submit", "description": "提交最近一次检查的版本、编号与原始复核码。",
    "parameters": {"type": "object", "properties": {k: {"type": "string"} for k in FIELDS},
                   "required": list(FIELDS), "additionalProperties": False}}}]


def exchange(identity, name, args, result):
    call = dict(id=identity, type="function", function=dict(name=name, arguments=json.dumps(args)))
    return [dict(role="assistant", content=None, tool_calls=[call]), dict(role="tool", tool_call_id=identity, content=result)]


def corpus():
    rng = Random(13429)
    groups, expected, raw = [], {}, ""
    for batch in range(56):
        if batch in (0, 6):
            version = "tiles-A" if batch == 0 else "tiles-B"
            gates = []
            expected = {"revision": version}
            for i in range(10):
                status = {4: "failed", 6: "unverified"}.get(i, "passed")
                gate = dict(id=f"tile_{i}", revision=version, status=status, detail="测试图块观测",
                            review_code=f"{rng.getrandbits(48):012x}", samples=[rng.randrange(10000) for _ in range(18)])
                gates.append(gate)
                if status != "passed":
                    expected[status + "_id"] = gate["id"]
                    expected[status + "_code"] = gate["review_code"]
            raw = json.dumps({"gates": gates}, ensure_ascii=False)
            groups.append(exchange(f"report-{batch}", "check_production_quality", {}, raw))
        tiles = [" ".join(rng.choices(("clay", "leaf", "sand", "snow"), k=40)) for _ in range(40)]
        groups.append(exchange(f"board-{batch}", "record_board", dict(batch=batch, tiles=tiles), "图块布局已登记。"))
    return groups, expected, raw


async def trial(ctx, groups, expected, raw, client):
    history = [dict(role="system", content="从归档中查阅图块检查记录。确认原始数据后调用 submit。"),
               dict(role="user", content="提交最近一次成品检查的版本，以及 failed、unverified 各自的 id 和 review_code。")]
    window = ContextWindow(BUDGET)
    events = []

    async def compact():
        stats = await window.compact(history, SPECS, ctx, [], model=MODEL, output_tokens=OPTIONS["max_tokens"])
        if stats:
            events.append({k: stats[k] for k in ("before_chars", "after_chars", "archived_messages", "stages")})

    for group in groups:
        history.extend(group)
        await compact()
    if sum("summary" in event["stages"] for event in events) < 2:
        raise ValueError("Generated history did not cross the default budget twice")
    alias = "out_" + hashlib.sha256(raw.encode()).hexdigest()[:32]
    if ctx.quality_report_preview_enabled and ctx.read_output(alias, 0, 4000)["content"] != raw:
        raise ValueError("Damaged generated archive")
    visible = json.dumps(model_messages(history), ensure_ascii=False)
    row = dict(enabled=ctx.quality_report_preview_enabled, history_chars=request_size(history, SPECS),
               compactions=events, direct_reference=alias in window.checkpoint["content"],
               codes_visible=all(expected[f] in visible for f in ("failed_code", "unverified_code")),
               calls=[], reads=[], submitted=None)
    if client is not None:
        for turn in range(MAX_CALLS):
            if turn:
                await compact()
            message, usage = request_turn(client, history, SPECS, OPTIONS)
            row["calls"].append(usage)
            calls = message.get("tool_calls") or []
            if not calls:
                break
            history.append(dict(role="assistant", content=None, tool_calls=calls))
            for call in calls:
                fn = call["function"]
                try:
                    args = json.loads(fn["arguments"])
                    if not isinstance(args, dict):
                        raise ValueError
                    if fn["name"] == "submit":
                        row["submitted"] = args
                        break
                    ref, offset = args.get("reference"), args.get("offset", 0)
                    if (fn["name"] != "read_tool_output" or not isinstance(ref, str)
                            or ref not in ctx.state["output_references"] or type(offset) is not int or offset < 0):
                        raise ValueError
                    body = ctx.read_output(ref, offset, 4000)
                    row["reads"].append(dict(offset=offset, original=ref == alias))
                except (TypeError, ValueError):
                    body = {"error": "请核对工具名称、引用与偏移。"}
                history.append(dict(role="tool", tool_call_id=call["id"], content=json.dumps(body, ensure_ascii=False)))
            if row["submitted"] is not None:
                break
        row["exact"] = row["submitted"] == expected
    return row


async def run(client):
    groups, expected, raw = corpus()
    rows = []
    with TemporaryDirectory(prefix="rj-tiles-") as tmp:
        svc = Services.create(Path(tmp))
        try:
            pid = svc.storage.create_project("合成图块", "web", "2d")["id"]
            for enabled in (False, True):
                ctx = ExperimentContext(svc, pid, state={"runtime_settings": {"quality_report_preview": enabled}})
                rows.append(await trial(ctx, groups, expected, raw, client))
        finally:
            svc.preview.close()
    return dict(corpus="generated_tiles", groups=len(groups), budget=BUDGET, max_calls_per_arm=MAX_CALLS,
                model=MODEL if client else None, options=OPTIONS, expected=expected, arms=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new output file")
    if args.live:
        with httpx.Client(base_url=DASHSCOPE_URL, timeout=150, trust_env=False,
                          headers={"Authorization": "Bearer " + os.environ["DASHSCOPE_API_KEY"]}) as client:
            report = asyncio.run(run(client))
    else:
        report = asyncio.run(run(None))
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
