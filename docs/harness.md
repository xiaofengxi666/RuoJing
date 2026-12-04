# Harness 配置、快照与离线校验

每次新运行在开始时冻结共享提示词、全部角色定义和引擎指南。Harness v2 还冻结按工具版本化的操作指南、生命周期 Hook 和定向互评策略，详见 [v2 配置与用法](harness-v2.md)。规划、专家执行、任务排序、工具侧计划校验、修复轮及交付中的角色名称都读取本次快照。修改磁盘配置或重新加载服务不会改变已提交任务的这部分配置。

提供 CLI/API 变体选择，Web 界面继续使用 `default`。Web benchmark 可对两份冻结的 Harness 配置做真实模型 A/B 对照，保存独立工程、实验条件和逐题证据。重新规划与修复任务使用[跨轮失败证据](failure-evidence.md)继续已有工作；工作空间可将历史失败归纳为固定模板的待验证候选，经人工触发评测和发布后生效。

## 默认配置校验

在仓库根目录运行：

```powershell
cd core
python -m ruojing.harness_check validate
python -m ruojing.harness_check validate --route html --json
```

校验不调用模型、不启动 Core、不执行引擎，也不执行被检查的辅助脚本。退出码 `0` 表示没有硬错误，`1` 表示加载或校验失败。`--json` 输出完整报告，普通输出按角色汇总预算。

| 检查 | 结果 |
| --- | --- |
| 角色缺失、front matter 无效、引擎/维度指南缺失、空正文、无效 manifest | 硬错误 |
| 角色声明了未注册的工具 | 硬错误 |
| 常驻基础文本字符数、基础文本与工具 schema 的估算 token 超过 cap | 硬错误 |
| 正文显式调用的 `python scripts/*.py` 不存在、辅助 Python 脚本不能编译 | 硬错误 |
| 角色正文提到未声明的其他专家工具 | 告警，人工确认是否为协作说明 |
| 自然语言规则冲突、模型实际是否会选用技能、生成质量 | 不作自动判定 |

`use_skill`、笔记、知识检索等工具按运行上下文开放，不能只根据 front matter 判断无权使用。按需技能继续通过已有技能目录发现，不要求再次写进每个角色正文。这里只检查明确的辅助脚本调用，不把游戏将来生成的文件、示例路径或可选文档误判为缺失依赖。辅助脚本检查不会将脚本安装到 Agent 的执行环境。

当前内置阵容含 18 个角色。历史 v1/v2 快照和导出的完整 14 人配置仍使用原阵容和校验和，不自动补人。要在自定义 harness 里使用四个新专项岗，从当前默认配置导出后迁移原有修改；团队成员不在所选 harness 时会在启动前提示。

静态预算包含共享正文、角色正文、适用引擎指南，以及经过制作路线过滤的角色工具和潜在动态工具 schema；动态工具部分是保守估计。项目、专家名单、技能、知识、验收等动态正文不在静态预算中。实际任务的 `diagnostics.prompt_budget` 保存本次初始系统消息和实际工具 schema 的估算值；不含后续用户/工具历史，也不是服务商账单 token。

## 创建并选择变体

下面的命令从仓库根目录开始，使用源码运行时的默认数据目录 `storage/`。桌面版或设置了 `RUOJING_HOME` 的 Core，应将导出目录替换为该 Core 实际数据目录下的 `harnesses/<id>`。

```powershell
cd core
python -m ruojing.harness_check init ../storage/harnesses/concise --id concise
```

导出器只创建新目录，不覆盖已有配置。目录内容：

```text
harnesses/concise/
  harness.json
  tool-guides.json
  lifecycle.json
  roles/_shared.md
  roles/producer.md
  roles/…其他内置角色.md
  guides/web-2d.md
  guides/web-3d.md
  guides/…其他引擎及支持维度.md
```

`harness.json` 示例：

```json
{
  "version": 2,
  "id": "concise",
  "caps": {"static_chars": 16000, "static_tokens": 24000}
}
```

