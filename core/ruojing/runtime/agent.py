"""One expert working one task, with explicit outcomes and opt-in tool parallelism."""
import asyncio
import contextlib
import hashlib
import json
import time
from dataclasses import asdict, dataclass, field, replace
from typing import Literal

from ..library import catalog_for, knowledge_for, indexed_knowledge_for
from ..llm import ChatModel, LLMError, ToolCall, cached_tokens
from .roles import Role
from .tools import ToolContext, ToolOutput, ToolRegistry
from .context import ContextLimitError, ContextWindow, request_size
from .rollout import JournalError, RecoveryRequired, SessionJournal, restore_state, rollout_dir, saved_state


TRUNCATED_REPLY = "（上一条回复未完整结束，其中的工具调用没有执行。）"
# 可纠正的结束方式：先追加一次提示让模型重来，超过次数才判为未完成/失败。
NUDGES = {
    "model_length": (2, "上一条回复超出输出长度上限被截断，其中的工具调用均未执行。请把大文件拆成多次较小的写入"
                        "（先写骨架，再用 edit_file 分段补充），每次回复只做一小步。"),
    "model_content_filter": (1, "上一条回复被服务方内容审核拦截，未执行任何工具。请换用中性、专业的表述继续完成当前任务，"
                                "避免可能被判为敏感的措辞。"),
    "missing_stop_tool": (1, "本任务必须调用 {tools} 提交结构化结果后才算完成，仅回复文字无效。请现在调用该工具提交。"),
}
# 参考 DeepSeek Harness 的 repeat-tool-reminder（未复制代码）：同一工具以完全相同的参数连续调用
# 达到这些次数时追加一条建议性提醒；不阻止调用，失败重复仍由 repeated_failures 纠正与终止。
REPEAT_THRESHOLDS = (3, 5, 8)
REPEAT_REMINDER = ("你在用完全相同的参数重复调用同一个工具。再次调用前请先分析上一次的结果："
                   "任务尚未完成时换一种方法或不同参数，不要重复同一调用。")
REPEAT_DETAILED = ("工具 {tool} 已连续 {count} 次以完全相同的参数调用，参数：{arguments}\n"
                   "重复调用不会得到新结果。请检查最近的工具输出，决定改用其他方法、收集不同的证据，"
                   "或如实说明阻碍并结束任务。")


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


