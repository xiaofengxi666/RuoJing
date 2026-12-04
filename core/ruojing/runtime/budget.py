"""Run-scoped admission and durable accounting for model requests.

Prompt tokens are estimates, not a provider billing guarantee. Unreported and
interrupted requests retain their reservation. Explicit rejections, including
HTTP 429 for exhausted account quota, release it. Completed responses
can be reused if a process dies before the agent advances its checkpoint.
"""
import asyncio
import hashlib
import json
import uuid
from copy import deepcopy
from dataclasses import asdict

from ..llm import ChatResult, LLMError, ToolCall, cached_tokens, tracked_chat
from ..storage import _atomic_write
from .context import estimate_tokens
from .rollout import JournalError, RecoveryRequired


class RunBudgetPause(RecoveryRequired):
    def __init__(self, budget):
        if budget.get("stages") and not budget.get("global_blocked"):
            budget = next((s for s in budget["stages"].values() if s["blocked"]), budget)
        self.budget = budget
        label = f"阶段 {budget['stage_id']}" if budget.get("stage_id") else "本次运行"
        super().__init__(f"{label} Token 预算不足（已用 {budget['used']} / 上限 {budget['limit']}），"
                         "已保留成果和检查点。请提高对应预算后继续，或结束本次运行。")


def cache_ratio(pricing):
    """Price of a cache-hit input token relative to a normal one; 1.0 when unknown."""
    try:
        normal, hit = float(pricing["input"]), float(pricing["cache_read"])
    except (TypeError, KeyError, ValueError):
        return 1.0
    return min(1.0, max(0.0, hit / normal)) if normal > 0 else 1.0


def charged(entry, weighted):
    """Tokens an entry counts against the limit. Weighted ledgers charge reported cache hits at their price ratio."""
    total = entry["prompt_tokens"] + entry["completion_tokens"]
    hit = entry.get("cached_tokens")
    if not weighted or type(hit) is not int or not 0 < hit <= entry["prompt_tokens"]:
        return total
    return total - hit + round(hit * entry.get("cache_ratio", 1.0))


class OptionalRequestSkipped(Exception):
    """A discretionary request could not reserve its allowance immediately."""


