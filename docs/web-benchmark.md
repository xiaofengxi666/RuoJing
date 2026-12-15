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

## 运行时统一对照

在 `core` 目录运行，输出必须指向不存在的新目录。两条路径都使用相同的任务夹具、真实工具执行、修改前后桌面和手机断言，以及同一套指标。**受控试验和真实模型报告分开，不合并成功率。**

```powershell
..\.venv\Scripts\python.exe -B -X utf8 scripts\benchmark_runtime_ab.py `
  --repeat 2 --input-price 1 --output-price 3 --output ..\.validation\runtime-ab-example
```

受控试验在两道修复题中固定相同的十条项目记忆、网页工程师、编辑步骤和预算。基线关闭自省、混合排序和影子评测；候选开启三项，首次读取时同批查询一次状态。每对交替先后顺序。`report.json` 中 `mode=controlled`，Token 来自本地请求和回复估算，`external_model_cost=0`。示例价格是每百万输入 1 元、输出 3 元的假设，不是报价或账单。不传两个单价时估算费用保留未知。脚本已知修复方法，只能衡量这条路径的开销和回归，不能说明模型更会解决问题。

正式对照需要显式配置 `RJ_TEST_URL`、`RJ_TEST_MODEL`、`RJ_TEST_KEY`，会向服务商发送请求。若要估算费用，另传实际的 `--input-price`、`--output-price` 和 `--currency`。例如使用相同记忆夹具：

```powershell
..\.venv\Scripts\python.exe -B -X utf8 scripts\benchmark_web.py --mode live `
  --case fix-restart --case fix-mobile-layout --memory-fixture grid-v1 `
  --execution-mode expert --production-route engine --repeat 2 --max-run-tokens 400000 `
  --compare-agent-setting inspect_run_status=true --compare-agent-setting memory_hybrid=true `
  --compare-agent-setting memory_shadow=true --output ..\.validation\runtime-live-example
```

`--memory-fixture grid-v1` 只适用于这两题的运行开关 A/B 或 `--aa` 校准，条件摘要和每次结果均记录样本指纹，未实际召回时不能判成完整对照。若要覆盖七题，删除两个 `--case` 和 `--memory-fixture`，加入 `--knowledge on`。默认新项目没有历史，不能据此评价记忆排序。为单独归因，每次只改变一项；评估成功率变化前先用相同条件的 `--aa` 测波动。

按组汇总 `prompt_tokens`、`completion_tokens`、`total_tokens`、`task_steps`、`success_rate`、`estimated_cost`；差值统一为候选减基线。步数来自运行任务记录的 `steps` 之和，排除未启动的跳过项，不等同于工具次数、模型请求数或独立规划和评审的调用次数。无记录或缺项按未知处理。`status_queries`、`memory_shadow_runs`、`memory_selection_changes` 用于核实功能是否实际触发。单题原始结果、运行快照和浏览器证据保留在各试验目录。

### 分项对照与 A/A 校准

在 `core` 目录执行。两种矩阵各自只冻结一次源码，每项对照独立运行基线和候选，不跨实验复用运行结果。默认基线关闭自省、混合排序和影子评测。根目录 `report.json` 索引每项报告；运行未结束、验收缺失或实际入选记忆与计划不符时，不能从已完成的部分推断整体结论。

**离线受控矩阵**：A/A、三项各自开启、三项联合，共五组。以下命令执行 40 次本地脚本任务，不调用外部模型。也可用 `--experiment aa`、`inspect_run_status`、`memory_hybrid`、`memory_shadow` 或 `combined` 单独运行一组。不指定时仍为原来的联合对照。

```powershell
..\.venv\Scripts\python.exe -B -X utf8 scripts\benchmark_runtime_ab.py --experiment matrix `
  --repeat 2 --input-price 1 --output-price 3 --output ..\.validation\runtime-matrix-local
```

**真实模型矩阵**：命令会产生真实请求；每题每轮包括 A/A、三项各自开启的 A/B，每组两个独立运行。默认两题、以下示例重复两轮，合计 32 次运行，不含三项联合对照。预算与请求上限按单次运行设置，并非整批费用上限。需要较小的首轮试验时，指定 `--case fix-restart --repeat 1`，共 8 次运行。

`benchmark_web.py` 可显式传入 `--env-file ..\.env.rj-test.local`，只从该文件读取 `RJ_TEST_URL`、`RJ_TEST_MODEL`、`RJ_TEST_KEY`，不与父进程配置拼接。使用 UTF-8（可带 BOM），每行 `名称=值`，可用成对引号；不执行命令或展开变量。缺项、空值、重复或地址无效时在启动前停止。文件须放在冻结源码范围外，不提交密钥。**此入口**只对文件里的裸域名自动补 `/v1`，已有路径则保留；省略 `--env-file` 时沿用原有三个环境变量，地址须包含实际基础路径。两种方式都不读取桌面端保存的密钥。

可选的 `--direct` 仅让模型请求不使用环境代理，不修改系统设置；不传则沿用环境代理。两组须保持一致，直连设置纳入对照条件。`--env-file` 和 `--direct` 均不能用于自检或 cassette 回放。

```powershell
..\.venv\Scripts\python.exe -B -X utf8 scripts\benchmark_web.py --mode live --runtime-matrix `
  --env-file ..\.env.rj-test.local `
  --execution-mode expert --production-route engine --quality medium --no-ai-image --no-ai-3d `
  --repeat 2 --max-requests 10 --max-output-tokens 4096 --max-run-tokens 400000 `
  --output ..\.validation\runtime-matrix-live
```

