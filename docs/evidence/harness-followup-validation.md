# Harness 后续能力验收 · 2026-10-25

本轮验证 Web 基准扩充、失败观察归纳、未启用候选的创建与现有评测流程兼容性。未发起付费模型调用、未发布技能、未构建桌面安装包。离线测试和判定器自检不能替代真实模型效果对照。

## 环境与自动检查

- Windows，Python 3.12.8，Node.js v24.14.1。
- Chromium 驱动使用本机 Microsoft Edge 156.0.4314.42，独立配置目录。
- 后端相关回归 **117 passed**；只有一项现有 Starlette/httpx 弃用提示。
- 前端 `npm --prefix web test`：**105 passed**。
- 前端 `npm --prefix web run build`：TypeScript 与 Vite 生产构建通过。
- 默认 `python -m ruojing.harness_check validate`：通过；保留 producer 正文引用其他角色工具的一项人工复核告警。

后端回归命令，在 `core` 执行：

```powershell
python -m pytest -q tests/test_failure_patterns.py tests/test_benchmark.py tests/test_harness_benchmark.py tests/test_skill_evolution.py tests/test_skill_distill_usage.py tests/test_harness.py tests/test_runtime_snapshots.py tests/test_cassette.py tests/test_failure_evidence.py tests/test_workspace_runtime.py
```

涵盖项目隔离、历史失败去重、同时间运行排序稳定性、数量上限、来源冻结、摘要过期冲突、幂等创建、API/CLI、候选不激活、五题 A/B 计划分母，以及既有快照、回放和工作空间行为。CI 已加入失败归纳的后端用例；本轮没有执行完整后端测试集或远端 CI。

## 六题真实浏览器自检

在 `core` 执行：

```powershell
python -B scripts/benchmark_web.py --mode self-check --output ../.validation/harness-expanded-20261025-02
```

退出码为 0，六题的 `expected_result_verified` 均为 true。报告：[完整 JSON](../../.validation/harness-expanded-20261025-02/report.json)、[概要](../../.validation/harness-expanded-20261025-02/report.md)。

套件为 `web-grid-v1` 内容版本 3，SHA-256：`5cde58c0075354603ea74de5f8b7c272062b23eeea0c99a6f4ef53960437a8e4`。

| 用例 | 主夹具检查数 | 主夹具失败数 | 附加对照 | 是否符合预期 |
| --- | ---: | ---: | --- | --- |
| create-grid | 40 | 0 | — | 是 |
| add-pause | 66 | 0 | — | 是 |
| fix-restart | 40 | 6 | 正常夹具 40 项全部通过 | 是 |
| fix-mobile-layout | 40 | 2 | 正常夹具 40 项全部通过 | 是 |
| extend-input-module | 64 | 0 | 缺少 WASD 的夹具仅 WASD 场景 12 项失败 | 是 |
| add-shield-hazard | 72 | 0 | — | 是 |

重开缺陷的失败项为桌面/手机清零断言及各场景综合状态。手机缺陷仅命中 `mobile/core/layout` 与 `mobile/core/touch-targets`，既有玩法和桌面布局保持通过。模块正样例支持真实 WASD 输入、菜单/胜负冻结与重开，主模块逐字节保持不变；负样例继续通过方向键和触屏核心场景。

首次自检保留在 `.validation/harness-expanded-20261025-01/`，退出码为 1：手机夹具只检出了按钮尺寸，未检出布局溢出。观测显示 Chromium 把 `innerWidth` 扩大为 441，原来仅比较 `scrollWidth` 与 `innerWidth` 会漏检。修复后同时核对预定的 390px 宽度，并用预定视口限制首屏控件；新增对应单元回归。未修改或覆盖首次失败结果。

## 真实界面候选流程

在仓库根目录执行（先构建 `web`）：

```powershell
node core/scripts/verify_failure_candidates.mjs
```

脚本可通过 `RUOJING_PYTHON` 指定 Python，通过首个参数或 `RUOJING_BROWSER` 指定 Chromium。启动独立 Core、数据目录和浏览器，仅写入明确标识的合成失败运行，不使用真实项目数据，不启动模型评测。

实测结果位于 [UI 验收 JSON](../../.validation/failure-candidates-1792935066306/report.json) 和 [界面截图](../../.validation/failure-candidates-1792935066306/failure-candidates.png)：

1. 工作空间读取合成失败来源，另一个项目不出现这些记录。
2. 点击后出现 `draft` 候选，展示一道开发题、四道留出题以及默认最多 120 次模型请求；当前技能列表仍为空。
3. 重复点击返回同一个候选，保留原来源快照，原始错误未拼入方法正文。
4. 新记录使证据摘要变化时，界面显示冲突；刷新后出现新观察，已有候选不改变。
5. 无浏览器脚本异常或 console error；没有发起评测，也没有发布。

## 当前范围

失败类别是基于历史记录的观察假设，固定方法模板还未证明有效。评测仅覆盖小型 Web 游戏；模块约束任务不等于已验证真实多 Agent 交接。工具操作指南版本化、统一生命周期 Hook、针对性专家互评和跨项目自动经验库尚未实现。
