# 试玩与生成恢复优化验证

日期：2026-10-24。代码和本机回归已完成；真实模型分段恢复验证受 API 鉴权失败阻碍，不能记为通过。本记录对应功能验证；后续 0.3.1 的本地打包与回归结果见 [版本验证记录](release-0.3.1.md)，尚未公开发布。

## 实现范围

| 项目 | 状态与边界 |
| --- | --- |
| 两项 P0 | 第二次长度截断后的分段引导、失败日志透传已实现；真实服务恢复效果仍待验证 |
| 探针预检 | 初始化后、输入前检查，仅针对 state 断言；DOM 文字场景不强制要求探针 |
| 未完成与调试残留 | 约定 PART 注释阻止 Web 校验和发布包导出；TODO/console.log/debugger/__dbg 只提示位置 |
| 场景资产 | CLI 导出、加载、跨版本重放；每次生成新报告，不继承旧通过结论，不导入 Agent 验收证据 |
| 性能 | 隔离上下文帧间隔及 CDP 指标；有界、单独计时、诊断失败不改变玩法判定；固定条件下比较差值 |
| 临时目录 | 记录每次清理结果、残留大小与错误；只读盘点，不自动删除历史目录 |
| 浏览器复用 | 完成收益与隔离实测；生产仍每场景独立进程，尚未加入浏览器池 |

## 浏览器复用实测

脚本：[benchmark_browser_reuse.py](../../core/scripts/benchmark_browser_reuse.py)。完整数值：[browser-reuse-20261024.json](browser-reuse-20261024.json)。

```powershell
cd core
python scripts/benchmark_browser_reuse.py --output ../.validation/browser-reuse-20261024 --rounds 4 --cases 4
```

输出目录必须不存在。Windows 11 / Edge `156.0.4314.42`，4 轮，每轮每种模式 4 个场景，共 32 场景。每轮交替执行顺序；两种模式使用相同浏览器参数、本地来源限制、1440×900 视口、真实按钮输入、断言及截图。共享模式计入首次启动和最终清理；两种模式每场景都新建 context、页面和日志采集器。这里只使用合成短场景，未测真实复杂游戏、并发或长时运行。

| 轮次 | 独立进程批次（秒） | 共享进程批次（秒） |
| --- | ---: | ---: |
| 1 | 5.6903 | 3.0137 |
| 2 | 5.6596 | 3.1588 |
| 3 | 5.5648 | 3.0430 |
| 4 | 5.5353 | 3.0791 |
| 中位数 | 5.6122 | 3.0611 |

中位批次减少 **2.5511 秒（45.46%）**。本次启动阶段中位数为 0.4229 秒；不能外推成所有机器的固定收益。32 个场景的 localStorage、sessionStorage、cookie、页面变量和日志隔离检查均通过；同一模块路径每次更新版本后都读到了新内容。20 次浏览器生命周期的临时配置目录全部清理成功。

结论：独立 context 的进程复用具有可测收益，值得进一步实现；不能声称“复用必然污染 changed 基准、模块版本或错误归属”。本轮没有启用生产浏览器池，因为共享进程崩溃、取消、并发调度及复杂场景的故障恢复尚未验证。故障域问题不会被 context 隔离消除。

## 临时目录只读盘点

回归完成后的盘点匹配到 **51 个** `ruojing-play-*` 目录，成功统计到 **712,280,364 字节（约 679.3 MiB）**；3 个目录有权限访问错误，因此总量不完整。未触及 200 个目录的显示上限。目录修改时间距盘点约 1.7～13.1 天，但修改时间不能证明进程已经退出。

这证实本机存在匹配的历史目录；尚未确认每个目录的进程归属和可删除性。未执行删除。原始本地盘点在忽略目录 `.validation/profile-inventory-20261024.json`，后续可用 `python -m ruojing.playtest_cli profiles` 重复盘点。

## 真实模型恢复验证

脚本：[validate_multipart_recovery.py](../../core/scripts/validate_multipart_recovery.py)。只发送合成任务与文件工具协议，不发送现有项目内容；凭据只在内存使用，不复制到隔离工作区或报告。

```powershell
cd core
python scripts/validate_multipart_recovery.py --settings "<桌面端设置文件路径>" --output ../.validation/multipart-live-new
```

设计上前两次真实 API 请求各限 32 输出 Token，后续各限 960，最多 12 次、9,664 输出 Token、240 秒，关闭请求重试。这是人为压低输出上限的恢复压力测试，不代表生产环境自然截断率。验收要求真实 `length`、截断批次未写入、使用分段编辑、80 条数据逐项准确、无 PART 标记及 Node 语法检查通过。

本机配置的 `deepseek-flash` 在首次请求返回 **HTTP 401 / authentication_error / API Key 无效**。补充脱敏错误记录后又作一次诊断请求，仍为 401；随后停止，没有收到可用于恢复测试的模型输出，也没有生成测试文件。两次尝试的本地记录位于 `.validation/multipart-live-20261024/` 和 `.validation/multipart-live-20261024-diagnostic/`。

状态：**阻塞，未通过**。更新桌面端有效模型凭据后可用新输出目录重跑；无需将密钥写入文档或聊天。不能用脚本化模型回归替代这个真实服务结论。

## 自动化检查

已覆盖：标记与字符串示例区分、残留不阻断导出、失败日志和超时保留、初始化后的探针预检、场景资产校验及拒绝覆盖、源码摘要与存储层一致、跨版本重放重新发现错误、运行中源码变更失效、固定环境性能比较、有界采样及不支持时降级、取消时保留日志与清理、诊断超时不占用玩法预算、清理失败和只读盘点。

回归命令：

```powershell
cd core
python -m pytest -q -rs tests/test_web_markers.py tests/test_playtest_diagnostics.py tests/test_playtest_assets.py tests/test_playtesting.py tests/test_acceptance.py tests/test_engines.py tests/test_qa_checks.py tests/test_runtime_budgets.py tests/test_runtime_snapshots.py tests/test_direct_workflow.py tests/test_visual_review.py tests/test_file_safety.py tests/test_web_quality.py
```

最终完整回归：**242 passed / 2 skipped / 1 warning，耗时 96.35 秒**。两项跳过来自当前环境缺少符号链接创建权限及 Godot 源码；已有 Starlette/httpx 弃用警告与本次改动无关。浏览器真实输入、跨版本失败重放、性能降级、取消和诊断独立计时测试均实际执行。
