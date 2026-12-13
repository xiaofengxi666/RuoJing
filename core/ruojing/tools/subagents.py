"""One-level delegation; the parent session owns background work and delivery."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..runtime.tools import ToolContext, ToolFailure, registry


class DelegateTaskArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=120, description="子任务的简短名称")
    instructions: str = Field(min_length=1, max_length=12000,
                              description="只读任务说明，含目标、相关文件和期望返回的证据；隔离时须提供必要背景")
    context_mode: Literal["isolated", "snapshot"] = Field(default="isolated",
        description="默认 isolated 隔离；原生会话可选 snapshot，附上派发时的有限只读历史，不作为本次执行证据")
    resume_from: str | None = Field(default=None, max_length=80,
                                    description="可选：续接本任务内已完成子代理的 id，沿用其上次结论继续追问")
    inputs: list[str] = Field(default_factory=list, max_length=20,
                              description="可选：声明交给子代理核查的输入契约项（如文件路径、符号或问题焦点）")
    outputs: list[str] = Field(default_factory=list, max_length=20,
                               description="可选：声明期望子代理返回的输出契约项")


@registry.register("delegate_task", "创建独立上下文的只读子代理，调查代码、检索资料或复核局部问题。"
                   "仅一层，不能修改工程或代替最终验收；较久时转入后台，结果自动送达。",
                   DelegateTaskArgs, replay_safe=True, background_safe=True, timeout=600)
async def delegate_task(ctx: ToolContext, args: DelegateTaskArgs):
    if ctx.subagent_id or ctx.delegate_task is None:
        raise ToolFailure("当前会话不允许创建子代理；子代理不能继续委派。", error_code="PERMISSION_DENIED")
    return await ctx.delegate_task(ctx, args)
