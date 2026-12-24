"""Round nine build and jobs on the model in .env.rj-test.local. Only 'live CASE' calls the provider.

The build, prompts, starting projects and limits match round nine (f22e). Only the model
connection differs, so results are not comparable with Huawei Cloud Flash rounds.
"""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import shutil
import sys
import time
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import round9 as ninth
from round7 import CASES, ROOT, freeze, read, save, sha

SOURCE = ninth.WORK
WORK = SOURCE.with_name("f22f")
ENV = ROOT / ".env.rj-test.local"
MODEL = "gpt-6.3-astra"
HOST = "api.orange30.top"


def credentials():
    fields = {}
    for line in ENV.read_text("utf-8-sig").splitlines():
        name, sep, value = line.strip().partition("=")
        if sep and name in {"RJ_TEST_URL", "RJ_TEST_MODEL", "RJ_TEST_KEY"}:
            fields[name] = value.strip().strip(chr(34) + chr(39))
    url = urlsplit(fields.get("RJ_TEST_URL", ""))
    if (url.scheme != "https" or url.hostname != HOST or url.username or url.query or url.fragment
            or fields.get("RJ_TEST_MODEL") != MODEL or not fields.get("RJ_TEST_KEY")):
        raise SystemExit("Unexpected model configuration")
    base = fields["RJ_TEST_URL"].rstrip("/")
    if not url.path.strip("/"):
        base += "/v1"
    return base, fields["RJ_TEST_KEY"]


def prepare():
    plan = ninth.validate()
    WORK.mkdir(exist_ok=False)
    shutil.copytree(SOURCE / "after", WORK / "after")
    if read(WORK / "after/manifest.json") != read(SOURCE / "after/manifest.json"):
        raise SystemExit("Source copy changed")
    jobs = []
    for row in plan["jobs"]:
        rel = Path("runs") / row["case"] / "after/job.json"
        (WORK / rel).parent.mkdir(parents=True)
        save(WORK / rel, dict(read(SOURCE / rel), model=MODEL))
        jobs.append(dict(row, sha256=sha(WORK / rel)))
    save(WORK / "frozen.json", dict(plan, jobs=jobs, model=MODEL, host=HOST, driver=sha(Path(__file__)),
                                    base=dict(work=SOURCE.name, frozen=sha(SOURCE / "frozen.json"))))
    validate()
    print("Frozen", plan["sources"]["after"], sha(WORK / "frozen.json"))


def validate():
    base = ninth.validate()
    plan = read(WORK / "frozen.json")
    if (plan["driver"] != sha(Path(__file__)) or plan["model"] != MODEL or plan["host"] != HOST
            or plan["base"] != dict(work=SOURCE.name, frozen=sha(SOURCE / "frozen.json"))
            or plan["sources"] != base["sources"]
            or read(WORK / "after/manifest.json") != read(SOURCE / "after/manifest.json")):
        raise SystemExit("Changed driver or source")
    for row, original in zip(plan["jobs"], base["jobs"], strict=True):
        rel = Path("runs") / original["case"] / "after/job.json"
        job = read(WORK / rel)
        if (row != dict(original, sha256=sha(WORK / rel)) or job != dict(read(SOURCE / rel), model=MODEL)
                or (job["max_requests"], job["max_run_tokens"], job["timeout"]) != (16, 200000, 900)):
            raise SystemExit("Changed job")
    return plan