class Agent:
    def __init__(self, role: Role, model: ChatModel, registry: ToolRegistry, ctx: ToolContext, *,
                 system: str, max_steps: int = 24, stop_tools: frozenset[str] = frozenset(),
                 model_purpose: str = "task"):
        self.role = role
        self.model = model
        self.model_purpose = model_purpose
        self.registry = registry
        self.ctx = ctx
        self.system = system
        self.max_steps = max_steps
        self.base_max_steps = max_steps
        self.stop_tools = stop_tools
        self.allowed_tools = list(role.tools)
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
        settings = ctx.state.get("runtime_settings") or ctx.services.settings.section("agent")
        self.context = ContextWindow(int(settings.get("context_budget", 160_000)))
        self.max_parallel_tools = int(settings.get("max_parallel_tools", 4))
        self.llm_compaction = bool(settings.get("llm_compaction", True))
        self.max_context_retries = int(settings.get("max_context_retries", 3))
        self._prewarmed: dict[str, asyncio.Task] = {}
        library = getattr(ctx.services, "library", None)
        from ..tools.builtin import available_mcps
        if library and available_mcps(ctx):
            self.allowed_tools.extend(["mcp_list_tools", "mcp_call_tool"])

    async def run(self, task: str) -> AgentResult:
        self.journal = None
        if self.ctx.run_id:
            identity = {"project_id": self.ctx.project_id, "run_id": self.ctx.run_id,
                        "session_id": self.ctx.session_id or self.ctx.task_id or f"role:{self.role.id}",
                        "role": self.role.id}
            self.journal = SessionJournal(rollout_dir(self.ctx.services.storage, self.ctx.project_id, self.ctx.run_id), identity)
        result = AgentResult(text="")
        self.execution = {"phase": "sample", "step": 1, "next_call": 0, "calls": [],
                          "failures": [], "successes": 0, "previous_failures": None, "repeated_failures": 0}
        self.messages = [{"role": "system", "content": self.system}, {"role": "user", "content": task}]
        self._journaled: list[str] = []  # 已写入日志的消息（逐条序列化），用于只追加变化的后缀
        if self.journal:
            finished = self.journal.latest("finished")
            if finished:
                restore_state(self.ctx, finished["state"])
                return AgentResult(**finished["result"])
            snapshot = self.journal.snapshot()
            if snapshot:
                self.messages = snapshot["messages"]
                self._journaled = [self._encode(message) for message in self.messages]
                self.execution = snapshot["execution"]
                result = AgentResult(**snapshot["result"])
                self.max_steps = snapshot["max_steps"]
                # New permissions may remove tools; recovery must not grant them back.
                self.allowed_tools = [name for name in snapshot["allowed_tools"] if name in self.allowed_tools]
                self.stop_tools = frozenset(snapshot["stop_tools"])
                restore_state(self.ctx, snapshot["state"])
                self.context.summary = snapshot["summary"]
                index = snapshot["checkpoint_index"]
                self.context.checkpoint = self.messages[index] if index is not None else None
                result.diagnostics["resumptions"] = result.diagnostics.get("resumptions", 0) + 1
                # Replay runtime facts in DURABLE completion order, not model order.
                last_checkpoint = max(e["seq"] for e in self.journal.events if e["type"] == "checkpoint")
                for event in self.journal.events:
                    if event["seq"] > last_checkpoint and event["type"] == "tool.completed":
                        restore_state(self.ctx, event["data"]["state"])
                self.ctx.emit("agent.resumed", {"step": self.execution["step"]})
            elif self.journal.events:
                raise JournalError("执行日志缺少初始检查点，无法推断已执行步骤")
        self.result = result
        if self.journal and (pending := self.journal.pending(self.registry)):
            raise RecoveryRequired("中断时有工具尚未确认执行结果，请核对后选择重试或跳过。", pending)
        try:
            result = await self._run(task, result)
        except ContextLimitError as error:
            result.text = str(error)
            result.termination_reason = "context_limit"
        except LLMError as error:
            result.text = str(error)
            # 空响应在模型层已重试过；与循环内的空回复一致，记为未完成以便按能力不足升级模型。
            result.status = "incomplete" if error.code == "empty_response" else "failed"
            result.termination_reason = error.code
        finally:
            await self._cancel_prewarmed()
        if self.journal:
            self.journal.append("finished", {"result": asdict(result), "state": saved_state(self.ctx)})
        return result

    @staticmethod
    def _encode(message: dict) -> str:
        return json.dumps(message, ensure_ascii=False, sort_keys=True)

    def _checkpoint(self):
        if self.journal:
            # 只记录与上次检查点不同的消息后缀：追加只写新消息，压缩改写历史时从首个变化处整段替换。
            encoded = [self._encode(message) for message in self.messages]
            base, shared = 0, min(len(encoded), len(self._journaled))
            while base < shared and encoded[base] == self._journaled[base]:
                base += 1
            self.journal.append("checkpoint", {
                "base": base, "tail": self.messages[base:], "execution": self.execution, "result": asdict(self.result),
                "state": saved_state(self.ctx), "summary": self.context.summary,
                "checkpoint_index": next((i for i, message in enumerate(self.messages)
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
        self.messages.append({"role": "user", "content":
            "用户在运行中追加了以下要求。保留原任务目标；冲突时以最新要求为准。"
            "先检查已有成果，在当前职责内调整工作，不能仅在总结中复述要求。\n\n" +
            "\n\n".join(f"[{item['seq']}] {item['text']}" for item in pending)})
        self.execution["steering_seen"] = pending[-1]["seq"]
        for item in pending:
            item["received"] = True
        self.execution.pop("repeat", None)  # 新要求下再次调用同一工具不算原地打转
        self.execution["repeated_failures"] = 0
        self.execution["previous_failures"] = None
        step = int(self.execution.get("step", 1))
        cap = max(self.max_steps, self.base_max_steps * 2, step + 12)
        bonus = max(12, self.base_max_steps // 2)
        self.max_steps = min(cap, max(self.max_steps + bonus, step + self.base_max_steps - 1))
        self.result.diagnostics["steering_revision"] = pending[-1]["seq"]
        self._checkpoint()  # The cursor and messages are persisted together before inference.
        self.ctx.emit("agent.steered", {"ids": [item["id"] for item in pending],
                                       "revision": pending[-1]["seq"], "max_steps": self.max_steps})
        return True

    def _has_steering(self) -> bool:
        return any(item.get("status", "queued") != "withdrawn"
                   and item["seq"] > self.execution.get("steering_seen", 0)
                   for item in (self.ctx.steering() if self.ctx.steering else []))

    async def _cancel_prewarmed(self):
        if not self._prewarmed:
            return
        tasks = list(self._prewarmed.values())
        self._prewarmed.clear()
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _run(self, task: str, result: AgentResult) -> AgentResult:
        messages, state = self.messages, self.execution
        tools = self.registry.specs(self.allowed_tools)
        while state["step"] <= self.max_steps:
            result.steps = state["step"]
            if state["phase"] == "sample":
                self._receive_steering()
                self._checkpoint()
                reply = await self._sample(messages, tools, result)
                if self._has_steering():
                    # Requirements changed during inference. No proposed tool has run yet.
                    await self._cancel_prewarmed()
                    self.ctx.emit("agent.message", {"text": "已收到补充要求，正在重新考虑下一步。"})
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
                    if reply.reasoning:
                        # DeepSeek 等思考模式要求工具调用轮次回传推理内容，缺失会被拒绝；新一轮用户消息后再清除。
                        assistant["reasoning_content"] = reply.reasoning
                messages.append(assistant)
                if reply.content:
                    self.ctx.emit("agent.message", {"text": reply.content})
                if truncated:
                    if self._nudge(f"model_{reply.finish_reason}"):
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
                # The complete model decision lands BEFORE any tool starts.
                self._checkpoint()
            calls = [ToolCall(**call) for call in state["calls"]]
            while state["next_call"] < len(calls):
                index = state["next_call"]
                current_key = f"{state['step']}:{index}"
                if self._has_steering() and not (self.journal and self.journal.tool_record(current_key)):
                    # Complete the protocol exchange without starting stale decisions.
                    # Durable calls still replay their real results after a restart.
                    if prewarmed := self._prewarmed.pop(calls[index].id, None):
                        prewarmed.cancel()
                        with contextlib.suppress(BaseException):
                            await prewarmed
                    messages.append({"role": "tool", "tool_call_id": calls[index].id,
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
                for call, (ok, output) in zip(batch, outputs):
                    messages.append({"role": "tool", "tool_call_id": call.id, "content": output.text})
                    for key in ("prompt_tokens", "completion_tokens"):
                        result.usage[key] += int(output.usage.get(key, 0) or 0)
                    result.artifacts.extend(a for a in output.artifacts if a not in result.artifacts)
                    state["next_call"] += 1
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
                    if ok and call.name in self.stop_tools and not self._has_steering():
                        result.text = (state.get("reply_text") or "").strip() or output.text
                        result.status = "completed"
                        result.termination_reason = "stop_tool"
                        return result
                self._checkpoint()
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
            due = state.pop("repeat_due", None)
            if due and state["repeated_failures"] < 3:  # 失败重复已有更强的纠错提示
                self._remind_repeat(due)
            state.update(phase="sample", step=state["step"] + 1, calls=[], next_call=0)
        result.termination_reason = "max_steps"
        if state["phase"] != "final_summary":
            messages.append({"role": "user", "content": "已达到步数上限。请不要再调用工具，直接总结已完成的内容、产出文件和未完成的问题。"})
            state["phase"] = "final_summary"
        self._checkpoint()
        try:
            self._receive_steering()
            reply = await self._sample(messages, None, result, purpose="summary")
            result.text = (reply.content or "").strip() or "已达到步数上限，未给出总结。"
        except (LLMError, ContextLimitError) as error:
            result.text = f"已达到步数上限，生成总结失败：{error}"
        return result

    def _nudge(self, reason: str) -> bool:
        """追加一次纠正提示并进入下一步；次数用完或已到最后一步时返回 False。"""
        limit, text = NUDGES[reason]
        used = self.execution.setdefault("nudges", {})
        if used.get(reason, 0) >= limit or self.execution["step"] >= self.max_steps:
            return False
        used[reason] = used.get(reason, 0) + 1
        text = text.format(tools="、".join(sorted(self.stop_tools.intersection(self.allowed_tools))))
        self.messages.append({"role": "user", "content": text})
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

    def _remind_repeat(self, due: dict):
        text = REPEAT_REMINDER if due["count"] == REPEAT_THRESHOLDS[0] else REPEAT_DETAILED.format(**due)
        # 追加在本步全部工具结果之后，不改写已有历史，保持提示词缓存前缀稳定。
        self.messages.append({"role": "user", "content": text})
        self.result.diagnostics["repeat_reminders"] = self.result.diagnostics.get("repeat_reminders", 0) + 1
        self.ctx.emit("agent.recovery", {"message": f"已连续 {due['count']} 次以相同参数调用 {due['tool']}，已提醒专家换用其他方法。"})

    @staticmethod
    def _drop_stale_reasoning(messages: list[dict]):
        """推理内容只需在当前工具调用链内回传；其后出现用户消息即进入新一轮，旧推理不再发送。"""
        last_user = next(i for i in range(len(messages) - 1, -1, -1) if messages[i]["role"] == "user")
        for message in messages[:last_user]:
            message.pop("reasoning_content", None)

    def _parallel_safe(self, call) -> bool:
        return call.name not in self.stop_tools and self.registry.supports_parallel(call.name)

    async def _calls(self, calls, keys):
        if len(calls) == 1:
            return [await self._call(calls[0], keys[0])]
        semaphore = asyncio.Semaphore(self.max_parallel_tools)

        async def bounded(call, key):
            async with semaphore:
                return await self._call(call, key)

        running = [asyncio.create_task(bounded(call, key)) for call, key in zip(calls, keys)]
        try:
            # gather preserves MODEL order even when completion events arrive in
            # reverse order. Mutations/stop tools remain barriers in the caller.
            return await asyncio.gather(*running)
        except BaseException:
            # A failed/cancelled batch must not leave tool handlers writing after its task ends.
            for future in running:
                future.cancel()
            await asyncio.gather(*running, return_exceptions=True)
            raise

    async def _sample(self, messages, tools, result: AgentResult, *, purpose=None):
        async def retry(data):
            await self._cancel_prewarmed()
            nonlocal prewarm_barrier
            prewarm_barrier = False
            result.diagnostics["model_retries"] += 1
            self.ctx.emit("agent.retry", data)

        prewarm_barrier = False

        def on_tool_call(tc: ToolCall, _index: int):
            nonlocal prewarm_barrier
            if prewarm_barrier or not tools or self._has_steering():
                return
            if not self._parallel_safe(tc) or tc.name not in self.allowed_tools:
                prewarm_barrier = True
                return
            if len(self._prewarmed) >= self.max_parallel_tools or tc.id in self._prewarmed:
                return
            call_ctx = replace(self.ctx, active_call_id=tc.id, active_tool=tc.name)
            self._prewarmed[tc.id] = asyncio.create_task(
                self.registry.call(call_ctx, tc.name, tc.arguments, self.allowed_tools)
            )

        self._drop_stale_reasoning(messages)
        await self._compact(messages, tools, result)
        if self.execution.get("context_attempt", 0) > self.max_context_retries:
            raise ContextLimitError("保存的上下文恢复次数已超过当前上限。")
        for attempt in range(self.execution.get("context_attempt", 0), self.max_context_retries + 1):
            self._checkpoint()
            size = request_size(messages, tools)
            result.diagnostics["peak_request_chars"] = max(result.diagnostics["peak_request_chars"], size)
            try:
                async with self.ctx.lane("llm"):
                    reply = await self._chat(messages, tools or None, result, purpose or self.model_purpose, on_retry=retry,
                                             on_delta=lambda text: self.ctx.emit("agent.delta", {"text": text}),
                                             on_tool_call=on_tool_call if tools else None)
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
                await self._compact(messages, tools, result, force=True, shrink_step=attempt)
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
        tier = self.ctx.state.get("model_tier")
        selected = self.ctx.services.model_name(self.role.id, purpose, tier=tier)
        record = dict(model=selected or self.ctx.services.settings.get("llm.model"), purpose=purpose,
                      role=self.role.id, tier=tier, status="interrupted", prompt_tokens=None,
                      completion_tokens=None, retries=0)
        started = time.monotonic()
        try:
            reply = await self.model.chat(messages, tools, model=selected, **kwargs)
            record.update(status="completed", retries=reply.retries)
            for key in ("prompt_tokens", "completion_tokens"):
                value = reply.usage.get(key)
                if type(value) is int and value >= 0:
                    record[key] = value
            if (cached := cached_tokens(reply.usage)) is not None:
                record["cached_tokens"] = cached
            return reply
        except LLMError as error:
            record.update(status="failed", error_code=error.code)
            raise
        finally:
            record["elapsed_ms"] = round((time.monotonic() - started) * 1000)
            result.model_calls.append(record)
            self.ctx.emit("agent.model_call", record)

    async def _call(self, call, key):
        recorded = self.journal.tool_record(key) if self.journal else None
        if recorded and recorded["type"] == "tool.completed":
            data = recorded["data"]
            output = ToolOutput(data["text"], data["artifacts"], data.get("usage", {}))
            self.ctx.emit("tool.completed", {"call_id": call.id, "tool": call.name, "ok": data["ok"],
                                            "output": output.text[:4000], "artifacts": output.artifacts, "replayed": True})
            return data["ok"], output
        if recorded and recorded["type"] == "tool.started" and not self.registry.replay_safe(call.name):
            raise RecoveryRequired("工具执行状态尚未核对。", self.journal.pending(self.registry))
        skip = recorded and recorded["type"] == "tool.resolved" and recorded["data"]["decision"] == "skip"
        if self.journal and not skip:
            self.journal.append("tool.started", {"key": key, "call": asdict(call)})
        self.ctx.emit("tool.started", {"call_id": call.id, "tool": call.name, "arguments": call.arguments[:2000]})
        if skip:
            if prewarmed := self._prewarmed.pop(call.id, None):
                prewarmed.cancel()
                with contextlib.suppress(BaseException):
                    await prewarmed
            ok, output = False, ToolOutput("错误：用户选择不重放中断调用，执行结果未确认。先检查实际状态，不得假定成功或原样重复操作。")
        elif prewarmed := self._prewarmed.pop(call.id, None):
            ok, output = await prewarmed
            result_diag = self.result.diagnostics
            result_diag["prewarmed_tools"] = result_diag.get("prewarmed_tools", 0) + 1
        else:
            call_ctx = replace(self.ctx, active_call_id=call.id, active_tool=call.name)
            ok, output = await self.registry.call(call_ctx, call.name, call.arguments, self.allowed_tools)
        if self.journal:
            self.journal.append("tool.completed", {"key": key, "ok": ok, "text": output.text,
                                                   "artifacts": output.artifacts, "usage": output.usage, "state": saved_state(self.ctx)})
        self.ctx.emit("tool.completed", {"call_id": call.id, "tool": call.name, "ok": ok, "output": output.text[:4000],
                                         "artifacts": output.artifacts})
        return ok, output

    async def _compact(self, messages, tools, result, *, force=False, shrink_step: int = 0):
        async def summarize(history, max_tokens):
            self.ctx.emit("agent.compacting", {"phase": "summary"})
            result.diagnostics["summary_calls"] += 1

            def retry(data):
                result.diagnostics["model_retries"] += 1
                self.ctx.emit("agent.retry", {**data, "purpose": "summary"})

            # A summary shares the global LLM lane, has bounded input/output/time,
            # emits no task deltas and cannot execute a provider's stray tool call.
            async with asyncio.timeout(60):
                async with self.ctx.lane("llm"):
                    reply = await self._chat(history, None, result, "summary", max_tokens=max_tokens, on_retry=retry)
            for key in ("prompt_tokens", "completion_tokens"):
                result.usage[key] += int(reply.usage.get(key, 0) or 0)
            return reply

        tier = self.ctx.state.get("model_tier")
        selected = self.ctx.services.model_name(self.role.id, self.model_purpose, tier=tier)
        try:
            data = await self.context.compact(messages, tools, self.ctx, result.artifacts, force=force,
                                              summarize=summarize if self.llm_compaction else None,
                                              model=selected, shrink_step=shrink_step)
        except (OSError, ValueError) as error:
            raise ContextLimitError(f"历史记录无法保存，已停止压缩以保留原始信息：{type(error).__name__}") from error
        if data:
            result.diagnostics["context_compactions"] += 1
            if data.get("summary_mode") == "fallback" and self.llm_compaction:
                result.diagnostics["summary_fallbacks"] += 1
            self.ctx.emit("agent.compacted", data)
