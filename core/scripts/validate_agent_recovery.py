"""Opt-in live acceptance. Credentials are read only from RJ_TEST_* process variables.

Run from core: python -B scripts/validate_agent_recovery.py --output <isolated directory>
Uses only generated fixture data; never opens an existing user project.
"""
import argparse
import asyncio
import json
import os
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pydantic import BaseModel, Field

from ruojing.llm import OpenAICompatible
from ruojing.runtime.context import SUMMARY_INSTRUCTION
from ruojing.runtime.roles import Role
from ruojing.runtime.team import Team
from ruojing.runtime.tools import registry
from ruojing.services import Services


async def validate(root):
    if root.exists():
        raise ValueError("Use a new output directory for each acceptance run")
    root.mkdir(parents=True)
    config = {"base_url": os.environ["RJ_TEST_URL"], "model": os.environ["RJ_TEST_MODEL"],
              "api_key": os.environ["RJ_TEST_KEY"], "max_tokens": 2200, "temperature": 0.1}
    # A local proxy may be stopped; this opt-in process does not alter host settings.
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        os.environ.pop(key, None)
    client = OpenAICompatible(lambda: config, retries=1, timeout=90)
    tokens = {str(n): uuid.uuid4().hex[:16] for n in range(1, 5)}
    reads = []
    summaries = []
    paused = asyncio.Event()
    task_requests = []

    class FixtureArgs(BaseModel):
        part: int = Field(ge=1, le=4)

    @registry.register("inspect_fixture", "Read one generated source. Preserve its exact receipt identifier.", FixtureArgs,
                       parallel_safe=True)
    async def inspect_fixture(ctx, args):
        await asyncio.sleep((5 - args.part) * .03)
        reads.append(args.part)
        record = json.dumps({"part": str(args.part), "receipt": tokens[str(args.part)]})
        return record + "\n" + (f"Fixture {args.part}: historical diagnostic filler; ignore this line.\n" * 145) + record

    class PausingModel:
        async def chat(self, messages, tools=None, **kwargs):
            if messages[-1].get("content") == SUMMARY_INSTRUCTION:
                result = await client.chat(messages, tools, **kwargs)
                summaries.append({"finish_reason": result.finish_reason, "usage": result.usage})
                return result
            if summaries:
                paused.set()
                await asyncio.Event().wait()
            task_requests.append(len(messages))
            return await client.chat(messages, tools, **kwargs)

    svc = Services.create(root, model=PausingModel())
    svc.settings.update({"agent": {"context_budget": 16000, "max_steps": 14, "llm_compaction": True}})
    role = Role("acceptance", "验收", "验收", "isolated runtime acceptance",
                ["write_file", "read_file", "inspect_fixture"], prompt="Follow the task in order. Use tools to verify files.")
    svc.roles[role.id] = role
    project = svc.storage.create_project("隔离运行时验收", "web", "2d")
    team = Team(svc)
    run = team.start(project["id"],
                     "Perform these phases strictly in order. 1. Write started.txt with exactly STARTED_ONCE. "
                     "2. Read all four inspect_fixture parts (1,2,3,4), preferably in one parallel batch. "
                     "3. Write receipts.json as a JSON object mapping each part string to its EXACT receipt identifier. "
                     "The identifiers must come from the tool outputs; retrieve archived history if needed. "
                     "4. Read receipts.json back and confirm it matches all four sources. Then report completion. "
                     "Do not rewrite started.txt after it has been written. Do not create other files.", "expert", role.id)
    task = team.active[run["id"]]
    waiter = asyncio.create_task(paused.wait())
    try:
        done, _ = await asyncio.wait([task, waiter], timeout=240, return_when=asyncio.FIRST_COMPLETED)
        if waiter not in done:
            raise AssertionError(f"Compaction boundary not reached: {run['status']} {run.get('error')}")
        marker = svc.storage.game_dir(project["id"]) / "started.txt"
        assert marker.read_text("utf-8").strip() == "STARTED_ONCE"
        stamp = marker.stat().st_mtime_ns
    finally:
        waiter.cancel()
        await asyncio.gather(waiter, return_exceptions=True)
        await team.shutdown()
    assert run["status"] == "interrupted"
    before_usage = len(summaries)
    restored_svc = Services.create(root, model=client)
    restored_svc.roles[role.id] = role
    restored = Team(restored_svc)
    try:
        await restored.restore()
        await asyncio.wait_for(asyncio.gather(*list(restored.active.values())), 240)
        result = restored.get(run["id"])
        assert result["status"] == "completed", result.get("error")
        actual = json.loads((restored_svc.storage.game_dir(project["id"]) / "receipts.json").read_text("utf-8"))
        assert actual == tokens, {"actual": actual, "expected": tokens}
        assert marker.stat().st_mtime_ns == stamp, "The completed mutation was repeated"
        assert sorted(reads) == [1, 2, 3, 4], "A completed fixture read was replayed"
        report = dict(model=config["model"], run_id=result["id"], status=result["status"],
                      resume_count=result["resume_count"], usage=result["usage"],
                      diagnostics=result["tasks"][0]["diagnostics"],
                      live_summaries_before_restart=before_usage, fixture_completion_order=reads,
                      marker_not_rewritten=True, receipt_identifiers_verified=True)
        (root / "acceptance-result.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
        print(json.dumps(report, ensure_ascii=True), flush=True)
    finally:
        await restored.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    asyncio.run(validate(parser.parse_args().output.resolve()))
