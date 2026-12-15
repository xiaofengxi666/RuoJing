"""Run the Web quality suite. Generation runs in a fresh interpreter for each frozen source tree."""
import asyncio
import json
import os
import re
import sys
import time
from pathlib import Path


STREAM_RESUME_DELAY = 2


async def wait_for_generation(team, run, meter, job, result):
    rid = run["id"]
    recovery = result["stream_recovery"]
    loop = asyncio.get_running_loop()
    deadline = loop.time() + job["timeout"]
    try:
        async with asyncio.timeout_at(deadline):
            await asyncio.shield(team.active[rid])
            if (run["status"] != "interrupted" or run.get("pause_reason") != "model_connection"
                    or not meter.call_records or meter.call_records[-1].get("error_code") != "incomplete_stream"):
                return run
            recovery["failed_request"] = meter.call_records[-1]["request_number"]
            if not recovery["enabled"]:
                return run
            from ruojing.runtime.plan_tasks import task_session_id
            from ruojing.runtime.rollout import RecoveryRequired

            if meter.calls >= meter.limit:
                recovery["stop_reason"] = "request_limit"
                return run
            budget = run.get("token_budget") or {}
            if not budget.get("remaining") or budget.get("blocked") or budget.get("limit") != job["max_run_tokens"]:
                recovery["stop_reason"] = "token_budget"
                return run
            session = task_session_id(run["tasks"][0]) if len(run["tasks"]) == 1 else None
            calls = run.get("session_model_calls", {}).get(session, [])
            failure = calls[-1] if calls else {}
            if (failure.get("error_code") != "incomplete_stream" or failure.get("source") == "tool"
                    or not failure.get("request_id") or run.get("pending_calls") != [] or run.get("recovery_error")):
                recovery["stop_reason"] = "unsafe_checkpoint"
                return run
            if loop.time() + STREAM_RESUME_DELAY >= deadline:
                recovery["stop_reason"] = "deadline"
                return run
            await asyncio.sleep(STREAM_RESUME_DELAY)
            if loop.time() >= deadline:
                recovery["stop_reason"] = "deadline"
                return run
            recovery.update(step=run["tasks"][0]["steps"], used_before_resume=budget["used"])
            try:
                run = team.resume(rid, stream_request_id=failure["request_id"])
            except RecoveryRequired:
                recovery["stop_reason"] = "unsafe_checkpoint"
                return run
            if rid not in team.active:
                recovery["stop_reason"] = "unsafe_checkpoint"
                return run
            recovery["resumed"] = True
            await asyncio.shield(team.active[rid])
    except TimeoutError:
        await team.cancel(rid)
        result["timed_out"] = True
        if "failed_request" in recovery:
            recovery["stop_reason"] = "deadline"
        run = team.get(rid)
    except asyncio.CancelledError:
        await team.cancel(rid)
        raise
    if recovery["resumed"]:
        following = run.get("session_model_calls", {}).get(session, [])[len(calls):]
        recovery["continued"] = any(call.get("purpose") == "task" and call.get("source") != "tool"
                                    and call.get("status") == "completed" for call in following)
    return run


def first_playtest_usage(events):
    prompt = completion = 0
    reported = True
    phase = "build"
    for event in events:
        data = event["data"]
        if event["type"] == "agent.budget" and data.get("kind") == "budget_phase":
            phase = data["phase"]
        elif event["type"] == "agent.model_call":
            if type(data.get("prompt_tokens")) is int and type(data.get("completion_tokens")) is int:
                prompt += data["prompt_tokens"]
                completion += data["completion_tokens"]
            else:
                reported = False
        elif event["type"] == "tool.started" and data.get("tool") == "play_game":
            return dict(event_seq=event["seq"], phase=phase, usage_complete=reported,
                        prompt_tokens=prompt, completion_tokens=completion, total=prompt + completion if reported else None)
    return None


def preview_polish_counts(events, project, run_id):
    from ruojing.playtest_assets import read_json
    from ruojing.storage import safe_join

    observed = set()
    cards = comparisons = 0
    for event in events:
        if event.get("type") != "playtest.executed":
            continue
        identity = event["data"].get("evidence_id")
        if not isinstance(identity, str) or not re.fullmatch(r"pt_[a-f0-9]{32}", identity) or identity in observed:
            continue
        observed.add(identity)
        try:
            report = read_json(safe_join(project, f"runtime/playtests/{identity}/report.json"), limit=8_000_000)
        except (OSError, ValueError):
            continue
        if (not isinstance(report, dict) or report.get("id") != identity or report.get("run_id") != run_id
                or report.get("evidence_scope") != "choice_preview" or report.get("ok") is not True):
            continue
        card = report.get("polish")
        if isinstance(card, dict) and card:
            cards += 1
            comparisons += int("comparison" in card)
    return dict(preview_cards=cards, preview_comparisons=comparisons)