变体保存完整配置，不在运行时偷偷继承缺失文件。角色 id 集合沿用内置角色；工具必须已注册；`default` 保留给内置配置。可编辑区域不包含工具实现、权限判定和调度代码；Hook 配置仅能选择已注册处理器。v1 目录与快照继续兼容，不会自动获得 v2 行为。

修改正文后先校验，再通过连接到 Core 的 CLI 提交：

```powershell
# 当前目录为 core
python -m ruojing.harness_check validate --directory ../storage/harnesses/concise
python -m ruojing.cli submit prj_xxx "梳理现有项目的制作步骤" --mode expert --role designer --harness-id concise
```

后一个命令会真正开始 Agent 任务，使用 Core 已配置的模型与预算。常规任务提交 API 接受同名 `harness_id` 字段；省略时为 `default`。CLI 的 `schedule` 也接受该参数，每次调度实际开始时冻结届时的变体内容。离线校验器不加入每次模型调用的主路径；运行提交仍执行配置完整性与工具注册检查。

## 运行身份与恢复

| 字段 | 含义 |
| --- | --- |
| `harness_id` | 人可读的变体名称 |
| `harness_sha` | 规范化后的共享提示词、角色、指南、校验上限及 v2 扩展配置的 SHA-256 |
| `harness` | 包含完整内容与校验和的运行快照 |
| `runtime_sha` | Core Python 源码指纹，单独标识运行时代码 |
| `tool_schema_sha` | 注册工具 schema 指纹 |

只改名称不会改变内容指纹；改变角色正文或指南会改变它。既有 benchmark 的结果记录同步写入这些身份字段，评测集仍沿用它自己的 SHA。

新运行恢复时验证快照，并使用已保存内容，不重新读取变体目录。源码或工具定义发生变化时，运行保持中断并说明版本不兼容；使用原版本恢复，或基于已有成果发起新任务。旧版没有 harness 快照的运行保留原有加载方式，不为它们补造历史指纹。

该快照不冻结模型服务、引擎二进制、外部服务或所有运行时代码中的模板。技能和知识继续使用既有 `run.context` 快照；模型、预算、工程初始状态、评测集和外部环境也必须纳入实际对照条件。两个不同的 hash 只证明配置不同，不能证明其中一个效果更好。

## Harness 配置 A/B 对照

入口复用 `core/scripts/benchmark_web.py` 和现有独立浏览器判定器。对照范围包括共享提示词、角色定义（含工具列表）、引擎指南和 v2 扩展配置；两组沿用相同的 Core 工具实现、权限策略和调度代码。技能内容的对照继续使用 [Skill 候选评测](skill-evolution.md)。

先导出并编辑上文的 `concise` 配置。在 `core` 目录执行，输出目录必须不存在；真实模型仍通过 `RJ_TEST_URL`、`RJ_TEST_MODEL`、`RJ_TEST_KEY` 提供连接信息：

```powershell
python -B scripts/benchmark_web.py --mode live --compare-harness ../storage/harnesses/concise --case create-grid --repeat 2 --max-requests 40 --max-run-tokens 160000 --timeout 600 --output ../.validation/harness-ab-new
```

这会运行两次重复、每次两组，共四次单智能体任务。默认基线为内置配置。可用 `--harness <基线目录>` 更换基线，只传这个参数时单独评测该配置。省略 `--case` 时使用当前 Web 套件全部任务。

- 开始前加载并校验全部配置，再冻结正文和内容指纹；中途编辑原目录不影响后续组别或重复。每次试验创建独立 Services 和工程，不引入用户项目的记忆、其他自定义技能或 MCP。
- 两组使用相同模型设置、执行方式、脚手架、请求上限、运行 Token 上限和时限。按任务对交替基线/候选的先后顺序，完整顺序写入报告。`--max-run-tokens 0` 表示不另设聚合 Token 上限，请求上限和时限仍生效。
- `--knowledge` 可固定为 `off` 或 `on`；不能与 `--knowledge compare` 同时比较两个变量。Harness A/B 不接受 cassette 录制或回放，也不接受 `self-check`。
- 逐题记录实际 Harness、运行时代码、工具定义、模型/预算条件、套件指纹和初始工程摘要。任何条件不匹配、缺少验收、实验中断或超时都会保留记录，并阻止报告形成有效改善结论。正常完成评测但未通过独立验收的任务仍计为失败，不从分母剔除。
- 报告提供交付成功率、修改退化率、模型请求、Token、耗时和费用差值，以及候选相对基线丢失的具体断言。另列修复轮数、重新规划轮数和跨轮重复问题计数，便于衡量修复证据对重复工作的影响。跨轮重复计数按相同问题的不同轮次累计；历史记录缺少字段时保持未知。未知用量或费用保持未知。两份配置内容相同时明确标为重复执行波动，不能归因于配置改进。

