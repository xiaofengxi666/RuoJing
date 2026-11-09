# 游戏生成 API 成本排查与改进

记录日期：2026-11-05。对照仓库：`E:\BaiduNetdiskDownload\deepseek-harness-master`。用户确认与 Trae、DeepSeek Harness 对比时，模型、服务商和任务基本一致；这里分析的是实际 API 扣费，不能只比较界面显示的总 token。

## 已有运行证据

样本：`prj_69927d40e76b / run_953fad572cf8`，北京时间 2026-10-21。本机记录位于 `%APPDATA%\若境\projects\prj_69927d40e76b\runs\run_953fad572cf8.json`。

- 模型调用 130 次，输入 5,446,946 token，输出 169,609 token。
- 已报告缓存命中 4,772,864 token，占输入约 87.6%。因此不能把问题简单归因于“没有启用缓存”。
- 首次实现 27 次、修复 48 次、单文件打包 49 次、重规划与总结 6 次。修复和打包占约 74.6% 的调用次数；这个比例不是费用占比。
- 打包阶段读取文件 32 次、编辑 `index.html` 18 次，包含让模型搬运已有代码的机械工作。
- 4 次 `edit_file` 调用缺少 `old`，其 `new` 合计 38,220 字符，生成后才被拒绝。3 次输出截断合计消耗 34,816 输出 token。
- 该轮最终未完成，独立试玩/QA 尚未执行。这笔成本没有换来完整验收结果。

当前证据支持优先减少无效调用、手工打包与返工。尚无同条件的 Trae/DeepSeek Harness 完整账单对照，不能据此宣称整个差额来自某一项机制。

## 已落地改动

| 改动 | 行为与目的 | 位置 |
| --- | --- | --- |
| 编辑参数只有一种对模型公开的格式 | `path`、非空 `edits:[{old,new}]` 为必填；历史顶层 `old/new` 调用继续兼容，降低生成长代码后才发现参数缺失的概率 | `core/ruojing/tools/builtin.py` |
| 默认小范围读取 | `read_file` 从默认 800 行改为 200 行，仍可显式分页或调整 `limit`；指南说明写入/编辑成功已登记版本，不必为登记版本全文回读 | `builtin.py`、`tool-guides.json` |
| 按工具跟踪重复错误 | 同一工具的同类错误在最近 12 个模型步骤内出现 3 次时提醒，第 4 次停止。成功读取其他工具不会清空错误；同一工具成功、用户追加要求按各自规则重置；恢复运行保留计数 | `core/ruojing/runtime/agent.py` |
| 停止后的错误不再自动重规划 | `stalled_tool_errors`、`repeated_tool_errors` 保留已有产物并结束自动补救，避免换一个任务继续重复相同失败 | `core/ruojing/runtime/team.py` |
| 本地单文件打包 | 新增 `bundle_web_game`，用 esbuild 编译模块、CSS 和静态资源，默认输出 `standalone.html`；返回路径和短回执，避免让模型复制库源码 | `core/ruojing/engines/web_bundle.py`、`engines/scripts/web_bundle.cjs`、`tools/web_bundle.py` |
| 直接试玩打包产物 | `play_game` 新增 `entry` 和 `standalone`。开启后只提供该 HTML 文件，其他工程文件不能掩盖缺失依赖；旧场景的默认行为及身份比较保持兼容 | `core/ruojing/playtesting.py` |
| 条件允许时复用摘要前缀 | 摘要与任务使用相同模型路由、原始历史前缀连同工具定义能放入现有输入预算时，复用它们，只追加摘要指令。跨模型或超预算时继续使用有界 JSON 投影 | `core/ruojing/runtime/context.py`、`runtime/agent.py` |

摘要仍限制输出、时长和调用次数，模型返回的工具调用不会执行。`agent.compacted.summary_input` 记录 `original_prefix`、`projected` 或 `none`，可用于后续对账。复用请求前缀提供缓存命中机会，最终仍取决于服务商缓存、有效期和请求转换；没有保证每次命中。

## DeepSeek Harness 对照结论

