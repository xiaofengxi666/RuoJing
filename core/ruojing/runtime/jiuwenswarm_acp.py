"""Single-task JiuwenSwarm integration over the ACP stdio protocol."""
import asyncio
import json
import os
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from .adapters import AgentRuntimeError
from .agent import AgentResult
from .codex_app_server import CodexAppServerError, CodexAppServerRpcError, CodexAppServerTransport


class JiuwenSwarmAcpError(AgentRuntimeError):
    """A JiuwenSwarm ACP process or request failed."""


class JiuwenSwarmAcpTransport(CodexAppServerTransport):
    """ACP request helpers over the existing JSON-RPC stdio process transport."""

    async def initialize(self):
        return await self.request("initialize", {
            "protocolVersion": 1,
            "clientInfo": {"name": "ruojing", "title": "若境", "version": "1.0.0"},
            "clientCapabilities": {},
        }, timeout=30)

    async def new_session(self, cwd: str):
        response = await self.request("session/new", {
            "cwd": cwd,
            "mcpServers": [],
        }, timeout=60)
        session_id = response.get("sessionId", response.get("session_id")) if isinstance(response, dict) else None
        if not isinstance(session_id, str) or not session_id.strip():
            raise JiuwenSwarmAcpError("JiuwenSwarm ACP 未返回有效的会话标识")
        return session_id.strip()

    async def load_session(self, session_id: str, cwd: str):
        response = await self.request("session/load", {
            "sessionId": session_id,
            "cwd": cwd,
            "mcpServers": [],
        }, timeout=60)
        loaded = response.get("sessionId", response.get("session_id")) if isinstance(response, dict) else None
        return loaded.strip() if isinstance(loaded, str) and loaded.strip() else session_id

    async def set_config_option(self, session_id: str, config_id: str, value: str):
        return await self.request("session/set_config_option", {
            "sessionId": session_id,
            "configId": config_id,
            "value": value,
        }, timeout=15)

    async def prompt(self, session_id: str, text: str, *, timeout: float):
        return await self.request("session/prompt", {
            "sessionId": session_id,
            "prompt": [{"type": "text", "text": text}],
        }, timeout=timeout)

    async def cancel_session(self, session_id: str):
        return await self.request("session/cancel", {"sessionId": session_id}, timeout=3)


