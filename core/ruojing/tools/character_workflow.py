"""Register actual stage outputs; this tool never approves or advances a stage."""
from fastapi import HTTPException

from ..character_workflow import CharacterWorkflows, StageResult
from ..runtime.tools import ToolContext, ToolFailure, registry


@registry.register("submit_character_stage", "登记当前角色制作阶段的真实产物。outputs 使用阶段指定的 slot 与资产 ID；working_file 为 game 目录下的 .blend 相对路径。登记成功后停止，等待用户验收。", StageResult, replay_safe=True)
async def submit_character_stage(ctx: ToolContext, args: StageResult):
    if not ctx.state.get("character_stage"):
        raise ToolFailure("仅角色工作流任务可以登记阶段产物")
    try:
        result = CharacterWorkflows(ctx.services).publish(ctx.project_id, ctx.run_id, args)
    except HTTPException as error:
        raise ToolFailure(str(error.detail)) from None
    ctx.emit("character.stage_result", result)
    return result
