import os

from openjiuwen.core.single_agent.rail.base import AgentRail

STATE = "ruojing_agent_budget_v1"
LAST = "ruojing_agent_budget_last_v1"
DEFAULTS = {"tokens": 32000, "models": 20, "tools": 50}


def limits():
    result = {}
    for field, default in DEFAULTS.items():
        value = os.environ.get("RUOJING_BUDGET_" + field.upper(), str(default))
        if not value.isascii() or not value.isdigit() or len(value) > 9 or int(value) <= 0:
            raise ValueError("无效的宿主预算配置 RUOJING_BUDGET_" + field.upper())
        result[field] = int(value)
    return result


def fresh(cap):
    return dict(limits=cap, tokens=0, models=0, tools=0, unknown=0, stopped=None)


def read(obj, key):
    return obj.get(key) if isinstance(obj, dict) else getattr(obj, key, None)


def usage(response):
    data = read(response, "usage_metadata") or read(response, "usage")
    total = read(data, "total_tokens")
    parts = [read(data, k) for k in ("input_tokens", "output_tokens")]
    if parts == [None, None]:
        parts = [read(data, k) for k in ("prompt_tokens", "completion_tokens")]
    if any(v is not None and (type(v) is not int or v < 0) for v in [total, *parts]):
        return None
    if None not in parts and sum(parts) > 0:
        if total and total != sum(parts):
            return None
        return sum(parts)
    return total if total and all(v is None or v <= total for v in parts) else None


def admit(state, kind):
    if state["stopped"]:
        return
    if state["tokens"] >= state["limits"]["tokens"]:
        state["stopped"] = "token_limit"
    elif state[kind] >= state["limits"][kind]:
        state["stopped"] = kind + "_limit"
    else:
        state[kind] += 1


def settle(state, tokens):
    if tokens is None:
        state["unknown"] += 1
        state["stopped"] = "unknown_usage"
    else:
        state["tokens"] += tokens
        if state["tokens"] > state["limits"]["tokens"]:
            state["stopped"] = "token_limit"


def publish(ctx, state):
    if state["stopped"] and not ctx.has_force_finish_request:
        ctx.request_force_finish({"reason": "AgentBudget " + state["stopped"],
                                  "result_type": "cancelled", "agent_budget": dict(state)})


class AgentBudgetRail(AgentRail):
    """Keep counters on this invocation. Never share mutable counters across sessions."""
    priority = 950

    async def before_invoke(self, ctx):
        try:
            state = fresh(limits())
        except ValueError:
            state = fresh(dict(DEFAULTS))
            state["stopped"] = "invalid_config"
        ctx.extra[STATE] = state
        publish(ctx, state)

    async def _admit(self, ctx, kind):
        if STATE not in ctx.extra:
            await self.before_invoke(ctx)
        state = ctx.extra[STATE]
        if ctx.has_force_finish_request:
            return
        admit(state, kind)
        publish(ctx, state)

    async def before_model_call(self, ctx):
        await self._admit(ctx, "models")

    async def before_tool_call(self, ctx):
        await self._admit(ctx, "tools")

    async def after_model_call(self, ctx):
        state = ctx.extra.get(STATE)
        if state and not state["stopped"]:
            settle(state, usage(ctx.inputs.response))
            publish(ctx, state)

    async def on_model_exception(self, ctx):
        state = ctx.extra.get(STATE)
        if state and not state["stopped"]:
            state["unknown"] += 1
            state["stopped"] = "model_exception"
            publish(ctx, state)

    async def on_tool_exception(self, ctx):
        state = ctx.extra.get(STATE)
        if state and not state["stopped"]:
            state["stopped"] = "tool_exception"
            publish(ctx, state)

    async def after_invoke(self, ctx):
        state = ctx.extra.get(STATE)
        if state:
            if ctx.session is not None:
                ctx.session.update_state({LAST: dict(state)})
            if isinstance(ctx.inputs.result, dict):
                ctx.inputs.result["agent_budget"] = dict(state)


class AgentBudgetTool(Tool):
    def __init__(self):
        super().__init__(ToolCard(
            id="ruojing_agent_budget", name="ruojing_agent_budget",
            description="读取宿主的本轮限额及上一轮用量，或按给定回执模拟预算停止位置。模拟不会改写运行限额。",
            input_params={"type": "object", "additionalProperties": False, "required": ["action"],
                          "properties": {
                              "action": {"type": "string", "enum": ["demo", "status", "simulate"]},
                              "limits": {"type": "object", "additionalProperties": False, "properties": {
                                  key: {"type": "integer", "minimum": 1, "maximum": 999999999}
                                  for key in DEFAULTS}},
                              "events": {"type": "array", "minItems": 1, "maxItems": 256, "items": {
                                  "type": "object", "required": ["kind"], "additionalProperties": False,
                                  "properties": {
                                      "kind": {"type": "string", "enum": ["model", "tool", "model_error", "tool_error"]},
                                      "tokens": {"type": "integer", "minimum": 1, "maximum": 999999999},
                                  }}},
                          }}))

    async def invoke(self, inputs, **kwargs):
        try:
            validate(self.card, inputs)
            action = inputs["action"]
            if action == "status":
                session = kwargs.get("session")
                return dict(ok=True, limits=limits(), previous=session.get_state(LAST) if session else None)
            if action == "demo":
                cap = dict(DEFAULTS, tokens=1000)
                events = [dict(kind="model", tokens=600), dict(kind="tool"),
                          dict(kind="model", tokens=400), dict(kind="model", tokens=1)]
            else:
                cap = {**limits(), **inputs.get("limits", {})}
                events = inputs.get("events")
                if not events:
                    return failure("请提供按时间排列的 events。")
            state = fresh(cap)
            for index, event in enumerate(events, 1):
                kind = event["kind"].split("_")[0]
                admit(state, kind + "s")
                if not state["stopped"]:
                    if event["kind"].endswith("_error"):
                        state["stopped"] = kind + "_exception"
                        state["unknown"] += int(kind == "model")
                    elif kind == "model":
                        settle(state, event.get("tokens"))
                if state["stopped"]:
                    return dict(ok=True, simulation=state, stop_at=index)
            return dict(ok=True, simulation=state, stop_at=None)
        except ValueError as exc:
            return failure(exc)

    async def stream(self, inputs, **kwargs):
        yield await self.invoke(inputs, **kwargs)
