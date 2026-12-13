"""Session-owned background tools, backed by the existing execution journal.

The checkpoint stores launch intent and delivery cursors. Actual tool results
are committed by Agent._call before a wakeup. Reopening a session replays those
results; interrupted mutations still require the existing recovery decision.
"""
import asyncio
import hashlib
import json

from ..llm import ToolCall
from ..providers.task_receipts import observe
from .rollout import RunPaused
from .subagent_snapshot import capture_snapshot
from .tools import ToolOutput

FOREGROUND_SECONDS = 5.0
BACKGROUND_GUIDANCE = """
资产生成或子代理工具执行较久时会返回 background_job，表示已提交而非完成。
收到任务编号后不要重复提交同一请求，不要猜测结果或宣称已完成。
可以继续不依赖该结果的工作。没有独立工作时用文字说明等待，运行时会等待
后台结果或用户新要求再继续，不需要反复调用工具查询。后台结果会作为运行时
消息送达；全部后台任务结束后才能提交最终结果或进行工程验收。
"""


class SessionJobs:
    def __init__(self, agent):
        self.agent = agent
        self.entries = agent.execution.setdefault("background_jobs", {})
        self.running = {}

    def __bool__(self):
        return bool(self.entries)

    def _task(self, key):
        if key not in self.running:
            call = ToolCall(**self.entries[key]["call"])
            async def execute():
                def receipt(record):
                    record = dict(record)
                    kind = record.pop("event", "provider.task")
                    if self.agent.journal:
                        self.agent.journal.append(kind, {"key": key, **record})
                    if kind == "provider.task":
                        self.agent.ctx.emit("job.submitted", {"job_id": self.entries[key]["id"], **record})
                journal = self.agent.journal
                reconnect = bool(journal and journal.reconnecting(key))
                def user_pause():
                    pending = self.agent.ctx.should_pause
                    reason = pending() if pending else None
                    return reason if isinstance(reason, RunPaused) and reason.reason == "user_pause" else None

                with observe(receipt, history=journal.provider_records(key) if reconnect else (), reconnect=reconnect,
                             pending_pause=user_pause if journal else None):
                    return await self.agent._call(call, key)
            self.running[key] = asyncio.create_task(execute(), name=self.entries[key]["id"])
        return self.running[key]

    async def launch(self, call, key):
        def signature(value):
            try:
                return json.dumps(json.loads(value), sort_keys=True)
            except (ValueError, TypeError):
                return value
        # Do not repeat a paid request while the original is still owned by this session.
        for previous, entry in self.entries.items():
            if previous != key and entry["call"]["name"] == call.name and signature(entry["call"]["arguments"]) == signature(call.arguments):
                return True, ToolOutput(json.dumps({"background_job": entry["id"], "status": "running",
                    "message": "相同请求已提交，复用已有任务；没有再次执行。"}, ensure_ascii=False), background_pending=True)
        if key not in self.entries:
            # Persist intent before scheduling even the first instruction of the handler.
            identity = f"{self.agent.ctx.run_id}:{self.agent.ctx.session_id or self.agent.ctx.task_id}:{key}"
            self.entries[key] = {"id": "job_" + hashlib.sha256(identity.encode()).hexdigest()[:20],
                                 "call": {"id": call.id, "name": call.name, "arguments": call.arguments}}
            if call.name == "delegate_task":
                try:
                    arguments = json.loads(call.arguments)
                except (TypeError, ValueError):
                    arguments = None
                if isinstance(arguments, dict) and arguments.get("context_mode") == "snapshot":
                    self.entries[key]["delegation_snapshot"] = capture_snapshot(
                        self.agent._history, self.agent.context.checkpoint,
                        self.agent.ctx.services.redact, self.agent.context.budget)
            self.agent._checkpoint()
        task = self._task(key)
        done, _ = await asyncio.wait([task], timeout=FOREGROUND_SECONDS)
        if done:
            result = task.result()
            self.running.pop(key)
            self.entries.pop(key)
            return result
        entry = self.entries[key]
        self.agent.ctx.emit("job.background", {"job_id": entry["id"], "call_id": call.id, "tool": call.name})
        return True, ToolOutput(json.dumps({"background_job": entry["id"], "status": "running",
            "message": "任务已在后台执行；这不是完成结果。可继续独立工作，无独立工作时说明等待，结果会自动送达。"}, ensure_ascii=False), background_pending=True)

    async def wait(self, *, allow_input=True):
        if not self.entries:
            return
        tasks = [self._task(key) for key in self.entries]
        inbox = None
        ctx = self.agent.ctx
        if allow_input and ctx.wait_for_steering:
            if ctx.directed_notes is not None:
                inbox = asyncio.create_task(ctx.wait_for_steering(
                    self.agent.execution.get("steering_seen", 0),
                    after_note=self.agent.execution.get("note_seen", 0),
                ))
            else:
                inbox = asyncio.create_task(ctx.wait_for_steering(self.agent.execution.get("steering_seen", 0)))
            tasks.append(inbox)
        self.agent.ctx.emit("agent.waiting", {"job_ids": [entry["id"] for entry in self.entries.values()]})
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            if inbox:
                inbox.cancel()
                await asyncio.gather(inbox, return_exceptions=True)

    async def collect(self):
        """Called only at a model boundary, never inside an unfinished tool exchange."""
        for key in self.entries:
            self._task(key)
        # Completed durable results replay without provider calls; let those
        # coroutines run before deciding whether another model request is needed.
        await asyncio.sleep(0)
        delivered = False
        notifications = []
        for key, entry in list(self.entries.items()):
            task = self._task(key)
            if not task.done():
                continue
            ok, output = task.result()  # Recovery, budget and journal errors propagate.
            call = ToolCall(**entry["call"])
            rendered = output.model_text if output.model_text is not None else output.text
            message = f"后台工具结果（{entry['id']}，{call.name}，{'成功' if ok else '失败'}）：\n{rendered}"
            self.agent.append_tool_result({"role": "user", "content": message}, call, ok, output)
            result = self.agent.result
            for name in ("prompt_tokens", "completion_tokens"):
                result.usage[name] += int(output.usage.get(name, 0) or 0)
            result.artifacts.extend(a for a in output.artifacts if a not in result.artifacts)
            if not ok:
                result.tool_errors.append({"call_id": entry["call"]["id"], "tool": entry["call"]["name"], "error": output.text})
            notifications.append({"job_id": entry["id"], "tool": entry["call"]["name"], "ok": ok})
            self.entries.pop(key)
            self.running.pop(key)
            delivered = True
        if delivered:
            # Result, usage and delivery cursor commit in one checkpoint. A lost
            # wakeup therefore replays the result, without rerunning the handler.
            self.agent._checkpoint()
            for notification in notifications:
                self.agent.ctx.emit("job.delivered", notification)
        return delivered

    async def close(self, *, cancel=True):
        if cancel:
            for task in self.running.values():
                task.cancel()
        outcomes = await asyncio.gather(*self.running.values(), return_exceptions=True)
        self.running.clear()
        return outcomes
