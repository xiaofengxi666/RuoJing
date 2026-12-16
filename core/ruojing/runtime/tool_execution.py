"""Session tool execution, from speculative read through durable completion."""
import asyncio
import contextlib
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace

from ..llm import LLMError, ToolCall
from .budget import RunBudgetPause
from .rollout import JournalError, RecoveryRequired, RunPaused, SessionJournal, TaskQuestion, saved_state
from .tools import ToolContext, ToolOutput, ToolRegistry


def _event_preview(output: ToolOutput) -> dict:
    """The full result stays in the journal. Never require parsing a partial JSON preview."""
    return {"output": output.text[:4000], "output_chars": len(output.text),
            "output_truncated": len(output.text) > 4000}


def publish_execution_plan(ctx: ToolContext) -> None:
    if ctx.publish_execution_plan is not None and (plan := ctx.state.get("execution_plan")):
        ctx.publish_execution_plan(plan)


@dataclass(kw_only=True)
class ToolExecutor:
    ctx: ToolContext
    registry: ToolRegistry
    journal: SessionJournal | None
    execution: dict
    diagnostics: dict
    scope: Callable[[], list[str]]
    has_steering: Callable[[], bool]
    remaining_seconds: Callable[[], float]
    stop_tools: frozenset[str]
    limit: int
    _prewarmed: dict[str, tuple[ToolCall, dict, asyncio.Task]] = field(default_factory=dict, init=False)
    _prewarm_barrier: bool = field(default=False, init=False)

    def deadline(self) -> float:
        return asyncio.get_running_loop().time() + max(0.0, self.remaining_seconds())

    def _parallel_safe(self, call) -> bool:
        return (call.name not in self.stop_tools and not self.registry.supports_background(call.name)
                and self.registry.supports_parallel(call.name))

    def batch(self, calls: list[ToolCall], start: int) -> list[ToolCall]:
        """Only consecutive parallel-safe calls may share a batch."""
        end = start + 1
        if self._parallel_safe(calls[start]) and not self.has_steering():
            while end < len(calls) and self._parallel_safe(calls[end]):
                end += 1
        return calls[start:end]

    def _can_prewarm(self, call: ToolCall) -> bool:
        return self._parallel_safe(call) and self.registry.replay_safe(call.name) and call.name in self.scope()

    def prewarm(self, tc: ToolCall, _index: int) -> None:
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
        if self._prewarm_barrier or self.has_steering():
            return
        if not self._can_prewarm(tc):
            self._prewarm_barrier = True
            return
        if len(self._prewarmed) >= self.limit or tc.id in self._prewarmed:
            return
        staged: dict = {}
        call_ctx = replace(self.ctx, active_call_id=tc.id, active_tool=tc.name, staged_state=staged,
                           deadline=self.deadline())
        self._prewarmed[tc.id] = (replace(tc), staged, asyncio.create_task(
            self.registry.call(call_ctx, tc.name, tc.arguments, self.scope())
        ))

    async def cancel_prewarmed(self):
        self._prewarm_barrier = False
        if not self._prewarmed:
            return
        tasks = [task for _, _, task in self._prewarmed.values()]
        self._prewarmed.clear()
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def discard_prewarmed(self, call_id: str):
        if entry := self._prewarmed.pop(call_id, None):
            entry[2].cancel()
            with contextlib.suppress(BaseException):
                await entry[2]

    async def prepare_calls(self, messages: list[dict], calls: list[ToolCall], step: int) -> list[ToolCall]:
        normalized = self._normalize_calls(messages, calls, step)
        if self._prewarmed:
            # A stream may omit calls or change their order. Only use reads from the
            # final safe prefix, before the first write, stop or background call.
            keep = set()
            for call in normalized:
                if not self._can_prewarm(call):
                    break
                entry = self._prewarmed.get(call.id)
                if entry and (entry[0].name, entry[0].arguments) == (call.name, call.arguments):
                    keep.add(call.id)
            for call_id in self._prewarmed.keys() - keep:
                await self.discard_prewarmed(call_id)
        return normalized

    def _normalize_calls(self, messages: list[dict], calls: list[ToolCall], step: int) -> list[ToolCall]:
        """Repair provider IDs without attaching a speculative read to a different call."""
        seen_ids = {
            tc["id"]
            for m in messages
            if m.get("role") == "assistant"
            for tc in (m.get("tool_calls") or ())
            if isinstance(tc, dict) and isinstance(tc.get("id"), str) and tc["id"].strip()
        }
        batch_kept_ids: set[str] = set()
        normalized_calls = []
        for pos, c in enumerate(calls):
            orig_id = c.id
            if not isinstance(orig_id, str) or not orig_id.strip() or orig_id in seen_ids:
                new_id = f"rj_tc_{step}_{pos}"
                while new_id in seen_ids:
                    new_id += "_x"
                c = replace(c, id=new_id)
                if orig_id not in batch_kept_ids and orig_id in self._prewarmed:
                    pw_tc, pw_staged, pw_task = self._prewarmed[orig_id]
                    if pw_tc.name == c.name and pw_tc.arguments == c.arguments:
                        self._prewarmed.pop(orig_id)
                        self._prewarmed[new_id] = (replace(pw_tc, id=new_id), pw_staged, pw_task)
            else:
                batch_kept_ids.add(orig_id)
            seen_ids.add(c.id)
            normalized_calls.append(c)
        return normalized_calls

    async def run_parallel(self, calls, keys, *, invoke):
        semaphore = asyncio.Semaphore(self.limit)
        pause = None

        async def bounded(call, key):
            nonlocal pause
            async with semaphore:
                if pause is not None:
                    raise pause
                try:
                    return await invoke(call, key)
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

    async def call(self, call: ToolCall, key: str, *, reset_discovery, checkpoint) -> tuple[bool, ToolOutput]:
        self.ctx.check_pause()
        recorded = self.journal.tool_record(key) if self.journal else None
        if recorded and recorded["type"] == "tool.completed" and not recorded["data"].get("uncertain"):
            return self._replay(call, recorded["data"])
        resolution = recorded["data"] if recorded and recorded["type"] == "tool.resolved" else {}
        if resolution.get("decision") == "answer":
            reset_discovery()
            return self._answer(call, key, resolution)
        if (recorded and self.journal.unresolved(recorded)
                and (recorded["type"] != "tool.started" or not self.registry.replay_safe(call.name))):
            raise RecoveryRequired("工具执行状态尚未核对。", self.journal.pending(self.registry))

        skip = resolution.get("decision") == "skip"
        approval_target = resolution.get("approval_target")
        prewarmed = self._prewarmed.get(call.id)
        if prewarmed and (skip or (prewarmed[0].name, prewarmed[0].arguments) != (call.name, call.arguments)):
            await self.discard_prewarmed(call.id)
            prewarmed = None
        if not skip and not prewarmed and self.remaining_seconds() <= 0:
            raise LLMError("达到单任务运行时长预算，该工具未执行，已保留成果。", code="task_time_budget")
        if self.journal and not skip:
            self.journal.append("tool.started", {"key": key, "call": asdict(call), "approval_target": approval_target})
        self.ctx.emit("tool.started", {"call_id": call.id, "tool": call.name,
                                       "arguments": self.ctx.services.redact(call.arguments)[:2000]})
        if skip:
            ok, output = self._skip(call, resolution)
        elif prewarmed:
            ok, output = await self._accept_prewarmed(call.id)
        else:
            ok, output = await self._invoke(call, key, approval_target)
        self._commit(call, key, approval_target, ok, output)
        if output.uncertain and self.journal:
            # The timeout is durable. Effects still need a decision before another call.
            checkpoint()
            raise RecoveryRequired("工具执行结果未确认；请检查恢复选项后继续。", self.journal.pending(self.registry))
        return ok, output

    def _replay(self, call, data):
        text = self.ctx.services.redact(data["text"])
        output = ToolOutput(text, data["artifacts"], data.get("usage", {}),
                            data.get("timed_out", False), data.get("error_code"),
                            error_category=data.get("error_category"), elapsed_ms=data.get("elapsed_ms", 0),
                            receipt=data.get("receipt"),
                            images=list(data.get("images") or []), observation_digest=data.get("observation_digest"),
                            model_text=data.get("model_output"), user_answer=data.get("user_answer") is True)
        self.ctx.emit("tool.completed", {"call_id": call.id, "tool": call.name, "ok": data["ok"],
                                        **_event_preview(output), "artifacts": output.artifacts, "replayed": True,
                                        "timed_out": output.timed_out, "error_code": output.error_code,
                                        "error_category": output.error_category, "elapsed_ms": output.elapsed_ms,
                                        "usage": output.usage, **({"receipt": output.receipt} if output.receipt is not None else {})})
        return data["ok"], output

    def _answer(self, call, key, resolution):
        output = ToolOutput(str(resolution.get("value") or ""), user_answer=True)
        self.journal.append("tool.completed", {"key": key, "ok": True, "text": output.text,
                                               "artifacts": [], "usage": {}, "timed_out": False, "user_answer": True,
                                               "state": saved_state(self.ctx)})
        self.ctx.emit("tool.completed", {"call_id": call.id, "tool": call.name, "ok": True,
                                         **_event_preview(output), "artifacts": [], "replayed": True})
        return True, output

    @staticmethod
    def _skip(call, resolution):
        if call.name == "ask_user":
            return True, ToolOutput("用户选择跳过该问题。请基于现有信息继续，不要重复询问同一问题。")
        if resolution.get("reason") == "approval":
            return False, ToolOutput("用户拒绝了本次调用，工具未执行。请在已有授权范围内继续，不要重复申请同一操作。")
        return False, ToolOutput("错误：用户选择不重放中断调用，执行结果未确认。先检查实际状态，不得假定成功或原样重复操作。")

    async def _accept_prewarmed(self, call_id):
        _, staged, task = self._prewarmed.pop(call_id)
        ok, output = await task
        for state_key, value in staged.items():
            if isinstance(value, dict):
                self.ctx.state.setdefault(state_key, {}).update(value)
            else:
                self.ctx.state[state_key] = value
        self.diagnostics["prewarmed_tools"] = self.diagnostics.get("prewarmed_tools", 0) + 1
        return ok, output

    async def _invoke(self, call, key, approval_target):
        call_ctx = replace(self.ctx, active_call_id=call.id, active_tool=call.name,
                           draft_preview=call.name == "play_game" and bool(self.execution.get("mind_drafting")),
                           presented_mcp=self.execution.get("presented_mcp", {}),
                           presented_tools=frozenset(self.scope()) if call.name == "discover_tools" else frozenset(),
                           delegation_snapshot=(self.execution.get("background_jobs", {}).get(key, {}).get("delegation_snapshot")
                                                if call.name == "delegate_task" else None),
                           deadline=self.deadline(), approval_target=approval_target, active_call_key=key)
        if call.name == "review_playtest" and key.startswith(("routes:", "delivery-visual:", "free:")):
            call_ctx.budget_phase = "verify"
        try:
            return await self.registry.call(call_ctx, call.name, call.arguments, self.scope())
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

    def _commit(self, call, key, approval_target, ok, output):
        uncertain = output.uncertain
        receipt = {"receipt": output.receipt} if output.receipt is not None else {}
        if ok and call.name in {"search_game_wiki", "search_godot_wiki"} and output.receipt:
            # A speculative read may be discarded. Publish only searches whose calls committed.
            self.ctx.state.setdefault("game_wiki_searches", []).append(output.receipt["game_wiki_search"])
        if output.timed_out:
            self.diagnostics["tool_timeouts"] = self.diagnostics.get("tool_timeouts", 0) + 1
        if self.journal:
            self.journal.append("tool.completed", {"key": key, "call": asdict(call), "ok": ok, "text": output.text,
                                                   "artifacts": output.artifacts, "usage": output.usage,
                                                   "timed_out": output.timed_out, "error_code": output.error_code,
                                                   "error_category": output.error_category, "elapsed_ms": output.elapsed_ms,
                                                   "uncertain": uncertain, "approval_target": approval_target,
                                                   "state": saved_state(self.ctx), **receipt,
                                                   **({"observation_digest": output.observation_digest} if output.observation_digest else {}),
                                                   **({"images": output.images} if output.images else {}),
                                                   **({"model_output": output.model_text} if output.model_text is not None else {})})
        if ok and call.name == "update_execution_plan":
            publish_execution_plan(self.ctx)
        self.ctx.emit("tool.completed", {"call_id": call.id, "tool": call.name, "ok": ok, **_event_preview(output),
                                         **({"model_output_chars": len(output.model_text if output.model_text is not None else output.text)}
                                            if call.name == "mcp_list_tools" else {}),
                                         "artifacts": output.artifacts, "timed_out": output.timed_out,
                                         "uncertain": uncertain, "error_code": output.error_code,
                                         "error_category": output.error_category, "elapsed_ms": output.elapsed_ms,
                                         "usage": output.usage, **receipt})
