"""Run a locked GameMind opening-art comparison. No network calls without --live."""
import argparse
import asyncio
import base64
import contextlib
import copy
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DATA = ROOT / ".validation/rj18"
BROWSER = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
PROTOCOL = HERE / "protocol.json"
# Read-only compatibility with the original frozen comparison. Generation
# always requires the exact current generator fingerprint.
ORIGINAL_GENERATOR = "5a2d746726815e9616061fe111fc0ac2ef6ba579aef308a5ac26f8301e642542"


def read(path):
    return json.loads(path.read_bytes())


def write(path, obj, *, replace=False):
    path.parent.mkdir(exist_ok=True, parents=True)
    payload = (json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        pending = Path(tmp.name)
        try:
            tmp.write(payload)
            tmp.flush()
            os.fsync(tmp.fileno())
        except BaseException:
            tmp.close()
            pending.unlink(missing_ok=True)
            raise
    try:
        if replace:
            os.replace(pending, path)
        else:
            os.link(pending, path)
    finally:
        pending.unlink(missing_ok=True)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(obj):
    return sha(json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode())


SPEC = read(PROTOCOL)
BOOK_PATH = (HERE / SPEC["source_cases"]).resolve()
BOOK = read(BOOK_PATH)
ARMS = tuple(SPEC["arm_names"])
CASES = BOOK["cases"]
NAMES = [key + str(i) for i in range(1, SPEC["rounds"] + 1) for key in CASES]
ORDER = [(name, arm) for i, name in enumerate(NAMES)
         for arm in (ARMS if (i % len(CASES) + i // len(CASES)) % 2 == 0 else ARMS[::-1])]


def task(name):
    return CASES[name[:-1]]["task"] + BOOK["common"]


def job(name, arm, checksum, browser):
    return dict(case=name, prompt=task(name), browser=str(browser), dimension="2d", image_provider="none",
                source=checksum, direct=True, resume_incomplete_stream=True, free_creation=False, game_mind=True,
                game_mind_art_guidance=arm == "guided", maker_vision=True, **SPEC["limits"])


def conditions(source, browser):
    from ruojing.tools.playtest import PLAYTEST_PAGE_LIMIT
    from ruojing.web_quality_benchmark import source_hash

    assert BOOK["limits"] == SPEC["limits"] and PLAYTEST_PAGE_LIMIT == SPEC["limits"]["pages"]
    assert BOOK["rounds"] == SPEC["rounds"] and browser.is_file()
    return dict(protocol=sha(PROTOCOL.read_bytes()), assessments=sha((HERE / SPEC["source_review"]).read_bytes()),
                book=sha(BOOK_PATH.read_bytes()), source=source_hash(source),
                generator=sha(Path(__file__).read_bytes()), browser=sha(browser.read_bytes()), order=[list(i) for i in ORDER])


def provider():
    from dotenv import dotenv_values

    settings = dotenv_values(ROOT / ".env.rj-test.local", encoding="utf-8-sig", interpolate=False)
    url = urlsplit(settings["RJ_TEST_URL"])
    assert url.scheme == "https" and url.hostname and not url.username and not url.query and not url.fragment
    assert settings["RJ_TEST_MODEL"] == SPEC["model"] and settings["RJ_TEST_KEY"]
    return {k: settings[k] for k in ("RJ_TEST_MODEL", "RJ_TEST_URL", "RJ_TEST_KEY")}


def request_audit(initial, folder, name, arm, result):
    """The only accepted text differences are exact copies of named, frozen instructions."""
    from ruojing.runtime.web_creation import mind_art_guidance, MIND_ART_REVIEW
    from ruojing.skill_context import skill_section

    run = read(folder / result["run_file"])
    policy = run["game_production"]
    assert policy["game_mind"] and policy["free_creation"] and run["remix_route"]["kind"] == "original"
    assert policy["game_mind_art_guidance"] == (arm == "guided")
    assert run["runtime_settings"]["web_game_mind_art_guidance"] == (arm == "guided")
    assert result["model"] == SPEC["model"] and result["max_requests"] == SPEC["limits"]["max_requests"]
    messages, tools = initial["messages"], initial["tools"]
    assert messages[0]["role"] == "system" and task(name) in messages[1]["content"]
    assert [m["role"] for m in messages] == ["system", "user", "assistant", "tool", "tool", "tool", "tool", "user"]
    assert "# GameMind 制作" in messages[0]["content"] and MIND_ART_REVIEW not in messages[0]["content"]
    assert not run.get("project_baselines") and not policy.get("art_direction")
    assert not run["context"].get("memories") and not run["context"].get("knowledge")
    blocks = {"brief": mind_art_guidance(task(name))}
    for item in run["context"]["skills"]:
        if item["id"] in ("game-art", "game-modeling"):
            blocks[item["id"]] = skill_section(item) + "\n\n"
    assert len(blocks) == 3
    normalized = copy.deepcopy(messages)
    for block in blocks.values():
        assert normalized[0]["content"].count(block) == int(arm == "guided")
        normalized[0]["content"] = normalized[0]["content"].replace(block, "")
    assert not any(s in normalized[0]["content"] for s in (
        "精细的像素绘景", "游戏美术与视觉引导", "游戏道具与场景建模", "drawScene(ctx)", "小屏重排",
        "判定点旁", "利用场景留白", "主体落在环境里", "把当前与预告画成"))
    common_job = read(folder / "job.json")
    del common_job["game_mind_art_guidance"]
    return dict(first=digest(messages), normalized=digest(normalized), tools=digest(tools),
                tool_names=[t["function"]["name"] for t in tools], shared_job=digest(common_job),
                scaffold=result["initial_revision"], limits=result["task_limits"], gates=policy["gates"],
                acceptance=digest(run["acceptance"]), prompts=digest(messages[1:]),
                guidance=arm == "guided", blocks={k: sha(v.encode()) for k, v in blocks.items()},
                removed_characters=sum(map(len, blocks.values())) if arm == "guided" else 0)


def paired(a, b):
    assert a["guidance"] is not b["guidance"] and a["first"] != b["first"]
    ignore = {"first", "guidance", "removed_characters"}
    assert {k: v for k, v in a.items() if k not in ignore} == {k: v for k, v in b.items() if k not in ignore}, [
        k for k in a if k not in ignore and a[k] != b[k]]


def image_records(messages):
    from PIL import Image

    result = []
    for msg in messages:
        if not isinstance(msg.get("content"), list):
            continue
        label = ""
        for part in msg["content"]:
            if part["type"] == "text":
                label = part["text"]
            if part["type"] != "image_url":
                continue
            url = part["image_url"]["url"]
            if not url.startswith("data:image/"):
                continue
            data = base64.b64decode(url.split(",", 1)[1], validate=True)
            with Image.open(io.BytesIO(data)) as img:
                result.append(dict(width=img.width, height=img.height, sha256=sha(data),
                                   original=label.startswith("GameMind ") and label.endswith("实机原图。")))
            label = ""
    return result


async def worker(folder, name, arm, live):
    from ruojing.llm import ChatResult, OpenAICompatible
    from ruojing.runtime.web_creation import ART_DIRECTION, MIND_ART_REVIEW
    from scripts.benchmark_web_quality import generate

    initial = {}
    history = []
    original = OpenAICompatible.chat

    async def observe(self, messages, tools=None, **kwargs):
        if not initial:
            initial.update(messages=copy.deepcopy(messages), tools=copy.deepcopy(tools))
            write(folder / "opening.json", initial)
        system = messages[0].get("content", "") if messages[0].get("role") == "system" else ""
        maker = isinstance(system, str) and "# GameMind 制作" in system
        images = image_records(messages)
        row = dict(maker=maker, images=images, tools=len(tools or []))
        if maker:
            row["art"] = [s in system for s in (ART_DIRECTION, "（game-art v", "（game-modeling v")]
            row["review"] = any(MIND_ART_REVIEW in str(m.get("content", "")) for m in messages
                                if m.get("role") == "user" and isinstance(m.get("content"), str))
        history.append(row)
        write(folder / "calls.json", history, replace=True)
        try:
            if not live:
                return ChatResult(content="预检完成。")
            reply = await original(self, messages, tools, **kwargs)
            row.update(calls=[x.name for x in reply.tool_calls if x.name.isidentifier()],
                       tokens={k: v for k in ("prompt_tokens", "completion_tokens")
                               if type(v := (reply.usage or {}).get(k)) is int and v >= 0})
            return reply
        except Exception as error:
            row["error"] = type(error).__name__
            if type(status := getattr(error, "status", None)) is int:
                row["status"] = status
            if getattr(error, "code", None) == "quota_exceeded":
                row["quota"] = True
            raise
        finally:
            write(folder / "calls.json", history, replace=True)

    OpenAICompatible.chat = observe
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            await generate(folder)
    finally:
        OpenAICompatible.chat = original
    result = read(folder / "generation.json")
    if initial:
        write(folder / "audit.json", request_audit(initial, folder, name, arm, result))


def interrupted(folder, reason):
    """Do not infer a provider outcome or replay a possibly billed request."""
    if (folder / "audit.json").exists() or (folder / "interruption.json").exists():
        return
    calls = read(folder / "calls.json") if (folder / "calls.json").exists() else []
    usage = {k: sum(row.get("tokens", {}).get(k, 0) for row in calls)
             for k in ("prompt_tokens", "completion_tokens")}
    write(folder / "interruption.json", dict(status="interrupted", reason=reason,
          requests=len(calls), usage=usage, usage_complete=False))


def recover_audit(folder, name, arm, expected):
    """Only finish a missing audit of a final receipt. Never rerun a worker."""
    if read(folder / "job.json") != expected:
        raise ValueError("Job differs from the frozen schedule")
    if (folder / "audit.json").exists():
        return True
    if not all((folder / f).is_file() for f in ("opening.json", "generation.json", "calls.json")):
        return False
    info = read(folder / "generation.json")
    if not info.get("run_file") or info.get("status") not in ("completed", "failed", "incomplete"):
        return False
    if not (folder / info["run_file"]).resolve().is_relative_to(folder.resolve()):
        raise ValueError("Invalid run receipt")
    audit = request_audit(read(folder / "opening.json"), folder, name, arm, info)
    write(folder / "audit.json", audit)
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=DATA)
    parser.add_argument("--browser", type=Path, default=BROWSER)
    parser.add_argument("--freeze", action="store_true")
    parser.add_argument("--probe", action="store_true", help="Local, no credentials and no model request")
    parser.add_argument("--resume", action="store_true",
                        help="Resume the schedule, skipping unfinished jobs explicitly without rebilling them")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--worker", nargs=2, metavar=("NAME", "ARM"))
    parser.add_argument("--amount", type=int, default=len(ORDER))
    args = parser.parse_args()
    if not __debug__:
        raise ValueError("Assertions are required")
    root = args.root.resolve()
    src = root / "source"
    browser = args.browser.resolve()
    if args.freeze:
        assert not args.worker and not args.live and not args.probe
        sys.path.insert(0, str(ROOT / "core"))
        from ruojing.benchmark_snapshot import capture

        src.mkdir(parents=True)
        capture(ROOT, src)
        fixed = conditions(src, browser)
        write(root / "conditions.json", fixed)
        print("frozen", fixed["source"], flush=True)
        return
    assert args.live != args.probe and (src / "manifest.json").is_file()
    sys.path.insert(0, str(src / "core"))
    from ruojing.process_env import child_environment

    fixed = read(root / "conditions.json")
    assert fixed == conditions(src, browser)
    base = root / "probe" if args.probe else root
    if args.worker:
        name, arm = args.worker
        assert (name, arm) in ORDER
        folder = base / arm / name
        assert read(folder / "job.json") == job(name, arm, fixed["source"], browser)
        assert not any((folder / f).exists() for f in
                       ("calls.json", "opening.json", "generation.json", "interruption.json", "audit.json"))
        asyncio.run(worker(folder, name, arm, args.live))
        return
    cfg = provider() if args.live else dict(RJ_TEST_MODEL=SPEC["model"], RJ_TEST_URL="https://example.invalid",
                                           RJ_TEST_KEY="local-probe-only")
    bad = done = 0
    for name, arm in ORDER:
        folder = base / arm / name
        if folder.exists():
            if not (folder / "job.json").is_file():
                raise ValueError(f"Missing job record {name} {arm}")
            expected = job(name, arm, fixed["source"], browser)
            if not recover_audit(folder, name, arm, expected):
                if not args.resume:
                    raise ValueError(f"Check interrupted attempt {name} {arm} separately")
                print("preserved unfinished attempt", name, arm, flush=True)
            elif (other := base / ARMS[1 - ARMS.index(arm)] / name / "audit.json").is_file():
                paired(read(folder / "audit.json"), read(other))
            continue
        if done >= args.amount:
            break
        folder.mkdir(parents=True, exist_ok=False)
        write(folder / "job.json", job(name, arm, fixed["source"], browser))
        command = [sys.executable, "-I", "-B", "-X", "utf8", "-u", str(Path(__file__).resolve()),
                   "--root", str(root), "--browser", str(browser), "--live" if args.live else "--probe",
                   "--worker", name, arm]
        print("start", name, arm, flush=True)
        try:
            proc = subprocess.run(command, cwd=src / "core", env=child_environment(cfg), stdin=subprocess.DEVNULL,
                                  capture_output=True, timeout=SPEC["limits"]["timeout"] + 160)
        except BaseException as error:
            interrupted(folder, type(error).__name__)
            raise
        if proc.returncode or not (folder / "audit.json").is_file():
            interrupted(folder, "worker_exit" if proc.returncode else "missing_audit")
            error_lines = proc.stderr.decode("utf8", "replace").splitlines()
            print("worker failed", proc.returncode, [s.split(":")[0] for s in error_lines
                                                       if "Error:" in s and s.split(":")[0].isidentifier()],
                  [s.split(", line ")[1].split(",")[0] for s in error_lines
                   if 'generate.py", line ' in s and s.split(", line ")[1].split(",")[0].isdigit()], flush=True)
            raise SystemExit(2)
        result = read(folder / "generation.json")
        calls = read(folder / "calls.json")
        audit = read(folder / "audit.json")
        assert calls[0]["maker"] and calls[0]["art"] == [arm == "guided"] * 3
        other = base / ARMS[1 - ARMS.index(arm)] / name / "audit.json"
        if other.is_file():
            paired(audit, read(other))
        print("verified" if other.is_file() else "first", name, arm, result["status"], result["requests"],
              result["seconds"], result["usage"], flush=True)
        if any(r.get("quota") for r in calls):
            print("provider quota, stopping", flush=True)
            break
        if result["status"] in ("failed", "interrupted") and not sum(result["usage"].values()):
            print("provider unavailable, stopping", flush=True)
            break
        bad = bad + 1 if result["status"] in ("failed", "interrupted") else 0
        if bad >= 2:
            break
        done += 1


if __name__ == "__main__":
    main()
