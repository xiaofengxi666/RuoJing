"""Run-scoped admission and durable accounting for model requests.

Prompt tokens are estimates, not a provider billing guarantee. Unreported and
interrupted requests retain their reservation; completed responses can be reused
if a process dies before the agent advances its checkpoint.
"""
import asyncio
import hashlib
import json
import uuid
from copy import deepcopy
from dataclasses import asdict

from ..llm import ChatResult, ToolCall
from ..storage import _atomic_write
from .context import estimate_tokens
from .rollout import JournalError, RecoveryRequired


class RunBudgetPause(RecoveryRequired):
    def __init__(self, budget):
        self.budget = budget
        super().__init__(f"本次运行 Token 预算不足（已用 {budget['used']} / 上限 {budget['limit']}），"
                         "已保留成果和检查点。请提高总预算后继续，或结束本次运行。")


class RunTokenBudget:
    def __init__(self, root, limit, *, baseline=None, changed=lambda budget, usage: None):
        self.path = root / "budget.json"
        self.changed = changed
        self.condition = asyncio.Condition()
        self.data = dict(version=1, limit=limit, baseline=dict(baseline or {}), entries=[], blocked=False, required=0)
        if self.path.exists():
            try:
                envelope = json.loads(self.path.read_text("utf-8"))
                data = envelope["data"]
                if envelope["checksum"] != self._digest(data) or data["version"] != 1:
                    raise ValueError("invalid budget ledger")
                if type(data["limit"]) is not int or not 0 < data["limit"] <= 100_000_000:
                    raise ValueError("invalid limit")
                for entry in data["entries"]:
                    if entry["status"] not in {"inflight", "completed", "unknown"}:
                        raise ValueError("invalid request state")
                    for key in ("prompt_tokens", "completion_tokens"):
                        if type(entry[key]) is not int or entry[key] < 0:
                            raise ValueError("invalid usage")
                    if entry["status"] == "inflight":
                        # The process may have sent it. Never release this allowance on restart.
                        entry.update(status="unknown", estimated=True)
                self.data = data
            except (OSError, ValueError, KeyError, TypeError) as error:
                raise JournalError("运行预算记录损坏，已停止恢复以避免重复消耗额度。") from error
        self._persist()

    @staticmethod
    def _digest(value):
        return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    def usage(self):
        return {key: int(self.data["baseline"].get(key, 0) or 0) + sum(
            entry[key] for entry in self.data["entries"] if entry["status"] != "inflight"
        ) for key in ("prompt_tokens", "completion_tokens")}

    def snapshot(self):
        used = sum(self.usage().values())
        reserved = sum(e["prompt_tokens"] + e["completion_tokens"] for e in self.data["entries"]
                       if e["status"] == "inflight")
        limit = self.data["limit"]
        return dict(limit=limit, used=used, reserved=reserved, remaining=max(0, limit - used - reserved),
                    exhausted=used >= limit, blocked=self.data["blocked"], required=self.data["required"],
                    estimated_tokens=sum(e["prompt_tokens"] + e["completion_tokens"] for e in self.data["entries"]
                                         if e.get("estimated") and e["status"] != "inflight"),
                    unknown_requests=sum(e["status"] == "unknown" for e in self.data["entries"]))

    def _persist(self):
        try:
            _atomic_write(self.path, json.dumps({"data": self.data, "checksum": self._digest(self.data)},
                                              ensure_ascii=False).encode())
            self.changed(self.snapshot(), self.usage())
        except (OSError, ValueError) as error:
            raise JournalError("无法持久保存运行预算，已停止模型请求。") from error

    def validate_increase(self, limit):
        snapshot = self.snapshot()
        if type(limit) is not int or not 0 < limit <= 100_000_000:
            raise RecoveryRequired("新的总预算须为 1–100000000 之间的整数。")
        if limit <= snapshot["limit"]:
            raise RecoveryRequired("新的总预算必须高于当前上限，请刷新后重试。")
        if limit < snapshot["used"] + max(1, snapshot["required"]):
            raise RecoveryRequired(f"新的总预算至少需要 {snapshot['used'] + max(1, snapshot['required'])} Tokens。")

    def increase(self, limit):
        self.validate_increase(limit)
        self.data.update(limit=limit, blocked=False, required=0)
        self._persist()

    async def chat(self, provider, messages, tools=None, *, identity, factor=1.0,
                   on_admitted=lambda output: None, accounting=None, on_accounting=lambda data: None, **kwargs):
        # Store only a request hash and the response. Credentials/callbacks are never part of the ledger.
        request = {key: value for key, value in kwargs.items() if not key.startswith("on_")}
        key = self._digest(dict(identity=identity, messages=messages, tools=tools, options=request))
        prompt = estimate_tokens(messages, tools, factor=factor)
        output = max(1, int(kwargs["max_tokens"]))
        required = prompt + min(256, output)
        async with self.condition:
            while True:
                cached = next((e for e in reversed(self.data["entries"])
                               if e["key"] == key and e["status"] == "completed"), None)
                if cached:
                    on_admitted(cached.get("output_limit", cached["completion_tokens"]))
                    # A replay is the original request, including its historical
                    # price (legacy entries have no known price).
                    on_accounting(deepcopy(cached.get("accounting", {
                        "request_id": "legacy:" + key, "pricing": None})))
                    value = json.loads(json.dumps(cached["reply"]))
                    value["tool_calls"] = [ToolCall(**call) for call in value["tool_calls"]]
                    return ChatResult(**value)
                snapshot = self.snapshot()
                if self.data["blocked"] or (snapshot["remaining"] < required and not snapshot["reserved"]):
                    self.data.update(blocked=True, required=max(required, self.data["required"]))
                    self._persist()
                    raise RunBudgetPause(self.snapshot())
                if snapshot["remaining"] >= required:
                    output = min(output, snapshot["remaining"] - prompt)
                    break
                await self.condition.wait()
            entry = dict(key=key, status="inflight", prompt_tokens=prompt, completion_tokens=output, output_limit=output)
            entry["accounting"] = {"request_id": uuid.uuid4().hex,
                                   "pricing": deepcopy(accounting() if callable(accounting) else accounting)}
            self.data["entries"].append(entry)
            self._persist()  # Reservation is durable before the first network byte.
        on_admitted(output)
        on_accounting(deepcopy(entry["accounting"]))
        try:
            reply = await provider.chat(messages, tools, **{**kwargs, "max_tokens": output})
        except BaseException:
            # Cancellation/timeouts cannot establish whether the provider billed this request.
            async with self.condition:
                entry.update(status="unknown", estimated=True)
                try:
                    self._persist()
                finally:
                    self.condition.notify_all()
            raise
        async with self.condition:
            estimated = False
            for name in ("prompt_tokens", "completion_tokens"):
                value = reply.usage.get(name)
                if type(value) is int and value >= 0:
                    entry[name] = value
                else:
                    estimated = True
            entry.update(status="completed", estimated=estimated, reply=asdict(reply))
            try:
                self._persist()  # A recovered agent reuses this response without another provider request.
            finally:
                self.condition.notify_all()
        return reply
