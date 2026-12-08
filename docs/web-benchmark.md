# Web 真实任务基准

入口为 `core/scripts/benchmark_web.py`，固定任务定义在 `core/benchmarks/web-v1.json`。套件 ID 为 `web-grid-v1`，内容版本为 6，包含七个独立任务。

| 任务 | 验证能力 |
| --- | --- |
| `create-grid` | 从脚手架新建《星格寻路》 |
| `add-pause` | 增加暂停/继续并保留已有行为 |
| `fix-restart` | 修复重开后计步不清零 |
| `fix-mobile-layout` | 修复 390×844 手机布局溢出和过小按钮，保留桌面与玩法 |
| `portrait-tower-save` | 竖屏触控建造与升级，读取旧塔防存档，过关后自动保存并刷新恢复，保留桌面操作 |
| `extend-input-module` | 在独立输入模块增加 WASD，保持主模块字节不变及 `bindInput(move, reset)` 接口 |
| `add-shield-hazard` | 按项目知识库实装护盾补给与裂隙抵消 |

追加与修复从固定夹具出发，避免前一个生成失败导致后续任务无法比较。模块任务模拟既有接口的交接约束，不等于已测量多 Agent 协作或复杂工程能力。

这是小规模功能基准，不代表多题材、复杂工程、趣味性或竞品排名。真实模型运行与判定器自检分别记录，不能混算成功率。

任务「结果」要求运行完成、静态校验通过且独立浏览器断言全部通过。`report.md` 的任务表另列「运行状态」（含 `pause_reason`）与「浏览器断言」（通过数/总数），预算暂停等未完成运行即使修复后的工程已通过断言也记为 False，两者需分开解读。

版本 5 修正交互脚本的两项假设：重开可同时存在于工具栏与结算层，脚本显式选择第一个当前可交互的同名入口；结算后禁止移动使用 unchanged 断言，手机方向键若已禁用或被结算层挡住，记录阻止原因后核对状态不变，不将它当成成功移动。透明、被遮挡的正向输入、目标缺失、索引越界及真实状态变化仍失败。历史版本的结果保留原值，新版本重放另存，不将预算暂停改写为已完成。

## 多题材成品质量

`web-quality-v1` 使用十道创作题，包含两道浏览器 3D 和一道竖屏题。默认按首页完整游戏口径运行单智能体、引擎制作、高档、交付阶段。每题默认重复两次。两组运行使用隔离项目、相同提示词和浏览器种子，交替先后顺序。默认关闭外部图片和模型资产生成。离线自检同时运行 22 道模板路由题，报告有匹配模板的命中数以及原创题的误选数。[玩法题与量表](../core/benchmarks/web-quality-v1.json) · [模板路由标签](../core/benchmarks/web-template-routing-v1.json)

以下命令在 `core` 目录执行。输出目录须为新目录。离线自检会冻结当前源码到输出中的 `source`，校验双端实际输入、同一游戏两条不同路线的结果、相反预期和静态页交付反例。给出旧版冻结源码时，会用同一个受控模型分别运行旧版及当前版本。

```powershell
..\.venv\Scripts\python.exe -B scripts/benchmark_web_quality.py --mode self-check --output E:\rjq-selfcheck-new
```

改动前源码与受控反例已保存。两组的最终 HTML 工程版本相同，旧版返回 `completed`，新版指出缺少校验、运行、桌面与手机证据。实机参考夹具在两端均观察到两条选择路线的数值为 1 和 0。[基线指纹与运行编号](evidence/web-quality-v1-baseline.json)

真实生成使用与格子基准相同的 `RJ_TEST_URL`、`RJ_TEST_MODEL`、`RJ_TEST_KEY`。评审模型需要支持图像输入，可单独设置 `RJ_TEST_JUDGE_MODEL`。已有旧版冻结源码的本机可用以下命令运行 20 对。可用 `--case convoy-shooter --repeat 1` 先跑一对，使用 `--max-run-tokens` 限制每款游戏的生成预算。每个产物另用至多一次独立视觉请求。该请求与生成用量分别记录。

```powershell
..\.venv\Scripts\python.exe -B scripts/benchmark_web_quality.py --mode live --baseline-source E:\rjq-before-38279ed9\source --output E:\rjq-live-new
```

Qwen4-Max 样品通过普通单智能体高档入口实测，双端浏览器流程和 8/10 视觉量表有记录。运行在 Token 预算边缘暂停，两条选择路线的检查点相同；因此 `completed` 与 `choice` 均未通过，不能记为成功样本。复现时可将模型与裁判模型设为 `qwen4-max`，使用单题和足够预算；模型 Token 价格按百炼账户单独填入，未填费用保持未知。[样品报告与实机帧](evidence/web-quality-qwen4-pilot.md)

