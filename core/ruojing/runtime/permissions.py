"""Deterministic tool permissions. Approval authorizes one operation, or one kind of operation
for the rest of the run when the user says so; it is not a sandbox."""
import fnmatch
import hashlib
import json
import os
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from ..credentials import REDACTED
from ..paths import host_path, protected_host_file
from ..storage import safe_join
from .rollout import RecoveryRequired, SessionJournal, rollout_dir
from .shell_rules import command_matches_patterns, command_paths, command_touches_protected_file, is_high_risk_command

POLICY_VERSION = 4
FILE_TOOLS = {"read_file", "write_file", "edit_file", "delete_file", "patch_files", "import_asset", "bundle_web_game",
              "save_production_contract"}
ENGINE_TOOLS = {"engine_validate", "engine_run", "engine_export", "engine_open"}
HOST_TOOLS = {"host_read_file", "host_write_file", "host_run_command"}
# Local reads and internal coordination do not perform the operations described by
# the composer's "ask" mode. Other tools require a call-specific user decision.
ASK_FREE_TOOLS = {"read_project", "list_files", "read_file", "read_tool_output", "search_files", "goto_definition", "goto_references", "list_assets", "engine_detect",
                  "lookup_api", "read_runtime_errors", "read_notes", "search_knowledge", "search_game_assets",
                  "read_knowledge", "read_canvas", "search_game_wiki", "use_skill", "submit_plan", "update_execution_plan", "post_note", "ask_user",
                  "report_qa", "report_peer_review", "delegate_task", "discover_tools", "history_search", "history_read", "task_note",
                  "inspect_run_status"}


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()


@dataclass(frozen=True)
class Decision:
    action: str
    rule: str
    reason: str
    target: str | None = None
    grant: str | None = None  # 用户可选择在本次运行内持续允许的范围标识


class PermissionRule(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, frozen=True)
    id: str = Field(min_length=1, max_length=100)
    effect: Literal["deny", "ask", "allow"]
    tools: tuple[str, ...] = ()
    roles: tuple[str, ...] = ()
    path_patterns: tuple[str, ...] = ()
    command_patterns: tuple[str, ...] = ()
    reason: str = Field("", max_length=800)


_EFFECT_PRIORITY = {"deny": 3, "ask": 2, "allow": 1}


def _file_operands(name, arguments):
    if name == "patch_files" and isinstance(arguments.get("files"), list):
        return [item.get("path") for item in arguments["files"] if isinstance(item, dict)]
    if name == "save_production_contract":
        from ..production_contract import FILES
        return [path for key, path in FILES.items() if arguments.get(key) is not None]
    if name == "bundle_web_game":
        return [arguments.get("entry"), arguments.get("output")]
    return [arguments.get("target" if name == "import_asset" else "path")]


def _extract_rule_paths(name, arguments, root, cwd):
    if not isinstance(arguments, dict):
        return []
    if name == "host_run_command":
        return list(command_paths(arguments.get("command", ""), cwd))
    raw = _file_operands(name, arguments)
    operands = []
    for value in raw:
        if not isinstance(value, str) or not value.strip():
            continue
        value = value.replace("\\", "/")
        if name in FILE_TOOLS:
            value = value.removeprefix("res://").lstrip("/")
        operands.append(root / value)
    return operands


def _path_matches(path, root, patterns, *, allow):
    # Both spellings must be in scope to allow. Either is enough to ask or deny.
    def matches(candidate):
        names = [candidate.as_posix()]
        if candidate.is_relative_to(root):
            names.append(candidate.relative_to(root).as_posix())
        return any(fnmatch.fnmatch(name, pattern.replace("\\", "/")) for name in names for pattern in patterns)
    variants = {Path(os.path.abspath(path)), path.resolve()}
    return (all if allow else any)(matches(item) for item in variants)


def _rule_matches(rule, name, arguments, role, root, cwd):
    if rule.roles and (not role or role not in rule.roles):
        return False
    if rule.tools and not any(fnmatch.fnmatchcase(name, pattern) for pattern in rule.tools):
        return False
    if rule.path_patterns:
        paths = _extract_rule_paths(name, arguments, root, cwd)
        if not paths:
            return False
        allow = rule.effect == "allow"
        if not (all if allow else any)(_path_matches(path, root, rule.path_patterns, allow=allow) for path in paths):
            return False
    if rule.command_patterns:
        cmd = arguments.get("command") if isinstance(arguments, dict) else None
        if not isinstance(cmd, str) or not cmd.strip():
            return False
        if not command_matches_patterns(cmd, rule.command_patterns, effect=rule.effect):
            return False
    return True


