"""Run a Claude Code CLI session with tools bridged through RuoJing."""
import asyncio
import json
import os
import shutil
import subprocess
import time
import uuid
from dataclasses import asdict, replace
from pathlib import Path

from .agent import Agent, AgentResult
from .hooks import dispatch as dispatch_hook, remember_notes
from .rollout import RecoveryRequired, RunPaused, SessionJournal, restore_state, rollout_dir, saved_state
from .tools import ToolContext, ToolOutput


class ClaudeCodeError(RuntimeError):
    """A Claude Code CLI process or stream-protocol request failed."""


class ClaudeCodeAgent:
    def __init__(self, tools, ctx: ToolContext, role, *, system: str, max_steps: int,
                 stop_tools=frozenset(), session_id: str | None = None, on_session=None,
                 command: tuple[str, ...] | None = None, reopen: dict | None = None):
        self.tools = tools
        self.ctx = ctx
        self.role = role
        self.system = system
        self.max_steps = max_steps
        self.stop_tools = stop_tools
        self._initial_session_id = session_id
        self.session_id = session_id
        self.on_session = on_session
        settings = ctx.state.get("runtime_settings") or ctx.services.settings.section("agent")
        self.command = command or claude_code_command(settings.get("claude_code_command", ""))
        self.reopen = reopen
        self.scope = Agent(role, None, tools, ctx, system=system, max_steps=max_steps, stop_tools=stop_tools)
        self.allowed_tools = self.scope.allowed_tools
        self.result = AgentResult(text="", diagnostics={"runtime": "claude_code", "usage_available": False})
        self.journal = None
        self.process: asyncio.subprocess.Process | None = None
        self._reader_task = None
        self._stderr_task = None
        self._handler_tasks = set()
        self._turn_done = None
        self._controls = {}
        self._write_lock = asyncio.Lock()
        self._tool_lock = asyncio.Lock()
        self._tool_calls = 0
        self._tool_limit = max_steps
        self._started = 0.0
        self._stderr = ""
        self._closing = False
        self._message_id = "message"
        self._streamed = set()
        self._last_usage = None
        self._server_result = None
        self._recovery_error = None
        self._stop_tool_called = False
        self._stop_tool_result = ""
        self._final_message = ""
        self._interrupt_task = None

    async def run(self, prompt: str) -> AgentResult:
        if not self.command:
            raise ClaudeCodeError("找不到 Claude Code CLI。请安装并确保 claude 命令位于服务进程 PATH 中。")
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
                raise RecoveryRequired("中断时有 Claude Code 工具调用尚未确认，请核对后继续。", pending)
            self._restore_journal_state()
            self._tool_limit = self._tool_calls + self.max_steps
            self.ctx.record_permission = lambda record: self.journal.append("permission.decided", record)

        self.session_id = self.session_id or str(uuid.uuid4())
        self._turn_done = asyncio.get_running_loop().create_future()
        try:
            await self._start()
            await self._control({"subtype": "initialize", "sdkMcpServers": ["ruojing"]})
            await self._restore_resolved_calls()
            if self.on_session:
                self.on_session(self.session_id)
            if self._stop_tool_called:
                self.result.status = "completed"
                self.result.termination_reason = "stop_tool"
                self.result.text = self._stop_tool_result or self._final_message
                await self._before_finish()
                self.result.text = self.ctx.services.redact(self.result.text)
                self.ctx.emit("agent.message", {"text": self.result.text})
                self._finish_journal()
                return self.result
            await self._send({"type": "user", "message": {"role": "user", "content": self._prompt(prompt) + self._final_message}})
            message = await self._wait_for_result()
            self._capture_result(message)
            if self._recovery_error:
                self.result.status = "incomplete"
                self.result.termination_reason = "recovery_required"
                self._record_usage(message)
                raise self._recovery_error
            self._record_usage(message)
            await self._before_finish()
            self.result.text = self.ctx.services.redact(self.result.text)
            self.ctx.emit("agent.message", {"text": self.result.text})
            self._finish_journal()
            return self.result
        except asyncio.CancelledError:
            await self._interrupt_turn()
            raise
        except ClaudeCodeError:
            raise
        except (OSError, ValueError, TimeoutError) as error:
            raise ClaudeCodeError(f"Claude Code CLI 运行失败：{self.ctx.services.redact(str(error))}") from error
        finally:
            if self._interrupt_task:
                await asyncio.gather(self._interrupt_task, return_exceptions=True)
            await self._close()

    async def _start(self):
        args = [*self.command, "-p", "--input-format", "stream-json", "--output-format", "stream-json",
                "--verbose", "--include-partial-messages", "--permission-prompt-tool", "stdio",
                "--permission-prompts", "host", "--permission-mode", "manual", "--tools", "", "--strict-mcp-config",
                "--mcp-config", json.dumps({"mcpServers": {"ruojing": {"type": "sdk", "name": "ruojing"}}}),
                "--append-system-prompt", self.system + "\n\n只调用本会话提供的若境 MCP 工具，不要声称调用不可用的工具。",
                "--session-id" if not self._resuming_session() else "--resume", self.session_id]
        child_env = os.environ.copy()
        for key in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL"):
            child_env.pop(key, None)
        kwargs = {"stdin": asyncio.subprocess.PIPE, "stdout": asyncio.subprocess.PIPE,
                  "stderr": asyncio.subprocess.PIPE, "cwd": self.ctx.project["directory"],
                  "limit": 16 * 1024 * 1024, "env": child_env}
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        try:
            self.process = await asyncio.create_subprocess_exec(*args, **kwargs)
        except OSError as error:
            raise ClaudeCodeError("无法启动 Claude Code CLI") from error
        self._reader_task = asyncio.create_task(self._read_stdout())
        self._stderr_task = asyncio.create_task(self._drain_stderr())

    def _resuming_session(self):
        return bool(self._initial_session_id)

    def _prompt(self, prompt):
        sections = []
        if self._resuming_session():
            sections.append("继续当前 Claude Code 会话中尚未完成的任务。先检查当前工程状态，在已有成果上继续，避免重复已完成的操作。")
        if self.reopen:
            sections.append("# 恢复检查点\n" + json.dumps(self.reopen, ensure_ascii=False))
        sections.append("# 若境项目目录\n" + self.ctx.project["directory"])
        sections.append("# 本次任务\n" + prompt.strip())
        return "\n\n".join(sections)

    async def _send(self, message):
        process = self.process
        if not process or process.returncode is not None or not process.stdin:
            raise ClaudeCodeError("Claude Code CLI 已停止")
        payload = (json.dumps(message, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")
        try:
            async with self._write_lock:
                process.stdin.write(payload)
                await process.stdin.drain()
        except (BrokenPipeError, ConnectionResetError, OSError) as error:
            raise ClaudeCodeError("Claude Code CLI 输入流已关闭") from error

    async def _control(self, request, *, timeout=30):
        request_id = f"ruojing-{uuid.uuid4()}"
        future = asyncio.get_running_loop().create_future()
        self._controls[request_id] = future
        try:
            await self._send({"type": "control_request", "request_id": request_id, "request": request})
            response = await asyncio.wait_for(future, timeout=timeout)
        finally:
            self._controls.pop(request_id, None)
        if response.get("subtype") == "error":
            raise ClaudeCodeError(str(response.get("error") or "Claude Code CLI 拒绝了控制请求"))
        return response.get("response") if isinstance(response.get("response"), dict) else {}

    async def _read_stdout(self):
        assert self.process and self.process.stdout
        try:
            while line := await self.process.stdout.readline():
                try:
                    message = json.loads(line.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    raise ClaudeCodeError("Claude Code CLI 返回了无效的 stream-json 消息")
                if isinstance(message, dict):
                    self._dispatch(message)
            if not self._closing and self._turn_done and not self._turn_done.done():
                raise ClaudeCodeError(self._process_failure())
        except asyncio.CancelledError:
            raise
        except Exception as error:
            if self._turn_done and not self._turn_done.done():
                self._turn_done.set_exception(error if isinstance(error, ClaudeCodeError) else ClaudeCodeError(str(error)))

    async def _drain_stderr(self):
        assert self.process and self.process.stderr
        try:
            while chunk := await self.process.stderr.read(4096):
                self._stderr = (self._stderr + chunk.decode("utf-8", errors="replace"))[-8000:]
        except asyncio.CancelledError:
            raise

    def _dispatch(self, message):
        kind = message.get("type")
        if kind == "control_response":
            response = message.get("response")
            if isinstance(response, dict):
                future = self._controls.get(str(response.get("request_id")))
                if future and not future.done():
                    future.set_result(response)
        elif kind == "control_request":
            task = asyncio.create_task(self._answer_control(message))
            self._handler_tasks.add(task)
            task.add_done_callback(self._handler_tasks.discard)
        elif kind == "system":
            session_id = message.get("session_id")
            if isinstance(session_id, str) and session_id and session_id != self.session_id:
                self.session_id = session_id
                if self.on_session:
                    self.on_session(session_id)
        elif kind == "stream_event":
            event = message.get("event")
            if isinstance(event, dict):
                self._stream_event(event)
        elif kind == "assistant":
            assistant = message.get("message")
            if isinstance(assistant, dict):
                self._assistant(assistant)
        elif kind == "result":
            if self._turn_done and not self._turn_done.done():
                self._turn_done.set_result(message)

    def _stream_event(self, event):
        if event.get("type") == "message_start":
            message = event.get("message")
            self._message_id = str(message.get("id") if isinstance(message, dict) else "message")
            return
        index = event.get("index")
        key = f"{self._message_id}:{index}"
        if event.get("type") == "content_block_delta":
            delta = event.get("delta")
            if not isinstance(delta, dict):
                return
            if delta.get("type") == "text_delta" and isinstance(delta.get("text"), str):
                self._streamed.add(key)
                self.result.text += delta["text"]
                self.ctx.emit("agent.delta", {"text": delta["text"]})
            elif delta.get("type") == "thinking_delta" and isinstance(delta.get("thinking"), str):
                self.ctx.emit("agent.thinking", {"text": delta["thinking"]})

    def _assistant(self, message):
        self._last_usage = message.get("usage") if isinstance(message.get("usage"), dict) else self._last_usage
        message_id = str(message.get("id") or self._message_id)
        for index, block in enumerate(message.get("content") or []):
            if not isinstance(block, dict):
                continue
            key = f"{message_id}:{index}"
            if block.get("type") == "text" and isinstance(block.get("text"), str) and key not in self._streamed:
                self.result.text += block["text"]
                self.ctx.emit("agent.delta", {"text": block["text"]})
            elif block.get("type") == "tool_use":
                name = block.get("name")
                call_id = block.get("id")
                if isinstance(name, str) and isinstance(call_id, str):
                    self.ctx.progress(f"Claude Code 正在调用 {name}", tool="Claude Code")

    async def _answer_control(self, message):
        request_id = message.get("request_id")
        request = message.get("request")
        if not isinstance(request_id, str) or not isinstance(request, dict):
            return
        try:
            response = await self._control_request(request)
            packet = {"subtype": "success", "request_id": request_id, "response": response}
        except Exception as error:
            packet = {"subtype": "error", "request_id": request_id,
                      "error": self.ctx.services.redact(str(error)) or type(error).__name__}
        try:
            await self._send({"type": "control_response", "response": packet})
        except ClaudeCodeError:
            pass

    async def _control_request(self, request):
        subtype = request.get("subtype")
        if subtype == "mcp_message":
            response = await self._mcp_message(request.get("message"))
            return {"mcp_response": response}
        if subtype == "can_use_tool":
            server = request.get("mcp_server")
            if isinstance(server, dict) and server.get("name") == "ruojing":
                return {"behavior": "allow", "updatedInput": request.get("input") or {}}
            return {"behavior": "deny", "message": "若境只允许调用已授权的若境工具。"}
        if subtype == "interrupt":
            return {}
        return {}

    async def _mcp_message(self, message):
        if not isinstance(message, dict):
            return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "无效的 MCP 请求"}}
        request_id = message.get("id")
        if request_id is None:
            return {"jsonrpc": "2.0", "id": 0, "result": {}}
        method = message.get("method")
        params = message.get("params") if isinstance(message.get("params"), dict) else {}
        if method == "initialize":
            return {"jsonrpc": "2.0", "id": request_id, "result": {
                "protocolVersion": params.get("protocolVersion", "2025-06-18"),
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "ruojing", "version": "1"}}}
        if method == "ping":
            return {"jsonrpc": "2.0", "id": request_id, "result": {}}
        if method == "tools/list":
            specs = self.tools.specs(self.allowed_tools,
                                     guides=self.ctx.harness.tool_guides if self.ctx.harness else None, ctx=self.ctx)
            tools = [{"name": spec["function"]["name"], "description": spec["function"].get("description", ""),
                      "inputSchema": spec["function"].get("parameters", {"type": "object"}),
                      "_meta": {"anthropic/alwaysLoad": True}} for spec in specs]
            return {"jsonrpc": "2.0", "id": request_id, "result": {"tools": tools}}
        if method == "tools/call":
            meta = params.get("_meta") if isinstance(params.get("_meta"), dict) else {}
            call_id = meta.get("claudecode/toolUseId")
            if not isinstance(call_id, str) or not call_id:
                call_id = f"claude:{request_id}"
            async with self._tool_lock:
                ok, output = await self._call_tool(call_id, params.get("name"), params.get("arguments") or {})
            return {"jsonrpc": "2.0", "id": request_id,
                    "result": {"content": [{"type": "text", "text": output.text}], "isError": not ok}}
        if method in {"resources/list", "prompts/list"}:
            key = "resources" if method == "resources/list" else "prompts"
            return {"jsonrpc": "2.0", "id": request_id, "result": {key: []}}
        return {"jsonrpc": "2.0", "id": request_id,
                "error": {"code": -32601, "message": f"不支持的 MCP 方法：{method}"}}

    async def _call_tool(self, call_id, name, arguments):
        if not isinstance(name, str):
            return False, ToolOutput("Claude Code 工具调用缺少名称。", error_code="INVALID_ARGUMENTS")
        if self._recovery_error:
            return False, ToolOutput("若境已暂停此任务，请等待核对或恢复后再继续调用工具。", error_code="RUN_PAUSED")
        if self._stop_tool_called:
            return False, ToolOutput("结构化结果已提交，本任务已停止。", error_code="RUN_STOPPED")
        self._tool_calls += 1
        self.result.steps += 1
        key = f"claude_code:{self.session_id}:{call_id}"
        if self._tool_calls > self._tool_limit:
            self._recovery_error = RecoveryRequired("Claude Code 已达到本任务工具调用步数上限。")
            self._interrupt_after_tool_response()
            return False, ToolOutput("已达到若境的工具调用步数上限，请结束并总结当前成果。", error_code="STEP_LIMIT")
        recorded = self.journal.tool_record(key) if self.journal else None
        if recorded and recorded["type"] == "tool.completed" and not recorded["data"].get("uncertain"):
            data = recorded["data"]
            return data["ok"], ToolOutput(data["text"], artifacts=data.get("artifacts", []),
                                           error_code=data.get("error_code"))
        if recorded and self.journal.unresolved(recorded) and not self.tools.replay_safe(name):
            self._recovery_error = RecoveryRequired("Claude Code 工具调用执行状态尚未核对。",
                                                    self.journal.pending(self.tools))
            self._interrupt_after_tool_response()
            return False, ToolOutput(str(self._recovery_error), error_code="RECOVERY_REQUIRED", uncertain=True)
        arguments_text = arguments if isinstance(arguments, str) else json.dumps(arguments, ensure_ascii=False)
        if self.journal:
            self.journal.append("tool.started", {"key": key, "call": {"id": call_id, "name": name,
                "arguments": arguments_text}, "approval_target": None})
        self.ctx.emit("tool.started", {"call_id": call_id, "tool": name,
                                       "arguments": self.ctx.services.redact(arguments_text)[:2000]})
        call_ctx = self._call_context(call_id, key, name)
        try:
            ok, output = await self.tools.call(call_ctx, name, arguments, self.allowed_tools)
        except (RunPaused, RecoveryRequired) as error:
            if isinstance(error, RunPaused) and self.journal and self.tools.replay_safe(name):
                self.journal.append("tool.deferred", {"key": key,
                    "call": {"id": call_id, "name": name, "arguments": arguments_text}, "reason": error.reason})
            if self.journal and error.approval_target:
                self.journal.append("tool.approval_required", {"key": key,
                    "call": {"id": call_id, "name": name, "arguments": arguments_text},
                    "approval_target": error.approval_target, "message": str(error), "permission": error.permission})
            self._recovery_error = error
            if self.journal and not error.pending:
                error.pending = self.journal.pending(self.tools)
            self._interrupt_after_tool_response()
            return False, ToolOutput(str(error), error_code="RECOVERY_REQUIRED")
        except asyncio.CancelledError:
            raise
        except Exception as error:
            output = ToolOutput(f"工具运行失败：{type(error).__name__}: {error}", error_code="EXECUTION_FAILED")
            ok = False
        self._record_tool_result(key, call_id, name, arguments_text, ok, output)
        if output.uncertain:
            self._recovery_error = RecoveryRequired("工具执行结果未确认；请检查实际状态后继续。",
                                                    self.journal.pending(self.tools) if self.journal else [])
            self._interrupt_after_tool_response()
        elif ok and name in self.stop_tools:
            self._stop_tool_called = True
            self._stop_tool_result = output.text
            self._interrupt_after_tool_response()
        return ok, output

    def _call_context(self, call_id, key, name, approval_target=None):
        remaining = int((self.ctx.state.get("runtime_settings") or {}).get("max_task_seconds", 1800))
        return replace(self.ctx, active_call_id=call_id, active_tool=name, active_call_key=key,
                       approval_target=approval_target,
                       deadline=asyncio.get_running_loop().time() + max(0, remaining - (time.monotonic() - self._started)))

    def _record_tool_result(self, key, call_id, name, arguments, ok, output):
        if self.journal:
            self.journal.append("tool.completed", {"key": key,
                "call": {"id": call_id, "name": name, "arguments": arguments}, "ok": ok, "text": output.text,
                "artifacts": output.artifacts, "usage": output.usage, "timed_out": output.timed_out,
                "error_code": output.error_code, "error_category": output.error_category,
                "elapsed_ms": output.elapsed_ms, "uncertain": output.uncertain,
                "state": saved_state(self.ctx), **({"receipt": output.receipt} if output.receipt is not None else {})})
        self.ctx.emit("tool.completed", {"call_id": call_id, "tool": name, "ok": ok,
            "output": output.text[:4000], "artifacts": output.artifacts, "timed_out": output.timed_out,
            "uncertain": output.uncertain, "error_code": output.error_code, "error_category": output.error_category,
            "elapsed_ms": output.elapsed_ms, "usage": output.usage})

    def _interrupt_after_tool_response(self):
        loop = asyncio.get_running_loop()
        loop.call_soon(self._schedule_interrupt)

    def _schedule_interrupt(self):
        if self._interrupt_task is None or self._interrupt_task.done():
            self._interrupt_task = asyncio.create_task(self._interrupt_turn())

    async def _interrupt_turn(self):
        if not self.process or self.process.returncode is not None:
            return
        try:
            await self._control({"subtype": "interrupt"}, timeout=3)
        except (ClaudeCodeError, asyncio.TimeoutError, OSError):
            pass

    async def _wait_for_result(self):
        assert self._turn_done
        seconds = int((self.ctx.state.get("runtime_settings") or {}).get("max_task_seconds", 1800))
        process_wait = asyncio.create_task(self.process.wait())
        try:
            remaining = max(1, seconds - (time.monotonic() - self._started))
            done, _ = await asyncio.wait((self._turn_done, process_wait), timeout=remaining,
                                         return_when=asyncio.FIRST_COMPLETED)
            if self._turn_done in done:
                return self._turn_done.result()
            if process_wait in done:
                raise ClaudeCodeError(self._process_failure())
            await self._interrupt_turn()
            raise TimeoutError("Claude Code CLI 超过若境单任务运行时长预算")
        finally:
            if not process_wait.done():
                process_wait.cancel()
            await asyncio.gather(process_wait, return_exceptions=True)

    async def _restore_resolved_calls(self):
        if not self.journal:
            return
        latest = {}
        originals = {}
        for event in self.journal.events:
            data = event["data"]
            key = data.get("key")
            if not isinstance(key, str) or not key.startswith("claude_code:"):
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
                raise ClaudeCodeError("Claude Code 工具恢复记录缺少原始调用，已停止执行")
            if decision in {"retry", "reconnect"}:
                approval_target = event["data"].get("approval_target")
                if self.journal:
                    self.journal.append("tool.started", {"key": key, "call": call,
                                                          "approval_target": approval_target})
                call_ctx = self._call_context(call_id, key, name, approval_target)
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
                self._record_tool_result(key, call_id, name, arguments, ok, output)
                summary = output.text
            elif decision == "answer":
                summary = "用户回答：" + str(event["data"].get("value") or "")
                self._record_tool_result(key, call_id, name, arguments, True, ToolOutput(summary))
            else:
                summary = "用户选择跳过此调用，未重放。请在允许的工具范围内继续。"
                self._record_tool_result(key, call_id, name, arguments, False,
                                         ToolOutput(summary, error_code="USER_SKIPPED"))
            self._final_message += (f"\n\n若境恢复了上次未确认的工具调用 {name}。调用结果如下，请据此继续，"
                                    f"不要重复同一操作。\n{summary[:4000]}")
            if decision in {"retry", "reconnect"} and ok and name in self.stop_tools:
                self._stop_tool_called = True
                self._stop_tool_result = summary

    def _capture_result(self, message):
        self._server_result = message
        final = message.get("result")
        if isinstance(final, str) and final and not self.result.text:
            self.result.text = final
        if self._stop_tool_called:
            self.result.status = "completed"
            self.result.termination_reason = "stop_tool"
            if not self.result.text:
                self.result.text = self._stop_tool_result
        elif message.get("is_error") is True or message.get("subtype") not in {None, "success"}:
            self.result.status = "failed"
            self.result.termination_reason = "claude_code_error"
            if not self.result.text:
                errors = message.get("errors")
                self.result.text = "\n".join(str(item) for item in errors) if isinstance(errors, list) else "Claude Code CLI 本轮运行失败。"
        elif not self.result.text.strip():
            self.result.status = "incomplete"
            self.result.termination_reason = "empty_response"
        elif self.stop_tools.intersection(self.allowed_tools):
            required = "、".join(sorted(self.stop_tools.intersection(self.allowed_tools)))
            self.result.status = "incomplete"
            self.result.termination_reason = "missing_stop_tool"
            self.result.text += f"\n\n本任务必须调用 {required} 提交结构化结果后才算完成。"
        else:
            self.result.status = "completed"
            self.result.termination_reason = "completed"

    def _record_usage(self, message):
        usage = message.get("usage") if isinstance(message.get("usage"), dict) else self._last_usage
        if not isinstance(usage, dict):
            return
        prompt_tokens = _token(usage.get("input_tokens"))
        cached = _token(usage.get("cache_read_input_tokens"))
        cache_creation = _token(usage.get("cache_creation_input_tokens"))
        completion = _token(usage.get("output_tokens"))
        if prompt_tokens is None and completion is None:
            return
        prompt_total = (prompt_tokens or 0) + (cached or 0) + (cache_creation or 0)
        self.result.usage.update(prompt_tokens=prompt_total, completion_tokens=completion or 0)
        self.result.diagnostics["usage_available"] = True
        models = message.get("modelUsage")
        model_names = list(models) if isinstance(models, dict) else []
        record = {"request_id": f"claude-turn:{self.session_id}:{sum(call.get('source') == 'claude_code_cli' for call in self.result.model_calls)}",
                  "model": model_names[0] if len(model_names) == 1 else "Claude Code CLI",
                  "connection": "claude-code-cli", "purpose": "task", "role": self.role.id, "tier": None,
                  "status": "completed" if self.result.status == "completed" else "failed",
                  "prompt_tokens": prompt_total, "completion_tokens": completion or 0,
                  "cached_tokens": cached, "cache_creation_tokens": cache_creation,
                  "elapsed_ms": round((time.monotonic() - self._started) * 1000),
                  "source": "claude_code_cli", "pricing": None}
        self.result.model_calls.append(record)
        if self.journal:
            self.journal.append("model.call", record)
        if self.ctx.report_usage:
            self.ctx.report_usage(self.result.usage, self.result.model_calls)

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

    def _restore_journal_state(self):
        tool_keys = set()
        for event in self.journal.events:
            data = event["data"]
            key = data.get("key")
            if event["type"] == "tool.started" and isinstance(key, str) and key.startswith("claude_code:"):
                tool_keys.add(key)
            if event["type"] == "tool.completed" and data.get("state"):
                restore_state(self.ctx, data["state"])
            elif event["type"] == "model.call":
                self.result.model_calls.append(json.loads(json.dumps(data)))
        self._tool_calls = len(tool_keys)
        for call in self.result.model_calls:
            for key in ("prompt_tokens", "completion_tokens"):
                self.result.usage[key] += int(call.get(key, 0) or 0)

    def _finish_journal(self):
        if not self.journal:
            return
        self.journal.append("checkpoint", {"messages": [], "execution": {"step": self._tool_calls + 1},
            "result": asdict(self.result), "state": saved_state(self.ctx), "summary": "",
            "checkpoint_index": None, "max_steps": self.max_steps, "allowed_tools": self.allowed_tools,
            "stop_tools": sorted(self.stop_tools)})
        self.journal.append("finished", {"result": asdict(self.result), "state": saved_state(self.ctx)})

    async def _close(self):
        self._closing = True
        process = self.process
        if process and process.returncode is None:
            if process.stdin:
                process.stdin.close()
            try:
                await asyncio.wait_for(process.wait(), timeout=1)
            except asyncio.TimeoutError:
                process.terminate()
                try:
                    await asyncio.wait_for(process.wait(), timeout=2)
                except asyncio.TimeoutError:
                    process.kill()
                    await process.wait()
        for future in self._controls.values():
            if not future.done():
                future.cancel()
        self._controls.clear()
        current = asyncio.current_task()
        tasks = [self._reader_task, self._stderr_task, *self._handler_tasks]
        for task in tasks:
            if task and task is not current and not task.done():
                task.cancel()
        await asyncio.gather(*(task for task in tasks if task and task is not current), return_exceptions=True)

    def _process_failure(self):
        detail = self.ctx.services.redact(self._stderr.strip())[-4000:]
        status = self.process.returncode if self.process else "unknown"
        return f"Claude Code CLI 已退出（代码 {status}）" + (f"：{detail}" if detail else "")


def _token(value):
    return value if type(value) is int and value >= 0 else None


def claude_code_command(configured: str = "") -> tuple[str, ...] | None:
    if configured:
        found = shutil.which(configured) or configured
        path = Path(found).expanduser()
        if not path.is_file():
            return None
        native = _windows_cli_executable(path) if os.name == "nt" else path
        return (str(native),) if native and native.is_file() else None
    if os.name == "nt":
        executable = shutil.which("claude.exe")
        if executable:
            return (executable,)
        shim = shutil.which("claude.cmd")
        if shim:
            native = _windows_cli_executable(Path(shim))
            if native and native.is_file():
                return (str(native),)
    executable = shutil.which("claude")
    return (executable,) if executable else None


def _windows_cli_executable(path: Path) -> Path | None:
    if path.suffix.lower() == ".exe":
        return path
    native = path.parent / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
    return native if native.is_file() else None
