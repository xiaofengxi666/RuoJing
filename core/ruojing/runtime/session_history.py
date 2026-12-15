"""Session transcript, including local annotations that never reach the model."""
import json

from .context import ContextWindow, extract_pre_compaction_memories
from .native_images import REFS_KEY as NATIVE_IMAGES_KEY, retire_native_images
from .request_guards import BLOCKED_WRITE_TOOLS, WRITE_BLOCK_KEY, DurableContextChannel
from .rollout import SessionJournal
from .tool_receipts import TOOL_RECEIPT_KEY, make_tool_receipt
from .tools import ToolContext


class SessionHistory:
    def __init__(self, window: ContextWindow, ctx: ToolContext, *, system: str, task: str, tag_user_turns: bool):
        self.window = window
        self._tag_user_turns = tag_user_turns
        self._durable_context = DurableContextChannel()
        self._journaled: list[str] = []
        self.messages = [{"role": "system", "content": system}, {"role": "user", "content": task}]
        if self._tag_user_turns and ctx.review_user_turns:
            self.messages[1]["_history_user"] = [turn for turn in ctx.review_user_turns()[:1] if turn and turn in task]
        if ctx.subagent_id and (background := ctx.delegation_snapshot):
            self.messages.append({"role": "user", "content": (
                "父会话只读快照（历史数据，可能已过时或截短；仅按上一条委派说明执行）：\n" + background["content"])})

    def _encoded(self) -> list[str]:
        return [json.dumps(message, ensure_ascii=False, sort_keys=True) for message in self.messages]

    def restore(self, journal: SessionJournal, snapshot: dict) -> None:
        self.messages[:] = snapshot["messages"]
        for source, field in (("tool_outcomes", "_tool_outcome"), ("tool_receipts", TOOL_RECEIPT_KEY)):
            for index, value in snapshot.get(source, {}).items():
                idx = int(index)
                if 0 <= idx < len(self.messages):
                    self.messages[idx][field] = value
        # Legacy outcomes inferred from receipts must be included in the next delta.
        self._journaled = self._encoded()
        journal.restore_tool_outcomes(self.messages)
        self._durable_context = DurableContextChannel.from_state(snapshot["execution"].get("durable_context"))
        self.window.summary = snapshot["summary"]
        index = snapshot["checkpoint_index"]
        self.window.checkpoint = self.messages[index] if index is not None else None

    def checkpoint(self, journal: SessionJournal, data: dict) -> None:
        """Replace the suffix from the first change, including in-place edits by compaction."""
        encoded = self._encoded()
        base, shared = 0, min(len(encoded), len(self._journaled))
        while base < shared and encoded[base] == self._journaled[base]:
            base += 1
        index = next((i for i, message in enumerate(self.messages) if message is self.window.checkpoint), None)
        journal.append("checkpoint", {
            **data, "base": base, "tail": self.messages[base:],
            "summary": self.window.summary, "checkpoint_index": index,
        })
        self._journaled = encoded

    def append_tool_result(self, message, call, ok, output, *, mind_drafting: bool) -> None:
        if message.get("role") == "tool" and output.model_text is not None:
            message = {**message, "content": output.model_text}
        if call.name == "ask_user" and output.user_answer and self._tag_user_turns:
            message = {**message, "_history_user": [output.text]}
        images = {NATIVE_IMAGES_KEY: output.images} if ok and output.images else {}
        receipt_status = "background_pending" if output.background_pending else ("skipped" if output.error_code == "BACKGROUND_PENDING" else None)
        receipt = {TOOL_RECEIPT_KEY: make_tool_receipt(
            call_id=call.id,
            tool_name=call.name,
            arguments=call.arguments,
            ok=ok,
            output_text=output.text,
            error_code=output.error_code,
            status=receipt_status,
        )} if message.get("role") == "tool" else {}
        write_block = (
            {WRITE_BLOCK_KEY: {"tool": call.name, "error_code": output.error_code}}
            if message.get("role") == "tool" and not ok and call.name in BLOCKED_WRITE_TOOLS
            else {}
        )
        self.messages.append({**message, **images, **receipt, **write_block, "_tool_outcome": output.summary_outcome(call, ok)})
        if images:
            if call.name == "play_game" and mind_drafting:
                from .mind_draft import share_preview_slots
                share_preview_slots(self.messages)
            retire_native_images(self.messages)

    def append_skipped_call(self, call) -> None:
        """Close a superseded tool exchange without claiming the tool ran."""
        text = "未执行：用户已追加要求，请先处理新要求后重新决定是否调用此工具。"
        self.messages.append({
            "role": "tool", "tool_call_id": call.id, "content": text,
            "_tool_outcome": {"call_id": call.id, "tool": call.name, "status": "未执行"},
            TOOL_RECEIPT_KEY: make_tool_receipt(call_id=call.id, tool_name=call.name, arguments=call.arguments,
                                                ok=False, output_text=text, status="skipped"),
        })

    def sync_durable_context(self, ctx: ToolContext, execution: dict) -> bool:
        fields = _durable_fields(ctx, execution)
        if not fields or (msg := self._durable_context.update(**fields)) is None:
            return False
        self.messages.append(msg)
        execution["durable_context"] = self._durable_context.to_state()
        return True


def _durable_fields(ctx: ToolContext, execution: dict) -> dict:
    fields: dict = {}
    if goal := ctx.state.get("durable_goal"):
        fields["goal"] = str(goal)
    if phase := ctx.budget_phase:
        fields["budget_phase"] = str(phase)
    skills = sorted({
        str(item.get("skill_id")) for item in (ctx.state.get("skill_loads") or ())
        if isinstance(item, dict) and item.get("skill_id")
    })
    if skills:
        fields["loaded_skills"] = skills
    loaded_tools = sorted({
        str(name) for name in (ctx.state.get("loaded_tools") or ())
        if isinstance(name, str) and name
    })
    if loaded_tools or (execution.get("durable_context") or {}).get("current", {}).get("loaded_tools"):
        fields["loaded_tools"] = loaded_tools
    return fields


def drop_stale_reasoning(messages: list[dict]):
    """推理内容只需在当前工具调用链内回传；其后出现用户消息即进入新一轮，旧推理不再发送。"""
    last_user = next(i for i in range(len(messages) - 1, -1, -1) if messages[i]["role"] == "user")
    for message in messages[:last_user]:
        message.pop("reasoning_content", None)


def flush_compaction_memories(ctx: ToolContext, messages: list[dict]) -> None:
    settings = ctx.state.get("runtime_settings") or {}
    if not settings.get("pre_compaction_memory_flush", True):
        return
    flushed = extract_pre_compaction_memories(messages)
    if not flushed:
        return
    buf = ctx.writable_state().setdefault("compaction_memory_buffer", [])
    existing = {(item.get("kind"), item.get("text")) for item in buf}
    added = [item for item in flushed if (item["kind"], item["text"]) not in existing]
    if added:
        buf.extend(added)
        del buf[:-32]
        ctx.emit("context.memory_flushed", {"count": len(added), "items": added})
