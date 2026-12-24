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
from fractions import Fraction
from math import ceil

from ..llm import ChatResult, LLMError, ToolCall, cache_creation_tokens, cached_tokens, tracked_chat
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
    """Read the settled charge, with the original cache-only accounting for v1 ledgers."""
    if "charged_tokens" in entry:
        return entry["charged_tokens"]
    total = entry["prompt_tokens"] + entry["completion_tokens"]
    hit = entry.get("cached_tokens")
    if not weighted or type(hit) is not int or not 0 < hit <= entry["prompt_tokens"]:
        return total
    return total - hit + round(hit * entry.get("cache_ratio", 1.0))


def price_weights(pricing, reference):
    """Convert prices to units of the configured default model's uncached input."""
    if pricing and reference and pricing.get("currency") == reference.get("currency"):
        base = Fraction(str(reference["input"]))
        if base > 0:
            normal = pricing["input"]
            rates = [normal, pricing.get("cache_read"), pricing.get("cache_write"), pricing["output"]]
            return tuple(Fraction(str(normal if rate is None else rate)) / base for rate in rates)
    return (1, 1, 1, 1)


def input_counts(entry):
    prompt = entry["prompt_tokens"]
    hit, written = entry.get("cached_tokens"), entry.get("cache_creation_tokens", 0)
    if hit is None and written:
        hit = 0
    return (hit, written) if type(hit) is int and hit + written <= prompt else (None, 0)


def price_charge(entry, reference):
    normal, read, write, output = price_weights(entry["accounting"]["pricing"], reference)
    hit, written = input_counts(entry)
    if hit is None:
        # Missing receipts cannot establish a cache discount.
        return ceil(entry["prompt_tokens"] * max(normal, read, write) + entry["completion_tokens"] * output)
    return ceil((entry["prompt_tokens"] - hit - written) * normal + hit * read + written * write
                + entry["completion_tokens"] * output)


class PhaseBudgetExceeded(LLMError):
    """A local phase refusal before any reservation or provider call."""

    def __init__(self, phase):
        self.phase = phase
        label = {"build": "制作", "verify": "验证", "repair": "修复"}[phase]
        super().__init__(f"{label}阶段额度不足，已保存当前成果，剩余额度留给后续阶段。", code="build_budget")


class OptionalRequestSkipped(Exception):
    """A discretionary request could not reserve its allowance immediately."""


PHASES = ("build", "verify", "repair")
MINIMUM_OUTPUT = 256


