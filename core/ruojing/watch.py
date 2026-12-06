"""ruojing watch: follow one run until it ends or stops for the user. Read-only."""
import json
import sys
import time
from datetime import datetime

import httpx

from .client import segment
from .conversations import STATUS_LABELS
from .run_status import AWAITING_USER, TERMINAL

TASK_LABELS = {**STATUS_LABELS, "pending": "等待", "skipped": "跳过"}
STOPPED = TERMINAL | AWAITING_USER
# 退出码：0 已完成；1 请求或连接失败、2 参数错误，与其他子命令一致。
ENDED, NEEDS_USER, TIMED_OUT = 3, 4, 5
IDLE_SECONDS = 30  # 这么久没有事件就回读快照，核对是否漏掉了状态变化
RETRIES = 5
MESSAGES = {"agent.recovery", "agent.budget", "run.budget", "harness.hook", "log"}


def _write(text, fallback=None):
    """控制台编码（如 GBK）写不出的字符不能让跟踪中断。"""
    encoding = sys.stdout.encoding or "utf-8"
    try:
        text.encode(encoding)
    except UnicodeEncodeError:
        text = fallback or text.encode(encoding, "replace").decode(encoding)
    print(text, flush=True)


def describe(event, titles):
    """一个事件对应的文字；终端读者不需要的事件返回 None（--json 可见全部）。"""
    kind, data = event["type"], event.get("data") or {}
    if kind == "run.status":
        return "运行状态：" + STATUS_LABELS.get(data.get("status"), str(data.get("status"))) + (
            f" — {data['error']}" if data.get("error") else "")
    if kind == "plan.proposed":
        tasks = data.get("tasks") or []
        lines = [f"制作人提交了第 {data.get('round')} 版计划（{len(tasks)} 个任务），等待确认：{data.get('summary', '')}"]
        lines += [f"  - [{task.get('role', '')}] {task.get('title', task.get('id', ''))}" for task in tasks]
        for question in data.get("questions") or []:
            lines.append(f"  问题 {question['id']}：{question['question']}")
            lines += [f"    {index}. {option}" + ("（推荐）" if index == question.get("recommended") else "")
                      for index, option in enumerate(question["options"])]
        return "\n".join(lines)
    if kind == "plan.decided":
        return "计划已批准，开始制作。" if data.get("action") == "approve" else f"已要求修改计划：{data.get('feedback', '')}"
    if kind == "plan.created":
        return f"规划完成：共 {len(data.get('tasks') or [])} 个任务" + (f"。{data['summary']}" if data.get("summary") else "")
    if kind == "task.status":
        title = titles.get(event.get("task_id"), event.get("task_id"))
        return f"任务「{title}」{TASK_LABELS.get(data.get('status'), str(data.get('status')))}" + (
            f" — {data['error']}" if data.get("error") else "")
    if kind == "agent.message":
        return str(data.get("text") or "").strip() or None
    if kind == "tool.started":
        return f"调用 {data.get('tool')}"
    if kind == "tool.completed" and not data.get("ok"):
        return f"{data.get('tool')} 失败：{str(data.get('output') or '').strip()[:300]}"
    if kind == "agent.retry":
        return f"模型请求重试（{data.get('attempt')}/{data.get('max_retries')}）"
    if kind == "team.note":
        mentions = data.get("mentions") if isinstance(data.get("mentions"), dict) else None
        targets = [*(f"@{tid}" for tid in (mentions or {}).get("task_ids", ())),
                   *(f"@{role}" for role in (mentions or {}).get("roles", ()))]
        suffix = f"（→ {'、'.join(targets)}）" if targets else ""
        return f"团队笔记{suffix}：{data.get('text', '')}"
    if kind == "agent.note_delivered":
        return f"已收到 {data.get('count', 0)} 条并行同伴的定向团队笔记"
    if kind in MESSAGES and data.get("action") != "usage":
        return str(data.get("message") or "").strip() or None
    return None


def watch(client, rid, *, as_json=False, timeout=0):
    if timeout < 0:
        raise ValueError("--timeout 不能为负数")
    path = "/api/runs/" + segment(rid)
    deadline = time.monotonic() + timeout if timeout else None
    seen, titles = -1, {}

    def show(event):
        nonlocal seen
        seen = event["seq"]
        for task in (event.get("data") or {}).get("tasks") or []:
            titles[task["id"]] = task.get("title", task["id"])
        if event["type"] == "agent.delta":  # 历史里没有增量帧；完整文本由 agent.message 给出
            return
        if as_json:
            return _write(json.dumps(event, ensure_ascii=False), json.dumps(event))
        text = describe(event, titles)
        if text:
            stamp = datetime.fromisoformat(event["ts"]).astimezone().strftime("%H:%M:%S")
            _write(" ".join(filter(None, [stamp, event.get("agent"), text])))

    def sync():
        """读取权威快照，补齐还没输出的事件。"""
        run = client.request("GET", path)
        for task in run.get("tasks") or []:
            titles[task["id"]] = task.get("title", task["id"])
        for event in run.get("events") or []:
            if event["seq"] > seen:
                show(event)
        return run

    run = sync()
    failures = 0
    while run["status"] not in STOPPED:
        try:
            with client.events(run["project_id"]) as stream:
                run = sync()  # 订阅之后再读一次，两次读取之间发布的事件不会漏
                failures = 0
                while run["status"] not in STOPPED:
                    wait = IDLE_SECONDS if deadline is None else min(IDLE_SECONDS, deadline - time.monotonic())
                    if wait <= 0:
                        print(f"等待超过 {timeout:g} 秒，运行仍在继续。", file=sys.stderr)
                        return TIMED_OUT
                    event = stream.recv(wait)
                    if event is None or event.get("type") == "connection.resync":
                        run = sync()
                    elif event.get("run_id") == rid and event["seq"] > seen:
                        show(event)
                        # 停下时相关事件（如 plan.proposed）紧随状态事件发布，以快照为准再收尾。
                        if event["type"] == "run.status" and event["data"].get("status") in STOPPED:
                            run = sync()
        except (OSError, httpx.TransportError) as error:
            failures += 1
            if failures > RETRIES:
                raise OSError(f"与核心服务的连接已中断，运行可能仍在继续：{error}") from error
            time.sleep(min(2 ** failures, 10))
    if run["status"] == "awaiting_approval":
        print(f"运行在等待确认计划：ruojing approve {rid}，或 ruojing revise {rid} --feedback \"修改意见\"", file=sys.stderr)
    elif run["status"] == "interrupted":
        print(f"运行已暂停{'：' + run['error'] if run.get('error') else ''}。"
              f"先用 ruojing run {rid} 查看 pending_calls，再用 ruojing resume {rid} 继续", file=sys.stderr)
    if run["status"] in AWAITING_USER:
        return NEEDS_USER
    return 0 if run["status"] == "completed" else ENDED
