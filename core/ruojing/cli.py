"""python -m ruojing.cli: operate the same workspaces and runs as the web frontend."""
import argparse
import json
import sys
import uuid
from pathlib import Path
from urllib.parse import urlencode

import httpx

from .client import CoreClient, segment
from .library import ENGINE_IDS
from .quality import PROFILES
from .runtime.creation_policy import RUNTIME_CONTRACTS
from .submissions import PlanDecisionIn, ResumeIn, RunInput
from .watch import watch


def parser():
    root = argparse.ArgumentParser(prog="ruojing", description="若境工作空间客户端（连接已启动的 Core）")
    root.add_argument("--url", help="核心服务地址，默认读取 RUOJING_CORE_URL")
    commands = root.add_subparsers(dest="command", required=True)
    commands.add_parser("workspaces", help="列出项目工作空间")
    cmd = commands.add_parser("doctor", help="检查项目任务所需模型和本机环境")
    cmd.add_argument("--project", required=True, dest="project_id")
    cmd.add_argument("--task", choices=("auto", "playtest", "blender", "engine"), default="auto")
    cmd.add_argument("--scope", choices=("expert", "canvas", "team", "agent"), default="expert",
                     help="检查执行专家、画布、专家团或单智能体")
    cmd.add_argument("--role", help="项目专家检查时指定专家角色，如 designer、artist")
    cmd.add_argument("--team", "--team-id", dest="team_id", help="专家团检查时指定自定义专家团 id")
    cmd.add_argument("--json", action="store_true", help="输出结构化检查结果")
    cmd = commands.add_parser("create", help="新建项目工作空间")
    cmd.add_argument("name")
    cmd.add_argument("--engine", choices=sorted(ENGINE_IDS), default="web")
    cmd.add_argument("--dimension", choices=("2d", "3d"), default="2d")
    cmd.add_argument("--description", default="")
    cmd.add_argument("--quality", choices=tuple(PROFILES), help="省略时使用设置中的默认品质")
    cmd.add_argument("--directory", help="工程保存位置（Core 所在机器上的目录）；省略时使用设置中的位置")
    cmd = commands.add_parser("watch", help="持续输出一次运行的进展，直到结束或需要你决定；只读，Ctrl+C 不会取消运行")
    cmd.add_argument("run_id")
    cmd.add_argument("--json", action="store_true", help="每行输出一个事件的 JSON，而不是文字")
    cmd.add_argument("--timeout", type=float, default=0, help="最多等待的秒数，0 为不限")
    for name in ("workspace", "memories", "schedules", "reports", "dreams", "usage"):
        commands.add_parser(name).add_argument("project_id")
    cmd = commands.add_parser("runs", help="列出运行概要；完整快照使用 --full")
    cmd.add_argument("project_id")
    cmd.add_argument("--full", action="store_true", help="输出完整运行列表，包括冻结的提示词与上下文")
    commands.add_parser("dream", help="立即整理项目记忆（可回滚）").add_argument("project_id")
    cmd = commands.add_parser("dream-undo", help="回滚一次记忆整理")
    cmd.add_argument("project_id")
    cmd.add_argument("dream_id")
    cmd = commands.add_parser("distill", help="从已完成的运行提炼专属技能草稿（调用一次模型，不保存）")
    cmd.add_argument("project_id")
    cmd.add_argument("run_id")
    commands.add_parser("failure-patterns", help="读取本项目失败类型与来源证据（不调用模型）").add_argument("project_id")
    cmd = commands.add_parser("failure-candidate", help="从已检查的失败证据创建待评测技能候选（不调用模型）")
    cmd.add_argument("project_id")
    cmd.add_argument("pattern_id")
    cmd.add_argument("--digest", required=True, help="failure-patterns 返回的证据摘要")
    cmd = commands.add_parser("report", help="读取一份常驻任务汇报")
    cmd.add_argument("project_id")
    cmd.add_argument("name")
    cmd = commands.add_parser("run", help="读取运行快照；冻结的 Harness 正文默认只显示编号与摘要")
    cmd.add_argument("run_id")
    output = cmd.add_mutually_exclusive_group()
    output.add_argument("--full", action="store_true", help="输出完整快照，包括冻结的角色提示词与引擎规范")
    output.add_argument("--brief", action="store_true", help="只输出运行概要，不含历史事件与任务提示词")
    commands.add_parser("cancel").add_argument("run_id")
    for name in ("approve", "revise"):
        cmd = commands.add_parser(name, help="确认或要求修改当前计划")
        cmd.add_argument("run_id")
        cmd.add_argument("--feedback", default="")
        cmd.add_argument("--answer", action="append", default=[], metavar="QUESTION=INDEX",
                         help="问题编号与从 0 开始的选项序号，可重复使用")
    cmd = commands.add_parser("resume", help="继续中断的运行；待核对写入必须提供明确决定")
    cmd.add_argument("run_id")
    cmd.add_argument("--resolutions-file", type=Path, help="UTF-8 JSON 数组：session_id、key、decision（reconnect/retry/skip/answer/allow_run）；完整远程回执默认接回；answer 需带 value")
    cmd.add_argument("--max-run-tokens", type=int, help="提高本次运行的 Token 总预算（不是追加额度）")
    cmd.add_argument("--stage-tokens", action="append", default=[], metavar="TASK=TOTAL", help="提高指定阶段的 Token 上限，可重复使用")
    cmd.add_argument("--full", action="store_true", help="输出完整恢复快照；默认只输出运行概要与待处理调用")
    for name in ("schedule-pause", "schedule-resume", "schedule-delete"):
        cmd = commands.add_parser(name)
        cmd.add_argument("project_id")
        cmd.add_argument("schedule_id")
        cmd.add_argument("--version", type=int, required=True, help="schedules 中读取的当前版本；过时操作将被拒绝")
    cmd = commands.add_parser("memory-add", help="在当前项目中记录白盒记忆")
    cmd.add_argument("project_id")
    cmd.add_argument("text")
    cmd.add_argument("--kind", choices=("decision", "correction", "failure", "rejected"), default="decision")
    for name in ("memory-edit", "memory-restore"):
        cmd = commands.add_parser(name)
        cmd.add_argument("project_id")
        cmd.add_argument("memory_id")
        cmd.add_argument("--version", type=int, required=True, help="记忆的当前 revision")
        if name == "memory-restore":
            cmd.add_argument("--revision", type=int, required=True, help="要恢复的历史 revision")
        else:
            cmd.add_argument("--text")
            cmd.add_argument("--state", choices=("active", "resolved", "superseded"))
            cmd.add_argument("--enabled", action=argparse.BooleanOptionalAction, default=None)
    for name in ("submit", "schedule"):
        cmd = commands.add_parser(name)
        cmd.add_argument("project_id")
        cmd.add_argument("prompt")
        cmd.add_argument("--mode", choices=("agent", "auto", "team", "expert"), help="省略时使用设置中的默认制作模式")
        cmd.add_argument("--runtime", choices=tuple(RUNTIME_CONTRACTS), default="native", help="执行本次任务的智能体运行时")
        cmd.add_argument("--max-run-tokens", type=int, help="本次运行的 Token 总预算；省略时使用全局设置")
        cmd.add_argument("--tool-profile", choices=("dsl_repair",), help="DSL 工程师单专家修复时可选的精简工具集")
        cmd.add_argument("--expert", action="append", dest="expert_roles", help="勾选参与的专家角色 ID，可重复使用")
        cmd.add_argument("--production-route", choices=("auto", "engine", "html", "blender"))
        cmd.add_argument("--ai-image", action=argparse.BooleanOptionalAction, default=None, help="允许或关闭 AI 图片生成")
        cmd.add_argument("--ai-3d", action=argparse.BooleanOptionalAction, default=None, help="允许或关闭 AI 3D 生成")
        cmd.add_argument("--role")
        cmd.add_argument("--team-id")
        cmd.add_argument("--harness-id", default="default", help="Core 数据目录 harnesses/ 下的变体 id，默认使用内置配置")
        cmd.add_argument("--conversation-id", help="继续本项目中已有的聊天；省略时使用默认聊天")
        cmd.add_argument("--queue-after-run-id", help="等同一聊天中的指定运行结束后开始，配合 --conversation-id 使用")
        skills = cmd.add_mutually_exclusive_group()
        skills.add_argument("--skill", action="append", dest="skill_ids", help="指定本次技能 ID，可重复使用")
        skills.add_argument("--no-skills", action="store_const", const=[], dest="skill_ids", help="本次不加载技能；不传这两个选项时自动匹配")
        cmd.add_argument("--quality", choices=tuple(PROFILES))
        cmd.add_argument("--goal-mode", action="store_true", help="目标模式：持续修复并跳过计划确认，与 Web 相同")
        cmd.add_argument("--file", action="append", default=[], help="本项目已有的工程文件路径，可重复使用")
        cmd.add_argument("--asset", action="append", default=[], help="本项目已有的资产 ID，可重复使用")
        cmd.add_argument("--review-plan", action="store_true", help="制作前确认计划（单专家或目标模式不适用）")
        cmd.add_argument("--no-knowledge", action="store_true")
        cmd.add_argument("--permission-mode", choices=("ask", "auto", "full"), default="auto",
                         help="执行权限；full 还须显式添加 --confirm-full-access")
        cmd.add_argument("--confirm-full-access", action="store_true",
                         help="确认本次任务允许本机文件读写与 Shell 命令执行，仅在 --permission-mode full 时使用")
        if name == "submit":
            cmd.add_argument("--request-id", default=None, help="重试同一请求时复用此编号")
            cmd.add_argument("--full", action="store_true", help="输出完整运行快照；默认只输出编号、状态与任务概要")
        else:
            cmd.add_argument("--name", required=True)
            cmd.add_argument("--at", required=True, help="含时区的 ISO 时间，例如 2026-10-16T09:00:00+08:00")
            cmd.add_argument("--every", type=int, default=0, help="间隔秒数，0 为仅一次")
            cmd.add_argument("--count", type=int, default=1, help="最多执行次数")
    return root


