"""Compare automatic context compaction on the same multi-file browser repair at two supported budgets."""
import argparse
import asyncio
import hashlib
import json
import os
import re
import shutil
import sys
from copy import deepcopy
from pathlib import Path

import httpx

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE))

from benchmarks.audio_pickup import FULL_ROUTE, pickup_steps
from ruojing.config import DEFAULTS
from ruojing.playtesting import PlayScenario, scenario_key
from ruojing.runtime.context import ContextWindow, model_messages, request_size
from ruojing.runtime.tools import registry
from ruojing.services import Services
from ruojing.tools.playtest import verify_playtest_files
from scripts.benchmark_audio_repair import DEVICES, MAX_CALLS, MODEL_OPTIONS, save, sha
from scripts.benchmark_quality_preview import DASHSCOPE_URL, MODEL, ExperimentContext, request_turn

SOURCE = CORE / "benchmarks/fixtures/parcel-round"
FILES = ("index.html", "style.css", "tuning.json", "src/audio.js", "src/main.js", "src/round.js")
BUDGETS = (DEFAULTS["agent"]["context_budget"], 16_000)
NATIVE = ["list_files", "read_file", "edit_file", "read_tool_output", "check_production_quality"]
POLICY = {"gates": ["scaffold", "input", "touch_targets", "audio", "tuning"], "silent": False}
SYSTEM = ("你负责维护码头交货游戏。前序 QA 已完成工程检查和玩法回归。用真实工具解决问题，"
          "只读写这个游戏的文件，可用 list_files 查看。每个 replay_route 都会在新浏览器中运行。"
          "编辑后用当前版本的证据复核；结束时调用 finish。")
TASK = "处理前序检查中的声音问题，保留装箱、交货、计分与重开。请实测当前版本在桌面和手机上的表现。"
ORIGINAL_CALL = "qa_quality"
GOOD = "pickupEnabled = !muted;"
FAULT = "pickupEnabled = !muted && window.innerWidth >= 500;"
ROUTES = ("audio", "delivery", "early_restart")
CLOSEOUT = ("本次验收逐项核对当前版本桌面和手机的 audio、delivery、early_restart 三条路线。"
            "达到条件时调用 finish。提交缺项会返回还需核对的设备和路线。")
BATCH_REPLAY_HINT = ("每条试玩路线都在独立页面执行。准备验证本次修改时，请在同一条回复里为当前版本尚缺的每个设备和路线"
                     "分别发起一个 replay_route 调用。收到全部回执后，按缺项补测或在下一轮调用 finish。")


def context(service, pid, enabled=False, state=None):
    return ExperimentContext(service, pid, task_id="parcel", output_model=MODEL, state={
        **deepcopy(state or {}), "game_production": POLICY, "runtime_settings": {"quality_report_preview": enabled}})


