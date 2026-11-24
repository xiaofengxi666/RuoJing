"""Task execution contracts and the isolated single-agent worker."""
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

from ..llm import LLMError
from .codex_app_server import CodexAppServerError
from .claude_code import ClaudeCodeError
from .agent import Agent
from .jiuwenswarm_acp import JiuwenSwarmAcpError
from .deepseek_harness import DeepSeekHarnessError
from .rollout import RecoveryRequired
from .tools import ToolContext, ToolRegistry


@dataclass(frozen=True)
class TaskSpec:
    id: str
    role: str
    title: str
    instructions: str
    depends_on: tuple[str, ...] = ()
    required_artifacts: tuple[str, ...] = ()

    @classmethod
    def from_mapping(cls, task: dict) -> "TaskSpec":
        def strings(key):
            value = task.get(key, ())
            if not isinstance(value, (list, tuple)) or any(not isinstance(item, str) for item in value):
                raise ValueError(f"任务字段 {key} 必须是字符串列表")
            return tuple(value)

        for key in ("id", "role", "title", "instructions"):
            if not isinstance(task.get(key), str) or (key != "instructions" and not task[key].strip()):
                raise ValueError(f"任务字段 {key} 无效")
        return cls(task["id"], task["role"], task["title"], task["instructions"],
                   strings("depends_on"), strings("required_artifacts"))


@dataclass(frozen=True)
class TaskResult:
    status: str
    termination_reason: str
    result: str
    artifacts: list[str] = field(default_factory=list)
    steps: int = 0
    tool_errors: list[dict] = field(default_factory=list)
    diagnostics: dict = field(default_factory=dict)
    usage: dict = field(default_factory=dict)
    model_calls: list[dict] = field(default_factory=list)
    changes: list[dict] = field(default_factory=list)
    engine_checks: dict = field(default_factory=dict)
    blender_artifacts: list[dict] = field(default_factory=list)
    qa: dict | None = None
    experience: dict | None = None
    peer_review_report: dict | None = None
    playtests: list[dict] = field(default_factory=list)
    strategy_comparisons: list[dict] = field(default_factory=list)
    visual_reviews: list[dict] = field(default_factory=list)
    error: str = ""

    @classmethod
    def capture(cls, result, state: dict, *, error: str = "") -> "TaskResult":
        return cls(
            status="failed" if error else result.status,
            termination_reason=getattr(result, "termination_reason", "") or ("llm_error" if error else ""),
            result=result.text or "", artifacts=deepcopy(result.artifacts), steps=result.steps,
            tool_errors=deepcopy(result.tool_errors), diagnostics=deepcopy(result.diagnostics),
            usage=deepcopy(result.usage), model_calls=deepcopy(result.model_calls),
            changes=deepcopy(state.get("file_changes") or []),
            engine_checks=deepcopy(state.get("engine_checks") or {}),
            blender_artifacts=deepcopy(state.get("blender_artifacts") or []),
            qa=deepcopy(state["qa"]) if "qa" in state else None,
            experience=deepcopy(state["experience"]) if "experience" in state else None,
            peer_review_report=deepcopy(state["peer_review_report"]) if "peer_review_report" in state else None,
            playtests=deepcopy(list((state.get("playtests") or {}).values())),
            strategy_comparisons=deepcopy(state.get("strategy_comparisons", [])),
            visual_reviews=deepcopy(state.get("visual_reviews") or []), error=error,
        )

    def task_fields(self) -> dict[str, Any]:
        fields = dict(status=self.status, termination_reason=self.termination_reason, result=self.result,
                      artifacts=deepcopy(self.artifacts), steps=self.steps, tool_errors=deepcopy(self.tool_errors),
                      diagnostics=deepcopy(self.diagnostics), changes=deepcopy(self.changes),
                      engine_checks=deepcopy(self.engine_checks), visual_reviews=deepcopy(self.visual_reviews))
        for key in ("blender_artifacts", "qa", "experience", "peer_review_report", "playtests", "strategy_comparisons"):
            value = getattr(self, key)
            if value:
                fields[key] = deepcopy(value)
        return fields


class TaskWorker:
    """Runs one Agent and returns a structured execution snapshot to the coordinator."""

    def __init__(self, model, tools: ToolRegistry):
        self.model = model
        self.tools = tools

    async def execute(self, spec: TaskSpec, role, ctx: ToolContext, *, system: str, prompt: str,
                      max_steps: int, stop_tools: frozenset[str] = frozenset(),
                      reopen: dict | None = None, runtime: str = "native", codex_thread_id: str | None = None,
                      on_codex_thread=None, claude_code_session_id: str | None = None,
                      on_claude_code_session=None, deepseek_harness_session_id: str | None = None,
                      on_deepseek_harness_session=None) -> TaskResult:
        if role.id != spec.role:
            raise ValueError("任务角色与 Worker 配置不一致")
        if runtime not in {"native", "codex", "claude_code", "jiuwenswarm", "deepseek_harness"}:
            raise ValueError("未知智能体运行时")
        if runtime == "codex":
            if reopen:
                raise ValueError("Codex CLI 运行时不支持内置 Agent 的步数续跑")
            from .codex_agent import CodexAgent
            agent = CodexAgent(self.tools, ctx, role, system=system, max_steps=max_steps,
                               stop_tools=stop_tools, thread_id=codex_thread_id,
                               on_thread=on_codex_thread)
        elif runtime == "claude_code":
            from .claude_code import ClaudeCodeAgent
            agent = ClaudeCodeAgent(self.tools, ctx, role, system=system, max_steps=max_steps,
                                    stop_tools=stop_tools, session_id=claude_code_session_id,
                                    on_session=on_claude_code_session, reopen=reopen)
        elif runtime == "jiuwenswarm":
            from .jiuwenswarm_acp import JiuwenSwarmAcpAgent
            agent = JiuwenSwarmAcpAgent(ctx, system=system, max_steps=max_steps, reopen=reopen)
        elif runtime == "deepseek_harness":
            from .deepseek_harness import DeepSeekHarnessAgent
            agent = DeepSeekHarnessAgent(ctx, system=system, max_steps=max_steps,
                                         session_id=deepseek_harness_session_id,
                                         on_session=on_deepseek_harness_session)
        else:
            agent = Agent(role, self.model, self.tools, ctx, system=system, max_steps=max_steps,
                          stop_tools=stop_tools, reopen=reopen)
        try:
            result = await agent.run(prompt)
        except RecoveryRequired as error:
            error.task_result = TaskResult.capture(agent.result, ctx.state)
            raise
        except CodexAppServerError as error:
            return TaskResult.capture(agent.result, ctx.state, error=str(error))
        except ClaudeCodeError as error:
            return TaskResult.capture(agent.result, ctx.state, error=str(error))
        except JiuwenSwarmAcpError as error:
            return TaskResult.capture(agent.result, ctx.state, error=str(error))
        except DeepSeekHarnessError as error:
            return TaskResult.capture(agent.result, ctx.state, error=str(error))
        except LLMError as error:
            return TaskResult.capture(agent.result, ctx.state, error=str(error))
        return TaskResult.capture(result, ctx.state)