正式矩阵自动使用 `grid-v1` 和相同的 A/A 波动阈值，不额外指定 `--aa`、`--aa-report` 或 `--compare-agent-setting`。缺少实际模型用量、配对或断言证据时，`stopped_after` 指明最后执行的阶段，不再发起下一组。有效的任务失败仍计入成功率，不会阻止后续对照。`complete` 表示实验完整，不等于全部交付；各组的 `all_delivered` 表示是否全部成功。未提供实际单价时费用为未知，不是零。

`memory_fixture_selection` 是实际注入模型的记忆在 `GRID_MEMORIES` 中的编号（从 1 开始，按召回顺序排列），可跨项目比较。受控报告的 `pairs[].added`、`removed` 记录实际集合差异。`memory_selection_changes` 只统计影子计算发现的差异，不能用来判断混合排序是否改变了模型输入。A/A、自省和仅影子组的两侧应收到完全相同的有序记忆。脚本在自省开启时主动查询一次，真实模型则自行决定是否查询；两者不能合并计量。

### 用已有报告离线计价

在 `core` 下将真实矩阵的**根报告**传给 `price_runtime_matrix.py`，无需配置模型，不联网、不改报告。第一条命令只核对已记录的请求数和用量，费用为 `null`。第二条命令中的 `$inputRate` 和 `$outputRate` 需要先设为账户每百万输入、输出 Token 的实际单价，币种按账户修改。

```powershell
$report = '..\.validation\runtime-matrix-live\report.json'
..\.venv\Scripts\python.exe -B -X utf8 scripts\price_runtime_matrix.py $report
..\.venv\Scripts\python.exe -B -X utf8 scripts\price_runtime_matrix.py $report `
  --input-price $inputRate --output-price $outputRate --currency CNY
