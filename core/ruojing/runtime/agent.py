"""One expert working one task, with explicit outcomes and opt-in tool parallelism."""
import asyncio
import contextlib
import hashlib
import json
import time
from dataclasses import asdict, dataclass, field, replace
from typing import Literal

from ..library import catalog_for, knowledge_for, indexed_knowledge_for
from ..llm import (ChatModel, LLMError, ToolCall, cache_creation_tokens, cached_tokens, prompt_cache_session,
                   supports_reasoning_control, tracked_chat)
from ..model_policy import ModelCapabilityError, connection_config, prepare_request, request_model, select_model, window_margin
from ..pricing import price_snapshot
from ..quality import PROFILES
from ..skill_context import request_skill_inputs
from .roles import Role
from .hooks import HookBlocked, dispatch as dispatch_hook, remember_notes, require as require_hook
from .tools import ToolContext, ToolOutput, ToolRegistry
from .source_context import batch_model_texts
from .native_images import (REFS_KEY as NATIVE_IMAGES_KEY, attach_native_images, native_vision_supported,
                            retire_native_images)
from .jobs import BACKGROUND_GUIDANCE, SessionJobs
from .inbox import DIRECTED_NOTE_HEADER, steering_text
from .routing import IN_SESSION_ESCALATION_REASONS, REOPEN_REASON_LABELS
from .budget import RunBudgetPause
from .context import (STEERING_HEADER, ContextLimitError, ContextWindow, estimate_tokens, model_context_window, model_output_ceiling,
                      model_messages, model_output_limit, request_size)
from .production_routes import route_allows_tool
from .creation_policy import expert_generation_tools, generation_allows_tool
from .rollout import JournalError, RecoveryRequired, RunPaused, SessionJournal, TaskQuestion, restore_state, rollout_dir, saved_state


TRUNCATED_REPLY = "（上一条回复未完整结束，其中的工具调用没有执行。）"
# 可纠正的结束方式：先追加一次提示让模型重来，超过次数才判为未完成/失败。
NUDGES = {
    "model_length": (2, "上一条回复超出输出长度上限被截断，其中的工具调用均未执行。"
                        "请减少本批调用和参数长度，先交付一个完整的小章节或可运行模块，再分段补充。"
                        "已有内容用小范围 edit_file 修改，不重复重写整份文件；不要留下大量占位符。"
                        "若 submit_plan 被截断，精简任务数量与说明，但保留必需依赖和验收项。"),
    "model_content_filter": (1, "上一条回复被服务方内容审核拦截，未执行任何工具。请换用中性、专业的表述继续完成当前任务，"
                                "避免可能被判为敏感的措辞。"),
    "missing_stop_tool": (1, "本任务必须调用 {tools} 提交结构化结果后才算完成，仅回复文字无效。请现在调用该工具提交。"),
}
MULTIPART_WRITE_NUDGE = (
    "回复再次超出输出长度上限被截断，本批工具调用均未执行。若正在生成长文件，请改用以下分段写入流程：\n"
    "1. 新文件先用 write_file 写最小合法骨架，只放一个独占一行的唯一续写标记，例如 JS 的 /* PART-1 */，"
    "HTML 则用 <!-- PART-1 -->。已有文件先 read_file，保留现有内容，用 edit_file 在合适位置插入标记，不能覆盖成空骨架。\n"
    "2. 每轮只提交一次小范围 edit_file：old 精确匹配当前标记，new 为一小段完整实现及下一个唯一标记。"
    "例如替换 PART-1 所在注释为本段代码和 PART-2 注释；不要一次提交所有分段。"
    "等待本轮工具成功后才继续；发生版本冲突时先 read_file，再合并最新内容重试。\n"
    "3. 最后一段移除续写标记，read_file 核对没有 PART- 标记或未实现占位，再执行适用的校验；"
    "骨架或未填完的文件不能算交付完成。\n"
    "若截断的是 submit_plan 或其他结构化结果，请精简本批参数，保留必需依赖和验收项。"
)
# 参考 DeepSeek Harness 的 repeat-tool-reminder（未复制代码）：同一工具以完全相同的参数连续调用
# 达到这些次数时追加一条建议性提醒；不阻止调用，失败重复仍由 repeated_failures 纠正与终止。
REPEAT_THRESHOLDS = (3, 5, 8)
REPEAT_REMINDER = ("你在用完全相同的参数重复调用同一个工具。再次调用前请先分析上一次的结果："
                   "任务尚未完成时换一种方法或不同参数，不要重复同一调用。")
REPEAT_DETAILED = ("工具 {tool} 已连续 {count} 次以完全相同的参数调用，参数：{arguments}\n"
                   "重复调用不会得到新结果。请检查最近的工具输出，决定改用其他方法、收集不同的证据，"
                   "或如实说明阻碍并结束任务。")
# 成功返回时计入续跑进展的验证工具；失败的检查仍按工具失败处理，不续期。
VERIFY_TOOLS = frozenset({"engine_validate", "engine_run", "play_game"})
STEP_LIMIT_PROMPT = "已达到步数上限。请不要再调用工具，直接总结已完成的内容、产出文件和未完成的问题。"


@dataclass
class AgentResult:
    text: str
    artifacts: list[str] = field(default_factory=list)
    steps: int = 0
    usage: dict = field(default_factory=lambda: {"prompt_tokens": 0, "completion_tokens": 0})
    model_calls: list[dict] = field(default_factory=list)
    status: Literal["completed", "incomplete", "failed"] = "incomplete"
    termination_reason: str = "not_started"
    tool_errors: list[dict] = field(default_factory=list)
    diagnostics: dict = field(default_factory=lambda: {
        "context_compactions": 0, "model_retries": 0, "peak_request_chars": 0,
        "context_overflow_retries": 0, "summary_calls": 0, "summary_fallbacks": 0,
    })

    def record_tool_receipt(self, data):
        self.artifacts.extend(path for path in data.get("artifacts", ()) if path not in self.artifacts)
        if not data["ok"]:
            self.tool_errors.append(dict(call_id=data["call"]["id"], tool=data["call"]["name"], error=data["text"]))


