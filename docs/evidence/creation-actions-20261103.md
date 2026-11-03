# 创作动作契约首期验证 · 2026-11-03

实现范围见 [建模与游戏制作动作契约](../creation-actions.md)。本记录仅说明本次代码与隔离工程的验证结果。

## 自动化回归

从 `core/` 执行以下三组检查，合计覆盖 104 个不同用例；第二组包含第一组已经执行的 14 个用例及新增的契约词表校验用例，不能重复相加。

| 检查 | 结果 |
| --- | --- |
| `test_creation_actions.py test_modeling.py test_acceptance.py test_runtime_snapshots.py test_agent.py test_tool_timeout.py test_background_jobs.py -k 'not real_browser_replays'` | 102 passed，1 deselected |
| 最终 `test_creation_actions.py` | 15 passed |
| `test_acceptance.py::test_real_browser_replays_original_steps_detects_regression_and_passes_repair` | 1 passed |

命令使用 `python -m pytest ... -q -p no:cacheprovider`，临时工程分别保存在 `core/.validation-creation-contracts-regression-b`、`core/.validation-creation-contracts-final` 和 `core/.validation-creation-contracts-browser`。

覆盖动作能力过滤、调用时复核、结果结构、未知前置条件、源文件与导入副本变化、并发导入、磁盘写入中断、恢复后幂等导入、检查期间修改、旧 QA 证据失效，以及原有 Agent、后台任务、超时与验收行为。未修改原有测试的通过条件或快照基线。

浏览器回归最初在受限环境中遇到 Edge GPU 进程启动失败，未把该次失败计为通过。在获准的正常本机进程环境中重跑后通过，未关闭浏览器自身的隔离机制。

## 真实 Blender → GLB → Web

验证命令：

```text
python scripts/verify_creation_pipeline.py --output ../.validation/creation-pipeline-20261103-c
```

使用本机 `D:/Blender5/blender.exe` 和 Microsoft Edge；不调用语言模型或付费生成服务。

- 参数化建模生成真实宝箱 GLB，几何检查通过。
- `import_asset` 建立实际复制字节的来源记录。
- 工程校验与浏览器冒烟运行通过。
- 浏览器从 GLB 加载到 3 个网格，模型加入实际 three.js 场景。
- 点击“旋转宝箱”后交互计数由 0 变为 1，并保存前后截图。
- 固定的 4 项浏览器断言全部通过。
- 修改源 GLB 后工程版本改变，后续运行返回 `ASSET_IMPORT_STALE`；验证结束恢复源文件。

本地完整结果：[result.json](../../.validation/creation-pipeline-20261103-c/result.json)。截图及工程路径记录在该文件中；这些 `.validation` 产物不作为分发内容。

此次证据证明加载、交互和失效机制有效，不证明通用建模质量、复杂游戏玩法或 Blender 未保存场景的实时跟踪能力。首期范围仍是导出文件及其导入依赖。
