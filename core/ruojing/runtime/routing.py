"""Execution policy for automatic mode. Classification reuses the validated production plan."""

AUTO_PLANNING = """
# 自动分流
本次由你根据需求和实际工程选择最小充分的制作流程，同时建立验收清单。
单一局部修改或独立资产优先只安排一名制作专家；系统仍会安排所需试玩和最终 QA。
新游戏、多系统改造或跨专业制作按实际依赖拆分，不能为了减少任务数把复杂工作塞给一个专家。
增量任务必须明确本次目标和至少一项必须保留的已有行为（regression=true）。
不要为了凑流程新增策划、美术或音效任务。范围不清楚时先读工程；必要取舍使用计划确认的问题。
"""


def plan_route(plan: dict) -> tuple[str, str]:
    """A small plan can omit extra polish, never its contract, playtest or QA gates."""
    contract = plan.get("acceptance") or {}
    scope = contract.get("scope")
    makers = [task for task in plan["tasks"] if task["role"] not in {"qa", "playtester"}]
    if scope not in {"increment", "asset", "presentation"}:
        return "team", "完整制作或范围尚未确认，使用专家团流程"
    if len(makers) != 1:
        return "team", "需要多项制作任务，按依赖协调专家"
    if scope == "increment" and not any(c.get("required", True) and c.get("regression")
                                         for c in contract.get("criteria", [])):
        return "team", "增量计划缺少必需回归项，保留完整制作流程"
    return "focused", "单一制作任务，交由一名专家完成并保留验收"


# Service/auth/content-policy failures are not evidence that a more capable model is needed.
CAPACITY_FAILURES = {"max_steps", "model_length", "missing_stop_tool", "empty_response",
                     "repeated_tool_errors", "missing_artifacts", "context_limit"}


def needs_escalation(tasks: list[dict]) -> bool:
    return any(task.get("termination_reason") in CAPACITY_FAILURES for task in tasks
               if task["status"] in {"incomplete", "failed"})