class Agent:
    def __init__(self, role: Role, model: ChatModel, registry: ToolRegistry, ctx: ToolContext, *,
                 system: str, max_steps: int = 24, stop_tools: frozenset[str] = frozenset(),
                 model_purpose: str = "task", reopen: dict | None = None):
        self.role = role
        # 协调器要求在原会话续跑：{"round": 第几次, "limit": 上限}，只接续因步数用完而结束的会话。
        self.reopen = reopen
        self.model = model
        self.model_purpose = model_purpose
        self.registry = registry
        self.ctx = ctx
        self.system = system
        self.max_steps = max_steps
        self.base_max_steps = max_steps
        self.stop_tools = stop_tools
        self.allowed_tools = [name for name in role.tools if name != "discover_tools"]
        if ctx.publish_execution_plan is not None and "update_execution_plan" in registry.names():
            self.allowed_tools.append("update_execution_plan")
        self.allowed_tools.extend(name for name in expert_generation_tools(role, ctx.state.get("generation_options"))
                                  if name in registry.names() and name not in self.allowed_tools)
        if ctx.permission_mode == "full" and role.id != "producer":
            from .permissions import HOST_TOOLS
            self.allowed_tools.extend(name for name in sorted(HOST_TOOLS)
                                      if name in registry.names() and name not in self.allowed_tools)
        if ctx.state.get("character_stage"):
            self.allowed_tools.extend(name for name in ("submit_character_stage", "view_image", "generate_image", "ask_user", "inspect_character_avatar", "export_character_avatar", "export_character_motion")
                                      if name in registry.names() and name not in self.allowed_tools)
        if "read_tool_output" in registry.names() and "read_tool_output" not in self.allowed_tools:
            self.allowed_tools.append("read_tool_output")
        # 有任务的运行（含单专家）共享团队笔记，笔记会沉淀进项目记忆；规划阶段没有笔记。
        if "team_notes" in ctx.state:
            self.allowed_tools.extend(name for name in ("read_notes", "post_note")
                                      if name in registry.names() and name not in self.allowed_tools)
        # 有按需目录，或预先选定的 Skill 附带资料时，才提供 use_skill。
        pinned_refs = any(item.get("references") and (not item["roles"] or role.id in item["roles"]) for item in ctx.state.get("skills", []))
        if "use_skill" in registry.names() and "use_skill" not in self.allowed_tools and (catalog_for(ctx.state, role.id) or pinned_refs):
            self.allowed_tools.append("use_skill")
        if knowledge_for(ctx.state, role.id) or indexed_knowledge_for(ctx.state, role.id):
            self.allowed_tools.extend(name for name in ("search_knowledge", "read_knowledge")
                                      if name in registry.names() and name not in self.allowed_tools)
        if ctx.state.get("game_wiki_enabled") and ctx.state.get("game_wiki_revision"):
            if "search_game_wiki" in registry.names() and "search_game_wiki" not in self.allowed_tools:
                self.allowed_tools.append("search_game_wiki")
        else:
            self.allowed_tools = [name for name in self.allowed_tools if name not in {"search_game_wiki", "search_godot_wiki"}]
        settings = ctx.state.get("runtime_settings") or ctx.services.settings.section("agent")
        self.model_limits = tuple(ctx.services.settings.get("llm.model_limits", ()) or ())
        self.context = ContextWindow(int(settings.get("context_budget", 160_000)), model_limits=self.model_limits,
                                     scale_to_window=settings.get("window_scaled_limits") is True)
        self.status_line = settings.get("status_line") is True
        self.native_images = settings.get("native_image_input") is True
        self.token_factor = 1.0
        self._route_token_factors = {}
        self.max_parallel_tools = int(settings.get("max_parallel_tools", 4))
        self.llm_compaction = bool(settings.get("llm_compaction", True))
        self.max_context_retries = int(settings.get("max_context_retries", 3))
        self.max_continuations = int(settings.get("max_continuations", 1))
        self.web_wrap_up_limits = settings.get("web_wrap_up_limits", True)
        self.directed_team_notes = settings.get("directed_team_notes") is True
        self.max_task_output_tokens = int(settings.get("max_task_output_tokens", 262144))
        self.max_task_seconds = int(settings.get("max_task_seconds", 1800))
        quality = ctx.state.get("production", {}).get("id")
        self.continuation_step_cap = int(PROFILES.get(quality, {}).get("step_cap", 100))
        # call_id → (预热时的调用, 暂存的 state 写入, 任务)
        self._prewarmed: dict[str, tuple[ToolCall, dict, asyncio.Task]] = {}
        self._output_escalated = False  # 最近一次模型请求是否使用了截断后提高的输出上限
        library = getattr(ctx.services, "library", None)
        from ..tools.builtin import available_mcps
        if library and available_mcps(ctx):
            self.allowed_tools.extend(["mcp_list_tools", "mcp_call_tool"])
        # Blender 实时通道在「扩展」中启用后才下发给角色。
        if not (library and library.blender_rt()["enabled"]):
            self.allowed_tools = [name for name in self.allowed_tools if not name.startswith("blender_rt_")]
        self.allowed_tools = [name for name in self.allowed_tools
                              if route_allows_tool(ctx.state.get("production_route", "auto"), name)
                              and generation_allows_tool(ctx.state.get("generation_options"), name)]
        # 画布节点可以收窄 MCP 授权：空列表表示本任务不授权 MCP，mcp:服务/工具 限定到具体工具。
        if (task_tools := ctx.state.get("task_tools")) is not None:
            from ..mcp_apps import canvas_allowlist
            allow = canvas_allowlist(task_tools)
            ctx.state["mcp_allowlist"] = allow
            if not allow:
                self.allowed_tools = [name for name in self.allowed_tools if not name.startswith("mcp_")]
        if ctx.state.get("peer_review_target"):
            from .peer_review import REVIEW_TOOLS
            self.allowed_tools = [name for name in self.allowed_tools if name in {*REVIEW_TOOLS, "read_tool_output"}]
        if ctx.tool_ceiling is not None:
            self.allowed_tools = [name for name in self.allowed_tools if name in ctx.tool_ceiling]
        ctx.delegation_tools = frozenset(self.allowed_tools)
        if (ctx.delegate_task is not None and not ctx.subagent_id and not ctx.state.get("peer_review_target")
                and ctx.verification_revision is None
                and (ctx.tool_ceiling is None or "delegate_task" in ctx.tool_ceiling)
                and int(settings.get("max_subagents", 0)) > 0 and "delegate_task" in registry.names()):
            self.allowed_tools.append("delegate_task")
        if ctx.state.get("tool_profile") == "dsl_repair":
            excluded = {"prepare_sprite", "list_assets", "import_asset", "engine_export", "delete_file", "delegate_task"}
            self.allowed_tools = [name for name in self.allowed_tools if name not in excluded]
            ctx.delegation_tools = frozenset(self.allowed_tools)
        from ..tools.discovery import OPTIONAL
        self.optional_tools = OPTIONAL.intersection(self.allowed_tools) - self.stop_tools
        # A craft specialist's own tools are frequent on their stage. Restricted tasks keep their explicit schemas.
        if (settings.get("on_demand_tools") is True and self.optional_tools and "discover_tools" in registry.names()
                and ctx.tool_ceiling is None and ctx.verification_revision is None and not ctx.state.get("peer_review_target")
                and not ctx.state.get("character_stage") and role.id not in {"modeler", "artist"}):
            self.allowed_tools.append("discover_tools")

    def _tool_specs(self):
        specs = self.registry.specs(self.allowed_tools, guides=self.ctx.harness.tool_guides if self.ctx.harness else None,
                                    ctx=self.ctx)
        if not self.directed_team_notes:
            for spec in specs:
                if spec["function"]["name"] == "post_note":
                    props = spec["function"].get("parameters", {}).get("properties")
                    if isinstance(props, dict):
                        props.pop("mention_task_ids", None)
                        props.pop("mention_roles", None)
        if "discover_tools" not in self.allowed_tools:
            return specs
        loaded = self.ctx.state.get("loaded_tools", ())
        catalog = {spec["function"]["name"]: spec["function"]["description"].split("\n", 1)[0]
                   for spec in specs if spec["function"]["name"] in self.optional_tools}
        self.ctx.state["discoverable_tools"] = catalog
        visible = [spec for spec in specs if spec["function"]["name"] not in catalog or spec["function"]["name"] in loaded]
        loader = next(spec["function"] for spec in visible if spec["function"]["name"] == "discover_tools")
        if catalog:
            loader["description"] += " 当前目录：" + "、".join(catalog)
        else:
            visible = [spec for spec in visible if spec["function"] is not loader]
        return visible

    def _call_scope(self):
        if "discover_tools" not in self.allowed_tools:
            return self.allowed_tools
        # A model may guess a hidden name in the same batch as its load request.
        # Accept only schemas from the request that produced this batch, including after recovery.
        presented = self.execution.get("presented_tools", ())
        return [name for name in self.allowed_tools if name in presented]

    @property
    def messages(self):
        """The provider transcript, without checkpoint-only fields."""
        return model_messages(self._history)

    def append_tool_result(self, message, call, ok, output):
        images = {NATIVE_IMAGES_KEY: output.images} if ok and output.images else {}
        self._history.append({**message, **images, "_tool_outcome": output.summary_outcome(call, ok)})
        if images:
            retire_native_images(self._history)

    async def run(self, task: str) -> AgentResult:
        self.journal = None
        if self.ctx.run_id:
            identity = {"project_id": self.ctx.project_id, "run_id": self.ctx.run_id,
                        "session_id": self.ctx.session_id or self.ctx.task_id or f"role:{self.role.id}",
                        "role": self.role.id}
            self.journal = SessionJournal(rollout_dir(self.ctx.services.storage, self.ctx.project_id, self.ctx.run_id),
                                          identity, redact=self.ctx.services.redact)
        result = AgentResult(text="")
        self.execution = {"phase": "sample", "step": 1, "next_call": 0, "calls": [],
                          "failures": [], "successes": 0, "previous_failures": None, "repeated_failures": 0}
        if initial_note_seen := int(self.ctx.state.get("initial_note_seen", 0) or 0):
            self.execution["note_seen"] = initial_note_seen
        system = self.system
        if "delegate_task" in self.allowed_tools:
            from .subagents import DELEGATION_GUIDANCE
            system += "\n" + DELEGATION_GUIDANCE
        if any(self.registry.supports_background(name) for name in self.allowed_tools):
            system += "\n" + BACKGROUND_GUIDANCE
        if "update_execution_plan" in self.allowed_tools:
            system += ("\n跨模块需求先查看工程，再用 update_execution_plan 列出几个可验证的步骤，在同一会话继续制作。"
                       "单处文案、样式或数值等局部修改直接执行。发现依赖变化、验证失败或收到补充要求时，调整剩余步骤并说明原因。"
                       "每项工作沿用原 ID，只在计划实际变化时更新。用 update_execution_plan({}) 回读最新计划。"
                       "验证成功后引用实际引擎检查或试玩报告，再按本轮要求完成交付。")
        self._history = [{"role": "system", "content": system}, {"role": "user", "content": task}]
        self._journaled: list[str] = []  # 已写入日志的消息（逐条序列化），用于只追加变化的后缀
        if self.journal:
            finished = self.journal.finished()
            reopening = finished is not None and self._reopens(finished)
            if finished and not reopening:
                restore_state(self.ctx, finished["state"])
                self._publish_execution_plan()
                return AgentResult(**finished["result"])
            snapshot = self.journal.snapshot()
            if snapshot:
                self._history = snapshot["messages"]
                for index, outcome in snapshot.get("tool_outcomes", {}).items():
                    self._history[index]["_tool_outcome"] = outcome
                self._journaled = [self._encode(message) for message in self._history]
                self.journal.restore_tool_outcomes(self._history)
                self.execution = snapshot["execution"]
                if phase := self.execution.get("budget_phase"):
                    self._enter_budget_phase(phase, announce=False)
                if self.execution.pop("escalate_output", False):
                    self.execution["length_retry"] = self.execution.get("length_recoveries", 1)
                result = AgentResult(**snapshot["result"])
                self.max_steps = snapshot["max_steps"]
                # New permissions may remove tools; recovery must not grant them back.
                self.allowed_tools = [name for name in snapshot["allowed_tools"] if name in self.allowed_tools]
                self.stop_tools = frozenset(snapshot["stop_tools"])
                restore_state(self.ctx, snapshot["state"])
                self.context.summary = snapshot["summary"]
                index = snapshot["checkpoint_index"]
                self.context.checkpoint = self._history[index] if index is not None else None
                result.diagnostics["resumptions"] = result.diagnostics.get("resumptions", 0) + 1
                # Replay runtime facts in DURABLE completion order, not model order.
                last_checkpoint = max(e["seq"] for e in self.journal.events if e["type"] == "checkpoint")
                for event in self.journal.events:
                    if event["seq"] > last_checkpoint and event["type"] == "tool.completed":
                        restore_state(self.ctx, event["data"]["state"])
                    elif event["seq"] > last_checkpoint and event["type"] == "model.call":
                        result.model_calls.append(json.loads(json.dumps(event["data"])))
                self.ctx.emit("agent.resumed", {"step": self.execution["step"]})
                if reopening:
                    # 结束记录已含步数上限总结的用量和其后的工具结果，以它为准，不再叠加上面回放的事件。
                    result = AgentResult(**finished["result"])
                    restore_state(self.ctx, finished["state"])
                    self._reopen(result)
            elif self.journal.events:
                raise JournalError("执行日志缺少初始检查点，无法推断已执行步骤")
        self._publish_execution_plan()
        self.result = result
        self.ctx.delegation_tools = frozenset(self.allowed_tools) - {"delegate_task"}
        self.ctx.record_permission = (lambda record: self.journal.append("permission.decided", record)) if self.journal else None
        self.ctx.record_model_call = self._record_tool_model_call
        # Look-only tools may hand images straight to this expert instead of the separate vision model.
        self.ctx.native_image_input = self.native_images
        self._elapsed_base = float(self.execution.get("elapsed_seconds", 0))
        self._started = time.monotonic()
        if self.journal and (pending := self.journal.pending(self.registry)):
            raise RecoveryRequired("中断时有工具尚未确认执行结果，请检查恢复选项后继续。", pending)
        self.jobs = SessionJobs(self)
        try:
            result = await self._run(task, result)
            for correction in range(2):
                if result.status != "completed":
                    break
                if "engine_validate" in self.allowed_tools:
                    validation_tool, action = "engine_validate", "validate"
                elif "dsl_check" in self.allowed_tools and self.ctx.project["engine"] == "dsl":
                    validation_tool, action = "dsl_check", "check"
                else:
                    validation_tool, action = None, None
                check = self.ctx.state.get("engine_checks", {}).get(action, {})
                outcome = await dispatch_hook(self.ctx, "before_finish", status=result.status, native=True,
                    changed_files=[item["path"] for item in self.ctx.state.get("file_changes", [])],
                    validation_tool=validation_tool,
                    validation_current=bool(check.get("ok") and check.get("revision") ==
                                            self.ctx.services.storage.game_revision(self.ctx.project_id)))
                if not outcome.blocked:
                    break
                result.status, result.termination_reason = "incomplete", "hook_blocked"
                result.text = "；".join(outcome.notes)
                if correction:
                    break
                if self.ctx.budget_phase in {None, "build"}:
                    self._advance_budget_phase()
                if self.execution["step"] >= self.max_steps:
                    break
                self._history.append({"role": "user", "content": "完成前检查：" + result.text})
                self.execution.update(phase="sample", step=self.execution["step"] + 1)
                result = await self._run(task, result)
        except RecoveryRequired as error:
            await self._drain_for_pause(error)
            raise
        except ContextLimitError as error:
            result.text = str(error)
            result.termination_reason = "context_limit"
        except HookBlocked as error:
            result.status, result.termination_reason, result.text = "incomplete", "hook_blocked", str(error)
        except LLMError as error:
            if error.code == "rate_limited" and self.journal:
                # 限流不是任务本身的失败：保留检查点并暂停运行，恢复后从这一步重新请求，不消耗重规划。
                pause = RunPaused(f"{error} 已保留成果和检查点，稍后继续本次运行即可。", "rate_limited")
                await self._drain_for_pause(pause)
                raise pause from None
            result.text = str(error)
            # 空响应在模型层已重试过；与循环内的空回复一致，记为未完成以便按能力不足升级模型。
            result.status = "incomplete" if error.code in {"empty_response", "task_token_budget", "task_time_budget", "build_budget"} else "failed"
            result.termination_reason = error.code
        finally:
            await self.jobs.close()
            await self._cancel_prewarmed()
            result.diagnostics["elapsed_seconds"] = round(self._elapsed(), 2)
            # 不同的写入、导入与成功校验次数；协调器据此判断原会话续跑前是否有新进展。
            result.diagnostics["progress_calls"] = len(self.execution.get("progress_calls", []))
            if self.ctx.report_usage:
                self.ctx.report_usage(result.usage, result.model_calls)
        if self.journal and (pending := self.journal.pending(self.registry)):
            if self.jobs:
                raise RecoveryRequired("后台任务执行结果尚未确认，请核对后继续。", pending)
            result.diagnostics["pending_calls"] = pending
            if result.status == "completed":
                result.status = "incomplete"
                result.termination_reason = "uncertain_tool"
                notice = "有工具执行结果未确认，本次任务不能标记为完成；请先检查实际状态，由后续修复任务处理。"
                result.text = (result.text + "\n\n" + notice).strip() if result.text else notice
        if self.journal:
            self.journal.append("finished", {"result": asdict(result), "state": saved_state(self.ctx)})
        return result

    def _reopens(self, finished) -> bool:
        """每一轮只接续一次：重启后再次执行同一轮时直接返回已有的结束记录，不重复追加步数。"""
        result = finished["result"]
        if not self.reopen or int(result.get("diagnostics", {}).get("session_resumes", 0)) >= int(self.reopen["round"]):
            return False
        reason = result.get("termination_reason")
        if self.reopen.get("kind") == "model_escalation":
            return (reason in IN_SESSION_ESCALATION_REASONS
                    or (self.reopen.get("task_reason") == "missing_artifacts" and reason in {"final_response", "stop_tool"}))
        return reason == "max_steps"

    def _reopen(self, result: AgentResult):
        """在原会话追加一轮初始步数（或原地切换更强模型继续），替代重新规划后另开会话从头读取工程。用量、时长和续跑次数沿用原会话累计。"""
        round_no, extra = int(self.reopen["round"]), self.base_max_steps
        escalating = self.reopen.get("kind") == "model_escalation"
        was_final_summary = self.execution.get("phase") == "final_summary"
        # 去掉“不要再调用工具”的总结要求，其余历史原样保留，请求开头与最后一步相同，服务商才有机会命中缓存。
        index = next((i for i in range(len(self._history) - 1, -1, -1)
                      if self._history[i].get("role") == "user" and self._history[i].get("content") == STEP_LIMIT_PROMPT), None)
        if index is not None:
            del self._history[index]
        if escalating:
            # 切换模型时清除模型/协议绑定的原生思考签名与旧推理正文，避免新模型拒收跨模型签名块。
            for message in self._history:
                message.pop("_native_history", None)
                message.pop("reasoning_content", None)
            if (self._history and self._history[-1].get("role") == "assistant"
                    and not self._history[-1].get("content") and not self._history[-1].get("tool_calls")):
                self._history.pop()
            self._release_web_wrap_up()
            for key in ("output_escalation_rejected", "length_retry", "length_recoveries", "nudges",
                        "context_attempt", "repeat", "repeat_due", "error_history", "web_wrap_up",
                        "web_wrap_up_continued"):
                self.execution.pop(key, None)
            self.execution["repeated_failures"] = 0
            self.execution["previous_failures"] = None
            if not was_final_summary:
                self.execution["step"] = int(self.execution.get("step", 1)) + 1
            self.max_steps = max(self.max_steps, int(self.execution["step"]) - 1 + extra)
            from_model = self.reopen.get("from_model", "")
            to_model = self.reopen.get("to_model", "")
            reason_code = self.reopen.get("task_reason") or result.termination_reason
            reason_label = REOPEN_REASON_LABELS.get(reason_code, reason_code)
            missing = self.reopen.get("missing_artifacts") or []
            missing_note = f"当前缺少必需产出文件：{', '.join(missing)}。" if missing else ""
            text = (f"已原地切换为更强模型（{from_model} → {to_model}）并保留原会话上下文继续本任务"
                    f"（原因：{reason_label}），追加 {extra} 步。{missing_note}"
                    "请直接基于已有上下文与工程文件完成剩余工作并验证；已读过且之后未修改的文件不必重读。")
            result.diagnostics["session_model_switches"] = int(result.diagnostics.get("session_model_switches", 0)) + 1
            recovery_event = {"message": text, "kind": "model_escalation", "max_steps": self.max_steps,
                              "from_model": from_model, "to_model": to_model, "reason": reason_code}
        else:
            text = (f"已在原会话为本任务追加 {extra} 步（第 {round_no}/{self.reopen['limit']} 次原会话续跑）。"
                    "在现有成果上继续完成剩余工作并验证；不要从头重新读取工程，已读过且之后未修改的文件不必重读。")
            self.max_steps = int(self.execution["step"]) - 1 + extra
            recovery_event = {"message": text, "kind": "session_resume", "max_steps": self.max_steps}
        self._history.append({"role": "user", "content": text})
        self.execution.update(phase="sample", calls=[], next_call=0)
        result.status, result.termination_reason = "incomplete", "model_escalation" if escalating else "session_resume"
        result.diagnostics["session_resumes"] = round_no
        self.result = result
        self.ctx.emit("agent.recovery", recovery_event)
        self._checkpoint()

    def _record_tool_model_call(self, record):
        # A cached budget response may be replayed after the tool's journal entry
        # was lost. Its stable request ID prevents charging the same request twice.
        if any(call.get("request_id") == record["request_id"] for call in self.result.model_calls):
            return
        if self.journal:
            self.journal.append("model.call", record)
        self.result.model_calls.append(record)
        if self.ctx.report_usage:
            self.ctx.report_usage(self.result.usage, self.result.model_calls)

    @staticmethod
    def _encode(message: dict) -> str:
        return json.dumps(message, ensure_ascii=False, sort_keys=True)

    async def _drain_for_pause(self, error):
        if self.ctx.request_pause and not isinstance(error, TaskQuestion):
            self.ctx.request_pause(error)
        # 已提交的后台工具先落盘；结果仍由原交付游标在恢复时接收。
        outcomes = await self.jobs.close(cancel=False)
        for outcome in outcomes:
            if isinstance(outcome, JournalError):
                raise outcome
        self._checkpoint()
        if isinstance(error, TaskQuestion):
            for outcome in outcomes:
                if isinstance(outcome, RecoveryRequired) and not isinstance(outcome, TaskQuestion):
                    raise outcome
            if self.journal:
                error.pending = self.journal.pending(self.registry)
                if any(item.get("scope") != "task" for item in error.pending):
                    raise RecoveryRequired("工具结果需要核对，已保存检查点。", error.pending)

    def _check_pause(self):
        self.ctx.check_pause()

    def _checkpoint(self):
        if hasattr(self, "_started"):
            self.execution["elapsed_seconds"] = self._elapsed()
        if self.journal:
            # 只记录与上次检查点不同的消息后缀：追加只写新消息，压缩改写历史时从首个变化处整段替换。
            encoded = [self._encode(message) for message in self._history]
            base, shared = 0, min(len(encoded), len(self._journaled))
            while base < shared and encoded[base] == self._journaled[base]:
                base += 1
            self.journal.append("checkpoint", {
                "base": base, "tail": self._history[base:], "execution": self.execution, "result": asdict(self.result),
                "state": saved_state(self.ctx), "summary": self.context.summary,
                "checkpoint_index": next((i for i, message in enumerate(self._history)
                                          if message is self.context.checkpoint), None),
                "max_steps": self.max_steps, "allowed_tools": self.allowed_tools,
                "stop_tools": sorted(self.stop_tools),
            })
            self._journaled = encoded

    def _receive_steering(self) -> bool:
        pending = [item for item in (self.ctx.steering() if self.ctx.steering else [])
                   if item.get("status", "queued") != "withdrawn"
                   and item["seq"] > self.execution.get("steering_seen", 0)]
        if not pending:
            return False
        self.execution.pop("length_retry", None)
        self._release_web_wrap_up()
        self.execution.pop("web_wrap_up", None)
        self.execution.pop("web_wrap_up_continued", None)
        # 已有证据不能用来限制用户刚追加的工作。
        self.execution["web_wrap_up_ignored_revisions"] = list({
            entry.get("revision") for entry in self.ctx.state.get("playtests", {}).values()})
        self._history.append({"role": "user", "content":
            STEERING_HEADER +
            "先检查已有成果，在当前职责内调整工作，不能仅在总结中复述要求。\n\n" +
            "\n\n".join(f"[{item['seq']}] {steering_text(item)}" for item in pending)})
        self.execution["steering_seen"] = pending[-1]["seq"]
        reader = self.ctx.session_id or self.ctx.task_id or self.role.id
        for item in pending:
            item["received"] = True
            readers = item.setdefault("received_by", [])
            if reader not in readers:
                readers.append(reader)
        self.execution.pop("repeat", None)  # 新要求下再次调用同一工具不算原地打转
        self.execution.pop("error_history", None)
        self.execution["repeated_failures"] = 0
        self.execution["previous_failures"] = None
        step = int(self.execution.get("step", 1))
        cap = max(self.max_steps, self.base_max_steps * 2, step + 12)
        bonus = max(12, self.base_max_steps // 2)
        self.max_steps = min(cap, max(self.max_steps + bonus, step + self.base_max_steps - 1))
        self.result.diagnostics["steering_revision"] = pending[-1]["seq"]
        self._checkpoint()  # The cursor and messages are persisted together before inference.
        self.ctx.emit("agent.steered", {"ids": [item["id"] for item in pending],
                                       "revision": pending[-1]["seq"], "max_steps": self.max_steps,
                                       "reader": reader})
        return True

    def _has_steering(self) -> bool:
        return any(item.get("status", "queued") != "withdrawn"
                   and item["seq"] > self.execution.get("steering_seen", 0)
                   for item in (self.ctx.steering() if self.ctx.steering else []))

    def _pending_directed_notes(self) -> list[dict]:
        if not self.directed_team_notes or not self.ctx.directed_notes:
            return []
        seen = int(self.execution.get("note_seen", 0))
        return [item for item in self.ctx.directed_notes() if int(item.get("seq", 0)) > seen]

    def _has_directed_notes(self) -> bool:
        return bool(self._pending_directed_notes())

    def _receive_directed_notes(self) -> bool:
        pending = self._pending_directed_notes()
        if not pending:
            return False
        from ..tools.builtin import format_notes
        body = format_notes(pending, self.ctx.roles, self.ctx.run_id)
        self._history.append({"role": "user", "content": (
            DIRECTED_NOTE_HEADER + "\n\n" + body +
            "\n\n请核对上述约定并在当前职责内采纳；若与已有实现冲突，及时调整或用 post_note 回复说明。"
        )})
        self.execution["note_seen"] = int(pending[-1]["seq"])
        reader = self.ctx.session_id or self.ctx.task_id or self.role.id
        if self.ctx.mark_note_received:
            for item in pending:
                self.ctx.mark_note_received(int(item["seq"]), reader)
        self.result.diagnostics["directed_notes_received"] = (
            int(self.result.diagnostics.get("directed_notes_received", 0)) + len(pending)
        )
        self._checkpoint()
        self.ctx.emit("agent.note_delivered", {
            "seqs": [int(item["seq"]) for item in pending],
            "count": len(pending),
            "from_tasks": list(dict.fromkeys(item.get("task_id") for item in pending if item.get("task_id"))),
            "reader": reader,
        })
        return True

    async def _cancel_prewarmed(self):
        if not self._prewarmed:
            return
        tasks = [task for _, _, task in self._prewarmed.values()]
        self._prewarmed.clear()
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _discard_prewarmed(self, call_id: str):
        if entry := self._prewarmed.pop(call_id, None):
            entry[2].cancel()
            with contextlib.suppress(BaseException):
                await entry[2]

    async def _run(self, task: str, result: AgentResult) -> AgentResult:
        self.ctx.output_model, self.ctx.output_model_key = self._request_model(self.model_purpose)
        self.ctx.reported_windows = self.execution.setdefault("reported_windows", {})
        messages, state = self._history, self.execution
        tools = self._tool_specs()
        system_messages = [message for message in messages if message.get("role") == "system"]
        result.diagnostics["prompt_budget"] = dict(
            system_chars=sum(len(str(message.get("content", ""))) for message in system_messages),
            system_tokens=estimate_tokens(system_messages), tool_schema_tokens=estimate_tokens([], tools),
            system_and_tools_tokens=estimate_tokens(system_messages, tools), tool_count=len(tools), estimated=True)
        while True:
            self._check_pause()
            if state["phase"] == "sample" and self.jobs:
                await self.jobs.collect()
            if state["phase"] == "sample":
                self._receive_steering()
                self._receive_directed_notes()
                self._remind_web_wrap_up()
                if not self.jobs and not self._has_steering() and (delivery := self._budget_delivery()):
                    status, detail = delivery
                    if status == "completed":
                        result.status, result.termination_reason = "completed", "verified_delivery"
                        result.text = "最终版本已通过工程校验、运行检查和双端试玩。"
                        return result
                    if self.ctx.budget_phase == "verify" and self._advance_budget_phase(delivery_error=detail):
                        continue
            if state["step"] > self.max_steps and not self._continue_budget():
                if (not state.get("budget_phase") and self.ctx.state.get("single_agent")
                        and self.ctx.state.get("file_changes") and self._advance_budget_phase()):
                    continue
                break
            result.steps = state["step"]
            if state["phase"] == "sample":
                tools = self._tool_specs()
                if "discover_tools" in self.allowed_tools:
                    state["presented_tools"] = [spec["function"]["name"] for spec in tools]
                self._check_budget()
                self._remind_budget()
                self._checkpoint()
                try:
                    reply = await self._sample(messages, tools, result)
                except LLMError as error:
                    if error.code != "build_budget" or not self._advance_budget_phase():
                        raise
                    continue
                retry_depth = state.pop("length_retry", 0)
                if self.jobs and await self.jobs.collect():
                    # New observations invalidate a final answer or tool decision
                    # sampled before those observations reached the context.
                    await self._cancel_prewarmed()
                    continue
                if self._has_steering():
                    # Requirements changed during inference. No proposed tool has run yet.
                    await self._cancel_prewarmed()
                    self.ctx.emit("agent.message", {"text": "已收到补充要求，正在重新考虑下一步。"})
                    continue
                if (not reply.tool_calls and not self.jobs and reply.finish_reason not in {"length", "content_filter"}
                        and self._has_directed_notes() and state["step"] < self.max_steps):
                    # A parallel teammate sent a directed note during this final reply.
                    await self._cancel_prewarmed()
                    self.ctx.emit("agent.message", {"text": "已收到并行同伴发来的定向团队笔记，正在核对后继续。"})
                    state["step"] += 1
                    continue
                truncated = reply.finish_reason in {"length", "content_filter"}
                if truncated:
                    await self._cancel_prewarmed()
                assistant = {"role": "assistant", "content": reply.content or None}
                if truncated:
                    # 截断的工具调用不会执行，也不能留在历史里（协议要求每个调用都有结果）；
                    # 被审核拦截的原文不再回传，免得下一轮再次触发。
                    assistant["content"] = (TRUNCATED_REPLY if reply.finish_reason == "content_filter"
                                            else reply.content or TRUNCATED_REPLY)
                elif reply.tool_calls:
                    assistant["tool_calls"] = [{"id": c.id, "type": "function",
                                                "function": {"name": c.name, "arguments": c.arguments}}
                                               for c in reply.tool_calls]
                    if reply.native_history:
                        assistant["_native_history"] = reply.native_history
                    if reply.reasoning:
                        # DeepSeek 等思考模式要求工具调用轮次回传推理内容，缺失会被拒绝；新一轮用户消息后再清除。
                        assistant["reasoning_content"] = reply.reasoning
                messages.append(assistant)
                if reply.content:
                    self.ctx.emit("agent.message", {"text": reply.content})
                if truncated:
                    if self._nudge(f"model_{reply.finish_reason}", retry_depth=retry_depth):
                        continue
                    if reply.finish_reason == "length":
                        result.text = ("模型输出达到长度上限，本批工具未执行。请将文档或代码拆成多次较小写入；"
                                       "必要时提高模型最大输出 Token。")
                        if reply.content:
                            result.text += "\n\n未完成响应片段：\n" + reply.content.strip()
                    else:
                        result.text = (reply.content or "").strip() or "模型响应未完整结束。"
                    result.status = "failed" if reply.finish_reason == "content_filter" else "incomplete"
                    result.termination_reason = f"model_{reply.finish_reason}"
                    return result
                if not reply.tool_calls:
                    if self.jobs:
                        await self.jobs.wait()
                        continue
                    if self.ctx.budget_phase == "verify" and self._verification_found_failure() and self._advance_budget_phase():
                        continue
                    result.text = (reply.content or "").strip()
                    if not result.text:
                        result.text = "模型未返回任务结果。"
                        result.termination_reason = "empty_response"
                    elif self.stop_tools.intersection(self.allowed_tools):
                        if self._nudge("missing_stop_tool"):
                            continue
                        result.termination_reason = "missing_stop_tool"
                    else:
                        result.status = "completed"
                        result.termination_reason = "final_response"
                    return result
                state.update(phase="tools", calls=[asdict(c) for c in reply.tool_calls], next_call=0,
                             failures=[], successes=0, reply_text=reply.content)
                sample = result.model_calls[-1]
                if sample.get("length_retry") and sample.get("reasoning_effort") == "off" and not reply.reasoning:
                    state["end_non_thinking_turn"] = True
                # The complete model decision lands BEFORE any tool starts.
                self._checkpoint()
            calls = [ToolCall(**call) for call in state["calls"]]
            if self.journal:
                completed = [
                    record for index in range(len(calls))
                    if (record := self.journal.tool_record(f"{state['step']}:{index}"))
                    and record["type"] == "tool.completed" and record["data"].get("state")
                ]
                if completed:
                    # A batch can contain a completed write followed by a paused tool. The
                    # checkpoint predates the write, so the latest completed state (file
                    # revisions and task changes) must be restored before replaying outputs.
                    latest = max(completed, key=lambda record: record.get("seq", 0))
                    restore_state(self.ctx, latest["data"]["state"])
            while state["next_call"] < len(calls):
                self._check_pause()
                index = state["next_call"]
                current_key = f"{state['step']}:{index}"
                if self._has_steering() and not (self.journal and self.journal.tool_record(current_key)):
                    # Complete the protocol exchange without starting stale decisions.
                    # Durable calls still replay their real results after a restart.
                    await self._discard_prewarmed(calls[index].id)
                    messages.append({"role": "tool", "tool_call_id": calls[index].id,
                                     "_tool_outcome": {"call_id": calls[index].id, "tool": calls[index].name, "status": "未执行"},
                                     "content": "未执行：用户已追加要求，请先处理新要求后重新决定是否调用此工具。"})
                    state["next_call"] += 1
                    self._checkpoint()
                    continue
                batch = [calls[index]]
                if self._parallel_safe(batch[0]) and not self._has_steering():
                    while index + len(batch) < len(calls) and self._parallel_safe(calls[index + len(batch)]):
                        batch.append(calls[index + len(batch)])
                keys = [f"{state['step']}:{index + offset}" for offset in range(len(batch))]
                outputs = await self._calls(batch, keys)
                model_texts = batch_model_texts(batch, outputs)
                for call, (ok, output), model_text in zip(batch, outputs, model_texts):
                    if len(model_text) < len(output.text):
                        result.diagnostics["source_chars_saved"] = (result.diagnostics.get("source_chars_saved", 0)
                                                                   + len(output.text) - len(model_text))
                    self.append_tool_result({"role": "tool", "tool_call_id": call.id, "content": model_text},
                                            call, ok, output)
                    for key in ("prompt_tokens", "completion_tokens"):
                        result.usage[key] += int(output.usage.get(key, 0) or 0)
                    result.artifacts.extend(a for a in output.artifacts if a not in result.artifacts)
                    state["next_call"] += 1
                    if output.error_code == "BACKGROUND_PENDING":
                        continue  # Scheduling deferral is neither a tool failure nor a successful final report.
                    try:
                        args = json.dumps(json.loads(call.arguments), sort_keys=True, ensure_ascii=False)
                    except (ValueError, TypeError):
                        args = call.arguments
                    self._track_repeat(call.name, args)
                    if not ok:
                        result.tool_errors.append({"call_id": call.id, "tool": call.name, "error": output.text})
                        state["failures"].append([call.name, args, output.text])
                    else:
                        state["successes"] += 1
                        state.setdefault("successful_tools", []).append(call.name)
                        self._note_progress(call, args, output)
                    if output.uncertain:
                        result.text = output.text
                        result.status = "incomplete"
                        result.termination_reason = "uncertain_tool"
                        return result
                    if output.error_code == "TASK_TIME_BUDGET":
                        result.text = output.text
                        result.status = "incomplete"
                        result.termination_reason = "task_time_budget"
                        return result
                    if ok and call.name in self.stop_tools and not self._has_steering():
                        result.text = (state.get("reply_text") or "").strip() or output.text
                        result.status = "completed"
                        result.termination_reason = "stop_tool"
                        return result
                self._checkpoint()
            if self.status_line and state.get("status_step") != state["step"]:
                state["status_step"] = state["step"]
                if messages[-1]["role"] == "tool" and isinstance(messages[-1].get("content"), str):
                    messages[-1]["content"] += "\n\n" + self._status_text(tools)
            failures = state["failures"]
            signature = json.dumps(sorted(failures), ensure_ascii=False) if failures and not state["successes"] else None
            state["repeated_failures"] = (state["repeated_failures"] + 1
                                          if signature and signature == state["previous_failures"] else 1 if signature else 0)
            state["previous_failures"] = signature
            if state["repeated_failures"] == 3:
                guidance = "同样的工具调用已连续失败 3 次。请读取错误并换用不同参数或方法；不能继续时如实说明阻碍，不要重复本批调用。"
                messages.append({"role": "user", "content": guidance})
                self.ctx.emit("agent.recovery", {"message": guidance})
            elif state["repeated_failures"] >= 4:
                result.text = "相同工具调用在纠错提示后仍重复失败，任务未完成。最后错误：" + failures[-1][2][:1000]
                result.termination_reason = "repeated_tool_errors"
                return result
            if stalled := self._check_error_progress(failures):
                result.text = stalled
                result.termination_reason = "stalled_tool_errors"
                result.diagnostics["stalled_error_stops"] = 1
                return result
            due = state.pop("repeat_due", None)
            if due and state["repeated_failures"] < 3:  # 失败重复已有更强的纠错提示
                self._remind_repeat(due)
            if state.pop("end_non_thinking_turn", False) and messages[-1]["role"] == "tool":
                messages.append({"role": "user", "content": "截断恢复已结束。请根据刚收到的工具结果继续原任务。"})
            state.update(phase="sample", step=state["step"] + 1, calls=[], next_call=0)
        result.termination_reason = "max_steps"
        while self.jobs:
            await self.jobs.wait(allow_input=False)
            await self.jobs.collect()
        if state["phase"] != "final_summary":
            messages.append({"role": "user", "content": STEP_LIMIT_PROMPT})
            state["phase"] = "final_summary"
        self._checkpoint()
        try:
            self._receive_steering()
            # 与上一步相同的工具定义让请求开头保持不变，服务商才有机会命中缓存；换了模型就没有可复用的缓存。
            same_route = self._request_model(self.model_purpose) == self._request_model("summary")
            reply = await self._sample(messages, tools if same_route else None, result, purpose="summary")
            if reply.tool_calls and not (reply.content or "").strip():
                # 带着工具定义时模型仍可能无视要求去调用工具：调用不执行，改用不带工具的请求再要一次总结。
                reply = await self._sample(messages, None, result, purpose="summary")
            result.text = (reply.content or "").strip() or "已达到步数上限，未给出总结。"
        except (LLMError, ContextLimitError) as error:
            result.text = f"已达到步数上限，生成总结失败：{error}"
        return result

    def _elapsed(self) -> float:
        return self._elapsed_base + time.monotonic() - self._started

    def _tool_deadline(self) -> float:
        return asyncio.get_running_loop().time() + max(0.0, self.max_task_seconds - self._elapsed())

    def _output_spent(self) -> int:
        # Missing provider usage is conservatively charged at the request limit.
        return int(self.result.usage.get("completion_tokens", 0)) + sum(
            int(item.get("unreported_output_reserve", 0)) for item in self.result.model_calls)

    def _calibrate_tokens(self, messages, tools, reply):
        """Learn the gap between the local character estimate and provider-reported prompt tokens."""
        reported = reply.usage.get("prompt_tokens")
        if type(reported) is not int or reported <= 0:
            return
        estimated = estimate_tokens(messages, tools)
        if estimated < 200:
            return  # Too little text for a stable ratio.
        ratio = reported / estimated
        if not 0.25 <= ratio <= 4.0:
            return  # Implausible sample (fake transport or a provider counting bug) must not poison the estimate.
        self.token_factor = round(0.7 * self.token_factor + 0.3 * min(2.0, max(0.5, ratio)), 3)
        self.context.token_factor = self.token_factor

    def _advance_budget_phase(self, *, delivery_error="") -> bool:
        """Keep verification and repair in the same single-agent session."""
        if not self.ctx.state.get("single_agent") or self.ctx.token_budget is None:
            return False
        budget = self.ctx.token_budget.data
        if not (budget.get("verification_reserve") or budget.get("repair_reserve")):
            return False
        legacy = budget["version"] == 1
        transitions = {"build": "repair", "repair": "verify"} if legacy else {"build": "verify", "verify": "repair"}
        following = transitions.get(self.ctx.budget_phase or "build")
        if following is None or (not legacy and following == "repair"
                                 and not (delivery_error or self._verification_found_failure())):
            return False
        self._enter_budget_phase(following)
        if delivery_error:
            self._history.append({"role": "user", "content": "当前版本的验收缺项：" + delivery_error})
        return True

    def _budget_delivery(self):
        if self.ctx.budget_phase not in {"verify", "repair"} or not self.ctx.state.get("agent_game_gate"):
            return None
        from .agent_delivery import device_evidence, verify_agent_delivery
        ctx = self.ctx
        store = ctx.services.storage
        revision = store.game_revision(ctx.project_id)
        checks = ctx.state.get("engine_checks", {})
        if not all(checks.get(action, {}).get("ok") and checks[action].get("revision") == revision
                   for action in ("validate", "run")):
            return None
        contract = ctx.state["acceptance"]
        entries = list(ctx.state.get("playtests", {}).values())
        current = [entry for entry in entries if entry.get("revision") == revision]
        if any(device_evidence(device, current) for device in contract["web_coverage"]["devices"]):
            return None
        run = dict(id=ctx.run_id, project_id=ctx.project_id, acceptance=contract,
                   game_production=ctx.state.get("game_production"))
        task = dict(id=ctx.task_id, engine_checks=checks, playtests=entries)
        return verify_agent_delivery(store, run, [task])

    def _verification_found_failure(self):
        from ..playtesting import scenario_key
        revision = self.ctx.services.storage.game_revision(self.ctx.project_id)
        playtests = {scenario_key(row["scenario"]): row for row in self.ctx.state.get("playtests", {}).values()
                     if row.get("revision") == revision}
        return any(row.get("revision") == revision and row.get("ok") is False
                   for row in (*self.ctx.state.get("engine_checks", {}).values(), *playtests.values()))

    def _enter_budget_phase(self, phase, *, announce=True):
        from ..verification import TOOLS as VERIFICATION_TOOLS
        self.ctx.budget_phase = self.execution["budget_phase"] = phase
        if phase == "verify":
            self._build_permissions = self.ctx.tool_ceiling, self.allowed_tools, self.optional_tools
            self.ctx.tool_ceiling = (VERIFICATION_TOOLS if self.ctx.tool_ceiling is None
                                     else self.ctx.tool_ceiling & VERIFICATION_TOOLS)
            self.allowed_tools = [name for name in self.allowed_tools if name in self.ctx.tool_ceiling]
            self.optional_tools = frozenset()
        elif phase == "repair" and hasattr(self, "_build_permissions"):
            self.ctx.tool_ceiling, self.allowed_tools, self.optional_tools = self._build_permissions
            del self._build_permissions
        if not announce:
            self.max_steps = max(self.max_steps, self.execution.get("budget_phase_step_limit", 0))
            return
        if phase == "repair":
            text = ("现在进入修复阶段。依据已经记录的校验或试玩失败做最小修改。"
                    "每次修改后用 engine_validate 和原失败路线复验，最后对实际版本提交结果。")
        else:
            text = ("现在进入验证阶段。请在当前版本执行 engine_validate 和 engine_run，"
                    "用包含真实输入和预期状态的短路线试玩；完整游戏按验收清单分别跑桌面和手机。"
                    "记录通过的检查和可复现的失败。")
        self.max_steps = self.execution["budget_phase_step_limit"] = max(self.max_steps, self.execution["step"] + 5)
        self._history.append({"role": "user", "content": text})
        self.result.diagnostics.setdefault("budget_phases", []).append(dict(phase=phase, step=self.execution["step"]))
        self.ctx.emit("agent.budget", {"message": text, "kind": "budget_phase", "phase": phase})

    def _check_budget(self):
        if self._elapsed() >= self.max_task_seconds:
            raise LLMError("达到单任务运行时长预算，已保留成果，任务未完成。", code="task_time_budget")
        if self._output_spent() >= self.max_task_output_tokens:
            raise LLMError("达到单任务累计输出 Token 预算，已保留成果，任务未完成。", code="task_token_budget")

    def _status_text(self, tools) -> str:
        """追加在本步最后一条工具结果末尾的一行运行状态：只陈述事实，不给指令，也不改写更早的历史
        （做法参考 FreeHand 每轮的 status line，未复制代码）。"""
        state, result = self.execution, self.result
        window = model_context_window(self.ctx.output_model, default=0, overrides=self.model_limits,
                                      reported=state.get("reported_windows", {}).get(self.ctx.output_model_key))
        context = estimate_tokens(self.messages, tools, self.token_factor)
        reported = [call for call in result.model_calls if type(call.get("cached_tokens")) is int and call.get("prompt_tokens")]
        cached = (f"（缓存命中 {round(100 * sum(call['cached_tokens'] for call in reported) / sum(call['prompt_tokens'] for call in reported))}%）"
                  if reported else "")
        parts = [f"第 {state['step']}/{self.max_steps} 步",
                 f"上下文约 {context:,}" + (f" / {window:,}" if window else "") + " Token",
                 f"本任务输入 {result.usage['prompt_tokens']:,}{cached}、输出 {self._output_spent():,} / {self.max_task_output_tokens:,}"]
        if self.ctx.token_budget is not None and (budget := self.ctx.token_budget.snapshot())["limit"]:
            parts.append(f"整次运行预算 {budget['used']:,} / {budget['limit']:,}")
        parts.append(f"已用 {self._elapsed() / 60:.1f} / {self.max_task_seconds / 60:.0f} 分钟")
        return "[运行状态] " + " | ".join(parts)

    def _remind_budget(self):
        remaining = self.max_steps - self.execution["step"] + 1
        if (self.base_max_steps < 8 or remaining > 4 or self.execution.get("budget_reminded") == self.max_steps
                or "original_max_steps" in self.execution.get("web_wrap_up", {})):
            return
        text = (f"本阶段还剩 {remaining} 步。优先完成可运行的最小成果并验证；已有文件只做局部修改。"
                "不要继续大范围读取或重写，不得省略本任务要求的验收或结构化报告。")
        self._history.append({"role": "user", "content": text})
        self.execution["budget_reminded"] = self.max_steps
        self.ctx.emit("agent.budget", {"message": text, "remaining_steps": remaining})

    def _note_progress(self, call, arguments, output):
        # Reads and repeated identical writes cannot renew a task's budget.
        if self.registry.supports_parallel(call.name):
            return
        if call.name in VERIFY_TOOLS:
            # 收尾提醒要求先验证，成功返回的校验、运行与试玩同样算进展；指纹带工程版本，同一版本上重复检查不续期。
            arguments += "\0" + self.ctx.services.storage.game_revision(self.ctx.project_id)
        elif not output.artifacts and call.name not in {"edit_file", "patch_files", "delete_file", "import_asset"}:
            return
        key = hashlib.sha256(f"{call.name}\0{arguments}".encode()).hexdigest()
        seen = self.execution.setdefault("progress_calls", [])
        if key not in seen:
            seen.append(key)
            self.execution["last_progress_step"] = self.execution["step"]

    def _web_wrap_up_steps(self) -> tuple[int, str, str] | None:
        if (not self.web_wrap_up_limits or self.ctx.project.get("engine") != "web"
                or self.role.id in {"producer", "qa", "playtester"} or self.stop_tools.intersection(self.allowed_tools)):
            return None
        playtests = self.ctx.state.get("playtests") or {}
        if not playtests:
            return None
        from ..playtesting import CORE_AREAS, is_controlled_visual, scenario_key
        from ..tools.playtest import task_visual_ledger
        contract = self.ctx.state.get("acceptance") or {}
        coverage = contract.get("web_coverage")
        devices = set(coverage["devices"]) if coverage else {"desktop", "mobile"}
        required_areas = set(coverage["areas"]) if coverage else CORE_AREAS
        visual_ids = {item["id"] for item in contract.get("criteria", [])
                      if item.get("method") == "visual_review" and item.get("required", True)}
        play_ids = {item["id"] for item in contract.get("criteria", [])
                    if item.get("method") == "playtest" and item.get("required", True)}
        latest = {}
        by_rev: dict[str, list[dict]] = {}
        for entry in playtests.values():
            if entry.get("revision") and entry.get("device") in devices:
                by_rev.setdefault(entry["revision"], []).append(entry)
                if not is_controlled_visual(entry):
                    latest[entry["revision"], entry["device"], scenario_key(entry.get("scenario"))] = entry
        passed_revisions = []
        for revision, entries in by_rev.items():
            interactive = [entry for entry in latest.values() if entry["revision"] == revision]
            if (revision in self.execution.get("web_wrap_up_ignored_revisions", [])
                    or any(not entry.get("ok") for entry in interactive)
                    or not any(entry.get("visual_review") for entry in entries)):
                continue
            for device in devices:
                chosen = [entry for entry in interactive if entry["device"] == device]
                checks = [check for entry in chosen for check in entry.get("checks", [])]
                positive = [check for check in checks if check.get("passed") and check.get("operator") != "unchanged"]
                inputs = {action for entry in chosen for action in entry.get("input_actions", [])}
                assessments = [item for entry in entries if entry["device"] == device
                               for item in (entry.get("visual_review") or {}).get("assessments", [])]
                if (not required_areas <= {check.get("area") for check in positive}
                        or not play_ids <= {check.get("criterion_id") for check in checks if check.get("passed")}
                        or any(not check.get("passed") for check in checks)
                        or not inputs.intersection({"touch"} if device == "mobile" else {"key", "click"})
                        or not visual_ids <= {item["criterion_id"] for item in assessments if item.get("status") == "passed"}
                        or any(item.get("criterion_id") in visual_ids and item.get("status") != "passed" for item in assessments)):
                    break
            else:
                passed_revisions.append(revision)
        if not passed_revisions:
            return None
        if any(item.get("status", "open") == "open" and item.get("severity") in {"blocker", "major"}
               for item in task_visual_ledger(self.ctx)):
            return None
        current_rev = self.ctx.services.storage.game_revision(self.ctx.project_id)
        current_entries = by_rev.get(current_rev, [])
        if (any(not entry.get("ok") for entry in current_entries)
                or any(item.get("criterion_id") in visual_ids and item.get("status") != "passed"
                       for entry in current_entries for item in (entry.get("visual_review") or {}).get("assessments", []))
                or any(check.get("revision") == current_rev and not check.get("ok")
                       for check in self.ctx.state.get("engine_checks", {}).values())):
            return None
        if current_rev in passed_revisions:
            return (4, "当前工程版本目标设备试玩已通过且无阻塞级视觉缺陷，自动续跑 {extra} 步（第 {n}/{m} 次）用于最终校验与交付总结；请勿再为 minor/suggestion 改版重测。", current_rev)
        return (6, "此前工程版本目标设备试玩已通过且无阻塞级视觉缺陷，自动续跑 {extra} 步（第 {n}/{m} 次）完成当前版本的复验与交付总结；复验通过后直接总结，不再启动新一轮打磨。", passed_revisions[-1])

    def _release_web_wrap_up(self):
        wrap_up = self.execution.get("web_wrap_up", {})
        if "original_max_steps" in wrap_up:
            self.max_steps = max(self.max_steps, wrap_up.pop("original_max_steps"))
            wrap_up.pop("finish_step", None)

    def _remind_web_wrap_up(self):
        wrap_up = self._web_wrap_up_steps()
        if wrap_up is None:
            self._release_web_wrap_up()  # 真正的新失败仍须修复，不能用打磨限额跳过。
            return
        state = self.execution
        progress = state.get("web_wrap_up")
        if progress is None:
            state["web_wrap_up"] = {"revision": wrap_up[2]}
            text = ("已有工程版本目标设备功能试玩已通过，视觉评审只剩 minor/suggestion 或无问题。"
                    "当前版本若有修改须先复验；通过后优先直接交付。"
                    "可选样式微调最多合并做一轮，修改后复验，再将剩余建议写入交付总结，不再逐项改版重测。")
        elif wrap_up[0] == 4 and progress["revision"] != wrap_up[2] and "original_max_steps" not in progress:
            progress["original_max_steps"] = self.max_steps
            progress["finish_step"] = state["step"] + 3
            self.max_steps = min(self.max_steps, progress["finish_step"])
            self.result.diagnostics["web_polish_rounds"] = 1
            text = ("一轮样式微调已复验通过，进入收尾：最多使用剩余 4 步完成必要校验与交付总结。"
                    "将剩余 minor/suggestion 记录为可选建议，不再修改样式或启动新一轮视觉打磨。")
        else:
            return
        self._history.append({"role": "user", "content": text})
        self.ctx.emit("agent.budget", {"message": text, "kind": "web_wrap_up", "max_steps": self.max_steps})

    def _continue_budget(self) -> bool:
        state = self.execution
        used = int(state.get("continuations", 0))
        # Validation roles must submit their report; extensions cannot waive it.
        if (self.base_max_steps < 8 or used >= self.max_continuations or self.max_steps >= self.continuation_step_cap
                or state.get("phase") != "sample" or state.get("failures")
                or state["step"] - state.get("last_progress_step", -100) > 3
                or state.get("repeat", {}).get("count", 0) >= 3):
            return False
        self._check_budget()
        extra = min(self.base_max_steps, self.continuation_step_cap - self.max_steps)
        wrap_up = self._web_wrap_up_steps()
        if wrap_up is not None:
            if state.get("web_wrap_up_continued"):
                return False
            finish_step = state.get("web_wrap_up", {}).get("finish_step")
            extra = min(extra, finish_step - self.max_steps if finish_step is not None else wrap_up[0])
        if extra <= 0:
            return False
        self.max_steps += extra
        state["continuations"] = used + 1
        if wrap_up is not None:
            state["web_wrap_up_continued"] = True
        self.result.diagnostics["continuations"] = used + 1
        text = (wrap_up[1].format(extra=extra, n=used + 1, m=self.max_continuations) if wrap_up is not None
                else f"检测到近期有效产出，自动续跑 {extra} 步（第 {used + 1}/{self.max_continuations} 次）；继续现有成果并完成验证。")
        self._history.append({"role": "user", "content": text})
        self.ctx.emit("agent.recovery", {"message": text, "kind": "continuation", "max_steps": self.max_steps})
        self._checkpoint()
        return True

    def _escalated_limit(self, cfg, model, messages, tools, normal, window_key):
        """上一条回复被截断后，本次请求临时使用的输出上限；不适用时返回 None。"""
        if not self.execution.get("length_retry") or self.execution.get("output_escalation_rejected"):
            return None
        ceiling = model_output_ceiling(model, self.model_limits)
        if ceiling is None:
            return None  # 能力表里没有的模型不猜测，用户可在「模型能力表」补充
        # 输入加输出不能超过上下文窗口，否则会被当成上下文超限而触发无谓的压缩。
        window = model_context_window(model, overrides=self.model_limits,
                                      reported=self.execution.get("reported_windows", {}).get(window_key))
        room = window - window_margin(window) - estimate_tokens(messages, tools, factor=self.token_factor)
        limit = min(int(cfg.get("truncation_max_tokens", 0) or 0), ceiling, room)
        return limit if limit > normal else None

    def _nudge(self, reason: str, *, retry_depth: int = 0) -> bool:
        """追加一次纠正提示并进入下一步；次数用完或已到最后一步时返回 False。"""
        limit, text = NUDGES[reason]
        used = self.execution.setdefault("nudges", {})
        if used.get(reason, 0) >= limit or self.execution["step"] >= self.max_steps:
            return False
        used[reason] = used.get(reason, 0) + 1
        if reason == "model_length":
            if used[reason] == 2 and {"read_file", "write_file", "edit_file"}.issubset(self.allowed_tools):
                text = MULTIPART_WRITE_NUDGE
            self.execution["length_recoveries"] = used[reason]
            self.execution["length_retry"] = retry_depth + 1
            selected, source, cfg = self._model_route(self.model_purpose)
            cfg = connection_config(cfg, source)
            if (cfg.get("reasoning_effort", "auto") == "auto" and supports_reasoning_control(cfg["base_url"], selected)
                    and prepare_request(cfg, [], model=selected)[1] == "auto"):
                text += "自动模式已降低下一次请求的思考强度，优先生成完整工具参数。"
        text = text.format(tools="、".join(sorted(self.stop_tools.intersection(self.allowed_tools))))
        self._history.append({"role": "user", "content": text})
        self.result.diagnostics["nudges"] = self.result.diagnostics.get("nudges", 0) + 1
        self.ctx.emit("agent.recovery", {"message": text})
        self.execution.update(phase="sample", step=self.execution["step"] + 1)
        return True

    def _track_repeat(self, tool: str, arguments: str):
        """按模型顺序累计「同一工具 + 规范化参数」的连续次数；换成其他调用即重新计数。"""
        key = hashlib.sha256(f"{tool}\0{arguments}".encode()).hexdigest()
        chain = self.execution.get("repeat") or {}
        count = chain.get("count", 0) + 1 if chain.get("key") == key else 1
        self.execution["repeat"] = {"key": key, "count": count}
        if count in REPEAT_THRESHOLDS:
            self.execution["repeat_due"] = {"tool": tool, "count": count, "arguments": arguments[:500]}

    def _check_error_progress(self, failures: list) -> str | None:
        """A successful read must not hide recurring failures of a different tool.

        Count distinct model steps, not calls in a batch. A successful use of the
        failing tool resets its history; explicit user steering resets all of it.
        These counters are checkpointed with execution so restart cannot renew them.
        """
        state = self.execution
        step = state["step"]
        successful = set(state.pop("successful_tools", []))
        history = {key: value for key, value in state.get("error_history", {}).items()
                   if value["tool"] not in successful and value["steps"][-1] > step - 12}
        for tool, _arguments, error in failures:
            if tool in successful:
                continue
            detail = " ".join(error[:600].split())
            key = hashlib.sha256(f"{tool}\0{detail}".encode()).hexdigest()
            record = history.setdefault(key, {"tool": tool, "steps": [], "error": detail})
            record["steps"] = sorted({s for s in record["steps"] if s > step - 12} | {step})
        state["error_history"] = dict(sorted(history.items(), key=lambda item: item[1]["steps"][-1])[-32:])
        for record in history.values():
            if record["steps"][-1] != step:
                continue
            count = len(record["steps"])
            if count >= 4:
                return (f"工具 {record['tool']} 在最近 12 步内有 {count} 步出现相同错误，纠正后仍未解决，"
                        "已停止自动返工并保留已有成果。任务未完成。最后错误：" + record["error"])
            if count == 3 and state["repeated_failures"] < 3:
                text = (f"工具 {record['tool']} 已在最近 12 步内失败 3 次，错误相同。成功读取其他文件不能解决此问题。"
                        "请修正参数、定位具体原因或换用可用工具；同类失败再次出现时将停止自动返工。")
                self._history.append({"role": "user", "content": text})
                self.ctx.emit("agent.recovery", {"kind": "stalled_error", "message": text})
        return None

    def _remind_repeat(self, due: dict):
        text = REPEAT_REMINDER if due["count"] == REPEAT_THRESHOLDS[0] else REPEAT_DETAILED.format(**due)
        # 追加在本步全部工具结果之后，不改写已有历史，保持提示词缓存前缀稳定。
        self._history.append({"role": "user", "content": text})
        self.result.diagnostics["repeat_reminders"] = self.result.diagnostics.get("repeat_reminders", 0) + 1
        self.ctx.emit("agent.recovery", {"message": f"已连续 {due['count']} 次以相同参数调用 {due['tool']}，已提醒专家换用其他方法。"})

    @staticmethod
    def _drop_stale_reasoning(messages: list[dict]):
        """推理内容只需在当前工具调用链内回传；其后出现用户消息即进入新一轮，旧推理不再发送。"""
        last_user = next(i for i in range(len(messages) - 1, -1, -1) if messages[i]["role"] == "user")
        for message in messages[:last_user]:
            message.pop("reasoning_content", None)

    def _parallel_safe(self, call) -> bool:
        return (call.name not in self.stop_tools and not self.registry.supports_background(call.name)
                and self.registry.supports_parallel(call.name))

    async def _calls(self, calls, keys):
        if len(calls) == 1:
            call, key = calls[0], keys[0]
            # Source inspection/edits can overlap asset generation. Validation,
            # launch/export and final reports must observe completed assets.
            barriers = self.stop_tools | {"engine_validate", "engine_run", "engine_export", "bundle_web_game", "report_experience", "report_qa"}
            capacity = self.registry.supports_background(call.name) and key not in self.jobs.entries and len(self.jobs.entries) >= self.max_parallel_tools
            if self.jobs and (call.name in barriers or capacity):
                await self.jobs.wait()
                return [(False, ToolOutput("本次调用未执行：请先读取后台任务结果或用户新要求，再决定下一步。",
                                           error_code="BACKGROUND_PENDING"))]
            if self.registry.supports_background(call.name) and call.name in self._call_scope():
                return [await self.jobs.launch(call, key)]
            return [await self._call(call, key)]
        semaphore = asyncio.Semaphore(self.max_parallel_tools)
        pause = None

        async def bounded(call, key):
            nonlocal pause
            async with semaphore:
                if pause is not None:
                    raise pause
                try:
                    return await self._call(call, key)
                except RecoveryRequired as error:
                    if pause is None:
                        pause = error
                        if self.ctx.request_pause and not isinstance(error, TaskQuestion):
                            self.ctx.request_pause(error)
                    raise

        running = [asyncio.create_task(bounded(call, key)) for call, key in zip(calls, keys)]
        try:
            # gather preserves MODEL order even when completion events arrive in
            # reverse order. Mutations/stop tools remain barriers in the caller.
            return await asyncio.gather(*running)
        except RecoveryRequired:
            # Already started tools finish and journal their results before pausing.
            outcomes = await asyncio.gather(*running, return_exceptions=True)
            for outcome in outcomes:
                if isinstance(outcome, JournalError):
                    raise outcome
            raise
        except BaseException:
            # A failed/cancelled batch must not leave tool handlers writing after its task ends.
            for future in running:
                future.cancel()
            await asyncio.gather(*running, return_exceptions=True)
            raise

    async def _sample(self, messages, tools, result: AgentResult, *, purpose=None):
        self.ctx.output_model, self.ctx.output_model_key = self._request_model(purpose or self.model_purpose)

        async def retry(data):
            await self._cancel_prewarmed()
            nonlocal prewarm_barrier
            prewarm_barrier = False
            result.diagnostics["model_retries"] += 1
            self.ctx.emit("agent.retry", data)

        prewarm_barrier = False

        def on_tool_call(tc: ToolCall, _index: int):
            nonlocal prewarm_barrier
            if self.ctx.should_pause and self.ctx.should_pause():
                return
            if self.ctx.permission_mode == "ask":
                return  # Approval needs a committed call key and a recoverable journal entry.
            if self.ctx.harness is not None and self.ctx.harness.content.get("hooks"):
                return  # Configured lifecycle observers see committed calls only.
            if self.ctx.token_budget is not None:
                # Speculative model-backed tools must not reserve against an
                # uncommitted response or hold a lane while its parent is waiting.
                return
            if prewarm_barrier or not tools or self._has_steering():
                return
            if (not self._parallel_safe(tc) or not self.registry.replay_safe(tc.name)
                    or tc.name not in self._call_scope()):
                prewarm_barrier = True
                return
            if len(self._prewarmed) >= self.max_parallel_tools or tc.id in self._prewarmed:
                return
            staged: dict = {}
            call_ctx = replace(self.ctx, active_call_id=tc.id, active_tool=tc.name, staged_state=staged,
                               deadline=self._tool_deadline())
            self._prewarmed[tc.id] = (replace(tc), staged, asyncio.create_task(
                self.registry.call(call_ctx, tc.name, tc.arguments, self._call_scope())
            ))

        self._drop_stale_reasoning(messages)
        await self._compact(messages, tools, result, purpose=purpose)
        if self.execution.get("context_attempt", 0) > self.max_context_retries:
            raise ContextLimitError("保存的上下文恢复次数已超过当前上限。")
        for attempt in range(self.execution.get("context_attempt", 0), self.max_context_retries + 1):
            self._checkpoint()
            size = request_size(messages, tools)
            result.diagnostics["peak_request_chars"] = max(result.diagnostics["peak_request_chars"], size)
            try:
                async with self.ctx.lane("llm"):
                    # 总结请求带工具定义只为复用请求前缀，返回的调用不会执行，也不能提前预热。
                    options = dict(on_retry=retry, on_delta=lambda text: self.ctx.emit("agent.delta", {"text": text}),
                                   on_tool_call=on_tool_call if tools and purpose != "summary" else None)
                    try:
                        reply = await self._chat(messages, tools or None, result, purpose or self.model_purpose, **options)
                    except LLMError as error:
                        if error.code == "context_limit" or not self._output_escalated or error.status not in {400, 413, 422}:
                            raise
                        # 服务端不接受提高后的输出上限（内置上限表未逐一实测）：本任务不再尝试，按常规上限重发这一次。
                        self.execution["output_escalation_rejected"] = True
                        reply = await self._chat(messages, tools or None, result, purpose or self.model_purpose, **options)
                break
            except LLMError as error:
                await self._cancel_prewarmed()
                prewarm_barrier = False
                if error.code != "context_limit":
                    raise
                if attempt == self.max_context_retries:
                    raise ContextLimitError(f"模型上下文仍超限，已达到 {self.max_context_retries} 次压缩重试上限。") from error
                # Retry only inference, never the tool batch that produced history.
                # compact requires a strict size reduction or stops immediately.
                learned = False
                if error.context_window:
                    name = getattr(error, "window_key", None) or self.ctx.output_model_key
                    windows = self.execution.setdefault("reported_windows", {})
                    learned = name not in windows or error.context_window < windows[name]
                    if learned:
                        windows[name] = error.context_window
                # A newly reported window may only require a smaller output allowance.
                await self._compact(messages, tools, result, force=not learned, shrink_step=attempt, purpose=purpose)
                self.execution["context_attempt"] = attempt + 1
                result.diagnostics["context_overflow_retries"] += 1
                self.ctx.emit("agent.retry", {"kind": "context_overflow", "attempt": attempt + 1,
                                              "max_retries": self.max_context_retries, "delay_seconds": 0})
            except BaseException:
                await self._cancel_prewarmed()
                prewarm_barrier = False
                raise
        self.execution.pop("context_attempt", None)
        for key in ("prompt_tokens", "completion_tokens"):
            result.usage[key] += int(reply.usage.get(key, 0) or 0)
        return reply

    async def _chat(self, messages, tools, result, purpose, **kwargs):
        self._check_pause()
        self._check_budget()
        outcome = await dispatch_hook(self.ctx, "before_model", purpose=purpose, message_count=len(messages),
                                      tool_count=len(tools or []))
        require_hook(outcome)
        notes = [*self.ctx.state.pop("hook_notes", []), *outcome.notes]
        if notes:
            messages.append({"role": "user", "content": "运行时检查提醒：\n" + "\n".join(notes[-8:])})
            self._drop_stale_reasoning(messages)
        tier = self.ctx.state.get("model_tier")
        name, source, settings = self._model_route(purpose)
        selected = None if source == "llm.model" else name
        cfg = connection_config(settings, source)
        if cfg.get("managed_cloud"):
            name = selected = request_model(cfg, model_messages(messages))
        # Attach native image references to the agent's own request when the resolved model declares vision.
        if purpose == "summary":
            messages = model_messages(messages)  # Summaries read text; image references are dropped silently.
        else:
            native = self.native_images and native_vision_supported(cfg, selected or cfg["model"], self.model_limits)
            messages = model_messages(attach_native_images(messages, self.ctx.services.storage, self.ctx.project_id,
                                                            enabled=native))
        connection = cfg["base_url"] if cfg is not settings else None
        window_key = self._window_key(name, connection)
        self.token_factor = self._route_token_factors.get(window_key, 1.0)
        self.context.token_factor = self.token_factor
        provider = self.model
        if connection and (bind := getattr(provider, "for_connection", None)):
            provider = bind(cfg)
        remaining = self.max_task_output_tokens - self._output_spent()
        normal = int(kwargs.get("max_tokens") or cfg.get("max_tokens", 8192))
        # 摘要等辅助请求自带上限，不参与截断后的提升。
        raised = (None if purpose == "summary" or kwargs.get("max_tokens") else
                  self._escalated_limit(cfg, selected or cfg["model"], messages, tools, normal, window_key))
        self._output_escalated = raised is not None
        limit = min(raised or normal, remaining)
        limit = min(limit, model_output_limit(selected or cfg["model"], limit, self.model_limits))
        try:
            limit, effort = prepare_request(cfg, messages, tools, model=selected, max_tokens=limit,
                                            escalated=self._output_escalated, token_factor=self.token_factor,
                                            reported_window=self.execution.get("reported_windows", {}).get(window_key))
        except ModelCapabilityError as error:
            raise LLMError(str(error), code=error.code) from None
        kwargs["max_tokens"] = limit
        if self._output_escalated:
            kwargs["escalate_output"] = True  # 模型客户端据此放行高于常规上限的值
            result.diagnostics["output_escalations"] = result.diagnostics.get("output_escalations", 0) + 1
        record = dict(model=selected or cfg["model"], purpose=purpose,
                      role=self.role.id, tier=tier, status="interrupted", prompt_tokens=None,
                      completion_tokens=None, retries=0, pricing=price_snapshot(cfg, selected or cfg["model"]))
        if connection:
            record["connection"] = connection
        if supports_reasoning_control(cfg["base_url"], selected or cfg["model"]):
            if effort == "auto":
                effort = "high" if self.role.id in {"producer", "qa", "playtester"} or tier == "complex" else "low"
                if purpose == "summary":
                    effort = "off"
                elif retry_depth := self.execution.get("length_retry", 0):
                    record["length_retry"] = retry_depth
                    effort = "low" if effort == "high" and retry_depth == 1 else "off"
            kwargs["reasoning_effort"] = effort
        started = time.monotonic()
        paused = False
        output_reserve = 0 if self.ctx.token_budget is not None else limit

        def admitted(output):
            nonlocal output_reserve
            output_reserve = output

        session = self.ctx.session_id or self.ctx.task_id or f"role:{self.role.id}"
        try:
            with prompt_cache_session(self.ctx.project_id, self.ctx.run_id, session):
                async with asyncio.timeout(max(0.001, self.max_task_seconds - self._elapsed())):
                    if self.ctx.token_budget is None:
                        self._check_pause()
                        reply = await tracked_chat(record, provider, messages, tools, model=selected, **kwargs)
                    else:
                        reply = await self.ctx.token_budget.chat(provider, messages, tools,
                            identity=[self.ctx.session_id, "agent",
                                      sum(call.get("source") != "tool" for call in result.model_calls), purpose],
                            factor=self.token_factor, on_admitted=admitted, stage_id=self.ctx.budget_stage_id, role=self.role.id,
                            phase=self.ctx.budget_phase,
                            check_pause=self._check_pause,
                            accounting=record["pricing"], connection=connection,
                            on_accounting=record.update, model=selected or cfg["model"], **kwargs)
            self._calibrate_tokens(messages, tools, reply)
            self._route_token_factors[window_key] = self.token_factor
            record.update(status="completed", retries=reply.retries, finish_reason=reply.finish_reason,
                          reasoning_chars=len(reply.reasoning),
                          skill_inputs=request_skill_inputs(self.ctx.state, self.role.id, messages))
            if "discover_tools" in self.allowed_tools:
                record["loaded_tools"] = sorted(set(self.ctx.state.get("loaded_tools", ())).intersection(
                    spec["function"]["name"] for spec in tools or ()))
                record["discovery_round"] = any(call.name == "discover_tools" for call in reply.tool_calls)
            if "reasoning_effort" in kwargs:
                record["reasoning_effort"] = kwargs["reasoning_effort"]
            for key in ("prompt_tokens", "completion_tokens"):
                value = reply.usage.get(key)
                if type(value) is int and value >= 0:
                    record[key] = value
            if record["completion_tokens"] is None:
                record["unreported_output_reserve"] = output_reserve
            if (cached := cached_tokens(reply.usage)) is not None:
                record["cached_tokens"] = cached
            if (created := cache_creation_tokens(reply.usage)) is not None:
                record["cache_creation_tokens"] = created
            return reply
        except (RunBudgetPause, RunPaused):
            paused = True
            raise
        except TimeoutError:
            record.update(status="failed", error_code="task_time_budget", unreported_output_reserve=output_reserve)
            raise LLMError("达到单任务运行时长预算，已停止模型请求并保留成果。", code="task_time_budget") from None
        except LLMError as error:
            error.window_key = window_key
            record.update(status="failed", error_code=error.code)
            if error.rejected:  # 明确拒绝的请求用量为 0，而不是未知
                record.update(prompt_tokens=0, completion_tokens=0, http_status=error.status)
            elif error.code == "build_budget":  # 预算账本在发送前拒绝，服务商未收到请求
                record.update(prompt_tokens=0, completion_tokens=0)
            self.ctx.pause_for_provider_error(error)
            raise
        finally:
            if not paused:
                record["elapsed_ms"] = round((time.monotonic() - started) * 1000)
                result.model_calls.append(record)
                if self.ctx.report_usage:
                    self.ctx.report_usage(result.usage, result.model_calls)
                self.ctx.emit("agent.model_call", record)
                remember_notes(self.ctx, await dispatch_hook(self.ctx, "after_model", purpose=purpose,
                    status=record["status"], model=record["model"], elapsed_ms=record["elapsed_ms"]))

    def _publish_execution_plan(self):
        if self.ctx.publish_execution_plan is not None and (plan := self.ctx.state.get("execution_plan")):
            self.ctx.publish_execution_plan(plan)

    async def _call(self, call, key):
        self._check_pause()
        recorded = self.journal.tool_record(key) if self.journal else None
        if recorded and recorded["type"] == "tool.completed" and not recorded["data"].get("uncertain"):
            data = recorded["data"]
            text = self.ctx.services.redact(data["text"])
            output = ToolOutput(text, data["artifacts"], data.get("usage", {}),
                                data.get("timed_out", False), data.get("error_code"),
                                error_category=data.get("error_category"), elapsed_ms=data.get("elapsed_ms", 0),
                                receipt=data.get("receipt"), source_spans=data.get("source_spans", []) if text == data["text"] else [],
                                images=list(data.get("images") or []))
            self.ctx.emit("tool.completed", {"call_id": call.id, "tool": call.name, "ok": data["ok"],
                                            "output": output.text[:4000], "artifacts": output.artifacts, "replayed": True,
                                            "timed_out": output.timed_out, "error_code": output.error_code,
                                            "error_category": output.error_category, "elapsed_ms": output.elapsed_ms,
                                            "usage": output.usage, **({"receipt": output.receipt} if output.receipt is not None else {})})
            return data["ok"], output
        if recorded and recorded["type"] == "tool.resolved" and recorded["data"]["decision"] == "answer":
            output = ToolOutput(str(recorded["data"].get("value") or ""))
            if self.journal:
                self.journal.append("tool.completed", {"key": key, "ok": True, "text": output.text,
                                                       "artifacts": [], "usage": {}, "timed_out": False,
                                                       "state": saved_state(self.ctx)})
            self.ctx.emit("tool.completed", {"call_id": call.id, "tool": call.name, "ok": True,
                                             "output": output.text[:4000], "artifacts": [], "replayed": True})
            return True, output
        if (recorded and self.journal.unresolved(recorded)
                and (recorded["type"] != "tool.started" or not self.registry.replay_safe(call.name))):
            raise RecoveryRequired("工具执行状态尚未核对。",
                                   self.journal.pending(self.registry) if self.journal else [])
        skip = recorded and recorded["type"] == "tool.resolved" and recorded["data"]["decision"] == "skip"
        approval_target = (recorded["data"].get("approval_target")
                           if recorded and recorded["type"] == "tool.resolved" else None)
        if not skip and call.id not in self._prewarmed and self._elapsed() >= self.max_task_seconds:
            raise LLMError("达到单任务运行时长预算，该工具未执行，已保留成果。", code="task_time_budget")
        if self.journal and not skip:
            self.journal.append("tool.started", {"key": key, "call": asdict(call), "approval_target": approval_target})
        self.ctx.emit("tool.started", {"call_id": call.id, "tool": call.name,
                                       "arguments": self.ctx.services.redact(call.arguments)[:2000]})
        prewarmed = self._prewarmed.get(call.id)
        if prewarmed and (skip or (prewarmed[0].name, prewarmed[0].arguments) != (call.name, call.arguments)):
            # 最终参数与预热时不一致（或用户选择跳过）：丢弃预热结果及其暂存状态，按最终参数执行。
            await self._discard_prewarmed(call.id)
            prewarmed = None
        if skip:
            if call.name == "ask_user":
                ok, output = True, ToolOutput("用户选择跳过该问题。请基于现有信息继续，不要重复询问同一问题。")
            elif recorded["data"].get("reason") == "approval":
                ok, output = False, ToolOutput("用户拒绝了本次调用，工具未执行。请在已有授权范围内继续，不要重复申请同一操作。")
            else:
                ok, output = False, ToolOutput("错误：用户选择不重放中断调用，执行结果未确认。先检查实际状态，不得假定成功或原样重复操作。")
        elif prewarmed:
            del self._prewarmed[call.id]
            ok, output = await prewarmed[2]
            for state_key, value in prewarmed[1].items():
                if isinstance(value, dict):
                    self.ctx.state.setdefault(state_key, {}).update(value)
                else:
                    self.ctx.state[state_key] = value
            result_diag = self.result.diagnostics
            result_diag["prewarmed_tools"] = result_diag.get("prewarmed_tools", 0) + 1
        else:
            call_ctx = replace(self.ctx, active_call_id=call.id, active_tool=call.name,
                               deadline=self._tool_deadline(), approval_target=approval_target, active_call_key=key)
            try:
                ok, output = await self.registry.call(call_ctx, call.name, call.arguments, self._call_scope())
            except (RunBudgetPause, RunPaused) as error:
                if self.journal and (self.registry.replay_safe(call.name)
                                     or getattr(error, "deferred_tool", None) == call.name):
                    self.journal.append("tool.deferred", {"key": key, "call": asdict(call),
                        "reason": error.reason if isinstance(error, RunPaused) else "run_token_budget"})
                raise
            except RecoveryRequired as error:
                if self.journal and error.approval_target:
                    self.journal.append("tool.approval_required", {"key": key, "call": asdict(call),
                        "approval_target": error.approval_target, "message": str(error), "permission": error.permission})
                if self.journal and not error.pending:
                    error.pending = self.journal.pending(self.registry)
                raise
        uncertain = output.uncertain
        receipt = {"receipt": output.receipt} if output.receipt is not None else {}
        if ok and call.name in {"search_game_wiki", "search_godot_wiki"} and output.receipt:
            # A speculative read may be discarded. Publish only searches whose calls committed.
            self.ctx.state.setdefault("game_wiki_searches", []).append(output.receipt["game_wiki_search"])
        if output.timed_out:
            diagnostics = self.result.diagnostics
            diagnostics["tool_timeouts"] = diagnostics.get("tool_timeouts", 0) + 1
        if self.journal:
            self.journal.append("tool.completed", {"key": key, "call": asdict(call), "ok": ok, "text": output.text,
                                                   "artifacts": output.artifacts, "usage": output.usage,
                                                   "timed_out": output.timed_out, "error_code": output.error_code,
                                                   "error_category": output.error_category, "elapsed_ms": output.elapsed_ms,
                                                   "uncertain": uncertain, "approval_target": approval_target,
                                                   "state": saved_state(self.ctx), **receipt,
                                                   **({"source_spans": output.source_spans} if output.source_spans else {}),
                                                   **({"images": output.images} if output.images else {})})
        if ok and call.name == "update_execution_plan":
            self._publish_execution_plan()
        self.ctx.emit("tool.completed", {"call_id": call.id, "tool": call.name, "ok": ok, "output": output.text[:4000],
                                         "artifacts": output.artifacts, "timed_out": output.timed_out,
                                         "uncertain": uncertain, "error_code": output.error_code,
                                         "error_category": output.error_category, "elapsed_ms": output.elapsed_ms,
                                         "usage": output.usage, **receipt})
        if uncertain and self.journal:
            # The timeout outcome is durable, but its external effects still need a decision.
            # Pause before another tool/model call; never finalize this session as unresumable.
            self._checkpoint()
            raise RecoveryRequired("工具执行结果未确认；请检查恢复选项后继续。",
                                   self.journal.pending(self.registry))
        return ok, output

    def _model_route(self, purpose: str):
        state = self.ctx.state
        cfg = self.ctx.services.settings.section("llm")
        name, source = select_model(cfg, self.role.id, purpose, tier=state.get("model_tier"),
                                    override=state.get("model_override"), fusion=state.get("team_fusion"),
                                    supervision=state.get("fusion_supervision"))
        return name, source, cfg

    @staticmethod
    def _window_key(model, connection):
        # Keep historical default-model journals readable.
        return json.dumps([connection, model], ensure_ascii=False) if connection else model

    def _request_model(self, purpose):
        model, source, settings = self._model_route(purpose)
        cfg = connection_config(settings, source)
        return model, self._window_key(model, cfg["base_url"] if cfg is not settings else None)

    async def _compact(self, messages, tools, result, *, force=False, shrink_step: int = 0, purpose=None):
        async def summarize(history, max_tokens, *, reuse_tools=False):
            self.ctx.emit("agent.compacting", {"phase": "summary"})
            result.diagnostics["summary_calls"] += 1

            def retry(data):
                result.diagnostics["model_retries"] += 1
                self.ctx.emit("agent.retry", {**data, "purpose": "summary"})

            # A summary shares the global LLM lane, has bounded input/output/time,
            # emits no task deltas and cannot execute a provider's stray tool call.
            async with asyncio.timeout(60):
                async with self.ctx.lane("llm"):
                    reply = await self._chat(history, tools if reuse_tools else None, result, "summary",
                                             max_tokens=max_tokens, on_retry=retry)
            for key in ("prompt_tokens", "completion_tokens"):
                result.usage[key] += int(reply.usage.get(key, 0) or 0)
            return reply

        async def summarize_prefix(history, max_tokens):
            return await summarize(history, max_tokens, reuse_tools=True)

        selected, window_key = self._request_model(purpose or self.model_purpose)
        _, summary_key = self._request_model("summary")
        self.context.token_factor = self._route_token_factors.get(window_key, 1.0)
        normal = self.ctx.services.settings.get("llm.max_tokens", 8192)
        output_tokens = min(normal, model_output_limit(selected, normal, self.model_limits))
        try:
            data = await self.context.compact(messages, tools, self.ctx, result.artifacts, force=force,
                                              summarize=summarize if self.llm_compaction else None,
                                              model=selected, shrink_step=shrink_step, output_tokens=output_tokens,
                                              reported_window=self.execution.get("reported_windows", {}).get(window_key),
                                              summarize_prefix=(summarize_prefix if self.llm_compaction
                                                                and summary_key == window_key else None))
        except (OSError, ValueError) as error:
            raise ContextLimitError(f"历史记录无法保存，已停止压缩以保留原始信息：{type(error).__name__}") from error
        if data:
            result.diagnostics["context_compactions"] += 1
            if data.get("summary_mode") == "fallback" and self.llm_compaction:
                result.diagnostics["summary_fallbacks"] += 1
            self.ctx.emit("agent.compacted", data)