输出目录保存 `harnesses/baseline.json`、`harnesses/candidate.json` 的完整配置快照，以及对应静态校验报告；每组每题保留 `result.json`、`run.json`、工程和截图。`report.json` 的 `expected` 固定计划分母，`execution_order` 记录已开始的顺序，`harness_comparison` 保存配对检查与差值。`status=completed` 只表示实验已跑完；是否全部交付成功需查看任务结果。CLI 沿用基准退出约定：任一任务失败或对照条件不完整时返回非零，不以“候选胜过基线”作为退出码含义。

### 分段进度

预算停止或交付未通过时，整体结果只有"未完成"，两组都是 0 时无法比较。每条逐题记录另带 `segments`，按规划 → 制作 → 验收 → 交付记录本次走到哪一步；`segments_passed` 是已通过的段数（0–4），进入组别合计和候选减基线的差值。

| 段 | 通过条件 |
| --- | --- |
| 规划 | 产生了有效任务 |
| 制作 | 除 QA、体验官和互评外的有效任务全部成功 |
| 验收 | QA 与体验官任务全部成功且报告为通过；没有这类任务时记 `not_applicable` |
| 交付 | 运行最终状态为 `completed` |

前一段未通过，后续段记 `not_reached`，即使其中有零星完成的任务。被替代的任务和已登记的可选能力跳过不计入。`stop_reason` 沿用运行的暂停原因，例如 `run_token_budget`。缺少 `phase` 的旧记录各段为 `null`，合计保持未知，不当作 0。分段从运行已保存的字段推导，不读文件、不改变调度、验收或交付判定，实现见 `core/ruojing/runtime/segments.py`。分段数只说明进度，不代表质量；交付是否成功仍以独立验收为准。

本功能不会自动选择、发布或替换当前配置。它冻结本地实验条件，不保证外部模型逐字复现，也不冻结浏览器二进制或外部服务；小样本结果不代表统计显著性、其他引擎或真人体验质量。

## 项目 Harness 改进循环

`HarnessPatch` 包含 `base_sha`、`hypothesis`、`failure_category` 和 `changes`。角色正文修改以现有正文中的唯一完整行或连续行作为 `before`，用 `after` 替换。工具指南、Hook、阶段比例和 Web 路由各有独立的修改类型。多份补丁可用重复的 `--patch` 组合，须引用同一个基线且区段不重叠。阶段比例填写验证与修复比例，其余由制作使用。明确指定的制作方式优先于补丁中的默认路由。

从 `core` 目录运行。专用连接由进程环境中的 `RJ_TEST_URL`、`RJ_TEST_MODEL`、`RJ_TEST_KEY` 提供。下面的计价、预算和输出目录是示例。运行 `--aa` 与 `evaluate` 时使用相同模型、留出题、正式评测请求上限、运行额度、时限和浏览器。

```powershell
python -B scripts/benchmark_web.py --mode live --aa --case add-pause --case fix-mobile-layout --case extend-input-module --knowledge on --max-run-tokens 500000 --max-requests 60 --timeout 1200 --input-price 10 --cached-input-price 0.5 --output-price 30 --output E:/harness-aa
python -m ruojing.harnessdev --project prj_PROJECT evaluate --aa-report E:/harness-aa/report.json --max-requests 60 --timeout 1200 --input-price 10 --cached-input-price 0.5 --output-price 30 --proposal-tokens 3000000 --loop-tokens 10000000
python -m ruojing.harnessdev --project prj_PROJECT list
python -m ruojing.harnessdev --project prj_PROJECT report hev_EVALUATION
python -m ruojing.harnessdev --project prj_PROJECT publish hev_EVALUATION
```

