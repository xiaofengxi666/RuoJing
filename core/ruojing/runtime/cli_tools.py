"""Journal and count tool executions shared by the two CLI protocol adapters."""
import json

from ..credentials import REDACTED
from ..providers.task_receipts import fingerprint
from .hooks import dispatch as dispatch_hook, remember_notes
from .rollout import RecoveryRequired, RunPaused, SessionJournal, saved_state
from .tools import ToolOutput


def _arguments_hash(arguments):
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments or "{}")
        except json.JSONDecodeError:
            # Invalid JSON can also have a completed validation-error receipt.
            return "raw:" + fingerprint(arguments)
    return fingerprint(arguments)


def _same_call(previous, call):
    if not previous or previous.get("id") != call["id"] or previous.get("name") != call["name"]:
        return False
    if previous.get("session_id", call["session_id"]) != call["session_id"]:
        return False
    digest = previous.get("arguments_hash")
    if digest is None:
        # Older journals contain only the (possibly redacted) argument string.
        text = previous.get("arguments")
        if not isinstance(text, str) or REDACTED in text:
            return False
        digest = _arguments_hash(text)
    return digest == call["arguments_hash"]


class CliToolCalls:
    """Each adapter serializes requests with its tool lock and supplies its interrupt and call context."""

    def __init__(self):
        self._unlogged_calls = {}

    async def _before_finish(self):
        check = self.ctx.state.get("engine_checks", {}).get("validate", {})
        current_revision = self.ctx.services.storage.game_revision(self.ctx.project_id)
        outcome = await dispatch_hook(self.ctx, "before_finish", status=self.result.status,
            changed_files=[item["path"] for item in self.ctx.state.get("file_changes", [])],
            validation_current=bool(check.get("ok") and check.get("revision") == current_revision))
        remember_notes(self.ctx, outcome)
        if outcome.blocked:
            self.result.status = "incomplete"
            self.result.termination_reason = "hook_blocked"
            self.result.text = "；".join(outcome.notes)
        elif self.result.status == "completed" and (self.ctx.state.get("game_production") or {}).get("play_rules"):
            from .cli_verification import verify_web_rules
            async with self._tool_lock:
                await verify_web_rules(self)
        if self.ctx.report_usage:
            self.ctx.report_usage(self.result.usage, self.result.model_calls)

    def _tool_event(self, kind, data):
        if self.journal:
            self.journal.append(kind, data)
        else:
            # A live retry needs the fingerprint, not another retained copy of the original payload.
            identity = {k: v for k, v in data["call"].items() if k != "arguments"}
            self._unlogged_calls[data["key"]] = {"type": kind, "data": {**data, "call": identity}}

    async def _run_cli_tool(self, key, session_id, call_id, name, arguments):
        arguments_text = arguments if isinstance(arguments, str) else json.dumps(arguments, ensure_ascii=False)
        call = {"id": call_id, "name": name, "arguments": arguments_text,
                "session_id": session_id, "arguments_hash": _arguments_hash(arguments)}
        record = self.journal.tool_record(key) if self.journal else self._unlogged_calls.get(key)
        if record:
            data = record["data"]
            if data["key"] != key or not _same_call(data.get("call"), call):
                return False, ToolOutput("此调用标识已用于不同的会话、工具或参数，请使用新的调用标识。",
                                         error_code="CALL_ID_CONFLICT")
            if record["type"] == "tool.completed" and not data.get("uncertain"):
                return data["ok"], ToolOutput(data["text"], artifacts=data.get("artifacts", []),
                                              error_code=data.get("error_code"))

        if self._recovery_error:
            return False, ToolOutput("若境已暂停此任务，请等待核对或恢复后再继续调用工具。", error_code="RUN_PAUSED")
        if self._stop_tool_called:
            return False, ToolOutput("结构化结果已提交，本任务已停止。", error_code="RUN_STOPPED")
        if (record and SessionJournal.unresolved(record)
                and (record["type"] != "tool.started" or not self.tools.replay_safe(name))):
            self._recovery_error = RecoveryRequired(f"{self.cli_name} 工具调用执行状态尚未核对。",
                                                    self.journal.pending(self.tools) if self.journal else [])
            self._interrupt_after_tool_response()
            return False, ToolOutput(str(self._recovery_error), error_code="RECOVERY_REQUIRED", uncertain=True)
        if record is None:
            if self._tool_calls >= self._tool_limit:
                self._recovery_error = RecoveryRequired(f"{self.cli_name} 已达到本任务工具调用步数上限。")
                self._interrupt_after_tool_response()
                return False, ToolOutput("已达到若境的工具调用步数上限，请结束并总结当前成果。", error_code="STEP_LIMIT")
            self._tool_calls += 1
            self.result.steps = self._tool_calls

        self._tool_event("tool.started", {"key": key, "call": call, "approval_target": None})
        self.ctx.emit("tool.started", {"call_id": call_id, "tool": name,
                                      "arguments": self.ctx.services.redact(arguments_text)[:2000]})
        try:
            ok, output = await self.tools.call(self._call_context(call_id, key, name), name, arguments, self.allowed_tools)
        except RecoveryRequired as error:
            if isinstance(error, RunPaused) and self.tools.replay_safe(name):
                self._tool_event("tool.deferred", {"key": key, "call": call, "reason": error.reason})
            if error.approval_target:
                self._tool_event("tool.approval_required", {"key": key, "call": call,
                    "approval_target": error.approval_target, "message": str(error), "permission": error.permission})
            self._recovery_error = error
            if self.journal and not error.pending:
                error.pending = self.journal.pending(self.tools)
            self._interrupt_after_tool_response()
            return False, ToolOutput(str(error), error_code="RECOVERY_REQUIRED")
        except Exception as error:
            ok, output = False, ToolOutput(f"工具运行失败：{type(error).__name__}: {error}", error_code="EXECUTION_FAILED")
        self._record_tool_result(key, call, ok, output)
        if output.uncertain:
            self._recovery_error = RecoveryRequired("工具执行结果未确认；请检查实际状态后继续。",
                                                    self.journal.pending(self.tools) if self.journal else [])
            self._interrupt_after_tool_response()
        elif ok and name in self.stop_tools:
            self._stop_tool_called = True
            self._stop_tool_result = output.text
            self._interrupt_after_tool_response()
        return ok, output

    def _record_tool_result(self, key, call, ok, output):
        data = {"key": key, "call": call, "ok": ok, "text": output.text,
                "artifacts": output.artifacts, "usage": output.usage, "timed_out": output.timed_out,
                "error_code": output.error_code, "error_category": output.error_category,
                "elapsed_ms": output.elapsed_ms, "uncertain": output.uncertain,
                **({"receipt": output.receipt} if output.receipt is not None else {})}
        self.result.record_tool_receipt(data)
        if self.journal:
            data["state"] = saved_state(self.ctx)
        self._tool_event("tool.completed", data)
        self.ctx.emit("tool.completed", {"call_id": call["id"], "tool": call["name"], "ok": ok,
            "output": output.text[:4000], "artifacts": output.artifacts, "timed_out": output.timed_out,
            "uncertain": output.uncertain, "error_code": output.error_code, "error_category": output.error_category,
            "elapsed_ms": output.elapsed_ms, "usage": output.usage})