class RunTokenBudget:
    VERIFIERS = frozenset({"qa", "playtester"})

    def __init__(self, root, limit, *, baseline=None, changed=lambda budget, usage: None,
                 cost_weighted=False, reference_price=None, verification_reserve=0.0, repair_reserve=0.0):
        """Price-weighted admission uses a frozen reference input price and a separate raw ceiling."""
        self.path = root / "budget.json"
        self.changed = changed
        self.condition = asyncio.Condition()
        if not 0 <= verification_reserve <= 0.5 or not 0 <= repair_reserve <= 0.5:
            raise ValueError("验证与修复预留比例须各在 0–0.5 之间")
        self.data = dict(version=2, limit=limit, baseline=dict(baseline or {}), entries=[], blocked=False, required=0,
                         cost_weighted=bool(cost_weighted), verification_reserve=verification_reserve,
                         repair_reserve=repair_reserve, reference_price=reference_price)
        if self.path.exists():
            try:
                envelope = json.loads(self.path.read_text("utf-8"))
                data = envelope["data"]
                if envelope["checksum"] != self._digest(data) or data["version"] not in {1, 2}:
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
                        if "charged_tokens" in entry:
                            entry["charged_tokens"] = price_charge(entry, data.get("reference_price"))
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
        inflight = [e for e in entries if e["status"] == "inflight"]
        reserved = sum(e.get("charged_tokens", e.get("charge", e["prompt_tokens"]) + e["completion_tokens"])
                       for e in inflight)
        limit = scope["limit"]
        result = dict(limit=limit, used=used, reserved=reserved, remaining=max(0, limit - used - reserved),
                    exhausted=bool(limit and used >= limit), blocked=scope["blocked"], required=scope["required"],
                    estimated_tokens=sum(e["prompt_tokens"] + e["completion_tokens"] for e in entries
                                         if e.get("estimated") and e["status"] != "inflight"),
                    unknown_requests=sum(e["status"] == "unknown" for e in entries))
        if stage_id is not None:
            result["stage_id"] = stage_id
        if stage_id is None and weighted:
            usage = self.usage()
            classified = [(e["prompt_tokens"], *counts) for e in entries if e["status"] != "inflight"
                          and (counts := input_counts(e))[0] is not None]
            result.update(cost_weighted=True, raw_used=sum(usage.values()), raw_limit=4 * limit,
                          raw_reserved=sum(e["prompt_tokens"] + e["completion_tokens"] for e in inflight),
                          cached_input_tokens=sum(hit for _, hit, _ in classified),
                          cache_creation_tokens=sum(written for _, _, written in classified),
                          uncached_input_tokens=sum(prompt - hit - written for prompt, hit, written in classified),
                          unclassified_input_tokens=usage["prompt_tokens"] - sum(prompt for prompt, _, _ in classified),
                          output_tokens=usage["completion_tokens"])
            if reference := self.data.get("reference_price"):
                result["reference_price"] = reference
        if stage_id is None and self.data.get("verification_reserve"):
            result["verification_reserve"] = int(limit * self.data["verification_reserve"])
        if stage_id is None and self.data.get("repair_reserve"):
            result["repair_reserve"] = int(limit * self.data["repair_reserve"])
        if stage_id is None and any(e.get("phase") for e in entries):
            result["phase_used"] = {phase: sum(charged(e, weighted) for e in entries
                                               if e["status"] != "inflight" and e.get("phase") == phase)
                                    for phase in PHASES}
        if stage_id is None and self.data.get("stages"):
            result["stages"] = {key: self.snapshot(key) for key in self.data["stages"]}
            result["global_blocked"] = result["blocked"]
            result["blocked"] = result["blocked"] or any(s["blocked"] for s in result["stages"].values())
        return result

    def verification_balance(self):
        """Ordinary headroom before a new request, excluding in-flight and reserved repair work."""
        return self.phase_balance("verify")

    def phase_balance(self, phase):
        """Read-only estimate. Admission still happens under the ledger lock in chat()."""
        if phase not in PHASES:
            raise ValueError("预算阶段须为 build、repair 或 verify")
        snapshot = self.snapshot()
        held = self._phase_hold(phase, snapshot["limit"])
        available = max(0, snapshot["remaining"] - held)
        balance = dict(available=available, weighted=bool(snapshot.get("cost_weighted")))
        if raw := snapshot.get("raw_limit"):
            balance["raw_available"] = max(0, raw - snapshot["raw_used"] - snapshot["raw_reserved"]
                                            - self._phase_hold(phase, raw, raw=True))
        return balance

    def request_estimate(self, phase, prompt, pricing, *, max_tokens=MINIMUM_OUTPUT):
        """Plan for one ordinary response without assuming future cache hits."""
        balance = self.phase_balance(phase)
        minimum = min(MINIMUM_OUTPUT, max(1, max_tokens))
        normal, read, write, output = (price_weights(pricing, self.data.get("reference_price"))
                                       if balance["weighted"] else (1, 1, 1, 1))
        charge = ceil(prompt * max(normal, read, write)) + ceil(minimum * output)
        raw = prompt + minimum
        return dict(balance, estimated=charge, raw_estimated=raw,
                    fits=max_tokens > 0 and charge <= balance["available"] and raw <= balance.get("raw_available", raw))

    def _expected_hit(self, session, prompt, messages):
        """Estimate a discount only from a matching request prefix with observed cache hits."""
        if session is None:
            return 0
        last = next((e for e in reversed(self.data["entries"]) if e.get("session") == session
                     and e["status"] == "completed" and type(e.get("cached_tokens")) is int), None)
        if not last or last["cached_tokens"] <= 0:
            return 0
        if self.data["version"] == 1:
            return int(min(prompt, last["prompt_tokens"]) * 0.9)
        length, checksum = last["prefix"]
        if length <= len(messages) and checksum == self._digest(messages[:length]):
            return min(prompt, last["prompt_tokens"], last["cached_tokens"])
        return 0

    def _phase_hold(self, phase, limit, *, raw=False, verified_repair=False, verified_review=False):
        """Preserve the unspent verification and repair allocations in the shared ledger."""
        verification = int(limit * self.data.get("verification_reserve", 0))
        repair = int(limit * self.data.get("repair_reserve", 0))
        if self.data["version"] == 1:
            if phase == "build":
                return verification + repair
            return verification if phase == "repair" else 0
        if phase == "build":
            return self._phase_hold("verify", limit, raw=raw) + self._phase_hold("repair", limit, raw=raw)
        other, share = ("verify", verification) if phase == "repair" else ("repair", repair)
        if not share:
            return 0
        spent = sum(e["prompt_tokens"] + e["completion_tokens"] if raw else charged(e, self.data["cost_weighted"])
                    for e in self.data["entries"] if e.get("phase") == other)
        unspent = max(0, share - spent)
        if (verified_repair and phase == "repair") or (verified_review and phase == "verify"):
            return min(unspent, (share + 1) // 2)
        return unspent

    def _output_allowance(self, stage_id, phase, prompt, input_charge, rate, minimum, output, *,
                          optional, verified_repair=False, verified_review=False):
        scope = self.data if stage_id is None else self.data["stages"][stage_id]
        if not scope["limit"]:
            return output
        snapshot = self.snapshot(stage_id)
        minimum_charge = ceil(minimum * rate)
        headroom = snapshot["limit"] - snapshot["used"] - snapshot["reserved"] - input_charge
        held = self._phase_hold(phase, scope["limit"], verified_repair=verified_repair,
                                verified_review=verified_review) if stage_id is None else 0
        raw_headroom, raw_held, raw_increase = output, 0, 0
        reserved = snapshot["reserved"]
        if raw_limit := snapshot.get("raw_limit"):
            raw_headroom = raw_limit - snapshot["raw_used"] - snapshot["raw_reserved"] - prompt
            if self.data["version"] == 2:
                raw_held = self._phase_hold(phase, raw_limit, raw=True, verified_repair=verified_repair,
                                            verified_review=verified_review)
            reserved = max(reserved, snapshot["raw_reserved"])
            raw_increase = (snapshot["raw_used"] + prompt + minimum + 3) // 4 - snapshot["used"]

        phased = headroom - held
        available = min(raw_headroom - raw_held, phased // rate if rate else output) if phased >= 0 else 0
        if optional and (scope["blocked"] or available < output):
            raise OptionalRequestSkipped
        if available < minimum and reserved and not scope["blocked"]:
            return 0  # Settlement may free space or resolve an uncertain cache discount.
        if not scope["blocked"] and available < minimum and (held or raw_held):
            within_run = headroom >= minimum_charge and raw_headroom >= minimum
            # A large production prompt may not fit the remaining balance. A new
            # verification session can still use it when this task stops.
            may_verify = self.data["version"] == 2 and phase == "build" and snapshot["remaining"] > 0
            if within_run or may_verify:
                raise PhaseBudgetExceeded(phase)
        if scope["blocked"] or available < minimum:
            required = max(input_charge + minimum_charge, raw_increase, scope["required"])
            scope.update(blocked=True, required=required)
            self._persist()
            raise RunBudgetPause(self.snapshot(stage_id))
        return min(available, output)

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
                   check_pause=lambda: None, connection=None, optional=False, role=None, phase=None,
                   verified_repair=False, review_eligible=None, verification_finish=False, on_replay=None, **kwargs):
        # Store only a request hash and the response. Credentials/callbacks are never part of the ledger.
        request = {key: value for key, value in kwargs.items() if not key.startswith("on_")}
        if connection:
            request["connection"] = connection
        key = self._digest(dict(identity=identity, messages=messages, tools=tools, options=request))
        if stage_id is not None:
            if stage_id not in self.data.get("stages", {}):
                raise JournalError("阶段预算记录缺失，已停止请求。")
            key = self._digest(dict(request=key, stage_id=stage_id))
        if phase is None:
            legacy_planner = self.data["version"] == 1 and role == "producer"
            phase = "verify" if role in self.VERIFIERS or legacy_planner else "build"
        if phase not in PHASES:
            raise ValueError("预算阶段须为 build、repair 或 verify")
        verified_repair = (verified_repair and phase == "repair" and role == "agent" and self.data["version"] == 2
                           and stage_id is None and not optional)
        may_review = (review_eligible is not None and phase == "verify" and role == "agent"
                      and self.data["version"] == 2 and stage_id is None and not optional and not tools
                      and self.data.get("verification_reserve") and self.data.get("repair_reserve")
                      and isinstance(identity, (list, tuple)) and len(identity) >= 5
                      and identity[1] == "tool" and identity[4] == "review_playtest")
        prompt = estimate_tokens(messages, tools, factor=factor)
        output = max(1, int(kwargs["max_tokens"]))
        minimal = min(MINIMUM_OUTPUT, output)
        pricing = deepcopy(accounting() if callable(accounting) else accounting)
        weighted = bool(self.data.get("cost_weighted"))
        priced_ledger = weighted and self.data["version"] == 2
        reference = self.data.get("reference_price")
        normal_rate, cache_rate, write_rate, output_rate = price_weights(pricing, reference)
        if not priced_ledger:
            normal_rate, cache_rate, write_rate, output_rate = 1, cache_ratio(pricing) if weighted else 1, 1, 1
        session = json.dumps(identity[:2]) if isinstance(identity, (list, tuple)) and len(identity) >= 2 else None
        if session and priced_ledger:
            session = self._digest(dict(session=session, options=request, tools=tools))
        async with self.condition:
            while True:
                check_pause()
                cached = next((e for e in reversed(self.data["entries"])
                               if e["key"] == key and e["status"] == "completed"), None)
                if cached:
                    if on_replay:
                        on_replay()
                    on_admitted(cached.get("output_limit", cached["completion_tokens"]))
                    # A replay is the original request, including its historical
                    # price (legacy entries have no known price).
                    on_accounting(deepcopy(cached.get("accounting", {
                        "request_id": "legacy:" + key, "pricing": None})))
                    value = json.loads(json.dumps(cached["reply"]))
                    value["tool_calls"] = [ToolCall(**call) for call in value["tool_calls"]]
                    return ChatResult(**value)
                # After a restart only an identical settled handoff can be replayed.
                # An interrupted request or changed options must not buy another turn.
                if verification_finish and any(e.get("verification_finish") or e["status"] in {"unknown", "inflight"}
                                               for e in self.data["entries"]):
                    raise LLMError("简短交稿已尝试或有未结算的请求，已停止重复发送。", code="build_budget")
                hit = self._expected_hit(session, prompt, messages) if cache_rate < normal_rate else 0
                input_charge = ceil((prompt - hit) * max(normal_rate, cache_rate, write_rate) + hit * cache_rate)
                scopes = (None,) if stage_id is None else (None, stage_id)
                borrowed = False
                try:
                    available = min(self._output_allowance(
                        name, phase, prompt, input_charge, output_rate, minimal, output, optional=optional,
                        verified_repair=verified_repair) for name in scopes)
                except LLMError as error:
                    # Only a local phase refusal may use this one-time allowance. Check under
                    # the reservation lock, including after resume or concurrent settlement.
                    if (error.code != "build_budget" or not may_review
                            or any(e.get("verified_review") or e.get("phase") == "repair"
                                   or e["status"] in {"inflight", "unknown"} for e in self.data["entries"])
                            or not review_eligible()):
                        raise
                    available = self._output_allowance(None, phase, prompt, input_charge, output_rate,
                                                       minimal, output, optional=False, verified_review=True)
                    borrowed = True
                if available >= minimal:
                    output = available
                    break
                await self.condition.wait()
            entry = dict(key=key, status="inflight", prompt_tokens=prompt, completion_tokens=output, output_limit=output,
                         phase=phase)
            if verified_repair:
                entry["verified_repair"] = True
            if borrowed:
                entry["verified_review"] = True
            if verification_finish:
                entry["verification_finish"] = True
            if session is not None:
                entry["session"] = session
            if priced_ledger:
                if session:
                    entry["prefix"] = [len(messages), self._digest(messages)]
                entry["charged_tokens"] = input_charge + ceil(output * output_rate)
            elif input_charge != prompt:
                entry["charge"] = input_charge
            if stage_id is not None:
                entry["stage_id"] = stage_id
            entry["accounting"] = {"request_id": uuid.uuid4().hex, "pricing": pricing}
            if weighted and not priced_ledger:
                entry["cache_ratio"] = cache_rate
            self.data["entries"].append(entry)
            self._persist()  # Reservation is durable before the first network byte.
        on_admitted(output)
        on_accounting(deepcopy(entry["accounting"]))
        try:
            reply = await tracked_chat(entry["accounting"], provider, messages, tools, include_parent=True,
                                       **{**kwargs, "max_tokens": output})
        except LLMError as error:
            # 明确拒绝的请求没有被处理，释放预留；其余异常无法确认服务商是否计费，仍按预留保守计入。
            async with self.condition:
                if error.rejected:
                    entry.update(status="rejected", prompt_tokens=0, completion_tokens=0, estimated=False,
                                 http_status=error.status)
                else:
                    entry.update(status="unknown", estimated=True)
                self._settle_price(entry)
                try:
                    self._persist()
                finally:
                    self.condition.notify_all()
            raise
        except BaseException:
            # Cancellation/timeouts cannot establish whether the provider billed this request.
            async with self.condition:
                entry.update(status="unknown", estimated=True)
                self._settle_price(entry)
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
            if (written := cache_creation_tokens(reply.usage)) is not None:
                entry["cache_creation_tokens"] = written
            entry.update(status="completed", estimated=estimated, reply=asdict(reply))
            self._settle_price(entry)
            try:
                self._persist()  # A recovered agent reuses this response without another provider request.
            finally:
                self.condition.notify_all()
        return reply

    def _settle_price(self, entry):
        if "charged_tokens" in entry:
            entry["charged_tokens"] = price_charge(entry, self.data.get("reference_price"))
