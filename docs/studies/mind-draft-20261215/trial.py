"""Single authorized case. Only --live contacts the configured provider. A live directory cannot be reused."""
import argparse
import asyncio
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OUT = ROOT / ".validation/gm20/trial"
SRC = OUT / "source"
LOCK = OUT / "conditions.json"
sys.path.insert(0, str(HERE.parent / "mind-guidance-20261214"))
import generate as original
from generate import BROWSER, image_records, read, sha, write

MODEL = "gpt-6.3-astra"
CASE = "cloud1"
LIMITS = dict(max_requests=24, max_run_tokens=800000, timeout=900, pages=12)
DRAFT_TOOLS = sorted(("read_file", "edit_file", "write_file", "play_game"))


def setup():
    from ruojing.web_quality_benchmark import source_hash
    from ruojing.tools.playtest import PLAYTEST_PAGE_LIMIT

    assert LIMITS == original.BOOK["limits"] and PLAYTEST_PAGE_LIMIT == LIMITS["pages"]
    reference = read(ROOT / ".validation/rj17/codex/cloud1/result.json")
    assert reference["prompt"] == original.task(CASE) and reference["model"] == MODEL
    return dict(source=source_hash(SRC), browser=sha(BROWSER.read_bytes()), model=MODEL,
                prompt=sha(reference["prompt"].encode()), limits=LIMITS,
                script=sha(Path(__file__).read_bytes()), helper=sha(Path(original.__file__).read_bytes()))


def job():
    return dict(original.job(CASE, "free", read(LOCK)["source"], BROWSER),
                game_mind_preview_guidance=False, game_mind_draft=True)


def worker(live, folder):
    from ruojing import llm
    from ruojing.runtime import mind_draft
    from ruojing.playtest_assets import source_revision
    from scripts.benchmark_web_quality import generate

    history = []
    wire = []
    original_chat = llm.OpenAICompatible.chat
    observe = llm._observe_request
    submit = mind_draft.handoff

    def handoff(agent, reason):
        game = agent.ctx.services.storage.game_dir(agent.ctx.project_id)
        submit(agent, reason)
        if (folder / "draft").exists():
            return
        assert not any(f.is_symlink() for f in game.rglob("*"))
        copy = shutil.copytree(game, folder / "draft")
        assert source_revision(copy) == agent.result.diagnostics["mind_draft"]["revision"]
        write(folder / "submission.json", dict(reason=reason, calls=len(history), revision=source_revision(copy)))
        print("submitted", reason, "after", len(history), "calls", file=sys.stderr, flush=True)

    def capture(body):
        assert live and len(wire) < LIMITS["max_requests"] and body["model"] == MODEL
        wire.append({k: body[k] for k in ("model", "max_completion_tokens", "max_tokens", "temperature",
                                         "reasoning_effort", "reasoning_mode") if k in body})
        write(folder / "wire.json", wire, replace=True)
        return observe(body)

    async def chat(self, messages, tools=None, **kwargs):
        names = sorted(t["function"]["name"] for t in tools or [])
        assert (kwargs.get("model") or MODEL) == MODEL
        if not history:
            system = messages[0]["content"]
            assert "# GameMind 自主起稿" in system and "playthrough.json" not in system
            assert "本次固定验收清单" not in system and "bindMovementKeyboard" not in str(messages)
            assert not any(text in system for text in ("精细的像素绘景", "（game-art v", "（game-qa v"))
            assert names == DRAFT_TOOLS and not image_records(messages)
            assert any(original.task(CASE) in str(m["content"]) for m in messages if m["role"] == "user")
            opening = dict(messages=messages, tools=tools)
            if live:
                assert opening == read(OUT / "probe/opening.json")
            write(folder / "opening.json", opening)
        assert len(history) < LIMITS["max_requests"]
        images = image_records(messages)
        row = dict(request=len(history)+1, tools=names, images=images)
        history.append(row)
        write(folder / "calls.json", history, replace=True)
        if not live:
            return llm.ChatResult(content="已核验首轮请求。")
        # Leave substantial space in addition to the runtime budget. No unmetered retries.
        spent = sum(t.get("total", 0) for t in history)
        message_bytes = sum(len(json.dumps(m, ensure_ascii=False).encode()) for m in messages
                            if not isinstance(m.get("content"), list))
        multi = sum(len(part.get("text", "").encode()) for m in messages if isinstance(m.get("content"), list)
                    for part in m["content"])
        reserved = message_bytes + multi + len(json.dumps(tools, ensure_ascii=False).encode()) + 16384*len(images) + 4096
        row["reserve"] = reserved + int(kwargs.get("max_tokens") or 32768)
        if spent + row["reserve"] > LIMITS["max_run_tokens"]:
            row.update(blocked=True, total=0)
            write(folder / "calls.json", history, replace=True)
            raise llm.LLMError("保守预留后已达实验额度。", code="benchmark_request_limit")
        row["total"] = row["reserve"]
        try:
            result = await original_chat(self, messages, tools, **kwargs)
            usage = result.usage or {}
            tokens = {k: usage.get(k) for k in ("prompt_tokens", "completion_tokens")}
            assert all(type(n) is int and n >= 0 for n in tokens.values())
            row.update(tokens=tokens, total=sum(tokens.values()),
                       actions=[a.name for a in result.tool_calls if a.name.isidentifier()])
            print(row["request"], "tools", len(names), row["actions"], row["total"],
                  "widths", sorted({x["width"] for x in images}), file=sys.stderr, flush=True)
            return result
        finally:
            write(folder / "calls.json", history, replace=True)

    assert read(folder / "job.json") == job() and not (folder / "home").exists()
    with patch.object(llm.OpenAICompatible, "chat", chat), patch.object(llm, "_observe_request", capture), \
            patch.object(mind_draft, "handoff", handoff), contextlib.redirect_stdout(io.StringIO()):
        asyncio.run(generate(folder))
    result = read(folder / "generation.json")
    assert history and (folder / "opening.json").exists()
    run = read(folder / result["run_file"])
    policy = run["game_production"]
    assert policy["game_mind_draft"] and run["runtime_settings"]["web_game_mind_draft"]
    assert len(policy["gates"]) == 11 and result["model"] == MODEL
    assert result["requests"] <= 24 and sum(result["usage"].values()) <= 800000
    if live:
        assert len(wire) <= 24 and not any(item.get("network_attempts", 0) > 1 for item in read(folder / "requests.json"))
    print("status", result["status"], "requests", result["requests"], "usage", result["usage"])


