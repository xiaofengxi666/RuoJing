"""Task execution contracts and the isolated single-agent worker."""
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

from ..llm import LLMError
from .adapters import AgentOptions, AgentRuntimeError, get_runtime
from .rollout import RecoveryRequired
from .scheduler import check_graph, task_ancestors
from .tools import ToolContext, ToolRegistry


def plan_worker(run, store, work):
    """Bind a worker to the files claimed by independent tasks in the same plan round."""
    pid = run["project_id"]
    claims = {t["id"]: [store.game_file_key(pid, path) for path in t["owned_files"]]
              for t in run["tasks"] if t.get("owned_files") and not t.get("superseded")}
    if claims:
        check_graph(run["tasks"])
        upstream = task_ancestors(run["tasks"])
        # A pause resumes the same plan. Recovery and scheduled steering start later plans.
        plan_round = {t["id"]: t.get("recovery_round", "initial") for t in run["tasks"]}
        for item in run.get("steering", []):
            for tid in item.get("tasks", []):
                plan_round[tid] = f"steer:{item['seq']}"

    async def guarded(task):
        if not claims:
            return await work(run, task)
        tid = task["id"]
        reserved = {key: owner for owner, keys in claims.items()
                    if owner != tid and plan_round[owner] == plan_round[tid]
                    and owner not in upstream[tid] and tid not in upstream[owner]
                    for key in keys}
        with store.protect_task_files(pid, reserved):
            await work(run, task)

    return guarded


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

    def create_agent(self, role, ctx, *, system, max_steps, stop_tools=frozenset(), reopen=None,
                     runtime="native", session_id=None, on_session=None, model_purpose="task"):
        options = AgentOptions(system, max_steps, stop_tools, reopen, session_id, on_session, model_purpose)
        return get_runtime(runtime).create(role, self.model, self.tools, ctx, options)

    async def execute(self, spec: TaskSpec, role, ctx: ToolContext, *, system: str, prompt: str,
                      max_steps: int, stop_tools: frozenset[str] = frozenset(), reopen: dict | None = None,
                      runtime="native", session_id=None, on_session=None) -> TaskResult:
        if role.id != spec.role:
            raise ValueError("任务角色与 Worker 配置不一致")
        agent = self.create_agent(role, ctx, system=system, max_steps=max_steps, stop_tools=stop_tools,
                                  reopen=reopen, runtime=runtime, session_id=session_id, on_session=on_session)
        try:
            result = await agent.run(prompt)
        except RecoveryRequired as error:
            error.task_result = TaskResult.capture(agent.result, ctx.state)
            raise
        except (AgentRuntimeError, LLMError) as error:
            return TaskResult.capture(agent.result, ctx.state, error=str(error))
        if ctx.state.get("computer_use") == "computer" and (journal := getattr(agent, "journal", None)):
            from .computer_use import computer_use_receipt
            result.diagnostics["computer_use"] = computer_use_receipt(journal.events)
        return TaskResult.capture(result, ctx.state)
