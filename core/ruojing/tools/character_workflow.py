"""Register actual stage outputs; this tool never approves or advances a stage."""
from fastapi import HTTPException

from ..character_workflow import CharacterWorkflows, StageResult
from ..runtime.tools import ToolContext, ToolFailure, registry


@registry.register("submit_character_stage", "登记当前角色阶段的真实产物与来源 tool。outputs 使用指定 slot 和资产 ID；精修路线或 Blender 做法还需 working_file（game 目录内未压缩 .blend）。其他做法的 project_file={tool,path} 可选，path 相对 game 目录。登记成功后停止，等待用户验收。", StageResult, replay_safe=True)
async def submit_character_stage(ctx: ToolContext, args: StageResult):
    if not ctx.state.get("character_stage"):
        raise ToolFailure("仅角色工作流任务可以登记阶段产物")
    try:
        result = CharacterWorkflows(ctx.services).publish(ctx.project_id, ctx.run_id, args)
    except HTTPException as error:
        raise ToolFailure(str(error.detail)) from None
    ctx.emit("character.stage_result", result)
    return result
