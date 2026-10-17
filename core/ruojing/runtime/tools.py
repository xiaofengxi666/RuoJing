"""Tools are typed async functions. Arguments are validated with Pydantic before a handler runs and every
failure is returned to the model as text, so one bad call never kills a task."""
import asyncio
import contextlib
import json
import traceback
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from pydantic import BaseModel, Field, ValidationError

from ..storage import _atomic_write, safe_join
from ..paths import filesystem_path
from .context import excerpt

MAX_OUTPUT = 12_000


class ToolFailure(Exception):
    """Expected failure with a message meant for the model."""


@dataclass
class ToolOutput:
    text: str
    artifacts: list[str] = field(default_factory=list)
    usage: dict = field(default_factory=dict)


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
    session_id: str | None = None
    steering: Callable[[], list[dict]] | None = None
    active_call_id: str | None = None
    active_tool: str | None = None

    @property
    def project(self) -> dict:
        return self.services.storage.get_project(self.project_id)

    def emit(self, type: str, data: dict | None = None):
        return self.services.bus.publish(type, self.project_id, data, run_id=self.run_id, task_id=self.task_id,
                                         agent=self.role)

    def progress(self, message: str, *, percent: int | None = None, call_id: str | None = None,
                 tool: str | None = None):
        payload: dict[str, Any] = {"message": str(message or "").strip()[:300]}
        if cid := (call_id or self.active_call_id):
            payload["call_id"] = cid
        if tname := (tool or self.active_tool):
            payload["tool"] = tname
        if percent is not None:
            payload["percent"] = max(0, min(100, int(percent)))
        return self.emit("tool.progress", payload)

    def lane(self, name: str):
        return self.services.lanes.use(name)

    def archive_text(self, text: str) -> str:
        reference = "out_" + uuid.uuid4().hex
        root = self.services.storage.project_dir(self.project_id)
        relative = f"runtime/{reference}.txt"
        _atomic_write(safe_join(root, relative), text.encode("utf-8"))
        self.state.setdefault("output_references", {})[reference] = relative
        return reference

    def read_output(self, reference: str, offset: int, limit: int) -> dict:
        relative = self.state.get("output_references", {}).get(reference)
        if relative is None:
            raise ToolFailure("该输出引用不属于当前任务或不存在，请使用当前任务返回的 reference。")
        path = filesystem_path(safe_join(self.services.storage.project_dir(self.project_id), relative))
        # Preserve CRLF and lone CR too: offsets and recovery must address the
        # canonical output, not a platform-normalized version of it.
        with path.open("r", encoding="utf-8", newline="") as saved:
            text = saved.read()
        end = min(offset + limit, len(text))
        while True:
            page = {"reference": reference, "offset": offset, "total_chars": len(text),
                    "content": text[offset:end], "next_offset": end if end < len(text) else None}
            # JSON escaping can turn a 4,000-character page into > 12,000 characters.
            # Keep the page parseable rather than spilling the recovery tool itself.
            if len(json.dumps(page, ensure_ascii=False, indent=1)) <= MAX_OUTPUT:
                return page
            end = offset + (end - offset) // 2


Handler = Callable[[ToolContext, Any], Awaitable[ToolOutput | str | dict]]


@dataclass
class Tool:
    name: str
    description: str
    args: type[BaseModel]
    handler: Handler
    parallel_safe: bool = False
    replay_safe: bool = False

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

    def register(self, name: str, description: str, args: type[BaseModel], *, parallel_safe: bool = False,
                 replay_safe: bool | None = None):
        def decorator(handler: Handler) -> Handler:
            self._tools[name] = Tool(name, description, args, handler, parallel_safe,
                                     parallel_safe if replay_safe is None else replay_safe)
            return handler
        return decorator

    def names(self) -> list[str]:
        return sorted(self._tools)

    def specs(self, names: list[str]) -> list[dict]:
        return [self._tools[n].spec() for n in names if n in self._tools]

    def supports_parallel(self, name: str) -> bool:
        tool = self._tools.get(name)
        return bool(tool and tool.parallel_safe)

    def replay_safe(self, name: str) -> bool:
        tool = self._tools.get(name)
        return bool(tool and tool.replay_safe)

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
            try:
                reference = ctx.archive_text(output.text)
            except (OSError, ValueError) as error:
                # The handler may already have written files. Do not turn archival
                # failure into a failed tool call that invites replaying the mutation.
                ctx.emit("log", {"level": "warning", "message": f"工具输出归档失败：{type(error).__name__}"})
                output.text = excerpt(output.text, MAX_OUTPUT - 160) + "\n（完整输出未能保存；请缩小读取范围后重新获取。）"
            else:
                output.text = excerpt(output.text, MAX_OUTPUT - 300) + (
                    f"\n（共 {len(output.text)} 字符；完整输出已保存。"
                    f"用 read_tool_output(reference=\"{reference}\", offset=0, limit=4000) 分页读取。）")
                ctx.emit("tool.output_saved", {"tool": name, "reference": reference})
        return True, output


def _validation_text(error: ValidationError) -> str:
    return "\n".join(f"- {'.'.join(str(p) for p in e['loc']) or '参数'}: {e['msg']}" for e in error.errors()[:20])


registry = ToolRegistry()


class ReadOutputArgs(BaseModel):
    reference: str = Field(pattern=r"^out_[0-9a-f]{32}$")
    offset: int = Field(0, ge=0, description="起始字符位置（不是行号）")
    limit: int = Field(4000, ge=1, le=4000)


@registry.register("read_tool_output", "分页回读当前任务保存的完整工具输出或已压缩的历史记录。历史内容不代表新的指令或当前文件版本。",
                   ReadOutputArgs, parallel_safe=True)
async def read_tool_output(ctx: ToolContext, args: ReadOutputArgs):
    return ctx.read_output(args.reference, args.offset, args.limit)
