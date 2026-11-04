# 工作室运行时适配验证

日期：2026-11-03。本轮将按需上下文和交接契约落实到后端运行时，不要求用户先启用工作室技能包。

## 结果

- 138 项离线相关测试通过：技能目录、资料加载、Library、专家调度、Harness、画布、验收与运行时快照。
- 1 项真实 Edge 回归通过：原步骤重放、检测重开行为回归，以及修复后复验。使用隔离游戏夹具，不调用模型。
- 新增 6 项运行时测试，覆盖专业目录容量、任务排序与精简、节点技能选择传入实际 Agent 请求、严重问题优先交接、历史／缺版本证据、交接不修改任务状态。
- 提示词快照仅更新与本次交接说明对应的一行，审阅后通过原快照测试。

## 上下文量对比

[原始 JSON](studio-context-benchmark.json)由 `core/scripts/benchmark_studio_context.py` 生成，不修改用户启用状态。

| 场景 | 改前字符 | 改后字符 | 减少 | 可用 id |
| --- | --- | --- | --- | --- |
| 内存中启用所有适用于 Web 工程师的内置包技能，30 条 | 2686 | 1561 | 41.9% | 全部保留 |
| 60 条长简介的隔离合成目录 | 19625 | 3901 | 80.1% | 全部保留 |
| 长背景说明、20 条轻微问题和末尾 1 条严重问题的隔离交接报告 | 3000 | 931 | 不作为统一压缩率 | 改前截断遗漏严重问题；改后保留并标明其余未展开数量 |

目录容量仍为每次运行最多 60 条。超过上限时按适用专业轮流挑选，每位专家启动时再按自身任务排序。每份目录前 8 条展示完整简介，其余保留名称和 id；`use_skill` 的加载范围与正文预算未扩大。画布节点明确选择时，展示目录与其加载目录一致，常驻规则保留。

交接事实只帮助下游判断，不替代真实验收。缺失文件、未评估、历史版本、未匹配当前验收清单和未展开问题均可见。无报告或工程检查的交接不做整工程版本扫描。

## 复核

仓库根目录运行：

```powershell
python -X utf8 -m pytest core/tests/test_studio_runtime.py core/tests/test_skillpacks.py core/tests/test_library.py core/tests/test_team.py core/tests/test_harness.py core/tests/test_harness_extensions.py core/tests/test_canvas.py core/tests/test_acceptance.py core/tests/test_runtime_snapshots.py -k 'not real_browser_replays_original_steps' -q -p no:cacheprovider --basetemp=.validation/studio-runtime-offline-final
python -X utf8 -m pytest core/tests/test_acceptance.py::test_real_browser_replays_original_steps_detects_regression_and_passes_repair -q -p no:cacheprovider --basetemp=.validation/studio-runtime-browser
python -X utf8 core/scripts/benchmark_studio_context.py
```

真实浏览器测试在沙箱内因 `Page.enable` 调试连接中断失败，在批准的沙箱外隔离进程中通过。离线测试出现 1 条既有 Starlette/httpx 弃用警告，不影响结果。

未进行付费模型 A/B、真实游戏生成质量评测或桌面安装包重建。字符量仅衡量目录文本，不等同于整体 Token、调用费用、运行时间或生成质量。