每款游戏把两端的 A/B 操作步骤写入 `quality-routes.json`。独立浏览器加载默认入口并重放这四条路线，采集实际输入、只读状态和截图。选择结果取自带标签的实机观测。题目规定比较字段和比较关系，例如拦截后的货船护盾必须高于放行彗星后。屋顶送信题从通过的结算步骤读取最终用时，确认 A 实际走捷径、B 实际走安全路线，两条路线均实际送达，且捷径用时更短。路线由作品提供，这项检查仍需和玩法画面、人工试玩一起解读。

新版判定器用 A 路线采集响应、峰值 HUD、触控尺寸、音乐与音效、前后帧变化、设计断言、资源和性能。附加 `--image-provider dashscope` 或 `--image-provider openai` 可以单独跑启用生图的配对分组。两组共用 `RJ_TEST_IMAGE_KEY`，可选 `RJ_TEST_IMAGE_URL` 和 `RJ_TEST_IMAGE_MODEL`。报告分别记录声明的 P0 素材数、实际局内可见数和覆盖所有 P0 的作品数。生图密钥只保留在进程内存中。

`report.md` 展示逐题门槛、实际采用的模板、五项评分、总分、时长和费用。`report.json` 附来源指纹、预算、配对结果及分母。每个产物目录有试玩证据、可重开的工程和实机拼图。分项 0 分表示可观察缺陷，1 分表示部分达到，2 分表示达到。证据不足时记未验证。高档量表门槛为至少 8/10 且无 0 分项。模型费用需同时提供 `--input-price`、`--output-price`（每百万 token）且调用用量齐全。生成与裁判模型价格不同时，总模型费用暂记未知。生图费用以服务账单为准。

校准输入是 JSON 数组。每条含 `result`（相对该 JSON 的产物 `result.json` 路径）和 `reviewers`（至少两位独立评审的名字映射至通过/阻断布尔值）。出现分歧时提供 `adjudicated`。评审先盲看实机证据，再录入结论。校准会核对拼图哈希并拒绝重复样本。发布目标为至少 20 份包含合格和不合格作品的样本，一致率 ≥80%，同时公布误放与误拦。

```powershell
..\.venv\Scripts\python.exe -B scripts/benchmark_web_quality.py --mode calibrate --labels E:\rjq-human\labels.json --output E:\rjq-calibration-new
```

默认单智能体在完整 Web 游戏收尾时会检查实际版本的 `engine_validate`、`engine_run`、桌面键鼠与手机触控试玩。每端需覆盖开始、操作、进展、结局或里程碑、重开，并且至少一次操作改变了可观测的玩法状态。只在测试页或预置镜头中出现的行为不能计入。证据不足时运行显示 `incomplete` 和原因。通过记录进入版本历史与试玩页。[运行时判定](../core/ruojing/runtime/agent_delivery.py)

## 内置网页小游戏 Skill 的配对对照

