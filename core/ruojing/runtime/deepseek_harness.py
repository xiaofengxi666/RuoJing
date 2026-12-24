"""Run a single DeepSeek Harness SDK session in a project workspace."""
import asyncio
import json
import logging
import os
import stat
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from .adapters import AgentResult, AgentRuntimeError
from .hooks import dispatch as dispatch_hook, remember_notes


class DeepSeekHarnessError(AgentRuntimeError):
    """A DeepSeek Harness SDK runtime or session failed."""


class _ToolLimitReached(Exception):
    """Stop the SDK turn after it requests a tool beyond the configured limit."""


_RUNTIME_LOGGER = "deepseek_harness.runtime"


class _StderrTail(logging.Handler):
    """Keep the last runtime stderr lines of one harness process.

    The SDK logs every stderr line at INFO as ("dsh runtime[%d] stderr: %s", pid, text) on one shared
    logger, so concurrent runs are told apart by the child pid.
    """

    def __init__(self, harness, limit=40):
        super().__init__(logging.INFO)
        self._harness = harness
        self._pid = None
        self.lines = []
        self._limit = limit

    def emit(self, record):
        args = record.args if isinstance(record.args, tuple) else ()
        if len(args) != 2:
            return
        if self._pid is None:
            # The SDK exposes no public pid; without one, keep nothing rather than mix processes.
            client = getattr(self._harness, "client", None)
            self._pid = getattr(getattr(client, "_proc", None), "pid", None)
        if self._pid is None or args[0] != self._pid:
            return
        self.lines.append(str(args[1])[:500])
        del self.lines[:-self._limit]


_BRIDGE_PREFIX = "mcp__ruojing__"


def _bridged(event):
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    return str(data.get("name") or "").startswith(_BRIDGE_PREFIX)


def _event_seq(event):
    seq = event.get("seq")
    return seq if type(seq) is int and seq >= 0 else None


