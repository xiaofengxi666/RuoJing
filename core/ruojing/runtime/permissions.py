"""Deterministic tool permissions. Approval authorizes one operation, or one kind of operation
for the rest of the run when the user says so; it is not a sandbox."""
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import PurePosixPath

from ..credentials import REDACTED
from ..paths import host_path, protected_host_file
from ..storage import safe_join
from .rollout import RecoveryRequired, SessionJournal, rollout_dir

POLICY_VERSION = 4
FILE_TOOLS = {"read_file", "write_file", "edit_file", "delete_file", "patch_files", "import_asset", "bundle_web_game"}
ENGINE_TOOLS = {"engine_validate", "engine_run", "engine_export", "engine_open"}
HOST_TOOLS = {"host_read_file", "host_write_file", "host_run_command"}
# Local reads and internal coordination do not perform the operations described by
# the composer's "ask" mode. Other tools require a call-specific user decision.
ASK_FREE_TOOLS = {"read_project", "list_files", "read_file", "read_tool_output", "search_files", "list_assets", "engine_detect",
                  "lookup_api", "read_runtime_errors", "read_notes", "search_knowledge", "search_game_assets",
                  "read_knowledge", "search_game_wiki", "use_skill", "submit_plan", "update_execution_plan", "post_note", "ask_user",
                  "report_qa", "report_peer_review", "delegate_task", "discover_tools"}


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()


@dataclass(frozen=True)
class Decision:
    action: str
    rule: str
    reason: str
    target: str | None = None
    grant: str | None = None  # 用户可选择在本次运行内持续允许的范围标识


def audit(ctx, name, arguments, decision):
    """Persist before execution; omit arguments, code, connection details and secrets."""
    record = dict(policy_version=POLICY_VERSION, tool=name, decision=decision.action,
                  rule=decision.rule, reason=decision.reason, target=decision.target,
                  arguments_hash=fingerprint(arguments), call_key=ctx.active_call_key,
                  task_id=ctx.task_id, actor="policy")
    if decision.action == "ask" and decision.grant:
        record["run_grant"] = decision.grant
    if ctx.record_permission:
        ctx.record_permission(record)
    else:
        # Direct tool callers have no Agent checkpoint. Keep their audit outside
        # the recoverable rollout directory so it cannot masquerade as a session.
        storage = ctx.services.storage
        with storage._lock:
            journal = SessionJournal(storage.project_dir(ctx.project_id) / "runtime" / "permissions",
                dict(project_id=ctx.project_id, run_id=ctx.run_id,
                     session_id=f"direct:{ctx.run_id}:{ctx.session_id}:{ctx.role}", role=ctx.role))
            journal.append("permission.decided", record)
    return record


def enforce(ctx, name, arguments, decision):
    record = audit(ctx, name, arguments, decision)
    if decision.action == "ask":
        raise RecoveryRequired(decision.reason, approval_target=decision.target, permission=record)
    return decision.action == "allow"


