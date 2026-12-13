# Harness v2：工具指南、生命周期 Hook 与定向互评

Harness v2 把工具操作说明、已注册的生命周期规则和专家互评策略纳入每次运行的冻结配置。入口仍是 [Harness CLI/API](harness.md)，无需更换 Agent 执行器。默认配置启用工具指南，Hook 列表为空，互评关闭；可在单独变体中逐项开启并评测。

## 代码边界与嵌入

`ruojing.harness` 放不依赖项目存储、游戏引擎或传输层的纯策略，目前包括记忆权重、影子对照和任务计量。它与读取版本化配置的 `ruojing.runtime.harness` 不同。`tests/test_harness_boundary.py` 检查纯策略仅依赖标准库和层内模块，并禁止原生运行时反向导入应用入口、HTTP 路由或 SDK。工程、试玩、存储与编排仍保留现有模块；这一步不引入跨进程服务或新安装包。

引擎指南的 `## 2D（Canvas 2D）` 与 `## 3D（three.js）` 两个渲染实现小节按需加载：Web 工程师只接收当前项目维度对应的小节，体验官不接收这两节。两者都保留通用规则和试玩观测协议。运行时组装和离线预算校验使用同一个过滤函数。自定义指南的验收要求应放在独立的通用或观测小节。

要从 Python 调用原生任务而不启动 HTTP 服务，见[嵌入式 SDK](embedded-sdk.md)。

## 配置与兼容

在仓库根目录执行：

```powershell
cd core
python -m ruojing.harness_check init ../storage/harnesses/reviewed --id reviewed
python -m ruojing.harness_check validate --directory ../storage/harnesses/reviewed
```

新导出的 `harness.json` 为 `version: 2`，除角色和引擎指南外，还包含 `tool-guides.json` 与 `lifecycle.json`。编辑完成后重新校验，再通过 `--harness-id reviewed` 提交任务，或用 `--compare-harness ../storage/harnesses/reviewed` 做评测。实际目录须对应目标 Core 的数据目录。

v1 目录和历史快照仍可读取，序列化不会补入 v2 字段，原内容校验和保持有效。需要升级旧变体时，先导出一个新的 v2 目录，再迁移其角色、引擎指南和校验上限；保留原目录作为基线。工具指南历史不进入运行快照，当前指南、Hook 和互评策略进入 `harness_sha`。修改目录不会改变已经提交的任务。

## 按工具维护操作指南

`tool-guides.json` 的结构如下，外层 `version` 是文件格式版本，内层是该工具的修订版本：

```json
{
  "version": 1,
  "guides": {
    "read_file": {
      "version": 1,
      "enabled": true,
      "instructions": "先定位相关文件与行段，读取当前版本后再修改；保留返回的版本信息。"
    }
  },
  "history": {}
}
```

指南追加到本次已获准工具的描述中，不改变参数 schema、工具实现或角色权限，也不会使未授权工具变得可用。静态预算校验包含指南增加的工具描述 Token。

保存、禁用和回退使用以下命令。正文文件使用 UTF-8，版本号按 `tool-history` 的实际结果填写：

```powershell
# 当前目录为 core；先准备 read-file-guide.txt 正文
python -m ruojing.harness_check tool-history ../storage/harnesses/reviewed read_file
python -m ruojing.harness_check tool-save ../storage/harnesses/reviewed read_file --file read-file-guide.txt --expected-version 1
python -m ruojing.harness_check tool-restore ../storage/harnesses/reviewed read_file --version 1 --expected-version 2
```

第一次保存产生 v2，示例中的回退产生内容来自 v1 的 v3，历史不会被抹去。新工具指南从 `--expected-version 0` 开始；保存时可加 `--disabled`。命令使用进程锁、原子文件替换与预期版本检查；发生版本冲突时先刷新，不能覆盖其他窗口刚保存的正文。直接手改 JSON 不会自动创建历史，日常修改应使用这些命令。

内置指南覆盖文件读取、检索与修改、引擎校验和运行、试玩、体验/QA 报告与协作笔记。它们是模型可参考的操作说明，不能替代运行时校验或实际验收。

## 生命周期 Hook

`lifecycle.json` 同时保存 Hook 列表和互评配置。例如：

```json
{
  "version": 1,
  "hooks": [
    {"id": "audit-start", "version": 1, "event": "run_start", "handler": "audit"},
    {
      "id": "validate-before-finish",
      "version": 1,
      "event": "before_finish",
      "handler": "require_validation",
      "roles": ["web_engineer", "godot_engineer", "engine_engineer"]
    },
    {"id": "tool-errors", "version": 1, "event": "after_tool", "handler": "tool_error_hint"}
  ],
  "peer_review": {"enabled": false, "max_reviews_per_round": 3, "policies": []}
}
```

| 事件 | 触发位置 | 可阻止后续操作 |
| --- | --- | --- |
| `run_start` / `run_end` | 团队运行开始 / 结束 | 仅开始 |
| `task_start` / `task_end` | 专家任务开始 / 结束 | 仅开始 |
| `before_model` / `after_model` | 模型请求前 / 后，含使用模型的工具 | 仅请求前 |
| `before_tool` / `after_tool` | 已提交工具调用前 / 后 | 仅调用前 |
| `before_finish` | 专家准备完成任务 | 是 |

