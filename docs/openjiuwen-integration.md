# openJiuwen 生态使用说明与组件评估

## 把 27 个原创 Skill 作为一个插件发布

在仓库根目录使用已安装项目依赖的 Python 运行[打包脚本](../core/scripts/build_craft_plugin.py)。

```powershell
& .\.venv\Scripts\python.exe -X utf8 core\scripts\build_craft_plugin.py
```

1. 在 [Agentic Hub](https://agentichub.openjiuwen.com/) 的发布页选择「插件」（`agent-plugin`）。
2. 直接选择 `dist/openjiuwen/ruojing-game-dev-0.1.0.zip`。页面可从包中读出「若境游戏开发工具箱」、版本、描述和标签。核对署名、可见性和版本后再提交。脚本只在本机生成 ZIP 并打印 SHA-256。
3. 在 JiuwenSwarm 中安装并启用插件后，可用第一条推荐问题检查资料读取。用第二波的 6 金示例，东路补塔应在西路漏一个并剩 4 金，西路升级应在东路漏一个并剩 2 金。计算依据见[随包算例](../core/ruojing/skillpacks/ruojing_craft/skills/levels/tower-defense-waves/references/wave-two.md)。

插件只收录[若境实战方法](../core/ruojing/skillpacks/ruojing_craft/pack.json)中的普通技能。外层 `plugin.yaml` 供市场识别，内层 `ruojing-game-dev/manifest.json` 声明各技能的相对目录和 `auto_list` 模式。技能正文、参考资料、示例文件、许可证和署名随包分发。玩法探索 Swarm Skill 单独发布。浏览器试玩、建模和真机测试仍需宿主提供相应工具与项目。

若境通过 Agentic Hub 导入插件时最多读取 32 个文本技能，安装后默认停用。若境只读取指令和支持的文本资料，示例脚本保留在原 ZIP 内。本地 JSON 插件与市场专家包仍各限 20 个技能。设置 `RUOJING_TEST_SKILLHUB` 指向本地 skillhub 源码根目录后，[打包测试](../core/tests/test_craft_plugin.py)会额外执行官方 CLI 校验、重新打包和市场格式识别。

## 发布网页小游戏制作组（专家团）

「若境网页小游戏制作组」在 [Agentic Hub](https://agentichub.openjiuwen.com/) 归类为**专家团**（`agent-group`）。成员为 `leader`（制作人）、`designer`、`web_engineer`、`playtester` 和 `qa`，团队共享 7 项「若境实战方法」技能。成员指令在 [integrations/ruojing-game-team](../integrations/ruojing-game-team/team.json) 单独维护，由若境原有角色精简而来，每位不超过若境导入上限 3000 字。若境内置角色文件不受影响。

```powershell
& .\.venv\Scripts\python.exe -B -X utf8 core\scripts\build_game_team.py
```

1. 在发布页选择「专家团」，上传 `dist/openjiuwen/ruojing-web-game-team-0.1.0.zip`。外层 `plugin.yaml` 的 `runtime.type` 为 `agent-group`，内层 `manifest.json` 为 `package_type: agent_group`。成员位于 `agents/<名字>/`，制作人的规则写在 `AGENT.md`，其他成员写在 `persona/`，与 agent-core `openjiuwen/agent_teams/experts/agent_group.py` 的加载约定一致。
2. 成员不声明 `mcps[].connector`。JiuwenSwarm 安装专家团时，若声明的连接器未连接会拒绝安装，因此连接器保持可选。需要试玩若境项目时，另装上面的 GamePlay MCP，体验官和测试工程师的指令会说明对应工具；未连接时只列待测步骤。
3. 在若境的「在线技能市场」也可以导入这个专家团，按引擎选择对应若境角色。

[打包测试](../core/tests/test_game_team.py)检查目录结构、技能文件逐字一致、若境导入和角色映射。设置 `RUOJING_TEST_SKILLHUB` 后，还会执行官方 CLI 校验、重新打包和服务端类型识别。2026-12-23 另用 agent-core `487ba93977ef912a238b2eb166dc93c762e8f809` 的 `load_agent_group_card` 和 `load_agent_group_package_bundle` 加载解压后的包，5 名成员均得到 `identity` 与双语 `agent_group_instruction` 提示段及 7 项技能。尚未在 JiuwenSwarm 中实际安装运行，也未提交线上审核。

## 发布与连接 GamePlay MCP

「若境游戏自动试玩与验收」在 [Agentic Hub](https://agentichub.openjiuwen.com/) 归类为**连接器**（`agent-mcp`）。它在本机通过 stdio 调用若境 Core。试玩与验收共用项目、工程版本和证据，两个流程合用一个 ZIP。使用连接器无需先安装上面的技能插件。

在仓库根目录使用装有若境 Core 和 [MCP 依赖](../integrations/ruojing-gameplay-mcp/requirements.txt)的环境执行[打包脚本](../core/scripts/build_gameplay_mcp.py)。

```powershell
& .\.venv\Scripts\python.exe -B -X utf8 core\scripts\build_gameplay_mcp.py
```

1. 需要发布时，在发布页选择「连接器」，上传 `dist/openjiuwen/ruojing-gameplay-mcp-0.1.0.zip`。外层清单用于市场识别，内层提供 JiuwenSwarm 的服务定义、凭据表单和运行脚本。脚本仅生成本地包，工具参数从[工作区 MCP](../core/ruojing/mcp_server.py)提取。直接从源码试用时，请先构建并解压 ZIP，生成的 `tools.json` 与 `server.py` 必须在同一个目录中。
2. 按照[连接器使用说明](../integrations/ruojing-gameplay-mcp/README.md)准备 Python、浏览器和[本机 Core](creator-security.md)。让客户端的 `python` 指向已安装依赖的环境。仅在受信任的本机连接表单里配置 `RUOJING_CORE_URL` 和 `RUOJING_AUTH_TOKEN`，打包前后都无需改动源码中的占位符。
3. 取得已有项目编号，用 `game_preview` 打开预览，`game_use` 执行桌面或手机操作，`game_frame` 读取截图。接入 agent-core 且需要模型查看图片时，请为该服务开启 `include_image_content=True`。支持规则回放的 Web 游戏可用 `game_check_rules` 核对固定种子下的结果。
4. 用 `game_delivery` 取得当前版本。确认模型用量与验收范围后用 `verify_game` 提交，拿返回的 `id` 调 `get_run`。结束后复查 `game_delivery`，核对验收通过标志、任务编号和工程版本。连接器只查询验收任务，不提供工作区写入工具。

[连接器测试](../core/tests/test_gameplay_mcp.py)从新解压的包启动 stdio 服务，使用临时 Core 和脚本模拟的模型验证七项工具。设置 `RUOJING_TEST_SKILLHUB` 后，还会检查官方 CLI 重打包及市场识别结果。

## 2026-12-16 玩法探索和游戏分发

本节记录源码版当前行为。下文保留早期接入记录。若境原有的制作人、专家团、单任务 [JiuwenSwarm ACP](expert-runtime.md#jiuwenswarm-acp-单智能体运行) 和交付验收独立工作。未选择探索时，不加载 SwarmFlow 或请求提案模型。

### 在 GameMind 使用

1. 选择 Web 工程。游戏需读取根目录的 `tuning.json`，并通过 `__ruojingInspect()` 提供连续状态。用时光机对照一次，或复跑一条短路线。支持普通桌面和触屏输入，最多 40 步和 20 秒操作预算。
2. 在「体验目标」上方打开「探索玩法」，指定路线、一个数值参数和通关或提分目标。默认只检查原版。已由创作者确认达成或停止的体验目标会阻止继续探索。通关路线若原版已胜，不向模型发送数据。问句、画面和手感仍由人判断。
3. 「本地规则」使用既有相邻刻度算法。「SwarmFlow 双路提案」按小幅调整和对照探索两种分工并行请求同一配置的模型。若境只接收指定参数的单个数值，检查类型、范围、步长以及适用的模板规则。两路给出同一份参数内容时，共享一次试玩，保留两个来源。
4. 选择有改善的候选。复验会重新跑原版、所选候选和当前所有回归基线。逐步状态不一致、加载失败、原有胜局丢失、任一基线不通过或证据变化都会阻止采用。没有基线时只检查目标路线的两次重跑。采用走原有调参历史和撤销机制，所有试验报告标为 `choice_preview`。

记录保存在工程的 `runtime/play-exploration/<运行编号>.json` 和 `latest.json`，原始回执在 `runtime/playtests/`。两种提案方式共用登记，未迁移其他搜索模块。只有最近一次试验的版本、体验快照、参数、路线、设备、种子、规则和基线匹配，且回执、截图及原版逐步状态核对一致时，才能向模型提供上一轮未改善的数值。它们只是观察记录，不能跳过本轮验证。用量未知、超额或两路提案不完整时保留原版。

### 配置可选的 SwarmFlow

验证基于 [agent-core](https://atomgit.com/openJiuwen/agent-core) 0.1.22 的提交 `3da2c7dcc9c2e859a781ac240436e9ff3f5b6351`。若境以短生命周期 Python 进程加载 `openjiuwen/agent_teams/workflow/engine`，调用官方 `run_workflow`、`parallel`、`agent`、`BudgetLedger` 和 `AgentBackend`。该引擎子包属于上游内部接口，升级前请复跑下方测试。未启用原生 WorkSwarm Team Gateway、任意工具调用或模型生成的工作流。

在仓库根目录执行。以下示例使用 PowerShell、Git、uv 和 Python 3.12。已有可信源码和独立环境时，可直接设置路径。模型地址需支持 OpenAI 兼容的非流式 Chat Completions、JSON 对象输出和用量回传。示例使用本机地址，请换成可用服务。

```powershell
git clone https://atomgit.com/openJiuwen/agent-core.git .validation/oj-core
git -C .validation/oj-core checkout --detach 3da2c7dcc9c2e859a781ac240436e9ff3f5b6351
uv venv --python 3.12 .validation/oj-python
uv pip install --python .validation/oj-python/Scripts/python.exe aiofiles==25.1.0 httpx==0.28.1
$env:RUOJING_AGENT_CORE = (Resolve-Path .validation/oj-core).Path
$env:RUOJING_SWARM_PYTHON = (Resolve-Path .validation/oj-python/Scripts/python.exe).Path
$env:RUOJING_SWARM_BASE_URL = "http://127.0.0.1:8000/v1"
$env:RUOJING_SWARM_MODEL = "your-model"
```

需要鉴权时，通过启动进程的环境提供 `RUOJING_SWARM_API_KEY`。从同一终端按 [源码启动流程](../README.md#安装与启动) 启动后端。开发者配置的解释器和源码必须可信。远端服务要求 HTTPS。接口不接受来自浏览器的模型地址或脚本。工作流与模型密钥经本地进程传递，项目路径、源码、聊天、目标问句、截图和市场令牌不进入模型请求。

模型看到参数 ID、上下限、步长、原值、路线目标、胜负与得分，以及符合条件的上轮失败数值。每个分工最多发一次请求，单次输出限制为 160 Token。团队预算默认为 4096 Token，可在界面切换。若境核对两笔用量及官方账本总数，缺失或不一致时显示用量未知。并发请求可能在首笔回执返回前已经发出，预算无法保证服务商的最终扣费上限。停止或超时会结束本地执行，不保证远端撤单。服务异常不会触发重试或自动换用其他模型。

实现见 [适配器](../core/ruojing/runtime/jiuwenswarm_team.py)、[执行进程](../core/ruojing/runtime/swarmflow_worker.py)、[固定工作流](../core/ruojing/runtime/swarmflow_recipe.py)、[候选与回执](../core/ruojing/play_exploration.py) 和 [项目接口](../core/ruojing/play_exploration_api.py)。

### Agentic Hub 包和上传

在 Web 项目选择「导出到 Agentic Hub」。打包不需要市场账号，也无需先运行探索。打开 ZIP 检查源码、素材权利、配置和可能含私有信息的静态文件。上传另需登录市场或配置用户令牌。客户端请求确认目标地址、包名、版本、可见性与 SHA-256。后端再次生成同一份包并比对摘要，通过后才使用现有 `POST /api/v1/plugins` 客户端。默认私有，不会自动发布。

- `app` 包采用外层 `plugin.yaml` 和内层 `<包名>/index.html`，无项目依赖，不申请应用权限。使用若境已有公开静态文件列表，排除隐藏目录、测试、服务端目录和已知私有配置。依赖服务端、保留路径 `data/` 或不在公开列表内的资源需要另行调整。文件数上限含清单 1000 项，单个静态文件最多 64 MiB，总量 512 MiB。若 HTML 声明了 application-version，必须与包版本一致。
- `swarmskill` 包按官方发布规范使用外层 `runtime.type: skill`，内层 `SKILL.md` 以 `kind: swarm-skill` 和两个角色声明团队技能。内容是可复用的数值提案和复核步骤，不含工程、模型配置、试玩记录或可执行代码。它不等同于专家团资产 `agent-group`。

实现见 [资产打包](../core/ruojing/project_hub.py) 和 [市场客户端](../core/ruojing/skill_market.py)。对照 [skillhub](https://atomgit.com/openJiuwen/skillhub) 提交 `0d1034c6b5bc9cd61cbd613848a646223d54f802` 的 CLI 校验函数和服务端 `extract_plugin_metadata`。两种包都通过了离线识别。实际上传只用模拟市场测试，尚未验证线上审核或在 WorkSwarm 中安装运行。

### 上游反馈记录

| 核对点 | 观测和改进建议 |
| --- | --- |
| JiuwenSwarm 0.2.9.beta5 · `296b791c4` | `jiuwenswarm/common/schema/chat_send.py` 的 `swarmflow_budget` 注释写最大编排轮数。上述 agent-core 的 `agent_teams/schema/blueprint.py` 写 Token 上限，`workflow/backends/budget_rail.py` 按模型用量记账。建议固定版本对照并统一字段单位。此处记录跨版本说明差异。 |
| agent-core 0.1.22 | `_usage_tokens` 在没有用量时返回 0，属于上游明确实现的策略。建议区分未知用量和零消耗，并向调用方公开并发在途消耗。建议提供单独发布、版本稳定的轻量 SwarmFlow 引擎入口。 |
| skillhub 压缩比校验 | `marketplace/plugins_market/validation/zip_utils.py` 第 164、191 行标记 advisory，第 194 行开始直接拒收超过 50∶1 的条目。以 10,001 个零的紧凑 JSON 数组复现，20,003 字节压至 43 字节，上游报 `zip_too_large`。建议将强制阈值写入打包规范，CLI 在打包时提前检查，并对高重复数据使用 ZIP 的存储模式。若境已在本地处理该情况，保留原始内容和大小限制。 |
| skillhub 文档 | 同一快照的 README 仍列六类资产，CLI 和服务端已实现 app。建议补充 app 布局、限制及支持版本，说明团队技能发布时的类型归一化。 |

### 离线复验

在配置好独立解释器与 agent-core 源码后，可选设置 `RUOJING_TEST_SKILLHUB` 指向上述 skillhub 源码根目录。未提供上游目录时，专项兼容检查会跳过。模拟模型绑定本机随机端口，两次请求必须同时到达才响应。测试覆盖重复提案去重、原版达标、证据变化、体验目标变化、复验和撤销。尚无同预算真实模型或真人盲玩数据证明团队优于单次生成。

```powershell
$env:RUOJING_PYTHON = (Resolve-Path .venv/Scripts/python.exe).Path
Set-Location core
& $env:RUOJING_PYTHON -B -X utf8 -m pytest -q tests/test_play_exploration.py tests/test_project_hub.py --basetemp=../.pt-ojlab -p no:cacheprovider
Set-Location ..
npm --prefix web run build
node core/scripts/verify_play_exploration.mjs
```

浏览器验收使用临时项目和真实 Edge，验证桌面与窄屏的对照、确认采用和两种 ZIP 下载，不发布资产。agent_evolving 离线提示词优化和 agent-memory 经验提炼尚未接入。

## 2026-11-03：远端市场客户端

在早期 ZIP 格式对接基础上，新增 Agentic Hub HTTP 客户端，支持市场连接、浏览器登录/用户令牌、搜索、详情、原包下载、普通 Skill 安装更新和发布、本人资产审核状态与版本删除。上游市场服务仍独立部署，若境不安装其服务器、数据库或 CLI。其他资产的运行协议尚未适配为若境扩展。

实现与使用范围见 [在线技能市场](skill-market.md)。官方公开列表已完成只读接口验证；登录、安装、更新和发布的自动化验证使用隔离合成市场，真实账号授权与实际发布审核尚未联调。

以下保留 2026-10-23 的早期组件评估与 ZIP 格式验证记录；其中“不新增运行依赖”“未接入市场”的描述对应当时实现。当前客户端显式依赖 PyYAML，保留原有离线 ZIP 导出接口。

## 早期组件评估

基于 2026-10-23 用户提供的 `skillhub-develop`、`agent-memory-mem2.0`、`deepsearch-dev` 本地源码评估。

## 已使用：jiuwenswarm 的完成判定设计

此前开发还参考了用户提供的 `jiuwenswarm`。这应列入 openJiuwen 生态使用说明，使用方式是设计参考与独立实现。具体包括：

| 上游位置 | 若境采用的设计 |
| --- | --- |
| `jiuwenswarm/runtime/iteration_limit.py` | 迭代上限是独立终止原因，不能当作成功 |
| `jiuwenswarm/common/cron_team_completion.py` | 区分单个任务结束与整个团队满足完成条件 |
| `jiuwenswarm/extensions/video_duplex/backend/tasks/service.py` | 仅成功完成的依赖才能放行下游任务 |

若境继续使用自己的 Python 执行循环、任务图和验收机制，没有安装 jiuwenswarm SDK 或复制其实现。已有来源记录见根目录 `NOTICE` 和 [专家团执行与验收](expert-runtime.md)。本次核对的上游分发名为 `workswarm`，版本 `0.2.5.beta1`，本地 HEAD 为 `bb8535704775a1205c86ce15e16505f4ae05954f`；这是当前核对快照，不将它追认为最初参考时的提交。

## 实际接入：skillhub 普通 Skill 包格式

若境已有本地技能库、JSON 插件和技能版本，缺少标准的对外分发产物。本轮接入 Agentic Hub 的普通 Skill ZIP 格式，不安装 skillhub 后端或 CLI 到桌面运行环境。

在「我的扩展 → 技能库」打开自定义技能，展开「导出或发布 Agentic Hub 技能包」，填写发布标识、作者署名和三段数字版本，点击「下载 Skill ZIP」。导出使用编辑器当前内容，也支持尚未保存的草稿；不会保存或改写技能。

ZIP 包含 `<发布标识>/SKILL.md` 和同目录的 `README.md`。发布标识与 `SKILL.md` 的 `name` 一致；中文名称使用上游读取的 `display_name`，作者与版本独立填写。若境的专家和引擎范围存为自定义 metadata，不转成其他平台的权限、自动启用或常驻配置。导出不自动指定内容许可证，作者须为自己有权分发的内容补充许可证及必要的来源声明。

当前仅支持普通指令型 Skill，不导出专家团、MCP 连接器、插件代码、参考文件或项目资产。内置/第三方技能不提供此包导出入口；复制成自定义技能后仍需自行补齐所引用的文件和许可。其他 Agent 是否能执行这些指令，取决于接收平台的工具与项目环境。

导出是本地操作，不上传数据，不调用模型，不配置发布凭据。可以通过「打开 Agentic Hub」访问官方市场。使用上游 CLI 时，先解压 ZIP，再对技能目录执行 `agentichub validate`；配置市场地址和令牌后，以 `agentichub publish <目录> --plugin-version 1.0.0` 发布。托管市场的账号、审核与发布闭环尚未联调。当前本地 CLI 文档注明尚未发布 PyPI，按其源码安装说明使用。

后端接口：`POST /api/skills/skillhub-export`，使用现有创作端鉴权。请求字段为 `skill`（现有 SkillInput）、`slug`、`author`、`version`。返回 ZIP，仅从这些明确提交的字段生成文件，不读取项目、设置或来源目录。ZIP 路径使用严格标识校验，拒绝目录穿越、控制字符及 Windows 保留名；文件元数据固定，相同内容可重复生成一致的 ZIP。

## 暂不接入：agent-memory

核对了 `pyproject.toml`、`examples/config.yml` 和 `jiuwen_memory/config/defaults.py`。其默认离线装配使用内存存储、hashing embedder 和 echo LLM；这些不等同于真实语义模型，也不能仅靠安装就改善现有检索。若境已有 BM25、带来源的项目记忆、人工修订、回滚与运行快照，暂未发现必须新增第二套记忆存储的缺口。

后续若真实任务暴露关键词召回不足，可评估真实 embedding/重排后端，并验证项目隔离、冻结版本、延迟与成本，再接到可重建的检索索引层。无需因此替换 `project_memory.py`。本轮未复制其代码、安装依赖或修改项目记忆行为。

## 暂不接入：deepsearch / codesearch

核对了 `deepsearch/pyproject.toml`、`codesearch/pyproject.toml`、`base/pyproject.toml`。DeepSearch 支持本地知识检索，不是只能搜索公网；但其 SDK 直接依赖另一套 `openjiuwen[observability]` 及文档、绘图等组件。当前 CodeSearch 的基础依赖也声明了 `openjiuwen-search-base[workflow,milvus,embed]`，虽然存在可选无 Milvus 的 retropus 路径，直接安装仍会带入相关依赖。

本地源码已有 JS/TS 等 CodeGraph 扩展，不能仅凭旧简介把能力限定为 Python。若境当前已有工程搜索和知识引用机制，尚未证明需要额外运行一个多轮检索 Agent。后续在大型游戏工程定位或跨资料综合分析任务上比较收益，再考虑独立服务接入。本轮未复制其代码或安装依赖。

## 来源与验证

skillhub 格式依据：`cli/cli_core/plugin.py` 的 `plugin_validate`、`plugin_pack`、`_build_skill_like_plugin_yaml_for_publish`，以及 `cli/openjiuwen_agentichub/README.md`。适配器独立实现，采用 Python 标准库和若境已有的 Pydantic，不新增运行依赖。来源已记入根目录 `NOTICE` 的「设计参考（未包含其代码）」部分。

验证命令（从 `core/` 执行）：

```text
python -m pytest tests/test_skillhub.py tests/test_library.py
python scripts/verify_skillhub_export.py <skillhub源码目录>
```

第二个命令使用提供的上游真实 CLI 对导出包执行 `validate` 和 `pack`，并用上游 YAML 解析依赖检查中文、多行文本及元数据往返；不会安装依赖、发布或修改上游源码。浏览器验证检查自定义技能导出入口、ZIP 下载和手机布局。

浏览器验证：先在 `web/` 执行 `npm run build`，再从 `core/` 执行 `node scripts/verify_skillhub_export_ui.mjs [Chromium路径]`。验证使用临时数据目录，不调用模型或市场。

2026-10-23 验证结果：

- 上述后端用例共 63 项通过，覆盖原有技能行为、导出不修改存储、创作端鉴权、路径/元数据校验与文本转义。
- 本地上游 CLI 的 `validate`、`pack` 通过，YAML 解析后的中文与多行描述保持一致。验证时 `cli/cli_core/plugin.py` 的 SHA-256 为 `7d100e423a033b42ae6f1c79b7063b01ebb55ef38beb63da6d85e027ca0f6568`。
- 前端 TypeScript 检查与生产构建通过。
- 真实浏览器完成 ZIP 下载，确认技能内容、版本及启用状态未变化；390px 手机视口无横向溢出，内置技能不显示该导出入口，无页面异常。运行证据位于 `.validation/skillhub-browser-1792759739289/`（本地验证产物，不随源码发布）。
