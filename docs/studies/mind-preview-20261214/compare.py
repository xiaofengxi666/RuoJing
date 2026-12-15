"""Paired continuation from four recorded first plays. Only --live can contact a provider."""
import argparse
import asyncio
import contextlib
import copy
import io
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent / "mind-guidance-20261214"))
import generate as opening
from generate import BROWSER, digest, image_records, read, sha, write

DATA = ROOT / ".validation/fh19"
ARCHIVE = ROOT / ".validation/rj18/free"
SOURCE = DATA / "source"
SPEC = read(HERE / "protocol.json")
sys.path.insert(0, str(SOURCE / "core"))


def draft(name):
    folder = ARCHIVE / name
    old = read(folder / "generation.json")
    run = read(folder / old["run_file"])
    diag = run["tasks"][0]["diagnostics"]["mind_preview"]
    project = folder / "home/projects" / old["project_id"]
    preview = project / "runtime/playtests" / diag["evidence_id"]
    report = read(preview / "report.json")
    assert old["model"] == SPEC["model"] and read(folder / "job.json")["prompt"] == opening.task(name)
    assert not run["game_production"]["game_mind_art_guidance"]
    assert report["ok"] and report["evidence_scope"] == "choice_preview" and report["preview_source"] == "game_mind"
    assert report["revision"] == diag["revision"] == old["free_creation"]["preview"]["revision"]
    assert report["run_id"] == old["run_id"] and report["id"] == diag["evidence_id"]
    calls = read(folder / "calls.json")
    images = [s["sha256"] for s in report["screenshots"]]
    assert len(images) == 3 and all(sha((preview / s["file"]).read_bytes()) == s["sha256"]
                                    for s in report["screenshots"] if Path(s["file"]).name == s["file"])
    replies = []
    log, = (project / "runtime/rollouts" / old["run_id"]).glob("*.jsonl")
    for line in log.read_bytes().splitlines():
        row = json.loads(line)
        if row["type"] == "tool.started" and row["data"]["call"]["id"] == "rj_mind_preview":
            assert row["data"]["key"].endswith(report["revision"])
            break
        if row["type"] == "checkpoint":
            for m in row["data"]["tail"]:
                if m["role"] == "assistant" and not m.get("_provenance"):
                    names = [t["function"]["name"] for t in m["tool_calls"]]
                    call = calls[len(replies)]
                    assert names == call["calls"] and set(names) <= {"write_file", "edit_file"}
                    assert call["maker"] and not any(call["art"]) and not call["images"]
                    replies.append((m, call["tokens"]))
    else:
        raise ValueError("Preview missing from rollout")
    order = [i["sha256"] for i in calls[len(replies)]["images"]]
    assert sorted(order) == sorted(images)
    return replies, report, preview, order


def conditions():
    from ruojing.web_quality_benchmark import source_hash
    from ruojing.tools.playtest import PLAYTEST_PAGE_LIMIT

    frozen = read(DATA / "conditions.json")
    assert frozen["source"] == source_hash(SOURCE) and frozen["browser"] == sha(BROWSER.read_bytes())
    assert frozen["book"] == sha(opening.BOOK_PATH.read_bytes())
    assert opening.SPEC["limits"] == SPEC["limits"] and opening.SPEC["model"] == SPEC["model"]
    assert SPEC["limits"]["pages"] == PLAYTEST_PAGE_LIMIT
    assert sorted(SPEC["order"]) == sorted([n, a] for n in SPEC["cases"] for a in ("self", "notes"))
    return dict(source=frozen["source"], browser=frozen["browser"], protocol=digest(SPEC),
                driver=sha(Path(__file__).read_bytes()), helper=sha(Path(opening.__file__).read_bytes()),
                drafts={n: digest(draft(n)[:2]) for n in SPEC["cases"]})


