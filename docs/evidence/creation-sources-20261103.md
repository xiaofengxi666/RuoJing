# 实时场景来源追踪验证 · 2026-11-03

本次在[创作动作契约](../creation-actions.md)上补充实时工具操作日志、跨项目来源失效和观察恢复。下面分别记录合成生命周期测试、真实 HTTP 路由检查与真实 Blender/Web 管线回归；三者的覆盖范围不同。

本文保留工具操作日志阶段的验证范围。后续新增的真实 GUI 事件观察及最终回归结果见[场景观察验证](live-scene-observation-20261103.md)。

## 自动化回归

在 `core/` 执行：

```text
python -m pytest tests/test_creation_sources.py tests/test_creation_actions.py tests/test_runtime_snapshots.py tests/test_agent.py tests/test_tool_timeout.py tests/test_background_jobs.py tests/test_visual_review.py::test_blender_viewport_persists_camera_and_images tests/test_blender_rt.py::test_export_tool_registers_glb_asset tests/test_blender_rt.py::test_tool_failure_tells_agent_to_fall_back tests/test_blender_rt.py::test_channel_is_off_by_default_and_hidden_from_the_modeler tests/test_blender_gui.py -q -p no:cacheprovider --basetemp=.validation-creation-sources-final-b
```

最终结果：**126 passed，22.29 秒**。有 1 条 Starlette/httpx 接口弃用提示，没有测试失败。中间的 107 项、125 项结果属于开发过程中的重跑，不与最终数量相加。

新增生命周期测试明确使用合成 Blender、视觉回复及进程句柄，不打开真实 GUI，不把这些记录作为真实建模或视觉质量证据。覆盖：

- 模型文件字节不变时，场景操作仍使来源版本、导入状态和旧 QA 证据失效。
- `catalog`、普通观察和重复导出保留来源版本；其他计划操作使导出失效。
- 执行错误、传输错误、缺少成功确认、取消和重启保留未知状态；未观察前不能直接重试修改或导出。
- 本地修改与导出互斥；相同通道的其他项目会失效，不同通道保持独立。
- 观察失败或后端仍忙时不能恢复；视觉分析期间再次修改会拒绝发布当前结论。
- 新 GUI 启动前登记失效，启动失败或取消保留未知状态；复用已有连接保留版本。
- 项目概览给出来源范围及“观察 → 导出 → 读取目标 → 导入”的恢复序列。
- 原有 Agent、后台任务、超时、导入和 GUI 启动行为回归。

已有视口测试补充了显式启用实时通道的前置设置。

## 后端空闲状态与界面在线判断

在仓库根目录执行：

```text
node --check integrations/dsh-blender-plugin/runtime/server.mjs
node core/scripts/verify_blender_idle.mjs .validation/creation-sources-health-20261103
```

两条命令均退出 0。探针启动实际 Node 后端的 HTTP 路由，使用临时端口和本地合成 addon 对端，未连接用户的 Blender。通过直接控制合成在途计数验证 6 项行为：忙碌时不能判为空闲、命令完成后必须经过静默期、静默后可以确认空闲、健康轮询不登记 UI watcher、不因轮询访问 addon、不捕获画面或改变场景版本。

本地结果：[result.json](../../.validation/creation-sources-health-20261103/result.json)。该检查验证真实 HTTP 路由与内存状态的连接关系，不证明真实 Blender 的编辑操作或 GUI 捕获成功。

## 真实 Blender → GLB → Web 回归

在 `core/` 执行：

```text
python scripts/verify_creation_pipeline.py --output ../.validation/creation-sources-pipeline-20261103
```

结果为 `ok: true`，使用本机 `D:/Blender5/blender.exe`（报告版本 5.2.0 LTS）和 Microsoft Edge。在获准的正常本机进程环境中完成，未关闭浏览器自身的隔离机制；没有调用语言模型或付费生成服务。

- 参数化生成宝箱 GLB，几何检查通过，记录 3 个对象、36 个三角面。
- 导入、引擎校验、浏览器运行、试玩和 QA 提交均成功。
- 4 项实际浏览器断言通过：GLB 加载完成、存在 3 个网格、点击旋转后计数从 0 变为 1、模型挂接到场景。
- 修改源 GLB 后工程版本改变，后续运行返回 `ASSET_IMPORT_STALE`；验证结束恢复源文件。

本地完整结果：[result.json](../../.validation/creation-sources-pipeline-20261103/result.json)。报告保存工程路径及前后截图。

这项真实回归覆盖现有参数化建模与文件依赖链路，没有执行真实 GUI 场景编辑、取消或并发操作；实时生命周期的这些分支本次由前述合成适配器验证。手动 GUI 编辑、其他客户端、Blender 内部延后修改及多个若境服务进程之间的协调仍在当前追踪范围之外。

`git diff --check` 退出 0。`.validation` 下的隔离工程和运行记录不属于分发内容。