内置默认配置（`core/ruojing/lifecycle.json`）启用一条 `engineer-validate-before-finish` 规则，覆盖单智能体（角色 `agent`）和各引擎工程师，`native_only` 为 `true`。

规则按数组顺序执行，`roles` 为空表示所有角色，`agent` 指单智能体模式；`tools` 仅用于工具前后事件，工具名必须已注册。每条规则有唯一 `id`、正整数 `version`、`enabled`、`options` 与 `timeout_seconds`；超时默认 2 秒，最大 10 秒。

| 内置处理器 | 支持事件 | 行为 |
| --- | --- | --- |
| `audit` | 所有事件 | 保存审计事件，继续执行 |
| `remind` | `task_start`、`before_model` | 将 `options.message` 加入任务提示 |
| `require_validation` | `before_finish` | 本任务修改工程但缺少当前版本的 `engine_validate` 通过证据时阻止完成。`options.native_only: true` 时只检查若境原生 Agent，Codex、Claude Code、DeepSeek Harness 等外部运行时在各自沙箱内校验，若境看不到其证据，因此跳过 |
| `tool_error_hint` | `after_tool` | 对不确定结果、参数或版本冲突给出状态核对提示 |

运行时代码可通过 `HookRegistry.register` 注册异步处理器，接收不可变 `HookEvent` 和经过 schema 验证的只读选项，返回 `HookDecision`：`continue`、`note` 或 `block`。配置只能选择已注册处理器，不能加载脚本。增加处理器属于代码变更，需要对应回归和新的运行时代码指纹。

前置事件的处理器失败或超时会阻止该操作；后置事件失败只记录提示，不能将已经发生的文件写入或请求伪装为未发生。第一个阻止决定终止本次 Hook 链。Hook 不授予权限，也不增加模型请求、Token 或任务步数预算。存在 Hook 时关闭工具推测性预执行，以确保 Hook 观察实际提交的调用。

完成检查被阻止后，Agent 可在原任务步数预算内纠正一次；仍不满足或预算不足则保留为未完成。最近的 Hook 提示随任务日志保存和恢复。`harness.hook` 事件记录规则版本、阶段、决定和说明；界面隐藏无动作的审计噪声，展示需要处理的提示。

## 按任务安排独立专家复核

将 `lifecycle.json` 的 `peer_review` 替换为下面的配置，可让架构师在网页工程师交接前复核源码：

```json
{
  "enabled": true,
  "max_reviews_per_round": 3,
  "policies": [
    {
      "id": "web-interface-review",
      "author_roles": ["web_engineer"],
      "reviewer_role": "architect",
      "engines": ["web"],
      "paths": [],
      "focus": "复核本任务改动的模块接口、状态转换与输入边界，核对必须保留的行为和文件；只报告当前源码可定位的问题。",
      "max_steps": 8
    }
  ]
}
```

`paths` 是工程内相对路径模式，空列表表示使用默认源码范围。策略可按作者角色、引擎、文件范围和关注点配置；复核者必须是不同的制作专家，不能是制作人、QA 或体验官。每条复核允许 2–20 步，每轮复核数允许 1–12；达到上限的遗漏会单独记录。

调度器将复核任务插入作者与下游任务之间，重复调度不会重复插入。复核者使用新会话，只能读取工程、列出/检索/阅读文件并调用 `report_peer_review`，不能写文件、构建或调用 MCP。这里的“独立”指角色、会话和证据归属独立，默认仍可能使用同一个模型，不能视为不同模型之间的独立判断。

必查范围绑定实际修改、要求交付的文本源码和之前尚未解决的问题。提交报告前必须读取当前文件版本、覆盖所需路径，也可读取其他工程文本补充上下文。问题必须引用已读取文件，提供行号时会检查其有效性；严重程度为 `minor`、`major` 或 `blocker`，后两者阻止报告通过。报告保存作者、复核者、关注点、源码哈希、问题及未验证项。二进制文件的元信息不算读过源码；没有匹配产出时明确记录不适用。

阻塞问题进入现有修复流程并约束最终交付。文件再变化会使原证据过期；覆盖相同范围、基于当前源码的新复核可关闭旧问题。存在作者阶段 Token 上限时，复核计入该阶段；总预算始终有效。互评结果可在任务卡中展开，运行动态和回放保留同一报告。源码复核不能替代引擎校验、真实试玩或最终 QA。

## 质量与成本验收

指南、Hook 和互评都可能增加上下文、请求和耗时；是否值得开启必须用实际任务衡量。组合 A/B 只能判断整套配置，不能单独归因于某个机制。按 [Web 基准](web-benchmark.md)保留全部计划任务、失败、预算中断和独立验收证据；缺少有效配对时不能宣称改善。

对应离线测试为 `core/tests/test_harness_extensions.py`，覆盖版本管理、旧快照、Hook 顺序与错误处理、完成纠正、复核依赖和证据时效；`core/scripts/verify_peer_review.mjs` 使用明确标注的隔离合成记录验证真实浏览器界面，不调用模型，也不计入真实生成成功率。

24 次原始实验和 4 次知识准备修正补测的结果尚不支持普遍提质降本的结论。
