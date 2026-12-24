"""One isolated production attempt. Only --live can contact Huawei Cloud."""
import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from freeze import MODEL, ORIGIN, ROOT, STUDY, WORK, read, save, sha


def config_key():
    path = ROOT / ".env.maas.local"
    if not path.is_file() or path.resolve() != path:
        raise SystemExit("Local Huawei Cloud configuration unavailable")
    fields = {}
    for line in path.read_text("utf-8-sig").splitlines():
        name, _, value = line.partition("=")
        if name in {"RUOJING_MAAS_API_KEY", "RUOJING_MAAS_MODEL"}:
            fields[name] = value.strip().strip(chr(34) + chr(39))
    if fields.get("RUOJING_MAAS_MODEL") != MODEL or not fields.get("RUOJING_MAAS_API_KEY"):
        raise SystemExit("Unexpected Huawei Cloud model or missing configuration")
    return fields["RUOJING_MAAS_API_KEY"]


async def run(job, dest, live):
    from ruojing.benchmark import MeteredModel
    from ruojing.credentials import SecretFilter
    from ruojing.delivery import current_delivery
    from ruojing.llm import LLMError, OpenAICompatible
    from ruojing.model_policy import estimate_tokens, has_images
    from ruojing.runtime.team import Team
    from ruojing.services import Services
    from scripts.benchmark_web_quality import wait_for_generation

    events = dest / "requests.jsonl"

    def record(kind, **fields):
        with events.open("a", encoding="utf-8") as stream:
            print(json.dumps(dict(event=kind, **fields)), file=stream)

    class Flash(OpenAICompatible):
        async def _stream(self, url, headers, body, *args, **kwargs):
            if url != "https://api.modelarts-maas.com/v2/chat/completions" or body["model"] != MODEL:
                raise RuntimeError("Unexpected model endpoint")
            # Follow the V2 payload accepted by the repository's MaaS adapter.
            body = dict(body)
            if "max_tokens" in body:
                body["max_completion_tokens"] = body.pop("max_tokens")
            body["max_completion_tokens"] = min(job["max_tokens"], body["max_completion_tokens"])
            tools = body.get("tools", [])
            messages = body["messages"]
            record("request", number=meter.calls, tools=[s["function"]["name"] for s in tools],
                   images=bool(has_images(messages)), estimate=estimate_tokens(messages, tools))
            if not live:
                raise LLMError("Offline inspection complete", code="fixture_end")
            reply = await super()._stream(url, headers, body, *args, **kwargs)
            record("response", number=meter.calls, calls=[c.name for c in reply.tool_calls])
            return reply

    def finish(row):
        keys = ("request_number", "network_attempts", "status", "prompt_tokens", "completion_tokens",
                "cached_tokens", "elapsed_ms", "error_code", "http_status", "transport_error")
        record("usage", **{k: row[k] for k in keys if k in row})

    limits = [dict(pattern=MODEL, vision=True, context_window=1048576, max_output=job["max_tokens"])]
    cfg = dict(base_url=ORIGIN, api_key=config_key() if live else "offline", model=MODEL,
               use_environment_proxy=False, temperature=job["temperature"], max_tokens=job["max_tokens"],
               model_limits=limits, post_tool_first_event_timeout=120)
    meter = MeteredModel(cfg, job["max_requests"], on_call=finish, retry_transient=False)
    meter.client = Flash.single_attempt(lambda: meter.config, timeout=300)
    service = Services.create(dest / "home", model=meter)
    started = time.monotonic()
    try:
        service.settings.update(dict(engines=dict(browser_path=job["browser"]),
            llm=dict(model=MODEL, vision_model=MODEL, model_limits=limits, max_tokens=job["max_tokens"],
                     temperature=job["temperature"]),
            agent=dict(max_task_seconds=job["timeout"], max_run_tokens=job["max_run_tokens"],
                       budget_cost_weighted=False, native_image_input=True, web_free_creation=True,
                       web_game_mind=job["profile"] == "mind", web_game_mind_draft=False)))
        service.settings.redact = SecretFilter([cfg["api_key"]]) if live else service.settings.redact
        service.reload()
        store = service.storage
        pid = store.create_project(job["case"], "web", "2d")["id"]
        service.ensure_scaffold(pid)
        if job["profile"] == "incremental":
            store.write_game_bytes(pid, "index.html", (STUDY / "stamp.html").read_bytes())
        initial = store.game_revision(pid)
        team = Team(service)
        trial = team.start(pid, job["prompt"], mode="agent", quality="high", creation_stage="deliver",
                           game_wiki_enabled=False, knowledge_enabled=False,
                           generation_options=dict(image=False, model3d=False))
        info = dict(case=job["case"], arm=job["arm"], profile=job["profile"], initial=initial, model=MODEL,
                    run_id=trial["id"], project_id=pid, game=store.game_dir(pid).relative_to(dest).as_posix(),
                    stream_recovery=dict(enabled=True, resumed=False, continued=False))
        save(dest / "started.json", info)
        trial = await wait_for_generation(team, trial, meter, job, info)
        task = trial["tasks"][0]
        diag = task.get("diagnostics") or {}
        policy = trial.get("game_production") or {}
        verdict = current_delivery(store, pid)
        accepted = bool(trial["status"] == "completed" and verdict.get("accepted") and verdict.get("run_id") == trial["id"])
        info.update(status=trial["status"], accepted=accepted, termination=task.get("termination_reason"),
                    final=store.game_revision(pid), usage=meter.usage, usage_complete=meter.usage_complete,
                    calls=meter.calls, responses=meter.responses, seconds=round(time.monotonic() - started, 2),
                    policy=[key for key in ("creation_focus", "free_creation", "autonomous", "game_mind")
                            if policy.get(key)], budget=(trial.get("token_budget") or {}).get("limit"),
                    diagnostics={key: diag[key] for key in ("opening_progress","creation_context","mind_context_saved")
                                 if key in diag})
        save(dest / "generation.json", info)
        if not live:
            first = next((json.loads(line) for line in events.read_text().splitlines()
                          if json.loads(line)["event"] == "request"), None) if events.exists() else None
            if not first or info["budget"] != 200000:
                raise RuntimeError((job["case"], task.get("error"), first, info))
            print("offline", job["case"], job["arm"], initial[:10], info["policy"], first["estimate"], first["tools"][:3])
        else:
            print(job["case"], job["arm"], info["status"], info["accepted"], info["calls"], info["usage"], flush=True)
    finally:
        service.preview.close()
        await meter.client.aclose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arm", choices=("before", "after"))
    parser.add_argument("case", choices=("loom", "wind", "radio", "stamp", "all"))
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    manifest = read(WORK / "frozen.json")
    if any(sha(STUDY / name) != digest for name, digest in manifest["files"].items()):
        raise SystemExit("Study inputs changed")
    source = WORK / args.arm
    sys.path.insert(0, str(source / "core"))
    from ruojing.web_quality_benchmark import source_hash

    if source_hash(source) != manifest["sources"][args.arm]:
        raise SystemExit("Source changed")
    if args.live and args.case == "all":
        raise SystemExit("Select one frozen job")
    for row in manifest["jobs"]:
        if row["arm"] != args.arm or args.case not in ("all", row["case"]):
            continue
        dest = WORK / "runs" / row["case"] / args.arm
        if sha(dest / "job.json") != row["sha256"]:
            raise SystemExit("Job changed")
        job = read(dest / "job.json")
        if (job["max_requests"], job["max_run_tokens"], job["model"]) != (16, 200000, MODEL):
            raise SystemExit("Unexpected budget or model")
        if args.live:
            if (dest / "home").exists() or (dest / "requests.jsonl").exists():
                raise SystemExit("Attempt already started")
            save(dest / "attempt.json", dict(job=row["sha256"], model=MODEL))
            asyncio.run(run(job, dest, True))
        else:
            with TemporaryDirectory(dir=WORK) as tmp:
                asyncio.run(run(job, Path(tmp), False))


if __name__ == "__main__":
    main()
