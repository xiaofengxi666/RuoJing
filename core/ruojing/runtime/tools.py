"""Tools are typed async functions. Arguments are validated with Pydantic before a handler runs and every
failure is returned to the model as text, so one bad call never kills a task."""
import asyncio
import contextlib
import json
import traceback
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from pydantic import BaseModel, ValidationError

MAX_OUTPUT = 12_000


class ToolFailure(Exception):
    """Expected failure with a message meant for the model."""


@dataclass
class ToolOutput:
    text: str
    artifacts: list[str] = field(default_factory=list)


class Lanes:
    """Per-resource concurrency limits shared by every run: the LLM, image and 3D APIs, Blender, engines."""

    def __init__(self, limits: dict[str, int]):
        self._limits = dict(limits)
        self._semaphores = {name: asyncio.Semaphore(max(1, int(n))) for name, n in limits.items()}

    def use(self, lane: str):
        semaphore = self._semaphores.get(lane)
        return semaphore if semaphore is not None else contextlib.nullcontext()


@dataclass
class ToolContext:
    services: Any
    project_id: str
    run_id: str | None = None
    task_id: str | None = None
    role: str | None = None
    state: dict = field(default_factory=dict)  # per-agent scratch space (e.g. the submitted plan)

    @property
    def project(self) -> dict:
        return self.services.storage.get_project(self.project_id)

    def emit(self, type: str, data: dict | None = None):
        return self.services.bus.publish(type, self.project_id, data, run_id=self.run_id, task_id=self.task_id,
                                         agent=self.role)

    def lane(self, name: str):
        return self.services.lanes.use(name)


Handler = Callable[[ToolContext, Any], Awaitable[ToolOutput | str | dict]]


@dataclass
class Tool:
    name: str
    description: str
    args: type[BaseModel]
    handler: Handler
    parallel_safe: bool = False

    def spec(self) -> dict:
        schema = _inline_refs(self.args.model_json_schema())
        return {"type": "function", "function": {"name": self.name, "description": self.description,
                                                 "parameters": schema}}


def _inline_refs(schema: dict) -> dict:
    """Many OpenAI-compatible servers reject $ref/$defs in tool schemas; inline them and drop titles."""
    defs = schema.pop("$defs", {})

    def resolve(node, field_names: bool = False):
        if isinstance(node, dict):
            if "$ref" in node:
                return resolve(dict(defs[node["$ref"].split("/")[-1]]))
            # Inside "properties" the keys are field names (a field may be called "title").
            return {k: resolve(v, k == "properties" and not field_names) if not field_names else resolve(v)
                    for k, v in node.items() if field_names or k != "title"}
        if isinstance(node, list):
            return [resolve(v) for v in node]
        return node

    return resolve(schema)


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, Tool] = {}

    def register(self, name: str, description: str, args: type[BaseModel], *, parallel_safe: bool = False):
        def decorator(handler: Handler) -> Handler:
            self._tools[name] = Tool(name, description, args, handler, parallel_safe)
            return handler
        return decorator

    def names(self) -> list[str]:
        return sorted(self._tools)

    def specs(self, names: list[str]) -> list[dict]:
        return [self._tools[n].spec() for n in names if n in self._tools]

    def supports_parallel(self, name: str) -> bool:
        tool = self._tools.get(name)
        return bool(tool and tool.parallel_safe)

    async def call(self, ctx: ToolContext, name: str, raw_arguments: str | dict, allowed: list[str]) -> tuple[bool, ToolOutput]:
        tool = self._tools.get(name)
        if tool is None or name not in allowed:
            return False, ToolOutput(f"错误：当前角色不能使用工具 {name}。可用工具：{', '.join(allowed)}")
        try:
            arguments = json.loads(raw_arguments or "{}") if isinstance(raw_arguments, str) else raw_arguments
            parsed = tool.args.model_validate(arguments)
        except json.JSONDecodeError as error:
            return False, ToolOutput(f"错误：参数不是合法 JSON（{error}）")
        except ValidationError as error:
            return False, ToolOutput("错误：参数校验失败\n" + _validation_text(error))
        try:
            output = await tool.handler(ctx, parsed)
        except asyncio.CancelledError:
            raise
        except ToolFailure as error:
            return False, ToolOutput(f"错误：{error}")
        except (ValueError, KeyError, FileNotFoundError, OSError, RuntimeError) as error:
            return False, ToolOutput(f"错误：{type(error).__name__}: {error}")
        except Exception as error:  # noqa: BLE001 — surface unexpected bugs to the model and the log
            ctx.emit("log", {"level": "error", "message": traceback.format_exc(limit=4)})
            return False, ToolOutput(f"内部错误：{type(error).__name__}: {error}")
        if isinstance(output, dict):
            output = ToolOutput(json.dumps(output, ensure_ascii=False, indent=1))
        elif isinstance(output, str):
            output = ToolOutput(output)
        if len(output.text) > MAX_OUTPUT:
            output.text = output.text[:MAX_OUTPUT] + f"\n…（已截断，共 {len(output.text)} 字符）"
        return True, output


def _validation_text(error: ValidationError) -> str:
    return "\n".join(f"- {'.'.join(str(p) for p in e['loc']) or '参数'}: {e['msg']}" for e in error.errors()[:20])


registry = ToolRegistry()
