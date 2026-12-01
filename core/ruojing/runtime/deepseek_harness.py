"""Run a single DeepSeek Harness SDK session in a project workspace."""
import asyncio
import json
import os
import stat
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from .adapters import AgentRuntimeError
from .agent import AgentResult
from .hooks import dispatch as dispatch_hook, remember_notes


class DeepSeekHarnessError(AgentRuntimeError):
    """A DeepSeek Harness SDK runtime or session failed."""


class _ToolLimitReached(Exception):
    """Stop the SDK turn after it requests a tool beyond the configured limit."""


class DeepSeekHarnessAgent:
    def __init__(self, ctx, *, system: str, max_steps: int, session_id: str | None = None,
                 on_session=None):
        self.ctx = ctx
        self.system = system
        self.max_steps = max_steps
        self.session_id = session_id
        self.on_session = on_session
        self.result = AgentResult(text="", diagnostics={"runtime": "deepseek_harness", "usage_available": False})
        self._harness = None
        self._harness_lock = threading.Lock()
        self._cancel_requested = threading.Event()
        self._tool_names = {}
        self._partial_events = []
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
        provider = dsh_config.get("deepseek_harness_provider", "").strip()
        base_url = dsh_config.get("deepseek_harness_base_url", "").strip()
        api_key = self.ctx.services.settings.get("agent.deepseek_harness_api_key", "")
        if not provider or not model:
            raise DeepSeekHarnessError("请在若境 Agent 设置中配置 DeepSeek Harness Provider 和 Model")

        permission_mode = {
            "auto": "workspace-write",
            "full": "danger-full-access",
        }.get(self.ctx.permission_mode)
        if permission_mode is None:
            raise DeepSeekHarnessError("当前若境权限模式无法映射到 DeepSeek Harness")

        before = await asyncio.to_thread(_workspace_snapshot, workspace)
        loop = asyncio.get_running_loop()
        started = time.monotonic()
        future = loop.run_in_executor(None, self._run_sync, loop, workspace, dsh_home,
                                      provider, model, profile, base_url, api_key, permission_mode, prompt,
                                      int(self.ctx.services.settings.get("llm.max_tokens", 0) or 0))
        timeout = max(1, int(settings.get("max_task_seconds", 1800)))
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
            after = await asyncio.to_thread(_workspace_snapshot, workspace)
            self._record_changes(before, after)

        finish_reason = run_result.finish_reason or "unknown"
        text = self.ctx.services.redact(run_result.final_response.strip())
        self.result.text = text
        observed_tool_calls = self._tool_call_count
        self.result.steps = (observed_tool_calls if self._step_limit_reached else
                             sum(_is_tool_call(event) for event in run_result.events))
        self.result.diagnostics.update(finish_reason=finish_reason, requested_max_steps=self.max_steps,
                                       step_limit_enforced=False, step_limit_interrupt_requested=self._step_limit_reached,
                                       observed_tool_calls=observed_tool_calls)
        usage = _token_usage(run_result.events)
        if usage is not None:
            self.result.usage.update(prompt_tokens=usage["prompt_tokens"], completion_tokens=usage["completion_tokens"])
            self.result.diagnostics["usage_available"] = True
        self.result.model_calls.append({
            "model": model, "connection": base_url or provider,
            "purpose": "task", "role": self.ctx.role, "tier": None,
            "status": "completed" if finish_reason == "completed" else "failed",
            "prompt_tokens": usage["prompt_tokens"] if usage else None,
            "completion_tokens": usage["completion_tokens"] if usage else None,
            "cached_tokens": usage["cached_tokens"] if usage else None,
            "cache_creation_tokens": usage["cache_creation_tokens"] if usage else None,
            "elapsed_ms": round((time.monotonic() - started) * 1000),
            "source": "deepseek_harness_sdk", "pricing": None,
        })

        if finish_reason == "max_steps":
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
        if self.ctx.report_usage:
            self.ctx.report_usage(self.result.usage, self.result.model_calls)
        return self.result

    def _run_sync(self, loop, workspace, dsh_home, provider, model, profile, base_url, api_key,
                  permission_mode, prompt, max_tokens):
        if self._cancel_requested.is_set():
            raise DeepSeekHarnessError("DeepSeek Harness 任务已取消")
        try:
            from deepseek_harness import DeepSeekHarness, DeepSeekHarnessConfig
        except ImportError as error:
            raise DeepSeekHarnessError(
                "未安装 DeepSeek Harness SDK，请安装若境的 dsh 可选依赖后重试"
            ) from error

        config = DeepSeekHarnessConfig(
            provider=provider,
            model=model,
            profile=profile,
            max_tokens=max_tokens or None,
            cwd=str(workspace),
            dsh_home=str(dsh_home.resolve()),
            env={"DSH_PERMISSION_MODE": permission_mode},
            base_url=base_url or None,
            api_key=api_key or None,
        )
        harness = DeepSeekHarness(config)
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
            if not isinstance(event, dict):
                return
            self._partial_events.append(event)
            data = event.get("data") if isinstance(event.get("data"), dict) else {}
            if event.get("type") == "tool/call":
                self._tool_call_count += 1
                name = str(data.get("name") or "tool")[:100]
                call_id = data.get("callId")
                if isinstance(call_id, str):
                    self._tool_names[call_id] = name
                arguments = data.get("arguments", "{}")
                if not isinstance(arguments, str):
                    arguments = json.dumps(arguments, ensure_ascii=False)
                loop.call_soon_threadsafe(self.ctx.emit, "tool.started", {
                    "call_id": call_id, "tool": name, "arguments": arguments[:2000],
                })
                if self._tool_call_count > self.max_steps:
                    self._step_limit_reached = True
                    loop.call_soon_threadsafe(self.ctx.emit, "tool.completed", {
                        "call_id": call_id, "tool": name, "ok": False,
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
                name = self._tool_names.pop(call_id, "tool") if isinstance(call_id, str) else "tool"
                content = message.get("content") if isinstance(message.get("content"), list) else []
                output = "".join(str(block.get("text") or "") for block in content
                                 if isinstance(block, dict) and block.get("type") == "text")
                loop.call_soon_threadsafe(self.ctx.emit, "tool.completed", {
                    "call_id": call_id, "tool": name, "ok": not bool(message.get("isError")),
                    "output": output[:4000],
                })
            elif event.get("type") == "assistant/message":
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
                               events=list(self._partial_events), notifications=[])

    def _prompt_text(self, prompt):
        return "\n\n".join((
            "# 若境项目任务指引\n" + self.system.strip(),
            "# 本次任务\n" + prompt.strip(),
            "# DeepSeek Harness 运行说明\n"
            "你正在通过 DeepSeek Harness Python SDK 工作。使用当前会话实际提供的 Harness 工具，"
            "标准 sdk profile 的文件工具名为 read、write、edit；不能调用若境 Agent 工具名来代替这些工具。"
            f"本任务最多进行 {self.max_steps} 次工具调用，并在达到上限前整理交付。"
            "在工作目录内检查、修改和验证工程。若境的内部工具注册表和 MCP 工具没有桥接到本会话，"
            "不得声称调用过这些工具；无法执行的引擎检查或试玩应如实标明未验证。",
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


def _is_tool_call(event):
    return isinstance(event, dict) and event.get("type") == "tool/call"


def _token_usage(events):
    totals = {"prompt_tokens": 0, "completion_tokens": 0,
              "cached_tokens": 0, "cache_creation_tokens": 0}
    found = False
    for event in events:
        if not isinstance(event, dict) or event.get("type") != "assistant/message":
            continue
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        usage = data.get("usage")
        if not isinstance(usage, dict):
            stream = data.get("stream") if isinstance(data.get("stream"), list) else []
            usage = next((chunk.get("usage") for chunk in reversed(stream)
                          if isinstance(chunk, dict) and chunk.get("type") == "chunk"
                          and isinstance(chunk.get("chunk"), dict) and chunk["chunk"].get("type") == "usage"), None)
        if not isinstance(usage, dict):
            continue
        found = True
        totals["prompt_tokens"] += _usage_count(usage.get("inputTokens"))
        totals["prompt_tokens"] += _usage_count(usage.get("cacheReadTokens"))
        totals["prompt_tokens"] += _usage_count(usage.get("cacheWriteTokens"))
        totals["completion_tokens"] += _usage_count(usage.get("outputTokens"))
        totals["cached_tokens"] += _usage_count(usage.get("cacheReadTokens"))
        totals["cache_creation_tokens"] += _usage_count(usage.get("cacheWriteTokens"))
    return totals if found else None


def _usage_count(value):
    return value if type(value) is int and value >= 0 else 0