def evaluate_policy_rules(rules, name: str, arguments: dict, *, role: str | None = None, root=None, cwd=None) -> Decision | None:
    """Evaluate declarative rules with strict precedence: deny > ask > allow."""
    root = Path(root or ".").resolve()
    cwd = Path(cwd) if cwd else root
    best: PermissionRule | None = None
    best_rank = 0
    for raw in rules or ():
        try:
            rule = PermissionRule.model_validate(raw)
        except ValueError:
            continue
        if not _rule_matches(rule, name, arguments, role, root, cwd):
            continue
        rank = _EFFECT_PRIORITY[rule.effect]
        if rank > best_rank:
            best = rule
            best_rank = rank
            if best_rank == 3:
                break
    if best is None:
        return None
    default_reason = {
        "deny": f"权限规则 {best.id} 禁止调用 {name}。",
        "ask": f"权限规则 {best.id} 要求确认本次 {name} 调用。",
        "allow": f"权限规则 {best.id} 允许调用 {name}。",
    }[best.effect]
    return Decision(best.effect, f"policy_rule:{best.id}", best.reason or default_reason)


def _active_policy_rules(ctx) -> list:
    if ctx.harness is not None:
        return ctx.harness.content.get("permission_rules", ())
    return ctx.state.get("permission_rules", ())


def _explicit_command_allow(rules, decision, command: str) -> bool:
    if decision is None or decision.action != "allow" or not decision.rule.startswith("policy_rule:"):
        return False
    rule_id = decision.rule.removeprefix("policy_rule:")
    for raw in rules or ():
        try:
            rule = PermissionRule.model_validate(raw)
        except ValueError:
            continue
        if rule.id == rule_id:
            return (rule.effect == "allow" and bool(rule.command_patterns)
                    and command_matches_patterns(command, rule.command_patterns, effect="allow"))
    return False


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
    policy_decision = None
    rules = _active_policy_rules(ctx)
    if rules:
        try:
            root = ctx.services.storage.game_dir(ctx.project_id)
            cwd = ctx.services.storage.run_host_path(ctx.project_id, host_path(arguments["cwd"])) if (
                name == "host_run_command" and arguments.get("cwd")) else root
            policy_decision = evaluate_policy_rules(rules, name, arguments, role=ctx.role, root=root, cwd=cwd)
        except (OSError, ValueError, RuntimeError):
            return Decision("deny", "policy_path", "权限规则无法核实目标路径。")
    if policy_decision is not None and policy_decision.action == "deny":
        return policy_decision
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
                if policy_decision is not None and policy_decision.action == "ask":
                    root = str(ctx.services.storage.game_dir(ctx.project_id).resolve())
                    return call_decision(ctx, name, arguments, root, {"policy_rule": policy_decision.rule},
                                         policy_decision.rule, policy_decision.reason)
            else:
                root = str(ctx.services.storage.game_dir(ctx.project_id).resolve())
                cwd = str(ctx.services.storage.run_host_path(ctx.project_id, host_path(arguments["cwd"]))) if arguments.get("cwd") else root
                if command_touches_protected_file(arguments["command"], Path(cwd), ctx.services.settings.path,
                                                  ctx.services.library.path):
                    return Decision("deny", "host_credentials", "终端命令禁止访问若境配置或凭据文件。")
                if policy_decision is not None and policy_decision.action == "ask":
                    return call_decision(ctx, name, arguments, root, {"cwd": cwd, "policy_rule": policy_decision.rule},
                                         policy_decision.rule, policy_decision.reason)
                if (high_risk_host_command(arguments["command"])
                        and not _explicit_command_allow(rules, policy_decision, arguments["command"])):
                    return call_decision(ctx, name, arguments, root, {"cwd": cwd}, "host_command_confirmation",
                                         "此终端命令可能修改文件、运行程序或访问网络。请核对命令和工作目录并确认本次执行。")
        except (ValueError, OSError, RuntimeError):
            return Decision("deny", "host_path", "主机路径无效或无法核实。")
        return Decision("allow", "full_access", "用户已为本任务明确确认完全访问风险。")
    if name == "mcp_call_tool":
        return None  # Connection trust and node scopes are checked immediately before exchange.
    if name in FILE_TOOLS:
        paths = _file_operands(name, arguments)
        for path in filter(None, paths):
            try:
                target = safe_join(ctx.services.storage.game_dir(ctx.project_id), path)
                relative = target.relative_to(ctx.services.storage.game_dir(ctx.project_id).resolve()).as_posix()
            except (ValueError, OSError):
                return Decision("deny", "project_path", "路径越界或不可用；只能访问当前工程内的文件。")
            if protected_host_file(target, ctx.services.settings.path, ctx.services.library.path):
                return Decision("deny", "protected_path", "不能通过工程文件工具访问凭据或若境运行配置。")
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
    elif policy_decision is not None and policy_decision.action == "ask":
        scope = {"policy_rule": policy_decision.rule, "revision": ctx.services.storage.game_revision(ctx.project_id)}
        reason = policy_decision.reason
        rule = policy_decision.rule
        grant_scope = {"policy_rule": policy_decision.rule}
    elif ctx.permission_mode == "ask" and name not in ASK_FREE_TOOLS:
        if policy_decision is not None and policy_decision.action == "allow":
            return policy_decision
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
        return Decision("allow", "run_grant", "用户已允许在本次运行内持续执行此类操作。", grant=grant)
    return call_decision(ctx, name, arguments, root, scope, rule, reason, grant)


def high_risk_host_command(command: str) -> bool:
    return is_high_risk_command(command)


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
