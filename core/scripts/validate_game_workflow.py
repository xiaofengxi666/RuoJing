"""Opt-in live team acceptance with an actual core process restart and a QA fault.

Credentials come only from RJ_TEST_URL / RJ_TEST_MODEL / RJ_TEST_KEY environment variables.
Run from core with a NEW --output directory. No user project or saved LLM key is changed.
"""
import argparse
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from collections import Counter
from contextlib import asynccontextmanager

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
import uvicorn

from ruojing.app import app
from ruojing.llm import OpenAICompatible, LLMError
from ruojing.runtime.team import Team
from ruojing.runtime.rollout import SessionJournal
from ruojing.services import Services
from ruojing.storage import _atomic_write


PROMPT = """制作一个完整可玩的中文 HTML5 记忆翻牌小游戏《星际配对》。范围小而完整：
12 张牌、6 对图案，点击/触屏/键盘 Enter 或空格翻牌；每次只能翻两张，匹配后保留，不匹配短暂展示后盖回。
45 秒内找齐 6 对获胜，时间耗尽失败。必须有开始说明、实时计时/步数/配对数、暂停/继续、胜负结算、重复重开。
失焦自动暂停，返回后由用户继续，不得后台扣时或一次跳过多秒。最高成绩可用 localStorage，但存储失败不能中断游戏。
提供音效开关，音频不可用也能继续。视觉用统一深蓝星空、青紫渐变、圆角卡片和克制动效，所有资源本地化或程序化，不使用付费资产或远程依赖。
手机 390px 与桌面都能完整看到操作区。牌使用可聚焦的原生 button，未知牌显示问号；翻开后在 DOM 显示符号和名称，配对状态可读。
请给开始/重开/暂停等按钮明确的中文可访问名称。推荐将主要界面、样式和游戏逻辑分别写入 index.html、style.css、src/main.js，分次写文件，先读已有文件。
制作人只安排三个主要阶段：designer 编写 GDD.md → web_engineer 实现 → qa 验收；无需美术或建模专家。
这是小规模验收项目，GDD 控制在约 1500 个中文字，使用简洁清单，避免重复规格。代码按文件分次输出。
QA 必须实际 engine_validate、engine_run、read_runtime_errors；遇到错误提交 passed=false 和准确的修复责任人。
页面加载不能冒充已做过交互测试，交互若未实测请在报告中说明。最终交付列出怎么玩和主要文件。"""


def save(path, data):
    _atomic_write(path, json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"))


def config():
    return {"base_url": os.environ["RJ_TEST_URL"], "model": os.environ["RJ_TEST_MODEL"],
            "api_key": os.environ["RJ_TEST_KEY"], "max_tokens": 12000, "temperature": .2}


def audit_journals(root, project_id, run_id):
    """Verify persisted checksums and detect repeated calls in this restart scenario."""
    sessions = []
    for path in sorted((root / "projects" / project_id / "runtime" / "rollouts" / run_id).glob("*.jsonl")):
        journal = SessionJournal.existing(path)
        starts = Counter(e["data"]["key"] for e in journal.events if e["type"] == "tool.started")
        completions = Counter(e["data"]["key"] for e in journal.events if e["type"] == "tool.completed")
        assert all(count == 1 for count in starts.values()), "A durable tool call was started more than once"
        assert starts == completions, "Unfinished or duplicate tool result in completed run"
        assert journal.latest("finished"), "Unfinished session in completed run"
        sessions.append({"session": journal.identity["session_id"], "role": journal.identity["role"],
                         "records": len(journal.events), "tool_calls": sum(starts.values()),
                         "duplicate_starts": 0, "unmatched_calls": 0})
    assert sessions, "No durable sessions found"
    return {"checksum_validation": "passed", "sessions": sessions,
            "tool_calls": sum(s["tool_calls"] for s in sessions), "duplicate_starts": 0}


def serve(root, port, browser):
    request_log = root / "model-requests.jsonl"
    client = OpenAICompatible(config, retries=1, timeout=150)

    class Model:
        async def chat(self, messages, tools=None, **kwargs):
            # This boundary is after Agent has saved the next inference checkpoint.
            # Single-task scheduling guarantees no sibling tool is in flight.
            is_engineer = "# 你的角色：HTML5" in messages[0].get("content", "")
            writes = {c["id"] for m in messages for c in m.get("tool_calls", [])
                      if c["function"]["name"] in {"write_file", "edit_file"}}
            has_write = any(m["role"] == "tool" and m.get("tool_call_id") in writes
                            and not (m.get("content") or "").startswith(("错误", "内部错误")) for m in messages)
            if is_engineer and has_write and not (root / "restart-ready.json").exists():
                save(root / "restart-ready.json", {"boundary": "engineer inference after durable mutation"})
                await asyncio.Event().wait()
            previous = request_log.read_text("utf-8").count("\n") if request_log.exists() else 0
            if previous >= 65:
                raise LLMError("隔离验收达到 65 次模型请求上限")
            with request_log.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps({"request": previous + 1, "messages": len(messages),
                                         "tools": len(tools or []), "pid": os.getpid()}) + "\n")
            return await client.chat(messages, tools, **kwargs)

    @asynccontextmanager
    async def lifespan(application):
        svc = Services.create(root, model=Model())
        svc.settings.update({"agent": {"max_steps": 24, "max_fix_rounds": 2, "max_replans": 1},
                             "concurrency": {"tasks": 1, "llm": 1},
                             "engines": {"browser_path": browser}})
        svc.base_url = f"http://127.0.0.1:{port}"
        team = Team(svc)
        work = team._work

        async def work_with_fault(run, task):
            marker = root / "qa-fault.json"
            if task["role"] == "qa" and not marker.exists():
                game = svc.storage.game_dir(run["project_id"])
                index = game / "index.html"
                content = index.read_text("utf-8")
                tag = '<script src="./src/acceptance-fault.js"></script>'
                if "</head>" not in content:
                    raise RuntimeError("Acceptance fixture needs a head element")
                _atomic_write(game / "src/acceptance-fault.js",
                              b'throw new Error("ACCEPTANCE_FAULT: remove this injected diagnostic script and its script tag");\n')
                _atomic_write(index, content.replace("</head>", tag + "\n</head>", 1).encode("utf-8"))
                save(marker, {"task_id": task["id"], "type": "deliberate runtime error", "file": "src/acceptance-fault.js"})
            await work(run, task)

        team._work = work_with_fault
        application.state.services = svc
        application.state.team = team
        await team.restore()
        yield
        await team.shutdown()

    app.router.lifespan_context = lifespan
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)