async def run(job, dest, live):
    from ruojing.benchmark import MeteredModel
    from ruojing.credentials import SecretFilter
    from ruojing.delivery import current_delivery
    from ruojing.llm import LLMError, OpenAICompatible
    from ruojing.model_policy import estimate_tokens, has_images
    from ruojing.runtime.team import Team
    from ruojing.services import Services
    from scripts.benchmark_web_quality import wait_for_generation

    base_url, key = credentials() if live else ("https://example.invalid/v1", "offline")
    events = dest / "requests.jsonl"

    def record(kind, **fields):
        with events.open("a", encoding="utf-8") as stream:
            print(json.dumps(dict(event=kind, **fields)), file=stream)

    class Relay(OpenAICompatible):
        async def _stream(self, url, headers, body, *args, **kwargs):
            if url != base_url + "/chat/completions" or body["model"] != MODEL:
                raise RuntimeError("Unexpected model endpoint")
            tools = body.get("tools", [])
            messages = body["messages"]
            texts = [m["content"] for m in messages if m["role"] == "tool" and isinstance(m.get("content"), str)]
            notes = [m["content"] for m in messages if m["role"] == "user" and isinstance(m.get("content"), str)]
            cap = body.get("max_completion_tokens", body.get("max_tokens"))
            record("request", number=meter.calls, focus=any("本轮优先用 play_game 实测" in s for s in notes),
                   finish=any("本次只用文字简短交稿" in s for s in notes), effort=body.get("reasoning_effort"),
                   cap=cap, hints=sum("源码候选，仅供 play_game 实测" in s for s in texts),
                   shortened=sum("旧页中段省略" in s for s in texts), tools=[s["function"]["name"] for s in tools],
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

    cfg = dict(base_url=base_url, api_key=key, model=MODEL, protocol="openai",
               temperature=job["temperature"], max_tokens=job["max_tokens"], post_tool_first_event_timeout=120)
    meter = MeteredModel(cfg, job["max_requests"], on_call=finish, retry_transient=False)
    meter.client = Relay.single_attempt(lambda: meter.config, timeout=300)
    service = Services.create(dest / "home", model=meter)
    started = time.monotonic()
    try:
        service.settings.update(dict(engines=dict(browser_path=job["browser"]),
            llm=dict(base_url=base_url, protocol="openai", model=MODEL, vision_model=MODEL,
                     max_tokens=job["max_tokens"], temperature=job["temperature"]),
            agent=dict(max_task_seconds=job["timeout"], max_run_tokens=job["max_run_tokens"],
                       budget_cost_weighted=False, native_image_input=True, web_free_creation=True,
                       web_game_mind=job["profile"] == "mind", web_game_mind_draft=False)))
        service.settings.redact = SecretFilter([key]) if live else service.settings.redact
        service.reload()
        if service.settings.get("llm.base_url") != base_url:
            raise RuntimeError("Unexpected tool service")
        store = service.storage
        pid = store.create_project(job["case"], "web", "2d")["id"]
        service.ensure_scaffold(pid)
        if job["profile"] == "incremental":
            store.write_game_bytes(pid, "index.html", (freeze.STUDY / "stamp.html").read_bytes())
        initial = store.game_revision(pid)
        team = Team(service)
        trial = team.start(pid, job["prompt"], mode="agent", quality="high", creation_stage="deliver",
                           game_wiki_enabled=False, knowledge_enabled=False,
                           generation_options=dict(image=False, model3d=False))
        info = dict(case=job["case"], arm="after", profile=job["profile"], initial=initial, model=MODEL,
                    run_id=trial["id"], project_id=pid, game=store.game_dir(pid).relative_to(dest).as_posix(),
                    stream_recovery=dict(enabled=True, resumed=False, continued=False))
        save(dest / "started.json", info)
        trial = await wait_for_generation(team, trial, meter, job, info)
        task = trial["tasks"][0]
        policy = trial.get("game_production") or {}
        verdict = current_delivery(store, pid)
        accepted = bool(trial["status"] == "completed" and verdict.get("accepted") and verdict.get("run_id") == trial["id"])
        info.update(status=trial["status"], accepted=accepted, termination=task.get("termination_reason"),
                    final=store.game_revision(pid), usage=meter.usage, usage_complete=meter.usage_complete,
                    calls=meter.calls, responses=meter.responses, seconds=round(time.monotonic() - started, 2),
                    policy=[k for k in ("creation_focus", "free_creation", "autonomous", "game_mind") if policy.get(k)],
                    budget=(trial.get("token_budget") or {}).get("limit"))
        save(dest / "generation.json", info)
        if not live:
            first = next((json.loads(line) for line in events.read_text().splitlines()
                          if json.loads(line)["event"] == "request"), None) if events.exists() else None
            if not first or info["budget"] != 200000:
                raise RuntimeError((job["case"], task.get("error"), first, info))
            print("offline", job["case"], initial[:10], info["policy"], first["estimate"], first["tools"][:3], first["cap"])
        else:
            print(job["case"], info["status"], info["accepted"], info["calls"], info["usage"], flush=True)
    finally:
        service.preview.close()
        await meter.client.aclose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "preflight", "live", "audit", "waits"))
    parser.add_argument("case", nargs="?", choices=CASES)
    args = parser.parse_args()
    if args.action == "prepare":
        return prepare()
    plan = validate()
    freeze.WORK = WORK
    sys.path.insert(0, str(WORK / "after/core"))
    from ruojing.web_quality_benchmark import source_hash

    if source_hash(WORK / "after") != plan["sources"]["after"]:
        raise SystemExit("Changed source")
    if args.action in ("audit", "waits"):
        if not args.case or (args.action == "waits" and args.case != "wind"):
            raise SystemExit("Specify one case, extra waits only apply to wind")
        import verify
        return asyncio.run(verify.verify(args.case, "after", "recheck" if args.action == "waits" else "audit"))
    if args.action == "live" and not args.case:
        raise SystemExit("One explicit case required")
    for row in plan["jobs"]:
        if args.case not in (None, row["case"]):
            continue
        dest = WORK / "runs" / row["case"] / "after"
        if sha(dest / "job.json") != row["sha256"]:
            raise SystemExit("Job changed")
        job = read(dest / "job.json")
        if args.action == "live":
            if (dest / "home").exists() or (dest / "requests.jsonl").exists():
                raise SystemExit("Attempt already started")
            save(dest / "attempt.json", dict(job=row["sha256"], model=MODEL))
            asyncio.run(run(job, dest, True))
        else:
            with TemporaryDirectory(dir=WORK) as tmp:
                asyncio.run(run(job, Path(tmp), False))


if __name__ == "__main__":
    main()
