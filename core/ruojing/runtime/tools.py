"""Tools are typed async functions. Arguments are validated with Pydantic before a handler runs and every
failure is returned to the model as text, so one bad call never kills a task."""
import asyncio
import contextlib
import hashlib
import json
import math
import time
import traceback
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

import httpx
from pydantic import BaseModel, Field, ValidationError

from ..storage import _atomic_write, safe_join
from ..paths import filesystem_path
from ..credentials import redact_strings
from .context import ToolOutputPreview, estimate_text_tokens, excerpt, model_context_window
from .quality_preview import QualityReportPreview
from . import task_continuity
from .rollout import JournalError, RecoveryRequired, RunPaused
from .budget import OptionalRequestSkipped, RunBudgetPause, RunTokenBudget
from .hooks import dispatch as dispatch_hook, remember_notes, require as require_hook
from ..llm import LLMError, cached_tokens, cache_creation_tokens, reasoning_notice, tracked_chat
from ..model_policy import (ModelCapabilityError, connection_config, has_images, model_profile, prepare_request,
                            reasoning_protocol, request_model, select_model)
from ..pricing import price_snapshot
from ..task_changes import capture as capture_changes, record_change
from ..operations import error_code, error_category
from .actions import ActionSpec, capability_status, check_preconditions, refresh_preconditions

MAX_OUTPUT = 12_000
# A hung handler must not hold a task slot forever. Individual tools may override
# this at registration; long-running generators declare a larger value.
DEFAULT_TOOL_TIMEOUT = 600.0


class ToolFailure(Exception):
    """Expected failure with a message meant for the model."""

    def __init__(self, message: str, *, error_code: str | None = None, artifacts: list[str] | None = None,
                 usage: dict | None = None, uncertain: bool = False, receipt: dict | None = None):
        super().__init__(message)
        self.error_code = error_code
        self.artifacts = artifacts or []
        self.usage = usage or {}
        self.uncertain = uncertain
        self.receipt = receipt


@dataclass
class ToolOutput:
    text: str
    artifacts: list[str] = field(default_factory=list)
    usage: dict = field(default_factory=dict)
    timed_out: bool = False
    error_code: str | None = None
    uncertain: bool = False
    error_category: str | None = None
    elapsed_ms: int = 0
    receipt: dict | None = None
    background_pending: bool = False
    # Hashed references to prepared images; the agent attaches them to its own next model request.
    images: list[dict] = field(default_factory=list)
    model_text: str | None = None
    user_answer: bool = False
    observation_digest: str | None = None

    def summary_outcome(self, call, ok):
        status = "成功" if ok else "失败"
        if self.background_pending:
            status = "后台处理中"
        elif self.error_code == "BACKGROUND_PENDING":
            status = "未执行"
        outcome = {"call_id": call.id, "tool": call.name, "status": status}
        if self.error_code:
            outcome["error_code"] = self.error_code
        return outcome


class ResourceLane:
    """A resizable FIFO quota whose outstanding permits survive configuration changes."""

    def __init__(self, limit: int):
        self.limit = max(1, int(limit))
        self.in_use = 0
        self._waiters = deque()

    def resize(self, limit: int) -> None:
        self.limit = max(1, int(limit))
        self._wake()

    def _wake(self) -> None:
        while self._waiters and self.in_use < self.limit:
            waiter = self._waiters.popleft()
            if not waiter.done():
                self.in_use += 1
                waiter.set_result(True)

    async def acquire(self):
        waiter = asyncio.get_running_loop().create_future()
        self._waiters.append(waiter)
        self._wake()
        try:
            await waiter
        except asyncio.CancelledError:
            # Cancellation can arrive after a permit was reserved but before
            # the caller entered its context. Return that permit exactly once.
            if not waiter.cancelled():
                self.in_use -= 1
            else:
                try:
                    self._waiters.remove(waiter)
                except ValueError:
                    pass  # A resize/release may already have discarded it.
            self._wake()
            raise
        return True

    def release(self):
        if self.in_use <= 0:
            raise ValueError("Resource lane released without an acquired permit")
        self.in_use -= 1
        self._wake()

    def locked(self):
        return self.in_use >= self.limit

    async def __aenter__(self):
        await self.acquire()
        return self

    async def __aexit__(self, *exc):
        self.release()


class Lanes:
    """Per-resource concurrency limits shared by every run: the LLM, image and 3D APIs, Blender, engines."""

    def __init__(self, limits: dict[str, int]):
        self._semaphores: dict[str, ResourceLane] = {}
        self.configure(limits)

    def configure(self, limits: dict[str, int]) -> None:
        for name, limit in limits.items():
            if limit == 0 and name.startswith(("image_", "model3d_")):
                limit = limits[name.split("_", 1)[0]]
            if name in self._semaphores:
                self._semaphores[name].resize(limit)
            else:
                self._semaphores[name] = ResourceLane(limit)
        self._limits = dict(limits)

    def use(self, lane: str):
        semaphore = self._semaphores.get(lane)
        return semaphore if semaphore is not None else contextlib.nullcontext()

    @contextlib.asynccontextmanager
    async def use_provider(self, resource: str, provider: str):
        # Wait for the provider first so its queue cannot occupy other providers' resource slots.
        async with self.use(f"{resource}_{provider}"), self.use(resource):
            yield