def evaluate(ctx, name, arguments):
    if name in HOST_TOOLS:
        if ctx.permission_mode != "full":
            return Decision("deny", "host_access_requires_full", "主机文件与终端工具仅在完全访问任务中可用。")
        if name == "host_run_command" and any(REDACTED in ctx.services.redact(value)
                for value in arguments.values() if isinstance(value, str)):
            return Decision("deny", "host_credentials", "命令参数含有凭据或脱敏占位符。请移除后重新提交，以便核对实际执行内容。")
        try:
            if name != "host_run_command":
                path = ctx.services.storage.run_host_path(ctx.project_id, host_path(arguments["path"]))
                if protected_host_file(path, ctx.services.settings.path, ctx.services.library.path):
                    return Decision("deny", "host_credentials", "主机文件工具禁止读写凭据文件。")
            elif high_risk_host_command(arguments["command"]):
                root = str(ctx.services.storage.game_dir(ctx.project_id).resolve())
                cwd = str(ctx.services.storage.run_host_path(ctx.project_id, host_path(arguments["cwd"]))) if arguments.get("cwd") else root
                return call_decision(ctx, name, arguments, root, {"cwd": cwd}, "host_command_confirmation",
                                     "此终端命令可能修改文件、运行程序或访问网络。请核对命令和工作目录并确认本次执行。")
        except (ValueError, OSError, RuntimeError):
            return Decision("deny", "host_path", "主机路径无效或无法核实。")
        return Decision("allow", "full_access", "用户已为本任务明确确认完全访问风险。")
    if name == "mcp_call_tool":
        return None  # Connection trust and node scopes are checked immediately before exchange.
    if name in FILE_TOOLS:
        paths = ([item["path"] for item in arguments["files"]] if name == "patch_files" else
                 [arguments.get("entry"), arguments.get("output")] if name == "bundle_web_game" else
                 [arguments.get("target") if name == "import_asset" else arguments.get("path")])
        for path in filter(None, paths):
            try:
                target = safe_join(ctx.services.storage.game_dir(ctx.project_id), path)
                relative = target.relative_to(ctx.services.storage.game_dir(ctx.project_id).resolve()).as_posix()
            except (ValueError, OSError):
                return Decision("deny", "project_path", "路径越界或不可用；只能访问当前工程内的文件。")
            parts = PurePosixPath(relative.lower()).parts
            if any(part in {".git", ".hg", ".svn"} for part in parts):
                return Decision("deny", "protected_path", "不能通过工具访问版本库元数据。")
            if any(":" in part for part in parts):
                return Decision("deny", "protected_path", "不允许访问文件的替代数据流。")
            if any((part == ".env" or part.startswith(".env."))
                   and part not in {".env.example", ".env.sample", ".env.template"} for part in parts):
                return Decision("deny", "protected_path", "环境凭据文件不允许通过 Agent 文件工具读写。")
            if PurePosixPath(relative).suffix.lower() in {".key", ".pem", ".p12", ".pfx"}:
                return Decision("deny", "protected_path", "密钥和凭据文件不允许通过 Agent 文件工具读写。")
    if name in {"blender_rt_do", "blender_rt_plan"}:
        from ..modeling.blender_rt import backend_url
        config = ctx.services.library.blender_rt()
        if not config["enabled"]:
            return Decision("deny", "blender_disabled", "Blender 实时通道未在扩展中启用。")
        if name == "blender_rt_plan" and arguments.get("op") == "catalog" and not arguments.get("args"):
            return Decision("allow", "blender_catalog", "读取已启用通道的操作目录。")
        if ctx.permission_mode == "full":
            return Decision("allow", "full_access", "用户已授权本任务执行 Blender 实时操作。")
        scope = {"connection": backend_url(), "config": config}
        reason = "此 Blender 操作尚未执行。实时通道拥有本机权限，请检查具体代码或操作参数后允许本次调用。"
        rule = "native_blender"
        grant_scope = None  # 每次执行的代码都不同，只能逐次确认
    elif name in ENGINE_TOOLS and (ctx.project["engine"] not in {"web", "dsl"}
                                  or ctx.project["engine"] == "dsl" and arguments.get("target") not in {None, "web"}):
        if ctx.permission_mode == "full":
            return Decision("allow", "full_access", "用户已授权本任务执行本机引擎操作。")
        scope = {"engine": ctx.project["engine"], "settings": ctx.services.settings.section("engines"),
                 "revision": ctx.services.storage.game_revision(ctx.project_id)}
        reason = ("此引擎操作尚未执行，可能运行工程脚本并访问本机资源。请检查当前工程后允许本次调用；工程变化后须重新确认。"
                  "也可以在本次运行内持续允许此操作，之后工程变化不再询问。")
        rule = "native_engine"
        # 运行内授权不绑定工程版本：专家改完工程再校验正是要免打扰的场景；引擎配置变化仍会失效。
        grant_scope = {key: scope[key] for key in ("engine", "settings")}
    elif ctx.permission_mode == "ask" and name not in ASK_FREE_TOOLS:
        scope = {"permission_mode": "ask", "revision": ctx.services.storage.game_revision(ctx.project_id)}
        reason = "本次任务选择了每次询问。此操作尚未执行，请检查工具和参数后允许或拒绝本次调用。"
        rule = "ask_mode"
        grant_scope = {"permission_mode": "ask"}
    else:
        if ctx.permission_mode == "full":
            return Decision("allow", "full_access", "用户已授权本任务自动执行工具，不再逐次确认。")
        return Decision("allow", "task_scope", "当前任务授权范围内的工具操作。")
    root = str(ctx.services.storage.game_dir(ctx.project_id).resolve())
    # 运行内授权按「规则 + 工具」记录，不含参数、任务和调用位置；没有运行的直接调用不提供。
    grant = (fingerprint([POLICY_VERSION, ctx.project_id, root, ctx.run_id, "run_grant", rule, name, grant_scope])
             if grant_scope is not None and ctx.run_id and ctx.run_grants is not None else None)
    if grant and grant in ctx.run_grants():
        return Decision("allow", "run_grant", "用户已允许在本次运行内持续执行此类操作。")
    return call_decision(ctx, name, arguments, root, scope, rule, reason, grant)