def without_harness_content(run):
    """冻结的 Harness 正文（全部角色提示词、引擎规范）约占快照一半，调用 CLI 的上层 AI 通常用不上。"""
    harness = run.get("harness")
    if isinstance(harness, dict) and "content" in harness:
        run = {**run, "harness": {key: value for key, value in harness.items() if key != "content"}}
    return run


def run_brief(run):
    """保留受理、用量、跟踪和恢复所需字段；完整快照用 --full 读取。"""
    keys = ("id", "project_id", "status", "phase", "mode", "runtime", "requested_mode", "production_route", "harness_id",
            "harness_sha", "conversation_id", "created_at", "finished_at", "pause_reason", "error", "plan_summary",
            "token_budget", "usage", "cost_summary", "pending_calls", "submission")
    brief = {key: run[key] for key in keys if key in run}
    brief["tasks"] = [{key: task.get(key) for key in ("id", "role", "status", "title")} for task in run.get("tasks") or []]
    settings = run.get("runtime_settings") or {}
    if "max_run_tokens" in settings:
        brief["max_run_tokens"] = settings["max_run_tokens"]
    if "pending_calls" in run:
        brief["pending_calls"] = []
        for pending in run["pending_calls"] or []:
            item = {key: value for key, value in pending.items() if key != "arguments"}
            if "arguments" in pending:
                item["arguments_omitted"] = True
                brief["pending_details_command"] = f"ruojing run {run['id']} --full"
            if len(item.get("message", "")) > 1000:
                item["message"] = item["message"][:1000] + "…"
                brief["pending_details_command"] = f"ruojing run {run['id']} --full"
            brief["pending_calls"].append(item)
    return brief