class JiuwenSwarmAcpAgent:
    def __init__(self, ctx, *, system: str, max_steps: int, reopen: dict | None = None,
                 command: tuple[str, ...] | None = None, gateway_url: str | None = None):
        self.ctx = ctx
        self.system = system
        self.max_steps = max_steps
        self.reopen = reopen
        settings = ctx.state.get("runtime_settings") or ctx.services.settings.section("agent")
        self.gateway_url = gateway_url or settings.get("jiuwenswarm_gateway_url", "ws://127.0.0.1:19001/acp")
        self.command = _acp_command(command, settings.get("jiuwenswarm_acp_command", ""), self.gateway_url)
        self.transport: JiuwenSwarmAcpTransport | None = None
        self.session_id: str | None = None
        self.result = AgentResult(text="", diagnostics={"runtime": "jiuwenswarm", "usage_available": False,
                                                            "workspace_binding": "gateway_dependent"})
        self._message_parts: list[str] = []
        self._tool_names: dict[str, str] = {}
        self._finished_tools: set[str] = set()
        self._limit_reached = False
        self._cancel_task: asyncio.Task | None = None

    async def run(self, prompt: str) -> AgentResult:
        if not _valid_gateway_url(self.gateway_url):
            raise JiuwenSwarmAcpError("JiuwenSwarm Gateway URL 必须是有效的 ws:// 或 wss:// 地址。")
        if not self.command:
            raise JiuwenSwarmAcpError(
                "找不到 JiuwenSwarm ACP 命令。请安装 jiuwenswarm-acp 或 agent-gateway-acp，"
                "或在设置中填写可执行文件路径。"
            )
        project_dir = str(Path(self.ctx.project["directory"]).resolve())
        self.transport = JiuwenSwarmAcpTransport(self.command, cwd=project_dir)
        self.transport.register_server_request_handler(self._server_request)
        self.transport.register_notification_handler(self._notification)
        try:
            await self.transport.start()
            init_result = await self.transport.initialize()
            agent_caps = init_result.get("agentCapabilities") if isinstance(init_result, dict) else {}
            agent_caps = agent_caps if isinstance(agent_caps, dict) else {}
            resumed = False
            prior_session_id = (self.reopen or {}).get("session_id") or (self.reopen or {}).get("previous_session_id")
            if isinstance(prior_session_id, str) and prior_session_id.strip() and agent_caps.get("loadSession"):
                try:
                    self.session_id = await self.transport.load_session(prior_session_id.strip(), project_dir)
                    resumed = True
                except CodexAppServerRpcError as error:
                    if error.code != -32601:
                        raise
            if not resumed:
                self.session_id = await self.transport.new_session(project_dir)
            self.result.diagnostics["session_id"] = self.session_id
            self.result.diagnostics["session_resumed"] = resumed
            await self._sync_config_options()
            self.ctx.emit("log", {"level": "info", "message":
                "已恢复 JiuwenSwarm ACP 既有会话。" if resumed else "已连接 JiuwenSwarm ACP 并创建新会话。"})
            response = await self.transport.prompt(
                self.session_id,
                self._prompt_text(prompt),
                timeout=self._task_timeout(),
            )
            await self.transport.drain_notifications()
            if self._cancel_task:
                await asyncio.gather(self._cancel_task, return_exceptions=True)
            stop_reason = response.get("stopReason") if isinstance(response, dict) else None
            self.result.text = "".join(self._message_parts).strip()
            if self._limit_reached:
                self.result.status = "incomplete"
                self.result.termination_reason = "max_steps"
            elif stop_reason == "end_turn" and self.result.text:
                self.result.status = "completed"
                self.result.termination_reason = "completed"
            elif stop_reason == "end_turn":
                self.result.status = "incomplete"
                self.result.termination_reason = "empty_response"
                self.result.text = "JiuwenSwarm ACP 未返回可识别的文本消息。"
            elif stop_reason == "cancelled":
                self.result.status = "incomplete"
                self.result.termination_reason = "cancelled"
            else:
                self.result.status = "incomplete"
                self.result.termination_reason = f"jiuwenswarm_{stop_reason or 'unknown_stop_reason'}"
            self.ctx.emit("agent.message", {"text": self.result.text})
            return self.result
        except asyncio.CancelledError:
            await self._cancel()
            raise
        except TimeoutError as error:
            await self._cancel()
            raise JiuwenSwarmAcpError(f"JiuwenSwarm ACP 超过单任务运行时长预算：{error}") from error
        except (CodexAppServerError, OSError, ValueError) as error:
            detail = str(error).replace("Codex App Server", "JiuwenSwarm ACP")
            raise JiuwenSwarmAcpError(f"JiuwenSwarm ACP 运行失败：{detail}") from error
        finally:
            if self.transport:
                await self.transport.close()

    def _prompt_text(self, prompt: str) -> str:
        parts = [
            f"# 若境项目目录提示\n{self.ctx.project['directory']}",
            "# ACP 运行约束\n"
            "本次会话只提供 JiuwenSwarm Gateway 当前配置的工具。若境提示中提到的工具没有出现在本会话能力中，"
            "不要调用或声称调用它们；使用实际可用的 Gateway 工具完成任务，并如实说明未能执行的检查。\n"
            "ACP cwd 指向上述目录，但 Gateway 是否将工具工作区绑定到该路径取决于其版本与配置。"
            "先核对工具实际访问的工作区；无法访问若境项目目录时应停止并报告。",
            "# 若境任务指引\n" + self.system.strip(),
            f"# 本次任务\n尽量在不超过 {self.max_steps} 次工具调用的预算内完成并总结。\n\n{prompt.strip()}",
        ]
        if self.reopen:
            previous = str(self.reopen.get("previous_result") or "").strip()
            artifacts = self.reopen.get("artifacts") or []
            changes = self.reopen.get("changes") or []
            parts.append(
                "# 恢复检查点\n"
                "JiuwenSwarm ACP 不支持加载先前会话。本次是新会话，请先检查工程当前状态，"
                "在现有文件和产物上继续，避免重复已完成的工作。\n"
                f"上次回复摘要：{previous[:4000] or '无'}\n"
                f"已登记产物：{', '.join(str(item) for item in artifacts[:30]) or '无'}\n"
                f"已登记变更：{', '.join(str(item.get('path', '')) for item in changes[:30] if isinstance(item, dict)) or '无'}"
            )
        return "\n\n".join(parts)

    def _task_timeout(self) -> float:
        settings = self.ctx.state.get("runtime_settings") or {}
        return max(1, int(settings.get("max_task_seconds", 1800)))

    async def _cancel(self):
        current = asyncio.current_task()
        if self._cancel_task and self._cancel_task is not current:
            await asyncio.gather(self._cancel_task, return_exceptions=True)
            return
        if not self.transport or not self.session_id:
            return
        try:
            await self.transport.cancel_session(self.session_id)
        except (CodexAppServerError, OSError, TimeoutError, asyncio.TimeoutError):
            pass

    async def _sync_config_options(self):
        if not self.transport or not self.session_id:
            return
        settings = self.ctx.state.get("runtime_settings") or {}
        options: dict[str, str] = {}
        if isinstance(self.ctx.state.get("acp_config_options"), dict):
            for k, v in self.ctx.state["acp_config_options"].items():
                if isinstance(k, str) and k.strip() and isinstance(v, str) and v.strip():
                    options[k.strip()] = v.strip()
        if isinstance(settings.get("acp_model"), str) and settings["acp_model"].strip():
            options.setdefault("model", settings["acp_model"].strip())
        if isinstance(settings.get("acp_reasoning_effort"), str) and settings["acp_reasoning_effort"].strip():
            options.setdefault("reasoning_effort", settings["acp_reasoning_effort"].strip())
        applied = {}
        for config_id, value in options.items():
            try:
                await self.transport.set_config_option(self.session_id, config_id, value)
                applied[config_id] = value
            except CodexAppServerRpcError as error:
                if error.code == -32601:
                    break
                self.ctx.emit("log", {"level": "warning", "message": f"ACP 配置项 {config_id} 同步失败：{error}"})
        if applied:
            self.result.diagnostics["config_options"] = applied

    async def _server_request(self, method, params):
        if method == "session/request_permission":
            options = params.get("options") if isinstance(params, dict) else []
            handler = self.ctx.state.get("acp_permission_handler")
            if callable(handler):
                decision = handler(params)
                if asyncio.iscoroutine(decision):
                    decision = await decision
                if isinstance(decision, str):
                    matched = next((opt for opt in options if isinstance(opt, dict)
                                    and (opt.get("optionId") == decision or opt.get("kind") == decision)
                                    and isinstance(opt.get("optionId"), str)), None)
                    if matched:
                        self.ctx.emit("acp.permission", {"option_id": matched["optionId"], "kind": matched.get("kind")})
                        return {"outcome": {"outcome": "selected", "optionId": matched["optionId"]}}
                elif isinstance(decision, dict) and "outcome" in decision:
                    return decision
            reject = next((option for option in options if isinstance(option, dict)
                           and option.get("kind") == "reject_once"
                           and isinstance(option.get("optionId"), str)), None)
            if reject:
                return {"outcome": {"outcome": "selected", "optionId": reject["optionId"]}}
            return {"outcome": {"outcome": "cancelled"}}
        raise CodexAppServerRpcError(-32601, f"ACP client method is not supported: {method}")

    def _notification(self, method, params):
        if method != "session/update" or not isinstance(params, dict):
            return
        if self.session_id and params.get("sessionId") != self.session_id:
            return
        update = params.get("update")
        if not isinstance(update, dict):
            return
        kind = update.get("sessionUpdate")
        if kind == "agent_message_chunk":
            content = update.get("content")
            text = content.get("text") if isinstance(content, dict) and content.get("type") == "text" else None
            if isinstance(text, str) and text:
                self._message_parts.append(text)
                self.ctx.emit("agent.delta", {"text": text})
        elif kind in {"tool_call", "tool_call_update"}:
            self._tool_update(update)

    def _tool_text(self, value, limit):
        if value is None:
            return ""
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        return self.ctx.services.redact(text)[:limit]

    def _tool_update(self, update):
        call = update.get("toolCall")
        call = call if isinstance(call, dict) else {}
        call_id = update.get("toolCallId") or call.get("id") or update.get("id")
        if not isinstance(call_id, str) or not call_id or call_id in self._finished_tools:
            return
        title = update.get("title")
        name = update.get("toolName") or call.get("name") or self._tool_names.get(call_id) or title or "JiuwenSwarm"
        name = self._tool_text(name, 300)
        if update["sessionUpdate"] == "tool_call" and call_id not in self._tool_names:
            if self.result.steps >= self.max_steps:
                self._finished_tools.add(call_id)
                if not self._limit_reached:
                    self._limit_reached = True
                    self._cancel_task = asyncio.create_task(self._cancel())
                return
            self.result.steps += 1
            self._tool_names[call_id] = name
            args = update.get("rawInput", call.get("arguments", update.get("arguments")))
            self.ctx.emit("tool.started", {"call_id": call_id, "tool": name, "arguments": self._tool_text(args, 2000)})
        status = update.get("status")
        if status in {"completed", "failed", "cancelled"}:
            self._finished_tools.add(call_id)
            output = next((update[key] for key in ("result", "error", "rawOutput") if update.get(key) is not None), None)
            if output is None:
                content = update.get("content")
                if isinstance(content, list):
                    blocks = [block.get("content", block) for block in content if isinstance(block, dict)]
                    output = "\n".join(block["text"] for block in blocks
                                       if isinstance(block, dict) and isinstance(block.get("text"), str))
                elif isinstance(content, str):
                    output = content
            self.ctx.emit("tool.completed", {"call_id": call_id, "tool": name, "ok": status == "completed",
                                             "output": self._tool_text(output, 12000)})
        elif isinstance(title, str) and title.strip():
            self.ctx.progress(self._tool_text(title.strip(), 300), call_id=call_id, tool=name)


def _acp_command(command, configured: str, gateway_url: str) -> tuple[str, ...] | None:
    if command:
        executable = tuple(command)
    else:
        configured = (configured or "").strip().strip('"')
        if configured:
            found = shutil.which(configured) or (configured if Path(configured).is_file() else None)
            executable = (found,) if found else ()
        else:
            found = None
            for name in ("jiuwenswarm-acp", "agent-gateway-acp"):
                found = shutil.which(name)
                if found:
                    break
            executable = (found,) if found else ()
    if not executable:
        return None

    args = (*executable, "--gateway-url", gateway_url)
    if os.name == "nt" and Path(executable[0]).suffix.lower() in {".bat", ".cmd"}:
        command_line = subprocess.list2cmdline(list(args))
        return (os.environ.get("COMSPEC", "cmd.exe"), "/d", "/c", command_line)
    return args


def _valid_gateway_url(value: str) -> bool:
    try:
        parsed = urlsplit(value)
        parsed.port
        return (parsed.scheme in {"ws", "wss"} and bool(parsed.hostname) and parsed.username is None
                and parsed.password is None and not parsed.query and not parsed.fragment)
    except (TypeError, ValueError):
        return False
