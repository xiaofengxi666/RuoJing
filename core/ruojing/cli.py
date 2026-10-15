"""python -m ruojing.cli: operate the same workspaces and runs as the web frontend."""
import argparse
import json
import sys
import uuid

import httpx

from .client import CoreClient, segment


def parser():
    root = argparse.ArgumentParser(prog="ruojing", description="若境工作空间客户端（连接已启动的 Core）")
    root.add_argument("--url", help="核心服务地址，默认读取 RUOJING_CORE_URL")
    commands = root.add_subparsers(dest="command", required=True)
    commands.add_parser("workspaces", help="列出项目工作空间")
    for name in ("workspace", "runs", "memories", "schedules", "reports", "dreams", "usage"):
        commands.add_parser(name).add_argument("project_id")
    commands.add_parser("dream", help="立即整理项目记忆（可回滚）").add_argument("project_id")
    cmd = commands.add_parser("dream-undo", help="回滚一次记忆整理")
    cmd.add_argument("project_id")
    cmd.add_argument("dream_id")
    cmd = commands.add_parser("distill", help="从已完成的运行提炼专属技能草稿（调用一次模型，不保存）")
    cmd.add_argument("project_id")
    cmd.add_argument("run_id")
    cmd = commands.add_parser("report", help="读取一份常驻任务汇报")
    cmd.add_argument("project_id")
    cmd.add_argument("name")
    for name in ("run", "cancel", "approve"):
        commands.add_parser(name).add_argument("run_id")
    for name in ("submit", "schedule"):
        cmd = commands.add_parser(name)
        cmd.add_argument("project_id")
        cmd.add_argument("prompt")
        cmd.add_argument("--mode", choices=("auto", "team", "expert"), default="auto")
        cmd.add_argument("--role")
        cmd.add_argument("--review-plan", action="store_true")
        cmd.add_argument("--no-knowledge", action="store_true")
        if name == "submit":
            cmd.add_argument("--request-id", default=None, help="重试同一请求时复用此编号")
        else:
            cmd.add_argument("--name", required=True)
            cmd.add_argument("--at", required=True, help="含时区的 ISO 时间，例如 2026-10-16T09:00:00+08:00")
            cmd.add_argument("--every", type=int, default=0, help="间隔秒数，0 为仅一次")
            cmd.add_argument("--count", type=int, default=1, help="最多执行次数")
    return root


def execute(args, client):
    command = args.command
    if command == "workspaces":
        return client.request("GET", "/api/projects")
    if command in {"workspace", "runs", "memories", "schedules", "reports", "usage"}:
        return client.request("GET", f"/api/projects/{segment(args.project_id)}/{command}")
    if command == "report":
        return client.request("GET", f"/api/projects/{segment(args.project_id)}/reports/{segment(args.name)}")
    if command == "distill":
        return client.request("POST", f"/api/projects/{segment(args.project_id)}/workspace/skills/distill", {"run_id": args.run_id})
    if command == "dreams":
        return client.request("GET", f"/api/projects/{segment(args.project_id)}/memories/dreams")
    if command == "dream":
        return client.request("POST", f"/api/projects/{segment(args.project_id)}/memories/dream", {})
    if command == "dream-undo":
        return client.request("POST", f"/api/projects/{segment(args.project_id)}/memories/dreams/{segment(args.dream_id)}/undo", {})
    if command == "run":
        return client.request("GET", f"/api/runs/{segment(args.run_id)}")
    if command in {"cancel", "approve"}:
        return client.request("POST", f"/api/runs/{segment(args.run_id)}/" + ("plan" if command == "approve" else "cancel"),
                              {"action": "approve"} if command == "approve" else {})
    task = dict(prompt=args.prompt, mode=args.mode, role=args.role, review_plan=args.review_plan,
                knowledge_enabled=not args.no_knowledge)
    if command == "submit":
        return client.submit(args.project_id, task, channel="cli", request_id=args.request_id or uuid.uuid4().hex)
    return client.request("POST", f"/api/projects/{segment(args.project_id)}/schedules",
                          dict(name=args.name, task=task, start_at=args.at, interval_seconds=args.every, max_runs=args.count))


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        result = execute(args, CoreClient(args.url))
    except (ValueError, httpx.HTTPError) as error:
        print(str(error), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