@dataclass
class ToolContext:
    services: Any
    project_id: str
    run_id: str | None = None
    task_id: str | None = None
    role: str | None = None
    state: dict = field(default_factory=dict)  # per-agent scratch space (e.g. the submitted plan)
    session_id: str | None = None
    steering: Callable[[], list[dict]] | None = None
    wait_for_steering: Callable[..., Awaitable[None]] | None = None
    directed_notes: Callable[[], list[dict]] | None = None
    notify_note: Callable[[], None] | None = None
    mark_note_received: Callable[[int, str], Any] | None = None
    peer_tasks: Callable[[], list[dict]] | None = None
    should_pause: Callable[[], bool | RecoveryRequired | None] | None = None
    request_pause: Callable[[RecoveryRequired], None] | None = None
    active_call_id: str | None = None
    active_tool: str | None = None
    # 流式预热的调用把要写入 state 的内容（如 read_file 记下的文件版本）先暂存在这里，
    # 结果被采用时才合并进 state；预热被取消或参数不一致时整体丢弃，不能绕过“修改前先读取”。
    staged_state: dict | None = None
    deadline: float | None = None  # event-loop time; includes time waiting for a resource lane
    approval_target: str | None = None  # one call only; never saved in shared state
    run_grants: Callable[[], Any] | None = None  # 用户在本次运行内持续允许的操作范围，由运行快照提供
    token_budget: RunTokenBudget | None = None
    budget_stage_id: str | None = None
    budget_phase: str | None = None  # build / repair / verify; None derives it from the role
    report_usage: Callable[[dict, list[dict]], None] | None = None
    publish_execution_plan: Callable[[dict], None] | None = None
    checkpoint_champion: Callable[[str, dict], dict | None] | None = None
    revise_maker: Callable[[list[dict]], None] | None = None
    check_baselines: Callable[[str, Callable[[], bool]], Awaitable[tuple[str, str] | None]] | None = None
    publish_baselines: Callable[[dict], None] | None = None
    active_call_key: str | None = None  # durable step/index; provider call IDs may repeat
    draft_preview: bool = False  # set by the maker runtime, never by model arguments
    presented_mcp: dict | None = None
    presented_tools: frozenset[str] = frozenset()
    record_model_call: Callable[[dict], None] | None = None
    model_request_index: int = 0
    record_permission: Callable[[dict], None] | None = None
    review_user_turns: Callable[[], list[str]] | None = None
    review_permission_grants: Callable[[], list[dict]] | None = None
    visual_context: Callable[[], dict] | None = None
    harness: Any = None  # Immutable run configuration, kept outside mutable journal state.
    permission_mode: str = "auto"  # Frozen per run; never restored from agent scratch state.
    delegate_task: Callable[[Any, BaseModel], Awaitable[Any]] | None = None
    delegation_tools: frozenset[str] = frozenset()
    delegation_snapshot: dict | None = None
    tool_ceiling: frozenset[str] | None = None
    # Run-owned policy, deliberately outside restorable agent scratch state.
    verification_revision: str | None = None
    subagent_id: str | None = None
    output_model: str | None = None
    output_model_key: str | None = None
    reported_windows: dict[str, int] = field(default_factory=dict)
    review_runtime: str | None = None
    # Set only by the built-in Agent, which can attach ToolOutput.images to its own requests.
    native_image_input: bool = False
    polish_candidate: bool = False
    history_session: task_continuity.HistorySession | None = field(default=None, repr=False)
    inspect_status: Callable[[], dict] | None = field(default=None, repr=False)

    @property
    def roles(self):
        roles = self.harness.roles if self.harness is not None else self.services.roles
        if self.state.get("single_agent"):
            from .creation_policy import creator_role
            return {**roles, "agent": creator_role(roles, self.project["engine"])}
        return roles

    def check_pause(self, *, deferred_tool=None):
        if self.should_pause and self.should_pause():
            raise RunPaused("本次运行正在暂停，已保留当前步骤，等待恢复后继续。", "peer_pause",
                            deferred_tool=deferred_tool)

    def report_reasoning_mode(self, record):
        mode = record.get("reasoning_fallback") or record.get("sent_reasoning_mode")
        if not mode or record["status"] != "completed":
            return
        # A continuation may not repeat the first turn's deadline or agent metadata.
        key = (record["model"], record.get("connection"), mode, bool(record.get("reasoning_fallback")))
        seen = self.state.setdefault("reported_reasoning_modes", [])
        if key not in seen:
            seen.append(key)
            if message := reasoning_notice(record):
                self.emit("agent.recovery", {"kind": "reasoning_mode", "message": message})

    def pause_for_provider_error(self, error, *, deferred_tool=None):
        if not self.run_id:
            return
        if error.code == "quota_exceeded":
            reason = error.code
            message = (str(error) if self.services.settings.get("llm.managed_cloud") else
                       "模型服务商余额或额度不足。请充值或在设置中更换 API Key，再从检查点继续。")
        elif error.code == "cloud_login_required":
            reason, message = "model_connection", str(error)
        elif error.connection_interrupted:
            reason = "model_connection"
            message = "模型连接中断。连接恢复后，可从当前步骤继续。"
        else:
            return
        pause = RunPaused(message, reason, deferred_tool=deferred_tool)
        if self.request_pause:
            self.request_pause(pause)
        raise pause from None

    async def chat(self, messages, tools=None, *, budget_defer_safe=False, role_purpose=None, optional=False,
                   isolated_input=False, review_eligible=None, **kwargs):
        """Model-backed tools share the run allowance, including their vision calls.

        budget_defer_safe means this handler has performed no user-content or
        external mutations before this request (immutable diagnostic snapshots
        are safe to recreate). It does not authorize replay after an uncertain tool timeout.
        """
        purpose = role_purpose or self.active_tool or "tool"
        outcome = await dispatch_hook(self, "before_model", purpose=purpose,
                                      message_count=len(messages), tool_count=len(tools or []))
        require_hook(outcome)
        # A blind observation may never acquire extra project text from hooks or a CLI session.
        # Keep the hook decision and fail closed if its notes would change the supplied view.
        if isolated_input and (outcome.notes or self.review_runtime or tools or not optional):
            raise OptionalRequestSkipped
        if outcome.notes:
            messages = [*messages, {"role": "user", "content": "运行时检查提醒：\n" + "\n".join(outcome.notes)}]
        if self.review_runtime:
            from .cli_review import review
            if tools:
                raise LLMError("CLI 评审仅支持独立的文本和图片请求")
            self.check_pause(deferred_tool=self.active_tool if budget_defer_safe else None)
            return await review(self, messages, purpose, max_tokens=kwargs.get("max_tokens"))
        cfg = self.services.settings.section("llm")
        provider = self.services.model
        connection = None
        if role_purpose:
            model, source = select_model(cfg, self.role, purpose, tier=self.state.get("model_tier"),
                                         fusion=self.state.get("team_fusion"))
            routed = connection_config(cfg, source)
            if routed is not cfg:
                connection = routed["base_url"]
                if bind := getattr(provider, "for_connection", None):
                    provider = bind(routed)
            cfg, kwargs["model"] = routed, model
        kwargs["model"] = request_model(cfg, messages, kwargs.get("model"))
        try:
            limit, effort = prepare_request(cfg, messages, tools, model=kwargs["model"],
                max_tokens=kwargs.get("max_tokens"), reasoning_effort=kwargs.get("reasoning_effort"))
        except ModelCapabilityError as error:
            raise LLMError(str(error), code=error.code) from None
        # 视觉工具要求在有限输出内写出结构化结论；自动思考强度下，支持思考控制的模型（deepseek-flash）
        # 实测会把 1600–4000 的输出额度全部用于推理、正文为空。自动时关闭思考，用户手动指定的强度不变。
        controllable = reasoning_protocol(cfg["base_url"], kwargs["model"], cfg.get("protocol", "openai"),
                                          managed=cfg.get("managed_cloud"))
        if effort == "auto" and has_images(messages) and controllable:
            effort = "off"
        kwargs.update(max_tokens=limit, reasoning_effort=effort)
        ordinal = self.model_request_index
        self.model_request_index += 1
        record = dict(model=kwargs["model"], purpose=purpose, role=self.role,
                      status="interrupted", prompt_tokens=None, completion_tokens=None,
                      pricing=price_snapshot(cfg, kwargs["model"]), source="agent" if role_purpose else "tool",
                      request_id=uuid.uuid4().hex)
        if self.budget_phase:
            record["budget_phase"] = self.budget_phase
        if purpose == "review_playtest" and (self.active_call_key or "").startswith("delivery-visual:"):
            record["review_evidence_id"] = self.active_call_key.partition(":")[2]
        if connection:
            record["connection"] = connection
        if controllable:
            record["reasoning_effort"] = effort
        started, paused = time.monotonic(), False
        deferred_tool = self.active_tool if budget_defer_safe else None

        def check_pause():
            self.check_pause(deferred_tool=deferred_tool)

        try:
            if self.token_budget is None:
                check_pause()
                reply = await tracked_chat(record, provider, messages, tools, **kwargs)
            else:
                identity = [self.session_id, "tool", self.active_call_key, self.active_call_id, self.active_tool]
                if ordinal:
                    identity.append(ordinal)
                reply = await self.token_budget.chat(provider, messages, tools,
                    identity=identity, stage_id=self.budget_stage_id, connection=connection, optional=optional, role=self.role,
                    phase=self.budget_phase, review_eligible=review_eligible,
                    accounting=lambda: price_snapshot(cfg, kwargs["model"]),
                    on_replay=lambda: record.update(budget_replay=True),
                    on_accounting=record.update, check_pause=check_pause, **kwargs)
            record.update(status="completed", retries=reply.retries, finish_reason=reply.finish_reason)
            for key in ("prompt_tokens", "completion_tokens"):
                if type(reply.usage.get(key)) is int and reply.usage[key] >= 0:
                    record[key] = reply.usage[key]
            for key, value in (("cached_tokens", cached_tokens(reply.usage)),
                               ("cache_creation_tokens", cache_creation_tokens(reply.usage))):
                if value is not None:
                    record[key] = value
            return reply
        except (RunPaused, OptionalRequestSkipped):
            paused = True
            raise
        except RunBudgetPause as error:
            paused = True
            if budget_defer_safe:
                error.deferred_tool = self.active_tool
            raise
        except LLMError as error:
            record.update(status="failed", error_code=error.code)
            if error.code == "build_budget":  # Local admission failed before the provider saw the request.
                record.update(prompt_tokens=0, completion_tokens=0)
            elif error.rejected:  # 明确拒绝的请求用量为 0，而不是未知
                record.update(prompt_tokens=0, completion_tokens=0, http_status=error.status)
            if not optional:
                self.pause_for_provider_error(error, deferred_tool=deferred_tool)
            raise
        finally:
            if not paused:
                record["elapsed_ms"] = round((time.monotonic() - started) * 1000)
                self.report_reasoning_mode(record)
                if self.record_model_call:
                    self.record_model_call(record)
                    self.emit("agent.model_call", record)
                remember_notes(self, await dispatch_hook(self, "after_model", purpose=purpose,
                    status=record["status"], model=record["model"], elapsed_ms=record["elapsed_ms"]))

    def writable_state(self) -> dict:
        return self.staged_state if self.staged_state is not None else self.state

    @property
    def project(self) -> dict:
        return self.services.storage.get_project(self.project_id)

    def emit(self, type: str, data: dict | None = None):
        if self.polish_candidate and type == "file.changed":
            return
        if data and type in {"log", "agent.delta", "agent.message", "tool.started", "tool.completed", "tool.progress"}:
            data = redact_strings(data, self.services.redact)
        if self.subagent_id:
            data = {**(data or {}), "subagent_id": self.subagent_id}
        if type == "file.changed" and self.task_id:
            self._record_file_change(data or {})
        return self.services.bus.publish(type, self.project_id, data, run_id=self.run_id, task_id=self.task_id,
                                         agent=self.role)

    def _record_file_change(self, data: dict):
        """Keep a compact, per-task path list so the task card can show what it touched."""
        path = str(data.get("path") or "").strip()[:500]
        if not path:
            return
        changes = self.state.setdefault("file_changes", [])
        existing = next((item for item in changes if item.get("path") == path), None)
        deleted = bool(data.get("deleted"))
        size = 0
        if data.get("size") is not None:
            with contextlib.suppress(TypeError, ValueError):
                size = max(0, int(data["size"]))
        if existing:
            existing["edits"] = int(existing.get("edits", 1)) + 1
            existing["deleted"] = deleted
            if data.get("size") is not None:
                existing["size"] = size
        elif len(changes) < 200:
            changes.append({"path": path, "deleted": deleted, "size": size, "edits": 1})

    def progress(self, message: str, *, percent: int | None = None, call_id: str | None = None,
                 tool: str | None = None):
        payload: dict[str, Any] = {"message": str(message or "").strip()[:300]}
        if cid := (call_id or self.active_call_id):
            payload["call_id"] = cid
        if tname := (tool or self.active_tool):
            payload["tool"] = tname
        if percent is not None:
            payload["percent"] = max(0, min(100, int(percent)))
        return self.emit("tool.progress", payload)

    def lane(self, name: str):
        return self.services.lanes.use(name)

    def archive_text(self, text: str) -> str:
        reference = "out_" + uuid.uuid4().hex
        root = self.services.storage.project_dir(self.project_id)
        relative = f"runtime/{reference}.txt"
        _atomic_write(safe_join(root, relative), self.services.redact(text).encode("utf-8"))
        self.writable_state().setdefault("output_references", {})[reference] = relative
        return reference

    def output_limits(self) -> tuple[int, int]:
        """单条工具结果的字符上限与估算 Token 上限。agent.window_scaled_limits 开启时字符上限随模型窗口放宽
        （20 万 Token 起 2 倍、100 万 Token 起 3 倍），减少为读完一份结果而连续回读翻页；模型能力表的声明仍优先。"""
        settings = self.services.settings
        model = self.output_model or settings.get("llm.model")
        limits = settings.get("llm.model_limits", ())
        profile = model_profile(model, limits) or {}
        window = model_context_window(model, overrides=limits, reported=self.reported_windows.get(self.output_model_key or model))
        runtime = self.state.get("runtime_settings")
        scaled = (runtime.get("window_scaled_limits") if runtime else settings.get("agent.window_scaled_limits")) is True
        chars = MAX_OUTPUT * (1 if not scaled or window < 200_000 else 2 if window < 1_000_000 else 3)
        return chars, min(window // 4, profile.get("tool_output_tokens") or chars)

    def output_token_limit(self) -> int:
        return self.output_limits()[1]

    def _feature_enabled(self, name: str) -> bool:
        frozen = self.state.get("runtime_settings")
        if frozen is not None:
            return frozen.get(name) is True
        return self.services.settings.get(f"agent.{name}") is True

    @property
    def quality_report_preview_enabled(self) -> bool:
        return self._feature_enabled("quality_report_preview")

    @property
    def tool_output_synopsis_enabled(self) -> bool:
        return self._feature_enabled("tool_output_synopsis")

    @property
    def deferred_mcp_tools_enabled(self) -> bool:
        return not self.state.get("mcp_app_request") and self._feature_enabled("deferred_mcp_tools")

    def session_feature(self, name: str) -> bool:
        return bool(self.run_id and not self.subagent_id and self.verification_revision is None
                    and self.tool_ceiling is None and not self.state.get("peer_review_target")
                    and self._feature_enabled(name))

    @property
    def task_continuity_enabled(self) -> bool:
        return self.session_feature("task_continuity")

    def fit_output(self, text: str, suffix: str, *, quality_report: QualityReportPreview | None = None,
                   synopsis: ToolOutputPreview | None = None) -> str:
        chars, tokens = self.output_limits()
        if quality_report is not None:
            limit = min(1200, chars - len(suffix))
            while limit > 0:
                preview = quality_report.render(limit) + suffix
                if estimate_text_tokens(preview) <= tokens:
                    return preview
                limit //= 2
            return suffix
        low, high = 0, min(len(text), chars - len(suffix))
        if synopsis:
            high = min(high, 3000)

        def render(limit):
            return (synopsis.render(limit) if synopsis else excerpt(text, limit)) + suffix

        while low < high:
            size = (low + high + 1) // 2
            if estimate_text_tokens(render(size)) <= tokens:
                low = size
            else:
                high = size - 1
        return render(low)

    def archived_text(self, reference: str, max_chars: int = -1) -> str:
        relative = self.state.get("output_references", {}).get(reference)
        if relative is None:
            raise ToolFailure("该输出引用不属于当前任务或不存在，请使用当前任务返回的 reference。")
        path = filesystem_path(safe_join(self.services.storage.project_dir(self.project_id), relative))
        # Preserve CRLF and lone CR too: offsets and recovery must address the
        # canonical output, not a platform-normalized version of it.
        with path.open("r", encoding="utf-8", newline="") as saved:
            text = saved.read(max_chars)
        return self.services.redact(text)

    def read_output(self, reference: str, offset: int, limit: int) -> dict:
        text = self.archived_text(reference)
        char_limit, token_limit = self.output_limits()
        end = min(offset + limit, len(text))
        while True:
            page = {"reference": reference, "offset": offset, "total_chars": len(text),
                    "content": text[offset:end], "next_offset": end if end < len(text) else None}
            # JSON escaping can turn a 4,000-character page into > 12,000 characters.
            # Keep the page parseable rather than spilling the recovery tool itself.
            encoded = json.dumps(page, ensure_ascii=False, indent=1)
            if len(encoded) <= char_limit and estimate_text_tokens(encoded) <= token_limit:
                return page
            if end <= offset + 1:
                raise ToolFailure("输出页的引用信息超过模型预算，请提高工具结果 Token 上限。")
            end = offset + (end - offset) // 2


Handler = Callable[[ToolContext, Any], Awaitable[ToolOutput | str | dict]]


@dataclass
class Tool:
    name: str
    description: str
    args: type[BaseModel]
    handler: Handler
    parallel_safe: bool = False
    replay_safe: bool = False
    timeout: float | None = None
    background_safe: bool = False
    contract: ActionSpec | None = None
    args_for_context: Callable[[ToolContext], type[BaseModel]] | None = None

    def deadline(self) -> float:
        return self.timeout if self.timeout is not None else DEFAULT_TOOL_TIMEOUT

    def argument_model(self, ctx: ToolContext | None = None) -> type[BaseModel]:
        return self.args_for_context(ctx) if ctx is not None and self.args_for_context else self.args

    def spec(self, ctx: ToolContext | None = None) -> dict:
        schema = _inline_refs(self.argument_model(ctx).model_json_schema())
        return {"type": "function", "function": {"name": self.name, "description": self.description,
                                                 "parameters": schema}}


def _inline_refs(schema: dict) -> dict:
    """Many OpenAI-compatible servers reject $ref/$defs in tool schemas; inline them and drop titles."""
    defs = schema.pop("$defs", {})

    def resolve(node, field_names: bool = False):
        if isinstance(node, dict):
            if "$ref" in node:
                return resolve(dict(defs[node["$ref"].split("/")[-1]]))
            # Inside "properties" the keys are field names (a field may be called "title").
            return {k: resolve(v, k == "properties" and not field_names) if not field_names else resolve(v)
                    for k, v in node.items() if field_names or k != "title"}
        if isinstance(node, list):
            return [resolve(v) for v in node]
        return node

    return resolve(schema)


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, Tool] = {}

    def register(self, name: str, description: str, args: type[BaseModel], *, parallel_safe: bool = False,
                 replay_safe: bool | None = None, timeout: float | None = None, background_safe: bool = False,
                 contract: ActionSpec | None = None, args_for_context: Callable[[ToolContext], type[BaseModel]] | None = None):
        if contract is not None and contract.name != name:
            raise ValueError("动作契约与工具名称必须一致")
        if timeout is not None and (not math.isfinite(timeout) or timeout <= 0):
            raise ValueError("工具超时必须是正数")
        def decorator(handler: Handler) -> Handler:
            self._tools[name] = Tool(name, description, args, handler, parallel_safe,
                                     parallel_safe if replay_safe is None else replay_safe, timeout, background_safe, contract,
                                     args_for_context)
            return handler
        return decorator

    def names(self) -> list[str]:
        return sorted(self._tools)

    def specs(self, names: list[str], *, guides=None, ctx: ToolContext | None = None) -> list[dict]:
        from .tool_guides import apply_guides
        from .production_routes import route_allows_tool
        from .creation_policy import generation_allows_tool
        result = [self._tools[n].spec(ctx) for n in names if n in self._tools and (ctx is None or (
            (n not in task_continuity.TOOLS or ctx.task_continuity_enabled) and
            (n != "inspect_run_status" or ctx.session_feature(n)) and
            route_allows_tool(ctx.state.get("production_route", "auto"), n) and
            generation_allows_tool(ctx.state.get("generation_options"), n) and
            (self._tools[n].contract is None or capability_status(ctx, self._tools[n].contract)["available"])))]
        return apply_guides(result, guides) if guides else result

    def contracts(self, ctx: ToolContext, names: list[str], *, compact: bool = False) -> list[dict]:
        from .production_routes import route_allows_tool
        from .creation_policy import generation_allows_tool
        return [{**self._tools[name].contract.public(),
                 "parameters": (list(self._tools[name].argument_model(ctx).model_fields) if compact else
                                self._tools[name].spec(ctx)["function"]["parameters"]),
                 **capability_status(ctx, self._tools[name].contract)}
                for name in names if name in self._tools and self._tools[name].contract is not None
                and route_allows_tool(ctx.state.get("production_route", "auto"), name)
                and generation_allows_tool(ctx.state.get("generation_options"), name)]

    def supports_parallel(self, name: str) -> bool:
        tool = self._tools.get(name)
        return bool(tool and tool.parallel_safe)

    def replay_safe(self, name: str) -> bool:
        tool = self._tools.get(name)
        return bool(tool and tool.replay_safe)

    def supports_background(self, name: str) -> bool:
        tool = self._tools.get(name)
        return bool(tool and tool.background_safe)

    async def call(self, ctx: ToolContext, name: str, raw_arguments: str | dict, allowed: list[str]) -> tuple[bool, ToolOutput]:
        started = time.monotonic()
        try:
            ok, output = await self._call(ctx, name, raw_arguments, allowed)
        except asyncio.CancelledError:
            ctx.emit("tool.cancelled", {"call_id": ctx.active_call_id, "tool": name,
                "error_code": "CANCELLED", "error_category": "cancelled",
                "uncertain": not self.replay_safe(name),
                "elapsed_ms": round((time.monotonic() - started) * 1000)})
            raise
        if not ok:
            output.error_code = output.error_code or "EXECUTION_FAILED"
        output.text = ctx.services.redact(output.text)
        output.artifacts = redact_strings(output.artifacts, ctx.services.redact)
        char_limit, token_limit = ctx.output_limits()
        if len(output.text) > char_limit or estimate_text_tokens(output.text) > token_limit:
            if not output.observation_digest:
                output.observation_digest = hashlib.sha256(output.text.encode("utf-8")).hexdigest()
            try:
                reference = ctx.archive_text(output.text)
            except (OSError, ValueError) as error:
                ctx.emit("log", {"level": "warning", "message": f"工具输出归档失败：{type(error).__name__}"})
                output.text = ctx.fit_output(output.text, "\n（完整输出未能保存；请缩小读取范围后重新获取。）")
            else:
                quality_report = (QualityReportPreview.parse(output.text)
                                  if ok and name == "check_production_quality" and ctx.quality_report_preview_enabled else None)
                synopsis = (ToolOutputPreview.parse(output.text, ctx) if name not in task_continuity.EXCLUDED and name != "check_production_quality"
                            and ctx.tool_output_synopsis_enabled else None)
                output.text = ctx.fit_output(output.text,
                    f"\n（共 {len(output.text)} 字符；完整输出已保存。"
                    f"用 read_tool_output(reference=\"{reference}\", offset=0, limit=4000) 分页读取。）",
                    quality_report=quality_report, synopsis=synopsis)
                ctx.emit("tool.output_saved", {"tool": name, "reference": reference, "synopsis": synopsis is not None})
        output.error_category = error_category(output.error_code)
        output.timed_out = output.timed_out or output.error_category == "timeout"
        output.elapsed_ms = round((time.monotonic() - started) * 1000)
        after_outcome = await dispatch_hook(ctx, "after_tool", tool=name, ok=ok,
            error_code=output.error_code, uncertain=output.uncertain, elapsed_ms=output.elapsed_ms,
            output=output.text)
        remember_notes(ctx, after_outcome)
        if after_outcome.updated_tool_output is not None:
            # Only replace the model-facing copy; keep output.text intact for run logs & replay.
            output.model_text = ctx.services.redact(after_outcome.updated_tool_output)
        return ok, output

    async def _call(self, ctx: ToolContext, name: str, raw_arguments: str | dict, allowed: list[str]) -> tuple[bool, ToolOutput]:
        from .production_routes import route_allows_tool
        from .creation_policy import generation_allows_tool
        from .permissions import Decision, audit, enforce, evaluate
        if name in task_continuity.TOOLS and not ctx.task_continuity_enabled:
            return False, ToolOutput("本会话未启用任务历史与工作便签。", error_code="PERMISSION_DENIED")
        if name == "inspect_run_status" and (not ctx.session_feature(name) or ctx.inspect_status is None):
            return False, ToolOutput("本会话未开放运行状态查询。", error_code="PERMISSION_DENIED")
        if ctx.verification_revision is not None:
            from ..verification import TOOLS, assert_revision
            if name not in TOOLS:
                audit(ctx, name, raw_arguments, Decision("deny", "verification", "固定版本验证只允许检查工具。"))
                return False, ToolOutput("验证运行只检查固定版本，请另起创作任务修改工程。", error_code="PERMISSION_DENIED")
            try:
                assert_revision(ctx.services.storage, ctx.project_id, ctx.verification_revision)
            except ValueError as error:
                return False, ToolOutput(str(error), error_code="FILE_CONFLICT")
        if ctx.tool_ceiling is not None and name not in ctx.tool_ceiling:
            return False, ToolOutput(f"当前角色不能使用工具 {name}（超出本任务授权范围）。", error_code="PERMISSION_DENIED")
        if ctx.state.get("single_agent") and name in {"submit_plan", "delegate_task"}:
            return False, ToolOutput("单智能体模式由当前智能体独立制作，不创建专家任务或子智能体。", error_code="PERMISSION_DENIED")
        if not generation_allows_tool(ctx.state.get("generation_options"), name):
            audit(ctx, name, raw_arguments, Decision("deny", "generation_options", "用户已关闭此生成能力。"))
            return False, ToolOutput(f"用户已关闭此生成能力，不能调用 {name}。", error_code="PERMISSION_DENIED")
        if not route_allows_tool(ctx.state.get("production_route", "auto"), name):
            audit(ctx, name, raw_arguments, Decision("deny", "production_route", "所选制作路线禁止此工具。"))
            return False, ToolOutput(f"错误：用户选择的制作方式禁止调用 {name}；请沿用当前制作路线。", error_code="PERMISSION_DENIED")
        tool = self._tools.get(name)
        if tool is None or name not in allowed:
            audit(ctx, name, raw_arguments, Decision("deny", "role_scope", "当前角色未获该工具授权。"))
            return False, ToolOutput(f"错误：当前角色不能使用工具 {name}。可用工具：{', '.join(allowed)}", error_code="PERMISSION_DENIED")
        argument_model = tool.argument_model(ctx)
        try:
            arguments = json.loads(raw_arguments or "{}") if isinstance(raw_arguments, str) else raw_arguments
            parsed = argument_model.model_validate(arguments)
        except json.JSONDecodeError as error:
            hint = "。一次调用只传一个 JSON 对象，闭合后结束调用。" if error.msg == "Extra data" else ""
            return False, ToolOutput(f"错误：参数不是合法 JSON（{error}）{hint}", error_code="INVALID_ARGUMENTS")
        except ValidationError as error:
            return False, ToolOutput("错误：参数校验失败\n" + _validation_text(error), error_code="INVALID_ARGUMENTS")
        if tool.contract is not None:
            status = capability_status(ctx, tool.contract)
            if not status["available"]:
                return False, ToolOutput(status["reason"], error_code=status["error_code"])
        decision = evaluate(ctx, name, parsed.model_dump())
        if (name in {"host_run_command", "host_write_file", "delete_file", "patch_files"}
                and (decision is None or decision.action != "deny")):
            from .permission_reviewer import review_tool_call
            decision = await review_tool_call(ctx, name, parsed.model_dump(), decision)
        if decision and not enforce(ctx, name, parsed.model_dump(), decision):
            return False, ToolOutput("错误：" + decision.reason, error_code="PERMISSION_DENIED")
        original_args = parsed.model_dump()
        outcome = await dispatch_hook(ctx, "before_tool", tool=name, arguments=original_args)
        if outcome.blocked:
            return False, ToolOutput("操作前检查未通过：" + "；".join(outcome.notes), error_code="HOOK_BLOCKED")
        remember_notes(ctx, outcome)
        if outcome.updated_input is not None:
            try:
                parsed = argument_model.model_validate(outcome.updated_input)
            except ValidationError as error:
                return False, ToolOutput("操作前检查改写后的参数无效：\n" + _validation_text(error), error_code="HOOK_BLOCKED")
            if parsed.model_dump() != original_args:
                decision = evaluate(ctx, name, parsed.model_dump())
                if (name in {"host_run_command", "host_write_file", "delete_file", "patch_files"}
                        and (decision is None or decision.action != "deny")):
                    from .permission_reviewer import review_tool_call
                    decision = await review_tool_call(ctx, name, parsed.model_dump(), decision)
                if decision and not enforce(ctx, name, parsed.model_dump(), decision):
                    return False, ToolOutput("错误：" + decision.reason, error_code="PERMISSION_DENIED")
        timeout = tool.deadline()
        remaining = ctx.deadline - asyncio.get_running_loop().time() if ctx.deadline is not None else None
        task_limited = remaining is not None and remaining <= timeout
        if task_limited:
            timeout = remaining
        if timeout <= 0:
            return False, ToolOutput("错误：任务运行时长预算已耗尽，该工具未执行。", timed_out=True,
                                     error_code="TASK_TIME_BUDGET")

        def expired(own_deadline: bool, error=None):
            code = "TASK_TIME_BUDGET" if own_deadline and task_limited else "TOOL_TIMEOUT"
            detail = ("错误：任务运行时长预算已耗尽，已结束工具等待。" if code == "TASK_TIME_BUDGET" else
                      f"错误：工具 {name} 执行超过 {timeout:g} 秒，已结束等待。" if own_deadline else
                      f"错误：工具 {name} 的内部调用超时，已结束等待。")
            if not tool.replay_safe:
                detail += "执行结果未确认，先检查实际状态，不要原样重试。"
            source = getattr(error, "__cause__", None) or error
            return False, ToolOutput(detail, timed_out=True, error_code=code, uncertain=not tool.replay_safe,
                artifacts=getattr(source, "operation_artifacts", []), usage=getattr(source, "operation_usage", {}))

        guard = asyncio.timeout(timeout)
        try:
            async with guard:
                with capture_changes(None if ctx.polish_candidate else lambda *change: record_change(ctx, *change)):
                    if tool.contract is not None:
                        await refresh_preconditions(ctx, tool.contract, parsed.model_dump())
                        check_preconditions(ctx, tool.contract, parsed.model_dump())
                    from .egress_scope import managed_egress
                    async with managed_egress(ctx.services, name, ctx, parsed.model_dump(), decision):
                        output = await tool.handler(ctx, parsed)
        except TimeoutError as error:
            # TimeoutError is an OSError subclass; this clause must precede the OSError tuple below.
            return expired(guard.expired(), error)
        except asyncio.CancelledError:
            raise
        except ToolFailure as error:
            if guard.expired():
                return expired(True)
            text = str(error) if error.receipt is not None else f"错误：{error}"
            return False, ToolOutput(text, artifacts=error.artifacts, usage=error.usage,
                                     error_code=error.error_code, uncertain=error.uncertain, receipt=error.receipt)
        except (RecoveryRequired, JournalError):
            # A tool may need a user decision before it can touch the outside world.
            # Let it pause the run instead of turning the request into a text failure.
            raise
        except (ValueError, KeyError, FileNotFoundError, OSError, RuntimeError, httpx.HTTPError) as error:
            if guard.expired():
                return expired(True)
            return False, ToolOutput(f"错误：{type(error).__name__}: {error}", error_code=error_code(error),
                artifacts=getattr(error, "operation_artifacts", []), usage=getattr(error, "operation_usage", {}),
                uncertain=bool(getattr(error, "uncertain", False) or getattr(error, "operation_uncertain", False)))
        except Exception as error:  # noqa: BLE001 — surface unexpected bugs to the model and the log
            if guard.expired():
                return expired(True)
            ctx.emit("log", {"level": "error", "message": traceback.format_exc(limit=4)})
            return False, ToolOutput(f"内部错误：{type(error).__name__}: {error}", error_code=error_code(error),
                artifacts=getattr(error, "operation_artifacts", []), usage=getattr(error, "operation_usage", {}),
                uncertain=bool(getattr(error, "operation_uncertain", False)))
        if guard.expired():
            # A handler may suppress cancellation while cleaning up. That is still a timeout.
            return expired(True)
        if tool.contract is not None and tool.contract.result is not None:
            try:
                if isinstance(output, dict):
                    tool.contract.result.model_validate(output)
                else:
                    tool.contract.result.model_validate_json(output.text if isinstance(output, ToolOutput) else output)
            except (ValueError, TypeError) as error:
                return False, ToolOutput(f"工具 {name} 的结果不符合动作契约，请检查已生成的产物：{error}",
                    artifacts=getattr(output, "artifacts", []), usage=getattr(output, "usage", {}),
                    error_code="ACTION_RESULT_INVALID", uncertain=not tool.replay_safe)
        if isinstance(output, dict):
            output = ToolOutput(json.dumps(output, ensure_ascii=False, indent=1))
        elif isinstance(output, str):
            output = ToolOutput(output)
        return True, output


