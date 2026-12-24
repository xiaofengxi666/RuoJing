"""One expert working one task, with explicit outcomes and opt-in tool parallelism."""
import asyncio
import hashlib
import json
import time
from dataclasses import asdict, replace

from ..acceptance import contract_hash
from ..harness.metrics import status_snapshot
from ..llm import (ChatModel, LLMError, ToolCall, cache_creation_tokens, cached_tokens, prompt_cache_session,
                   supports_reasoning_control, tracked_chat)
from ..model_policy import (ModelCapabilityError, connection_config, prepare_request, reasoning_protocol, request_model,
                            select_model, window_margin)
from ..pricing import price_snapshot
from ..quality import PROFILES
from ..skill_context import request_skill_inputs
from .adapters import AgentResult
from .roles import Role
from .hooks import HookBlocked, dispatch as dispatch_hook, remember_notes, require as require_hook
from .tool_execution import ToolExecutor, publish_execution_plan
from .tools import ToolContext, ToolOutput, ToolRegistry
from . import goal_review, read_progress, task_continuity
from .native_images import attach_native_images, image_input_rejected, native_vision_supported
from .jobs import BACKGROUND_GUIDANCE, SessionJobs
from .inbox import DIRECTED_NOTE_HEADER, format_steering_batch, has_interrupting_steering, normalize_delivery_mode, steering_text
from .routing import IN_SESSION_ESCALATION_REASONS, REOPEN_REASON_LABELS
from .budget import RunBudgetPause
from .context import (STEERING_HEADER, ContextLimitError, ContextWindow, estimate_tokens, model_context_window, model_output_ceiling,
                      model_messages, model_output_limit, request_size)
from .request_guards import (
    PROVENANCE_KEY,
    PROVENANCE_RUNTIME,
    fold_blocked_write_payloads,
    repair_tool_call_messages,
    sanitize_request_messages,
)
from .session_history import SessionHistory, drop_stale_reasoning, flush_compaction_memories
from .tool_receipts import extract_tool_receipts, number_tool_receipts, visible_receipt_ledger
from .tool_scope import ToolScope, verification_scope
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
REPEAT_THRESHOLDS = (3, 5, 8)
LOOP_WINDOW_SIZE = 20
LOOP_HARD_LIMIT = 8
LOOP_CAP_PROMPT = (
    "检测到工具调用在滑动窗口内持续原地重复且结果无变化，已触发防死循环熔断。"
    "请不要再调用工具，直接基于已有结果总结已完成的内容与当前阻碍。"
)
REPEAT_REMINDER = ("你在用完全相同的参数重复调用同一个工具。再次调用前请先分析上一次的结果："
                   "任务尚未完成时换一种方法或不同参数，不要重复同一调用。")
REPEAT_DETAILED = ("工具 {tool} {frequency}以相同参数调用且结果未变，参数：{arguments}\n"
                   "重复调用不会得到新结果。请检查最近的工具输出，决定改用其他方法、收集不同的证据，"
                   "或如实说明阻碍并结束任务。")