每次 `evaluate` 提议并评测一个变体。省略 `--patch` 时，模型从项目的工具失败或交付缺项提出角色正文或工具指南补丁。提议请求使用经脱敏的失败证据、工具错误轨迹和已归档的内容标识。留出题与逐题结果由评测器读取。可重复传 `--holdout <题目 ID>` 轮换固定题，所选题必须与校准报告一致且和开发题互斥。

静态检查通过后，`fix-restart` 以小预算配对跑两轮。通过后进入留出题，以相反先后顺序交替配对跑三轮。留出题的独立断言通过率提升须超过 AA 观测差，基线通过的断言须零退化。两阶段均核对真实模型请求、已知用量、相同初始工程、固定断言和补丁的实际加载记录。运行中断与被淘汰的结果照常存档。

`list` 显示档案位置和可作为基线的 SHA。`--base <SHA>` 选择任意已归档快照。使用历史快照校准 AA 时，把 `--harness` 指向档案中的 `variants/<SHA>`。每次评测的单独额度和项目总额度在发送请求前检查，用量、价格与逐题产物均留档。`publish` 仅接受通过门禁的评测，复核证据后安装独立 Harness ID。手动选择该 ID 使用发布版，`default` 仍可选。

## 失败沉淀与当前边界

项目工作空间提供「失败经验与改进候选」，归纳最近已结束运行中的工具、预算、交付和验收问题，保留运行/任务来源和 Harness 摘要。创建时核对证据摘要，并将来源快照连同候选一起保存。归纳与模板生成不调用模型，原始错误文本不作为方法指令；分类只提出假设，不确认根因。详细入口和发布流程见 [从失败证据创建候选](skill-evolution.md#从失败证据创建候选)。

Web 基准扩充到六题，新增手机布局与模块接口约束；Skill A/B 使用其中一道开发题、四道留出题。新增题自检同时核对正常与缺陷夹具，不能用自检替代真实模型提升数据。

[Harness v2](harness-v2.md) 提供按工具版本化的指南、生命周期 Hook 和独立源码复核。内置工程师完成校验已启用，互评可按变体配置。改进档案按项目保存，发布由人工执行。固定评测覆盖小型 Web 游戏。

## 回归范围

`tests/test_harness.py` 覆盖默认提示词兼容、变体内容身份、双变体并发隔离、角色与指南冻结、重启恢复、版本不兼容、校验分级、CLI 和默认请求幂等兼容。`.github/workflows/offline-regression.yml` 在 Windows/Linux 上运行默认配置校验及对应测试。

`tests/test_harness_benchmark.py` 使用受控模型验证完整生产执行链中的两组隔离、实验期间配置变更、交替顺序、条件指纹、失败/缺失分母、未知费用、实验中断、单变体与自检兼容，以及命令行参数。测试不会调用真实模型。

`tests/test_failure_evidence.py` 与 `tests/test_team.py` 验证跨轮问题关联、历史证据与已试修改的交接、重新规划继承、记录恢复和摘要长度边界。

`tests/test_failure_patterns.py` 验证项目隔离、观察去重与数量边界、证据摘要冲突、来源冻结、幂等候选、API/CLI，以及创建不会调用模型或自动激活。`tests/test_benchmark.py` 覆盖手机视口自动缩放导致的漏检和模块接口约束；真实浏览器验收记录见 [Harness 后续能力验收](evidence/harness-followup-validation.md)。

`tests/test_harness_extensions.py` 补充 v2 指南、Hook、互评证据和修复流程回归。对应功能、真实界面及付费 A/B 状态见 [Harness v2 验收记录](evidence/harness-v2-validation.md)。受控模型测试验证配置、运行流程和恢复行为，不代表真实模型生成质量已经提升。