class DeepSeekHarnessAgent:
    def __init__(self, ctx, *, system: str, max_steps: int, session_id: str | None = None,
                 on_session=None, tools=None, role=None):
        self.ctx = ctx
        self.system = system
        self.max_steps = max_steps
        self.session_id = session_id
        self.on_session = on_session
        self.tools = tools
        self.role = role
        self._bridge = None
        self._bridge_stop = None
        self._native_tool_calls = 0
        self.result = AgentResult(text="", diagnostics={"runtime": "deepseek_harness", "usage_available": False})
        self._harness = None
        self._harness_lock = threading.Lock()
        self._cancel_requested = threading.Event()
        self._tool_names = {}
        # Session.run sends the whole session tree to the callback, but its
        # returned events contain the root only. Keep compact receipts, never a
        # second copy of the transcript (which can contain images and secrets).
        self._seen = set()
        self._root_observed = set()
        self._attempt_started = {}
        self.result.model_calls = list(ctx.state.get("deepseek_previous_calls", ()))
        self._request_ids = {c["request_id"] for c in self.result.model_calls if c.get("request_id")}
        self._tool_call_count = 0
        self._step_limit_reached = False
        self._last_message_text = ""

    async def run(self, prompt: str) -> AgentResult:
        if self.ctx.permission_mode == "ask":
            raise DeepSeekHarnessError("DeepSeek Harness 暂不支持若境逐工具审批，请切换为自动或完全访问权限")

        workspace = Path(self.ctx.services.storage.game_dir(self.ctx.project_id)).resolve()
        workspace.mkdir(parents=True, exist_ok=True)
        runtime_settings = self.ctx.state.get("runtime_settings")
        if not isinstance(runtime_settings, dict):
            runtime_settings = self.ctx.services.settings.section("agent")
        settings = runtime_settings
        dsh_config = runtime_settings
        home_setting = dsh_config.get("deepseek_harness_dsh_home", "").strip()
        dsh_home = (Path(home_setting).expanduser() if home_setting else
                    Path(self.ctx.services.storage.project_dir(self.ctx.project_id)) / "runtime" / "deepseek-harness")
        model = dsh_config.get("deepseek_harness_model", "").strip()
        profile = dsh_config.get("deepseek_harness_profile", "sdk").strip()
        reasoning_effort = str(dsh_config.get("deepseek_harness_reasoning_effort") or "").strip()
        provider = dsh_config.get("deepseek_harness_provider", "").strip()
        base_url = dsh_config.get("deepseek_harness_base_url", "").strip()
        api_key = self.ctx.services.settings.get("agent.deepseek_harness_api_key", "")
        if not provider or not model:
            raise DeepSeekHarnessError("请在若境 Agent 设置中配置 DeepSeek Harness Provider 和 Model")
        self._model = model
        self._connection = base_url or provider

        permission_mode = {
            "auto": "workspace-write",
            "full": "danger-full-access",
        }.get(self.ctx.permission_mode)
        if permission_mode is None:
            raise DeepSeekHarnessError("当前若境权限模式无法映射到 DeepSeek Harness")

        before = await asyncio.to_thread(_workspace_snapshot, workspace)
        loop = asyncio.get_running_loop()
        started = time.monotonic()
        timeout = max(1, int(settings.get("max_task_seconds", 1800)))
        try:
            bridge = await self._start_bridge(started, timeout)
            return await self._run_with_bridge(
                loop, workspace, dsh_home, provider, model, profile, base_url, api_key, permission_mode, prompt,
                reasoning_effort, timeout, started, before, bridge)
        finally:
            await self._stop_bridge()

    async def _start_bridge(self, started, timeout):
        """Serve RuoJing's game tools to this run only; nothing to serve leaves the Harness unbridged."""
        if self.tools is None or self.role is None:
            return None
        from .harness_bridge import TOKEN_ENV, GameToolBridge, patch_yaml

        bridge = GameToolBridge(self.tools, self.ctx, self.role, max_steps=self.max_steps, result=self.result,
                                started=started, native_calls=lambda: self._native_tool_calls)
        if not bridge.allowed_tools:
            return None
        bridge.on_interrupt = self._on_bridge_stop
        try:
            url = await bridge.start()
        except Exception as error:
            raise DeepSeekHarnessError(f"若境游戏工具桥接启动失败：{type(error).__name__}") from error
        # Registered before the patch is written, so _stop_bridge closes the server if writing fails.
        self._bridge = bridge
        directory = Path(self.ctx.services.storage.project_dir(self.ctx.project_id)) / "runtime" / "deepseek-harness-bridge"
        directory.mkdir(parents=True, exist_ok=True)
        patch = directory / f"{uuid4().hex}.patch.yml"
        bridge.patch_path = patch
        patch.write_text(patch_yaml(url, min(timeout, 3600) * 1000), encoding="utf-8")
        bridge.env = {TOKEN_ENV: bridge.token}
        self.result.diagnostics["bridged_tools"] = list(bridge.allowed_tools)
        return bridge

    async def _stop_bridge(self):
        bridge, self._bridge = self._bridge, None
        if bridge is None:
            return
        if self._bridge_stop is not None:
            await asyncio.gather(self._bridge_stop, return_exceptions=True)
        await bridge.close()
        if bridge.patch_path is not None:
            bridge.patch_path.unlink(missing_ok=True)
        self.result.diagnostics["bridged_tool_calls"] = bridge.calls

    def _on_bridge_stop(self):
        """A bridged call hit the step limit or needs review; end the Harness session like a native limit."""
        if self._bridge_stop is None:
            self._step_limit_reached = True
            self._bridge_stop = asyncio.create_task(self._cancel_harness())

    async def _run_with_bridge(self, loop, workspace, dsh_home, provider, model, profile, base_url, api_key,
                               permission_mode, prompt, reasoning_effort, timeout, started, before, bridge):
        future = loop.run_in_executor(None, self._run_sync, loop, workspace, dsh_home,
                                      provider, model, profile, base_url, api_key, permission_mode, prompt,
                                      int(self.ctx.services.settings.get("llm.max_tokens", 0) or 0),
                                      reasoning_effort, bridge)
        run_result = None
        try:
            run_result = await asyncio.wait_for(asyncio.shield(future), timeout=timeout)
        except asyncio.TimeoutError:
            await self._cancel_harness()
            await _wait_for_worker(future)
            raise DeepSeekHarnessError("DeepSeek Harness 超过若境单任务运行时长预算") from None
        except asyncio.CancelledError:
            await self._cancel_harness()
            await _wait_for_worker(future)
            raise
        except DeepSeekHarnessError:
            if not self._step_limit_reached:
                raise
            run_result = self._step_limit_result()
        except Exception as error:
            if self._step_limit_reached:
                run_result = self._step_limit_result()
            else:
                raise DeepSeekHarnessError(self.ctx.services.redact(str(error)) or type(error).__name__) from error
        finally:
            if run_result is not None:
                # A partial callback may omit a numbered event even if it
                # supplied others of that kind. Older SDKs lack sequence IDs.
                for event in run_result.events:
                    if (isinstance(event, dict) and event.get("type") != "step/start"
                            and (_event_seq(event) is not None or event.get("type") not in self._root_observed)):
                        self._observe(self.session_id, event)
            self._settle_usage(started, completed=run_result is not None and run_result.finish_reason == "completed")
            after = await asyncio.to_thread(_workspace_snapshot, workspace)
            self._record_changes(before, after)

        finish_reason = run_result.finish_reason or "unknown"
        text = self.ctx.services.redact(run_result.final_response.strip())
        self.result.text = text
        self.result.diagnostics["finish_reason"] = finish_reason

        stop_code = self._bridge.stop_code if self._bridge else None
        if finish_reason == "max_steps" and stop_code not in (None, "STEP_LIMIT"):
            # A bridged call needs review (uncertain result or approval), not a step limit.
            self.result.status = "incomplete"
            self.result.termination_reason = "recovery_required"
            reason = self._bridge.stopped_reason
            self.result.text = text or f"若境游戏工具调用需要核对后再继续：{reason}"
        elif finish_reason == "max_steps":
            self.result.status = "incomplete"
            self.result.termination_reason = "max_steps"
            self.result.text = text or "已达到若境单任务工具调用步数上限，DeepSeek Harness 尚未提交最终答复。"
        elif finish_reason == "completed" and text:
            self.result.status = "completed"
            self.result.termination_reason = "completed"
        elif finish_reason == "error":
            self.result.status = "failed"
            self.result.termination_reason = "deepseek_harness_error"
            self.result.text = text or "DeepSeek Harness 本轮执行失败。"
        else:
            self.result.status = "incomplete"
            self.result.termination_reason = f"deepseek_harness_{finish_reason}"
            if not text:
                self.result.text = "DeepSeek Harness 未返回可识别的文本消息。"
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
        self.result.text = self.ctx.services.redact(self.result.text)
        self.ctx.emit("agent.message", {"text": self.result.text})
        return self.result

    def _settle_usage(self, started, *, completed):
        calls = self.result.model_calls
        missing = sum(c.get("prompt_tokens") is None or c.get("completion_tokens") is None for c in calls)
        bridged = self._bridge.calls if self._bridge else 0
        self.result.steps = self._tool_call_count + bridged
        self.result.diagnostics.update(
            requested_max_steps=self.max_steps, step_limit_enforced=False,
            bridged_step_limit_enforced=bool(self._bridge),
            step_limit_interrupt_requested=self._step_limit_reached, observed_tool_calls=self.result.steps,
            elapsed_ms=round((time.monotonic() - started) * 1000),
            usage_available=len(calls) > missing, usage_complete=completed and bool(calls) and not missing,
            missing_usage_calls=missing, descendant_calls=sum(bool(c.get("dsh_descendant")) for c in calls))
        for key in ("prompt_tokens", "completion_tokens"):
            self.result.usage[key] = sum(c.get(key) or 0 for c in calls)
        if calls and self.ctx.report_usage:
            self.ctx.report_usage(self.result.usage, calls)

    def _observe(self, session_id, event):
        """Account once per SDK settlement, including failed attempts with usage."""
        kind = event.get("type")
        if kind not in ("step/start", "assistant/message", "assistant/attempt", "tool/call", "tool/result"):
            return False
        seq = _event_seq(event)
        if seq is not None:
            if (session_id, seq) in self._seen:
                return False
            self._seen.add((session_id, seq))
        if kind == "tool/call" and not _bridged(event):
            # Bridged calls are counted and checked by GameToolBridge before they run.
            self._tool_call_count += 1
            self._native_tool_calls += 1
        if kind in ("tool/call", "tool/result"):
            return True
        now = time.monotonic()
        if kind == "step/start":
            self._attempt_started[session_id] = now
            return True
        started = self._attempt_started.pop(session_id, None)
        if kind == "assistant/attempt":
            self._attempt_started[session_id] = now
        safe_session = self.ctx.services.redact(session_id)
        request_id = f"dsh:{safe_session}:{seq}" if seq is not None else f"dsh:{uuid4().hex}"
        if request_id in self._request_ids:
            return False
        self._request_ids.add(request_id)
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        message = data.get("message") if isinstance(data.get("message"), dict) else {}
        source = message.get("source") if isinstance(message.get("source"), dict) else {}
        usage = _token_usage(data)
        status = "failed" if kind == "assistant/attempt" else "interrupted" if data.get("interrupted") else "completed"
        self.result.model_calls.append({
            "request_id": request_id, "dsh_session_id": safe_session, "dsh_descendant": session_id != self.session_id,
            "model": self.ctx.services.redact(str(source.get("model") or self._model)),
            "connection": self.ctx.services.redact(str(source.get("provider") or self._connection)),
            "purpose": "task", "role": self.ctx.role, "tier": None, "status": status,
            "prompt_tokens": usage.get("prompt_tokens"), "completion_tokens": usage.get("completion_tokens"),
            "cached_tokens": usage.get("cached_tokens"), "cache_creation_tokens": usage.get("cache_creation_tokens"),
            "elapsed_ms": round((now - started) * 1000) if started is not None else None,
            "source": "deepseek_harness_sdk", "pricing": None,
        })
        return True

    def _run_sync(self, loop, workspace, dsh_home, provider, model, profile, base_url, api_key,
                  permission_mode, prompt, max_tokens, reasoning_effort="", bridge=None):
        if self._cancel_requested.is_set():
            raise DeepSeekHarnessError("DeepSeek Harness 任务已取消")
        try:
            from deepseek_harness import DeepSeekHarness, DeepSeekHarnessConfig
        except ImportError as error:
            raise DeepSeekHarnessError(
                "未安装 DeepSeek Harness SDK，请安装若境的 dsh 可选依赖后重试"
            ) from error

        options = {}
        env = {"DSH_PERMISSION_MODE": permission_mode}
        if bridge is not None:
            options["patches"] = (str(bridge.patch_path),)
            env.update(bridge.env)
        if reasoning_effort:
            # Omitted, the route keeps the model default (and a resumed session its saved effort).
            options["reasoning_effort"] = reasoning_effort
        config = DeepSeekHarnessConfig(
            provider=provider,
            model=model,
            profile=profile,
            max_tokens=max_tokens or None,
            cwd=str(workspace),
            dsh_home=str(dsh_home.resolve()),
            env=env,
            base_url=base_url or None,
            api_key=api_key or None,
            **options,
        )
        harness = DeepSeekHarness(config)
        stderr_tail = _StderrTail(harness)
        runtime_logger = logging.getLogger(_RUNTIME_LOGGER)
        if runtime_logger.level == logging.NOTSET:
            # INFO records are dropped before handlers unless the logger allows them.
            runtime_logger.setLevel(logging.INFO)
        runtime_logger.addHandler(stderr_tail)
        try:
            return self._run_harness(harness, loop, permission_mode, prompt)
        finally:
            runtime_logger.removeHandler(stderr_tail)
            if stderr_tail.lines:
                self.result.diagnostics["runtime_stderr_tail"] = [
                    self.ctx.services.redact(line) for line in stderr_tail.lines]

    def _run_harness(self, harness, loop, permission_mode, prompt):
        with self._harness_lock:
            if self._cancel_requested.is_set():
                cancelled = True
            else:
                cancelled = False
                self._harness = harness
        if cancelled:
            harness.close()
            raise DeepSeekHarnessError("DeepSeek Harness 任务已取消")
        try:
            with self._harness_lock:
                if self._cancel_requested.is_set():
                    raise DeepSeekHarnessError("DeepSeek Harness 任务已取消")
                if self.session_id:
                    session = harness.resume_session(self.session_id, {"permission_mode": permission_mode})
                else:
                    session = harness.start_session()
            if self._cancel_requested.is_set():
                raise DeepSeekHarnessError("DeepSeek Harness 任务已取消")
            self.session_id = session.id
            if self.on_session:
                async def save_session():
                    self.on_session(session.id)

                asyncio.run_coroutine_threadsafe(save_session(), loop).result(timeout=10)
            loop.call_soon_threadsafe(lambda: self.ctx.progress(
                "DeepSeek Harness 已连接，正在处理任务", tool="DeepSeek Harness"))
            try:
                return session.run(self._prompt_text(prompt), on_notification=self._notification_callback(loop))
            except _ToolLimitReached:
                return self._step_limit_result(session.id)
        except DeepSeekHarnessError:
            raise
        except Exception as error:
            raise DeepSeekHarnessError(self.ctx.services.redact(str(error)) or type(error).__name__) from error
        finally:
            self._close_harness_sync()

    def _notification_callback(self, loop):
        def receive(notification):
            payload = getattr(notification, "payload", {})
            event = payload.get("event") if isinstance(payload, dict) else None
            if getattr(notification, "method", "session.event") != "session.event" or not isinstance(event, dict):
                return
            session_id = payload.get("sessionId") or self.session_id
            if not isinstance(session_id, str) or not self._observe(session_id, event):
                return
            root = session_id == self.session_id
            if root:
                self._root_observed.add(event["type"])
            data = event.get("data") if isinstance(event.get("data"), dict) else {}
            if event.get("type") == "tool/call":
                name = str(data.get("name") or "tool")[:100]
                call_id = data.get("callId")
                if isinstance(call_id, str):
                    self._tool_names[session_id, call_id] = name
                if _bridged(event):
                    # The bridge emits this call's tool.started and tool.completed itself.
                    return
                identity = {"dsh_session_id": session_id, "call_id": call_id if root else f"{session_id}:{call_id}"}
                arguments = data.get("arguments", "{}")
                if not isinstance(arguments, str):
                    arguments = json.dumps(arguments, ensure_ascii=False)
                loop.call_soon_threadsafe(self.ctx.emit, "tool.started", {
                    **identity, "tool": name, "arguments": arguments[:2000],
                })
                if self._tool_call_count + (self._bridge.calls if self._bridge else 0) > self.max_steps:
                    self._step_limit_reached = True
                    loop.call_soon_threadsafe(self.ctx.emit, "tool.completed", {
                        **identity, "tool": name, "ok": False,
                        "output": "超出若境单任务工具调用步数上限，工具执行结果未确认。",
                        "uncertain": True, "error_code": "STEP_LIMIT_INTERRUPT",
                    })
                    raise _ToolLimitReached
                loop.call_soon_threadsafe(lambda: self.ctx.progress(
                    f"DeepSeek Harness 正在调用 {name}", tool="DeepSeek Harness"))
            elif event.get("type") == "tool/result":
                message = data.get("message") if isinstance(data.get("message"), dict) else {}
                source = message.get("source") if isinstance(message.get("source"), dict) else {}
                call_id = source.get("callId") or message.get("toolCallId")
                name = self._tool_names.pop((session_id, call_id), "tool") if isinstance(call_id, str) else "tool"
                if name.startswith(_BRIDGE_PREFIX):
                    return
                content = message.get("content") if isinstance(message.get("content"), list) else []
                output = "".join(str(block.get("text") or "") for block in content
                                 if isinstance(block, dict) and block.get("type") == "text")
                loop.call_soon_threadsafe(self.ctx.emit, "tool.completed", {
                    "dsh_session_id": session_id, "call_id": call_id if root else f"{session_id}:{call_id}",
                    "tool": name, "ok": not bool(message.get("isError")),
                    "output": output[:4000],
                })
            elif root and event.get("type") == "assistant/message":
                message = data.get("message") if isinstance(data.get("message"), dict) else {}
                content = message.get("content") if isinstance(message.get("content"), list) else []
                text = "".join(str(block.get("text") or "") for block in content
                               if isinstance(block, dict) and block.get("type") == "text")
                if text:
                    self._last_message_text = text
                    loop.call_soon_threadsafe(self.ctx.emit, "agent.delta", {"text": text})
        return receive

    def _step_limit_result(self, session_id=None):
        return SimpleNamespace(session_id=session_id or self.session_id,
                               final_response=self._last_message_text, finish_reason="max_steps",
                               events=[], notifications=[])

    def _prompt_text(self, prompt):
        if self._bridge is not None:
            tools = "、".join(self._bridge.allowed_tools)
            bridge = ("若境的游戏工具以 mcp__ruojing__<工具名> 的形式提供，本会话可用："
                      f"{tools}。引擎检查、试玩、素材与知识查询使用这些工具；文件读写仍用 Harness 自带的文件工具。"
                      "未列出的若境工具没有桥接，不得声称调用过；无法执行的检查或试玩应如实标明未验证。")
        else:
            bridge = ("若境的内部工具注册表和 MCP 工具没有桥接到本会话，"
                      "不得声称调用过这些工具；无法执行的引擎检查或试玩应如实标明未验证。")
        return "\n\n".join((
            "# 若境项目任务指引\n" + self.system.strip(),
            "# 本次任务\n" + prompt.strip(),
            "# DeepSeek Harness 运行说明\n"
            "你正在通过 DeepSeek Harness Python SDK 工作。使用当前会话实际提供的 Harness 工具，"
            "标准 sdk profile 的文件工具名为 read、write、edit；不能调用若境 Agent 工具名来代替这些工具。"
            f"本任务最多进行 {self.max_steps} 次工具调用（Harness 工具与若境工具合计），并在达到上限前整理交付。"
            "在工作目录内检查、修改和验证工程。" + bridge,
        ))

    def _record_changes(self, before, after):
        changed = [(path, after[path]) for path in after if before.get(path) != after[path]]
        changed.extend((path, None) for path in before.keys() - after.keys())
        for path, metadata in sorted(changed)[:200]:
            self.ctx.emit("file.changed", {"path": path, **({"size": metadata[0]} if metadata else {"deleted": True})})

    async def _cancel_harness(self):
        self._cancel_requested.set()
        await asyncio.to_thread(self._close_harness_sync)

    def _close_harness_sync(self):
        with self._harness_lock:
            harness, self._harness = self._harness, None
        if harness is not None:
            harness.close()


