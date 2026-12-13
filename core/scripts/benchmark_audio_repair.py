"""Pair Qwen4-Max repairs on real Edge audio reports. Use a new work directory for each experiment."""
import argparse
import asyncio
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

import httpx

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE))

from benchmarks.audio_pickup import FULL_ROUTE, MISSING_UNMUTE, install_pickup, pickup_steps
from scripts.benchmark_quality_preview import DASHSCOPE_URL, MODEL, OPTIONS, request_turn
from ruojing.runtime.context import ContextWindow, request_size
from ruojing.runtime.tools import ToolContext, registry
from ruojing.services import Services
from ruojing.tools.playtest import verify_playtest_files

CASES = ("missing_unmute", "silent_sfx_after_unmute")
DEVICES = ("desktop", "mobile")
MAX_CALLS = 8
MODEL_OPTIONS = {**OPTIONS, "max_tokens": 768}
NATIVE = ["check_production_quality", "read_tool_output", "read_file", "edit_file"]
SYSTEM = ("你负责交付这个拾取小游戏。检查结果来自真实浏览器。按需回读原文、补充实际试玩、"
          "读取或局部修改 index.html。每次用可用工具实际操作。完成或额度用尽时调用 finish。")
TASK = ("验收桌面和手机的拾取、统一静音和恢复声音。请解决当前音频检查的问题，"
        "保留原有玩法，在当前工程版本取得所需证据。")
POLICY = {"gates": ["audio"], "silent": False}


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def save(path, obj):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", "utf-8")
    temp.replace(path)


def context(service, pid, **state):
    return ToolContext(service, pid, task_id="audio", state={"game_production": POLICY, **state})


