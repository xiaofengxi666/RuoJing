# 运行设置与对照实验收尾核对

核对日期：2026-11-15；起始源码：`45338d3`。本次范围是设置分组浏览器验收、已有提交核对、历史实验核对。

| 原待办 | 本次核对结果 |
| --- | --- |
| 设置分组只有构建结果 | 已补真实 Edge 验收，5 组检查全部通过，桌面与 390px 窄屏、浅色与深色均无横向溢出，页面与控制台错误均为 0 |
| 改动尚未提交 | 原会话续跑、自动直出、设置分组与配对基准已在 `a9dfa58` 提交；限流暂停、截断恢复和运行内授权已在 `ee6da04` 提交；本次开始时没有已跟踪文件的未提交修改 |
| 付费对照未跑 | 已有两项开关的 30 条历史试验记录，但四份报告的 `settings_comparison.complete` 均为 `false`，不足以判断开关的净收益；本次只核对记录，没有新增付费请求 |

## 浏览器验收

新增 `core/scripts/verify_runtime_settings_ui.mjs`，复用 `serve_runtime_acceptance.py` 的隔离存储与拒绝模型调用的夹具，通过真实后端运行当前生产构建。

- 核对 Agent 运行页的五个分组及两项实验开关的关闭默认值。
- 修改自动直出、原会话续跑次数、整轮预算、限流重试和另一分类下的截断后输出上限，统一保存后检查后端及刷新后的界面。
- 验证限流重试为 0、截断后输出上限为 0 可以保存并在刷新后保留。
- 恢复 Agent 页默认值必须再保存才生效；同时恢复相关重试配置，并保留大语言模型页的输出上限。
- 使用实际备份导出、文件导入、预览和保存流程，恢复两项开关及恢复参数。

[机器结果](runtime-experiments-browser-result.json)；截图：[桌面浅色](runtime-experiments-settings-desktop.png)、[窄屏浅色](runtime-experiments-settings-mobile.png)、[桌面深色](runtime-experiments-settings-desktop-dark.png)、[窄屏深色](runtime-experiments-settings-mobile-dark.png)。四张截图也已人工查看。

前端设置测试 **19 通过**，后端设置契约、运行设置及基准测试 **36 通过**，TypeScript 与生产构建通过。未重跑全量后端或重建桌面安装包。

在仓库根目录复现前端及浏览器检查：

```powershell
npm --prefix web run test:settings
npm --prefix web run build
$env:RUOJING_BROWSER = 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
node core/scripts/verify_runtime_settings_ui.mjs
```

浏览器脚本默认使用 PATH 中的 Python，可用 `RUOJING_PYTHON` 指定安装了 Core 依赖的解释器。本机沙箱内 CDP 在 `Runtime.enable` 超时；同一脚本在沙箱外通过，使用独立数据目录与本机临时端口。

后端检查在 `core` 目录执行，使用短临时目录并关闭 pytest 缓存：

```powershell
python -B -m pytest -q tests/test_settings_contract.py tests/test_runtime_settings.py tests/test_benchmark.py --basetemp=E:\2\RuoJing-main\.test-tmp-rset -p no:cacheprovider
```

## 已有提交

| 提交 | 与收尾有关的内容 |
| --- | --- |
| `ee6da04` | 限流暂停、截断恢复、运行内授权及设置兼容 |
| `a9dfa58` | 两项默认关闭的实验开关、设置分组、预算受限的配对对照入口 |
| `31eb53d`、`12d832e` | 首次实验暴露的视觉响应与局部修改问题修复 |
| `6935467` | 第三轮真实对照记录 |
| `df7c55a` | 配对任务规范依赖校验、行为断言与浏览器运行错误分开统计 |

本次没有重新应用这些旧改动。[原实现与历次实测说明](../token-efficiency.md#2026-11-14-原会话续跑与自动直出改为可对照的开关)保留各轮的条件与限制。

## 历史实验

已读取本机 `.validation/` 中的四份原始 `report.json`，并保存[去除连接信息的核对摘要与文件哈希](runtime-experiments-audit.json)。原始模型生成内容仍留在本机。

| 实验 | 记录数 | 每次累计 Token 上限 | 基线／候选完成交付 | 对照有效性 |
| --- | ---: | ---: | --- | --- |
| 原会话续跑 | 12 | 250,000 | 0／0 | 全部预算暂停；候选实际续跑次数为 0，没有触及待比较的分支 |
| 自动直出第一轮 | 6 | 600,000 | 0／0 | 全部预算暂停，无法比较完整交付 |
| 自动直出第二轮 | 6 | 600,000 | 0／0 | 视觉调用暴露问题，全部预算暂停 |
| 自动直出第三轮 | 6 | 600,000 | 0／1 | 四次预算暂停、一次等待澄清；护盾题缺少规范，仍不能据此判断改善 |

四份报告的试验记录均齐全（`recorded_complete=true`），但执行器结束不代表所有任务完成，也不代表配对条件足以得出结论。历史报告使用 schema 2，早于后续的规范依赖保护，不能当作当前版本的完整验收。

模型均为 `deepseek-flash`，历史费用未配置单价，保持未知。两项实验开关仍默认关闭。本次没有当前测试连接，也没有新的付费预算；[文档中的三题、两次重复、每次 150 万 Token 示例](../web-benchmark.md#运行开关配对对照)与以上历史条件不同，尚不能标记为已经完成。后续若重跑，需要明确 `RJ_TEST_URL`、`RJ_TEST_MODEL`、`RJ_TEST_KEY` 和总预算，并单独记录新结果。
