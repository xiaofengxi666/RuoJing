"""运行状态及其分组的唯一定义。新增状态时只改这里，各模块按名称引用分组，不再各自枚举。

任务状态由 runtime/scheduler.py 定义，与运行状态分开。
"""

# 进程内有执行协程在推进；只有这些状态接受运行中补充要求。
EXECUTING = frozenset({"queued", "planning", "running"})
# 已停下、等用户决定后才继续：确认计划，或核对中断记录 / 调整预算 / 回答问题。
AWAITING_USER = frozenset({"awaiting_approval", "interrupted"})
# 尚未结束，仍占用项目：恢复、排队与"是否有运行"的判断都以它为准。
ACTIVE = EXECUTING | AWAITING_USER
# 终态，写入 finished_at 后不再变化。
TERMINAL = frozenset({"completed", "incomplete", "failed", "cancelled"})
ALL = ACTIVE | TERMINAL