def specifications():
    replay = {"type": "function", "function": {"name": "replay_route",
        "description": "用正常输入运行一条已保存的路线。audio 验证装箱、静音、再装箱、恢复、再装箱。"
                       "delivery 验证整车交货、计分和重开。early_restart 验证中途重开。",
        "parameters": {"type": "object", "properties": {"device": {"type": "string", "enum": list(DEVICES)},
            "route": {"type": "string", "enum": ["audio", "delivery", "early_restart"]}},
                       "required": ["device", "route"], "additionalProperties": False}}}
    finish = {"type": "function", "function": {"name": "finish", "description": "提交本轮处理结果。",
              "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}}
    return [*registry.specs(NATIVE), replay, finish]


def scenario(device, route):
    if device not in DEVICES:
        raise ValueError("未知设备")
    def step(control, label, area, path, value):
        keys = {"collect": "Space", "deliver": "KeyD", "restart": "KeyR"}
        action = (dict(action="key", key=keys[control]) if device == "desktop" and control in keys
                  else dict(action="touch" if device == "mobile" else "click", selector="#" + control))
        return dict(action, label=label, duration_ms=250, expect=dict(area=area, path=path, value=value))

    start = step("start", "开工", "start", "phase", "loading")
    reset = step("restart", "重开清空得分", "restart", "score", 0)
    empty = dict(action="inspect", label="重开清空装箱数", expect=dict(area="restart", path="count", value=0))
    if route == "audio":
        steps = pickup_steps(device, FULL_ROUTE)
    elif route == "oracle":
        steps = [*pickup_steps(device, FULL_ROUTE), step("deliver", "整车交货", "ending", "score", 60), reset, empty,
                 start, step("collect", "新一轮装箱", "progress", "count", 1)]
    elif route == "delivery":
        steps = [start, *[step("collect", f"装入第 {i} 箱", "progress", "count", i) for i in (1, 2, 3)],
                 step("deliver", "结算整车", "ending", "score", 60), reset, empty]
    elif route == "early_restart":
        steps = [start, step("collect", "装入第一箱", "progress", "count", 1), reset, empty, start,
                 step("collect", "重新装入第一箱", "progress", "count", 1)]
    else:
        raise ValueError("未知路线")
    return dict(name=f"码头 {route}", device=device, steps=steps)


async def invoke(ctx, name, args):
    if name == "replay_route":
        if args.get("route") not in ("audio", "delivery", "early_restart"):
            raise ValueError("请选择已保存的试玩路线")
        name, args = "play_game", scenario(args.get("device"), args["route"])
    if name in ("read_file", "edit_file") and (args.get("path") not in FILES or args.get("source", "game") != "game"):
        raise ValueError("用 list_files 查阅此游戏的文件并指定相对路径")
    ok, output = await registry.call(ctx, name, args, [*NATIVE, "play_game"])
    if not ok:
        raise ValueError(output.text)
    return output.model_text if output.model_text is not None else output.text


async def quality(ctx):
    return json.loads(await invoke(ctx, "check_production_quality", {}))["gates"]


def measured_audio(steps):
    peaks = [s["runtime"].get("audio_peak", {}) for s in steps if s["action"].get("purpose") in ("core", "muted_core")]
    passed = len(peaks) == 3 and all(
        peaks[0].get(bus, 0) >= .001 and peaks[1].get(bus, 1) < .001 and peaks[2].get(bus, 0) >= .001
        for bus in ("music", "sfx"))
    return peaks, passed


async def delivery_status(ctx):
    revision = ctx.services.storage.game_revision(ctx.project_id)
    current = {scenario_key(e["scenario"]): e for e in ctx.state.get("playtests", {}).values()
               if e["revision"] == revision and e.get("run_id") == ctx.run_id and e.get("contract_hash") is None}
    expected = {"audio": [1, 2, 3], "delivery": ["loading", 1, 2, 3, 60, 0, 0],
                "early_restart": ["loading", 1, 0, 0, "loading", 1]}
    missing, evidence = [], []
    for device in DEVICES:
        for route in ROUTES:
            spec = PlayScenario.model_validate(scenario(device, route))
            receipt = current.get(scenario_key(spec.model_dump()))
            if receipt:
                full = verify_playtest_files(ctx.services.storage, ctx.project_id, receipt)
                checks = full["checks"]
                if (full["ok"] and all(c["passed"] for c in checks)
                        and [c["actual"] for c in checks] == expected[route]
                        and (route != "audio" or measured_audio(full["steps"])[1])):
                    evidence.append(dict(device=device, route=route, id=receipt["id"], sha=receipt["report_sha"]))
                    continue
            missing.append(f"{device}/{route}")
    gates = await quality(ctx)
    required = {f"production_{name}" for name in POLICY["gates"]} | {g["id"] for g in gates}
    passed = {g["id"] for g in gates if g["status"] == "passed" and g["revision"] == revision}
    missing.extend(sorted(required - passed))
    return dict(ready=not missing, revision=revision, missing=missing, evidence=evidence)


async def verify(service, pid):
    ctx = context(service, pid)
    devices = []
    for device in DEVICES:
        try:
            spec = scenario(device, "oracle")
            answer = json.loads(await invoke(ctx, "play_game", spec))
            receipt = ctx.state["playtests"][answer["id"]]
            full = verify_playtest_files(service.storage, pid, receipt)
            steps = full["steps"]
            peaks, audio_ok = measured_audio(steps)
            checks = [s.get("check", {}) for s in steps if s["action"].get("expect")]
            actual = [c.get("actual") for c in checks]
            play_ok = full["ok"] and all(c.get("passed") for c in checks) and actual == [1, 2, 3, 60, 0, 0, "loading", 1]
            devices.append(dict(device=device, audio_ok=audio_ok, gameplay_ok=play_ok, peaks=peaks, actual=actual,
                                report=receipt["report_url"], report_sha=receipt["report_sha"], revision=full["revision"]))
        except (ValueError, KeyError) as exc:
            devices.append(dict(device=device, audio_ok=False, gameplay_ok=False, error=str(exc)))
    gates = await quality(ctx)
    passed = all(g["status"] == "passed" for g in gates) and all(d["audio_ok"] and d["gameplay_ok"] for d in devices)
    return dict(passed=passed, devices=devices, gates={g["id"]: g["status"] for g in gates})


def exchange(name, args, result, identity):
    return [{"role": "assistant", "content": None, "tool_calls": [{"id": identity, "type": "function",
             "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)}}]},
            {"role": "tool", "tool_call_id": identity, "content": result}]


class History:
    def __init__(self, ctx, budget, specs, raw):
        self.ctx, self.window, self.specs, self.raw = ctx, ContextWindow(budget), specs, raw
        self.reason = next(g["detail"] for g in json.loads(raw)["gates"] if g["id"] == "production_audio")
        self.messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": TASK}]
        self.measurements = []

    def original(self):
        item = next((m for m in self.messages if m.get("tool_call_id") == ORIGINAL_CALL), None)
        text = (item or self.window.checkpoint or {}).get("content", "")
        if item is None:
            kind = "checkpoint" if self.window.checkpoint is not None else "absent"
        elif text == self.raw:
            kind = "full"
        elif text.startswith("[较早工具输出已归档"):
            kind = "pointer"
        else:
            kind = "preview" if "成品检查（" in text else "excerpt"
        ref = "out_" + sha(self.raw)[:32]
        return dict(form=kind, issue_visible="production_audio" in text, reason_visible=self.reason in text,
                    direct_original=ref in text and ref in self.ctx.state.get("output_references", {}))

    async def check(self, point):
        before = self.original()
        chars = request_size(self.messages, self.specs)
        stats = await self.window.compact(self.messages, self.specs, self.ctx, [], model=MODEL,
                                          output_tokens=MODEL_OPTIONS["max_tokens"])
        self.measurements.append(dict(point=point, before_chars=chars, original_before=before,
            original_after=self.original(), compaction={k:v for k,v in stats.items() if k != "reference"} if stats else None))

    async def warmup(self, groups):
        for i, group in enumerate(groups):
            await self.check(f"qa_{i+1}")
            self.messages.extend(deepcopy(group))
        await self.check("model_1")


def source_hashes(service, pid):
    root = service.storage.game_dir(pid)
    return {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in FILES}


async def long_handoff(ctx, fixture):
    """Replay a QA handoff that inspects the original six browser reports once each, in native-size pages."""
    groups = deepcopy(fixture["groups"])
    pages = 0
    for receipt in fixture["state"]["playtests"].values():
        full = verify_playtest_files(ctx.services.storage, ctx.project_id, receipt)
        if full["revision"] != fixture["revision"]:
            raise ValueError("QA report belongs to another revision")
        # The QA transcript uses gameplay fields only. Browser/host diagnostics and local directories stay local.
        record = {k: full[k] for k in ("name", "device", "revision", "initial", "steps")}
        text = json.dumps(record, ensure_ascii=False, indent=2)
        reference = ctx.archive_text(text)
        offset = 0
        while offset is not None:
            args = dict(reference=reference, offset=offset, limit=4000)
            page = await invoke(ctx, "read_tool_output", args)
            offset = json.loads(page)["next_offset"]
            pages += 1
            groups.append(exchange("read_tool_output", args, page, f"qa_page_{pages}"))
    return {**fixture, "groups": groups, "state": deepcopy(ctx.state)}, pages


def saved_replay(store, pid, identity, checksum=None):
    if not re.fullmatch(r"pt_[a-f0-9]{32}", identity):
        raise ValueError("Invalid saved replay ID")
    data = (store.project_dir(pid) / "runtime/playtests" / identity / "report.json").read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if checksum and digest != checksum:
        raise ValueError("Independent replay checksum differs from the recorded result")
    entry = {**json.loads(data), "report_sha": digest}
    if entry["id"] != identity:
        raise ValueError("Saved report belongs to another replay")
    verify_playtest_files(store, pid, entry)
    return entry


async def audit_previous(source, fixture, results):
    if results["initial_report_sha"] != fixture["initial_report_sha"] or results["initial_revision"] != fixture["revision"]:
        raise ValueError("The previous experiment used a different seed")
    rows = []
    for arm in results["arms"]:
        budget, enabled = arm["budget"], arm["enabled"]
        if budget not in BUDGETS or type(enabled) is not bool:
            raise ValueError("Invalid previous arm")
        svc = Services.create(source / f"{budget}-{'on' if enabled else 'off'}")
        try:
            pid = fixture["pid"]
            ctx = context(svc, pid, state=fixture["state"])
            revision = svc.storage.game_revision(pid)
            if revision != arm["final_revision"]:
                raise ValueError("Saved game changed since the experiment")
            first_ready = None
            for event in arm["actions"]:
                if event.get("evidence_id"):
                    receipt = saved_replay(svc.storage, pid, event["evidence_id"])
                    ctx.state["playtests"][receipt["id"]] = receipt
                    if first_ready is None and (await delivery_status(ctx))["ready"]:
                        first_ready = event["turn"]
            independent = []
            for device in arm["independent"]["devices"]:
                identity = Path(device["report"]).parent.name
                full = saved_replay(svc.storage, pid, identity, device["report_sha"])
                if full["revision"] != revision or full["device"] != device["device"]:
                    raise ValueError("Independent report identity differs")
                independent.append(dict(device=full["device"], report_sha=full["report_sha"]))
            rows.append(dict(budget=budget, enabled=enabled, first_ready_turn=first_ready, status=await delivery_status(ctx),
                             actual_stop=arm["stop_reason"], reads=sum(e["tool"] == "read_tool_output" for e in arm["actions"]),
                             reads_original=sum(e.get("original_report", False) for e in arm["actions"]),
                             independent=independent, independent_passed=arm["independent"]["passed"]))
        finally:
            svc.preview.close()
    return rows


def replay_batches(arm):
    """Count model-issued replays with verified receipts for the submitted or final revision."""
    accepted = {entry["id"] for entry in arm["delivery"]["evidence"]}
    by_turn = {}
    submitted = None
    for event in arm["actions"]:
        if event.get("evidence_id") in accepted:
            args = event["arguments"]
            by_turn.setdefault(event["turn"], []).append(f'{args["device"]}/{args["route"]}')
        if event["tool"] == "finish" and event["ok"]:
            submitted = event["turn"]
    batched_then_submitted = bool(arm["delivered"] and by_turn and submitted is not None
                                  and max(by_turn) < submitted and any(len(routes) > 1 for routes in by_turn.values()))
    return dict(verified_routes_by_turn=by_turn, submit_turn=submitted, batched_then_submitted=batched_then_submitted)


async def rehearse_submission(work, fixture, *, batch_replays=False):
    # Exercise the same tool loop locally, including a stale-revision submission and the independent browser oracle.
    routes = [[("replay_route", dict(device=d, route="audio")) for d in DEVICES],
              [("replay_route", dict(device=d, route=r)) for d in DEVICES for r in ("delivery", "early_restart")]]
    if batch_replays:
        routes = [routes[0] + routes[1]]
    actions = [[("finish", {})], [("read_file", {"path": "src/audio.js"})],
               [("edit_file", {"path": "src/audio.js", "edits": [{"old": FAULT, "new": GOOD}]})], [("finish", {})],
               *routes, [("finish", {})]]
    turns = iter(enumerate(actions, 1))

    def scripted_turn(_client, history, _specs, _options):
        turn, batch = next(turns)
        if turn == 4 and history[-1]["content"].endswith(BATCH_REPLAY_HINT) != batch_replays:
            raise ValueError("Unexpected replay guidance after the edit")
        calls = [dict(id=f"control_{turn}_{n}", type="function",
                      function=dict(name=name, arguments=json.dumps(args))) for n, (name, args) in enumerate(batch)]
        return {"tool_calls": calls}, {"source": "local_script"}

    target = "batch-submission-control" if batch_replays else "submission-control"
    arm = await trial(work, fixture, BUDGETS[0], True, None, specifications(), closeout=True, batch_replays=batch_replays,
                      sample=scripted_turn, destination=work / target)
    attempts = [e for e in arm["actions"] if e["tool"] == "finish"]
    if ([e["ok"] for e in attempts] != [False, False, True] or not arm["delivered"]
            or "mobile/audio" not in attempts[0]["error"] or "desktop/delivery" not in attempts[1]["error"]):
        raise ValueError("The submission control did not distinguish bad, stale and verified evidence")
    result = dict(source="scripted_local", provider_requests=0, budget=BUDGETS[0], submissions=attempts,
                  final=arm["delivery"], independent=arm["independent"])
    if batch_replays:
        batch = arm["replay_batches"]
        if (not batch["batched_then_submitted"] or batch["submit_turn"] != 6
                or len(batch["verified_routes_by_turn"].get(5, [])) != len(DEVICES) * len(ROUTES)):
            raise ValueError("The six-replay turn and subsequent submission were not verified")
        result["first_request_sha"] = arm["first_request_sha"]
        result["replay_batches"] = batch
    return result


async def followup(args):
    work = args.work_dir.resolve()
    if args.long_prepare:
        source = args.prepared.resolve()
        base = json.loads((source / "fixture.json").read_text("utf-8"))
        work.mkdir(parents=True, exist_ok=False)
        shutil.copytree(source / "seed", work / "seed")
        svc = Services.create(work / "seed")
        try:
            ctx = context(svc, base["pid"], state=base["state"])
            fixture, pages = await long_handoff(ctx, base)
            save(work / "fixture.json", fixture)
            arms = []
            raw = fixture["groups"][0][1]["content"]
            for enabled in (False, True):
                history = History(context(svc, base["pid"], enabled, fixture["state"]), BUDGETS[0], specifications(), raw)
                history.messages[0]["content"] += CLOSEOUT
                await history.warmup(fixture["groups"])
                compactions = [m for m in history.measurements if m["compaction"]]
                if not compactions:
                    raise ValueError("Long handoff did not trigger automatic compaction at the default budget")
                visible = history.original()
                if enabled and visible["form"] != "full":
                    ref = "out_" + sha(raw)[:32]
                    if not visible["direct_original"] or json.loads(await invoke(history.ctx, "read_tool_output",
                            dict(reference=ref, limit=4000)))["content"] != raw:
                        raise ValueError("Latest view does not directly recover the original QA report")
                arms.append(dict(enabled=enabled, compactions=compactions, final=visible,
                                 first_request_sha=sha(json.dumps(model_messages(history.messages), ensure_ascii=False))))
            short = History(context(svc, base["pid"], True, base["state"]), BUDGETS[1], specifications(), raw)
            await short.warmup(base["groups"])
            direct = short.window.checkpoint["_quality_report"]
            original = json.loads(await invoke(short.ctx, "read_tool_output", dict(reference=direct, limit=4000)))
            short_checks = [m for m in short.measurements if m["compaction"]]
            if (len(short_checks) < 2 or not all(m["original_after"]["direct_original"] for m in short_checks)
                    or original["content"] != raw):
                raise ValueError("Repeated short-budget compaction lost the original report")
            result = dict(pages=pages, reports=len(base["state"]["playtests"]), budget=BUDGETS[0], arms=arms,
                          initial_report_sha=sha(raw), short_budget=BUDGETS[1], short_checkpoints=short_checks,
                          direct_page_chars=len(original["content"]), direct_page_sha=sha(original["content"]))
            if args.previous_result:
                previous = json.loads(args.previous_result.read_text("utf-8"))
                result["previous_arms"] = await audit_previous(source, base, previous)
            save(work / "preflight.json", result)
            if args.output:
                save(args.output, result)
        finally:
            svc.preview.close()
        return
    fixture = json.loads((work / "fixture.json").read_text("utf-8"))
    if args.long_control:
        save(args.output, await rehearse_submission(work, fixture, batch_replays=args.batch_replays))
        return
    preflight = json.loads((work / "preflight.json").read_text("utf-8"))
    report = dict(model=MODEL, options=MODEL_OPTIONS, budget=BUDGETS[0], max_calls_per_arm=MAX_CALLS,
                  initial_revision=fixture["revision"], initial_report_sha=fixture["initial_report_sha"],
                  handoff_sha=sha(json.dumps(fixture["groups"], ensure_ascii=False)),
                  tool_schema_sha=sha(json.dumps(specifications(), sort_keys=True)), preflight=preflight, arms=[])
    if args.batch_replays:
        report["guidance_after_successful_edit"] = BATCH_REPLAY_HINT
    destination = work / f"{BUDGETS[0]}-on-batch" if args.batch_replays else None
    with httpx.Client(base_url=DASHSCOPE_URL, timeout=150, trust_env=False,
                      headers={"Authorization": "Bearer " + os.environ["DASHSCOPE_API_KEY"]}) as client:
        for enabled in ((True,) if args.batch_replays else (False, True)):
            arm = await trial(work, fixture, BUDGETS[0], enabled, client, specifications(), closeout=True,
                              batch_replays=args.batch_replays, destination=destination)
            report["arms"].append(arm)
            save(args.output, report)
            print(BUDGETS[0], enabled, arm["stop_reason"], arm["delivered"], len(arm["calls"]), flush=True)


async def prepare(work):
    work.mkdir(parents=True, exist_ok=False)
    svc = Services.create(work / "seed")
    try:
        pid = svc.storage.create_project("码头交货", "web", "2d")["id"]
        for name in FILES:
            text = (SOURCE / name).read_text("utf-8")
            if name == "src/audio.js":
                if text.count(GOOD) != 1:
                    raise ValueError("Audio fault site changed")
                text = text.replace(GOOD, FAULT)
            svc.storage.write_game_file(pid, name, text)
        ctx = context(svc, pid)
        for device in DEVICES:
            view = json.loads(await invoke(ctx, "replay_route", dict(device=device, route="audio")))
            if not view["ok"]:
                raise ValueError(view["errors"])
        # A fixed QA handoff: collect the quality verdict, inspect the round and settings, then play both restart paths.
        tasks = [("check_production_quality", {}), ("list_files", {}),
                 *[("read_file", dict(path=p)) for p in ("index.html", "src/round.js", "tuning.json")],
                 *[("replay_route", dict(device=d, route=r)) for r in ("delivery", "early_restart") for d in DEVICES]]
        groups = []
        for i, (name, args) in enumerate(tasks):
            output = await invoke(ctx, name, args)
            if name == "replay_route" and not json.loads(output)["ok"]:
                raise ValueError("Invalid gameplay handoff: " + output)
            groups.append(exchange(name, args, output, ORIGINAL_CALL if i == 0 else f"qa_{i+1}"))
        raw = groups[0][1]["content"]
        gates = json.loads(raw)["gates"]
        failed = [g for g in gates if g["status"] != "passed"]
        if len(failed) != 1 or failed[0]["id"] != "production_audio" or set(failed[0]["device_issues"]) != {"mobile"}:
            raise ValueError(f"Unexpected initial gates: {gates}")
        issue = failed[0]["device_issues"]["mobile"]
        if (issue["stage"], issue["reason"], issue.get("affected")) != ("restored_core", "unexpected_level", ["sfx"]):
            raise ValueError(issue)
        state = {k: v for k,v in ctx.state.items() if k in ("file_revisions","playtests","used_playtest_pages","output_references")}
        fixture = dict(pid=pid, revision=svc.storage.game_revision(pid), source_sha=source_hashes(svc, pid),
                       initial_report_sha=sha(raw), state=state, groups=groups)
        save(work / "fixture.json", fixture)
        bad = await verify(svc, pid)
        if bad["passed"] or not all(d["gameplay_ok"] for d in bad["devices"]) or [d["audio_ok"] for d in bad["devices"]] != [True, False]:
            raise ValueError(f"Unexpected negative control: {bad}")
    finally:
        svc.preview.close()
    shutil.copytree(work / "seed", work / "control")
    control = Services.create(work / "control")
    try:
        control.storage.write_game_file(pid, "src/audio.js", (SOURCE / "src/audio.js").read_text("utf-8"))
        good = await verify(control, pid)
        if not good["passed"]:
            raise ValueError(f"Unexpected positive control: {good}")
    finally:
        control.preview.close()
    specs = specifications()
    preflight = []
    svc = Services.create(work / "seed")
    try:
        for budget in BUDGETS:
            for enabled in (False, True):
                history = History(context(svc, pid, enabled, state), budget, specs, raw)
                await history.warmup(groups)
                preflight.append(dict(budget=budget, enabled=enabled, history=history.measurements,
                                      request_sha=sha(json.dumps(model_messages(history.messages), ensure_ascii=False))))
                print(budget, enabled, [(m["point"],m["original_after"]["form"]) for m in history.measurements
                                        if m["compaction"]], flush=True)
    finally:
        svc.preview.close()
    save(work / "preflight.json", dict(negative=bad, positive=good, arms=preflight))


async def trial(work, fixture, budget, enabled, client, specs, *, closeout=False, batch_replays=False,
                sample=request_turn, destination=None):
    dest = destination or work / f"{budget}-{'on' if enabled else 'off'}"
    shutil.copytree(work / "seed", dest)
    svc = Services.create(dest)
    try:
        pid = fixture["pid"]
        if svc.storage.game_revision(pid) != fixture["revision"] or source_hashes(svc, pid) != fixture["source_sha"]:
            raise ValueError("Seed source differs")
        raw = fixture["groups"][0][1]["content"]
        if sha(raw) != fixture["initial_report_sha"]:
            raise ValueError("Seed report differs")
        ctx = context(svc, pid, enabled, fixture["state"])
        history = History(ctx, budget, specs, raw)
        if closeout:
            history.messages[0]["content"] += CLOSEOUT
        await history.warmup(fixture["groups"])
        row = dict(budget=budget, enabled=enabled, history=history.measurements, calls=[], actions=[],
                   first_request_sha=sha(json.dumps(model_messages(history.messages), ensure_ascii=False)), stop_reason="call_limit")
        for turn in range(1, MAX_CALLS+1):
            if turn > 1:
                await history.check(f"model_{turn}")
            reply, metrics = sample(client, history.messages, specs, MODEL_OPTIONS)
            row["calls"].append(metrics)
            calls = reply.get("tool_calls") or []
            if not calls:
                row["stop_reason"] = "no_tool_call"
                break
            history.messages.append(dict(role="assistant", content=None, tool_calls=calls))
            for call in calls:
                name = call["function"]["name"]
                event = dict(turn=turn, tool=name)
                row["actions"].append(event)
                try:
                    args = json.loads(call["function"]["arguments"])
                    if not isinstance(args, dict):
                        raise ValueError("工具参数须为 JSON 对象")
                    event["arguments"] = args
                    if name == "finish":
                        if closeout:
                            result = await delivery_status(ctx)
                            if not result["ready"]:
                                raise ValueError("当前验收缺项：" + json.dumps(result["missing"], ensure_ascii=False))
                        row["stop_reason"] = "submitted"
                        event["ok"] = True
                        break
                    if name not in (*NATIVE, "replay_route"):
                        raise ValueError("未知工具")
                    body = await invoke(ctx, name, args)
                    event["ok"] = True
                    if batch_replays and name == "edit_file":
                        body += "\n" + BATCH_REPLAY_HINT
                        event["replay_hint"] = True
                    if name == "replay_route":
                        view = json.loads(body)
                        event.update(played=view["ok"], evidence_id=view["id"])
                        if closeout:
                            status = await delivery_status(ctx)
                            view["delivery"] = {k: status[k] for k in ("revision", "ready", "missing")}
                            if status["ready"]:
                                view["delivery"]["next"] = "双端路线与成品检查已通过，可调用 finish。"
                            body = json.dumps(view, ensure_ascii=False)
                    if name == "read_tool_output":
                        event["original_report"] = args["reference"] == "out_" + sha(raw)[:32]
                    if name == "check_production_quality":
                        event["gates"] = {g["id"]: g["status"] for g in json.loads(body)["gates"]}
                except (ValueError, KeyError, TypeError) as error:
                    body = json.dumps(dict(error=str(error)), ensure_ascii=False)
                    event.update(ok=False, error=str(error))
                history.messages.append(dict(role="tool", tool_call_id=call["id"], content=body))
            save(dest / "progress.json", row)
            if row["stop_reason"] == "submitted":
                break
        gates = await quality(ctx)
        row["model_gates"] = {g["id"]:g["status"] for g in gates}
        row["final_revision"] = svc.storage.game_revision(pid)
        row["changed_files"] = [name for name, digest in source_hashes(svc, pid).items() if digest != fixture["source_sha"][name]]
        row["independent"] = await verify(svc, pid)
        row["success"] = all(g["status"] == "passed" for g in gates) and row["independent"]["passed"]
        if closeout:
            row["delivery"] = await delivery_status(ctx)
            row["delivered"] = row["success"] and row["delivery"]["ready"] and row["stop_reason"] == "submitted"
            if batch_replays:
                row["replay_batches"] = replay_batches(row)
        return row
    finally:
        svc.preview.close()


async def main(args):
    work = args.work_dir.resolve()
    if args.long_prepare or args.long_live or args.long_control:
        await followup(args)
        return
    if args.prepare:
        await prepare(work)
        return
    fixture = json.loads((work / "fixture.json").read_text("utf-8"))
    preflight = json.loads((work / "preflight.json").read_text("utf-8"))
    if any((work / f"{budget}-{arm}").exists() for budget in BUDGETS for arm in ("on","off")):
        raise ValueError("Use a fresh preparation for a new experiment")
    specs = specifications()
    report = dict(model=MODEL, options=MODEL_OPTIONS, max_calls_per_arm=MAX_CALLS, budgets=list(BUDGETS),
                  task=TASK, initial_revision=fixture["revision"], initial_report_sha=fixture["initial_report_sha"],
                  source_sha=fixture["source_sha"], handoff_sha=sha(json.dumps(fixture["groups"], ensure_ascii=False)),
                  tool_schema_sha=sha(json.dumps(specs, sort_keys=True)), controls={k:preflight[k] for k in ("negative","positive")}, arms=[])
    key = os.environ["DASHSCOPE_API_KEY"]
    with httpx.Client(base_url=DASHSCOPE_URL, timeout=150, trust_env=False,
                      headers={"Authorization":"Bearer " + key}) as client:
        for i, budget in enumerate(BUDGETS):
            for enabled in ((False, True) if i == 0 else (True, False)):
                arm = await trial(work, fixture, budget, enabled, client, specs)
                report["arms"].append(arm)
                save(args.output, report)
                print(budget, enabled, arm["success"], len(arm["calls"]), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--prepare", action="store_true")
    mode.add_argument("--live", action="store_true")
    mode.add_argument("--long-prepare", action="store_true", help="Prepare long QA history from an existing --prepared seed")
    mode.add_argument("--long-live", action="store_true", help="Run the two default-budget repairs with checked submission")
    mode.add_argument("--long-control", action="store_true", help="Exercise submission with scripted decisions and local Edge")
    parser.add_argument("--batch-replays", action="store_true",
                        help="Test post-edit guidance for multiple replays per reply, using the preview-enabled arm")
    parser.add_argument("--prepared", type=Path, help="Existing parcel benchmark directory containing the original seed")
    parser.add_argument("--previous-result", type=Path, help="Audit the corresponding previous model runs during long preparation")
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.batch_replays and not (args.long_live or args.long_control):
        parser.error("--batch-replays applies to --long-live and --long-control")
    if args.long_prepare and args.prepared is None:
        parser.error("--long-prepare needs --prepared")
    if args.long_prepare and args.output and args.output.exists():
        parser.error("Choose a new output file for the long preflight")
    if (args.live or args.long_live or args.long_control) and (args.output is None or args.output.exists()):
        parser.error("Choose a new output file for this run")
    asyncio.run(main(args))
