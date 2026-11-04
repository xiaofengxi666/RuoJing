# Blender GUI 场景观察与 Web 链路验证 · 2026-11-03

本次在[创作动作契约](../creation-actions.md)中接入真实 Blender 场景事件观察。GUI 修改会更新来源版本，使旧导出、导入和 QA 证据失效；重新观察、导出和导入后，可以继续引擎运行与 Web 验证。

## 自动化回归

在 `core/` 执行：

```text
python -m pytest tests/test_scene_observer.py tests/test_creation_sources.py tests/test_creation_actions.py tests/test_runtime_snapshots.py tests/test_agent.py tests/test_tool_timeout.py tests/test_background_jobs.py tests/test_modeling.py tests/test_acceptance.py tests/test_visual_review.py::test_blender_viewport_persists_camera_and_images tests/test_blender_rt.py::test_export_tool_registers_glb_asset tests/test_blender_rt.py::test_tool_failure_tells_agent_to_fall_back tests/test_blender_rt.py::test_channel_is_off_by_default_and_hidden_from_the_modeler tests/test_blender_gui.py -q -p no:cacheprovider --basetemp=.validation-scene-observer-final
```

最终结果：**170 passed，44.87 秒**，没有 deselected。有 1 条 Starlette/httpx 接口弃用提示，没有失败。该数量是最终一次完整回归的结果，不累加开发过程中的重复执行。

新增场景观察测试使用明确的合成适配器，覆盖：

- GUI 修改、撤销/重做、场景切换、文件代际和观察器会话变化。
- 后台观察使旧依赖失效，无需 Agent 再发起工具调用。
- 捕获期间发生变化时，不发布当前有效产物；视觉分析结束后再次核对版本。
- 观察过期、服务重启和协议缺失不能沿用旧观察；项目概览仍可读取。
- 写入后观察失败或取消会持久化未知状态，普通轮询不能清除失败写入。
- 编辑模式阻止导出；未导入或已删除的模型不约束无关引擎检查。
- 原有动作契约、Agent、超时、后台任务、建模、导入和验收行为回归。

此回归包含实际浏览器检查；其中场景生命周期分支使用合成适配器。真实 Blender GUI 事件另由下面的隔离集成脚本验证。

## 真实 GUI → GLB → Web

在 `core/` 执行：

```text
python scripts/verify_live_scene.py --output ../.validation/live-scene-pipeline-20261103-d --blender D:/Blender5/blender.exe
```

最终代码上的结果为 **`ok: true`、`observe_only: false`**，进程退出 0。使用本机 Blender GUI、Node 后端和 Microsoft Edge；创建独立工程 `prj_1a718774e27b`、临时端口和运行目录。脚本只关闭自己创建的进程，不操作用户已有 Blender 窗口。

脚本在 Blender 主线程计时器中调用实际编辑器操作，这些操作发生在 Bridge 命令区间之外。它验证真实 GUI 场景、事件回调、截图和导出，并未模拟物理人工鼠标输入。浏览器通过真实 GLB 加载和点击交互检查结果，没有调用模型或付费服务。视觉回复使用明确标记的测试适配器，内容为“已取得真实 GUI 截图；未进行视觉语义评审，不代表模型质量通过”。

生产默认轮询间隔为 2 秒；本次隔离脚本设为 0.25 秒以缩短等待。实际观察有效期仍按服务的 10 秒规则处理。

| 检查 | 最终结果 |
| --- | --- |
| 只读观察、截图与重复导出 | `readonly_stable: true`，不因自身操作改变来源 |
| GUI 修改 | 事件版本从 0 变为 1；旧 GLB 字节保持不变，旧证据仍正确失效 |
| 再次导入旧导出 | 返回 `SCENE_EXPORT_STALE` |
| 使用旧导入运行或提交 QA | 返回 `ASSET_IMPORT_STALE` |
| 撤销与重做 | `scale_x` 分别为 1.0 和 1.5，事件版本继续递增 |
| 切换场景再返回 | 场景身份从 `34` 到 `149` 再到 `34`，均检测到变化 |
| 重新观察、导出、导入 | 成功生成新来源绑定；引擎校验、运行、试玩和 QA 提交通过 |
| 取消与恢复 | 未恢复前导出返回 `SCENE_STATE_UNKNOWN`；重新观察后 `cancel_recovered: true` |
| 文件重载 | `file_generation` 从 1 变为 2，识别为新的文件代际 |
| 实际重启 Blender | `session` 改变，旧来源不再被当作当前会话 |

修改前后各完成 **5 项浏览器断言**：GLB 加载完成、存在真实网格、模型实际宽度、点击后旋转计数从 0 变为 1、模型挂接到场景。修改前未旋转时的宽度为 **2**；重新导入后为 **3**。尺寸断言在旋转前执行，避免将旋转导致的世界坐标包围盒变化当作模型编辑结果。截图中可见实际模型。

本地证据：

- [完整结果](../../.validation/live-scene-pipeline-20261103-d/result.json)
- [修改后的 Blender GUI 截图](../../.validation/live-scene-pipeline-20261103-d/state/projects/prj_1a718774e27b/runtime/visual/blender_aa1e0addae85487f8036329f09970f6a/viewport.png)
- [GUI 截图及合成视觉回复记录](../../.validation/live-scene-pipeline-20261103-d/state/projects/prj_1a718774e27b/runtime/visual/blender_aa1e0addae85487f8036329f09970f6a/report.json)
- [修改前 Web 截图](../../.validation/live-scene-pipeline-20261103-d/state/projects/prj_1a718774e27b/runtime/playtests/pt_cb5f49cab0a6467f8b45df9dc9caa0ac/frame-00.png)
- [重新导入后的 Web 截图](../../.validation/live-scene-pipeline-20261103-d/state/projects/prj_1a718774e27b/runtime/playtests/pt_af6444d26849480f883af97fc05ace8c/frame-00.png)
- [重新导入后的试玩报告](../../.validation/live-scene-pipeline-20261103-d/state/projects/prj_1a718774e27b/runtime/playtests/pt_af6444d26849480f883af97fc05ace8c/report.json)

## 后端空闲状态回归

在仓库根目录执行：

```text
node core/scripts/verify_blender_idle.mjs .validation/scene-observer-health-20261103
```

结果为 `ok: true`，退出 0。6 项检查通过：忙碌不能判为空闲、必须经过静默期、静默后确认空闲、不登记 UI watcher、健康轮询不访问 addon、不捕获或修改场景。该探针使用真实 Node HTTP 路由和合成在途计数，未连接真实 Blender；这里的“不访问 addon”仅指 `/health` 轮询，`/scene/state` 会读取真实插件版本。

本地结果：[空闲状态报告](../../.validation/scene-observer-health-20261103/result.json)。

## 覆盖范围与运行要求

现有 Blender 会话需要加载新版 Bridge 插件并重新连接，实时后端也需要更新和重启。旧协议无法通过严格的场景版本校验，不会自动降级为只检查健康状态。

本次建立的是事件版本，覆盖 GUI/依赖图事件、撤销/重做、场景切换、文件重载、观察器会话变化和若境自己的操作日志。其他 Bridge 客户端在命令抑制区间内的同步修改、没有触发相应事件的外部文件修改仍不保证发现；多个若境服务进程之间尚无统一操作互斥。活跃实时依赖离线或观察过期时仍为未知，尚无冻结成离线来源的入口。

本次真实验证证明隔离模型的修改、来源失效和 Web 加载交互链路成立，不代表人工建模验收、视觉质量评审或完整游戏玩法通过。`.validation` 中的工程、日志和截图是本地运行产物，不属于分发内容。