def execute(args, client):
    command = args.command
    if command == "doctor":
        query = urlencode({key: value for key, value in (("task", args.task), ("scope", args.scope),
                           ("role", getattr(args, "role", None)), ("team_id", getattr(args, "team_id", None))) if value})
        return client.request("GET", f"/api/projects/{segment(args.project_id)}/doctor?{query}")
    if command == "workspaces":
        return client.request("GET", "/api/projects")
    if command == "create":
        body = dict(name=args.name, engine=args.engine, dimension=args.dimension, description=args.description)
        body.update({key: value for key, value in (("quality", args.quality), ("parent_directory", args.directory))
                     if value is not None})
        return client.request("POST", "/api/projects", body)
    if command == "runs":
        runs = client.request("GET", f"/api/projects/{segment(args.project_id)}/runs")
        return runs if args.full else [run_brief(run) for run in runs]
    if command in {"workspace", "memories", "schedules", "reports", "usage"}:
        return client.request("GET", f"/api/projects/{segment(args.project_id)}/{command}")
    if command == "report":
        return client.request("GET", f"/api/projects/{segment(args.project_id)}/reports/{segment(args.name)}")
    if command == "distill":
        return client.request("POST", f"/api/projects/{segment(args.project_id)}/workspace/skills/distill", {"run_id": args.run_id})
    if command == "failure-patterns":
        return client.request("GET", f"/api/projects/{segment(args.project_id)}/workspace/failure-patterns")
    if command == "failure-candidate":
        return client.request("POST", f"/api/projects/{segment(args.project_id)}/workspace/failure-patterns/{segment(args.pattern_id)}/candidate",
                              {"expected_digest": args.digest})
    if command == "dreams":
        return client.request("GET", f"/api/projects/{segment(args.project_id)}/memories/dreams")
    if command == "dream":
        return client.request("POST", f"/api/projects/{segment(args.project_id)}/memories/dream", {})
    if command == "dream-undo":
        return client.request("POST", f"/api/projects/{segment(args.project_id)}/memories/dreams/{segment(args.dream_id)}/undo", {})
    if command == "run":
        run = client.request("GET", f"/api/runs/{segment(args.run_id)}")
        if args.brief:
            return run_brief(run)
        return run if args.full else without_harness_content(run)
    if command == "cancel":
        return client.request("POST", f"/api/runs/{segment(args.run_id)}/cancel", {})
    if command in {"approve", "revise"}:
        answers = {}
        for value in args.answer:
            question, separator, index = value.rpartition("=")
            if not separator or not question or question in answers:
                raise ValueError("--answer 使用 QUESTION=INDEX 格式，每个问题只回答一次")
            try:
                answers[question] = int(index)
            except ValueError:
                raise ValueError("--answer 的 INDEX 必须为从 0 开始的整数") from None
        decision = PlanDecisionIn(action=command, feedback=args.feedback, answers=answers)
        return client.request("POST", f"/api/runs/{segment(args.run_id)}/plan", decision.model_dump())
    if command == "resume":
        resolutions = json.loads(args.resolutions_file.read_text("utf-8-sig")) if args.resolutions_file else []
        stages = {}
        for value in args.stage_tokens:
            key, sep, limit = value.partition("=")
            if not sep or not key or key in stages or not limit.isdecimal():
                raise ValueError("--stage-tokens 须为 TASK=TOTAL，阶段编号不能重复")
            stages[key] = int(limit)
        body = ResumeIn(resolutions=resolutions, max_run_tokens=args.max_run_tokens, stage_tokens=stages)
        run = client.request("POST", f"/api/runs/{segment(args.run_id)}/resume", body.model_dump(exclude={"stage_tokens"} if not stages else set()))
        return run if args.full else run_brief(run)
    if command.startswith("schedule-"):
        path = f"/api/projects/{segment(args.project_id)}/schedules/{segment(args.schedule_id)}"
        if args.version < 1:
            raise ValueError("版本必须为正整数")
        if command == "schedule-delete":
            return client.request("DELETE", f"{path}?version={args.version}")
        return client.request("PATCH", path, dict(enabled=command == "schedule-resume", expected_version=args.version))
    if command == "memory-add":
        return client.request("POST", f"/api/projects/{segment(args.project_id)}/memories", dict(text=args.text, kind=args.kind))
    if command in {"memory-edit", "memory-restore"}:
        body = dict(expected_revision=args.version)
        if command == "memory-restore":
            body["restore_revision"] = args.revision
        else:
            body.update({key: getattr(args, key) for key in ("text", "state", "enabled") if getattr(args, key) is not None})
        return client.request("PATCH", f"/api/projects/{segment(args.project_id)}/memories/{segment(args.memory_id)}", body)
    mode = args.mode
    if mode is None:
        mode = client.request("GET", "/api/settings")["creation"]["mode"]
    task = RunInput(prompt=args.prompt, mode=mode, runtime=args.runtime, role=args.role, team_id=args.team_id,
                    max_run_tokens=args.max_run_tokens, tool_profile=args.tool_profile,
                    expert_roles=args.expert_roles, production_route=args.production_route,
                    generation_options=({"image": args.ai_image is not False, "model3d": args.ai_3d is not False}
                                        if args.ai_image is not None or args.ai_3d is not None else None),
                    harness_id=args.harness_id, conversation_id=args.conversation_id, queue_after_run_id=args.queue_after_run_id,
                    skill_ids=args.skill_ids, quality=args.quality, goal_mode=args.goal_mode,
                    attachments=[dict(kind=kind, ref=ref) for kind, refs in (("file", args.file), ("asset", args.asset)) for ref in refs],
                    review_plan=args.review_plan, knowledge_enabled=not args.no_knowledge,
                    permission_mode=args.permission_mode, full_access_confirmed=args.confirm_full_access).model_dump()
    if command == "submit":
        run = client.submit(args.project_id, task, channel="cli", request_id=args.request_id or uuid.uuid4().hex)
        return run if args.full else run_brief(run)
    return client.request("POST", f"/api/projects/{segment(args.project_id)}/schedules",
                          dict(name=args.name, task=task, start_at=args.at, interval_seconds=args.every, max_runs=args.count))


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        client = CoreClient(args.url)
        if args.command == "watch":
            try:
                return watch(client, args.run_id, as_json=args.json, timeout=args.timeout)
            except KeyboardInterrupt:
                print("已停止跟踪，运行不受影响。", file=sys.stderr)
                return 130
        result = execute(args, client)
    except (ValueError, OSError, httpx.HTTPError) as error:
        print(str(error), file=sys.stderr)
        return 1
    if args.command == "doctor" and not args.json:
        for item in result["checks"]:
            print(f"[{item['status']}] {item['name']}  {item['detail']}")
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(args.command == "doctor" and result["status"] == "fail")


if __name__ == "__main__":
    raise SystemExit(main())
