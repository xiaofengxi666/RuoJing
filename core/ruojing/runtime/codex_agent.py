"""Run a single Codex App Server turn with RuoJing-owned tools and journaling."""
import asyncio
import json
import os
import shutil
import time
from dataclasses import asdict
from pathlib import Path

from dataclasses import replace

from .agent import Agent, AgentResult
from .cli_tools import CliToolCalls
from .rollout import JournalError, RecoveryRequired, SessionJournal, restore_state, rollout_dir, saved_state
from .tools import ToolContext, ToolOutput
from .codex_app_server import CodexAppServerError, CodexAppServerTransport
from .hooks import dispatch as dispatch_hook, remember_notes


class CodexAgent(CliToolCalls):
    cli_name = "Codex CLI"

    def __init__(self, tools, ctx: ToolContext, role, *, system: str, max_steps: int,
                 stop_tools=frozenset(), thread_id: str | None = None, on_thread=None,
                 command: tuple[str, ...] | None = None):
        super().__init__()
        self.tools = tools
        self.ctx = ctx
        self.role = role
        self.system = system
        self.max_steps = max_steps
        self.stop_tools = stop_tools
        self.thread_id = thread_id
        self.on_thread = on_thread
        self.command = command or codex_app_server_command()
        self.scope = Agent(role, None, tools, ctx, system=system, max_steps=max_steps, stop_tools=stop_tools)
        self.allowed_tools = self.scope.allowed_tools
        self.journal = None
        self.result = AgentResult(text="")
        self.transport = None
        self.turn_id = None
        self._turn_done = None
        self._interrupt_task = None
        self._tool_lock = asyncio.Lock()
        self._tool_calls = 0
        self._started = 0.0
        self._last_usage = None
        self._usage_by_turn_id = {}
        self._usage_recorded = False
        self._thread = None
        self._recovery_error = None
        self._stop_tool_called = False
        self._stop_tool_result = ""
        self._final_message = ""
        self._tool_limit = max_steps

    async def run(self, prompt: str | list[dict]) -> AgentResult:
        self._started = time.monotonic()
        if self.ctx.run_id:
            identity = {"project_id": self.ctx.project_id, "run_id": self.ctx.run_id,
                        "session_id": self.ctx.session_id or self.ctx.task_id or f"role:{self.role.id}",
                        "role": self.role.id}
            self.journal = SessionJournal(rollout_dir(self.ctx.services.storage, self.ctx.project_id,
                                                       self.ctx.run_id), identity,
                                          redact=self.ctx.services.redact)
            if finished := self.journal.finished():
                restore_state(self.ctx, finished["state"])
                return AgentResult(**finished["result"])
            if pending := self.journal.pending(self.tools):
                raise RecoveryRequired("中断时有 Codex 工具调用尚未确认，请核对后继续。", pending)
            self._restore_journal_state()
            self._tool_limit = self._tool_calls + self.max_steps
            self.ctx.record_permission = lambda record: self.journal.append("permission.decided", record)
            self.ctx.record_model_call = self._record_tool_model_call
            self._checkpoint()
            await self._restore_resolved_calls()
            if self._stop_tool_called:
                self.result.text = self._stop_tool_result
                self.result.status = "completed"
                self.result.termination_reason = "stop_tool"
                await self._before_finish()
                self._finish_journal()
                return self.result

        if not self.command:
            raise CodexAppServerError("找不到 Codex CLI。请安装并确保 codex 命令位于服务进程 PATH 中。")
        self.transport = CodexAppServerTransport(self.command, cwd=self.ctx.project["directory"])
        self.transport.register_server_request_handler(self._server_request)
        self.transport.register_notification_handler(self._notification)
        try:
            await self.transport.start()
            await self._initialize()
            reusing_thread = bool(self.thread_id)
            await self._load_thread()
            if reusing_thread and isinstance(prompt, str):
                prompt = ("继续当前会话中尚未完成的任务。先检查现有成果，在已有工作上继续，避免重复已完成的操作。\n\n"
                          + prompt + self._final_message)
            await self._start_turn(prompt)
            try:
                turn = await self._wait_for_turn()
            except (CodexAppServerError, TimeoutError):
                # A CLI may exit while acknowledging our interrupt after a tool response.
                if not self._stop_tool_called and not self._recovery_error:
                    raise
                turn = {}
            if self._recovery_error:
                raise self._recovery_error
            self._capture_turn(turn)
            required_stop_tools = self.stop_tools.intersection(self.allowed_tools)
            if self._stop_tool_called:
                self.result.status = "completed"
                self.result.termination_reason = "stop_tool"
                self.result.text = self.result.text or self._stop_tool_result
            elif turn.get("status") != "completed":
                self.result.status = "incomplete"
                self.result.termination_reason = "codex_turn_failed" if turn.get("status") == "failed" else "codex_interrupted"
            elif required_stop_tools:
                self.result.status = "incomplete"
                self.result.termination_reason = "missing_stop_tool"
                required = "、".join(sorted(required_stop_tools))
                self.result.text = (self.result.text + "\n\n" if self.result.text else "") + f"本任务必须调用 {required} 提交结构化结果后才算完成。"
            else:
                self.result.status = "completed"
                self.result.termination_reason = "completed"
            if self.result.status != "completed" and not self.result.text:
                error = turn.get("error") or {}
                self.result.text = error.get("message") or "Codex CLI 本轮未完成。"
            self._record_usage(turn, status="completed" if self.result.status == "completed" else "failed")
            await self._before_finish()
            self._finish_journal()
            return self.result
        except asyncio.CancelledError:
            await self._interrupt_turn()
            raise
        except (CodexAppServerError, OSError, TimeoutError) as error:
            raise CodexAppServerError(f"Codex CLI 运行失败：{error}") from error
        finally:
            if self._interrupt_task:
                await asyncio.gather(self._interrupt_task, return_exceptions=True)
            if self._last_usage is not None and not self._usage_recorded:
                self._record_usage({"status": "failed"})
            if self.transport:
                await self.transport.close()

    def _restore_journal_state(self):
        tool_keys = set()
        usage_snapshots = {}
        recorded_usage = {}
        for event in self.journal.events:
            data = event["data"]
            key = data.get("key")
            if event["type"] == "tool.started" and isinstance(key, str) and key.startswith("codex:"):
                tool_keys.add(key)
            if event["type"] == "tool.completed":
                restore_state(self.ctx, data.get("state", {}))
                self.result.record_tool_receipt(data)
                if data.get("ok") and not data.get("uncertain") and data["call"]["name"] in self.stop_tools:
                    self._stop_tool_called, self._stop_tool_result = True, data["text"]
            elif event["type"] == "model.call":
                call = json.loads(json.dumps(event["data"]))
                self.result.model_calls.append(call)
                if isinstance(call.get("request_id"), str):
                    recorded_usage[call["request_id"]] = (event["seq"], call)
            elif event["type"] == "model.usage":
                turn_id = event["data"].get("turn_id")
                if isinstance(turn_id, str):
                    usage = event["data"].get("usage") or {}
                    usage_snapshots[turn_id] = (event["seq"], usage)
                    self._usage_by_turn_id[turn_id] = usage
        for turn_id, (usage_seq, usage) in usage_snapshots.items():
            request_id = f"codex-turn:{turn_id}"
            recorded = recorded_usage.get(request_id)
            if recorded is None or usage_seq > recorded[0]:
                status = recorded[1].get("status") if recorded else "interrupted"
                call = self._usage_call(usage, status or "interrupted", turn_id)
                if recorded:
                    recorded[1].update(call)
                else:
                    self.result.model_calls.append(call)
        self._tool_calls = len(tool_keys)
        self.result.steps = self._tool_calls
        for key in ("prompt_tokens", "completion_tokens"):
            self.result.usage[key] = sum(int(call.get(key, 0) or 0) for call in self.result.model_calls)
        self._publish_usage_snapshots()

    async def _initialize(self):
        await self.transport.request("initialize", {"clientInfo": {
            "name": "ruojing", "title": "若境", "version": "1.0.0"},
            "capabilities": {"experimentalApi": True}})
        await self.transport.notify("initialized")

    async def _load_thread(self):
        project_dir = str(Path(self.ctx.project["directory"]).resolve())
        if self.thread_id:
            response = await self.transport.request("thread/resume", {
                "threadId": self.thread_id,
                "cwd": project_dir,
                "sandbox": "read-only",
                "approvalPolicy": "never",
            }, timeout=60)
        else:
            response = await self.transport.request("thread/start", {
                "cwd": project_dir,
                "runtimeWorkspaceRoots": [project_dir],
                "sandbox": "read-only",
                "approvalPolicy": "never",
                "ephemeral": False,
                "developerInstructions": self.system,
                "dynamicTools": self._dynamic_tools(),
            }, timeout=60)
        thread = response.get("thread") if isinstance(response, dict) else None
        if not isinstance(thread, dict) or not isinstance(thread.get("id"), str):
            raise CodexAppServerError("Codex App Server 未返回有效的会话标识")
        self._thread = thread
        self.thread_id = thread["id"]
        if self.on_thread:
            self.on_thread(self.thread_id)

    def _dynamic_tools(self):
        specs = self.tools.specs(self.allowed_tools, guides=self.ctx.harness.tool_guides if self.ctx.harness else None,
                                 ctx=self.ctx)
        return [{"type": "function", "name": spec["function"]["name"],
                 "description": spec["function"]["description"],
                 "inputSchema": spec["function"]["parameters"]} for spec in specs]

    async def _start_turn(self, prompt: str | list[dict]):
        self._turn_done = asyncio.get_running_loop().create_future()
        response = await self.transport.request("turn/start", {
            "threadId": self.thread_id,
            "input": [{"type": "text", "text": prompt}] if isinstance(prompt, str) else prompt,
        }, timeout=60)
        turn = response.get("turn") if isinstance(response, dict) else None
        if not isinstance(turn, dict) or not isinstance(turn.get("id"), str):
            raise CodexAppServerError("Codex App Server 未返回有效的运行标识")
        self.turn_id = turn["id"]
        self._last_usage = self._usage_by_turn_id.get(self.turn_id)
        self._usage_recorded = False
        self._publish_usage_snapshots()

    async def _wait_for_turn(self):
        seconds = int((self.ctx.state.get("runtime_settings") or {}).get("max_task_seconds", 1800))
        failure = asyncio.create_task(self.transport.wait_closed())
        try:
            done, _ = await asyncio.wait(
                (self._turn_done, failure),
                timeout=max(1, seconds - (time.monotonic() - self._started)),
                return_when=asyncio.FIRST_COMPLETED,
            )
            if self._turn_done in done:
                return self._turn_done.result()
            if failure in done:
                failure.result()
            await self._interrupt_turn()
            raise TimeoutError("Codex CLI 超过单任务运行时长预算") from None
        finally:
            if not failure.done():
                failure.cancel()
            await asyncio.gather(failure, return_exceptions=True)

    async def _server_request(self, method, params):
        if method != "item/tool/call" or not isinstance(params, dict):
            raise CodexAppServerError(f"不支持 Codex App Server 请求：{method}")
        if not self.thread_id or params.get("threadId") != self.thread_id:
            return self._tool_response(False, "工具调用所属会话与当前任务不匹配。")
        name, call_id = params.get("tool"), params.get("callId")
        if not isinstance(name, str) or not name or not isinstance(call_id, str) or not call_id:
            return self._tool_response(False, "Codex 工具调用缺少名称或调用标识。")
        call_turn_id = params.get("turnId", self.turn_id)
        if not isinstance(call_turn_id, str) or not call_turn_id or (self.turn_id and call_turn_id != self.turn_id):
            return self._tool_response(False, "工具调用所属轮次与当前任务不匹配。")
        async with self._tool_lock:
            key = f"codex:{call_turn_id}:{call_id}"
            ok, output = await self._run_cli_tool(key, self.thread_id, call_id, name, params.get("arguments"))
            return self._tool_response(ok, output.text)

    def _interrupt_after_tool_response(self):
        asyncio.get_running_loop().call_soon(self._schedule_turn_interrupt)

    def _schedule_turn_interrupt(self):
        if self._interrupt_task is None or self._interrupt_task.done():
            self._interrupt_task = asyncio.create_task(self._interrupt_turn())

    def _call_context(self, call_id, key, name, approval_target=None):
        return replace(
            self.ctx, active_call_id=call_id, active_tool=name, active_call_key=key,
            approval_target=approval_target,
            deadline=asyncio.get_running_loop().time() + max(0, int((self.ctx.state.get("runtime_settings") or {}).get("max_task_seconds", 1800))
                                                               - (time.monotonic() - self._started)))

    def _record_tool_model_call(self, record):
        if any(call.get("request_id") == record.get("request_id") for call in self.result.model_calls):
            return
        self.result.model_calls.append(record)
        for key in ("prompt_tokens", "completion_tokens"):
            value = record.get(key)
            if type(value) is int and value >= 0:
                self.result.usage[key] += value
        if self.journal:
            self.journal.append("model.call", record)
        if self.ctx.report_usage:
            self.ctx.report_usage(self.result.usage, self.result.model_calls)

    async def _restore_resolved_calls(self):
        if not self.journal:
            return
        latest = {}
        originals = {}
        for event in self.journal.events:
            data = event["data"]
            key = data.get("key")
            if not isinstance(key, str) or not key.startswith("codex:"):
                continue
            if event["type"] in {"tool.started", "tool.approval_required", "tool.uncertain"}:
                originals[key] = event
            if event["type"].startswith("tool."):
                latest[key] = event
        for key, event in latest.items():
            if event["type"] != "tool.resolved":
                continue
            original = originals.get(key)
            call = (original or {}).get("data", {}).get("call") or {}
            name = call.get("name")
            arguments = call.get("arguments", "{}")
            call_id = call.get("id")
            decision = event["data"].get("decision")
            if not name or not call_id:
                raise JournalError("Codex 工具恢复记录缺少原始调用，已停止执行")
            if decision in {"retry", "reconnect"}:
                self.journal.append("tool.started", {"key": key, "call": call,
                    "approval_target": event["data"].get("approval_target")})
                call_ctx = self._call_context(call_id, key, name, event["data"].get("approval_target"))
                try:
                    ok, output = await self.tools.call(call_ctx, name, arguments, self.allowed_tools)
                except RecoveryRequired as error:
                    if self.journal and error.approval_target:
                        self.journal.append("tool.approval_required", {"key": key, "call": call,
                            "approval_target": error.approval_target, "message": str(error), "permission": error.permission})
                    raise
                if output.uncertain:
                    raise RecoveryRequired("工具执行结果未确认；请检查实际状态后继续。",
                                           self.journal.pending(self.tools) if self.journal else [])
                self._record_tool_result(key, call, ok, output)
                summary = output.text
            elif decision == "answer":
                summary = "用户回答：" + event["data"].get("value", "")
                self._record_tool_result(key, call, True, ToolOutput(summary))
            else:
                summary = "用户选择跳过此调用，未重放。请在允许的工具范围内继续。"
                self._record_tool_result(key, call, False,
                                         ToolOutput(summary, error_code="USER_SKIPPED"))
            self._final_message += (f"\n\n若境恢复了上次未确认的工具调用 {name}。调用结果如下，请据此继续，"
                                    f"不要重复同一操作。\n{summary[:4000]}")
            if decision in {"retry", "reconnect"} and ok and name in self.stop_tools:
                self._stop_tool_called = True
                self._stop_tool_result = summary

    @staticmethod
    def _tool_response(success, text):
        return {"success": bool(success), "contentItems": [{"type": "inputText", "text": str(text)[:12000]}]}

    async def _notification(self, method, params):
        if not isinstance(params, dict):
            return
        if params.get("threadId") != self.thread_id:
            return
        if method == "item/agentMessage/delta":
            if params.get("turnId") != self.turn_id:
                return
            text = params.get("delta")
            if isinstance(text, str):
                self.ctx.emit("agent.delta", {"text": text})
        elif method == "item/completed":
            if params.get("turnId") != self.turn_id:
                return
            item = params.get("item") or {}
            if item.get("type") == "agentMessage" and isinstance(item.get("text"), str):
                self._final_message = item["text"]
                self.ctx.emit("agent.message", {"text": item["text"]})
        elif method == "thread/tokenUsage/updated":
            turn_id = params.get("turnId")
            usage = (params.get("tokenUsage") or {}).get("last")
            if isinstance(turn_id, str) and isinstance(usage, dict):
                self._usage_by_turn_id[turn_id] = usage
                if self.journal:
                    self.journal.append("model.usage", {"turn_id": turn_id, "usage": usage})
                if turn_id == self.turn_id:
                    self._last_usage = usage
                self._publish_usage_snapshots()
        elif method == "turn/completed":
            turn = params.get("turn")
            if (isinstance(turn, dict) and turn.get("id") == self.turn_id
                    and self._turn_done and not self._turn_done.done()):
                self._turn_done.set_result(turn)

    async def _interrupt_turn(self):
        if not self.transport or not self.thread_id or not self.turn_id:
            return
        try:
            await asyncio.wait_for(self.transport.request("turn/interrupt", {
                "threadId": self.thread_id, "turnId": self.turn_id}), timeout=2)
        except (CodexAppServerError, TimeoutError, asyncio.TimeoutError):
            pass

    def _capture_turn(self, turn):
        items = turn.get("items") or []
        messages = [item.get("text", "") for item in items
                    if item.get("type") == "agentMessage" and isinstance(item.get("text"), str)]
        if messages:
            self.result.text = messages[-1]
        elif self._final_message:
            self.result.text = self._final_message

    def _record_usage(self, turn, *, status=None):
        turn_id = self.turn_id or "unknown"
        usage = self._usage_by_turn_id.get(turn_id) or self._last_usage or {}
        request_id = f"codex-turn:{turn_id}"
        call = self._usage_call(usage, status or ("completed" if turn.get("status") == "completed" else "failed"), turn_id)
        existing = next((item for item in self.result.model_calls if item.get("request_id") == request_id), None)
        if existing is None:
            self.result.model_calls.append(call)
        else:
            existing.update(call)
        for key in ("prompt_tokens", "completion_tokens"):
            self.result.usage[key] = sum(int(item.get(key, 0) or 0) for item in self.result.model_calls)
        if self.journal:
            self.journal.append("model.call", call)
        self._usage_recorded = True
        if self.ctx.report_usage:
            self.ctx.report_usage(self.result.usage, self.result.model_calls)

    def _usage_call(self, usage, status, turn_id):
        prompt = usage.get("inputTokens")
        completion = usage.get("outputTokens")
        return {"request_id": f"codex-turn:{turn_id}", "model": "Codex CLI",
                "connection": (self._thread or {}).get("modelProvider"),
                "purpose": "task", "role": self.role.id, "tier": None,
                "status": status,
                "prompt_tokens": prompt if type(prompt) is int and prompt >= 0 else None,
                "completion_tokens": completion if type(completion) is int and completion >= 0 else None,
                "cached_tokens": usage.get("cachedInputTokens"), "cache_creation_tokens": usage.get("cacheWriteInputTokens"),
                "elapsed_ms": round((time.monotonic() - self._started) * 1000),
                "source": "codex_app_server", "pricing": None}

    def _publish_usage_snapshots(self):
        calls = {item.get("request_id"): item for item in self.result.model_calls if item.get("request_id")}
        for turn_id, usage in self._usage_by_turn_id.items():
            request_id = f"codex-turn:{turn_id}"
            existing = calls.get(request_id)
            status = (existing.get("status") if existing and existing.get("status") in {"completed", "failed"}
                      else "in_progress" if turn_id == self.turn_id else "interrupted")
            call = self._usage_call(usage, status, turn_id)
            if existing:
                existing.update(call)
            else:
                calls[request_id] = call
        self.result.model_calls = list(calls.values())
        ordered_calls = list(calls.values())
        totals = {"prompt_tokens": 0, "completion_tokens": 0}
        for call in ordered_calls:
            for key in totals:
                totals[key] += int(call.get(key, 0) or 0)
        self.result.usage = totals
        if self.ctx.report_usage:
            self.ctx.report_usage(totals, ordered_calls)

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
        if self.ctx.report_usage:
            self.ctx.report_usage(self.result.usage, self.result.model_calls)

    def _finish_journal(self):
        if not self.journal:
            return
        self._checkpoint()
        self.journal.append("finished", {"result": asdict(self.result), "state": saved_state(self.ctx)})

    def _checkpoint(self):
        if not self.journal:
            return
        self.journal.append("checkpoint", {"messages": [], "execution": {"step": self._tool_calls + 1},
            "result": asdict(self.result), "state": saved_state(self.ctx), "summary": "",
            "checkpoint_index": None, "max_steps": self.max_steps, "allowed_tools": self.allowed_tools,
            "stop_tools": sorted(self.stop_tools)})


def codex_app_server_command() -> tuple[str, ...] | None:
    if os.name == "nt":
        node = shutil.which("node.exe") or shutil.which("node")
        npm_command = shutil.which("codex.cmd")
        if node and npm_command:
            script = Path(npm_command).parent / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"
            if script.is_file():
                return node, str(script), "app-server", "--stdio"
        executable = shutil.which("codex.exe")
        return (executable, "app-server", "--stdio") if executable else None
    executable = shutil.which("codex")
    return (executable, "app-server", "--stdio") if executable else None