def decision_recheck_record(run, storage):
    from ruojing.decision_probe import gameplay_revision

    policy = run.get("game_production") or {}
    enabled = policy.get("decision_recheck")
    verified = run.get("agent_game_gate") and (run.get("runtime_settings") or {}).get("web_decision_recheck") is enabled
    record = dict(enabled=enabled if verified else None, seed=policy.get("choice_routes", {}).get("seed"))
    for task in run["tasks"]:
        if task.get("superseded"):
            continue
        evidence = (task.get("diagnostics") or {}).get("route_evidence", [])
        first = next((item["first_failure"] for item in evidence if item.get("first_failure")), None)
        if not first:
            continue
        record["first_failure"] = first
        record["edited"] = gameplay_revision(storage, run["project_id"]) != first["source"]
        record["recheck"] = next((item["recheck"] for item in evidence
                                  if item.get("recheck", {}).get("previous") == first["revision"]), None)
        break
    return record


async def generate(folder):
    from ruojing.benchmark import MeteredModel, save
    from ruojing.credentials import SecretFilter
    from ruojing.llm import ChatResult, LLMError, OpenAICompatible, ToolCall
    from ruojing.runtime.team import Team
    from ruojing.services import Services

    job = json.loads((folder / "job.json").read_text("utf-8"))
    fixture = job.get("fixture", False)
    config = (dict(base_url="", api_key="", model="controlled-static-page") if fixture else
              dict(base_url=os.environ["RJ_TEST_URL"], api_key=os.environ["RJ_TEST_KEY"], model=os.environ["RJ_TEST_MODEL"]))
    resume_stream = job.get("resume_incomplete_stream") is True
    compare_stream = job.get("compare_stream_resume") is True
    config.update(temperature=0.2, max_tokens=32768, post_tool_first_event_timeout=120,
                  use_environment_proxy=not job.get("direct", False))
    # 两组都允许在收到输出前对连接失败、超时、5xx、429 重试一次，每次尝试占一个请求名额。
    meter = MeteredModel(config, job["max_requests"], retry_transient=True)
    # 与产品默认读超时一致：长工具参数可能整段推送，120 秒的块间静默会被误判为断流。
    meter.client = OpenAICompatible(lambda: meter.config, retries=0, stream_retries=0, rate_retries=0, timeout=300)
    if fixture:
        class StaticPage:
            interrupted = False

            async def chat(self, messages, tools=None, **options):
                steps = [("read_file", {"path": "index.html"}),
                         ("write_file", {"path": "index.html", "content": "<html><title>Fixture</title>Fixture</html>"})]
                completed = sum(m["role"] == "tool" for m in messages)
                if completed >= len(steps):
                    if (resume_stream or compare_stream) and not self.interrupted:
                        self.interrupted = True
                        raise LLMError("受控写入后断流", code="incomplete_stream")
                    return ChatResult(content="Done.")
                name, args = steps[completed]
                return ChatResult(tool_calls=[ToolCall(id=f"fixture{completed}", name=name, arguments=json.dumps(args))])
        meter.client = StaticPage()
    svc = Services.create(folder / "home", model=meter)
    result = dict(status="failed", project_id=None,
                  stream_recovery=dict(enabled=resume_stream, resumed=False, continued=False))
    started = time.monotonic()
    try:
        provider = job.get("image_provider", "none")
        settings = {"engines": {"browser_path": job["browser"]},
                    # 运行时从 settings 读取单次输出上限，计量模型配置里的 max_tokens 不会传到专家请求。
                    "llm": {"model": config["model"], "vision_model": job.get("vision_model") or config["model"],
                            "max_tokens": config["max_tokens"]},
                    # Agent 设置的下限是 60 秒，更短的作业由下方 wait_for 按原时限取消。
                    "agent": {"max_run_tokens": job["max_run_tokens"], "max_task_seconds": max(60, job["timeout"])}}
        # The suite budgets raw input plus output tokens, including cache hits, on both arms.
        if job["max_run_tokens"] and svc.settings.get("agent.budget_cost_weighted") is not None:
            settings["agent"]["budget_cost_weighted"] = False
        for feature in ("playtest_polish", "decision_recheck", "free_creation", "game_mind",
                        "game_mind_art_guidance", "game_mind_preview_guidance", "game_mind_draft"):
            if feature in job:
                settings["agent"]["web_" + feature] = job[feature]
        if job.get("maker_vision") is True:
            # The caller must have verified native image support for both arms.
            from ruojing.model_policy import model_context_window
            settings["llm"]["model_limits"] = [dict(pattern=config["model"], vision=True,
                context_window=model_context_window(config["model"]), max_output=config["max_tokens"])]
            settings["agent"]["native_image_input"] = True
        if "playtest_polish" in job and not compare_stream and svc.settings.get("agent.web_delivery_polish") is not None:
            settings["agent"]["web_delivery_polish"] = False
        if provider != "none":
            image_options = {option: value for option, key in (
                ("model", "RJ_TEST_IMAGE_MODEL"), ("base_url", "RJ_TEST_IMAGE_URL")) if (value := os.getenv(key))}
            settings["image"] = {"default": provider, provider: image_options}
        svc.settings.update(settings)
        image_key = None
        if provider != "none":
            image_key = os.environ["RJ_TEST_IMAGE_KEY"]
            # The isolated project and its reports can be shared. Keep the key in memory.
            svc.settings.get(f"image.{provider}")["api_key"] = image_key
        svc.settings.redact = SecretFilter([config["api_key"], image_key])
        svc.reload()
        project = svc.storage.create_project(job["case"], "web", job["dimension"])
        pid = project["id"]
        svc.ensure_scaffold(pid)
        result.update(project_id=pid, initial_revision=svc.storage.game_revision(pid))
        team = Team(svc)
        run = team.start(pid, job["prompt"], mode="agent", production_route="engine", quality="high",
                         creation_stage="deliver", game_wiki_enabled=False,
                         generation_options={"image": provider != "none", "model3d": False})
        runtime_settings = run.get("runtime_settings") or {}
        limit_keys = ("max_task_seconds", "max_run_tokens", "budget_cost_weighted")
        result["task_limits"] = {key: runtime_settings[key] for key in limit_keys if key in runtime_settings}
        run = await wait_for_generation(team, run, meter, job, result)
        if "free_creation" in job:
            result["free_creation"] = dict(enabled=bool((run.get("game_production") or {}).get("free_creation")),
                native_images=runtime_settings.get("native_image_input") is True,
                preview=(run["tasks"][0].get("diagnostics") or {}).get("free_preview") if run.get("tasks") else None)
        if compare_stream:
            result["vision_model"] = svc.settings.get("llm.vision_model")
            result["stream_recovery"]["main_interruptions"] = sum(
                call.get("purpose") == "task" and call.get("source") != "tool" and call.get("error_code") == "incomplete_stream"
                for calls in run.get("session_model_calls", {}).values() for call in calls)
        result.update(status=run["status"], error=run.get("error"), run_id=run["id"],
                      pause_reason=run.get("pause_reason"), token_budget=run.get("token_budget"),
                      final_revision=svc.storage.game_revision(pid),
                      first_play_game=first_playtest_usage(svc.storage.iter_run_events(pid, run["id"])),
                      game=svc.storage.game_dir(pid).relative_to(folder).as_posix(),
                      production=run.get("production"), acceptance=run.get("acceptance"),
                      remix_route=run.get("remix_route"),
                      run_file=(svc.storage.project_dir(pid) / "runs" / (run["id"] + ".json")).relative_to(folder).as_posix())
        if runtime_settings.get("web_delivery_polish") is not None:
            result["delivery_polish"] = dict(enabled=bool((run.get("game_production") or {}).get("delivery_polish")),
                attempts=[task["diagnostics"]["visual_polish"] for task in run["tasks"]
                          if (task.get("diagnostics") or {}).get("visual_polish")])
        if "playtest_polish" in job:
            policy = run.get("game_production") or {}
            enabled = bool(policy.get("playtest_polish"))
            verified = run.get("agent_game_gate") and runtime_settings.get("web_playtest_polish") is enabled
            cards = [entry["polish"] for task in run["tasks"] for entry in task.get("playtests") or [] if entry.get("polish")]
            result["playtest_polish"] = dict(enabled=enabled if verified else None, cards=len(cards),
                                             seed=(policy.get("choice_routes") or {}).get("seed"),
                                             comparisons=sum("comparison" in card for card in cards))
            result["playtest_polish"].update(preview_polish_counts(
                svc.storage.iter_run_events(pid, run["id"]), svc.storage.project_dir(pid), run["id"]))
        if "decision_recheck" in job:
            result["decision_recheck"] = decision_recheck_record(run, svc.storage)
        if fixture:
            result["static_entry_written"] = svc.storage.read_game_file(pid, "index.html").strip() == "<html><title>Fixture</title>Fixture</html>"
    finally:
        if resume_stream or compare_stream:
            fields = ("request_number", "retry_of", "network_attempts", "status", "error_code", "transport_error",
                      "http_status", "prompt_tokens", "completion_tokens", "elapsed_ms")
            save(folder / "requests.json", [{key: row[key] for key in fields if key in row} for row in meter.call_records])
        result.update(seconds=round(time.monotonic() - started, 2), model=config["model"],
                      requests=meter.calls, max_requests=meter.limit, usage=meter.usage, usage_complete=meter.usage_complete)
        save(folder / "generation.json", result)
        svc.preview.close()


if __name__ == "__main__":
    if sys.argv[1:2] == ["--generate"]:
        runtime, folder = map(Path, sys.argv[2:])
        sys.path.insert(0, str(runtime / "core"))
        asyncio.run(generate(folder))
    else:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from ruojing.web_quality_benchmark import main
        raise SystemExit(main())