def fingerprint(messages, tools, notes, images, revision):
    from ruojing.runtime.web_creation import PREVIEW_ART_NOTES, delivery_shortcut, preview_review

    view = copy.deepcopy(messages)
    assert "# GameMind 制作" in view[0]["content"]
    assert all(p not in view[0]["content"] for p in ("（game-art v", "（game-modeling v", "精细的像素绘景"))
    review, = [m for m in view if m.get("role") == "user" and m.get("content") == delivery_shortcut(preview_review(notes))]
    full = digest(view)
    for part in PREVIEW_ART_NOTES:
        assert review["content"].count(part) == int(notes)
        review["content"] = review["content"].replace(part, "")
    assert review["content"] == delivery_shortcut(preview_review(False))
    sent = image_records(view)
    assert [s["sha256"] for s in sent] == images
    assert all(s["original"] and (s["width"], s["height"]) == (320, 568) for s in sent)
    # Local report handles are scoped to each run. Do not alter the real request.
    normalized = re.sub(r"pt_[0-9a-f]{32}", "pt_PREVIEW", json.dumps(view, ensure_ascii=False, sort_keys=True))
    return dict(full=full, notes=notes, common=dict(messages=sha(normalized.encode()), tools=digest(tools),
                images=images, revision=revision))


async def worker(folder, name, arm, live):
    from ruojing.llm import ChatResult, ToolCall, OpenAICompatible
    from ruojing.tools import playtest
    from scripts.benchmark_web_quality import generate

    replies, report, preview, images = draft(name)
    original, record = OpenAICompatible.chat, playtest.record_playtest
    rows = []
    replayed = False
    request_seen = False

    async def play(ctx, args):
        nonlocal replayed
        if replayed:
            return await record(ctx, args)
        assert (ctx.active_call_key or "") == playtest.MIND_PREVIEW_KEY + report["revision"]
        assert ctx.services.storage.game_revision(ctx.project_id) == report["revision"]
        assert len(rows) == len(replies) and args.model_dump(mode="json") == report["scenario"]

        async def observe(browser, game, output, scenario, **options):
            nonlocal replayed
            assert not replayed and not options["require_audio"] and not options["require_performance"]
            output.mkdir(parents=True, exist_ok=True)
            for frame in report["screenshots"]:
                file = frame["file"]
                assert Path(file).name == file
                data = (preview / file).read_bytes()
                assert sha(data) == frame["sha256"]
                (output / file).write_bytes(data)
            replayed = True
            raw = copy.deepcopy(report)
            for key in ("report_url", "contract_hash", "world_model", "polish", "run_id", "id", "preview_source",
                        "evidence_scope", "revision", "scenario"):
                raw.pop(key, None)
            raw["archived_preview"] = report["id"]
            return raw

        with patch.object(playtest, "run_scenario", observe):
            return await record(ctx, args)

    async def chat(self, messages, tools=None, **options):
        nonlocal request_seen
        assert len(rows) < SPEC["limits"]["max_requests"]
        if len(rows) < len(replies):
            m, usage = replies[len(rows)]
            rows.append(dict(kind="archive", tokens=usage, input=digest(messages)))
            return ChatResult(content=m["content"] or "", usage=usage, tool_calls=[
                ToolCall(t["id"], t["function"]["name"], t["function"]["arguments"]) for t in m["tool_calls"]])
        if not request_seen:
            assert replayed
            info = fingerprint(messages, tools, arm == "notes", images, report["revision"])
            write(folder / "input.json", info)
            if live:
                assert info["common"] == read(DATA / "probe" / arm / name / "input.json")["common"]
            request_seen = True
        if not live:
            return ChatResult(content="离线预检完成。")
        assert (options.get("model") or SPEC["model"]) == SPEC["model"]
        entry = dict(kind="model", images=image_records(messages), maker="# GameMind 制作" in str(messages[0]["content"]))
        rows.append(entry)
        write(folder / "calls.json", rows, replace=True)
        try:
            result = await original(self, messages, tools, **options)
            entry.update(tools=[t.name for t in result.tool_calls if t.name.isidentifier()],
                         tokens={k: result.usage[k] for k in ("prompt_tokens", "completion_tokens")
                                 if type((result.usage or {}).get(k)) is int})
            return result
        except BaseException as error:
            entry.update(error=type(error).__name__, code=getattr(error, "code", None), status=getattr(error, "status", None))
            raise
        finally:
            write(folder / "calls.json", rows, replace=True)

    with patch.object(OpenAICompatible, "chat", chat), patch.object(playtest, "record_playtest", play):
        with contextlib.redirect_stdout(io.StringIO()):
            await generate(folder)
    result = read(folder / "generation.json")
    run = read(folder / result["run_file"])
    policy = run["game_production"]
    assert request_seen and policy["game_mind"] and not policy["game_mind_art_guidance"]
    assert policy["game_mind_preview_guidance"] is (arm == "notes") and len(policy["gates"]) == 11
    assert result["free_creation"]["preview"]["revision"] == report["revision"]
    write(folder / "audit.json", dict(gates=policy["gates"], acceptance=digest(run["acceptance"]),
          limits=result["task_limits"], initial=result["initial_revision"], archive=len(replies),
          model=sum(r["kind"] == "model" for r in rows), status=result["status"]))


