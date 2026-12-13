"""Ordered lifecycle callbacks with immutable inputs and explicit, bounded decisions.

Configuration selects registered handlers; it never imports or executes scripts.
Hooks can add observations or refuse a step, but cannot grant tool permissions.
"""
import asyncio
import copy
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..capabilities import ROLE_IDS

EVENTS = frozenset({"run_start", "run_end", "task_start", "task_end", "before_model", "after_model",
                    "before_tool", "after_tool", "before_finish", "stop_cancelled", "stop_failure",
                    "before_compact", "after_compact", "subagent_start", "subagent_stop"})
INTERCEPTABLE = frozenset({"run_start", "task_start", "before_model", "before_tool", "before_finish",
                           "before_compact", "subagent_start"})


class HookRule(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    version: int = Field(1, strict=True, ge=1)
    event: str
    handler: str
    enabled: bool = True
    roles: list[str] = Field(default_factory=list, max_length=30)
    tools: list[str] = Field(default_factory=list, max_length=100)
    options: dict[str, Any] = Field(default_factory=dict)
    timeout_seconds: float = Field(2, gt=0, le=10)

    @model_validator(mode="after")
    def known_event(self):
        if self.event not in EVENTS or not set(self.roles) <= ROLE_IDS | {"agent"}:
            raise ValueError("Hook 事件或角色无效")
        if self.tools and self.event not in {"before_tool", "after_tool"}:
            raise ValueError("工具筛选仅适用于工具生命周期事件")
        return self


def immutable(value):
    if isinstance(value, dict):
        return MappingProxyType({key: immutable(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(immutable(item) for item in value)
    return value


@dataclass(frozen=True)
class HookEvent:
    name: str
    project_id: str
    run_id: str | None
    task_id: str | None
    role: str | None
    data: Any


@dataclass(frozen=True)
class HookDecision:
    action: Literal["continue", "note", "block"] = "continue"
    message: str = ""
    updated_input: dict[str, Any] | None = None
    updated_tool_output: str | None = None


@dataclass
class HookOutcome:
    blocked: bool = False
    notes: list[str] = field(default_factory=list)
    updated_input: dict[str, Any] | None = None
    updated_tool_output: str | None = None


class HookBlocked(RuntimeError):
    pass


class EmptyOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReminderOptions(EmptyOptions):
    message: str = Field(min_length=1, max_length=1200)


class ValidationOptions(EmptyOptions):
    # CLI runtimes validate inside their own sandbox, so their engine_validate evidence is not visible here.
    native_only: bool = False
    source_only: bool = False


class HookRegistry:
    def __init__(self):
        self.handlers = {}

    def register(self, name, *, events=EVENTS, options=EmptyOptions):
        def decorate(handler):
            if name in self.handlers:
                raise ValueError("Hook 处理器重复：" + name)
            self.handlers[name] = (handler, frozenset(events), options)
            return handler
        return decorate

    def validate(self, rules):
        identities = set()
        for raw in rules:
            rule = HookRule.model_validate(raw)
            if rule.id in identities:
                raise ValueError("Hook id 重复：" + rule.id)
            identities.add(rule.id)
            if rule.handler not in self.handlers:
                raise ValueError("未注册 Hook 处理器：" + rule.handler)
            _, events, schema = self.handlers[rule.handler]
            if rule.event not in events:
                raise ValueError(f"Hook {rule.handler} 不支持 {rule.event}")
            schema.model_validate(rule.options)

    async def dispatch(self, rules, name, ctx, data):
        if name not in EVENTS:
            raise ValueError("未知生命周期事件：" + name)
        outcome = HookOutcome()
        current_data = copy.deepcopy(data)
        for raw in rules:
            rule = HookRule.model_validate(raw)
            if not rule.enabled or rule.event != name or rule.roles and ctx.role not in rule.roles:
                continue
            if rule.tools and current_data.get("tool") not in rule.tools:
                continue
            event = HookEvent(name, ctx.project_id, ctx.run_id, ctx.task_id, ctx.role, immutable(copy.deepcopy(current_data)))
            try:
                handler, _, schema = self.handlers[rule.handler]
                options = immutable(schema.model_validate(rule.options).model_dump())
                async with asyncio.timeout(rule.timeout_seconds):
                    decision = await handler(event, options)
                if not isinstance(decision, HookDecision) or decision.action not in {"continue", "note", "block"}:
                    raise ValueError("Hook 返回值无效")
                if decision.action == "block" and name not in INTERCEPTABLE:
                    raise ValueError("已完成事件不能追溯拦截已发生的操作")
                if decision.action != "continue" and not decision.message.strip():
                    raise ValueError("Hook 决定必须说明原因")
                if decision.updated_input is not None:
                    if name != "before_tool" or not isinstance(decision.updated_input, dict):
                        raise ValueError("updated_input 仅支持 before_tool 且必须为字典")
                if decision.updated_tool_output is not None:
                    if name != "after_tool" or not isinstance(decision.updated_tool_output, str):
                        raise ValueError("updated_tool_output 仅支持 after_tool 且必须为字符串")
                decision = HookDecision(
                    decision.action,
                    decision.message[:1200],
                    updated_input=copy.deepcopy(decision.updated_input) if decision.updated_input is not None else None,
                    updated_tool_output=decision.updated_tool_output,
                )
            except asyncio.CancelledError:
                raise
            except Exception as error:
                # Never include callback exception text: it may contain provider data.
                decision = HookDecision("block" if name in INTERCEPTABLE else "note",
                                        f"Hook {rule.id} 执行失败（{type(error).__name__}）")
            ctx.emit("harness.hook", dict(event=name, hook_id=rule.id, version=rule.version,
                action=decision.action, message=decision.message, tool=current_data.get("tool"),
                updated_input=decision.updated_input is not None,
                updated_tool_output=decision.updated_tool_output is not None,
                call_id=ctx.active_call_id, session_id=ctx.session_id))
            if decision.message:
                outcome.notes.append(decision.message)
            if decision.action == "block":
                outcome.blocked = True
                break
            if decision.updated_input is not None:
                outcome.updated_input = copy.deepcopy(decision.updated_input)
                current_data["arguments"] = copy.deepcopy(decision.updated_input)
            if decision.updated_tool_output is not None:
                outcome.updated_tool_output = decision.updated_tool_output
                current_data["output"] = decision.updated_tool_output
        return outcome


hooks = HookRegistry()


@hooks.register("audit")
async def audit_event(event, options):
    return HookDecision()


@hooks.register("remind", events={"task_start", "before_model"}, options=ReminderOptions)
async def remind(event, options):
    return HookDecision("note", options["message"])


@hooks.register("require_validation", events={"before_finish"}, options=ValidationOptions)
async def require_validation(event, options):
    if options.get("native_only") and not event.data.get("native"):
        return HookDecision()
    validation_tool = event.data.get("validation_tool", "engine_validate")
    if validation_tool is None:
        return HookDecision()
    changed = event.data.get("changed_files", ())
    if options.get("source_only"):
        from pathlib import PurePosixPath
        changed = [path for path in changed if PurePosixPath(path).suffix.lower() not in {".md", ".txt", ".rst"}]
    if changed and not event.data.get("validation_current"):
        return HookDecision("block", f"本任务修改了工程，但缺少当前版本的 {validation_tool} 通过证据。请先校验并处理实际错误。")
    return HookDecision()


@hooks.register("tool_error_hint", events={"after_tool"})
async def tool_error_hint(event, options):
    if event.data.get("uncertain"):
        return HookDecision("note", "上一次工具结果未确认；先核对实际状态，不要原样重试可能已发生的操作。")
    if event.data.get("error_code") in {"INVALID_ARGUMENTS", "FILE_CONFLICT", "VERSION_CONFLICT"}:
        return HookDecision("note", "先核对工具参数和当前文件版本，再继续；不要重复提交未经修正的参数。")
    return HookDecision()


async def dispatch(ctx, name, **data):
    rules = ctx.harness.content.get("hooks", []) if ctx.harness is not None else []
    return await hooks.dispatch(rules, name, ctx, data)


def remember_notes(ctx, outcome):
    if outcome.notes:
        target = ctx.writable_state().setdefault("hook_notes", [])
        target.extend(outcome.notes)
        del target[:-8]


def require(outcome):
    if outcome.blocked:
        raise HookBlocked("；".join(outcome.notes))
