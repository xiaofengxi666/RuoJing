# 工作空间与长周期创作

若境以现有项目 ID 作为 WorkSpace 标识，不另建一套项目体系。工程文件、资产、运行检查点、项目记忆、专属技能及常驻任务归属于同一个项目。不同项目可以并行制作，同一项目的运行通过现有项目锁顺序执行。

「专家团」支持一个项目内的多个聊天，默认续接当前聊天；新聊天继承当前话题的交接摘要，重新打开项目恢复上次选择。聊天关联、上下文预算和持久化范围见[项目聊天与上下文续接](project-conversations.md)。

本设计参考本地 PilotDeck 的 `README.zh.md` 中 WorkSpace、白盒记忆、智能路由与 Always-on 的产品说明。未读取、复制、移植或依赖其实现源码；这里的 Python / React 实现基于若境原有的 Storage、Team、Library 和恢复日志独立编写。MCP 服务端使用通用的官方 Python 协议 SDK，与 PilotDeck 无运行依赖。

## 项目边界

在项目详情的「工作空间」管理共享范围、专属技能与常驻任务。

| 资料 | 保存与使用规则 |
| --- | --- |
| 工程文件与资产 | 沿用项目自己的源码位置、资产目录及版本历史，不改变外部工程位置 |
| 专属技能 | 保存于项目 `workspace.json`，支持新建、修订、启停、删除、按需或常驻加载；不进入其他项目的候选目录 |
| 白盒记忆 | 保存于项目 `memory.json`，记录原始来源、修订、启用状态、生命周期及使用记录 |
| 项目聊天 | `conversations.json` 保存聊天选择与交接摘要；需求、结果及工具过程沿用原运行记录 |
| 常驻任务 | 保存于项目 `automations.json`，包含执行次数、待派发记录、运行关联和最近 50 次结果 |
| 共享资料 | 项目分别选择是否自动引用共享技能、个人偏好、公共知识及已启用的 MCP 工具 |

**新项目默认关闭四类共享。** 内置游戏制作规范仍然可用。明确为一次任务选择的共享技能会冻结到该任务快照中；这不会打开项目的自动共享，也不会读取另一项目的专属技能。知识仍然遵守原有发布状态、引擎、角色、来源启用及本次知识开关。

升级前没有 `workspace.json` 的项目按原有共享规则读取，界面显示迁移说明。保存项目边界后转为明确的项目配置。不会自动复制全局资料或改写旧运行的参考内容。

工作空间是应用内的资料和调度边界，不是操作系统容器。启用外部 MCP 后，第三方服务仍按其自身文件与网络权限工作；若境不声称能隔离第三方进程。

Windows 下的执行日志、运行锁和原子写入使用系统扩展路径格式访问磁盘，不截短项目目录、文件名或运行编号。工程深层文件的读写、冲突检查、版本快照、恢复和 ZIP 导出同样支持超过传统 260 字符限制的路径；界面和存储记录仍保留原有位置。第三方引擎的路径限制由其自身实现决定。

### 游戏体检

