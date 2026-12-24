"""Runtime factories and the capabilities used by scheduling and review."""
from dataclasses import dataclass, field
from typing import Annotated, Callable, Literal, Protocol, TYPE_CHECKING

from pydantic import AfterValidator, BaseModel, ConfigDict, WithJsonSchema

if TYPE_CHECKING:
    from ..llm import ChatModel
    from .roles import Role
    from .tools import ToolContext, ToolRegistry


@dataclass
class AgentResult:
    text: str
    artifacts: list[str] = field(default_factory=list)
    steps: int = 0
    usage: dict = field(default_factory=lambda: {"prompt_tokens": 0, "completion_tokens": 0})
    model_calls: list[dict] = field(default_factory=list)
    status: Literal["completed", "incomplete", "failed"] = "incomplete"
    termination_reason: str = "not_started"
    stop_reason: str | None = None
    tool_errors: list[dict] = field(default_factory=list)
    diagnostics: dict = field(default_factory=lambda: {
        "context_compactions": 0, "model_retries": 0, "peak_request_chars": 0,
        "context_overflow_retries": 0, "summary_calls": 0, "summary_fallbacks": 0,
    })

    def record_tool_receipt(self, data):
        self.artifacts.extend(path for path in data.get("artifacts", ()) if path not in self.artifacts)
        if not data["ok"]:
            self.tool_errors.append(dict(call_id=data["call"]["id"], tool=data["call"]["name"], error=data["text"]))


class AgentRuntimeError(RuntimeError):
    """An execution failure reported by an external runtime."""


class RuntimeAgent(Protocol):
    result: AgentResult

    async def run(self, prompt: str) -> AgentResult: ...


@dataclass(frozen=True)
class AgentOptions:
    system: str
    max_steps: int
    stop_tools: frozenset[str]
    reopen: dict | None
    session_id: str | None
    on_session: Callable[[str], None] | None
    model_purpose: str


class RuntimeContract(BaseModel):
    model_config = ConfigDict(frozen=True)
    label: str
    description: str
    modes: tuple[Literal["agent", "auto", "team", "expert"], ...]
    permissions: tuple[Literal["ask", "auto", "full"], ...]
    run_budget: bool


@dataclass(frozen=True)
class CliReview:
    usage_source: str
    local_images: bool = False


@dataclass(frozen=True)
class RuntimeAdapter:
    contract: RuntimeContract
    create: Callable[["Role", "ChatModel", "ToolRegistry", "ToolContext", AgentOptions], RuntimeAgent]
    session_field: str | None = None
    review: CliReview | None = None
    supports_fusion: bool = False
    reopen_with_context: bool = False
    reports_usage: bool = True
    permission_error: str | None = None


def _native(role, model, tools, ctx, options):
    from .agent import Agent

    return Agent(role, model, tools, ctx, system=options.system, max_steps=options.max_steps,
                 stop_tools=options.stop_tools, reopen=options.reopen, model_purpose=options.model_purpose)


def _codex(role, model, tools, ctx, options):
    from .codex_agent import CodexAgent

    if options.reopen:
        raise ValueError("Codex CLI 运行时不支持内置 Agent 的步数续跑")
    return CodexAgent(tools, ctx, role, system=options.system, max_steps=options.max_steps,
                      stop_tools=options.stop_tools, thread_id=options.session_id, on_thread=options.on_session)


def _claude(role, model, tools, ctx, options):
    from .claude_code import ClaudeCodeAgent

    return ClaudeCodeAgent(tools, ctx, role, system=options.system, max_steps=options.max_steps,
                           stop_tools=options.stop_tools, session_id=options.session_id,
                           on_session=options.on_session, reopen=options.reopen)


def _jiuwenswarm(role, model, tools, ctx, options):
    from .jiuwenswarm_acp import JiuwenSwarmAcpAgent

    return JiuwenSwarmAcpAgent(ctx, system=options.system, max_steps=options.max_steps, reopen=options.reopen)


def _deepseek(role, model, tools, ctx, options):
    from .deepseek_harness import DeepSeekHarnessAgent

    return DeepSeekHarnessAgent(ctx, system=options.system, max_steps=options.max_steps,
                                session_id=options.session_id, on_session=options.on_session,
                                tools=tools, role=role)


TEAM_MODES = ("agent", "auto", "team", "expert")
ALL_PERMISSIONS = ("ask", "auto", "full")
RUNTIMES = {
    "native": RuntimeAdapter(
        RuntimeContract(label="若境 Agent", description="使用若境内置模型与工具",
                        modes=TEAM_MODES, permissions=ALL_PERMISSIONS, run_budget=True),
        _native, supports_fusion=True,
    ),
    "codex": RuntimeAdapter(
        RuntimeContract(label="Codex CLI", description="使用本机 Codex App Server 与若境工具",
                        modes=TEAM_MODES, permissions=ALL_PERMISSIONS, run_budget=False),
        _codex, session_field="codex_thread_id", review=CliReview("codex_app_server", local_images=True),
    ),
    "claude_code": RuntimeAdapter(
        RuntimeContract(label="Claude Code CLI", description="使用本机 Claude Code 登录与若境工具",
                        modes=TEAM_MODES, permissions=ALL_PERMISSIONS, run_budget=False),
        _claude, session_field="claude_code_session_id", review=CliReview("claude_code_cli"),
    ),
    "jiuwenswarm": RuntimeAdapter(
        RuntimeContract(label="JiuwenSwarm ACP", description="通过 ACP 连接已启动的 Gateway，工具权限由 Gateway 管理",
                        modes=("agent",), permissions=("auto",), run_budget=False),
        _jiuwenswarm, reopen_with_context=True, reports_usage=False,
        permission_error="JiuwenSwarm 工具权限由 Gateway 管理，请使用 Gateway 权限配置",
    ),
    "deepseek_harness": RuntimeAdapter(
        RuntimeContract(label="DeepSeek Harness", description="使用独立的 Harness SDK、模型连接与会话",
                        modes=("agent",), permissions=("auto", "full"), run_budget=False),
        _deepseek, session_field="deepseek_harness_session_id",
    ),
}
RUNTIME_CONTRACTS = {name: adapter.contract for name, adapter in RUNTIMES.items()}
CLI_RUNTIMES = {name: adapter.contract.label for name, adapter in RUNTIMES.items() if adapter.review}


def get_runtime(name: str) -> RuntimeAdapter:
    try:
        return RUNTIMES[name]
    except KeyError:
        raise ValueError("未知智能体运行时") from None


def _validate_runtime_id(name: str) -> str:
    get_runtime(name)
    return name


RuntimeId = Annotated[str, AfterValidator(_validate_runtime_id),
                      WithJsonSchema({"type": "string", "enum": list(RUNTIMES)})]