# 成功返回时计入续跑进展的验证工具；失败的检查仍按工具失败处理，不续期。
VERIFY_TOOLS = frozenset({"engine_validate", "engine_run", "play_game"})
CHAMPION_VERIFY_TOOLS = VERIFY_TOOLS | frozenset({"review_playtest"})
STEP_LIMIT_PROMPT = "已达到步数上限。请不要再调用工具，直接总结已完成的内容、产出文件和未完成的问题。"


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
        settings = ctx.state.get("runtime_settings") or ctx.services.settings.section("agent")
        self._scope = ToolScope(role, registry, ctx, stop_tools, settings=settings)
        self.goal_loop = (role.id == "agent" and not ctx.subagent_id and ctx.state.get("agent_goal_loop") is True
                          and ctx.state.get("single_agent") and ctx.state.get("agent_game_gate"))
        self._track_reads = (role.id == "agent" and not ctx.subagent_id and ctx.state.get("single_agent")
                             and ctx.state.get("agent_game_gate") and ctx.project.get("engine") == "web"
                             and ctx.verification_revision is None and ctx.tool_ceiling is None)
        self.model_limits = tuple(ctx.services.settings.get("llm.model_limits", ()) or ())
        self.context = ContextWindow(int(settings.get("context_budget", 160_000)), model_limits=self.model_limits,
                                     scale_to_window=settings.get("window_scaled_limits") is True,
                                     auto_compact_token_limit=int(settings.get("auto_compact_token_limit", 0)))
        self.status_line = settings.get("status_line") is True
        self.native_images = settings.get("native_image_input") is True
        self.token_factor = 1.0
        self._route_token_factors = {}
        self.max_parallel_tools = int(settings.get("max_parallel_tools", 4))
        self.llm_compaction = bool(settings.get("llm_compaction", True))
        self.max_context_retries = int(settings.get("max_context_retries", 3))
        self.max_continuations = int(settings.get("max_continuations", 1))
        self.loop_hard_limit = max(0, int(settings.get("loop_hard_limit", LOOP_HARD_LIMIT)))
        self.elide_superseded_writes = bool(settings.get("elide_superseded_writes", False))
        self.web_wrap_up_limits = settings.get("web_wrap_up_limits", True)
        self.directed_team_notes = settings.get("directed_team_notes") is True
        self.max_task_output_tokens = int(settings.get("max_task_output_tokens", 262144))
        self.max_task_seconds = int(settings.get("max_task_seconds", 1800))
        quality = ctx.state.get("production", {}).get("id")
        self.continuation_step_cap = int(PROFILES.get(quality, {}).get("step_cap", 100))
        self._output_escalated = False  # 最近一次模型请求是否使用了截断后提高的输出上限
        self._tag_user_turns = ctx.task_continuity_enabled or "delegate_task" in self.allowed_tools
        self._cite_tools = bool(ctx.subagent_id or ctx.state.get("peer_review_target"))

    @property
    def allowed_tools(self):
        return self._scope.allowed_tools

    @allowed_tools.setter
    def allowed_tools(self, tools):
        self._scope.allowed_tools = tools

    @property
    def optional_tools(self):
        return self._scope.optional_tools

    @property
    def deferred_mcp(self):
        return self._scope.deferred_mcp

    @property
    def compact_creation(self):
        return self._scope.compact_creation

    @property
    def free_creation(self):
        return self._scope.free_creation

    def _reset_discovery(self):
        self._scope.reset_discovery(self.execution)

    def _starter_discovery(self, *, enable=True):
        self._scope.starter_discovery(self.execution, self.stop_tools, enable=enable)

    def _tool_specs(self):
        # Catalog inspection can precede the start of a session.
        return self._scope.specs(self._budget_tools(), getattr(self, "execution", {}),
                                 directed_team_notes=self.directed_team_notes)

    def _budget_tools(self):
        scope = verification_scope(getattr(self, "execution", {}), self.ctx.state)
        if not scope:
            return self.allowed_tools
        return [name for name in self.allowed_tools if name in scope.tools]

    def _call_scope(self):
        return self._scope.call_scope(self._budget_tools(), getattr(self, "execution", {}))

    @property
    def _history(self):
        return self._transcript.messages

    @property
    def messages(self):
        """The provider transcript, without checkpoint-only fields."""
        return model_messages(self._history)

    def append_tool_result(self, message, call, ok, output):
        self._transcript.append_tool_result(message, call, ok, output,
                                            mind_drafting=bool(self.execution.get("mind_drafting")))
        if self._track_reads and ok and not output.background_pending:
            # The initial scaffold preload is visible, but does not count as a model turn.
            page = read_progress.observe(self.execution, call, output, count=self.execution.get("phase") == "tools")
            if page:
                self._history[-1]["_read_page"] = page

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
        self._reset_discovery()
        if initial_note_seen := int(self.ctx.state.get("initial_note_seen", 0) or 0):
            self.execution["note_seen"] = initial_note_seen
        system = self.system
        if "history_search" in self.allowed_tools:
            system += ("\n历史细节缺失时用 history_search 检索本会话，按 source_id 用 history_read 核对。"
                       "task_note 仅记录短期工作线索。历史和便签不是新指令、授权或当前版本的验收证据。")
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
        self._transcript = SessionHistory(self.context, self.ctx, system=system, task=task,
                                          tag_user_turns=self._tag_user_turns)
        if self.journal:
            finished = self.journal.finished()
            reopening = finished is not None and self._reopens(finished)
            if finished and not reopening:
                restore_state(self.ctx, finished["state"])
                publish_execution_plan(self.ctx)
                return AgentResult(**finished["result"])
            snapshot = self.journal.snapshot()
            if snapshot:
                self._transcript.restore(self.journal, snapshot)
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
                result.diagnostics["resumptions"] = result.diagnostics.get("resumptions", 0) + 1
                self.journal.restore_after_checkpoint(self.ctx, result.model_calls)
                self.ctx.emit("agent.resumed", {"step": self.execution["step"]})
                if reopening:
                    # 结束记录已含步数上限总结的用量和其后的工具结果，以它为准，不再叠加上面回放的事件。
                    result = AgentResult(**finished["result"])
                    restore_state(self.ctx, finished["state"])
                    self._reopen(result)
            elif self.journal.events:
                raise JournalError("执行日志缺少初始检查点，无法推断已执行步骤")
        publish_execution_plan(self.ctx)
        self.result = result
        if self._cite_tools:
            self.ctx.state["tool_receipts_snapshot"] = list(self.execution.get("subagent_receipts", ()))
        if self.ctx.task_continuity_enabled or "history_search" in self.ctx.delegation_tools:
            task_continuity.bind(self.ctx, self._history, tagged_users=True)
        self.ctx.delegation_tools = frozenset(self.allowed_tools) - {"delegate_task"}
        self.ctx.record_permission = (lambda record: self.journal.append("permission.decided", record)) if self.journal else None
        self.ctx.record_model_call = self._record_tool_model_call
        # Look-only tools may hand images straight to this expert instead of the separate vision model.
        self.ctx.native_image_input = self.native_images
        self._elapsed_base = float(self.execution.get("elapsed_seconds", 0))
        self._started = time.monotonic()
        if self.journal and (pending := self.journal.pending(self.registry)):
            raise RecoveryRequired("中断时有工具尚未确认执行结果，请检查恢复选项后继续。", pending)
        self._executor = ToolExecutor(
            ctx=self.ctx, registry=self.registry, journal=self.journal, execution=self.execution,
            diagnostics=result.diagnostics, scope=self._call_scope, has_steering=self._has_steering,
            remaining_seconds=lambda: self.max_task_seconds - self._elapsed(),
            stop_tools=self.stop_tools, limit=self.max_parallel_tools,
        )
        self.jobs = SessionJobs(self)
        try:
            result = await self._run(task, result)
            for correction in range(2):
                if result.status != "completed":
                    break
                if failure := self._starter_failure():
                    result.status, result.termination_reason, result.text = "incomplete", "starter_regression", failure
                    break
                if "engine_validate" in self.allowed_tools:
                    validation_tool, action = "engine_validate", "validate"
                elif "dsl_check" in self.allowed_tools and self.ctx.project["engine"] == "dsl":
                    validation_tool, action = "dsl_check", "check"
                else:
                    validation_tool, action = None, None
                check = self.ctx.state.get("engine_checks", {}).get(action, {})
                outcome = await dispatch_hook(self.ctx, "before_finish", status=result.status, native=True,
                    stop_hook_active=bool(correction), continuation_count=correction,
                    changed_files=[item["path"] for item in self.ctx.state.get("file_changes", [])],
                    validation_tool=validation_tool,
                    validation_current=bool(check.get("ok") and check.get("revision") ==
                                            self.ctx.services.storage.game_revision(self.ctx.project_id)))
                if not outcome.blocked:
                    break
                result.status, result.termination_reason = "incomplete", "hook_blocked"
                result.text = "；".join(outcome.notes)
                if result.stop_reason == "loop_capped":
                    result.termination_reason = "loop_capped"
                    break
                if correction:
                    break
                if self.ctx.budget_phase in {None, "build"}:
                    self._advance_budget_phase()
                if self.execution["step"] >= self.max_steps:
                    break
                self._history.append({"role": "user", "content": "完成前检查：" + result.text})
                self.execution.update(phase="sample", step=self.execution["step"] + 1)
                result = await self._run(task, result)
        except asyncio.CancelledError:
            try:
                await dispatch_hook(self.ctx, "stop_cancelled", status="cancelled", native=True)
            except Exception:
                pass
            raise
        except RecoveryRequired as error:
            await self._drain_for_pause(error)
            raise
        except ContextLimitError as error:
            result.text = str(error)
            result.termination_reason = "context_limit"
        except HookBlocked as error:
            result.status, result.termination_reason, result.text = "incomplete", "hook_blocked", str(error)
        except LLMError as error:
            if error.code in {"rate_limited", "circuit_open"} and self.journal:
                # 限流或端点熔断不是任务本身的失败：保留检查点并暂停运行，恢复后从这一步重新请求，不消耗重规划。
                pause = RunPaused(f"{error} 已保留成果和检查点，稍后继续本次运行即可。", error.code)
                await self._drain_for_pause(pause)
                raise pause from None
            result.text = str(error)
            # 空响应在模型层已重试过；与循环内的空回复一致，记为未完成以便按能力不足升级模型。
            result.status = "incomplete" if error.code in {"empty_response", "task_token_budget", "task_time_budget", "build_budget"} else "failed"
            result.termination_reason = error.code
        finally:
            self.ctx.inspect_status = None
            await self.jobs.close()
            await self._executor.cancel_prewarmed()
            result.diagnostics["elapsed_seconds"] = round(self._elapsed(), 2)
            # 不同的写入、导入与成功校验次数；协调器据此判断原会话续跑前是否有新进展。
            result.diagnostics["progress_calls"] = len(self.execution.get("progress_calls", []))
            if self._cite_tools:
                result.diagnostics["tool_receipts"] = list(self.execution.get("subagent_receipts", ()))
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
        if result.status != "completed":
            try:
                remember_notes(self.ctx, await dispatch_hook(
                    self.ctx, "stop_failure", status=result.status, native=True,
                    termination_reason=result.termination_reason, error=result.text[:1000],
                ))
            except Exception:
                pass
        if self.journal:
            self.journal.append("finished", {"result": asdict(result), "state": saved_state(self.ctx)})
        return result

    def _reopens(self, finished) -> bool:
        """每一轮只接续一次：重启后再次执行同一轮时直接返回已有的结束记录，不重复追加步数。"""
        result = finished["result"]
        if not self.reopen or result.get("stop_reason") == "loop_capped":
            return False
        if int(result.get("diagnostics", {}).get("session_resumes", 0)) >= int(self.reopen["round"]):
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
                        "context_attempt", "repeat", "repeat_due", "loop_window", "loop_capped", "error_history", "web_wrap_up",
                        "web_wrap_up_continued", "read_progress", "read_reminder_step", "read_focus_step"):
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

    def _verification_checkpoint(self, trigger):
        """Shared transition after a committed batch of manual or automatic evidence."""
        if not self.ctx.checkpoint_champion or self._has_steering(interrupt_only=False):
            return False
        state = self.execution
        outcome = self.ctx.checkpoint_champion(trigger, {"step": state["step"]})
        if not outcome or outcome.get("action") != "restored":
            return False
        if state.get("mind_opening"):
            from .mind_delivery import restore_plan
            restore_plan(self, outcome["best_revision"])
        reasons = "；".join(outcome.get("reasons") or []) or "关键验证项退化"
        prior = (
            f"刚才的修改在 {trigger} 验证中触发严重退化（{reasons}），"
            f"系统已自动将工程回退至已验证最佳检查点 {outcome['checkpoint_id']}。\n"
            "负先验约束：不要重复刚才导致退化的改法；如需继续修改，请先 read_file 确认回退后的文件内容，"
            "采用更小范围的替代方案并重新验证；若当前版本已满足交付要求，可直接复验后收尾。"
        )
        state.pop("pending_game_summary", None)
        state.pop("route_delivery_requested", None)
        self._history.append({"role": "user", "content": prior, PROVENANCE_KEY: PROVENANCE_RUNTIME})
        diag = self.result.diagnostics
        diag["champion_restores"] = int(diag.get("champion_restores", 0)) + 1
        self.ctx.emit("agent.recovery", {"message": prior, "kind": "champion_restore",
                                         "checkpoint_id": outcome["checkpoint_id"]})
        self._checkpoint()
        return True

    def _checkpoint(self):
        if hasattr(self, "_started"):
            self.execution["elapsed_seconds"] = self._elapsed()
        if self.journal:
            self._transcript.checkpoint(self.journal, {
                "execution": self.execution, "result": asdict(self.result), "state": saved_state(self.ctx),
                "max_steps": self.max_steps, "allowed_tools": self.allowed_tools,
                "stop_tools": sorted(self.stop_tools),
            })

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
        if any(not item.get("synthetic") for item in pending):
            if self.ctx.revise_maker:
                self.ctx.revise_maker(pending)
                if self.execution.pop("candidate_revision", None):
                    self.result.diagnostics["candidates"][-1].update(status="superseded")
                for key in ("route_delivery_requested", "pending_game_summary", "last_route_defect", "candidate_recheck"):
                    self.execution.pop(key, None)
            if self.execution.get("starter_focus"):
                from .starter_context import restore_controller_guide
                self._starter_discovery(enable=False)
                self.execution.pop("starter_focus")
                self.execution.pop("starter_walk", None)
                restore_controller_guide(self)
            if self.goal_loop:
                self.execution.pop("goal_repair_key", None)
                self.execution.pop("route_delivery_requested", None)
                self.execution.pop("pending_game_summary", None)
                self.result.diagnostics.pop("goal_review", None)
            self._reset_discovery()
            if "discover_tools" in self.allowed_tools:
                self._sync_durable_context(self.result)
        self._history.append({"role": "user", "content":
            STEERING_HEADER +
            "先检查已有成果，在当前职责内调整工作，不能仅在总结中复述要求。\n\n" +
            format_steering_batch(pending), PROVENANCE_KEY: PROVENANCE_RUNTIME})
        if self.ctx.revise_maker:
            self._history[-1]["content"] += "\n验收要求已更新，旧版试玩证据不再适用。"
            if self._scope.scoped_maker:
                from .maker_scope import brief
                self._history[-1]["content"] += brief(self.ctx.state["maker_plan"])
        if self._tag_user_turns:
            self._history[-1]["_history_user"] = [steering_text(item) for item in pending if not item.get("synthetic")]
        self.execution["steering_seen"] = pending[-1]["seq"]
        reader = self.ctx.session_id or self.ctx.task_id or self.role.id
        for item in pending:
            item["received"] = True
            readers = item.setdefault("received_by", [])
            if reader not in readers:
                readers.append(reader)
        self.execution.pop("repeat", None)  # 新要求下再次调用同一工具不算原地打转
        self.execution.pop("repeat_due", None)
        self.execution.pop("loop_window", None)
        self.execution.pop("loop_capped", None)
        for key in ("read_progress", "read_reminder_step", "read_focus_step"):
            self.execution.pop(key, None)
        self.execution.pop("successful_tools", None)
        self.execution.pop("end_non_thinking_turn", None)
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

    def _pending_steering(self) -> list[dict]:
        return [item for item in (self.ctx.steering() if self.ctx.steering else [])
                if item.get("status", "queued") != "withdrawn"
                and item["seq"] > self.execution.get("steering_seen", 0)]

    def _has_steering(self, *, interrupt_only: bool = True) -> bool:
        pending = self._pending_steering()
        if not pending:
            return False
        if not interrupt_only:
            return True
        return has_interrupting_steering(pending, include_steer=True)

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
        ), PROVENANCE_KEY: PROVENANCE_RUNTIME})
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

    async def _run(self, task: str, result: AgentResult) -> AgentResult:
        self._select_output_model(self.model_purpose)
        self.ctx.reported_windows = self.execution.setdefault("reported_windows", {})
        messages, state = self._history, self.execution
        if pending := state.get("verification_finish"):
            # A resumed offer can outlive its archived reports, even on identical game bytes.
            from .verification_finish import verified_target
            if await verified_target(self) != pending:
                state.pop("verification_finish")
                if not self._has_steering(interrupt_only=False):
                    result.status, result.termination_reason = "incomplete", "verification_finish"
                    result.text = "恢复时无法确认原交稿条件，已保留记录，未再次请求模型。"
                    return result
        if state.get("visual_publication"):
            from .visual_polish import finish_publication
            finish_publication(self)
        self._starter_discovery()
        tools = self._tool_specs()
        if "inspect_run_status" in self.allowed_tools:
            self.ctx.inspect_status = lambda: self._inspect_status(tools)
        choice_routes = ((self.ctx.state.get("game_production") or {}).get("choice_routes")
                         if self.ctx.state.get("single_agent") and self.ctx.state.get("agent_game_gate") else None)
        autonomous = self.free_creation and (self.ctx.state.get("game_production") or {}).get("autonomous")
        scoped = self._scope.scoped_maker
        probe = not autonomous and "probe_game_decision" in self.allowed_tools
        difficulty = (self.ctx.state.get("game_production") or {}).get("difficulty_probe")
        if (choice_routes or probe or difficulty) and ("discover_tools" in self.allowed_tools or self.deferred_mcp):
            state.setdefault("presented_tools", [spec["function"]["name"] for spec in tools])
        while True:
            self._check_pause()
            if state["phase"] == "observe_final_response":
                # Preserve the maker's final answer across an interrupted optional
                # observation. Never sample the maker again just to finish it.
                from .player_observer import observe_delivery
                if not self._has_steering(interrupt_only=False):
                    await observe_delivery(self)
                state["phase"] = "sample"
                if not self._has_steering(interrupt_only=False):
                    result.status, result.termination_reason = "completed", "final_response"
                    return result
                state["step"] += 1
            if state["phase"] == "loop_summary":
                if await self._finish_loop(result):
                    return result
                messages[:] = [message for message in messages if not (
                    message.get(PROVENANCE_KEY) == PROVENANCE_RUNTIME and message.get("content") == LOOP_CAP_PROMPT)]
                state.update(phase="sample", step=state["step"] + 1)
            if state["phase"] == "sample" and self.jobs:
                await self.jobs.collect()
            if state["phase"] == "sample":
                steered = self._receive_steering() and (scoped or autonomous or self.ctx.check_baselines is not None or self.goal_loop)
                if steered:
                    state.pop("route_delivery_requested", None)
                    state.pop("pending_game_summary", None)
                    state.pop("candidate_revision", None)
                    state.pop("last_route_defect", None)
                self._receive_directed_notes()
                self._remind_web_wrap_up()
                can_verify = not steered and not self.jobs and not self._has_steering(interrupt_only=False)
                if can_verify and self.free_creation and self.ctx.budget_phase in {"verify", "repair"}:
                    from .play_repair import assist_repair
                    if await assist_repair(self) or self._has_steering(interrupt_only=False):
                        continue
                if can_verify and state.get("mind_opening"):
                    from .mind_delivery import assist_maker
                    if await assist_maker(self) and self._verification_checkpoint("mind_play"):
                        continue
                    if self._has_steering(interrupt_only=False):
                        continue
                if can_verify and state.get("starter_walk"):
                    from .starter_regression import check_walk
                    await check_walk(self)
                    if self._has_steering(interrupt_only=False):
                        continue
                    if failure := self._starter_failure():
                        can_verify = False
                        if self.ctx.budget_phase == "verify" and self._advance_budget_phase(delivery_error=failure):
                            self._checkpoint()
                            continue
                        if (state.get("route_delivery_requested") or state["starter_walk"].get("blocked")
                                or state["step"] > self.max_steps or "edit_file" not in self._call_scope()):
                            result.status, result.termination_reason, result.text = "incomplete", "starter_regression", failure
                            return result
                if difficulty and can_verify:
                    from .difficulty import check_difficulty
                    can_verify = not await check_difficulty(self)
                    if self._has_steering(interrupt_only=False):
                        continue
                if probe and can_verify:
                    from .route_verification import check_decision_probe
                    from .strategy_search import check_strategy_search
                    if not await check_strategy_search(self):
                        await check_decision_probe(self)
                    if self._has_steering(interrupt_only=False):
                        continue
                requested = bool(state.get("route_delivery_requested"))
                # Let the maker consider a verified candidate once, before
                # automatic visual review would finish a passing submission.
                offer = state.pop("mind_balance_offer", None)
                balance_turn = bool(offer and not requested and can_verify and not state.get("steering_seen")
                                    and offer == self.ctx.services.storage.game_revision(self.ctx.project_id))
                delivery = None
                quality = []
                if requested and can_verify and (scoped or autonomous):
                    from .candidate_review import confirm_snapshot
                    if not confirm_snapshot(self):
                        return result
                if autonomous and requested and can_verify:
                    from .free_delivery import prepare_submission
                    from .play_budget import enabled as scheduled_play
                    # Prepare authorized runtime checks even on submission before first play.
                    self._present_tools(self._tool_specs())
                    if scheduled_play(self.ctx):
                        from .paired_play import assist
                        from .web_creation import begin_delivery
                        if await assist(self, submission=True):
                            begin_delivery(self)
                            continue
                    if await prepare_submission(self):
                        result.diagnostics["candidates"][-1].update(status="returned")
                        state.pop("candidate_revision", None)
                        self._checkpoint()
                        continue
                    if self._has_steering(interrupt_only=False):
                        continue
                if scoped and requested and can_verify:
                    from .candidate_review import check_increment
                    delivery = await check_increment(self)
                    if self._has_steering(interrupt_only=False):
                        continue
                elif choice_routes and can_verify:
                    from .route_verification import check_saved_routes
                    from .strategy_search import check_strategy_search
                    final = requested or self.ctx.budget_phase == "verify" or state["step"] > self.max_steps
                    delivery = await check_saved_routes(self, choice_routes, final=final)
                    if not final or delivery and delivery[0] == "completed":
                        await check_strategy_search(self, final=final)
                    if self._has_steering(interrupt_only=False):
                        continue
                elif can_verify and not balance_turn and (not autonomous or requested):
                    delivery = self._budget_delivery(final=requested, quality_results=quality)
                    if (delivery and delivery[0] != "completed"
                            and (self.ctx.state.get("game_production") or {}).get("auto_visual_review")):
                        from .agent_delivery import review_delivery_frames
                        reviewed = await review_delivery_frames(self, quality_results=quality)
                        if reviewed and state.get("mind_opening") and self._verification_checkpoint("mind_review"):
                            continue
                        if self._has_steering(interrupt_only=False):
                            continue
                        quality = []
                        delivery = self._budget_delivery(final=requested, quality_results=quality)
                        if reviewed and delivery and delivery[0] != "completed" and not requested:
                            from .route_verification import _feedback
                            _feedback(self, "当前版本送审后仍未通过：" + delivery[1])
                    if delivery and delivery[0] == "completed" and self.ctx.check_baselines:
                        revision = self.ctx.services.storage.game_revision(self.ctx.project_id)
                        delivery = await self._check_baselines(revision) or delivery
                        if autonomous and state.get("candidate_revision") and delivery[0].startswith("baseline_"):
                            from .review_findings import baseline_findings
                            run = dict(id=self.ctx.run_id, acceptance=self.ctx.state["acceptance"],
                                       project_baselines=self.ctx.state["project_baselines"],
                                       baseline_results=self.ctx.state.get("baseline_results", {}))
                            candidate = result.diagnostics["candidates"][-1]
                            candidate["findings"] = [*baseline_findings(run, revision), *candidate.get("findings", ())]
                        if self._has_steering(interrupt_only=False):
                            continue
                if self.goal_loop and delivery and delivery[0] == "completed":
                    action = await goal_review.assess(self, self.ctx.state["goal_facts"], requested=requested)
                    if action == "steered":
                        continue
                    if action == "stop":
                        return result
                    if action == "work":
                        if state.pop("candidate_revision", None):
                            result.diagnostics["candidates"][-1].update(status="returned")
                        state.pop("route_delivery_requested", None)
                        state.pop("pending_game_summary", None)
                        delivery = None
                if (delivery and delivery[0] == "completed" and not self.goal_loop
                        and (self.ctx.state.get("game_production") or {}).get("delivery_polish")):
                    from .visual_polish import polish_delivery
                    await polish_delivery(self)
                    if self._has_steering(interrupt_only=False):
                        continue
                    if result.diagnostics.get("visual_polish", {}).get("status") in ("retained", "adopted"):
                        delivery = self._budget_delivery(final=True)
                if (delivery and delivery[0] == "completed"
                        and (self.ctx.state.get("game_production") or {}).get("player_observer")):
                    from .player_observer import observe_delivery
                    await observe_delivery(self)
                    if self._has_steering(interrupt_only=False):
                        continue
                if delivery:
                    status, detail = delivery
                    if state.get("candidate_revision"):
                        from .candidate_review import MAX_CANDIDATES, finish
                        if not finish(self, status, detail):
                            return result
                        last_version = result.diagnostics["candidates"][-1]["round"] >= MAX_CANDIDATES
                        if (scoped or last_version) and self._verification_checkpoint("increment" if scoped else "free_delivery"):
                            if last_version:
                                result.status, result.termination_reason = "incomplete", "candidate_limit"
                                result.text = "已达到两轮修复上限。已恢复工作版本，仍需复验。"
                                return result
                            continue
                    state.pop("route_delivery_requested", None)
                    summary = state.pop("pending_game_summary", "")
                    if status == "completed":
                        result.status, result.termination_reason = status, "verified_delivery"
                        result.text = (detail if scoped else
                                       "最终版本已通过引擎检查、双端 A/B 回放及本次制作验收。" if choice_routes
                                       else "最终版本已通过工程校验、运行检查和双端试玩。")
                        if self.ctx.check_baselines:
                            result.text += "项目回归基线已通过。"
                        if self.goal_loop:
                            result.text += "独立目标验收已通过。"
                        if summary:
                            result.text = summary + "\n\n" + result.text
                        if autonomous and (notice := result.diagnostics.get("free_visual_notice")):
                            result.text += "\n" + notice
                        return result
                    if requested and (scoped or autonomous):
                        from .candidate_review import MAX_CANDIDATES, offer_final_recheck
                        if result.diagnostics["candidates"][-1]["round"] >= MAX_CANDIDATES:
                            if offer_final_recheck(self, detail):
                                continue
                            result.status, result.termination_reason = "incomplete", "candidate_limit"
                            result.text = "已达到两轮修复上限。尚未通过的检查：" + detail
                            return result
                    if status in {"baseline_failed", "baseline_unverified"}:
                        if status == "baseline_failed" and self._offer_baseline_repair(detail):
                            continue
                        result.status, result.termination_reason, result.text = "incomplete", "baseline_delivery", detail
                        return result
                    visual_pending = self.ctx.budget_phase == "verify" and self._mind_visual_pending(quality)
                    if visual_pending:
                        from .route_verification import _feedback
                        if "play_game" in self._call_scope():
                            hint = ("用 play_game 补拍缺失设备，保留真实输入与断言，为核心动作标 purpose=core 并 capture。"
                                    "可在同一路线拍下不同结局和重开。勿重复送审相同画面。")
                        else:
                            hint = "无法再试玩。请核对已有实拍，缺证据的项目保留未验证。"
                        _feedback(self, "本版其他必需检查已通过，继续验证。" + hint + "\n" + detail)
                    elif ((self.ctx.budget_phase == "verify" or (choice_routes and state["step"] > self.max_steps))
                            and self._advance_budget_phase(delivery_error=detail)):
                        self._checkpoint()
                        continue
                    if self.goal_loop and requested and not (choice_routes or self.ctx.check_baselines):
                        goal_review.stop(result, "missing_evidence", detail)
                        return result
                    if choice_routes or requested:
                        defect = [self.ctx.services.storage.game_revision(self.ctx.project_id), detail]
                        if scoped or autonomous:
                            from .candidate_review import blocker_signature
                            defect[1] = blocker_signature(result.diagnostics["candidates"][-1], detail)
                        if (state.pop("route_budget_exhausted", False) or state.get("last_route_defect") == defect
                                or state["step"] > self.max_steps):
                            result.status, result.termination_reason, result.text = "incomplete", "route_delivery", detail
                            return result
                        state["last_route_defect"] = defect
                        if scoped or autonomous:
                            from .free_delivery import feedback
                            feedback(self, detail)
                        elif not visual_pending:
                            messages.append({"role": "user", "content": "交付检查未通过，请在当前工程修复：" + detail})
                        self._checkpoint()
            if state["step"] > self.max_steps and not self._continue_budget():
                if (not state.get("budget_phase") and self.ctx.state.get("single_agent")
                        and self.ctx.state.get("file_changes") and self._advance_budget_phase()):
                    continue
                break
            result.steps = state["step"]
            if state["phase"] == "sample":
                if self.free_creation:
                    from .web_creation import begin_delivery
                    if state.get("mind_drafting"):
                        from .mind_draft import check_progress
                        check_progress(self)
                    begin_delivery(self)
                    if (state.get("mind_opening") and not state.get("free_preview_seen")
                            and not state.get("mind_drafting") and not state.get("mind_draft_done")):
                        from .web_creation import suggest_preview
                        suggest_preview(self)
                tools = self._tool_specs()
                if state.get("mind_reserve"):
                    from .mind_delivery import protect_delivery
                    restricted = bool(state.get("mind_verify_only"))
                    protect_delivery(self, next_input=self._context_usage(tools)[1])
                    if restricted != bool(state.get("mind_verify_only")):
                        tools = self._tool_specs()
                self._present_tools(tools)
                self._check_budget()
                self._remind_budget()
                self._checkpoint()
                if state["step"] == 1 and self.ctx.state.get("agent_game_gate"):
                    from .starter_context import preload_starter
                    if await preload_starter(self, tools):
                        if self._has_steering(interrupt_only=False):
                            continue
                        if state.get("starter_focus"):
                            self._starter_discovery()
                            tools = self._tool_specs()
                            self._present_tools(tools)
                    if (self.ctx.state.get("game_production") or {}).get("art_direction"):
                        from .art_director import direct_art
                        await direct_art(self)
                        if self._has_steering(interrupt_only=False):
                            continue
                if (state["step"] == 1 and not state.get("mind_drafting") and not state.get("mind_draft_done")
                        and (self.ctx.state.get("game_production") or {}).get("game_mind_draft")):
                    from .mind_draft import handoff
                    handoff(self, "fallback")
                    tools = self._tool_specs()
                    self._present_tools(tools)
                if state.get("mind_opening") and not state.get("free_preview_seen") and not state.get("mind_draft_done"):
                    from .web_creation import opening_tools
                    tools = opening_tools(self, tools)
                    self._present_tools(tools)
                if state.get("opening_watch"):
                    from .opening_progress import focus_entry
                    tools = focus_entry(self, tools)
                    self._present_tools(tools)
                if self._track_reads and state.get("read_progress"):
                    tools = read_progress.focus(self, tools)
                    self._present_tools(tools)
                if autonomous and can_verify:
                    from .paired_play import assist
                    if await assist(self, tools=tools) or self._has_steering(interrupt_only=False):
                        continue
                if autonomous and state.get("free_preview_seen") and not state.get("free_preview_reviewed"):
                    from .free_delivery import review_first_play
                    await review_first_play(self)
                    if self._has_steering(interrupt_only=False):
                        continue
                if autonomous and can_verify and self.ctx.state["game_production"].get("free_decision"):
                    from .mind_balance import check_free_balance
                    await check_free_balance(self)
                    if self._has_steering(interrupt_only=False):
                        continue
                if "prompt_budget" not in result.diagnostics:
                    self._record_prompt_budget(messages, tools)
                finish = state.get("verification_finish")
                if not finish and can_verify and self.ctx.budget_phase == "verify":
                    from .verification_next import plan_verification
                    self._verification_hint = await plan_verification(self, tools)
                    if self._has_steering(interrupt_only=False):
                        self._verification_hint = None
                        continue
                else:
                    result.diagnostics.pop("verification_next", None)
                try:
                    if finish:
                        from .verification_finish import current, finish_messages
                        if not can_verify or not current(self, finish):
                            state.pop("verification_finish")
                            continue
                        view = await asyncio.to_thread(finish_messages, messages, tools, self.ctx, state)
                        if not current(self, finish):
                            state.pop("verification_finish")
                            continue
                        self._verification_hint = ("本次只用文字简短交稿。依据本版实测说明已完成的内容和未核实项，"
                                                   "不要调用工具或代替系统宣布验收通过。")
                        self._present_tools([])
                        reply = await self._sample(view, [], result)
                        state.pop("verification_finish")
                        if not current(self, finish):
                            continue
                        if (reply.tool_calls or not (reply.content or "").strip()
                                or reply.finish_reason in {"length", "content_filter"}):
                            result.status, result.termination_reason = "incomplete", "verification_finish"
                            result.text = "简短交稿未返回完整文字，已保留实测记录，未确认交付。"
                            return result
                    else:
                        reply = await self._sample(messages, tools, result)
                except LLMError as error:
                    if error.code != "build_budget":
                        raise
                    from .budget import PhaseBudgetExceeded
                    if (not finish and can_verify and isinstance(error, PhaseBudgetExceeded)
                            and error.phase == self.ctx.budget_phase and error.phase in {"verify", "repair"}
                            and result.model_calls and result.model_calls[-1].get("purpose") == self.model_purpose):
                        from .verification_finish import offer_finish
                        if await offer_finish(self):
                            self._checkpoint()
                            continue
                    state.pop("verification_finish", None)
                    if self._advance_budget_phase():
                        continue
                    if choice_routes and self.ctx.budget_phase == "repair":
                        state.update(route_delivery_requested=True, route_budget_exhausted=True)
                        self._checkpoint()
                        continue
                    if not finish and (hint := getattr(self, "_verification_hint", None)):
                        raise LLMError(f"{error} {hint}", code=error.code) from error
                    raise
                finally:
                    self._verification_hint = None
                retry_depth = state.pop("length_retry", 0)
                if self.jobs and await self.jobs.collect():
                    # New observations invalidate a final answer or tool decision
                    # sampled before those observations reached the context.
                    await self._executor.cancel_prewarmed()
                    continue
                if self._has_steering():
                    # Requirements changed during inference. No proposed tool has run yet.
                    await self._executor.cancel_prewarmed()
                    self.ctx.emit("agent.message", {"text": "已收到补充要求，正在重新考虑下一步。"})
                    continue
                if (not reply.tool_calls and not self.jobs and reply.finish_reason not in {"length", "content_filter"}
                        and self._has_directed_notes() and state["step"] < self.max_steps):
                    # A parallel teammate sent a directed note during this final reply.
                    await self._executor.cancel_prewarmed()
                    self.ctx.emit("agent.message", {"text": "已收到并行同伴发来的定向团队笔记，正在核对后继续。"})
                    state["step"] += 1
                    continue
                truncated = reply.finish_reason in {"length", "content_filter"}
                if truncated or not reply.tool_calls:
                    await self._executor.cancel_prewarmed()
                assistant = {"role": "assistant", "content": reply.content or None}
                if truncated:
                    # 截断的工具调用不会执行，也不能留在历史里（协议要求每个调用都有结果）；
                    # 被审核拦截的原文不再回传，免得下一轮再次触发。
                    assistant["content"] = (TRUNCATED_REPLY if reply.finish_reason == "content_filter"
                                            else reply.content or TRUNCATED_REPLY)
                    if reply.finish_reason == "length" and (cutoff := reply.native_history.get("reasoning_deadline")):
                        assistant["_native_history"] = {"reasoning_deadline": cutoff}
                elif reply.tool_calls:
                    normalized_calls = await self._executor.prepare_calls(messages, reply.tool_calls, state["step"])
                    reply = replace(reply, tool_calls=normalized_calls)
                    assistant["tool_calls"] = [{"id": c.id, "type": "function",
                                                "function": {"name": c.name, "arguments": c.arguments}}
                                               for c in reply.tool_calls]
                    if reply.native_history:
                        assistant["_native_history"] = reply.native_history
                    if reply.reasoning:
                        # DeepSeek 等思考模式要求工具调用轮次回传推理内容，缺失会被拒绝；新一轮用户消息后再清除。
                        assistant["reasoning_content"] = reply.reasoning
                messages.append(assistant)
                if reply.content and (reply.tool_calls or not (scoped or self.ctx.check_baselines or self.goal_loop
                                                               or self.ctx.state.get("agent_game_gate"))):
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
                    if state.get("mind_drafting") and self.ctx.state.get("file_changes") and (reply.content or "").strip():
                        from .mind_draft import handoff
                        handoff(self, "maker")
                        state["step"] += 1
                        self._checkpoint()
                        continue
                    trial = state.get("starter_walk", {})
                    recheck = trial.get("repair") or trial.get("replay")
                    submitted = scoped and (self.ctx.state.get("file_changes") or self.ctx.state.get("playtests"))
                    if scoped and not submitted and not self.ctx.check_baselines:
                        plan = self.ctx.state["maker_plan"]
                        if plan.get("label") or plan.get("require_visual") or plan["scope"] != "edit":
                            result.status, result.termination_reason = "incomplete", "missing_candidate"
                            result.text = "未取得本轮工程修改或试玩证据，未验收交付。"
                            return result
                    if (submitted or autonomous or choice_routes or self.ctx.check_baselines or self.goal_loop or recheck
                            or balance_turn) and reply.content and reply.content.strip():
                        if scoped or autonomous or self.ctx.check_baselines or self.goal_loop or balance_turn:
                            state["pending_game_summary"] = reply.content.strip()
                        state.pop("candidate_revision", None)
                        state.update(route_delivery_requested=True, step=state["step"] + 1)
                        if scoped or autonomous:
                            from .candidate_review import confirm_snapshot
                            if not confirm_snapshot(self):
                                return result
                        self._checkpoint()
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
                    elif postcheck := self._submission_check():
                        if postcheck == "observe":
                            state["phase"] = "observe_final_response"
                            continue
                        state.update(route_delivery_requested=True, pending_game_summary=result.text, step=state["step"] + 1)
                        self._checkpoint()
                        continue
                    else:
                        result.status = "completed"
                        result.termination_reason = "final_response"
                    return result
                state.update(phase="tools", calls=[asdict(c) for c in reply.tool_calls], next_call=0,
                             failures=[], successes=0, reply_text=reply.content)
                sample = result.model_calls[-1]
                state["local_persistent"] = sample.get("reasoning_fallback") == "persistent"
                if sample.get("length_retry") and sample.get("reasoning_effort") == "off" and not reply.reasoning:
                    state["end_non_thinking_turn"] = True
                # The complete model decision lands BEFORE any tool starts.
                self._checkpoint()
            calls = [ToolCall(**call) for call in state["calls"]]
            if self.journal:
                self.journal.restore_batch_state(self.ctx, state["step"], len(calls))
            while state["next_call"] < len(calls):
                self._check_pause()
                index = state["next_call"]
                current_key = f"{state['step']}:{index}"
                if self._has_steering() and not (self.journal and self.journal.tool_record(current_key)):
                    # Complete the protocol exchange without starting stale decisions.
                    # Durable calls still replay their real results after a restart.
                    await self._executor.discard_prewarmed(calls[index].id)
                    self._transcript.append_skipped_call(calls[index])
                    state["next_call"] += 1
                    self._checkpoint()
                    continue
                batch = self._executor.batch(calls, index)
                keys = [f"{state['step']}:{index + offset}" for offset in range(len(batch))]
                outputs = await self._calls(batch, keys)
                for call, (ok, output) in zip(batch, outputs):
                    self.append_tool_result({"role": "tool", "tool_call_id": call.id, "content": output.text},
                                            call, ok, output)
                    for key in ("prompt_tokens", "completion_tokens"):
                        result.usage[key] += int(output.usage.get(key, 0) or 0)
                    result.artifacts.extend(a for a in output.artifacts if a not in result.artifacts)
                    state["next_call"] += 1
                    if output.error_code == "BACKGROUND_PENDING":
                        continue  # Scheduling deferral is neither a tool failure nor a successful final report.
                    try:
                        parsed = json.loads(call.arguments)
                        if ok and call.name == "host_run_command" and isinstance(parsed, dict):
                            parsed.pop("description", None)
                        args = json.dumps(parsed, sort_keys=True, ensure_ascii=False)
                    except (ValueError, TypeError):
                        args = call.arguments
                    if not output.background_pending:
                        self._track_repeat(call.name, args, ok, output)
                    if call.name == "play_game" and output.error_code == "PLAYTEST_RESERVED":
                        # Keep repeated-call protection without treating a deferred
                        # exploration as a failure that prevents the reserved checks.
                        continue
                    if not ok:
                        result.tool_errors.append({"call_id": call.id, "tool": call.name, "error": output.text})
                        state["failures"].append([call.name, args, output.text])
                    else:
                        state["successes"] += 1
                        state.setdefault("successful_tools", []).append(call.name)
                        self._note_progress(call, args, output)
                        if (state.get("mind_draft_done") and not state.get("steering_seen")
                                and call.name in {"write_file", "edit_file", "patch_files"}):
                            draft = result.diagnostics.get("mind_draft", {})
                            if draft.get("status") == "submitted":
                                draft.setdefault("first_edit_step", state["step"])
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
                    if ok and call.name in self.stop_tools and not self._has_steering(interrupt_only=False):
                        result.text = (state.get("reply_text") or "").strip() or output.text
                        result.status = "completed"
                        result.termination_reason = "stop_tool"
                        return result
                    if call.name in CHAMPION_VERIFY_TOOLS and output.error_code != "BACKGROUND_PENDING":
                        state["champion_verify_trigger"] = call.name
                self._checkpoint()
            if verify_trigger := state.pop("champion_verify_trigger", None):
                self._verification_checkpoint(verify_trigger)
            if (self.status_line or state.get("local_persistent")) and state.get("status_step") != state["step"]:
                state["status_step"] = state["step"]
                if (messages[-1]["role"] == "tool" and messages[-1].get("_tool_outcome", {}).get("tool") != "inspect_run_status"
                        and isinstance(messages[-1].get("content"), str)):
                    status = (self._status_text(tools) if self.status_line else
                              f"[本地任务预算] 第 {state['step']}/{self.max_steps} 步，"
                              f"剩余 {max(0, int(self.max_task_seconds - self._elapsed()))} 秒。")
                    messages[-1]["content"] += "\n\n" + status
                    messages[-1]["_has_status_line"] = True
            if self._has_steering(interrupt_only=False):
                state.update(phase="sample", step=state["step"] + 1, calls=[], next_call=0)
                continue
            failures = state["failures"]
            signature = json.dumps(sorted(failures), ensure_ascii=False) if failures and not state["successes"] else None
            state["repeated_failures"] = (state["repeated_failures"] + 1
                                          if signature and signature == state["previous_failures"] else 1 if signature else 0)
            state["previous_failures"] = signature
            if state["repeated_failures"] == 3 and not state.get("loop_capped"):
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
            if state.get("loop_capped"):
                state.pop("repeat_due", None)
                state.update(phase="loop_summary", calls=[], next_call=0)
                self._checkpoint()
                continue
            due = state.pop("repeat_due", None)
            if due and state["repeated_failures"] < 3:  # 失败重复已有更强的纠错提示
                self._remind_repeat(due)
            if state.pop("end_non_thinking_turn", False) and messages[-1]["role"] == "tool":
                messages.append({"role": "user", "content": "截断恢复已结束。请根据刚收到的工具结果继续原任务。", PROVENANCE_KEY: PROVENANCE_RUNTIME})
            if state.get("opening_watch"):
                from .opening_progress import observe_batch
                observe_batch(self, calls)
            if self._track_reads:
                read_progress.finish_batch(state, calls, result.diagnostics)
            if state.get("starter_main"):
                from .starter_main import check as check_starter_main
                check_starter_main(self, calls)
            self._sync_durable_context(result)
            state.update(phase="sample", step=state["step"] + 1, calls=[], next_call=0)
            if state.get("candidate_recheck") and state["step"] > self.max_steps:
                # The last allowed call can itself supply the missing proof.
                # Evaluate it without extending the session for a summary.
                state["route_delivery_requested"] = True
        result.termination_reason = "max_steps"
        while self.jobs:
            await self.jobs.wait(allow_input=False)
            await self.jobs.collect()
        if state["phase"] != "final_summary":
            messages.append({"role": "user", "content": STEP_LIMIT_PROMPT, PROVENANCE_KEY: PROVENANCE_RUNTIME})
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

    async def _finish_loop(self, result: AgentResult) -> bool:
        """Resume only the tool-free summary unless the user has changed the task."""
        capped = self.execution["loop_capped"]
        while self.jobs and not self._has_steering(interrupt_only=False):
            await self.jobs.wait(allow_input=False)
            await self.jobs.collect()
        if self._has_steering(interrupt_only=False):
            return False
        gated = bool(capped.get("failed") or self._scope.scoped_maker or self.stop_tools.intersection(self.allowed_tools)
                     or self.ctx.check_baselines or self.ctx.state.get("agent_game_gate"))
        if not capped.get("prompted"):
            if not gated:
                self._history.append({"role": "user", "content": LOOP_CAP_PROMPT, PROVENANCE_KEY: PROVENANCE_RUNTIME})
            capped["prompted"] = True
            self._checkpoint()
            self.ctx.emit("agent.recovery", {
                "message": f"工具 {capped['tool']} 在滑动窗口内重复 {capped['count']} 次且结果无变化，已触发防死循环熔断。",
                "kind": "loop_capped", "tool": capped["tool"], "count": capped["count"],
            })
        summary = ""
        detail = f"工具 {capped['tool']} 重复调用达到熔断上限，已停止继续调用。"
        if capped.get("failed"):
            detail += "重复调用未成功，请先核对工具错误。"
        elif gated:
            detail += "任务所需的报告或验收尚未完成，不能用文字总结代替。"
        else:
            try:
                reply = await self._sample(self._history, None, result, purpose="summary")
                if not reply.tool_calls and reply.finish_reason in {None, "stop"}:
                    summary = (reply.content or "").strip()
            except (LLMError, ContextLimitError) as error:
                if self.journal and isinstance(error, LLMError) and error.code in {"rate_limited", "circuit_open"}:
                    raise
                detail += f"生成收尾总结失败：{error}"
        if self._has_steering(interrupt_only=False):
            return False
        result.stop_reason = "loop_capped"
        result.diagnostics["loop_capped"] = 1
        result.text = summary or detail
        if self.execution["step"] >= self.max_steps:
            result.status, result.termination_reason = "incomplete", "max_steps"
        elif summary:
            result.status, result.termination_reason = "completed", "final_response"
        else:
            result.status, result.termination_reason = "incomplete", "loop_capped"
        return True

    def _elapsed(self) -> float:
        return self._elapsed_base + time.monotonic() - self._started

    def _tool_deadline(self) -> float:
        return self._executor.deadline()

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
        if (not self.ctx.state.get("single_agent") or self.ctx.token_budget is None
                or self.execution.get("candidate_recheck")):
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
            latest = self.ctx.state.get("route_repair")
            if (following == "repair" and not legacy and budget.get("verification_reserve") and budget.get("limit")
                    and self.ctx.budget_stage_id is None and self.ctx.state.get("agent_game_gate")
                    and (self.ctx.state.get("game_production") or {}).get("choice_routes")
                    and latest and latest.get("checked") and latest["run_id"] == self.ctx.run_id
                    and latest["contract_hash"] == contract_hash(self.ctx.state["acceptance"])
                    and latest["revision"] == self.ctx.services.storage.game_revision(self.ctx.project_id)):
                self.execution["verified_repair"] = latest["revision"]
                self.result.diagnostics["budget_phases"][-1]["verified_repair"] = latest["revision"]
            self._history.append({"role": "user", "content": "当前版本的验收缺项：" + delivery_error,
                                  PROVENANCE_KEY: PROVENANCE_RUNTIME})
        return True

    async def _check_baselines(self, revision):
        def ready():
            self._check_pause()
            self._check_budget()
            return not self._has_steering(interrupt_only=False)

        try:
            async with asyncio.timeout_at(self._tool_deadline()):
                issue = await self.ctx.check_baselines(revision, ready)
        except TimeoutError as error:
            raise LLMError("项目回归达到单任务时限，未完成验证。", code="task_time_budget") from error
        if not ready():
            return "baseline_unverified", "收到补充要求，暂缓交付。"
        return issue

    def _offer_baseline_repair(self, detail):
        state = self.execution
        if self.result.diagnostics.get("baseline_repair") or state.get("route_budget_exhausted"):
            return False
        self._release_web_wrap_up()
        if self.ctx.budget_phase in {None, "build"}:
            self._advance_budget_phase()
        text = (detail + "\n仅有一次项目回归修复机会。保留原操作和断言，修复实际玩法或 __ruojingInspect 的真实读数，"
                "不要硬编码结果。修改后按原交付要求复验，系统会自动重放冻结基线。")
        if self.ctx.budget_phase == "verify":
            if not self._advance_budget_phase(delivery_error=text):
                return False
        else:
            self._history.append({"role": "user", "content": text, PROVENANCE_KEY: PROVENANCE_RUNTIME})
        if state["step"] > self.max_steps:
            return False
        revision = self.ctx.services.storage.game_revision(self.ctx.project_id)
        state.setdefault("web_wrap_up_ignored_revisions", []).append(revision)
        self.result.diagnostics["baseline_repair"] = dict(revision=revision, step=state["step"], detail=detail)
        self.ctx.emit("agent.recovery", {"kind": "baseline_repair", "message": "项目回归未通过，在本次任务内修复并复验。"})
        self._checkpoint()
        return True

    def _present_tools(self, tools):
        self._scope.present(tools, self.execution)

    def _record_prompt_budget(self, messages, tools):
        system_messages = [message for message in messages if message.get("role") == "system"]
        self.result.diagnostics["prompt_budget"] = dict(
            system_chars=sum(len(str(message.get("content", ""))) for message in system_messages),
            system_tokens=estimate_tokens(system_messages), tool_schema_tokens=estimate_tokens([], tools),
            system_and_tools_tokens=estimate_tokens(system_messages, tools), tool_count=len(tools), estimated=True)

    def _starter_failure(self):
        trial = self.execution.get("starter_walk", {})
        if trial.get("failure"):
            return trial["failure"]
        if trial.get("route") and trial.get("checked") != self.ctx.services.storage.game_revision(self.ctx.project_id):
            return "工程已改变，当前版本尚未通过解谜回归。"

    def _submission_check(self):
        policy = self.ctx.state.get("game_production") or {}
        polish = (policy.get("delivery_polish") and "visual" in policy.get("gates", ())
                  and "visual_polish" not in self.result.diagnostics)
        observe = policy.get("player_observer") and "player_observer" not in self.result.diagnostics
        if not self.ctx.state.get("playtests") or not (polish or observe):
            return None
        delivery = self._budget_delivery(final=True)
        if delivery and delivery[0] == "completed":
            return "polish" if polish else "observe"

    def _mind_visual_pending(self, rows):
        from .mind_review import only_visual_evidence_missing

        policy = self.ctx.state.get("game_production") or {}
        state = self.execution
        return (self.ctx.token_budget is not None and self.ctx.token_budget.data["version"] == 2
                and policy.get("game_mind") and policy.get("auto_visual_review")
                and not policy.get("choice_routes") and not policy.get("autonomous")
                and state.get("mind_opening") and not state.get("steering_seen") and not state.get("starter_walk")
                and only_visual_evidence_missing(rows, self.ctx.services.storage.game_revision(self.ctx.project_id)))

    def _budget_delivery(self, *, final=False, quality_results=None):
        repair = self.result.diagnostics.get("baseline_repair")
        if not self.ctx.state.get("agent_game_gate"):
            return None
        auto_visual = (self.ctx.state.get("game_production") or {}).get("auto_visual_review")
        if not final and not repair and not auto_visual and self.ctx.budget_phase not in {"verify", "repair"}:
            return None
        from .agent_delivery import device_evidence, verify_session_delivery
        ctx = self.ctx
        store = ctx.services.storage
        revision = store.game_revision(ctx.project_id)
        checks = ctx.state.get("engine_checks", {})
        contract = ctx.state["acceptance"]
        entries = list(ctx.state.get("playtests", {}).values())
        if not final:
            if repair and repair["revision"] == revision:
                return None
            if not all(checks.get(action, {}).get("ok") and checks[action].get("revision") == revision
                       for action in ("validate", "run")):
                return None
            current = [entry for entry in entries
                       if entry.get("revision") == revision and entry.get("run_id") == ctx.run_id
                       and entry.get("contract_hash") == contract_hash(contract)]
            if any(device_evidence(device, current) for device in contract["web_coverage"]["devices"]):
                return None
        run = dict(id=ctx.run_id, project_id=ctx.project_id, acceptance=contract,
                   game_production=ctx.state.get("game_production"))
        candidate = self.result.diagnostics["candidates"][-1] if self.execution.get("candidate_revision") else None
        delivery = verify_session_delivery(ctx, run, results=quality_results, candidate=candidate,
                                           play_repair=self.result.diagnostics.get("play_repair"))
        if delivery[0] == "completed" and (witness := self.execution.get("starter_walk", {}).get("replay")):
            from .starter_regression import replay_issue
            if issue := replay_issue(ctx, revision, witness):
                return "incomplete", issue
        return delivery

    def _verification_found_failure(self):
        from ..playtest_evidence import effective_attempts, engine_status, playtest_status
        revision = self.ctx.services.storage.game_revision(self.ctx.project_id)
        playtests = effective_attempts(self.ctx.state.get("playtests", {}).values())
        return (any(row.get("revision") == revision and engine_status(action, row) == "failed"
                    for action, row in self.ctx.state.get("engine_checks", {}).items())
                or any(row.get("revision") == revision and playtest_status(row) == "failed" for row in playtests))

    def _enter_budget_phase(self, phase, *, announce=True):
        self.ctx.budget_phase = self.execution["budget_phase"] = phase
        self._scope.enter_budget_phase(phase, self.execution, self.stop_tools)
        if not announce:
            self.max_steps = max(self.max_steps, self.execution.get("budget_phase_step_limit", 0))
            return
        if phase == "repair" and (scope := verification_scope(self.execution, self.ctx.state)):
            text = f"现在进入修复阶段。{scope.reason}，本轮仍只允许补验。"
        elif phase == "repair":
            text = ("现在进入修复阶段。依据已经记录的校验或试玩失败做最小修改。"
                    "每次修改后用 engine_validate 和原失败路线复验，最后对实际版本提交结果。")
        else:
            text = ("现在进入验证阶段。请在当前版本补齐缺少的工程校验和运行检查。"
                    "有试玩额度时用包含真实输入和预期状态的短路线补测，完整游戏按验收清单核对桌面和手机。"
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

    def _context_usage(self, tools):
        window = model_context_window(self.ctx.output_model, default=0, overrides=self.model_limits,
                                      reported=self.execution.get("reported_windows", {}).get(self.ctx.output_model_key))
        history = read_progress.fold_visible(self._history)[0] if self._fold_read_pages() else self._history
        messages = model_messages(history) + self._request_tail(tools)
        factor = max(1.0, self.token_factor) if window else self.token_factor
        return messages, estimate_tokens(messages, tools, factor), window

    def _maker_request_estimate(self, tools):
        model, source, settings = self._model_route(self.model_purpose)
        cfg = connection_config(settings, source)
        normal = int(cfg.get("max_tokens") or 8192)
        output = min(normal, self.max_task_output_tokens - self._output_spent(),
                     model_output_limit(model, normal, self.model_limits))
        return self.ctx.token_budget.request_estimate(
            self.ctx.budget_phase or "build", self._context_usage(tools)[1],
            price_snapshot(cfg, model), max_tokens=output)

    def _compact_threshold(self, window):
        normal = self.ctx.services.settings.get("llm.max_tokens", 8192)
        output = min(normal, model_output_limit(self.ctx.output_model, normal, self.model_limits))
        return self.context.token_threshold(window, output)

    def _inspect_status(self, tools):
        messages, estimated, window = self._context_usage(tools)
        snapshot = status_snapshot(
            step=self.execution["step"], max_steps=self.max_steps, phase=self.ctx.budget_phase,
            progress_calls=len(self.execution.get("progress_calls", [])), estimated=estimated, window=window,
            chars=request_size(messages, tools), char_budget=self.context.budget_for(window), usage=self.result.usage,
            output=self._output_spent(), output_limit=self.max_task_output_tokens,
            remaining_seconds=self.max_task_seconds - self._elapsed(),
            budget=self.ctx.token_budget.snapshot() if self.ctx.token_budget is not None else None,
            steps=(self.ctx.state.get("execution_plan") or {}).get("steps", []))
        if threshold := self._compact_threshold(window):
            snapshot["context"]["auto_compact_token_limit"] = threshold
        if self.execution.get("mind_reserve"):
            from .mind_delivery import page_status
            if pages := page_status(self):
                snapshot["playtest_pages"] = pages
        return snapshot

    def _status_text(self, tools) -> str:
        """追加在本步最后一条工具结果末尾的一行运行状态：只陈述事实，不给指令，也不改写更早的历史
        （做法参考 FreeHand 每轮的 status line，未复制代码）。"""
        state, result = self.execution, self.result
        _, context, window = self._context_usage(tools)
        reported = [call for call in result.model_calls if type(call.get("cached_tokens")) is int and call.get("prompt_tokens")]
        cached = (f"（缓存命中 {round(100 * sum(call['cached_tokens'] for call in reported) / sum(call['prompt_tokens'] for call in reported))}%）"
                  if reported else "")
        parts = [f"第 {state['step']}/{self.max_steps} 步",
                 f"上下文约 {context:,}" + (f" / {window:,}" if window else "") + " Token",
                 f"本任务输入 {result.usage['prompt_tokens']:,}{cached}、输出 {self._output_spent():,} / {self.max_task_output_tokens:,}"]
        if self.ctx.token_budget is not None and (budget := self.ctx.token_budget.snapshot())["limit"]:
            parts.append(f"整次运行预算 {budget['used']:,} / {budget['limit']:,}")
        if state.get("mind_reserve"):
            from .mind_delivery import page_status
            if pages := page_status(self):
                parts.append(f"试玩剩 {pages['remaining']} 页，改版复验需 {pages['minimum']} 至 {pages['peak']} 页")
        parts.append(f"已用 {self._elapsed() / 60:.1f} / {self.max_task_seconds / 60:.0f} 分钟")
        return "[运行状态] " + " | ".join(parts)

    def _remind_budget(self):
        remaining = self.max_steps - self.execution["step"] + 1
        if (self.base_max_steps < 8 or remaining > 4 or self.execution.get("budget_reminded") == self.max_steps
                or "original_max_steps" in self.execution.get("web_wrap_up", {})):
            return
        text = f"本阶段还剩 {remaining} 步。"
        if not verification_scope(self.execution, self.ctx.state):
            text += "优先完成可运行的最小成果并验证；已有文件只做局部修改。"
        text += "不要继续大范围读取或重写，不得省略本任务要求的验收或结构化报告。"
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
                or (self.ctx.state.get("game_production") or {}).get("autonomous")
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
        if state.get("candidate_recheck"):
            return False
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
            if (supports_reasoning_control(cfg["base_url"], selected, cfg.get("protocol", "openai"))
                    and prepare_request(cfg, [], model=selected)[1] == "auto"):
                text += "自动模式已降低下一次请求的思考强度，优先生成完整工具参数。"
        text = text.format(tools="、".join(sorted(self.stop_tools.intersection(self.allowed_tools))))
        self._history.append({"role": "user", "content": text})
        self.result.diagnostics["nudges"] = self.result.diagnostics.get("nudges", 0) + 1
        self.ctx.emit("agent.recovery", {"message": text})
        self.execution.update(phase="sample", step=self.execution["step"] + 1)
        return True

    def _sync_durable_context(self, result: AgentResult | None = None) -> None:
        if self._transcript.sync_durable_context(self.ctx, self.execution) and result is not None:
            result.diagnostics["durable_context_updates"] = result.diagnostics.get("durable_context_updates", 0) + 1

    def _track_repeat(self, tool: str, arguments: str, ok: bool, output: ToolOutput):
        """跟踪「调用 + 结果指纹」的连续链与滑动窗口；结果变化（如文件内容更新）不算重复循环。"""
        digest = output.observation_digest or hashlib.sha256(output.text.encode()).hexdigest()
        images = [image.get("sha256") for image in output.images]
        observation = json.dumps([ok, output.error_code, digest, output.artifacts, images], ensure_ascii=False)
        key = hashlib.sha256(f"{tool}\0{arguments}\0{observation}".encode()).hexdigest()
        chain = self.execution.get("repeat") or {}
        count = chain.get("count", 0) + 1 if chain.get("key") == key else 1
        self.execution["repeat"] = {"key": key, "count": count}
        window = list(self.execution.get("loop_window") or ())
        window.append(key)
        window = window[-max(LOOP_WINDOW_SIZE, self.loop_hard_limit):]
        self.execution["loop_window"] = window
        window_count = window.count(key)
        if self.loop_hard_limit > 0 and window_count >= self.loop_hard_limit:
            self.execution["loop_capped"] = {"tool": tool, "count": window_count, "failed": not ok}
            return
        if count in REPEAT_THRESHOLDS:
            self.execution["repeat_due"] = {"tool": tool, "count": count, "arguments": self.ctx.services.redact(arguments)[:500]}
        elif count < REPEAT_THRESHOLDS[0] and window_count in (5, 7):
            self.execution["repeat_due"] = {
                "tool": tool,
                "count": window_count,
                "arguments": self.ctx.services.redact(arguments)[:500],
                "interleaved": True,
            }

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
                self._history.append({"role": "user", "content": text, PROVENANCE_KEY: PROVENANCE_RUNTIME})
                self.ctx.emit("agent.recovery", {"kind": "stalled_error", "message": text})
        return None

    def _remind_repeat(self, due: dict):
        frequency = (f"在滑动窗口内累计 {due['count']} 次" if due.get("interleaved") else f"已连续 {due['count']} 次")
        text = REPEAT_REMINDER if due["count"] == REPEAT_THRESHOLDS[0] else REPEAT_DETAILED.format(frequency=frequency, **due)
        # 追加在本步全部工具结果之后，不改写已有历史，保持提示词缓存前缀稳定。
        self._history.append({"role": "user", "content": text, PROVENANCE_KEY: PROVENANCE_RUNTIME})
        self.result.diagnostics["repeat_reminders"] = self.result.diagnostics.get("repeat_reminders", 0) + 1
        self.ctx.emit("agent.recovery", {"message": f"{frequency}以相同参数调用 {due['tool']} 且结果未变，已提醒专家换用其他方法。"})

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
        return await self._executor.run_parallel(calls, keys, invoke=self._call)

    def _request_tail(self, tools, purpose=None, *, focus_play=False):
        if purpose == "summary":
            return []
        tail = task_continuity.note_messages(self.ctx) if "task_note" in self.allowed_tools else []
        if self._track_reads and (notice := read_progress.reminder(getattr(self, "execution", {}))):
            tail.append({"role": "user", "content": notice, PROVENANCE_KEY: PROVENANCE_RUNTIME})
        # The tool scope can change without another budget transition. Never persist a stale restriction.
        if ((getattr(self, "execution", {}).get("verification_finish") or {}).get("from_phase") == "repair"
                and getattr(self, "_verification_hint", None)):
            tail.append({"role": "user", PROVENANCE_KEY: PROVENANCE_RUNTIME,
                         "content": "原失败路线已在修复版复验通过。" + self._verification_hint})
        elif scope := verification_scope(getattr(self, "execution", {}), self.ctx.state):
            hint = getattr(self, "_verification_hint", None)
            if focus_play:
                coverage = self.ctx.state["acceptance"]["web_coverage"]
                devices = "、".join(coverage["devices"])
                shown = "、".join(t["function"]["name"] for t in tools)
                hint = (f"本次仅可调用 {shown}。文件读取和归档翻页已暂停。"
                        f"按题面和已有操作线索，本轮优先用 play_game 实测 {devices}。")
                plan = self.ctx.state.get("maker_plan") or {}
                if plan.get("scope") == "iteration":
                    from .maker_scope import evidence_brief
                    hint += "用真实输入和状态断言核对本次改动和原有功能。改版前的试玩无法证明新版通过。"
                    hint += evidence_brief(plan)
                else:
                    hint += "按题面用真实输入与状态断言覆盖开局、操作、进展、结局和重开。"
                if any(t["function"]["name"] in {"engine_validate", "engine_run"} for t in tools):
                    hint += "同批补齐缺少的工程检查。"
                hint += "线索不足时用文字说明缺项。"
            notice = scope.notice(tools, hint=hint)
            tail.append({"role": "user", "content": notice, PROVENANCE_KEY: PROVENANCE_RUNTIME})
        return sanitize_request_messages(tail)[0] if tail else []

    def _select_output_model(self, purpose):
        self.ctx.output_model, self.ctx.output_model_key = self._request_model(purpose)
        self.ctx.native_image_input = (self.native_images
            and self.ctx.output_model_key not in self.execution.get("rejected_image_models", ()))

    async def _sample(self, messages, tools, result: AgentResult, *, purpose=None):
        self._select_output_model(purpose or self.model_purpose)

        async def retry(data):
            await self._executor.cancel_prewarmed()
            result.diagnostics["model_retries"] += 1
            self.ctx.emit("agent.retry", data)

        await self._executor.cancel_prewarmed()
        drop_stale_reasoning(messages)
        await self._compact(messages, tools, result, purpose=purpose)
        if self.execution.get("context_attempt", 0) > self.max_context_retries:
            raise ContextLimitError("保存的上下文恢复次数已超过当前上限。")
        for attempt in range(self.execution.get("context_attempt", 0), self.max_context_retries + 1):
            self._checkpoint()
            size = request_size(messages + self._request_tail(tools, purpose), tools)
            result.diagnostics["peak_request_chars"] = max(result.diagnostics["peak_request_chars"], size)
            try:
                async with self.ctx.lane("llm"):
                    # 总结请求带工具定义只为复用请求前缀，返回的调用不会执行，也不能提前预热。
                    gated = (self.ctx.check_baselines or self.goal_loop or self._scope.scoped_maker
                             or (self.ctx.state.get("game_production") or {}).get("autonomous"))
                    options = dict(on_retry=retry, on_delta=None if gated else
                                   lambda text: self.ctx.emit("agent.delta", {"text": text}),
                                   on_tool_call=self._executor.prewarm if tools and purpose != "summary" else None)
                    while True:
                        try:
                            reply = await self._chat(messages, tools or None, result, purpose or self.model_purpose, **options)
                            break
                        except LLMError as error:
                            if (getattr(error, "native_image_rejected", False)
                                    and error.window_key not in self.execution.get("rejected_image_models", ())):
                                self.execution.setdefault("rejected_image_models", []).append(error.window_key)
                                self.ctx.native_image_input = False
                                self.ctx.emit("agent.recovery", {"message": "制作模型拒收图片，本次会话对该模型改用文字，保留截图供视觉模型复核。"})
                            elif (self._output_escalated and not self.execution.get("output_escalation_rejected")
                                  and error.code != "context_limit" and error.status in {400, 413, 422}):
                                self.execution["output_escalation_rejected"] = True
                            else:
                                raise
                            # Only retry the rejected inference, with that capability disabled.
                            await self._executor.cancel_prewarmed()
                            self._checkpoint()
                break
            except LLMError as error:
                await self._executor.cancel_prewarmed()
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
                await self._executor.cancel_prewarmed()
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
        reviewing = purpose == "goal_review"
        if reviewing:
            remember_notes(self.ctx, outcome)
        notes = [] if reviewing else [*self.ctx.state.pop("hook_notes", []), *outcome.notes]
        if notes:
            messages.append({"role": "user", "content": "运行时检查提醒：\n" + "\n".join(notes[-8:]),
                             PROVENANCE_KEY: PROVENANCE_RUNTIME})
            drop_stale_reasoning(messages)
        tier = self.ctx.state.get("model_tier")
        name, source, settings = self._model_route(purpose)
        selected = None if source == "llm.model" else name
        cfg = connection_config(settings, source)
        if cfg.get("managed_cloud"):
            name = selected = request_model(cfg, model_messages(messages))
        citing_turn = not reviewing and self._cite_tools and (purpose != "summary" or messages is self._history)
        if citing_turn:
            ledger, receipts = visible_receipt_ledger(extract_tool_receipts(messages))
            if ledger:
                messages = [*messages, {"role": "user", "content": ledger, PROVENANCE_KEY: PROVENANCE_RUNTIME}]
        outbound = messages
        focus_play = False
        if purpose != "summary" and not reviewing:
            state = getattr(self, "execution", {})
            if state.get("mind_opening") and (state.get("mind_drafting") or state.get("mind_draft_done")):
                from .mind_draft import fold_scaffold
                outbound = fold_scaffold(outbound)
            outbound, folded_chars = fold_blocked_write_payloads(
                outbound,
                elide_superseded_writes=self.elide_superseded_writes or self.compact_creation,
            )
            fold_pages = self._fold_read_pages()
            if self.compact_creation or fold_pages:
                from .web_creation import fold_duplicate_reads
                fold = read_progress.fold_visible if fold_pages else fold_duplicate_reads
                outbound, removed = fold(outbound)
                if removed:
                    result.diagnostics["folded_read_chars"] = result.diagnostics.get("folded_read_chars", 0) + removed
            if folded_chars:
                result.diagnostics["folded_write_chars"] = result.diagnostics.get("folded_write_chars", 0) + folded_chars
            if not state.get("steering_seen") and (state.get("mind_draft_done") or state.get("mind_preview")):
                from .draft_context import compact_delivery, compact_opening
                saved = {}
                if state.get("mind_draft_done"):
                    outbound, saved = compact_delivery(outbound, result.diagnostics.get("mind_draft"), step=state.get("step"))
                elif purpose == self.model_purpose and (self.ctx.state.get("game_production") or {}).get("game_mind"):
                    outbound, saved = compact_opening(outbound, self.ctx, result.diagnostics, state.get("step"))
                if saved:
                    totals = result.diagnostics.setdefault("mind_context_saved", {})
                    for key, amount in saved.items():
                        totals[key] = totals.get(key, 0) + amount
            if (purpose == self.model_purpose and self.ctx.budget_phase == "repair"
                    and result.diagnostics.get("play_repair")):
                from .play_repair import repair_messages
                outbound = await asyncio.to_thread(repair_messages, self, outbound, tools)
            if purpose == self.model_purpose and self.ctx.budget_phase == "verify":
                from .draft_context import compact_verification
                from .verification_next import first_play_focus
                focus = first_play_focus(self)
                had_read = any(t["function"]["name"] == "read_file" for t in tools or ())
                outbound, tools, omitted = await asyncio.to_thread(
                    compact_verification, outbound, tools, self.ctx, state, focus=focus)
                if omitted:
                    result.diagnostics["verification_files_folded"] = omitted
                # A targeted edit can provide a confirmed page without folding a write_file body.
                if focus and had_read and not any(t["function"]["name"] == "read_file" for t in tools):
                    focus_play = True
                    result.diagnostics["first_play_focus"] = dict(
                        step=state["step"], tools=[t["function"]["name"] for t in tools])
                    self._present_tools(tools)
        outbound, sanitized = sanitize_request_messages(outbound)
        if sanitized:
            result.diagnostics["sanitized_tags"] = result.diagnostics.get("sanitized_tags", 0) + sanitized
        outbound, repair_stats = repair_tool_call_messages(outbound)
        if any(repair_stats.values()):
            repairs = result.diagnostics.setdefault("tool_call_repairs", {"relabelled_ids": 0, "inserted_synthetic": 0, "dropped_orphans": 0})
            for rkey, rval in repair_stats.items():
                repairs[rkey] = repairs.get(rkey, 0) + rval
        connection = cfg["base_url"] if cfg is not settings else None
        window_key = self._window_key(name, connection)
        self.token_factor = self._route_token_factors.get(window_key, 1.0)
        self.context.token_factor = self.token_factor
        normal = int(kwargs.get("max_tokens") or cfg.get("max_tokens", 8192))
        draft_turn = None
        frame_batch = None
        sent_paths = set()
        if purpose != "summary" and not reviewing:
            tail = self._request_tail(tools, purpose, focus_play=focus_play)
            draft = result.diagnostics.get("mind_draft") or {}
            if (purpose == self.model_purpose and not state.get("steering_seen")
                    and draft.get("status") in {"drafting", "submitted"}):
                phase = "draft" if state.get("mind_drafting") else "delivery"
                draft_turn = dict(phase=phase, step=state["step"])
                if phase == "delivery":
                    draft_turn["before_first_edit"] = "first_edit_step" not in draft
                    if (draft_turn["before_first_edit"]
                            and (self.ctx.state.get("game_production") or {}).get("game_mind_handoff")
                            and {"read_file", "edit_file"} <= {s["function"]["name"] for s in tools or ()}):
                        from .draft_context import indexed_handoff
                        candidate, index = await asyncio.to_thread(indexed_handoff, outbound, self.ctx)
                        route = selected or cfg["model"]
                        if index and self.context.fits(
                                [*candidate, *tail], tools, model=route,
                                reported_window=state.get("reported_windows", {}).get(window_key),
                                output_tokens=min(normal, model_output_limit(route, normal, self.model_limits))):
                            outbound = candidate
                            draft_turn["index"] = index
            rejected = window_key in state.get("rejected_image_models", ())
            native = self.native_images and not rejected and native_vision_supported(cfg, name, self.model_limits)
            if native and purpose == self.model_purpose and state.get("mind_attempted"):
                from .draft_context import delivery_images
                outbound, frame_batch, removed = delivery_images(outbound, state, window_key)
                if removed:
                    totals = result.diagnostics.setdefault("mind_context_saved", {})
                    totals["delivery_images"] = totals.get("delivery_images", 0) + removed
            outbound.extend(tail)
            outbound = attach_native_images(outbound, self.ctx.services.storage, self.ctx.project_id,
                                            enabled=native, sent_paths=sent_paths, rejected=rejected)
        messages = model_messages(outbound)
        provider = self.model
        if connection and (bind := getattr(provider, "for_connection", None)):
            provider = bind(cfg)
        remaining = self.max_task_output_tokens - self._output_spent()
        # 摘要等辅助请求自带上限，不参与截断后的提升。
        raised = (None if purpose == "summary" or kwargs.get("max_tokens") else
                  self._escalated_limit(cfg, selected or cfg["model"], messages, tools, normal, window_key))
        self._output_escalated = raised is not None
        limit = min(raised or normal, remaining)
        limit = min(limit, model_output_limit(selected or cfg["model"], limit, self.model_limits))
        try:
            limit, effort = prepare_request(cfg, messages, tools, model=selected, max_tokens=limit,
                                            reasoning_effort="off" if reviewing else None,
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
        finishing = purpose == self.model_purpose and self.execution.get("verification_finish")
        phase = "verify" if reviewing or finishing else self.ctx.budget_phase
        if phase:
            record["budget_phase"] = phase
        if draft_turn:
            record["mind_turn"] = draft_turn
        if connection:
            record["connection"] = connection
        if finishing:
            record["verification_finish"] = True
        control = reasoning_protocol(cfg["base_url"], selected or cfg["model"], cfg.get("protocol", "openai"))
        if control:
            # A short handoff needs visible text in the remaining output allowance.
            if finishing and effort == "auto" and control in {"maas", "deepseek"}:
                effort = "off"
            elif effort == "auto" and (control != "maas" or purpose == "summary" or self.execution.get("length_retry")):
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
                            phase=phase,
                            verified_repair=bool(self.execution.get("verified_repair")) and purpose == self.model_purpose,
                            verification_finish=bool(finishing),
                            check_pause=self._check_pause,
                            accounting=record["pricing"], connection=connection,
                            on_replay=lambda: record.update(budget_replay=True),
                            on_accounting=record.update, model=selected or cfg["model"], **kwargs)
            self._calibrate_tokens(messages, tools, reply)
            self._route_token_factors[window_key] = self.token_factor
            if citing_turn:
                self.execution["subagent_receipts"] = receipts
                self.ctx.state["tool_receipts_snapshot"] = receipts
            record.update(status="completed", retries=reply.retries, finish_reason=reply.finish_reason,
                          reasoning_chars=len(reply.reasoning),
                          skill_inputs=request_skill_inputs(self.ctx.state, self.role.id, messages))
            if sent_paths and purpose == self.model_purpose and reply.finish_reason not in {"length", "content_filter"}:
                if frame_batch and reply.tool_calls and frame_batch[1] <= sent_paths:
                    state["mind_seen_frames"] = frame_batch[0]
                if (self.ctx.state.get("game_production") or {}).get("autonomous"):
                    seen = result.diagnostics.setdefault("free_images", [])
                    for identity in self.ctx.state.get("playtests", {}):
                        if identity not in seen and any(path.startswith(f"runtime/visual/{identity}/playtest-native.")
                                                        for path in sent_paths):
                            seen.append(identity)
            if draft_turn:
                names = [call.name for call in reply.tool_calls]
                draft_turn.update(read_only=bool(names) and all(name in {"read_file", "read_project"} for name in names),
                                  file_reads=names.count("read_file"), project_reads=names.count("read_project"))
            if catalog := self.ctx.state.get("canvas_catalog"):
                text, receipt = catalog
                if any(message.get("role") == "system" and isinstance(message.get("content"), str)
                       and text in message["content"] for message in messages):
                    record["canvas_input"] = receipt
            if "discover_tools" in self.allowed_tools:
                record["loaded_tools"] = sorted(set(self.ctx.state.get("loaded_tools", ())).intersection(
                    spec["function"]["name"] for spec in tools or ()))
                record["discovery_round"] = any(call.name == "discover_tools" for call in reply.tool_calls)
            if "mcp_list_tools" in self.allowed_tools:
                record["mcp_discovery_round"] = any(call.name == "mcp_list_tools" for call in reply.tool_calls)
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
            if sent_paths and image_input_rejected(error):
                error.native_image_rejected = True
                record["native_image_rejected"] = True
            record.update(status="failed", error_code=error.code)
            if error.rejected:  # 明确拒绝的请求用量为 0，而不是未知
                record.update(prompt_tokens=0, completion_tokens=0, http_status=error.status)
            elif error.code == "incomplete_stream":
                record["unreported_output_reserve"] = output_reserve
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
                self.ctx.report_reasoning_mode(record)
                self.ctx.emit("agent.model_call", record)
                remember_notes(self.ctx, await dispatch_hook(self.ctx, "after_model", purpose=purpose,
                    status=record["status"], model=record["model"], elapsed_ms=record["elapsed_ms"]))

    async def _call(self, call, key):
        return await self._executor.call(call, key, reset_discovery=self._reset_discovery,
                                         checkpoint=self._checkpoint)

    def _model_route(self, purpose: str):
        state = self.ctx.state
        cfg = self.ctx.services.settings.section("llm")
        if purpose == "goal_review":
            name, source = select_model(cfg, "qa", purpose)
            return name, source, cfg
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

    def _fold_read_pages(self):
        state = getattr(self, "execution", {})
        return (self._track_reads and self.ctx.budget_phase in (None, "build")
                and not state.get("mind_opening") and not state.get("mind_draft_done"))

    async def _compact(self, messages, tools, result, *, force=False, shrink_step: int = 0, purpose=None):
        if self._cite_tools:
            self.execution["receipt_sequence"] = number_tool_receipts(messages, self.execution.get("receipt_sequence", 0))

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
        compact_outcome = await dispatch_hook(self.ctx, "before_compact", force=force, model=selected,
                                              message_count=len(messages))
        remember_notes(self.ctx, compact_outcome)
        if compact_outcome.blocked and not force:
            return None
        flush_compaction_memories(self.ctx, messages)
        tail = self._request_tail(tools, purpose)
        if self._cite_tools and (ledger := visible_receipt_ledger(extract_tool_receipts(messages))[0]):
            tail.append({"role": "user", "content": ledger})
        try:
            data = await self.context.compact(messages, tools, self.ctx, result.artifacts, force=force,
                                              request_tail=tail,
                                              fold_reads=self._fold_read_pages() and (purpose or self.model_purpose) == self.model_purpose,
                                              read_index=read_progress.index(self.execution) if self._track_reads else "",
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
            remember_notes(self.ctx, await dispatch_hook(self.ctx, "after_compact", model=selected,
                                                         summary_mode=data.get("summary_mode"),
                                                         before_tokens=data.get("before_tokens"),
                                                         after_tokens=data.get("after_tokens")))