def main():
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    for arg in ("freeze", "probe", "live"):
        group.add_argument("--" + arg, action="store_true")
    parser.add_argument("--worker", action="store_true")
    opts = parser.parse_args()
    if not __debug__:
        raise RuntimeError("requires assertions")
    sys.path.insert(0, str((ROOT if opts.freeze else SRC) / "core"))
    if opts.freeze:
        from ruojing.benchmark_snapshot import capture
        assert not LOCK.exists() and not (OUT / "live").exists()
        SRC.mkdir(parents=True, exist_ok=False)
        capture(ROOT, SRC)
        write(LOCK, setup())
        print("frozen", read(LOCK)["source"])
        return
    assert setup() == read(LOCK)
    folder = OUT / ("live" if opts.live else "probe")
    if opts.worker:
        assert os.environ["RJ_TEST_MODEL"] == MODEL
        return worker(opts.live, folder)
    if opts.live:
        assert (OUT / "probe/opening.json").is_file() and (OUT / "probe/generation.json").is_file()
    from ruojing.process_env import child_environment
    cfg = original.provider() if opts.live else dict(RJ_TEST_MODEL=MODEL, RJ_TEST_URL="https://example.invalid",
                                                    RJ_TEST_KEY="local-probe-only")
    folder.mkdir(exist_ok=False)
    write(folder / "job.json", job())
    cmd = [sys.executable, "-I", "-B", "-X", "utf8", "-u", str(Path(__file__).resolve()),
           "--live" if opts.live else "--probe", "--worker"]
    process = subprocess.run(cmd, env=child_environment(cfg), cwd=SRC / "core", stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=1060)
    if process.returncode:
        if opts.live:
            print("Stopped. Review local metering and game state before any further action.")
        else:
            print(process.stderr.decode("utf8", errors="replace")[-1250:])
        raise SystemExit(process.returncode)
    print(process.stdout.decode("utf8", errors="replace")[-180:])


if __name__ == "__main__":
    main()
