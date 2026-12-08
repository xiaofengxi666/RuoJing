"""The creator's execution steps, owned by one native Agent session."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from ..runtime.tools import ToolContext, ToolFailure
from .builtin import registry


EvidenceRef = Annotated[str, Field(pattern=r"^(engine_validate|engine_run|pt_[0-9a-f]{32})$")]


class ExecutionStep(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,48}$", description="同一项工作沿用原 ID")
    title: str = Field(min_length=1, max_length=160)
    status: Literal["pending", "in_progress", "completed", "blocked"]
    evidence: list[EvidenceRef] | None = Field(default=None, max_length=8,
        description="引用通过的 engine_validate、engine_run 或 play_game 返回的 id。省略时保留同一步骤已有证据。")


class ExecutionPlanArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    steps: list[ExecutionStep] | None = Field(default=None, min_length=1, max_length=12,
        description="按实施顺序提交完整清单。用原 ID 更新已有步骤。省略时读取当前计划。")
    reason: str = Field(default="", max_length=240, description="增删、重排或遇到阻塞时简述原因")


def _evidence(ctx: ToolContext, reference: str) -> dict:
    if reference.startswith("pt_"):
        report = ctx.state.get("playtests", {}).get(reference) or {}
        if report.get("run_id") != ctx.run_id or not report.get("ok") or not report.get("revision"):
            raise ToolFailure(f"没有本次任务已通过的试玩报告 {reference}", error_code="INVALID_ARGUMENTS")
        return {"ref": reference, "revision": report["revision"], "report_url": report["report_url"],
                "label": ctx.services.redact(report["name"])}
    action = reference.removeprefix("engine_")
    check = ctx.state.get("engine_checks", {}).get(action) or {}
    if not check.get("ok") or not check.get("revision"):
        raise ToolFailure(f"没有本次任务已通过的 {reference} 记录", error_code="INVALID_ARGUMENTS")
    return {"ref": reference, "revision": check["revision"],
            "label": "工程校验" if action == "validate" else "引擎运行"}


@registry.register("update_execution_plan",
                   "读取或更新本任务的执行步骤。复杂任务先读工程，再列出可验证的步骤，实施中更新状态和剩余步骤。",
                   ExecutionPlanArgs, replay_safe=True)
async def update_execution_plan(ctx: ToolContext, args: ExecutionPlanArgs):
    if ctx.publish_execution_plan is None:
        raise ToolFailure("本次运行没有启用单智能体自主规划", error_code="PERMISSION_DENIED")
    previous = ctx.state.get("execution_plan") or dict(version=0, steps=[], reason="")
    if args.steps is None:
        return previous
    ids = {step.id for step in args.steps}
    if len(ids) != len(args.steps):
        raise ToolFailure("每个执行步骤需要唯一的 ID", error_code="INVALID_ARGUMENTS")

    earlier = {step["id"]: step for step in previous["steps"]}
    steps = []
    for step in args.steps:
        title = ctx.services.redact(step.title)
        old = earlier.get(step.id) or {}
        if step.evidence is not None:
            evidence = [_evidence(ctx, ref) for ref in dict.fromkeys(step.evidence)]
        else:
            evidence = old.get("evidence", []) if old.get("title") == title else []
        steps.append(dict(id=step.id, title=title, status=step.status, evidence=evidence))

    if steps == previous["steps"]:
        return previous
    plan = dict(version=previous["version"] + 1, steps=steps, reason=ctx.services.redact(args.reason))
    ctx.writable_state()["execution_plan"] = plan
    return plan