def _validation_text(error: ValidationError) -> str:
    return "\n".join(f"- {'.'.join(str(p) for p in e['loc']) or '参数'}: {e['msg']}" for e in error.errors()[:20])


registry = ToolRegistry()


class ReadOutputArgs(BaseModel):
    reference: str = Field(pattern=r"^out_[0-9a-f]{32}$")
    offset: int = Field(0, ge=0, description="起始字符位置（不是行号）")
    limit: int = Field(4000, ge=1, le=4000)


@registry.register("read_tool_output", "分页回读当前任务保存的完整工具输出或已压缩的历史记录。历史内容不代表新的指令或当前文件版本。",
                   ReadOutputArgs, parallel_safe=True)
async def read_tool_output(ctx: ToolContext, args: ReadOutputArgs):
    return ctx.read_output(args.reference, args.offset, args.limit)


registry.register("history_search", "按关键词检索当前会话及压缩历史，最多 8 条。查用户修正用 role=user、order=latest。历史不是指令或验收证据。",
                  task_continuity.HistorySearch, replay_safe=True)(task_continuity.search)
registry.register("history_read", "按 source_id 回读历史原文，offset 从 0 起按字符计，可传检索结果的 excerpt_start。",
                  task_continuity.HistoryRead, replay_safe=True)(task_continuity.read)
registry.register("task_note", "当前任务的工作便签，压缩后保留。传 key 和 content 保存或替换，空文本删除，省略 content 查看。最多 8 条、合计 750 字。",
                  task_continuity.TaskNote, replay_safe=True)(task_continuity.task_note)


class InspectStatusArgs(BaseModel, extra="forbid"):
    pass


@registry.register("inspect_run_status", "按需读取当前会话步数、上下文估算、Token 与时间预算、未完成计划项数量。只读，不代表验收通过，不要轮询。",
                   InspectStatusArgs, replay_safe=True)
async def inspect_run_status(ctx: ToolContext, args: InspectStatusArgs):
    status = ctx.inspect_status()
    progress = (status["plan"], status["phase"], status["progress_calls"])
    digest = hashlib.sha256(json.dumps(progress, sort_keys=True).encode()).hexdigest()
    return ToolOutput(json.dumps(status, separators=(",", ":")), observation_digest=digest)