class RunTokenBudget:
    RESERVE_EXEMPT = frozenset({"producer", "qa", "playtester"})

    def __init__(self, root, limit, *, baseline=None, changed=lambda budget, usage: None,
                 cost_weighted=False, verification_reserve=0.0):
        """cost_weighted charges reported cache hits at their price ratio; raw tokens stay capped at 4× limit.
        verification_reserve holds that share of the limit for producer/QA/playtest requests only.
        Both are fixed when the ledger is created; a restored ledger keeps its original rules."""
        self.path = root / "budget.json"
        self.changed = changed
        self.condition = asyncio.Condition()
        if not 0 <= verification_reserve <= 0.5:
            raise ValueError("验证预留比例须在 0–0.5 之间")
        self.data = dict(version=1, limit=limit, baseline=dict(baseline or {}), entries=[], blocked=False, required=0,
                         cost_weighted=bool(cost_weighted), verification_reserve=verification_reserve)
        if self.path.exists():
            try:
                envelope = json.loads(self.path.read_text("utf-8"))
                data = envelope["data"]
                if envelope["checksum"] != self._digest(data) or data["version"] != 1:
                    raise ValueError("invalid budget ledger")
                if type(data["limit"]) is not int or not 0 <= data["limit"] <= 100_000_000:
                    raise ValueError("invalid limit")
                for stage in data.get("stages", {}).values():
                    if type(stage["limit"]) is not int or not 0 < stage["limit"] <= 100_000_000:
                        raise ValueError("invalid stage limit")
                for entry in data["entries"]:
                    if entry["status"] not in {"inflight", "completed", "unknown", "rejected"}:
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

    def raw_used(self):
        return sum(self.usage().values())

    def snapshot(self, stage_id=None):
        entries = [e for e in self.data["entries"] if stage_id is None or e.get("stage_id") == stage_id]
        scope = self.data if stage_id is None else self.data["stages"][stage_id]
        weighted = self.data.get("cost_weighted", False)
        used = sum(charged(e, weighted) for e in entries if e["status"] != "inflight")
        if stage_id is None:
            used += sum(int(self.data["baseline"].get(key, 0) or 0) for key in ("prompt_tokens", "completion_tokens"))
        reserved = sum(e["prompt_tokens"] + e["completion_tokens"] for e in entries
                       if e["status"] == "inflight")
        limit = scope["limit"]
        result = dict(limit=limit, used=used, reserved=reserved, remaining=max(0, limit - used - reserved),
                    exhausted=bool(limit and used >= limit), blocked=scope["blocked"], required=scope["required"],
                    estimated_tokens=sum(e["prompt_tokens"] + e["completion_tokens"] for e in entries
                                         if e.get("estimated") and e["status"] != "inflight"),
                    unknown_requests=sum(e["status"] == "unknown" for e in entries))
        if stage_id is not None:
            result["stage_id"] = stage_id
        if stage_id is None and weighted:
            result.update(cost_weighted=True, raw_used=self.raw_used(), raw_limit=4 * limit)
        if stage_id is None and self.data.get("verification_reserve"):
            result["verification_reserve"] = int(limit * self.data["verification_reserve"])
        if stage_id is None and self.data.get("stages"):
            result["stages"] = {key: self.snapshot(key) for key in self.data["stages"]}
            result["global_blocked"] = result["blocked"]
            result["blocked"] = result["blocked"] or any(s["blocked"] for s in result["stages"].values())
        return result

    def add_stage(self, stage_id, limit):
        """Declare once; recovery and task retries cannot reset a consumed allowance."""
        if type(limit) is not int or not 0 < limit <= 100_000_000:
            raise ValueError("阶段预算须为 1–100000000 之间的整数")
        stages = self.data.setdefault("stages", {})
        if stage_id not in stages:
            stages[stage_id] = dict(limit=limit, blocked=False, required=0)
            self._persist()

    def _persist(self):
        try:
            _atomic_write(self.path, json.dumps({"data": self.data, "checksum": self._digest(self.data)},
                                              ensure_ascii=False).encode())
            self.changed(self.snapshot(), self.usage())
        except (OSError, ValueError) as error:
            raise JournalError("无法持久保存运行预算，已停止模型请求。") from error

    def validate_increase(self, limit, stage_id=None):
        if stage_id is not None and stage_id not in self.data.get("stages", {}):
            raise RecoveryRequired("阶段预算不存在，请刷新后重试。")
        snapshot = self.snapshot(stage_id)
        if type(limit) is not int or not 0 < limit <= 100_000_000:
            raise RecoveryRequired("新的总预算须为 1–100000000 之间的整数。")
        if limit <= snapshot["limit"]:
            raise RecoveryRequired("新的总预算必须高于当前上限，请刷新后重试。")
        if limit < snapshot["used"] + max(1, snapshot["required"]):
            raise RecoveryRequired(f"新的总预算至少需要 {snapshot['used'] + max(1, snapshot['required'])} Tokens。")

    def increase(self, limit, stage_id=None):
        self.validate_increase(limit, stage_id)
        scope = self.data if stage_id is None else self.data["stages"][stage_id]
        scope.update(limit=limit, blocked=False, required=0)
        self._persist()

    async def chat(self, provider, messages, tools=None, *, identity, factor=1.0, stage_id=None,
                   on_admitted=lambda output: None, accounting=None, on_accounting=lambda data: None,
                   check_pause=lambda: None, connection=None, optional=False, role=None, **kwargs):
        # Store only a request hash and the response. Credentials/callbacks are never part of the ledger.
        request = {key: value for key, value in kwargs.items() if not key.startswith("on_")}
        if connection:
            request["connection"] = connection
        key = self._digest(dict(identity=identity, messages=messages, tools=tools, options=request))
        if stage_id is not None:
            if stage_id not in self.data.get("stages", {}):
                raise JournalError("阶段预算记录缺失，已停止请求。")
            key = self._digest(dict(request=key, stage_id=stage_id))
        prompt = estimate_tokens(messages, tools, factor=factor)
        output = max(1, int(kwargs["max_tokens"]))
        required = prompt + min(256, output)
        async with self.condition:
            while True:
                check_pause()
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
                scopes = [(None, self.data)]
                if stage_id is not None:
                    scopes.append((stage_id, self.data["stages"][stage_id]))
                available = []
                for name, scope in scopes:
                    if not scope["limit"]:
                        continue  # A phase-only ledger has no aggregate run cap.
                    snapshot = self.snapshot(name)
                    remaining_here = snapshot["remaining"]
                    if name is None and self.data.get("cost_weighted"):
                        reserved_raw = sum(e["prompt_tokens"] + e["completion_tokens"]
                                           for e in self.data["entries"] if e["status"] == "inflight")
                        remaining_here = min(remaining_here, max(0, 4 * scope["limit"] - self.raw_used() - reserved_raw))
                    if optional and (scope["blocked"] or remaining_here < prompt + output):
                        raise OptionalRequestSkipped
                    if scope["blocked"] or (remaining_here < required and not snapshot["reserved"]):
                        scope.update(blocked=True, required=max(required, scope["required"]))
                        self._persist()
                        raise RunBudgetPause(self.snapshot(name))
                    if (name is None and role not in self.RESERVE_EXEMPT and self.data.get("verification_reserve")
                            and remaining_here - int(scope["limit"] * self.data["verification_reserve"]) < required):
                        # Build work ends this task instead of pausing the run, so QA and playtests still execute.
                        raise LLMError("制作阶段额度已用完，剩余额度留给验收；已保留成果，任务未完成。",
                                       code="build_budget")
                    available.append(remaining_here)
                remaining = min(available) if available else prompt + output
                if remaining >= required:
                    output = min(output, remaining - prompt)
                    break
                await self.condition.wait()
            entry = dict(key=key, status="inflight", prompt_tokens=prompt, completion_tokens=output, output_limit=output)
            if stage_id is not None:
                entry["stage_id"] = stage_id
            entry["accounting"] = {"request_id": uuid.uuid4().hex,
                                   "pricing": deepcopy(accounting() if callable(accounting) else accounting)}
            if self.data.get("cost_weighted"):
                entry["cache_ratio"] = cache_ratio(entry["accounting"]["pricing"])
            self.data["entries"].append(entry)
            self._persist()  # Reservation is durable before the first network byte.
        on_admitted(output)
        on_accounting(deepcopy(entry["accounting"]))
        try:
            reply = await tracked_chat(entry["accounting"], provider, messages, tools, **{**kwargs, "max_tokens": output})
        except LLMError as error:
            # 明确拒绝的请求没有被处理，释放预留；其余异常无法确认服务商是否计费，仍按预留保守计入。
            async with self.condition:
                if error.rejected:
                    entry.update(status="rejected", prompt_tokens=0, completion_tokens=0, estimated=False,
                                 http_status=error.status)
                else:
                    entry.update(status="unknown", estimated=True)
                try:
                    self._persist()
                finally:
                    self.condition.notify_all()
            raise
        except BaseException:
            # Cancellation/timeouts cannot establish whether the provider billed this request.
            async with self.condition:
                entry.update(status="unknown", estimated=True)
                try:
                    self._persist()
                finally:
                    self.condition.notify_all()
            raise
        finally:
            on_accounting(deepcopy(entry["accounting"]))
        async with self.condition:
            estimated = False
            for name in ("prompt_tokens", "completion_tokens"):
                value = reply.usage.get(name)
                if type(value) is int and value >= 0:
                    entry[name] = value
                else:
                    estimated = True
            if (hit := cached_tokens(reply.usage)) is not None:
                entry["cached_tokens"] = hit
            entry.update(status="completed", estimated=estimated, reply=asdict(reply))
            try:
                self._persist()  # A recovered agent reuses this response without another provider request.
            finally:
                self.condition.notify_all()
        return reply
