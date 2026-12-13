# 嵌入式 Python SDK

从已安装若境 Core 的环境或仓库的 `core` 目录导入 `ruojing.sdk.RuoJingClient`。它复用项目创建回执、`Team` 和 `TaskGateway`，不启动 HTTP 服务、常驻任务或自动恢复历史任务。必须显式给出独立数据目录，不与桌面客户端或另一实例共用活跃目录。

以下示例使用进程内脚本模型，走真实创建、提交和等待路径，不需要外部模型账户。它只验证调用链，不执行游戏制作或试玩。

```python
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from ruojing.llm import ChatResult
from ruojing.sdk import RuoJingClient


class LocalReply:
    async def chat(self, messages, tools=None, **kwargs):
        return ChatResult(content="示例规则：每回合只能移动一格。")


async def main():
    with TemporaryDirectory() as folder:
        async with RuoJingClient(Path(folder), model=LocalReply()) as client:
            project = await client.create_project("嵌入示例", request_id="example.project")
            run = await client.submit(project, "写一句移动规则", mode="expert", role="designer",
                                      request_id="example.run", max_run_tokens=100000)
            try:
                result = await client.wait(run, timeout=30)
            except TimeoutError:
                await client.cancel(run)
                result = client.status(run)
            print(result.status, result.task_steps, result.summary or result.error)


asyncio.run(main())
```

- `create_project` 默认创建 Web 2D 项目，返回项目 ID；`submit` 默认原生单智能体，返回运行 ID。请求编号可选，同一范围同编号同内容返回原结果，不同内容报冲突。编号仅接受字母、数字、点、下划线、冒号和连字符，最长 120 字符。
- `status` 返回不可变 `RunStatus`，包含状态、摘要、错误、暂停原因、输入和输出 Token、任务步数。它不是完整运行记录，也不暴露运行上下文。`wait` 等待当前执行停止，须检查 `status`，中断不等于成功。等待超时不会取消后台任务；需要停止时显式 `await client.cancel(run)`。
- 使用 `async with` 管理目录锁和服务。离开时未结束任务会被中断。注入的模型由调用方关闭；省略 `model` 时使用该数据目录的模型设置，实际请求可能计费。SDK 固定使用原生运行时和常规权限，不提供完全访问确认或 `@Computer use` 路由。它是可信进程内接口，不是多租户隔离层。
