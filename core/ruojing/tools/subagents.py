"""One-level delegation; the parent session owns background work and delivery."""
from pydantic import BaseModel, ConfigDict, Field

from ..runtime.tools import ToolContext, ToolFailure, registry


class DelegateTaskArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=120, description="子任务的简短名称")
    instructions: str = Field(min_length=1, max_length=12000,
                              description="自包含的只读任务说明，含目标、相关文件和期望返回的证据；子代理看不到父对话")


@registry.register("delegate_task", "创建独立上下文的只读子代理，调查代码、检索资料或复核局部问题。"
                   "仅一层，不能修改工程或代替最终验收；较久时转入后台，结果自动送达。",
                   DelegateTaskArgs, replay_safe=True, background_safe=True, timeout=600)
async def delegate_task(ctx: ToolContext, args: DelegateTaskArgs):
    if ctx.subagent_id or ctx.delegate_task is None:
        raise ToolFailure("当前会话不允许创建子代理；子代理不能继续委派。", error_code="PERMISSION_DENIED")
    return await ctx.delegate_task(ctx, args)
