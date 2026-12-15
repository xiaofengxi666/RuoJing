"""Offline follow-up. Requires the local archived trials and a matching App Server build.

The App Server can only see the loopback fixture. The Python API client uses
in-memory HTTP responses with a dummy key. Never write raw traffic to the report.
"""
import asyncio
import hashlib
import io
import json
import os
import sys
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[3]
BASE = ROOT / ".validation"
OUT = BASE / "fh19"
OLD = BASE / "rj17/codex"
FREE = BASE / "rj18/free"
MODEL = "gpt-6.3-astra"
sys.path[:0] = [str(OUT / "source/core"), str(BASE / "q13")]
from ruojing.llm import OpenAICompatible
from ruojing.model_policy import reasoning_protocol
from scripts.benchmark_web_quality import generate

# Match the tool schema of the source-built catalog harness.
sys.argv.append("--source")
import catalog_live as bridge
from catalog_trial import BUILT, CAT, SYSTEM


def read(file):
    return json.loads(file.read_bytes())


def digest(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def provider_class():
    # Only classify the URL locally. Do not use the real address or credentials for replay.
    with (ROOT / ".env.rj-test.local").open(encoding="utf-8-sig") as file:
        line = next(line for line in file if line.strip().startswith("RJ_TEST_URL="))
    url = dotenv_values(stream=io.StringIO(line), interpolate=False)["RJ_TEST_URL"]
    return reasoning_protocol(url, MODEL)


def historical():
    fixed = read(OLD / "conditions.json")["frozen"]
    assert dict(binary_sha=digest(BUILT), catalog_sha=digest(CAT),
                template_sha=hashlib.sha256(SYSTEM.encode()).hexdigest()) == fixed
    hashes = {}
    for filename in ("llm.py", "model_policy.py"):
        hashes[filename] = digest(OUT / "source/core/ruojing" / filename)
        for source in (BASE / "rj17/mind/source", BASE / "rj18/source", ROOT):
            assert digest(source / "core/ruojing" / filename) == hashes[filename]
    evidence = read(OUT / "evidence.json")
    rows = {}
    for name, trial in evidence["trials"].items():
        result = read(OLD / name / "result.json")
        assert all(result[key] == val for key, val in fixed.items())
        assert result["model"] == MODEL
        assert digest(OLD / name / "result.json") == digest(OUT / "reference/codex" / name / "result.json")
        catalog = read(OLD / name / "fixture-home/test-catalog.json")
        default = next(m["default_reasoning_level"] for m in catalog["models"] if m["slug"] == MODEL)
        row = rows[name] = {"codex": dict(catalog_default=default, requests=result["requests"],
            **result["usage"], before_play=result["tools"].index("play_game"),
            pages=[read(OLD / name / f"page{i}/trial.json")["device"] for i in range(1, result["pages"] + 1)])}
        for group, folder in (("prefix", FREE / name), ("self", OUT / "live/self" / name),
                              ("notes", OUT / "live/notes" / name)):
            job = read(folder / "job.json")
            assert job["prompt"] == result["prompt"]
            cfg = read(folder / "home/settings.json")["llm"]
            assert cfg["model"] == MODEL and cfg["protocol"] == "openai"
            assert cfg["reasoning_effort"] == "auto"
            assert not reasoning_protocol(cfg["base_url"], MODEL, cfg["protocol"])
            generation = read(folder / "generation.json")
            run = read(folder / generation["run_file"])
            calls = [c for seq in run["session_model_calls"].values() for c in seq]
            count = generation["free_creation"]["preview"]["step"] - 1
            assert count == trial["self"]["prefix_requests"] == trial["notes"]["prefix_requests"]
            if group != "prefix":
                assert count == read(folder / "audit.json")["archive"]
            calls = calls[:count] if group == "prefix" else calls[count:]
            assert all(c["model"] == MODEL and c["network_attempts"] == 1 for c in calls)
            parts = {}
            for purpose in sorted({c["purpose"] for c in calls}):
                batch = [c for c in calls if c["purpose"] == purpose]
                parts[purpose] = dict(requests=len(batch),
                    **{key: sum(c[key] for c in batch) for key in ("prompt_tokens", "completion_tokens")},
                    effort_fields=sum("sent_reasoning_effort" in c for c in batch),
                    mode_fields=sum("sent_reasoning_mode" in c for c in batch))
            expected = trial["self"]["prefix_usage"] if group == "prefix" else trial[group]["new_usage"]
            assert all(sum(c[k] for c in calls) == expected[k] for k in ("prompt_tokens", "completion_tokens"))
            row[group] = parts
    return dict(codex_frozen=fixed, shared_source=hashes, current_provider_class=provider_class(),
                project_policy_supports_effort=False, project_setting="auto", trials=rows)


async def replay():
    # Public placeholder solely for the client capability branch. No HTTP connection.
    fake_env = dict(RJ_TEST_MODEL=MODEL, RJ_TEST_URL="https://api.openai.com/v1", RJ_TEST_KEY="offline-dummy")
    assert provider_class() == reasoning_protocol(fake_env["RJ_TEST_URL"], MODEL) == "openai"
    tmp = OUT / "mock" / uuid4().hex[:10]
    captures = []
    def respond(request):
        assert request.url.host == "api.openai.com"
        assert request.headers["Authorization"] == "Bearer offline-dummy"
        body = json.loads(request.content)
        allowed = ("model", "temperature", "max_tokens", "max_completion_tokens",
                   "reasoning_effort", "reasoning_mode", "reasoning", "thinking")
        captures.append(dict(tools=len(body.get("tools", [])), **{k: body[k] for k in allowed if k in body}))
        event = dict(choices=[dict(index=0, delta=dict(role="assistant", content="OK"), finish_reason="stop")],
                     usage=dict(prompt_tokens=1, completion_tokens=1, total_tokens=2))
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"},
                              content=f"data: {json.dumps(event)}\n\ndata: [DONE]\n\n".encode())
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False) as client:
        with (patch.object(bridge, "load", return_value=fake_env),
              patch.object(OpenAICompatible, "_client", lambda self: client),
              patch.dict(os.environ, fake_env), redirect_stdout(io.StringIO())):
            prompt = read(OLD / "cloud1/result.json")["prompt"]
            test = bridge.CatalogTest(tmp / "codex", prompt)
            await asyncio.wait_for(test.run(prompt), 50)
            assert test.status == "completed" and len(test.payload) == len(captures) == 1 and not test.block
            body = test.payload[0]
            first = captures[0]
            await test.outgoing({**body, "reasoning": {"effort": "high"}})
            assert not test.block and len(captures) == 2 and first == captures[1]
            # A positive control checks that the same downstream serializer can really send high.
            await test.meter.chat(*test.messages(body), reasoning_effort="high")
            assert captures[2]["reasoning_effort"] == "high"
            await test.meter.client.aclose()
            rj = tmp / "ruojing"
            rj.mkdir()
            (rj / "job.json").write_bytes((OUT / "live/self/cloud1/job.json").read_bytes())
            await asyncio.wait_for(generate(rj), 60)
            assert len(captures) > 3
            assert {k: v for k, v in first.items() if k != "tools"} == {
                k: v for k, v in captures[3].items() if k != "tools"}
    return dict(mocked=True, codex_inbound=(body.get("reasoning") or {}).get("effort"),
                codex_forwarded=first, codex_forced_high_forwarded=captures[1],
                direct_high_control=captures[2], ruojing_first=captures[3])


if __name__ == "__main__":
    record = historical()
    record["offline"] = asyncio.run(replay())
    (OUT / "wire.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(record["offline"]))