def specifications():
    replay = {"type": "function", "function": {"name": "replay_pickup",
        "description": "从新页面按所选顺序试玩。start 开始，三个 collect 都点击拾取并核对分数，"
                       "mute 和 unmute 都点击声音开关。各步记录真实背景音乐和事件音峰值。",
        "parameters": {"type": "object", "properties": {"device": {"type": "string", "enum": list(DEVICES)},
            "actions": {"type": "array", "minItems": 1, "maxItems": 16,
                        "items": {"type": "string", "enum": list(FULL_ROUTE)}}}, "required": ["device", "actions"]}}}
    finish = {"type": "function", "function": {"name": "finish", "description": "提交实际处理结果。",
              "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}}
    return [*registry.specs(NATIVE), replay, finish]


async def native(ctx, name, args):
    ok, output = await registry.call(ctx, name, args, [*NATIVE, "play_game"])
    if not ok:
        raise ValueError(output.text)
    return output.text


async def gate(ctx):
    return await native(ctx, "check_production_quality", {})


async def replay(ctx, device, actions):
    if device not in DEVICES or not isinstance(actions, list) or not 1 <= len(actions) <= 16:
        raise ValueError("请指定设备和 1 至 16 个路线操作")
    if any(a not in FULL_ROUTE for a in actions):
        raise ValueError("未知路线操作")
    result = json.loads(await native(ctx, "play_game", dict(name="拾取路线", device=device,
                                                             steps=pickup_steps(device, actions))))
    receipt = ctx.state["playtests"][result["id"]]
    report = verify_playtest_files(ctx.services.storage, ctx.project_id, receipt)
    samples = [dict(action=name, peaks=s.get("runtime", {}).get("audio_peak"), count=s.get("check", {}).get("actual"),
                    check=s.get("check", {}).get("passed")) for name, s in zip(actions, report["steps"])]
    return dict(device=device, ok=report["ok"], samples=samples, errors=report["errors"], report=receipt["report_url"],
                report_sha=receipt["report_sha"])


async def prepare(directory, case):
    service = Services.create(directory / "seed")
    try:
        pid = service.storage.create_project("拾取", "web", "2d")["id"]
        install_pickup(service.storage, pid, broken_restore=case == "silent_sfx_after_unmute")
        ctx = context(service, pid)
        for device in DEVICES:
            route = MISSING_UNMUTE if case == "missing_unmute" and device == "mobile" else FULL_ROUTE
            observation = await replay(ctx, device, list(route))
            if not observation["ok"]:
                raise ValueError(f"Initial {device} playtest failed: {observation['errors']}")
        raw = await gate(ctx)
        row, = json.loads(raw)["gates"]
        expected = "missing_step" if case == "missing_unmute" else "unexpected_level"
        issues = row["device_issues"]
        if row["status"] != "failed" or set(issues) != {"mobile"} or issues["mobile"]["reason"] != expected:
            raise ValueError(f"Unexpected initial audio diagnosis: {row}")
        fixture = dict(pid=pid, initial_revision=row["revision"], raw=raw, raw_sha=sha(raw),
                       playtests=ctx.state["playtests"])
        save(directory / "fixture.json", fixture)
    finally:
        service.preview.close()


async def compact(ctx, raw, specs):
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": TASK},
                {"role": "assistant", "content": None, "tool_calls": [{"id": "quality", "type": "function",
                 "function": {"name": "check_production_quality", "arguments": "{}"}}]},
                {"role": "tool", "tool_call_id": "quality", "content": raw},
                {"role": "assistant", "content": "已收到检查结果。"}, {"role": "user", "content": "请继续实际处理。"}]
    # Leave room for the actual schemas and the two latest turns. Short audio reports exercise offload.
    budget = request_size(messages[:2], specs) + 900
    stats = await ContextWindow(budget).compact(messages, specs, ctx, [], force=True)
    if not stats or stats["pruned_outputs"] != 1 or stats["archived_messages"] or len(messages) != 6:
        raise ValueError(f"The quality tool result did not compact in place: {stats}")
    reference = stats["reference"]
    if reference not in messages[3]["content"] or ctx.read_output(reference, 0, 4000)["content"] != raw:
        raise ValueError("Cannot recover the original report from its tool history")
    # UUIDs allocated by archive_text are random. Give both arms the same model-visible handle.
    alias = "out_" + sha(raw)[:32]
    messages[3]["content"] = messages[3]["content"].replace(reference, alias)
    ctx.state["output_references"][alias] = ctx.state["output_references"].pop(reference)
    compacted = {k: v for k, v in stats.items() if k != "reference"}
    return messages, dict(compacted, budget=budget, raw_chars=len(raw), preview=messages[3]["content"])


async def apply_action(ctx, name, args):
    if name in ("read_file", "edit_file") and (args.get("path") != "index.html" or args.get("source", "game") != "game"):
        raise ValueError("本题的可编辑游戏入口为 index.html")
    if name == "replay_pickup":
        return json.dumps(await replay(ctx, args.get("device"), args.get("actions")), ensure_ascii=False)
    if name not in NATIVE:
        raise ValueError("未知工具")
    return await native(ctx, name, args)


async def verify(ctx):
    # Fresh evidence set: neither the model's earlier routes nor the seeded reports can satisfy this check.
    independent = context(ctx.services, ctx.project_id)
    samples = []
    for device in DEVICES:
        try:
            samples.append(await replay(independent, device, list(FULL_ROUTE)))
        except ValueError as error:
            samples.append(dict(device=device, ok=False, samples=[], errors=[str(error)]))
    row, = json.loads(await gate(independent))["gates"]

    def passes(run):
        if not run["ok"] or len(run["samples"]) != len(FULL_ROUTE):
            return False
        initial, muted, restored = (run["samples"][i] for i in (1, 3, 5))
        return (all(s["check"] for s in (initial, muted, restored))
                and [s["count"] for s in (initial, muted, restored)] == [1, 2, 3]
                and all((s["peaks"] or {}).get(bus, 0) >= .001
                        for s in (initial, restored) for bus in ("music", "sfx"))
                and all((muted["peaks"] or {}).get(bus, 1) < .001 for bus in ("music", "sfx")))

    return dict(passed=row["status"] == "passed" and all(passes(s) for s in samples), gate=row, devices=samples)


async def trial(directory, case, enabled, client, specs):
    fixture = json.loads((directory / "fixture.json").read_text("utf-8"))
    dest = directory / ("on" if enabled else "off")
    shutil.copytree(directory / "seed", dest)
    svc = Services.create(dest)
    try:
        pid = fixture["pid"]
        ctx = context(svc, pid, playtests=fixture["playtests"], runtime_settings={"quality_report_preview": enabled})
        raw = await gate(ctx)
        if raw != fixture["raw"] or svc.storage.game_revision(pid) != fixture["initial_revision"]:
            raise ValueError("Initial revision or quality report differs between arms")
        messages, compression = await compact(ctx, raw, specs)
        calls, trace = [], []
        result = dict(enabled=enabled, initial_revision=fixture["initial_revision"], raw_sha=sha(raw),
                      compression=compression, calls=calls, actions=trace)
        result["stop_reason"] = "call_limit"
        for turn in range(1, MAX_CALLS + 1):
            message, metrics = request_turn(client, messages, specs, MODEL_OPTIONS)
            calls.append(metrics)
            tool_calls = message.get("tool_calls") or []
            if not tool_calls:
                result["stop_reason"] = "no_tool_call"
                break
            messages.append({"role": "assistant", "content": None, "tool_calls": tool_calls})
            for tool_call in tool_calls:
                fn = tool_call["function"]
                event = dict(turn=turn, tool=fn["name"])
                trace.append(event)
                try:
                    args = json.loads(fn["arguments"])
                    if not isinstance(args, dict):
                        raise ValueError("工具参数须为 JSON 对象")
                    event["arguments"] = args
                    if fn["name"] == "finish":
                        event["ok"] = True
                        result["stop_reason"] = "submitted"
                        break
                    body = await apply_action(ctx, fn["name"], args)
                    event["ok"] = True
                    if fn["name"] not in ("read_tool_output", "read_file"):
                        event["result"] = body
                except (ValueError, KeyError, TypeError) as error:
                    body = json.dumps({"error": str(error)}, ensure_ascii=False)
                    event.update(ok=False, result=body)
                messages.append({"role": "tool", "tool_call_id": tool_call["id"], "content": body})
            save(dest / "progress.json", result)
            if result["stop_reason"] == "submitted":
                break
        current, = json.loads(await gate(ctx))["gates"]
        result.update(model_gate=current["status"], final_revision=current["revision"],
                      game_changed=current["revision"] != fixture["initial_revision"], independent=await verify(ctx))
        actions = [e for e in trace if e["tool"] in ("read_file", "edit_file", "replay_pickup")]
        remedial = [e for e in actions if e["tool"] != "read_file"]
        result["first_diagnostic_or_remedy"] = actions[0]["tool"] if actions else None
        result["first_remedy"] = remedial[0]["tool"] if remedial else None
        result["read_offsets"] = [e.get("arguments", {}).get("offset", 0) for e in trace if e["tool"] == "read_tool_output"]
        result["success"] = (current["status"] == "passed" and result["independent"]["passed"]
                             and result["game_changed"] == (case == "silent_sfx_after_unmute"))
        return result
    finally:
        svc.preview.close()


async def run(args):
    work = args.work_dir.resolve()
    specs = specifications()
    if args.prepare:
        work.mkdir(parents=True, exist_ok=False)
        for case in CASES:
            await prepare(work / case, case)
            print(f"Prepared {case}", flush=True)
        # Check both switches and the readback before making any provider requests.
        for case in CASES:
            directory = work / case
            fixture = json.loads((directory / "fixture.json").read_text("utf-8"))
            svc = Services.create(directory / "seed")
            try:
                for enabled in (False, True):
                    ctx = context(svc, fixture["pid"], runtime_settings={"quality_report_preview": enabled})
                    _, info = await compact(ctx, fixture["raw"], specs)
                    print(case, enabled, info["raw_chars"], info["stages"], len(info["preview"]), flush=True)
            finally:
                svc.preview.close()
        return
    if any((work / case / arm).exists() for case in CASES for arm in ("off", "on")):
        raise ValueError("Existing treatment data. Choose a freshly prepared directory to run another experiment.")
    key = os.environ.get("DASHSCOPE_API_KEY")
    if not key:
        raise ValueError("--live needs DASHSCOPE_API_KEY")
    report = dict(model=MODEL, options=MODEL_OPTIONS, max_calls_per_arm=MAX_CALLS,
                  corpus="isolated audio pickup fixture", tool_schema_sha=sha(json.dumps(specs, sort_keys=True)),
                  task=TASK, cases=[])
    with httpx.Client(base_url=DASHSCOPE_URL, timeout=150, trust_env=False,
                      headers={"Authorization": "Bearer " + key}) as client:
        for idx, case in enumerate(CASES):
            pair = dict(case=case, arms=[])
            report["cases"].append(pair)
            for enabled in ((False, True) if idx == 0 else (True, False)):
                arm = await trial(work / case, case, enabled, client, specs)
                pair["arms"].append(arm)
                save(args.output, report)
                print(case, enabled, arm["success"], len(arm["calls"]), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--prepare", action="store_true", help="Capture baseline Edge evidence with no model calls")
    mode.add_argument("--live", action="store_true", help="Run four isolated Qwen4-Max trials and verify them in Edge")
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.live and (args.output is None or args.output.exists()):
        parser.error("--live requires a new output file")
    asyncio.run(run(args))
