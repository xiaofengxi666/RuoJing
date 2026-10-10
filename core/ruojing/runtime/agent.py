"""One expert working one task, with explicit outcomes and opt-in tool parallelism."""
import asyncio
from dataclasses import dataclass, field
from typing import Literal

from ..llm import ChatModel, LLMError
from .roles import Role
from .tools import ToolContext, ToolRegistry

CONTEXT_BUDGET = 160_000   # characters kept in the prompt before old tool outputs are elided
KEEP_RECENT = 8            # tool messages always kept verbatim


@dataclass
class AgentResult:
    text: str
    artifacts: list[str] = field(default_factory=list)
    steps: int = 0
    usage: dict = field(default_factory=lambda: {"prompt_tokens": 0, "completion_tokens": 0})
    status: Literal["completed", "incomplete", "failed"] = "incomplete"
    termination_reason: str = "not_started"
    tool_errors: list[dict] = field(default_factory=list)


class Agent:
    def __init__(self, role: Role, model: ChatModel, registry: ToolRegistry, ctx: ToolContext, *,
                 system: str, max_steps: int = 24, stop_tools: frozenset[str] = frozenset()):
        self.role = role
        self.model = model
        self.registry = registry
        self.ctx = ctx
        self.system = system
        self.max_steps = max_steps
        self.stop_tools = stop_tools
        self.allowed_tools = list(role.tools)
        library = getattr(ctx.services, "library", None)
        if library and any(item["enabled"] and (not item["roles"] or role.id in item["roles"]) for item in library.entries("mcps")):
            self.allowed_tools.extend(["mcp_list_tools", "mcp_call_tool"])

    async def run(self, task: str) -> AgentResult:
        result = AgentResult(text="")
        try:
            return await self._run(task, result)
        except LLMError as error:
            result.text = str(error)
            result.status = "failed"
            result.termination_reason = "model_error"
            return result

    async def _run(self, task: str, result: AgentResult) -> AgentResult:
        messages: list[dict] = [{"role": "system", "content": self.system}, {"role": "user", "content": task}]
        tools = self.registry.specs(self.allowed_tools)
        for step in range(1, self.max_steps + 1):
            result.steps = step
            reply = await self._sample(messages, tools, result)
            assistant = {"role": "assistant", "content": reply.content or None}
            if reply.tool_calls:
                assistant["tool_calls"] = [{"id": c.id, "type": "function",
                                            "function": {"name": c.name, "arguments": c.arguments}}
                                           for c in reply.tool_calls]
            messages.append(assistant)
            if reply.content:
                self.ctx.emit("agent.message", {"text": reply.content})
            # Truncated/filtered output is not a completed response, even if it contains prose
            # or some apparently complete tool calls. Do not execute a partial tool batch.
            if reply.finish_reason in {"length", "content_filter"}:
                result.text = (reply.content or "").strip() or "模型响应未完整结束。"
                result.status = "failed" if reply.finish_reason == "content_filter" else "incomplete"
                result.termination_reason = f"model_{reply.finish_reason}"
                return result
            if not reply.tool_calls:
                result.text = (reply.content or "").strip()
                if not result.text:
                    result.text = "模型未返回任务结果。"
                    result.termination_reason = "empty_response"
                elif self.stop_tools.intersection(self.role.tools):
                    result.termination_reason = "missing_stop_tool"
                else:
                    result.status = "completed"
                    result.termination_reason = "final_response"
                return result
            index = 0
            while index < len(reply.tool_calls):
                batch = [reply.tool_calls[index]]
                index += 1
                if self._parallel_safe(batch[0]):
                    while index < len(reply.tool_calls) and self._parallel_safe(reply.tool_calls[index]):
                        batch.append(reply.tool_calls[index])
                        index += 1
                outputs = await self._calls(batch)
                for call, (ok, output) in zip(batch, outputs):
                    messages.append({"role": "tool", "tool_call_id": call.id, "content": output.text})
                    result.artifacts.extend(a for a in output.artifacts if a not in result.artifacts)
                    if not ok:
                        result.tool_errors.append({"call_id": call.id, "tool": call.name, "error": output.text})
                    if ok and call.name in self.stop_tools:
                        result.text = (reply.content or "").strip() or output.text
                        result.status = "completed"
                        result.termination_reason = "stop_tool"
                        return result
            self._compact(messages)
        # Out of steps: one last tool-free request for an honest summary of where the work stands.
        # The summary is descriptive only: it cannot turn an exhausted task into a success.
        result.termination_reason = "max_steps"
        messages.append({"role": "user", "content": "已达到步数上限。请不要再调用工具，直接总结已完成的内容、产出文件和未完成的问题。"})
        try:
            reply = await self._sample(messages, None, result)
            result.text = (reply.content or "").strip() or "已达到步数上限，未给出总结。"
        except LLMError as error:
            result.text = f"已达到步数上限，生成总结失败：{error}"
        return result

    def _parallel_safe(self, call) -> bool:
        return call.name not in self.stop_tools and self.registry.supports_parallel(call.name)

    async def _calls(self, calls):
        if len(calls) == 1:
            return [await self._call(calls[0])]
        running = [asyncio.create_task(self._call(call)) for call in calls]
        try:
            return await asyncio.gather(*running)
        except BaseException:
            # A failed/cancelled batch must not leave tool handlers writing after its task ends.
            for future in running:
                future.cancel()
            await asyncio.gather(*running, return_exceptions=True)
            raise

    async def _sample(self, messages, tools, result: AgentResult):
        async with self.ctx.lane("llm"):
            reply = await self.model.chat(messages, tools or None,
                                          on_delta=lambda text: self.ctx.emit("agent.delta", {"text": text}))
        for key in ("prompt_tokens", "completion_tokens"):
            result.usage[key] += int(reply.usage.get(key, 0) or 0)
        return reply

    async def _call(self, call):
        self.ctx.emit("tool.started", {"call_id": call.id, "tool": call.name, "arguments": call.arguments[:2000]})
        ok, output = await self.registry.call(self.ctx, call.name, call.arguments, self.allowed_tools)
        self.ctx.emit("tool.completed", {"call_id": call.id, "tool": call.name, "ok": ok, "output": output.text[:4000],
                                         "artifacts": output.artifacts})
        return ok, output

    @staticmethod
    def _compact(messages: list[dict]) -> None:
        size = sum(len(m.get("content") or "") for m in messages)
        if size <= CONTEXT_BUDGET:
            return
        tool_indexes = [i for i, m in enumerate(messages) if m["role"] == "tool"]
        for index in tool_indexes[:-KEEP_RECENT]:
            content = messages[index]["content"]
            if len(content) > 400:
                messages[index]["content"] = content[:300] + "\n…（较早的工具输出已省略，如需请重新读取）"
                size -= len(content) - len(messages[index]["content"])
                if size <= CONTEXT_BUDGET:
                    return