def launch(root, port, browser, log):
    return subprocess.Popen([sys.executable, "-B", __file__, "--serve", "--output", str(root),
                             "--port", str(port), "--browser", browser],
                            stdout=log, stderr=log,
                            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)


def ready(client, process):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("Acceptance core exited during startup; inspect core.log")
        try:
            if client.get("/api/health").is_success:
                return
        except httpx.HTTPError:
            pass
        time.sleep(.2)
    raise TimeoutError("Acceptance core startup timed out")


def validate(root, port, browser):
    if root.exists():
        raise ValueError("Use a new output directory")
    root.mkdir(parents=True)
    if not Path(browser).is_file():
        raise ValueError("Pass an installed Chromium browser with --browser")
    with (root / "core.log").open("w", encoding="utf-8") as log, httpx.Client(
            base_url=f"http://127.0.0.1:{port}", timeout=20, trust_env=False) as http:
        process = launch(root, port, browser, log)
        restarted = False
        try:
            ready(http, process)
            response = http.post("/api/projects", json={"name": "星际配对 · 真实团队验收", "engine": "web", "dimension": "2d", "quality": "medium"})
            response.raise_for_status()
            project = response.json()
            response = http.post(f"/api/projects/{project['id']}/runs", json={"prompt": PROMPT, "mode": "team", "quality": "medium", "skill_ids": []})
            response.raise_for_status()
            run = response.json()
            save(root / "manifest.json", {"project_id": project["id"], "run_id": run["id"], "port": port, "model": os.environ["RJ_TEST_MODEL"]})
            deadline, last = time.monotonic() + 1800, None
            while time.monotonic() < deadline:
                if not restarted and (root / "restart-ready.json").exists():
                    save(root / "before-restart.json", http.get(f"/api/runs/{run['id']}").json())
                    first_pid = process.pid
                    process.kill()  # Deliberately skip graceful shutdown at a known durable boundary.
                    process.wait(timeout=15)
                    process = launch(root, port, browser, log)
                    ready(http, process)
                    restarted = True
                    print(json.dumps({"event": "core_restarted", "before_pid": first_pid, "after_pid": process.pid}), flush=True)
                response = http.get(f"/api/runs/{run['id']}")
                response.raise_for_status()
                run = response.json()
                progress = {"status": run["status"], "tasks": [{"id": t["id"], "role": t["role"], "status": t["status"]} for t in run["tasks"]]}
                if progress != last:
                    print(json.dumps(progress, ensure_ascii=True), flush=True)
                    last = progress
                if run["status"] in {"completed", "incomplete", "failed", "cancelled", "interrupted"}:
                    break
                time.sleep(2)
            else:
                http.post(f"/api/runs/{run['id']}/cancel")
                raise TimeoutError("Acceptance run exceeded 30 minutes")
            save(root / "final-run.json", run)
            assert restarted and run.get("resume_count") == 1, "Core restart was not exercised"
            assert run["status"] == "completed", f"{run['status']}: {run.get('error')}"
            qa = [t for t in run["tasks"] if t["role"] == "qa"]
            assert any(t.get("qa", {}).get("passed") is False for t in qa), "QA did not reject the injected fault"
            assert any(t["id"].startswith("fix1_") for t in run["tasks"]), "Repair loop did not run"
            assert qa[-1].get("qa", {}).get("passed") is True, "Final QA did not pass"
            before = json.loads((root / "before-restart.json").read_text("utf-8"))
            done_before = {t["id"]: t for t in before["tasks"] if t["status"] == "completed"}
            assert all(t["finished_at"] == done_before[t["id"]]["finished_at"] for t in run["tasks"] if t["id"] in done_before)
            requests = [json.loads(line) for line in (root / "model-requests.jsonl").read_text("utf-8").splitlines()]
            report = {"model": os.environ["RJ_TEST_MODEL"], "project_id": project["id"], "run_id": run["id"],
                      "status": run["status"], "resume_count": run["resume_count"], "usage": run["usage"],
                      "model_requests": len(requests), "worker_process_ids": sorted({r["pid"] for r in requests}),
                      "journal_audit": audit_journals(root, project["id"], run["id"]),
                      "recovery": run["recovery"], "completed_tasks_retained": list(done_before),
                      "qa": [{"id": t["id"], "passed": t["qa"]["passed"], "summary": t["qa"]["summary"]} for t in qa],
                      "game_dir": str(root / "projects" / project["id"] / "game")}
            save(root / "workflow-result.json", report)
            print(json.dumps(report, ensure_ascii=True), flush=True)
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=15)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--port", type=int, default=18876)
    parser.add_argument("--browser", required=True)
    parser.add_argument("--serve", action="store_true")
    args = parser.parse_args()
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        os.environ.pop(key, None)
    (serve if args.serve else validate)(args.output.resolve(), args.port, args.browser)