「游戏体检中心」按需读取工程目录和最近一次交付。检查结果按问题、待复验、未验证、已通过、不适用分组，不把历史通过或静态校验当作当前版本已可玩。收到运行、文件、构建或恢复事件后，已显示的体检会失效。草稿只交给输入框，不会自动派工。模型和工具是否可用仍由「任务环境检查」负责。[体检和真人首局观察](usage-guide.md#游戏体检与首局观察)

### 技能沉淀

「工作空间 → 项目专属技能 → 从已完成的制作沉淀」选择一次已完成的运行，点击「提炼技能草稿」：

- 用总结模型调用一次，材料只取这次运行的需求、计划、验收标准、任务与验收结论、团队记录、用户在运行中的修正和交付说明（最多 12000 字），并附本项目已有技能名称以避免重复。不读取其他项目或共享资料。
- 模型可以判断没有值得沉淀的方法，此时只显示原因。返回内容经与手动技能相同的校验，未知专家 id 会被丢弃。
- **草稿不会自动生效**：填入技能编辑器，由用户核对、修改后保存。保存时记录 `source_run_id`，界面显示「沉淀自运行 …」；之后编辑技能保留来源，来源必须是本项目的运行。
- 只能从状态为「已完成」的运行提炼；失败、未完成或其他项目的运行在调用模型之前即被拒绝。
- 不在后台自动调用模型，避免产生用户不知情的费用。提炼调用的用量记入项目的 `usage_extra.json`，在「用量与成本」中显示。

## 可追溯记忆

「版本历史 → 项目记忆」支持手动记录、修改正文、停用、标记解决或被取代，以及恢复历史修订。修订与回滚均追加版本，不改写原始来源与已经执行的运行快照；保留最近 50 个可回滚修订。

每条记忆可以查看被哪些运行引用，以及引用的修订号。任务的「本次参考」同时显示工作空间配置版本、项目记忆版本和技能/知识快照。修改正文或回滚须提交 `expected_revision`，过时写入返回 409。自动归纳仍使用现有的带来源运行事实，不额外调用模型猜测用户偏好。

### 混合排序与影子评测

在「设置 → Agent 运行 → 高级设置 · 对照实验」中，建议先单独开启「项目记忆影子评测」。两种排序使用同一项目、查询、时间点与预算，只有原排序的正文送入模型。再打开「项目记忆混合排序」才切换实际入选结果。两项都关时不读写热度统计；只开混合排序时不生成影子报告。项目记忆总开关关闭时不召回。

`hybrid-v1` 在相关性、规则匹配、版本有效性与去重约束下，按 65% 来源置信度、25% 最近明确确认的新鲜度、10% 当前修订的入选频次计算权重。确认时间按 30 天半衰，单纯启停不会刷新确认。8 次入选后热度封顶；改动正文后的新修订不继承旧修订的热度。默认项目上限 8 条、共用 6000 字预算，容量允许时为相关用户修正保留位置。召回不是删除或改写，既有运行继续使用已冻结的内容。

项目目录中的 `memory_recall.json` 仅保存最近 128 个去重运行的实际入选 ID 和修订号，不存正文，不统计全局记忆、预览、影子候选或重复恢复。统计损坏时按无热度检索，保留原文件。`memory_evaluation` 记录项目条目 ID 的两套顺序、采用的排序、交集、入选集合变化与修正数量差，不向模型注入第二份正文。

「版本历史 → 项目记忆」汇总最近 100 次有项目候选的有效对照。列表变化包括仅顺序变化，集合变化只看成员，用户修正差值为混合减原排序。统计的是被选进上下文的次数，不能证明模型采用了某条建议，也不能证明交付质量提升。

### 项目规则变更

在「版本历史 → 项目记忆」为已启用的设计决定或用户修正点击「追踪为规则」。从正文中选取 2–48 字的连续主题，例如从「跳跃高度为 2 格」中选「跳跃高度」，不要把会变化的数值选进去。每个项目的同一主题只能追踪一次，默认不追踪任何条目。

记忆开启时，后续运行结束后按标点分句检查用户原话。原始需求须同时出现主题和「改为」「取消」等变更词或赋值符号；运行中的项目级补充提到主题也会进入候选。跳过带问号的问句、与现行规则相同的表述、已撤回的补充、系统合成消息和「仅本轮」片段。这是本地词组匹配，不调用模型，也不能识别所有同义表达或判断两句话是否真的冲突。

例如补充「跳跃高度改为 3 格。保留键盘操作。」时，本轮仍以用户最新指令为准。第一句进入「待审规则变更」，第二句照常作为项目修正。审核前不会用第一句覆盖旧规则；新聊天上下文和交接摘要会遮盖对应的变更原话，原运行记录仍可查阅。

- **替换规则**：核对原话和当前修订，采用整句或包含主题的连续原文摘录（最多 1200 字）。保留记忆编号，追加修订，记录来源运行、消息及确认生效时间。历史采用记录只代表当时的约定。
- **仅撤回旧规则**：将旧记忆标为已被取代，不采用新要求，并关闭该规则的其他待审提案。**忽略提案**只关闭这一条，旧规则不变。来源不可核实时只能忽略。
- **停止追踪**：关闭该规则的待审提案，原记忆仍可参考。恢复已启用的历史修订会恢复当时的追踪主题，但不会重开已处理的提案。审核和回滚不修改游戏文件，也不改写已有运行快照。

检索时优先匹配需求中明确提及且无需核对的追踪主题。用户修正的时间衰减系数最低为 0.5；保留首条命中后，条数和字数允许时，为另一条相关用户修正预留一个位置。默认仍是最多 8 条、正文合计 6000 字，不增加模型调用。

### Dream 记忆整理

长周期项目会反复沉淀相近的决定与问题。Dream 在项目空闲时整理记忆，也可在「项目记忆 → 立即整理」手动触发：

- **只合并同类重复**：用户修正仅在正文完全相同时才视为重复，避免误合并只差一个数值的要求。设计决定、否定方案、历史问题分别按中文双字词 / 标识符集合判断，Jaccard 相似度 ≥ 0.8 或一条完整包含另一条时视为重复。不跨类别合并，不改写任何正文，不调用模型。
- **保留优先级**：追踪中的规则、用户手动记录或亲自修订、回滚过的记忆只会作为保留条目，不会被合并掉；其余按较新、较完整的条目保留。
- **可追溯**：被合并的条目状态变为 `merged`，记录 `merged_into` 与 `dream_id`，作为新修订追加到历史中；不再参与新任务检索，已开始运行的快照不变。单条可以「重新作为参考」。
- **一键回滚**：每次整理生成一个批次（保存在项目 `memory_dreams.json`，保留最近 20 批）。回滚以追加修订的方式恢复整理前状态；整理后又被用户改过的条目会跳过并在结果中列出，不覆盖用户的新修改。
- **空闲触发**：常驻调度器每分钟最多检查一次；仅当全局记忆开启、工作空间的「Dream 记忆整理」开启（默认开启）、项目没有进行中 / 待确认 / 待恢复的运行、记忆自上次检查后有变化且最近 10 分钟没有新增或修改时才整理。与常驻任务一样只在 Core 运行期间执行。

## 路由与恢复

智能路由复用若境已有自动安排能力：先读取项目并形成验收计划，按任务范围选择单一制作专家或多专家协作，再按现有任务模型配置选择规划、局部制作和复杂制作模型。能力不足时可升级执行路径；保留试玩、QA、失败恢复与用量记录。详见 [自动安排](automatic-routing.md)。

所有入口进入同一 `TaskGateway → Team` 链路，使用相同的项目边界、上下文快照、路由与验收规则。幂等键由项目、入口和请求编号共同确定；相同编号和内容返回原运行，不重复开始制作；相同编号但不同内容返回 409。首页、专家团、画布自由需求及节点执行均自动携带请求编号；未收到成功响应时，同一内容重试沿用编号，标签页刷新也会保留。浏览器只保存内容摘要和编号，不保存需求正文；浏览器存储不可用时退化为页面内保留。未提供编号的旧客户端保持原行为。详见 [运行可靠性](runtime-reliability.md)。

## Always-on

常驻任务在 Core 的生命周期内每 5 秒检查到期工作，关闭网页不影响它。Core 退出或电脑休眠时不会执行；重启后读取磁盘状态并恢复。它不自动安装系统服务，也不自动启动电脑。

- 支持指定含时区的首次执行时间、一次性任务或 60 秒至 7 天的固定间隔。
- 每项任务最多派发 1–1000 次，默认一次；每个项目最多 50 项常驻任务。每轮继续遵守现有 Agent 步数与修复预算。
- 项目已有运行、等待批准或待恢复工作时，不继续堆积队列。错过多个周期合并为一次到期执行，不补发每一个旧周期。
- 派发前写入待执行记录；运行保存后才确认派发。中间重启会复用同一个幂等编号，避免重复创建运行。工具副作用继续由原有恢复日志处理，无法确认的写入仍需要用户核对。
- 失败、未完成、取消、等待计划确认或需要人工恢复时暂停后续派发。处理关联运行后可恢复未达次数上限的任务。
- 暂停常驻任务只影响后续派发；停止当前制作需要取消对应运行。
- 调度器以操作系统文件锁选出一个所有者。共享同一数据目录时，应使用一个 Core 承接所有前端写入，不将 JSON 存储当作多节点数据库。

### 成果汇报

常驻任务的每次运行结束（完成、失败、未完成、取消）或进入需要人工处理的状态（等待确认计划、等待恢复）时，Core 在项目数据目录的 `reports/` 下写入一份 Markdown 汇报，并在常驻任务的执行记录中关联文件名。汇报只整理运行记录中已有的事实，不调用模型：

- 运行编号、第几次执行、结果、起止时间与后续安排（下次执行 / 暂停原因 / 已达上限）；自动安排时附执行路径。
- 执行要求、交付说明、需要处理的错误。
- 各任务状态及 QA / 体验验收结论，未解决的验收问题（最多列 20 项）。
- 本轮工程版本相对上一版本的文件改动列表（最多列 50 个文件，完整差异在版本历史中）。
- 按模型汇总的请求数、失败数、输入 / 输出 Token 与调用耗时；用量未知的调用单独标注。Markdown 汇报仍只展示用量，金额估算见工作空间的「用量与成本」。

每个项目最多保留 200 份汇报，超出时删除最旧的文件。调度器先保存结果快照到 `reports/pending.json`，再确认本次运行结束；汇报写入或执行记录关联失败时，以 5 秒起步、最多 5 分钟的退避间隔重试。每轮每项目最多尝试 5 份，暂停后续派发或服务重启均保留待办。重试复用已有汇报，不重新执行模型任务；待办本身无法落盘时保留原调度状态。读取接口只接受索引中登记的文件名。「工作空间 → Always-on 常驻任务 → 成果汇报」可查看全文、保存位置和待生成数量。

定时记录不含模型密钥，每次实际派发才读取当时的项目资料及模型配置并冻结运行快照。新建常驻任务不会调用模型，实际执行会使用配置的模型额度。

## 用量与成本

「工作空间 → 用量与成本」及 `GET /api/projects/{pid}/usage` 按工作空间汇总已有的模型调用记录：

每次模型请求结束即更新并保存会话账本，包含通过 `ToolContext.chat` 发起的视觉请求，无需等待整个 Agent 会话退出。仍在执行、尚未返回用量的请求暂不计入；暂停、恢复及最终汇总按会话累计记录替换，避免重复计数。

- 项目合计与按模型合计显示逻辑模型调用数、实际网络尝试数、失败调用数、已报告的输入 / 输出 Token、缓存明细覆盖量与命中率、调用耗时和分币种费用估算。一次调用发生重试时会有多次网络尝试。历史调用缺少尝试计数时显示未知。
- 每次运行（最近 50 次，可用 `limit` 调整到 200）：入口（网页、CLI、MCP、IM、常驻任务）、状态、执行路径，并按任务会话拆分；制作人规划、交付总结、运行中补充、补救规划和复杂模型重试分别列出。
- 运行之外的技能提炼、画布调用单独列出并计入合计。

`cached_tokens` 为服务商报告的缓存命中输入 Token（DeepSeek 的 `prompt_cache_hit_tokens`，OpenAI 兼容接口的 `prompt_tokens_details.cached_tokens` 等），`cache_creation_tokens` 为显式缓存写入 Token。计价约定两者均已包含在 `prompt_tokens`，服务商返回其他口径时须先适配；不支持把缓存 Token 另计于 prompt 之外的原生协议。未报告缓存数量的 Token 展示仍为 —，费用能否估算则按下面的规则判断。

缓存命中率用命中 Token 除以有缓存明细的输入 Token。列旁显示「覆盖 明细输入 / 已报告输入」。有输入且服务商明确报告零命中时显示 0%，缺少明细时显示「—」。某次调用有多次 HTTP 尝试且只有最后一次返回用量时，该用量计入已报告小计，整次调用的费用保留未知。逐次调用中的 `prompt_fingerprints` 可核对模型、系统提示或工具定义是否发生变化。

在「设置 → 大语言模型 → 模型单价与币种」录入服务商或账户可信报价，默认不预填价格。地址与模型完整名称精确匹配；同一模型在不同端点可用不同价格。币种为三个大写字母，单价按每百万 Token，0 表示明确免费，留空表示未配置。普通输入和输出必填，缓存读写可选，填写的是完整单价而非折扣比例。

费用公式：`((prompt − cached − cache_creation) × input + cached × cache_read + cache_creation × cache_write + completion × output) / 1000000`。请求时保存单价快照，后来改价不会重算历史。CNY、USD 等各自汇总，不自动换汇。缺少价格、请求未确认、缺少输入/输出用量或计数不合法时记为无法估算；配置了缓存价格却没有报告相应数量，或报告了非零缓存用量却未配置其价格，也无法估算。没有缓存单价且没有相应缓存计数时按普通输入估算；明确报告为 0 时不要求该缓存单价。

统计覆盖已记录的专家、摘要、通过 `ToolContext.chat` 发起的看图/试玩截图评审，以及画布和技能提炼调用。图片、3D 生成费用及部分直接服务层评审、服务商内部重试的未报告用量不在完整统计范围；进程在持久化响应前崩溃也可能丢失用量。没有逐次记录的旧运行仅显示合计 Token，不用当前价格补算。估算不是服务商账单，也不是硬性费用上限；运行 Token 预算独立控制，金额不会触发停止。

## Web / CLI / IM / MCP

Core 仍使用已有创作鉴权。启动 Core 与外部客户端时，在各自进程环境中设置同一个 `RUOJING_AUTH_TOKEN`（至少 32 个 ASCII 字符）；客户端通过 `RUOJING_CORE_URL` 指定 Core 地址，默认 `http://127.0.0.1:8765`。不要把凭据放入项目文件或 IM 消息。

在 `core` 目录直接运行：

```powershell
python -m ruojing.cli workspaces
python -m ruojing.cli create "像素跑酷" --engine web --dimension 2d --quality medium
python -m ruojing.cli workspace prj_xxx
python -m ruojing.cli submit prj_xxx "检查本项目配色规范" --mode auto --review-plan --request-id review-001
python -m ruojing.cli submit prj_xxx "检查配色文件" --mode expert --role designer --skill wsk_xxx --quality low --file palette.json --no-knowledge --request-id palette-001
python -m ruojing.cli run run_xxx
python -m ruojing.cli watch run_xxx
python -m ruojing.cli approve run_xxx
python -m ruojing.cli revise run_xxx --feedback "保留蓝色配色和键盘操作"
python -m ruojing.cli resume run_xxx --resolutions-file resolutions.json
python -m ruojing.cli cancel run_xxx
python -m ruojing.cli schedule prj_xxx "按项目规范进行回归验收" --name "每日验收" --at "2026-10-16T09:00:00+08:00" --every 86400 --count 3
python -m ruojing.cli schedules prj_xxx
python -m ruojing.cli schedule-pause prj_xxx sched_xxx --version 1
python -m ruojing.cli schedule-resume prj_xxx sched_xxx --version 2
python -m ruojing.cli schedule-delete prj_xxx sched_xxx --version 3
python -m ruojing.cli memory-add prj_xxx "保留键盘操作" --kind decision
python -m ruojing.cli memory-edit prj_xxx mem_xxx --text "同时保留键盘和触屏操作" --version 1
python -m ruojing.cli memory-restore prj_xxx mem_xxx --revision 1 --version 2
python -m ruojing.cli reports prj_xxx
python -m ruojing.cli report prj_xxx 20261016-090412-sched_xxx-1.md
python -m ruojing.cli dream prj_xxx
python -m ruojing.cli dreams prj_xxx
python -m ruojing.cli dream-undo prj_xxx dream_xxx
python -m ruojing.cli usage prj_xxx
python -m ruojing.cli distill prj_xxx run_xxx
```

命令返回 JSON，可由其他工具消费；它不会启动第二个执行引擎。安装核心包后也可直接使用 `ruojing` 命令。

CLI 常由上层 AI 调用，输出按需裁剪：`submit`、`resume` 和 `runs` 默认返回运行编号、状态、模式、Harness 编号与摘要、用量、有效总预算和任务概要；待处理调用保留编号、工具、原因及简短说明，参数正文省略并提供详情命令，作恢复决定前用 `run --full` 核对完整操作。历史事件、冻结提示词、完整上下文和任务指令不进入概要。`run` 默认仅省略冻结的 Harness 正文，可加 `--brief` 读取相同概要；以上命令均可加 `--full` 输出未经裁剪的 Core 响应（运行列表本身不含事件）。Core 的 HTTP 接口与 MCP 返回内容保持完整。

`submit` 和 `schedule` 省略 `--mode` 时读取 Core 的 `creation.mode` 设置，显式参数优先。首次提交可用 `submit prj_xxx "制作游戏" --max-run-tokens 600000` 指定该运行的输入加输出 Token 总预算（含缓存命中输入），不修改全局设置；省略则沿用 `agent.max_run_tokens`。`schedule` 同样支持，按每次派发的运行生效。验证任务简报另有限额时取较小值；恢复时 `resume --max-run-tokens` 仍表示提高同一次运行的总预算。

`create` 与 Web 新建项目走同一接口：`--engine` 默认 `web`，`--dimension` 默认 `2d`，省略 `--quality` 和 `--directory` 时使用设置中的默认品质与保存位置；`--directory` 是 Core 所在机器上的目录。引擎与维度不匹配、目录无效或与已有项目重叠时由 Core 拒绝。

`watch` 是唯一不返回 JSON 的命令：先按运行快照输出已有进展，再订阅 `/api/ws` 实时输出，事件间隔较长或推送积压时回读快照补齐。`--json` 改为每行输出一个原始事件。它只读，Ctrl+C 只停止跟踪，不取消运行。退出码供脚本判断：

| 退出码 | 含义 |
| --- | --- |
| 0 | 运行已完成 |
| 1 | 请求失败，或与 Core 的连接多次重连后仍中断（运行可能仍在继续） |
| 2 | 参数错误 |
| 3 | 运行以未完成、失败或取消结束 |
| 4 | 运行停下等待用户：确认计划（`approve` / `revise`）或核对中断后 `resume`；提示写在 stderr |
| 5 | 超过 `--timeout` 秒，运行仍在继续 |
| 130 | 按 Ctrl+C 停止跟踪 |

无界面跑通一次制作：`create` 取得 `id`，`submit` 取得运行 `id`，再 `watch`；退出码为 4 时按提示确认后再次 `watch`。

`submit` 与 `schedule` 均接受完整的任务选项：`--team-id`、可重复的 `--skill`、`--no-skills`、`--quality`、`--goal-mode`、`--review-plan`、`--no-knowledge`、可重复的 `--file` 和 `--asset`。不指定技能选项时自动匹配，`--no-skills` 对应显式空列表，不能与 `--skill` 同时使用。附件引用本项目已有的工程文件或资产，不上传客户端磁盘文件；跨项目技能和无效附件仍由 Core 拒绝。指定专家团须使用 `team` 或 `auto` 模式。目标模式与 Web 一致，会跳过计划确认并提高修复轮次；单专家模式直接执行。

`approve` / `revise` 支持 `--feedback` 和可重复的 `--answer 问题编号=选项序号`，选项从 0 开始。有修改意见或选择非推荐选项时会重新规划，随后仍需确认新计划。恢复前先用 `run` 查看 `pending_calls`；只有用户核对后才填写 UTF-8 JSON 数组，例如 `[{"session_id":"task:build","key":"从待核对调用读取的 key","decision":"skip"}]`。`retry` 表示重新执行，`skip` 表示不重做该调用；未提供决定的调用继续停在中断状态。

常驻任务的 `--version` 来自 `schedules` 的 `version`；记忆的 `--version` 来自 `memories` 的 `revision`。过时修改返回 409，客户端不会自动用新版本重试覆盖。记忆编辑还可使用 `--state active|resolved|superseded` 和 `--enabled` / `--no-enabled`；回滚追加新修订，保留来源与旧任务快照。

IM 提供可信桥接接口 `POST /api/projects/{pid}/messages`，使用同一 Bearer 鉴权，必须携带稳定的 `request_id`。桥接层须验证平台消息签名、用户身份和会话到项目的绑定，再转发同样的任务字段。当前没有绑定微信、飞书或 Telegram 等具体平台，也不主动向外发送消息；外部平台上线需要自己的接入层与凭据。

MCP 可选安装及启动：

```powershell
python -m pip install ".[mcp]"
python -m ruojing.mcp_server
```

在 MCP 宿主中将 `command` 设为安装了该包的 Python 路径，`args` 设为 `["-m", "ruojing.mcp_server"]`。宿主的进程环境应包含 `RUOJING_CORE_URL`（默认 `http://127.0.0.1:8765`）和 `RUOJING_AUTH_TOKEN`（当前 Core 的创作凭据）。通过 stdio 连接后可读取工作流资源 `ruojing://workflow/game/start`。

| 范围 | 工具 |
| --- | --- |
| 工作空间、运行与用量 | `list_workspaces`、`get_workspace`、`list_runs`、`get_run`、`get_usage` |
| 建项与模板 | `create_workspace`、`list_game_templates`、`remix_game_template` |
| 制作与恢复 | `submit_task`、`decide_plan`、`resume_run`、`cancel_run` |
| 白盒记忆与 Dream | `get_memories`、`add_memory`、`update_memory`、`list_dreams`、`dream_memories`、`undo_dream` |
| 常驻任务与汇报 | `list_schedules`、`create_schedule`、`set_schedule_enabled`、`delete_schedule`、`list_reports`、`read_report` |
| 技能沉淀 | `distill_skill`（调用一次模型，仅返回待确认草稿） |
| 画布与媒体 | `canvas_check`、`canvas_save`、`generate_canvas_media`、`get_generation` |
| 游戏预览、规则与验收 | `game_preview`、`game_check_rules`、`game_use`、`game_frame`、`game_delivery`、`verify_game` |

新建 Web 草稿时，向 `create_workspace` 传入 `{"project":{"name":"双门解谜","engine":"web","dimension":"2d","request_id":"doors-draft"}}`。相同内容重试时沿用请求编号。模板路线先用 `list_game_templates` 选模板，再用 `remix_game_template` 创建独立副本，每次复制会产生一个新项目。用项目 ID 和单独的请求编号向 `submit_task` 提交制作需求。

在 `game_preview` 打开当前网页，运行 `game_use` 获得操作与截图证据。针对实现 `__ruojingRules` 的 Web 游戏，`game_check_rules` 返回种子、逐路线断言和检查时的工程版本。需要体验官与 QA 对当前 Web 或 DSL 网页产物重新验收时，先读取 `game_delivery.current_revision`，通过 `verify_game` 提交该版本、请求编号和带设备与检查范围的验收清单，随后用 `get_run` 跟踪，用 `game_delivery` 查看结论。

`canvas_check(project_id)` 返回已保存的 `doc` 和 `revision`。编辑文档后，将完整文档和读到的版本传给 `canvas_save` 的 `doc`、`expected_revision`。首次创建时版本为 `null`。收到 409 后重新读取画布，合并其他窗口的编辑再保存。

要执行已保存的图片、视频、3D 或文本生成节点，向 `generate_canvas_media` 传入 `project_id`、`node_id`、`expected_revision` 和自选的 `request_id`。若响应丢失，重发原请求会取得同一任务。把返回的 `id` 作为 `job_id` 传给 `get_generation`，查询状态、结果或服务商错误。生成费用取决于若境中配置的服务商。

`game_use` 用本机 Edge/Chrome 在新的隔离浏览器会话中试玩 Web 或已生成网页入口的 DSL 工程。参数 `scenario` 包含名称、桌面或手机视口及 1–40 个步骤。检查、点击、按键、触屏和等待步骤可附断言。用返回的试玩 `id` 作为 `game_frame` 的 `evidence_id`，传入从 0 开始的 `frame` 可取得对应 PNG。

写操作带有修改性标注，模型调用与可能访问外部工具的执行操作声明开放世界属性。`submit_task` 接受与 Web 相同的全部任务字段；`create_schedule` 的 `schedule.task` 复用 Core 的 `RunInput`，包含相同的验证与上限。MCP 提交默认要求计划确认，可以在本入口经用户确认后调用 `decide_plan`；单专家与明确开启的目标模式沿用直接执行行为。记忆修改及常驻任务管理必须提供观察到的修订号或版本号。

若境作为 MCP 客户端的能力仍保留，项目必须先启用「MCP 扩展工具」，并遵守服务启停与专家角色限制。

### 从 OpenCode 调用若境

启动若境 Core，在启动 OpenCode 的终端设置 `RUOJING_AUTH_TOKEN`。将下面的 `mcp.ruojing` 合并到 OpenCode 的 `opencode.json`，把示例 Python 路径换成本机安装了 `ruojing-core[mcp]` 的解释器。如果 Core 使用其他端口，一并修改地址。

```json
{
  "mcp": {
    "ruojing": {
      "type": "local",
      "command": ["C:/RuoJing/.venv/Scripts/python.exe", "-m", "ruojing.mcp_server"],
      "environment": {
        "RUOJING_CORE_URL": "http://127.0.0.1:8765",
        "RUOJING_AUTH_TOKEN": "{env:RUOJING_AUTH_TOKEN}"
      }
    }
  }
}
```

运行 `opencode mcp list` 应显示 `ruojing connected`。在 OpenCode 对话中输入“列出若境项目，读取项目 X 的画布”，即可核对项目名称和画布版本。要在若境窗口中选择运行后端，见[使用 Codex 或 Claude Code 运行专家团](expert-runtime.md#使用-codex-或-claude-code-运行专家团)。

## API 与验证

| 接口 | 用途 |
| --- | --- |
| `GET/PUT /api/projects/{pid}/workspace` | 项目边界、`auto_dream` 开关、`skill_presets` 组合 ID 列表、版本冲突检查及调度状态。返回的 `skill_preset_options` 与 `skill_catalog_limit` 为只读展示数据；旧的不兼容组合标为不可用，只可移除 |
| `GET /api/skills/presets?engine=web` | 查询该引擎的可用组合、方法名称与适用岗位，不含技能正文 |
| `GET /api/projects/{pid}/game-health` | 只读核对版本、引擎检查、浏览器证据与待人工复核项，不调用模型 |
| `POST /api/projects/{pid}/workspace/skills` | 创建专属技能 |
| `PUT/DELETE /api/projects/{pid}/workspace/skills/{id}` | 修订或移除专属技能；创建与修订可带 `source_run_id` |
| `POST /api/projects/{pid}/workspace/skills/distill` | 从已完成的运行提炼技能草稿（`{run_id}`，调用一次模型，不保存） |
| `GET /api/projects/{pid}/usage` | 按运行、任务会话与模型汇总的用量 |
| `GET/POST /api/projects/{pid}/memories` | 获取来源、修订、引用记录和待审规则变更 `pending_rule_changes`；手动添加记忆 |
| `PATCH /api/projects/{pid}/memories/{id}` | 修改、状态切换、回滚、追踪主题或审核规则变更（[请求示例](api.md#工作空间白盒记忆与-always-on)） |
| `GET /api/projects/{pid}/memories/dreams` | Dream 开关、上次检查时间与最近 20 次整理批次 |
| `POST /api/projects/{pid}/memories/dream` | 立即整理；无重复时返回空的 `changes` |
| `POST /api/projects/{pid}/memories/dreams/{id}/undo` | 回滚一次整理；重复回滚返回 409 |
| `GET/POST /api/projects/{pid}/schedules` | 查看或创建常驻任务 |
| `PATCH/DELETE /api/projects/{pid}/schedules/{id}` | 暂停、恢复或移除 |
| `GET /api/projects/{pid}/reports` | 成果汇报列表（新到旧）与保存目录 |
| `GET /api/projects/{pid}/reports/{name}` | 读取一份汇报的 Markdown 全文 |
| `POST /api/projects/{pid}/messages` | 可信 IM 消息接入 |
| `POST /api/projects/{pid}/runs` | Web、CLI、MCP 的统一任务入口 |

新增回归位于 `core/tests/test_workspace_runtime.py`、`core/tests/test_dream_reports.py` 与 `core/tests/test_skill_distill_usage.py`；生产界面的隔离浏览器夹具为 `core/scripts/verify_workspace_ui.mjs`，会创建独立临时数据并使用受控模型，覆盖桌面、手机、技能、记忆、Dream 整理与回滚、常驻任务、成果汇报、技能沉淀和用量视图。设置 `RUOJING_MCP_PYTHON` 为装有 MCP SDK 的 Python 后，浏览器夹具额外验证真实 CLI、MCP stdio 握手与工具调用、IM 去重和共同执行结果。验证不使用真实模型密钥。

`core/tests/test_workspace_transports.py` 继续验证四个入口的参数与项目快照一致、重试去重、跨入口计划修改与确认、版本冲突，以及未核对写入不能自行重做。`core/tests/test_long_paths.py` 使用真实的长目录验证日志恢复、文件锁、原子写入、工程文件读写、历史恢复和导出。
