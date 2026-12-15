"""Durable per-agent execution journals. Completed tools are replayed as data."""
import hashlib
import json
import os
import re
import uuid
from pathlib import Path

from ..events import now
from ..credentials import redact_strings
from ..paths import filesystem_path
from ..providers.task_receipts import reconnectable
from ..storage import _atomic_write, safe_join


class JournalError(RuntimeError):
    pass


class RecoveryRequired(RuntimeError):
    def __init__(self, message, pending=(), *, approval_target=None, permission=None):
        super().__init__(message)
        self.pending = list(pending)
        self.approval_target = approval_target
        self.permission = permission


class TaskQuestion(RecoveryRequired):
    """A clarification that blocks one task and its dependents, not the whole run."""


class RunPaused(RecoveryRequired):
    """运行因外部条件暂停（如模型服务持续限流）：已开始的工作收尾后停下，检查点保留。
    与待核对的调用不同，恢复时不需要用户逐项决定。"""
    PROVIDER_REASONS = frozenset({"rate_limited", "quota_exceeded", "model_connection", "circuit_open"})
    MANUAL_RESUME_REASONS = PROVIDER_REASONS | {"user_pause"}

    def __init__(self, message, reason, *, deferred_tool=None):
        super().__init__(message)
        self.reason = reason
        self.deferred_tool = deferred_tool


def rollout_dir(storage, project_id, run_id):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", run_id):
        raise JournalError("运行标识无效，无法保存执行日志")
    return filesystem_path(safe_join(storage.project_dir(project_id), f"runtime/rollouts/{run_id}"))


class RunLease:
    """OS-held lock; process death releases it without a stale-lock timeout."""
    def __init__(self, root: Path):
        root = filesystem_path(root)
        root.mkdir(parents=True, exist_ok=True)
        self.stream = (root / ".lock").open("a+b")
        try:
            if self.stream.seek(0, os.SEEK_END) == 0:
                self.stream.write(b"\0")
                self.stream.flush()
            self.stream.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.stream.close()
            raise RecoveryRequired("该运行正由另一个核心进程执行，请等待其结束。") from None

    def close(self):
        if not self.stream.closed:
            self.stream.close()


def saved_state(ctx):
    # These are runtime facts, never provider settings/secrets or executable objects.
    keys = ("file_revisions", "output_references", "engine_checks", "plan", "execution_plan", "qa", "team_notes", "skill_loads",
            "skill_reference_reads", "knowledge_reads", "canvas_reads", "game_wiki_searches", "playtests", "experience", "blender_artifacts", "blender_modeling_scene",
            "file_changes", "mcp_annotations", "mcp_ui_catalogs", "visual_reviews", "hook_notes", "peer_review_report", "strategy_comparisons",
            "decision_trials", "choice_previews", "used_playtest_pages", "route_repair", "loaded_tools", "tool_catalog_hash",
            "mcp_promotions", "task_continuity", "mind_next_pages")
    return {key: ctx.state[key] for key in keys if key in ctx.state}


def restore_state(ctx, state):
    for key in ("task_continuity", "route_repair", "mind_next_pages"):
        if key not in state:
            ctx.state.pop(key, None)
    for key, value in state.items():
        if key in {"team_notes", "skill_loads", "skill_reference_reads", "knowledge_reads", "canvas_reads", "game_wiki_searches"}:
            if key in ctx.state:
                merge_notes(ctx.state[key], value)
        elif key in {"file_revisions", "output_references", "engine_checks", "plan", "execution_plan", "qa", "playtests", "experience",
                     "blender_artifacts", "blender_modeling_scene", "file_changes", "mcp_annotations", "mcp_ui_catalogs", "visual_reviews", "hook_notes", "peer_review_report", "strategy_comparisons",
                     "decision_trials", "choice_previews", "used_playtest_pages", "route_repair", "loaded_tools", "tool_catalog_hash",
                     "mcp_promotions", "task_continuity", "mind_next_pages"}:
            ctx.state[key] = json.loads(json.dumps(value))