def pair(base, name):
    a, b = [read(base / arm / name / "input.json") for arm in ("self", "notes")]
    assert a["notes"] is False and b["notes"] is True and a["common"] == b["common"]
    x, y = [read(base / arm / name / "audit.json") for arm in ("self", "notes")]
    assert all(x[k] == y[k] for k in ("gates", "acceptance", "limits", "initial", "archive"))


def main():
    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--live", action="store_true")
    modes.add_argument("--probe", action="store_true")
    parser.add_argument("--case", choices=SPEC["cases"])
    parser.add_argument("--worker", nargs=2)
    args = parser.parse_args()
    if not __debug__:
        raise ValueError("Requires enabled assertions")
    base = DATA / ("live" if args.live else "probe")
    if args.worker:
        name, arm = args.worker
        assert args.worker in SPEC["order"]
        folder = base / arm / name
        assert not (folder / "home").exists()
        asyncio.run(worker(folder, name, arm, args.live))
        return
    from ruojing.process_env import child_environment
    fixed = conditions()
    lock = DATA / "paired.json"
    if args.probe and not lock.exists():
        write(lock, fixed)
    assert read(lock) == fixed
    if args.live:
        for n in SPEC["cases"]:
            pair(DATA / "probe", n)
    cfg = opening.provider() if args.live else dict(RJ_TEST_MODEL=SPEC["model"], RJ_TEST_KEY="offline",
                                                    RJ_TEST_URL="https://example.invalid")
    for name, arm in SPEC["order"]:
        if args.case and name != args.case:
            continue
        folder = base / arm / name
        if folder.exists():
            print("preserved", name, arm)
            continue
        folder.mkdir(parents=True)
        job = opening.job(name, "free", fixed["source"], BROWSER)
        write(folder / "job.json", dict(job, game_mind_preview_guidance=arm == "notes"))
        print("start", name, arm, flush=True)
        cmd = [sys.executable, "-I", "-B", "-X", "utf8", "-u", str(Path(__file__).resolve()),
               "--live" if args.live else "--probe", "--worker", name, arm]
        proc = subprocess.run(cmd, cwd=SOURCE / "core", env=child_environment(cfg), stdin=subprocess.DEVNULL,
                              timeout=SPEC["limits"]["timeout"] + 120, capture_output=args.live)
        if proc.returncode:
            if args.live:
                print("worker error", re.findall(r'compare.py", line (\d+)', proc.stderr.decode("utf8", "replace")))
            raise SystemExit(2)
        result = read(folder / "generation.json")
        print("end", name, arm, result["status"], result["requests"], result["seconds"], flush=True)
        if all((base / a / name / "audit.json").exists() for a in ("self", "notes")):
            pair(base, name)
            print("matched", name, flush=True)
        if args.live and any(c.get("code") == "quota_exceeded" or c.get("status") in (401, 402, 403)
                            for c in read(folder / "calls.json")):
            print("service unavailable", flush=True)
            break


if __name__ == "__main__":
    main()