_COMMAND_START = r'''(?:^|[;&|(\r\n]|\s(?:/[ck]|-(?:c|command))\s+)\s*["']?(?:[^\s"';&|()]*[/\\])?'''
_DESTRUCTIVE = re.compile(_COMMAND_START + r'''(?:remove-item|clear-content|del|erase|rd|rmdir|rm|ri|unlink|diskpart|format-volume|format|mkfs(?:\.\w+)?)(?:\.exe|\.com)?(?=[\s/;&|"')]|$)''', re.I)
_GIT_DESTRUCTIVE = re.compile(r'''\bgit(?:\.exe)?\s+(?:reset\s+--hard\b|clean\s+-[\w-]*f\w*\b|push\b[^;&|\n]*\s(?:--force\b|-f\b))''', re.I)
_URL_LAUNCH = re.compile(r'''\b(?:start-process|start|saps)\b[^;&|\n]*https?://''', re.I)


def high_risk_host_command(command: str) -> bool:
    return any(pattern.search(command) for pattern in (_DESTRUCTIVE, _GIT_DESTRUCTIVE, _URL_LAUNCH))


def call_decision(ctx, name, arguments, root, scope, rule, reason, grant=None):
    target = fingerprint([POLICY_VERSION, ctx.project_id, root,
                          ctx.run_id, ctx.session_id, ctx.task_id, ctx.active_call_key, name, arguments, scope])
    return Decision("allow" if ctx.approval_target == target else "ask", rule, reason, target, grant)


def read_audit(storage, run, limit=200):
    records = []
    grant_record = None
    grant = run.get("full_access_confirmation")
    if run.get("permission_mode") == "full" and isinstance(grant, dict):
        channel = str(grant.get("channel") or "direct")
        request_id = str(grant.get("request_id") or "")
        grant_record = dict(ts=grant.get("at") or "", seq=0, session_id="submission", task_id=None,
                            tool="permission_mode", decision="allow", actor="user",
                            rule="full_access_confirmed",
                            reason=f"用户通过 {channel} 入口明确确认本任务的完全访问风险" + (f"（请求 {request_id}）" if request_id else "") + "。",
                            policy_version=POLICY_VERSION, arguments_hash=fingerprint(grant), target=None)
        records.append(grant_record)
    root = rollout_dir(storage, run["project_id"], run["id"])
    for path in (*root.glob("*.jsonl"), *(root / "mcp-apps" / "permissions").glob("*.jsonl")):
        journal = SessionJournal.existing(path)
        if journal.identity["project_id"] != run["project_id"] or journal.identity["run_id"] != run["id"]:
            from .rollout import JournalError
            raise JournalError("权限日志不属于当前运行。")
        for event in journal.events:
            if event["type"] == "permission.decided":
                records.append({**event["data"], "ts": event["ts"], "seq": event["seq"],
                                "session_id": journal.identity["session_id"]})
    records.sort(key=lambda item: (item["ts"], item["session_id"], item["seq"]))
    page = records[-limit:] if limit > 0 else []
    # A paged audit must never hide the high-risk grant that authorized this run.
    if grant_record is not None and grant_record not in page:
        page = [grant_record, *(records[-(limit - 1):] if limit > 1 else [])]
        page.sort(key=lambda item: (item["ts"], item["session_id"], item["seq"]))
    return {"records": page, "total": len(records)}