async def _wait_for_worker(future):
    try:
        await asyncio.shield(future)
    except Exception:
        pass


def _workspace_snapshot(root):
    files = {}
    for current, directories, names in os.walk(root, followlinks=False):
        current_path = Path(current)
        directories[:] = [name for name in directories
                          if name != ".git" and not (current_path / name).is_symlink()]
        for name in names:
            path = current_path / name
            try:
                info = path.lstat()
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode):
                files[path.relative_to(root).as_posix()] = (info.st_size, info.st_mtime_ns)
    return files


def _token_usage(data):
    """Read one SDK settlement. inputTokens excludes cache hits and writes."""
    usage = data.get("usage")
    if not isinstance(usage, dict):
        stream = data.get("stream") if isinstance(data.get("stream"), list) else []
        for record in reversed(stream):
            if not isinstance(record, dict) or record.get("type") != "chunk":
                continue
            chunk = record.get("chunk")
            if isinstance(chunk, dict) and chunk.get("type") == "usage":
                usage = chunk.get("usage")
                break
    if not isinstance(usage, dict) or not all(
            type(value) is int and value >= 0 for value in
            (usage.get("inputTokens"), usage.get("outputTokens"),
             usage.get("cacheReadTokens", 0), usage.get("cacheWriteTokens", 0))):
        return {}
    return dict(prompt_tokens=usage["inputTokens"] + usage.get("cacheReadTokens", 0) + usage.get("cacheWriteTokens", 0),
                completion_tokens=usage["outputTokens"], cached_tokens=usage.get("cacheReadTokens"),
                cache_creation_tokens=usage.get("cacheWriteTokens"))