```

`recorded_estimated_cost` 只计算已有记录，不外推未运行的阶段。矩阵按规则提前停止时，`matrix_complete=false`，无效对照的费用差仍为 `null`；运行中或意外中断的报告不做汇总。脚本对所有请求使用同一套单价，不适合混合费率或阶梯计费。默认全部输入按输入单价估算；若指定 `--cached-input-price`，缓存命中数不完整时对应费用保持未知。估算值不是服务商账单。

## 多题材成品质量

`web-quality-v1` 使用十道创作题，包含两道浏览器 3D 和一道竖屏题。默认按首页完整游戏口径运行单智能体、引擎制作、高档、交付阶段。每题默认重复两次。两组运行使用隔离项目、相同提示词和浏览器种子，交替先后顺序。默认关闭外部图片和模型资产生成。离线自检同时运行 23 道模板路由题，报告有匹配模板的命中数以及原创题的误选数。[玩法题与量表](../core/benchmarks/web-quality-v1.json) · [模板路由标签](../core/benchmarks/web-template-routing-v1.json)

以下命令在 `core` 目录执行。输出目录须为新目录。离线自检会冻结当前源码到输出中的 `source`，校验双端实际输入、同一游戏两条不同路线的结果、相反预期和静态页交付反例。给出旧版冻结源码时，会用同一个受控模型分别运行旧版及当前版本。

```powershell
..\.venv\Scripts\python.exe -B scripts/benchmark_web_quality.py --mode self-check --output E:\rjq-selfcheck-new
```

改动前源码与受控反例已保存。两组的最终 HTML 工程版本相同，旧版返回 `completed`，新版指出缺少校验、运行、桌面与手机证据。实机参考夹具在两端均观察到两条选择路线的数值为 1 和 0。

真实生成使用与格子基准相同的 `RJ_TEST_URL`、`RJ_TEST_MODEL`、`RJ_TEST_KEY`。评审模型需要支持图像输入，可单独设置 `RJ_TEST_JUDGE_MODEL`。已有旧版冻结源码的本机可用以下命令运行 20 对。可用 `--case convoy-shooter --repeat 1` 先跑一对，使用 `--max-run-tokens` 限制每款游戏的生成预算。每个产物另用至多一次独立视觉请求。该请求与生成用量分别记录。

也可以在 `core` 下显式加 `--env-file ..\.env.rj-test.local`。只读取文件内上述三个必填字段，每行 `名称=值`，支持 UTF-8 BOM 和成对引号，不执行命令、不展开变量、不自动追加 `/v1`。缺项、空值或重复时在发请求前停止，不与父进程配置拼接；制作和评审使用文件里的同一模型。将文件放在冻结源码目录外，不提交密钥。未指定此参数时仍使用原有环境变量。`--direct` 仅让制作和评审模型请求不使用环境代理，默认沿用环境代理，不修改系统配置。两项仅适用于 `--mode live`，不会自动重跑失败的批次。

```powershell
..\.venv\Scripts\python.exe -B scripts/benchmark_web_quality.py --mode live --baseline-source E:\rjq-before-38279ed9\source --output E:\rjq-live-new
```

Qwen4-Max 样品通过普通单智能体高档入口实测，双端浏览器流程和 8/10 视觉量表有记录。运行在 Token 预算边缘暂停，两条选择路线的检查点相同；因此 `completed` 与 `choice` 均未通过，不能记为成功样本。复现时可将模型与裁判模型设为 `qwen4-max`，使用单题和足够预算；模型 Token 价格按百炼账户单独填入，未填费用保持未知。

### 断流续作（可选协议 9）

默认沿用协议 8。`--resume-incomplete-stream` 为每局制作额外允许**一次检查点恢复，不增加任何预算**。只适用于同一源码的 `self-check`、`live`，须指定正数 `--max-run-tokens`，不可与 `--baseline-source` 混用。打磨或自动复验对照会同时启用两组，开关回执不一致则该对不可比。独立视觉裁判仍至多请求一次。协议 8 和 9 的结果不能合并为单变量对照。

```powershell
$out = '..\.validation\stream-check-' + [guid]::NewGuid().ToString('N').Substring(0, 8)
& ..\.venv\Scripts\python.exe -B -X utf8 scripts/benchmark_web_quality.py --mode self-check --compare-playtest-polish --resume-incomplete-stream --max-run-tokens 1700000 --output $out
```

离线自检在静态页写入后模拟断流，要求两组都能继续收到主模型响应、保留未知用量，并仍拒绝静态页交付。正式制作中，仅当原生单 Agent 的主任务因 `incomplete_stream` 暂停，且检查点停在采样阶段、请求编号与未知用量预留吻合时，才从同一个运行继续。不会把半截参数补成工具调用。未决工具、托管云模型、用户暂停、额度耗尽、无效协议及二次断流均不自动恢复。普通产品的传输重试策略不变。

两秒等待和续作共用原作业截止时间。新请求占用原请求名额并重新申请 Token；断流请求保留原预留，`usage_complete=false`，真实总用量和费用未知。`requests.json` 记录请求序号、状态、耗时和可用计量，不含正文、工具参数或凭据。`generation.json` 中的 `stream_recovery` 分别记录断流请求、是否启动续作和是否重新收到完整主模型响应。`summary.<组名>.stream_recovery.accepted` 只统计续作后通过正式交付核验的局数，不代表真人胜率。

### 断流续作单变量对照（协议 10）

要比较**是否允许断流续作**，使用 `--compare-stream-resume`，而非协议 9 的全组开关。它只冻结一次源码，两组都开启实机打磨与改后自动复验。`baseline` 断流后不续作；`candidate` 满足协议 9 的安全检查时至多续作一次。两组共用题面、玩法种子、浏览器、模型、裁判与预算。此开关须设正数 `--max-run-tokens`，不能与 `--resume-incomplete-stream`、其他开关对照或 `--baseline-source` 同用。

从 `core` 做离线自检，无须密钥。两组都在写完静态页后于第 3 个请求断流，须保留相同的工程版本和未知用量。关闭组应为 `interrupted`，开启组收到完整响应后仍为 `incomplete`，不能因为恢复成功就交付静态页。

```powershell
$out = '..\.validation\stream-ab-' + [guid]::NewGuid().ToString('N').Substring(0, 8)
& ..\.venv\Scripts\python.exe -B -X utf8 scripts/benchmark_web_quality.py --mode self-check --compare-stream-resume --timeout 1500 --max-requests 90 --max-run-tokens 1700000 --output $out
```

以下是真实付费对照，**不注入故障**。仅在确认新一对的费用和数据发送范围后执行。制作与裁判直连指定文件中的同一服务和模型；会发送题面、制作上下文（含本次隔离工程的代码与工具结果）及实机评审图。每组最多 90 次制作请求、1,700,000 Token 准入、1,500 秒，另各至多一次独立视觉裁判。Token 准入不是账单硬上限，缺少用量或单价时总费用未知。

```powershell
$out = '..\.validation\ice-stream-live-' + [guid]::NewGuid().ToString('N').Substring(0, 8)
& ..\.venv\Scripts\python.exe -B -X utf8 scripts/benchmark_web_quality.py --mode live --env-file ..\.env.rj-test.local --direct --case frozen-lake --repeat 1 --compare-stream-resume --timeout 1500 --max-requests 90 --max-run-tokens 1700000 --image-provider none --output $out
```

- 先查 `pairs[].comparable`。初始版本、模型、预算、实际开关或玩法种子不符时不计算差分。双方均有白名单 `requests.json`，可核对断流请求、重试和用量。
- `summary.<组名>.stream_recovery.main_interruptions` 计主任务的断流**次数**，包含二次断流，不计工具或裁判。`interrupted` 计触发断流暂停的**局数**。`first_delivery.accepted` 则要求正式交付证据，不取决于是否发生断流。
- `stream_resume_comparison` 比较独立成品达标；`stream_resume_evidence` 只在可比样本中统计双方断流、开启组断流、启动续作、收到完整响应和续作后正式交付。没有触发续作时不能推断其收益。即使双方都断流，发生时机和模型输出也可能不同，单对结果不是交付率增幅或真人偏好。

冰湖真实双组实测（2026-12-13）：两组均未断流，独立试玩 8/8、正式交付 0/2。记录区分了试玩页数不足、局内评审缺帧和阶段预算限制。

同题同预算复测（2026-12-13）：优化后重新生成两款，正式交付 2/2，旧版验收器复核一致。两轮独立试玩均为 8/8，本轮未触发断流续作或修复额度释放。

### 玩法验收契约（评测协议 8）

`web-quality-v1` 的生成提示会公开题目要求和本次种子。单智能体制作完整 Web 游戏时，也可以在需求中单独写一行：

```text
玩法验收契约：{"metric":"cargoShield","relation":"greater","seed":123}
```

`metric` 是只读游戏状态的字段路径，可用点号分层。`greater` 要求 A > B，`less` 要求 A < B，均只比较有限数值；`different`（默认）接受不同的数值或两个不同的非空字符串。布尔值不能当作数字。桌面和手机各自比较，任一端方向错误或两路相等都不能通过。重复声明、非法 JSON 和未支持的字段会在创建运行前报错。未写契约的旧式双端 A/B 路线请求仍按结果不同检查。

工程根目录的 `quality-routes.json` 按 `desktop`、`mobile` 分组，每端的 `A`、`B` 可填 `play_game.steps` 数组或含 `steps`、可选 `audio_check` 的对象。每条路线通过真实控件走完开始、操作、进展、结局和重开，并在唯一的 `choice-result` 步骤设置 `capture=true`，通过 `expect.source="state"` 和 `expect.path` 断言指定字段。两条路线不能只换标签而不改变玩家操作。

- 屋顶送信使用 `"delivery_routes":{"A":"express","B":"safe"}` 和 `"relation":"less"`。从通过的 `ending` 步骤读取 `delivered=true`、实际路线和正数最终用时 `deliveryTime`，不能用更早的计时值替代结算。
- 冰湖使用 `"wait_turn":true` 和 `"metric":"tileId"`。两路从同一开局做相同的首次右滑，只有 A 紧前一步通过真实按键或按钮 `wait-turn` 原地推进一回合。不能把向下滑行改名为等待，或仅靠延时取样。
- 运行时可先试玩已写好的一端 A/B。每任务共 12 个浏览器页面。单智能体 A/B 任务的预演和手动试玩都要为最终版本预留至少 6 页：每条路线 1 页，显式或可自动发现的音频复测、峰值性能补采样各按可能另用 1 页估算。只写一端时按两端相同估算；尚未写路线时按双端各一条 A 含所需补测估算。已用页数不会随改版或恢复会话清零。`diagnostics.route_evidence[].pages` 记录每批前后用量、上限及预演时的预留量。
- 若某端完整 A/B 预计超过 3 页，首轮及改后复验优先用每路 1 页的玩法预演，保留原本的输入、状态断言和落点截图。例如双端成品需要 8 页时，首轮和改后复验各用 2 页。`preview_only` 报告单独保存在 `choice_previews`，不得用于交付；收尾仍须实跑当前版本的完整路线及所需补测。
- 若一端两份报告已齐且实测不符合契约，制作 Agent 会收到修复提示。玩法源码或数据修改后，制作阶段剩余至少 90 秒且额度允许时，自动复验首个失败设备一次。要求从开局到 `choice-result` 的输入和断言不变；按结算比较的 `delivery_routes` 要求整条路线不变。只改路线不会触发这轮复验。`diagnostics.route_evidence[].recheck` 记录原版本、设备、前后结果和本次判定。它只描述该端，不免除最终双端验收。
- 收尾检查引擎校验、实际运行、四条路线和本次成品要求。仅复用同一运行、工程版本、验收清单哈希及路线参数下且报告与截图校验通过的证据；缺失或损坏才补测。有效的失败报告会反馈给制作者，不会自动反复重抽。任务的 `diagnostics.route_evidence` 记录每批复用、重放和缺失的路线。

独立评测仍按原题和指定种子启动新浏览器重放四条路线，不复用制作方的通过结论。路线和只读状态由作品提供，结果仍需结合玩法画面与人工试玩解读。

成品设计检查用保存的 A 路线取高潮帧：`purpose="climax"`、`capture=true`、断言通过，且 `label` 与 `game-design.json` 的 `climax_label` 完全相同。制作时会提示标签错配。另录的试玩不能替代保存的 A 路线；通过的 B 路线仍可证明设计中的失败条件。没有 A/B 契约的普通制作沿用原有取帧规则。

P0 素材的可见路径、通过的 `expect.check_id` 和 `purpose="core"`、`"peak"` 或 `"climax"` 必须落在同一张局内截图。未指定 `check_id` 的槽位才按 `gameplay_label` 匹配。比如 `cross` 断言在 `choice-result` 上，就应在该步标记用途并截图，不能只标前一步 `wait-turn`。探针对 `pointer-events:none` 的素材临时复查中心点命中，再恢复原样；这不是逐像素遮挡分析。

有视觉量表要求时，若玩法允许安全试错，建议首轮双端 A 在 `choice-result` 之后拍一次受阻，再拍紧接着的成功操作。例如滑到岸边后再次向右，断言 `expect={"area":"feedback","source":"state","path":"turn","operator":"unchanged"}`，再向上并断言玩法状态变化。两步均用真实输入并 `capture=true`；保留原来的 `core`、`peak`、`climax` 和五类流程断言。截图有余位时，运行时会优先保留反馈动作及其下一步。禁用控件、没有实际派发的输入、单纯等候都不能作为这组对照。状态未变不是失败的充分证据，仍须看图确认。

要求视觉量表的单智能体 A/B 任务在最终引擎检查和四路回放通过后，若有 `review_playtest` 权限，会优先送审缺少本版量表设备的 A 路线局内画面。若只有 `feedback` 为空且其他分项仍允许达标，优先找同一任务、同一版本、同一契约中未评审且带受阻与恢复对照的合格局内报告。

没有可复用报告时，可用剩余页数为该端另拍一次：另起场景名，用 `feedback` 的 `unchanged` 断言接带状态变化断言的 `core` 操作。两步均截图，手机用触控，桌面用键鼠。补拍只用 1 页，不填 `audio_check`，不自动复测音频，不增加任务上限，也不代替原四路。`diagnostics.route_evidence[].visual_attempts` 记录送审设备和证据 ID。每份证据至多自动送审一次，已有低分不重抽，缺项或空分不放行。两端须分别达到 8/10 且无零分，独立裁判不能替代制作端量表。

独立视觉裁判的每项 `frame` 可填一个完整帧名，或在比较多帧时填非空字符串数组。每个名字都必须来自本次 `review_frames`；空数组、嵌套数组、未知帧均不计分。证据不足时用 `score=null`，不补零分。协议升级不改写协议 6 冰湖实测。

**独立视觉输入 v2** 与生成协议编号分开记录。`visual_input_version=2` 在同一次裁判请求中发送原来的 16 帧总览，以及手机 A 的选择前、选择结果和手机 B 的选择结果三张 390×844 原始 PNG。帧标签仍来自拼图。手机字形和遮挡以原图判断；输入图像增加，可能增加裁判输入用量。`review_originals` 记录帧名、宽高和 SHA-256，校准时逐张核验，拒绝混合输入版本。旧报告没有版本字段，按仅用拼图的 v1 读取。新旧分数不可直接相减；要比较需用同一输入版本重新评审两组，不改写归档。

#### 验收后视觉精修

`agent.web_delivery_polish` 依赖 `agent.web_playtest_polish`，两项默认开启。原生单 Agent 在完整 Web 游戏通过验收后，最多尝试一次隔离改版。先处理成品量表的 1 分项，优先手机布局和可读性。成品满分后可继续针对[局内美术五项](web-art-direction.md)中最低且低于 4 分的一项精修。独立裁判的 `hud` 等分项不参与制作或选版。单独测 `--compare-playtest-polish` 时两组均关闭验收后精修，以免把额外请求混入原有诊断实验。

- 按原路线、音频、性能和项目基线预估复验成本。12 页不够、任务输出余量少于 12,200 Token、剩余时间不足 `90 + 12 × 预计页数` 秒、没有步骤或工具权限时跳过。配置了运行预算时，至少要有 36,000 可用 Token，模型账本仍逐次核准。关闭整次运行上限时，仅双端均有完整美术评分才尝试。独立目标验收、固定版本验证、整次暂存工程和特殊模板验收流程不叠加试改。
- 最多一次制作请求和两次制作端视觉评审。只改一份已读的工程文件，最多四处局部替换。可调整 CSS、保持视口和尺寸的独立 SVG、已有场景 JS 或 MJS 的 Canvas 绘制语句。SVG 只接受绘制节点，排除事件和外链。脚本用语法树核对绘制范围、函数与分支，拒绝改动游戏逻辑、输入和状态。
- 重做引擎检查、项目基线、原种子原路线和双端同组选帧评审。开局和逐步状态须一致，不得新增控件裁切、丢失可交互按钮或把合格的手机触区缩到 44px 以下。目标项须提分，其他已评项不得下降或缺失。原扣分区域须有实际像素变化，有美术评分时还要核对相同标杆和同帧证据。当前版本全体验收通过才发布。并发改动、平分、退化或证据不足均保留原版。
- `diagnostics.visual_polish` 记录 `skipped`（跳过）、`retained`（保留原版）或 `adopted`（采用新版）、原因、前后分项和页数。基准产物在 `generation.delivery_polish` 汇总。原始试玩及实际用量不因弃版而清零。

#### 选帧与首次交付统计

协议 8 修正独立评审拼图：每条路线依次展示开局、选择前、选择结果、结算。七张步骤截图优先保留显式指定帧、专用落点证据和局内关键帧，剩余名额先给结局断言，再给一般断言。没拍到结局步骤时，末列用重开前最后一张普通画面，不用重开后的新局或附在报告末尾的连拍拼图。只有连拍而缺少真实选择结果帧时不送审。取帧和裁判输入发生了变化，不把新旧视觉分直接相减。

`summary.<组名>.first_delivery` 按全部计划任务计算单次运行正式交付率：须整次运行 `completed`，预览使用的 `current_delivery` 接受本次运行、本次最终版本，且重新核验的交付证据通过。同一任务内允许自动修复，不包含另开任务或人工补救。`offered` 是收到项目回归修复机会的次数；`repaired` 要求工程版本变化且同轮最终版全部冻结基线通过；`accepted_after_repair` 还须正式交付。未触发时 `recovery_rate=null`。独立浏览器和视觉裁判另算成品质量，不能用局内通关代替正式交付。`summary.<组名>.usage` 分列制作和独立裁判 Token，单位合格成品用量包含失败样本；用量不全或没有合格成品时不计算单位消耗。

#### 冰湖的落点证据

同一设备从开局到 `choice-result`，去掉 A 独有的 `wait-turn` 后，两路的玩家输入必须逐项匹配，包括操作目标、组合键和 `duration_ms`。滑行距离可以不同，不能据此为同一次输入设置不同的时长。时长不符会指出设备、步骤和 A/B 的实际值，不自动改写路线。

两条预演路线都在通过的 `ending` 步骤观测到 `phase="won"` 和正整数 `turn` 时，如果等待路线用时更多，制作 Agent 会收到实际回合数和关卡建议。比较只针对这两次走法，不推断最短解，也不改变通过条件。设计时应让玩家在行动前看见等待能换来什么，并在另一个局面给立即行动留下优势。

`window.__ruojingInspect()` 从开局起返回 `mapId`（底图标识）、`tileId`（所在格标识）、`turn` 和 `slides`（非负整数）、`sliding`（布尔值）。标识用整数或非空字符串。等待和右滑分别推进一回合；等待不改变位置和滑行次数，右滑使 `slides` 从 0 变为 1。滑行期间保持 `sliding=true`，实际停稳再改为 `false`。回放最多等两秒，间隔 100 毫秒确认两次落点、回合和滑行次数一致。

给固定棋盘的可见格子标 `data-rj-tile="格子ID"`，给实际角色元素标 `data-rj-player`。回放自动为开局选择、等待后、首次滑行后预留截图，仍受七张步骤关键帧限制。它用浏览器测得的角色中心定位格子，再对照 `tileId`、同一端的棋盘布局、起点和落点的截图变化。只有状态和画面均一致，且 A/B 的实际落点不同，才接受这项选择。纯 Canvas 单层绘制、自由滚动地图等没有这些可核对元素的作品无法用这项专用检查证明落点；它不是通用图像识别，也不评判玩家是否觉得有趣。

首次滑行的 `choice-result` 如标了 `burst=true`，回放在派发输入时并发请求首帧，不等截图完成才松开按键或触点；其余三帧在等待停稳后采集。首帧不保证拍到每种动画，也不能用来判定落点。真实落点仍来自单独的稳定帧和观测。另试一次「立即右滑、再右滑」可以检查同回合能否追平等待收益，这不是新增的强制路线。

#### 搜索能替代核心决定的走法

原生单 Agent 制作 Web 游戏时，`web_decision_probe` 开启且识别到玩法取舍或保存了显式 A/B 契约（送达计时 `delivery_routes` 除外），运行时会尝试从已通过的带种子通关路线找替代走法。显式 A/B 在同端两路通过后搜索 A。用 `label=choice` 标关键输入，主动等待用 `wait-turn`；在 `label=choice-result` 做状态断言，若决定当步生效，可直接在这一步标 `purpose=core`。在 `expect.area=ending` 断言通关，结果和结局两处都截图。

游戏需有真实的 `phase`、整数 `turn` 和开局即可观测、通关后增加的数值收益（例如 `score` 或 `collected`）。若 `choice-result` 明确断言累计代价 `breaches`、`leaks` 或 `damageTaken`，则按越少越好比较，无须增加人工分数，开局、检查点和结算均需有该数值。未知方向的自定义指标不同不能作为等价证据。

最多用路线中后续两种不同操作分别替换关键输入，保持后续输入不变。按同回合的结算收益和剩余生命、能量等资源判断是否追平。中途不同但结算追平也会反馈给制作 Agent。只有修改玩法文件后才按原输入复验一次；关闭 `web_decision_recheck` 仍保留首轮反馈。共用每任务 12 页额度，制作阶段至少保留 6 页及已知正式路线所需的更高额度；额度紧张时只预演一端，必要时复用终验原路，预算不足则跳过。搜索和复验的额外报告不计入交付，不增设 C 路线硬门槛。

`diagnostics.strategy_search` 中 `substitute` 表示直接追平，`rejoined` 表示中途不同仍追平，改后 `different` 只表示旧反例不再追平。`regressed` 表示原解退化，`unverified` 或 `stale` 不可当作修好，`not_found` 只覆盖实际试过的候选。

改后为 `different` 时，`recheck.prechoice_text` 比较初始页和关键决定前各步已采集的页面文字。`unchanged` 提醒核对新条件是否看得见；`changed` 只表示文字变了；缺失、全空或可能截断为 `unverified`。不读取决定后的提示来证明玩家能提前预判，不额外开浏览器，不据此打分。

#### 首次选择与失手后的教学

同一策略搜索中，两路同开局、同回合通关且结算收益有明确高低时，`diagnostics.strategy_search.teaching` 分别记录 `first` 和 `retry`。`first` 在派发关键输入前只看视口内可见文字和可操作按钮，寻找带效果的动作提示，或比较缺口与按钮增量。`retry` 只用较低收益路线在关键操作和 `choice-result` 后新出现的重试提示，不能回填 `first`。初始画面不一致、只有一条可信路线、收益与资源互有得失时不作教学判断。

`guided` 表示指向两路中较高收益操作，`misdirected` 表示指向较低收益操作，`unclear` 是没有唯一线索，`unobserved` 是选了未实测的其他操作。`unclear` 和 `misdirected` 可以触发一次给制作者的教学建议。优先修复能追平的替代走法；修复后若仍在制作阶段且预算足够，再检查教学。复用 `web_decision_probe`、`web_decision_recheck`、页面额度和交付预留，不新增验收门槛。

修改网页内容或样式后，按同一设备、种子与原操作复验一次。`teaching.recheck.result` 只有在原路和替代路线各自的逐步观测状态保持不变时才采纳新的方向判断；`changed_play` 说明不能把变化归功于教学，`unverified` 或 `stale` 不能认定修好。仅改路线不触发。运行时用已实测的路线核对预测，不额外开一条“玩家”路线；离线对照另外在新页面派发预测的首个操作。这不是对真人理解程度的评分。

### 改后自动复验对照

`agent.web_decision_recheck` 默认为 `true`。关闭后仍会探查普通游戏的首次选择，或试玩显式契约并反馈首个失败；仅停用改动后的额外复验，不降低最终验收标准。`--compare-decision-recheck` 在同一份冻结源码上运行关闭组 `baseline` 和开启组 `candidate`，不能与 `--baseline-source`、`--compare-playtest-polish` 同用。

在 `core` 下先做离线自检。它检查开关传递、参考路线和静态页反例，不请求模型。要验证冰湖修改前后的真实浏览器行为，运行 [冰湖脚本模型回归](agent-game-quality-research.md#从发现同值到改后复验)。

```powershell
..\.venv\Scripts\python.exe scripts/benchmark_web_quality.py --mode self-check --compare-decision-recheck --output ..\.validation\recheck-self-new
```

仅在确认服务地址、模型和用量预算后运行付费命令。通过本地环境设置 `RJ_TEST_URL`、`RJ_TEST_MODEL` 和 `RJ_TEST_KEY`，不要把密钥写进命令、聊天或报告。下面示例只跑冰湖一对，即两次生成。每次分别设置 900 秒、40 次制作请求和 500000 个制作 Token 的预算；每件产物另有至多一次视觉裁判请求。Token 预算不等于账单硬上限。省略 `--case` 和 `--repeat` 会扩展到 40 次生成。

```powershell
..\.venv\Scripts\python.exe scripts/benchmark_web_quality.py --mode live --case frozen-lake --repeat 1 --compare-decision-recheck --timeout 900 --max-requests 40 --max-run-tokens 500000 --output ..\.validation\recheck-live-new
```

`report.json` 的 `recheck_comparison` 按题目和重复轮次配对，核对实际开关、模型、种子、初始工程、请求和运行预算。配置不符的配对标为不可比。`summary.<组名>.recheck` 分开统计玩法文件变动、自动复验和独立验证修复。修复率只以首个失败设备上有可比实测值且选择关系不成立的作品为分母；没有这种反例时为 `null`，缺图、不同起点、单纯重开断言失败不算。分子要求玩法文件有改动、保留该端原输入及断言、同一最终版本通过独立双端 `choice` 回放。运行时复验通过本身不计分，选择修好也不等于整款交付通过。

合格交付率按全部计划任务计算。每个合格成品的 Token 和估算费用包含失败任务和独立裁判，缺用量或没有合格成品时单位用量未知；未填单价时费用未知。只有一对或没有触发自动复验时，不能推断它提高了自主修复率。

### 成品质量与评分

新版判定器用 A 路线采集响应、峰值 HUD、触控尺寸、音乐与音效、前后帧变化、设计断言、资源和性能。附加 `--image-provider dashscope` 或 `--image-provider openai` 可以单独跑启用生图的配对分组。两组共用 `RJ_TEST_IMAGE_KEY`，可选 `RJ_TEST_IMAGE_URL` 和 `RJ_TEST_IMAGE_MODEL`。报告分别记录声明的 P0 素材数、实际局内可见数和覆盖所有 P0 的作品数。生图密钥只保留在进程内存中。

`report.md` 展示逐题门槛、实际采用的模板、五项评分、总分、时长和费用。`report.json` 附来源指纹、预算、配对结果及分母。每个产物目录有试玩证据、可重开的工程和实机拼图。分项 0 分表示可观察缺陷，1 分表示部分达到，2 分表示达到。证据不足时记未验证。高档量表门槛为至少 8/10 且无 0 分项。模型费用需同时提供 `--input-price`、`--output-price`（每百万 token）且调用用量齐全。生成与裁判模型价格不同时，总模型费用暂记未知。生图费用以服务账单为准。

校准输入是 JSON 数组。每条含 `result`（相对该 JSON 的产物 `result.json` 路径）和 `reviewers`（至少两位独立评审的名字映射至通过/阻断布尔值）。出现分歧时提供 `adjudicated`。评审先盲看实机证据，再录入结论。校准会核对拼图哈希并拒绝重复样本。发布目标为至少 20 份包含合格和不合格作品的样本，一致率 ≥80%，同时公布误放与误拦。

```powershell
..\.venv\Scripts\python.exe -B scripts/benchmark_web_quality.py --mode calibrate --labels E:\rjq-human\labels.json --output E:\rjq-calibration-new
```

默认单智能体在完整 Web 游戏收尾时会检查实际版本的 `engine_validate`、`engine_run`、桌面键鼠与手机触控试玩。每端需覆盖开始、操作、进展、结局或里程碑、重开，并且至少一次操作改变了可观测的玩法状态。只在测试页或预置镜头中出现的行为不能计入。证据不足时运行显示 `incomplete` 和原因。通过记录进入版本历史与试玩页。[运行时判定](../core/ruojing/runtime/agent_delivery.py)

## 内置网页小游戏 Skill 的配对对照

`core/benchmarks/web-game-v2.md` 保存上一版「网页小游戏」正文，v1 原件也保留。以下命令让同一个网页小游戏工程师完成五道任务的 v2/v3 对照。两组都从真实专家入口开始，交付后由独立浏览器判定器操作游戏。先配置下文的评测模型环境变量，并选择一个新的输出目录。手机暂停时的负向移动支持检查已被禁用的方向键，恢复后仍要求实际移动并获胜。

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

**MCP 参数按需加载。** `--compare-agent-setting deferred_mcp_tools=true` 让候选组开启。`mcp_discovery_rounds` 统计提出 `mcp_list_tools` 的模型轮数，`mcp_list_output_chars` 统计实际返回模型的目录和参数字符数（不重复计算断点回放），`mcp_call_attempts` / `mcp_call_errors` 是调用尝试和失败次数，失败不等于选错工具。常规 Web 题在隔离空间运行，不会自动共享个人 MCP；零发现、零调用不能作为节省或选择准确率的证据。

2026-12-12 离线对照：在 `core` 目录执行 `& ..\.venv\Scripts\python.exe -B -m pytest tests/test_deferred_mcp_tools.py::test_controlled_mcp_pair --basetemp=E:\rjpt-mcp-pair -p no:cacheprovider -q -s`。两组用同一 Web 专家和脚本模型，通用低频工具开关关闭。脚本从工具描述选择导出操作、从参数定义读取必填字段，再核对模拟服务实际收到的名称与参数。三对都恰好调用一次正确目标，不能推断真实模型的误选率。表中为本地 `estimate_tokens` 对每次请求的估算，非服务商账单。

| 目录规模与候选路径 | 首请求输入（关 → 开） | 目录字符（关 → 开） | 累计输入（关 → 开） | 远端列举次数（关 → 开） |
| --- | ---: | ---: | ---: | ---: |
| 2 项，按用途直查 | 7,909 → 7,849 | 635 → 400 | 24,150 → 24,078 | 1 → 2 |
| 24 项，按用途直查 | 7,909 → 7,849 | 7,445 → 400 | 27,866 → 24,078 | 1 → 2 |
| 24 项，先浏览再按名称查 | 7,909 → 7,849 | 7,445 → 1,337 | 27,866 → 32,841 | 1 → 3 |

直查两组均用一轮模型发现工具。先浏览的候选组多用一轮模型请求，重复输入上下文的开销超过了目录缩短带来的收益。远端列举次数包括执行前核对，核对本身不调用模型。

**离线回查。** 在仓库根目录执行 `& .\.venv\Scripts\python.exe -B core\scripts\benchmark_history_lookup.py --runtime`，对比顺序分页、实验脚本的字面检索和原生工具。`runtime_correct` 要求按指定角色和关键词调用 `history_search(order="latest")`，只取首条，再按 `excerpt_start` 调用 `history_read` 核对原文。没有命中时须区分确实没有记录与索引不完整。

2026-12-12 在 Windows 上复跑两次压缩的固定合成记录。每题最多 3 次访问，5 道有原文的题里，顺序分页每页 1000 / 4000 字符分别找回 1 / 3 条；原生工具两种页长均找回 4 条，其中包括较早的 Godot 骨骼观测。两种方案都没能用“移动端重置计步”找回“手机重开实测”；另 1 道不存在的记录均正确返回空。原生工具对当前窗口内的题也执行检索和回读，顺序分页组直接使用可见内容。实验预先给定关键词，未调用模型，不代表实际交付率或 Token 节省。

**任务历史检索与工作便签。** 用 `--compare-agent-setting task_continuity=true` 让候选组开启，基线默认关闭。报告中的 `history_search_calls`、`history_read_calls`、`task_note_calls` 统计工具发起次数（含失败调用，便签含查看与删除）；`history_sources` 和 `history_index_errors` 分别统计成功压缩时写入的来源条数与索引写入失败次数。旧报告未记录的指标按未知处理。先确认任务确实发生过压缩，再对照原归档回读次数、累计输入 Token、交付率和退化断言；工具定义与便签也占上下文，短任务未必受益。

**长工具输出结构摘要。** 用 `--compare-agent-setting tool_output_synopsis=false` 让候选组关闭摘要，基线保持默认开启。配对报告列出超限后成功保存的工具输出数（`tool_outputs_saved`）、其中采用通用结构摘要的次数（`tool_output_synopses`）以及发起 `read_tool_output` 的次数（`read_tool_output_calls`，含历史回读和失败调用）。前两项不统计后续历史裁剪。结合累计输入 Token、成功率和退化断言解读；差值是关闭组减开启组。缺少计数的旧报告不按零次计算。

离线核对只度量单条回执：对 `fog-tide` 和 `merge-drop` 的 `src/main.js`、`merge-drop` 的 `playtests/rules.json` 分别执行 `read_file(limit=4000)`，另加入中段重复报错的合成日志和 360 条检查中第 181 条失败的合成试玩报告。在 12000 字符上限下，关闭与开启时五份预览合计分别为 60000 和 10761 字符，按运行时估算分别为 16606 和 3051 Token。两份合成回执的中段失败线索从 0/2 可见变为 2/2 可见。该对照没有调用模型，不能据此推断实际回读次数、整轮费用或交付率。

在 `core` 下执行 `python scripts/benchmark_web.py --help` 可查看 Agent 策略登记表，包括各项默认值、阶段和现有对照证据。登记表支持开发中、实验、稳定、弃用和已移除五个阶段。配置默认值和命令行可对照的开关均取自 `ruojing/agent_features.py`。稳定策略仍可以参与对照。已移除的条目只保留历史证据和旧设置兼容信息，不能作为对照参数。原会话续跑和自动 Web 直出维持默认关闭。已有三轮直出实验的结果见[真实配对记录](token-efficiency.md#2026-11-14-第三轮直出对照)。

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

2026-11-20 用指定网关的 `gpt-6.2-astra` 跑完上述三轮。原始开启组交付 5/6，关闭组 3/6，四次中断均有传输错误。固定运行时并补齐六对后，两组各交付 6/6，分别通过 240/240 项独立断言。开启组 6 次均未触发收尾提醒，因此这批数据无法估算提醒节省的 Token。

### Harness² 启发的提示词试点

参照 Harness² 的 Propose–Probe–Compose，在重开修复题上分别测试共享编辑工具指引和网页工程师提示，记录文字进入哪些已完成请求，再冻结组合，和基线配对执行两道留出题。最多 8 次独立执行，每次最多 8 次请求、80,000 个准入 Token，制作阶段限时 120 秒。受控模式的回复器对所有组执行相同逻辑，只掌握一条重开修复。

从 `core/` 使用 PowerShell 执行，输出使用一个新目录。

```powershell
$pilotOutput = 'E:\rjp' + [guid]::NewGuid().ToString('N').Substring(0,6)
..\.venv\Scripts\python.exe -B scripts/benchmark_restart_pilot.py --mode controlled --output $pilotOutput
```

2026-11-25 的受控试验有 20 次本地回复、0 次外部模型调用。四次开发执行各通过 40/40 项检查，最终工程修订相同。两道留出题双方分别通过 38/40 和 53/64 项，两组失败项也相同。真实模型的对照入口为 `--mode live`，从环境读取 `RJ_TEST_URL`、`RJ_TEST_MODEL` 和 `RJ_TEST_KEY`。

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