| 参考机制 | 本项目的处理 |
| --- | --- |
| `compaction-basic/src/summarizer.ts` 复用会话消息、系统提示和工具定义 | 已加入上述有界前缀路径，保留独立摘要模型的配置能力 |
| `compaction-tool-result-pruner` 达到压力后才无模型裁剪，默认阈值 8192 字符、保留头部 4096 与尾部 1024 | 若境已有 prune/offload/summary 分层及原文归档，本次继续复用，没有为了减少单次输入而盲目频繁压缩 |
| `repeat-tool-reminder` 在 3/5/8 次相同调用时提醒，排除的记账工具不打断计数 | 若境已有基础提醒；本次补充跨读取步骤的失败止损。记账调用排除可后续单独评估 |
| `tool-fs` 使用明确编辑参数、短回执和稳定错误 | 收敛编辑 schema、保持成功回执简短，新增打包工具也不把产物全文送回模型 |
| `tool-fs` 默认读取 2000 行、最多 51200 字节、单行最多 2000 字符 | 它并不是靠更小的默认行数省 token。若境的 200 行是针对本项目长文件反复读取的选择，需要结合调用次数评估 |
| 文件观察/版本策略为可组合功能，默认组合可不启用 | 保留若境现有版本冲突保护；已有成功写入会更新观察版本，优化方向是减少多余读取 |

`agent.context_budget` 是字符预算，不能直接当作 token 窗口比较。本次没有降低全局上下文预算或取消必要验收。

## 打包使用与限制

源码保持原生 ES Module。模块资源优先采用浏览器本来就支持的写法：

```js
const imageUrl = new URL('../assets/player.png', import.meta.url).href;
```

调用 `bundle_web_game(entry="index.html", output="standalone.html")` 后，以实际玩法步骤调用 `play_game(entry="standalone.html", standalone=true, ...)`。只有编译成功不能判定可玩。

- 支持本地模块、多个入口共享模块、本地 Three.js importmap、CSS、HTML 图片等静态资源，以及上述固定资源 URL；保留许可文本。
- 使用不可变文件快照编译，发布前检查参与文件与输出版本，避免并发改动造成覆盖；上限为 1000 个文件、40 MB。
- 运行时不下载依赖，不执行项目构建脚本。桌面暂存流程携带固定版本的 esbuild、对应平台二进制和 Babel parser；源码版使用 `web` 依赖。
- 计算式动态 import、带 scopes 的 importmap、srcset、async 模块入口和 async/defer 传统脚本等明确报错。普通字符串资源路径需要改为可识别的静态引用。
- 这不是通用站点打包器。复杂模板资源、动态拼接路径和多层资产依赖仍需专项支持。JSON/GLB 等若通过 fetch/XHR 读取内嵌 data URL，还受页面原有 CSP 限制，未纳入本次浏览器验证的支持范围。

安装版需要重新构建并安装后生效。本次没有构建或部署安装包，也没有修改历史运行、真实游戏或 API 配置。

## 验证与未解决项

- 成本优化、编译器、上下文、Agent 回归组：85 项通过，沿用既有测试筛选范围。
- 预算、Harness、运行设置、工具快照、普通编辑/补丁兼容组：59 项通过、1 项失败。
- 真实 Edge 浏览器：1 项通过。独立目录只有打包 HTML，验证模块加载、传统初始化脚本、CSS、图片解码与点击后的状态变化；使用新的 `entry`、`standalone` 参数。
- JS 语法检查通过；本机依赖确认 `esbuild@0.25.12`、`@babel/parser@7.29.9`。工具 schema 与工程师系统提示快照已更新并审阅。

剩余失败是 `test_harness.py::test_concurrent_variants_keep_prompts_roles_and_guides_isolated`：工作区已有的子 Agent 功能在 `Agent.run` 中追加委派指导，而该测试直接拿 `Team._system` 的结果比较。两次运行已完成，失败发生在提示词全文断言。该附加逻辑和对应测试本次未修改；应另行统一“基础 Harness 提示”与“运行时追加提示”的测试契约。

以上使用 FakeModel、本地编译器与浏览器，没有发出付费模型请求，也没有做付费 A/B。不能据此报告实际费用下降百分比。

## 后续优先级

1. **做同条件账单对照**：固定需求、工程模板、制作质量和模型路由，分别统计实现、修复、打包、试玩、重规划、摘要的请求数、未缓存输入、缓存输入、输出、重试和实际费用。首次运行与缓存预热后的运行分开比较。
2. **按失败类型收紧返工**：参数错误、依赖未配置、版本冲突分别采用恢复路径。保留必要验收，避免把同一工程问题交给新任务从头探索；通过运行数据设定阶段预算。
3. **评估上下文策略的净收益**：同时看摘要成本、缓存损失和后续重复读取，不能只看压缩后的字符数。现有归档和按需工具已覆盖的能力不必重写。
4. **逐步扩大打包支持范围**：以实际游戏失败样本决定要支持的资源模式；为具体产物补充独立试玩，避免再次退回模型搬运源码。