def merge_notes(notes, additions):
    known = {json.dumps(note, sort_keys=True, ensure_ascii=False) for note in notes}
    for note in additions:
        identity = json.dumps(note, sort_keys=True, ensure_ascii=False)
        if identity not in known:
            notes.append(note)
            known.add(identity)


class SessionJournal:
    """Append under the run lease; a failed or stale writer must be reopened."""
    VERSION = 1

    def __init__(self, root: Path, identity: dict, *, redact=None):
        self.identity = identity
        self.redact = redact
        self.path = filesystem_path(root / (hashlib.sha256(identity["session_id"].encode()).hexdigest() + ".jsonl"))
        self.events = []
        self._latest = {}
        self._tools = {}
        self._tail = b""
        self._valid_bytes = 0
        self._failed = False
        if self.path.exists():
            self._read()
        if self.events and self.events[0]["data"] != {"version": self.VERSION, **identity}:
            raise JournalError("执行日志版本或所属任务不匹配，已停止恢复")

    @classmethod
    def existing(cls, path, *, redact=None):
        path = filesystem_path(path)
        try:
            with path.open("rb") as stream:
                first = json.loads(stream.readline())
            identity = {key: first["data"][key] for key in ("project_id", "run_id", "session_id", "role")}
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise JournalError("执行日志头损坏，无法安全恢复") from error
        journal = cls(path.parent, identity, redact=redact)
        if journal.path != path:
            raise JournalError("执行日志路径与任务标识不匹配")
        return journal

    def _read(self):
        try:
            with self.path.open("rb") as stream:
                for index, line in enumerate(stream, 1):
                    if not line.endswith(b"\n"):
                        self._tail = line  # Only an unterminated final record may be discarded.
                        break
                    try:
                        event = json.loads(line)
                        if (type(event["seq"]) is not int or event["seq"] != len(self.events) + 1
                                or not isinstance(event["data"], dict)):
                            raise ValueError("invalid sequence")
                        checksum = event.pop("checksum")
                        if checksum != self._checksum(event):
                            raise ValueError("checksum mismatch")
                        if event["type"] not in {"header", "checkpoint", "tool.started", "tool.completed", "tool.resolved",
                                                 "tool.uncertain", "tool.approval_required", "tool.deferred", "model.call", "finished",
                                                 "model.usage", "permission.decided", "provider.task", "provider.request", "provider.rejected"}:
                            raise ValueError("unknown event")
                        if not self.events and event["type"] != "header":
                            raise ValueError("missing header")
                        if self.events and event["type"] == "header":
                            raise ValueError("duplicate header")
                        event["checksum"] = checksum
                        self._remember(event)
                    except (ValueError, TypeError, KeyError) as error:
                        raise JournalError(f"执行日志第 {index} 行损坏，不能跳过执行记录") from error
                    self._valid_bytes += len(line)
        except OSError as error:
            raise JournalError("无法读取执行日志，已停止恢复") from error

    def _remember(self, event):
        if event["type"].startswith("tool."):
            self._tools[event["data"]["key"]] = event
        self._latest[event["type"]] = event
        self.events.append(event)

    def _check_size(self, stream):
        # The run lease owns exclusion; this also rejects an outdated in-process handle.
        if stream.seek(0, os.SEEK_END) != self._valid_bytes + len(self._tail):
            self._failed = True
            raise JournalError("执行日志已被其他写入修改，已停止执行，请重新读取并核对后恢复")

    @staticmethod
    def _checksum(event):
        return hashlib.sha256(json.dumps(event, ensure_ascii=False, sort_keys=True).encode()).hexdigest()

    def append(self, kind, data):
        if self._failed:
            raise JournalError("执行日志上次写入状态未确认，不能继续追加，请重新读取并核对后恢复")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if self._tail:
                with self.path.open("r+b") as stream:
                    self._check_size(stream)
                    # Preserve the torn bytes durably before touching the tail; the valid prefix stays in place.
                    _atomic_write(self.path.with_suffix(f".torn-{uuid.uuid4().hex}.bin"), self._tail)
                    stream.truncate(self._valid_bytes)
                    stream.flush()
                    os.fsync(stream.fileno())
                self._tail = b""
        except OSError as error:
            self._failed = True
            raise JournalError("无法准备执行日志，已停止执行") from error
        if not self.events and kind != "header":
            self.append("header", {"version": self.VERSION, **self.identity})
        if self.redact and kind != "header":
            data = redact_strings(data, self.redact)
        event = {"seq": len(self.events) + 1, "ts": now(), "type": kind, "data": data}
        event["checksum"] = self._checksum(event)
        encoded = (json.dumps(event, ensure_ascii=False) + "\n").encode()
        try:
            with self.path.open("ab") as stream:
                self._check_size(stream)
                if stream.write(encoded) != len(encoded):
                    raise OSError("incomplete journal write")
                stream.flush()
                os.fsync(stream.fileno())
        except OSError as error:
            # Do not retry in this instance: the last append may have partially landed.
            self._failed = True
            raise JournalError("执行日志未能持久保存，已停止执行，重启后需核对最后一次调用") from error
        self._valid_bytes += len(encoded)
        self._remember(json.loads(encoded))

    def latest(self, kind):
        event = self._latest.get(kind)
        return event["data"] if event else None

    def finished(self):
        """会话的结束记录；其后又写入过检查点，说明会话已在原处继续执行，尚未结束。"""
        done, checkpoint = self._latest.get("finished"), self._latest.get("checkpoint")
        return done["data"] if done and (not checkpoint or checkpoint["seq"] < done["seq"]) else None

    def snapshot(self):
        """最近检查点，messages 由各检查点依次折叠而成。

        检查点只记录与上一个检查点不同的消息后缀（base 之前不变，tail 替换其后全部），日志随对话线性增长；
        旧日志每个检查点保存完整 messages，同样按此折叠。"""
        messages, latest = [], None
        for event in self.events:
            if event["type"] != "checkpoint":
                continue
            data = event["data"]
            if "messages" in data:
                if not isinstance(data["messages"], list):
                    raise JournalError(f"执行日志第 {event['seq']} 条检查点消息无效，无法恢复")
                messages = list(data["messages"])
            else:
                base, tail = data.get("base"), data.get("tail")
                if type(base) is not int or not 0 <= base <= len(messages) or not isinstance(tail, list):
                    raise JournalError(f"执行日志第 {event['seq']} 条检查点不连续，无法恢复")
                messages[base:] = tail
            latest = data
        if latest is None:
            return None
        snapshot = {key: value for key, value in latest.items() if key not in {"base", "tail"}}
        # 深拷贝：恢复后的对话会被原地修改，不能改动日志里已校验的事件。
        snapshot["messages"] = json.loads(json.dumps(messages, ensure_ascii=False))
        # Keep the folded model transcript usable on its own. Outcomes and receipts are local checkpoint data.
        outcomes = {index: message.pop("_tool_outcome")
                    for index, message in enumerate(snapshot["messages"]) if "_tool_outcome" in message}
        if outcomes:
            snapshot["tool_outcomes"] = outcomes
        receipts = {index: message.pop("_tool_receipt")
                    for index, message in enumerate(snapshot["messages"]) if "_tool_receipt" in message}
        if receipts:
            snapshot["tool_receipts"] = receipts
        return snapshot

    def restore_after_checkpoint(self, ctx, model_calls: list[dict]) -> None:
        """Replay runtime facts in durable completion order, including calls outside the main batch."""
        # Sequence numbers start at one, so the checkpoint's seq indexes its successor.
        for event in self.events[self._latest["checkpoint"]["seq"]:]:
            if event["type"] == "tool.completed":
                restore_state(ctx, event["data"]["state"])
            elif event["type"] == "model.call":
                model_calls.append(json.loads(json.dumps(event["data"])))

    def restore_batch_state(self, ctx, step: int, count: int) -> None:
        """Use the last durable state, even if a write finished before another tool paused."""
        completed = (
            record for index in range(count)
            if (record := self.tool_record(f"{step}:{index}"))
            and record["type"] == "tool.completed" and record["data"].get("state")
        )
        latest = max(completed, key=lambda record: record["seq"], default=None)
        if latest:
            restore_state(ctx, latest["data"]["state"])

    def tool_record(self, key):
        key = key.split("@approval:", 1)[0]
        return self._tools.get(key)

    def restore_tool_outcomes(self, messages):
        """Recover an older checkpoint's outcomes only when its receipt is unambiguous."""
        missing = {}
        calls = {}
        for message in messages:
            if message.get("role") == "assistant":
                calls = {}
                for call in message.get("tool_calls") or ():
                    if not isinstance(call, dict) or not isinstance(call.get("function"), dict):
                        continue
                    call_id = call.get("id")
                    if isinstance(call_id, str) and call_id.strip():
                        calls[call_id] = None if call_id in calls else call["function"].get("name")
            elif message.get("role") == "tool" and "_tool_outcome" not in message:
                cid = message.get("tool_call_id")
                if isinstance(cid, str) and calls.get(cid) and isinstance(message.get("content"), str):
                    missing.setdefault((cid, calls[cid], message["content"]), []).append(message)
            elif message.get("role") != "tool":
                calls = {}
        if not missing:
            return
        receipts = {}
        for event in self.events:
            data = event["data"]
            call = data.get("call") or {}
            if event["type"] != "tool.completed" or not call.get("id") or type(data.get("ok")) is not bool:
                continue
            key = (call["id"], call.get("name"), data.get("text"))
            if key not in missing:
                continue
            outcome = {"tool": call["name"], "call_id": call["id"], "status": "成功" if data["ok"] else "失败"}
            if code := data.get("error_code"):
                outcome["error_code"] = code
            if key in receipts and receipts[key] != outcome:
                receipts[key] = None
            else:
                receipts[key] = outcome
        for key, matching in missing.items():
            if outcome := receipts.get(key):
                for message in matching:
                    message["_tool_outcome"] = outcome

    def provider_records(self, key):
        """A deliberate fresh retry starts a new receipt epoch; reconnect preserves it."""
        records = []
        for event in self.events:
            if event["data"].get("key") != key:
                continue
            if (event["type"] == "tool.resolved" and event["data"]["decision"] != "reconnect"
                    and not event["data"].get("remote_resume")):
                records = []
            elif event["type"].startswith("provider."):
                records.append({**event["data"], "event": event["type"]})
        return records

    def reconnecting(self, key):
        return next((event["data"]["decision"] == "reconnect" or event["data"].get("remote_resume", False) for event in reversed(self.events)
                     if event["type"] == "tool.resolved" and event["data"]["key"] == key), False)

    def can_reconnect(self, key):
        event = self.tool_record(key)
        kind = {"generate_image": "image", "generate_3d_model": "model3d"}.get(
            event["data"]["call"]["name"]) if event else None
        return bool(event and self.unresolved(event) and event["type"] != "tool.approval_required"
                    and kind and reconnectable(self.provider_records(key), kind=kind))

    @staticmethod
    def decision_key(event):
        key = event["data"]["key"]
        if event["type"] == "tool.approval_required":
            # The public recovery key binds the user's selection to the exact
            # proposal displayed. The Agent's durable step/index remains stable.
            key += "@approval:" + str(event["data"].get("approval_target") or "")
        return key

    @staticmethod
    def unresolved(event):
        return event["type"] in {"tool.started", "tool.uncertain", "tool.approval_required"} or (
            event["type"] == "tool.completed" and event["data"].get("uncertain", False))

    def pending(self, registry):
        pending = [
            {"session_id": self.identity["session_id"], "key": self.decision_key(event),
             "tool": event["data"]["call"]["name"],
             # Keep the full proposed operation so the user can review what they authorize.
             "arguments": event["data"]["call"]["arguments"],
             "message": event["data"].get("message") or event["data"].get("text", ""),
             "reason": "approval" if event["type"] == "tool.approval_required" else
                       "question" if event["data"]["call"]["name"] == "ask_user" else "uncertain",
             **({"run_grantable": True} if event["type"] == "tool.approval_required"
                and (event["data"].get("permission") or {}).get("run_grant") else {})}
            for event in self._tools.values()
            if self.unresolved(event)
            and (event["type"] != "tool.started" or not registry.replay_safe(event["data"]["call"]["name"]))
        ]

        for item in pending:
            if item["reason"] == "question":
                try:
                    arguments = json.loads(item["arguments"])
                except (TypeError, ValueError):
                    arguments = {}
                if isinstance(arguments, dict) and arguments.get("scope") == "task":
                    item["scope"] = "task"
            key = item["key"].split("@approval:", 1)[0]
            records = self.provider_records(key)
            receipts = [{name: record[name] for name in ("provider", "task_id", "operation")}
                        for record in records if record["event"] == "provider.task"]
            resumable = self.can_reconnect(key)
            if resumable:
                item["resumable"] = True
            if receipts:
                item["external_tasks"] = receipts
                item["message"] = (item["message"] + "\n外部服务已接收任务：" +
                    "、".join(f"{r['provider']} / {r['operation']} / {r['task_id']}" for r in receipts) +
                    ("。继续时将接回原任务，校验输入与配置后获取结果；Meshy 未提交的贴图阶段将继续执行。"
                     if resumable else "。本地中断不代表外部取消；请先核对服务方状态，重试可能重新计费。")).strip()
            if any(r["event"] == "provider.request" for r in records) and not resumable:
                item["message"] = (item["message"] + "\n提交回执不完整或不支持自动恢复；不能据此判断远程任务未执行。").strip()
        return pending

    def validate_resolution(self, key, decision, value="", *, scope="call"):
        event = self.tool_record(key)
        if (not event or not self.unresolved(event) or key != self.decision_key(event)
                or decision not in {"retry", "skip", "answer", "reconnect", "revise"}):
            raise RecoveryRequired("待核对调用已改变，请刷新运行详情后重试")
        if decision == "reconnect" and not self.can_reconnect(key):
            raise RecoveryRequired("此调用没有完整且受支持的远程回执，不能自动接回。")
        grant = (event["data"].get("permission") or {}).get("run_grant") if scope == "run" else None
        if scope == "run" and (decision != "retry" or event["type"] != "tool.approval_required" or not grant):
            raise RecoveryRequired("此调用只能逐次确认，不能在本次运行内持续允许。")
        if decision == "answer":
            if event["data"]["call"]["name"] != "ask_user" or not str(value or "").strip():
                raise RecoveryRequired("只有待回答的问题可以提交回答，且回答不能为空")
        elif decision == "revise":
            if (event["type"] != "tool.approval_required" or self.identity["role"] != "human"
                    or event["data"]["call"]["name"] != "approve_task_result"):
                raise RecoveryRequired("只有等待完成后确认的阶段可以要求修改。")
            if not isinstance(value, str) or not 1 <= len(value.strip()) <= 4000:
                raise RecoveryRequired("请填写 1 至 4000 字的修改意见。")
        elif str(value or "").strip():
            raise RecoveryRequired("接回、重试或跳过不需要回答内容")
        return event, grant

    def resolve(self, key, decision, value="", *, scope="call"):
        """scope="run" 只用于允许审批：返回可在本次运行内持续生效的授权标识，由调用方保存。"""
        event, grant = self.validate_resolution(key, decision, value, scope=scope)
        key = event["data"]["key"]
        remote_resume = decision == "reconnect" or (event["type"] == "tool.approval_required"
                                                    and decision == "retry" and self.reconnecting(key))
        if event["type"] == "tool.approval_required":
            self.append("permission.decided", {**(event["data"].get("permission") or {}),
                "tool": event["data"]["call"]["name"], "call_key": key,
                "target": event["data"].get("approval_target"), "actor": "user", "rule": "human_decision",
                "decision": "allow" if decision == "retry" else "deny", "scope": scope,
                "reason": ("用户允许在本次运行内持续执行此类操作。" if grant else
                           "用户允许本次操作。" if decision == "retry" else
                           "用户要求专家修改成果，再次送审。" if decision == "revise" else "用户拒绝本次操作。")})
        if decision == "revise":
            value = value.strip()
        self.append("tool.resolved", {"key": key, "decision": decision, "value": str(value or "")[:4000],
                                      "remote_resume": remote_resume,
                                      "approval_target": event["data"].get("approval_target") if decision in {"retry", "reconnect", "revise"} else None,
                                      "reason": "approval" if event["type"] == "tool.approval_required" else "uncertain"})
        return grant