`core/benchmarks/web-game-v2.md` 保存上一版「网页小游戏」正文，v1 原件也保留。以下命令让同一个网页小游戏工程师完成五道任务的 v2/v3 对照。两组都从真实专家入口开始，交付后由独立浏览器判定器操作游戏。先配置下文的评测模型环境变量，并选择一个新的输出目录。手机暂停时的负向移动支持检查已被禁用的方向键，恢复后仍要求实际移动并获胜。[2026 年 11 月 25 日的模型与浏览器实测](evidence/expert-skill-acceptance-20261125.md#网页技能-v2v3)

```powershell
.\.venv\Scripts\python.exe core/scripts/benchmark_web.py --mode live --execution-mode expert --compare-web-skill core/benchmarks/web-game-v2.md --baseline-skill-version 2 --case fix-restart --case create-grid --case add-pause --case fix-mobile-layout --case extend-input-module --repeat 1 --max-requests 36 --max-run-tokens 600000 --timeout 660 --output ../output/web-skill-v2-v3
```

两组使用同一 Harness、模型、初始工程、其余技能和任务预算，分别通过正常的内置 Skill 路径进入专家请求。每组每题使用独立工程，重复时交替先后顺序。报告在 `skill_methods` 保存两份正文，在各任务的 `skill_requests` 保存实际收到正文的角色、会话、版本及来源。任一组缺少对应请求记录，报告不给出效果差值。

`skill_comparison` 汇总独立判定的通过率、团队修复轮数、模型用量和估算费用。单专家模式没有团队修复轮次，查看重复工具失败及实际请求可了解专家自己的返工。需要测制作人、试玩与 QA 的完整交接时，使用 `--execution-mode team`，另存一份配对报告。暂停或取消的运行保留实际调用和浏览器结果，但整组报告不计算改善差值。费用按服务商价格填写 `--input-price` 和 `--output-price`，未填写时显示未知。浏览器自检单独执行。这组任务覆盖 Web 玩法，不用于推断美术、建模或 Godot 方法的质量。

## 本地自检，不调用模型

在 `core` 目录执行，输出路径必须为全新目录：

```powershell
python -B scripts/benchmark_web.py --mode self-check --output ../.validation/web-baseline-new
```

自动查找已安装的 Chromium、Edge 或 Chrome；也可指定 `--browser '<浏览器路径>'`。浏览器保留自身沙箱，不使用 `--no-sandbox`。

自检使用基础、暂停、护盾、WASD 和竖屏塔防参考夹具，以及故意损坏的重开和手机布局夹具。修复题同时检查正常基础夹具；模块题同时检查尚未支持 WASD 的输入夹具，要求只在 WASD 场景失败。塔防题分别用旧版布局和缺少自动保存的夹具检查判定器。正反结果全部符合预期才算自检通过，附加对照保存在各任务的 `control/` 目录及记录的 `control` 字段。参考答案不复制进 Agent 的输入工程。它不使用模型，报告的真实任务次数为 0，成功率和费用保持未知。

## 真实模型任务与知识开/关对照

可分别使用 `--execution-mode auto` 和 `--execution-mode team` 评测两种协作路径，并通过 `--model-price` 提供不同模型的价格。[自动安排与评测](automatic-routing.md#调用记录与评测)

默认路径与首页新建 Web 游戏一致：`--execution-mode agent --quality high --creation-stage deliver`。团队模式须显式传 `--execution-mode team`，作为单独一组题。`--quality` 可选 `medium`、`high`（默认）、`very_high`、`maximum`、`ultra` 或旧版 `low`；`--creation-stage` 可选 `prototype`、`refine` 或 `deliver`（默认）。`--max-output-tokens` 控制每次响应额度（默认 `10000`，包括推理 Token）。`--no-ai-image --no-ai-3d` 可关闭两种生成服务。运行记录和条件指纹包含这些选择，便于核对实验条件。独立浏览器验收在模型运行后执行。

`--max-run-tokens` 限制多轮请求的累计额度。提供 `--input-price` 与 `--output-price` 时按未命中输入等价 Token 扣，提供 `--cached-input-price` 时也按该单价计入已知缓存命中。没有模型价格时按原始 Token 扣，另保留 4 倍原始 Token 的准入上限。有限预算的单智能体和团队运行默认预留 20% 给验证、15% 给修复。制作触及预留线后，验证仍可使用其额度。配对报告从 `token_budget` 读取实际用量及两条上限。[运行预算](api.md)

通过运行环境提供 `RJ_TEST_URL`、`RJ_TEST_MODEL`、`RJ_TEST_KEY`，再执行：

```powershell
python -B scripts/benchmark_web.py --mode live --output ../.validation/web-live-new --max-requests 90 --timeout 900
```

本地资料和云端 Wiki 有独立开关。`--cloud-wiki` 默认为 `off`，本地知识开关对照的两组都关闭云端。单独测云端时使用 `--cloud-wiki compare`，固定本地资料条件，基线关闭云端，候选组所有任务共用一次解析得到的提交。复测可用 `--cloud-wiki-revision <SHA>` 指定原提交。整轮条件和每次运行记录都保存版本，配对明细见 `wiki_comparison`。

支持通过 `--knowledge off|on|compare` 控制本地资料注入：
- `off`（默认）：不写入知识库，测试无参考资料时的基准表现。
- `on`：写入套件定义的项目级常驻约定、按需查阅的《星格寻路 · 护盾补给与裂隙机关规范》及无关领域/引擎干扰项。
- `compare`：对选定题目依次在 `off` 与 `on` 两个独立隔离工程中运行，并在 `report.json` / `report.md` 的 `knowledge_comparison` 中汇总成功率变化、请求数变化、输入/输出/总 Token 变化及 `read_knowledge` 实际查阅次数：

```powershell
python -B scripts/benchmark_web.py --mode live --knowledge compare --case add-shield-hazard --output ../.validation/web-knowledge-compare
```

执行器不读取或改写用户保存的服务密钥。新建隔离的 Services、工程、团队运行和证据目录；调用生产 Team、工程师、体验官、视觉模型及 QA 流程。选定的模型须支持工具调用和图像输入，视觉请求也经过同一个请求账本。

`--knowledge on` 会显式开启这个隔离项目对自带共享知识夹具的访问；其他共享选项和用户项目设置保持原值。新项目默认关闭共享知识，仅把夹具存进库不代表已进入 Agent 上下文。报告中的 `context_catalog_count`、`context_index_count` 和运行快照用于核对实际可见性，`knowledge_reads_count` 用于核对实际读取；两者须分别检查。

### 必需规范检查

护盾题通过 `required_knowledge` 声明依赖的规范标题。执行前检查每份规范唯一存在且正文非空；缺失、重名或空正文时，不创建实验输出目录，也不调用模型。

Harness、Skill 和运行开关的配对对照选中护盾题时，必须设置 `--knowledge on`，让两组均能查阅相同规范。省略 `--case` 会选中全部七题，同样需要开启知识。也可以显式只选不依赖知识的任务。参数校验在浏览器发现和凭据检查前进行，程序直接调用 `execute` 也会检查。

```powershell
python -B scripts/benchmark_web.py --mode live --execution-mode auto --compare-agent-setting auto_direct_web=true --knowledge on --case create-grid --case fix-restart --case add-shield-hazard --max-run-tokens 600000 --output ../.validation/auto-direct-with-specs-new
```

单组的 `--knowledge off` 和单独的 `--knowledge compare` 仍可测试缺少资料的表现。每条真实运行记录用 `task_input.required_knowledge`、`missing_knowledge`、`complete` 说明资料是否提供；Markdown 明确列出缺规范的消融任务。这种消融用于观察知识可用性的影响，不作为其他策略的完整输入对照。

## Harness 配置对照

Web、DSL、DSL 数值编辑和知识的真实模型配对命令会先复制当前工作树的运行代码、题库及本地编译依赖，包含未提交的修改。两组都由副本中的脚本执行。`report.json` 的 `source_snapshot` 指向 `source/manifest.json`，其中记录逐文件 SHA-256。冻结期间若输入变化，本次启动会在发送模型请求前结束。实验开始后可以继续编辑日常工作区。浏览器、Node 和 Python 环境沿用本机安装。

`--harness <目录>` 选择一份完整配置，`--compare-harness <目录>` 添加候选，与指定基线（省略 `--harness` 时为内置默认配置）进行真实模型 A/B。两份配置在实验开始前校验并冻结，各任务使用独立工程，按任务对交替执行顺序。`--max-run-tokens` 为每次团队运行设置相同的 Token 准入上限，默认 0 不另设上限。

```powershell
python -B scripts/benchmark_web.py --mode live --compare-harness ../storage/harnesses/concise --case create-grid --repeat 2 --max-requests 40 --max-run-tokens 160000 --timeout 600 --output ../.validation/harness-ab-new
```

候选目录须先导出并编辑，完整步骤见 [Harness 配置 A/B](harness.md#harness-配置-ab-对照)。对照须固定 `--knowledge off|on`，选中依赖规范的题目时只能用 `on`；不与知识开关对照、cassette 或 `self-check` 混用。当前报告 schema 版本为 3；`harnesses` 保存配置身份和快照位置，`conditions` 保存不含凭据的模型/预算条件，`expected` 与 `harness_comparison` 保存计划分母和配对结果。单变体运行沿用原任务目录名称。

主指标是最终工程独立断言通过率，以及候选丢失的基线已通过断言数（`assertion_effect`）。预算叫停的运行仍有可评分的最终工程，所以两组都没有完整交付时这项仍有区分度；预算内完整交付率降为次要指标。差值须超过 AA 波动才算数：

```powershell
python -B scripts/benchmark_web.py --mode live --aa --case create-grid --case add-pause --repeat 3 --max-run-tokens 500000 --input-price 2 --output-price 8 --cached-input-price 0.2 --output ../.validation/aa-default
```

```powershell
python -B scripts/benchmark_web.py --mode live --compare-harness ../storage/harnesses/concise --aa-report ../.validation/aa-default/report.json --case create-grid --case add-pause --repeat 3 --max-run-tokens 500000 --input-price 2 --output-price 8 --cached-input-price 0.2 --output ../.validation/harness-ab-new
```

`--aa` 让两组使用同一份冻结配置。报告的 `pair_spread` 是每对断言通过率绝对差按断言数加权的平均值。`--aa-report` 读取该阈值，要求基线、运行指纹、模型、预算、执行方式及所选题目一致。没有阈值时结论为“未校准”。差值在阈值内为“波动内”。改善须超过阈值且没有断言退化，`promotable` 还要求真实执行与用量记录完整。

完整报告还比较成功率、修改退化率、请求数、Token、耗时和费用，并列出候选丢失的基线断言。未完成、超时、来源或初始工程不一致的试验不计算改善差值；已完成验收的失败任务仍在分母内。不会自动发布候选；费用未知仍保持未知。重复运行不保证外部模型确定性，也不代表统计显著性。

### 运行开关配对对照

在 `core` 下执行 `python scripts/benchmark_web.py --help` 可查看 Agent 策略登记表，包括各项默认值、阶段和现有对照证据。登记表支持开发中、实验、稳定、弃用和已移除五个阶段。配置默认值和命令行可对照的开关均取自 `ruojing/agent_features.py`。原会话续跑和自动 Web 直出维持默认关闭。已有三轮直出实验的结果见[真实配对记录](token-efficiency.md#2026-11-14-第三轮直出对照)。

`--compare-agent-setting KEY=VALUE` 只改变候选组的运行开关，基线保持默认值。两组共用同一份冻结的 Harness、模型、题目、制作方式和预算。可选键包括 `execution_plan`、`on_demand_tools`、`auto_direct_web`、`max_session_resumes`、`session_resume_escalate_model`、`directed_team_notes`、`staged_run_workspace`、`max_replans`、`max_continuations`、`web_wrap_up_limits`、`reuse_regression_playtests`、`producer_handoff_review`、`status_line` 和 `window_scaled_limits`，按正式设置的类型和范围校验。值与默认相同会报错。必须同时设置 `--max-run-tokens`，两组在同一个有限预算内比较。`--production-route auto|engine|html|blender` 固定制作方式，省略时为 `auto`。[单智能体自主规划的评测步骤](single-agent-execution-plan.md#web-对照评测)

运行开关对照可用 `--aa-report` 读取同一基线的 AA 报告。校验覆盖 Harness、运行指纹、模型、预算、执行方式和题组。A/B 报告应用 `pair_spread` 阈值，并保留候选组的开关配置。[单智能体自主规划的 AA 和 A/B 命令](single-agent-execution-plan.md#web-对照评测)

在 `--execution-mode team` 下对比 `producer_handoff_review=true` 时，报告还列出制作人、QA、试玩和互评首次报告问题的时间、实际启动的返工制作任务数，以及交接复核消耗的 Token。

```powershell
# 原会话续跑：撞步数上限后原会话追加步数 vs 重新规划
python -B scripts/benchmark_web.py --mode live --execution-mode auto --production-route auto --compare-agent-setting max_session_resumes=1 --case create-grid --case add-pause --case fix-restart --repeat 2 --max-requests 60 --max-run-tokens 1500000 --timeout 900 --output ../.validation/session-resume-ab
# 自动直出：制作人规划的团队流程 vs 网页工程师直出
python -B scripts/benchmark_web.py --mode live --execution-mode auto --production-route auto --compare-agent-setting auto_direct_web=true --case create-grid --case add-pause --case fix-restart --repeat 2 --max-requests 60 --max-run-tokens 1500000 --timeout 900 --output ../.validation/auto-direct-ab
```

两个开关分开对照，不同时开启，避免无法区分各自的效果。报告的 `settings_comparison` 与 Harness 对照使用同一套配对规则，另外按组汇总缓存命中输入、未缓存输入、输出、模型会话数、原会话续跑次数、原会话切模型次数、定向团队笔记发送/送达数和重新规划轮数。任一次请求没有上报缓存数量时，缓存与未缓存输入保持未知。服务商缓存用量来自 `prompt_cache_hit_tokens` 或 `prompt_tokens_details.cached_tokens`。记录的运行开关与计划不一致的试验不计入改善差值。每题每组的少量重复只能作为初步观察。

### 自动回归的试玩次数和岗位用量

自动回归优先查找当前任务的相同场景。Web 的 `reuse_regression_playtests` 默认为开启，允许复用同一运行内先前任务通过的证据。系统比对验收清单、整个工程修订、设备和操作场景，并校验报告、原始截图和关联评审资源。证据失效或缺少摘要会重新试玩。显式调用 `play_game` 与基准自己的独立判定每次都重新执行。

逐题报告中的 `playtest_executions` 统计运行发起的浏览器试玩，`regression_sources` 记录每次自动回归采用的来源，分别为本任务 `current_task`、先前任务 `previous_task` 或重新执行 `fresh`。`regression_reuses` 只计跨任务复用。`wrap_up_reminders` 来自实际收尾提醒事件，`stage_usage` 按岗位汇总模型会话、请求、输入及输出 Token。缺少服务商用量时保留未知值。

在一个 Edge 样例里开关各跑一次，均包含首次试玩、跨任务回归、显式试玩、同任务回归及改动工程后的回归。关闭跨任务复用启动了 4 次浏览器试玩，开启后启动 3 次。两组的显式试玩和修改工程后的回归均产生新证据。

### 视觉收尾限制对照

从 `core/` 执行。先在环境中配置专用的 `RJ_TEST_URL`、`RJ_TEST_MODEL=deepseek-flash`、`RJ_TEST_KEY`，使用与历史试验相同的官方端点和获准预算；基准不读取应用中保存的密钥。两题 × 两组 × 三轮，共 12 次独立运行：上限合计 720 次模型请求、1440 万运行准入 Token，不是预计实际用量或费用。

```powershell
..\.venv\Scripts\python.exe -B scripts/benchmark_web.py --mode live --execution-mode agent --production-route engine --quality high --no-ai-image --no-ai-3d --case create-grid --case fix-restart --compare-agent-setting web_wrap_up_limits=false --repeat 3 --max-output-tokens 8192 --max-requests 60 --max-run-tokens 1200000 --timeout 1200 --output ../.validation/web-wrap-up-ab
```

**baseline 开、candidate 关**。每题跨轮交换先后顺序。只比较运行时的一轮提醒、复验后窗口和有限续跑；两组都有相同的静态打磨指引、新建首写指引和截断恢复，不是对整套历史版本做比较。预算中断保留实际用量与断言，不能算作交付完成。逐题核对完成率、独立断言、`play_game_calls`、`review_playtest_calls`、缓存与未缓存输入、输出及耗时；两项工具计数来自运行中实际开始执行的调用，包含失败尝试，不含独立浏览器判定。用运行日志的 `agent.budget`（`kind=web_wrap_up`）核对限额是否触发。若开启组丢失独立断言，或有必要修复被提前停止，不能仅凭用量下降宣称改善。

2026-11-20 用指定网关的 `gpt-6.2-astra` 跑完上述三轮。原始开启组交付 5/6，关闭组 3/6，四次中断均有传输错误。固定运行时并补齐六对后，两组各交付 6/6，分别通过 240/240 项独立断言。开启组 6 次均未触发收尾提醒，因此这批数据无法估算提醒节省的 Token。[逐次结果与用量](evidence/agent-live-20261120.md#web-固定版本补测)

### Harness² 启发的提示词试点

参照 Harness² 的 Propose–Probe–Compose，在重开修复题上分别测试共享编辑工具指引和网页工程师提示，记录文字进入哪些已完成请求，再冻结组合，和基线配对执行两道留出题。最多 8 次独立执行，每次最多 8 次请求、80,000 个准入 Token，制作阶段限时 120 秒。受控模式的回复器对所有组执行相同逻辑，只掌握一条重开修复。

从 `core/` 使用 PowerShell 执行，输出使用一个新目录。

```powershell
$pilotOutput = 'E:\rjp' + [guid]::NewGuid().ToString('N').Substring(0,6)
..\.venv\Scripts\python.exe -B scripts/benchmark_restart_pilot.py --mode controlled --output $pilotOutput
```

2026-11-25 的受控试验有 20 次本地回复、0 次外部模型调用。四次开发执行各通过 40/40 项检查，最终工程修订相同。两道留出题双方分别通过 38/40 和 53/64 项，两组失败项也相同。真实模型的对照入口为 `--mode live`，从环境读取 `RJ_TEST_URL`、`RJ_TEST_MODEL` 和 `RJ_TEST_KEY`。[逐组记录](evidence/harness2-restart-pilot-20261125.md)

### Cassette 录制与回放

可以把一次 live 运行的模型响应录成 JSONL，之后在没有 API Key 的情况下回放。录制：

```powershell
python -B scripts/benchmark_web.py --mode live --case add-pause \
  --record-cassette ../.validation/cassettes/add-pause.jsonl --output ../.validation/record-add-pause
```

回放：

```powershell
python -B scripts/benchmark_web.py --mode live --case add-pause \
  --replay-cassette ../.validation/cassettes/add-pause.jsonl --output ../.validation/replay-add-pause
```

- 录制文件包含元数据和成功响应；请求只保存哈希，不保存完整提示词或 API Key。视觉模型的响应也会被录制。
- 新录制使用 v2 格式，按规范化后的“消息、工具定义、模型名、输出上限、采样参数”哈希匹配；v1 文件继续使用原始哈希。协议 JSON 的键序和空白、调用 ID、工具结果中的运行/资产/试玩标识及顶层元数据时间不影响匹配；benchmark 显式绑定输出目录、项目和运行 ID。响应引用映射到本次运行后才交给 Agent 和流式回调，不会拿旧证据 ID 执行工具。并发的不同请求可换序，相同请求按发起顺序取响应，不按返回先后排序。
- 规范化不会忽略文件内容哈希 `revision`、源码、工具定义、业务状态或采样参数。任一项变化仍报告 cassette mismatch；未知目录、未声明的临时数据及真实浏览器随机状态不会被自动抹平。确定性测试需固定工具适配器、时钟和任务调度；仅有模型 cassette 不能保证真实浏览器逐帧重现。
- 工具副作用不会录制，回放时仍会真实执行工具、浏览器和工程操作；回放结果适合做流程回归，不计入真实模型成功率和费用汇总。
- 录制不会覆盖已有文件。一个 cassette 只对应一个 `--case`、`--repeat 1` 和单一 `--knowledge off|on`；回放应复用录制时的 case、执行方式、知识设置、角色模型与任务模型参数，否则请求哈希可能不同。回放不读取 `RJ_TEST_*`。
- JSONL 可读，删除或手工修改前请保留备份；不要把含敏感生成内容的 cassette 提交到公共仓库。

`core/tests/snapshots/` 保存网页工程师完整 system prompt、全部注册工具的 schema、写入与回读事件及模型消息。创作端与独立商店的 OpenAPI 快照记录各路径的方法、参数、请求体、响应和组件 schema。测试还通过 HTTP 检查项目创建、列表、详情和商店首页状态的返回字段。

在 `core/` 运行 `python -m pytest tests/test_runtime_snapshots.py tests/test_cassette.py -q` 可离线验证这些契约及 Agent 往返。更新某项契约时，临时设置 `RUOJING_UPDATE_SNAPSHOTS=1`，只运行对应的快照用例。检查差异后清除该变量，再次运行验证。

默认每题最多 90 次模型请求、生成阶段 900 秒，当前七题单组单次重复共最多 630 次，Harness A/B 两组共最多 1,260 次，重复次数另行相乘。禁用传输自动重试，失败和中断请求也计入上限。`--case add-pause` 可单独运行一题，`--repeat 3` 对每题重复三次，每次都使用独立工程。修改类任务先验证基准输入，输入或浏览器异常时不调用模型。

`--input-price`、`--output-price` 分别是每百万输入/输出 token 的单价，`--currency` 默认为 CNY。服务商提供缓存命中用量时，可增加 `--cached-input-price`；此时输入费用按未命中与命中数量分别计价。指定缓存价但缺少缓存数量时费用保持未知，不假设命中数为零。未填价格、缺少完整用量或请求中断时也保持未知；估算不等于账单，不含其他服务费用。按时段计价但不知道实际时段时，应分别报告价格情景。

Harness A/B 将价格也写入条件指纹，同一题在下一次重复中交换两组先后顺序，并记录互评任务及问题数。实际付费对照与受控测试、合成界面验收须分别说明；互评未执行的任务不能计为已验证互评效果。

## 独立验收与统计

模型结束后，执行器从工程外运行固定浏览器场景，不以模型自述“完成”判断成功。

- 桌面通过原生键盘与鼠标操作，手机通过实际 CDP 触屏输入；CSS 选择器只用于定位屏幕坐标，不调用游戏处理函数。
- 检查开始、边界约束、目标进展、胜利、失败、结算后冻结、两种结算后的重开与清零；追加任务还检查暂停阻止输入、恢复后保持进度并获胜。
- 检查页面可见的胜利状态、只读状态快照、运行错误、横向溢出、按钮最小尺寸与是否位于视口；保存实际截图和逐步观测。
- 手机布局同时核对预定的 390px 宽度，避免 Chromium 自动扩大布局视口、缩小页面后漏报溢出。按钮须至少 44×44 CSS 像素，关键操作须位于预定首屏内。
- 模块题额外使用真实 W/A/S/D 键检查四向移动、边界、菜单/胜负冻结和重开，并逐字节核对 `src/main.js`；方向键与触屏继续由核心场景复验。
- 所有预定断言均进入分母；浏览器崩溃、步骤缺失或字段不存在记为失败。
- 浏览器结果的 `metrics_version: 2` 将三类结果分开：`checks` 中的 `runtime` 只检查已记录的运行错误，缺少错误诊断时不能判为通过；各 `scenarios` 的 `runtime_errors` 记录错误数（未知为 `null`），`failed_assertions` 记录失败行为断言，`unverified_assertions` 记录缺少观测的断言。场景 `ok` 保留完整步骤、无错误且全部断言通过的总结果，并单独参与最终验收。
- Markdown 的「浏览器场景明细」分别展示场景通过数、运行错误、行为断言失败和未验证断言。普通行为断言失败不会再重复计为运行错误；重开缺陷夹具若还发生运行错误，自检不能通过。
- 成功要求团队状态为 completed、独立静态检查通过、全部独立玩法断言通过。
- 修改退化率按“修改前通过的断言，修改后是否失败或缺失”计算；汇总报告同时记录有基准的修改任务数。新增断言不混入退化率分母。
- 记录模型请求、已知 token、用量是否完整、生成耗时、总耗时、估算费用与本次记录的人工补充指令次数。入口无人值守，不接收人工工程修改；这不是对一切可能人工介入的自动检测。

`report.json` / `report.md` 按题增量保存，失败题仍在分母内；每题目录保留 `result.json`、`run.json`、`before/`、`after/`、独立工程和截图。报告包含套件、夹具、判定器的 SHA-256、模型名、请求与时间上限及运行环境。JSON 是完整统计来源。

固定状态协议是可复现测试接口，结合输入、可见文本和截图使用；它不是对恶意游戏伪造状态的证明。截图供人工复核，首版独立判定器不对美术质量或真人手感评分。

旧报告 schema 2（套件内容版本 3 及以前）中，名为 `runtime` 的检查实际上表示整个场景的 `ok`；一次行为断言失败会同时让它失败，不能据此认定发生了脚本异常。历史数据保留原值，不能与新口径直接比较退化数；需查看原始场景的 `errors` 和 `checks`。新口径和输入依赖均进入套件指纹。

## 手动预览隔离

创作后台的 `/play/{pid}/...` 只重定向，不再执行游戏 HTML。`GET /api/projects/{pid}/preview` 发放一小时有效的随机预览地址；独立 loopback 只读服务仅提供获准工程的普通文件，拒绝目录越界、隐藏文件、符号链接、目录联接、未知和过期地址、非本机 Host 与写请求。

试玩 iframe 同时带 sandbox，允许脚本、独立来源存储与鼠标锁定。响应 CSP 禁止访问其他来源、嵌套页面、插件、Worker 和表单提交。ES modules 和当前预览来源的 localStorage 可用；外部 CDN、联网游戏及依赖 Worker 的引擎导出不在这版策略支持范围，资源需本地化。

游戏通过 `postMessage` 发送受限日志，界面核对窗口、来源、类型、长度及条数后转交当前项目；游戏拿不到通用创作 API 权限。新窗口也执行同一响应策略，QA 冒烟直接使用隔离地址。`/files/` 的 HTML/SVG 等工程产物带禁止脚本的 sandbox，防止通过文件链接重新进入创作来源。

创作 API 和 WebSocket 拒绝非受信 Origin，并检查无 Origin 请求的 Fetch Metadata / Referer。默认只信任自身来源及 localhost / 127.0.0.1 的 5173 开发界面。可用 `RUOJING_CREATOR_ORIGINS` 指定逗号分隔的精确界面来源；`RUOJING_CREATOR_HOSTS` 指定允许的 Host，默认包含 loopback、localhost 和测试客户端的 testserver。

这版面向本机桌面/浏览器使用。预览服务绑定 127.0.0.1，远程访问和 HTTPS 反向代理部署需要独立预览域名方案；来源校验不是用户身份认证，不应据此开放多用户公网服务。浏览器预览存储随临时来源生命周期存在，核心重启后不保证沿用同一来源。过期预览可点击“重新加载”续期。

复验生产界面隔离（先在 `web` 中执行 `npm run build`，再在 `core` 中执行）：

```powershell
node scripts/verify_preview_isolation.mjs --browser '<Chromium 路径>' --output ../.validation/preview-isolation-new
```

该脚本启动独立本地后端，通过实际生产界面验证嵌入与新窗口、模块和存储、父页面隔离、日志转发、API/WebSocket 边界、产物链接及 QA 冒烟，不调用模型。

既有结果见 [基准与隔离验收记录](evidence/web-benchmark-isolation-validation.md)；扩充套件的结果见 [Harness 后续能力验收](evidence/harness-followup-validation.md)；v2 功能及真实模型 A/B 状态见 [Harness v2 验收记录](evidence/harness-v2-validation.md)。
