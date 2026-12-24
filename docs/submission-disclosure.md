# 若境 RuoJing：开源使用、数据来源与算法原理说明

核对日期：2026-10-23。依据为当前工作区源码、锁文件、随附许可证和已有验证记录。本文用于响应申报材料中的三项说明要求，不代表已经向赛事提交。2026-10-24 将 core、web、桌面客户端及 Rust 清单版本统一为 0.3.1。下文代码占比仍为原核对快照，未按本次新增代码重新统计，不能作为 0.3.1 的占比。

2026-10-24 补充自主实现比例的两个统计口径，复核源码清单指纹与统计附件一致；组件版本与来源的核对日期仍为上述日期。

## 2026-12-16 可选运行时与资产发行补充

源码版可通过 ACP 调用用户本机的 JiuwenSwarm 单任务运行时。Web 游戏另有可选的玩法探索，使用 openJiuwen agent-core 的 SwarmFlow 引擎并发调度两路数值提案，若境实现模型调用、规则检查、隔离浏览器复验、证据登记和选版。新功能没有启用 WorkSwarm 原生 Team Gateway。Agentic Hub 客户端新增 app 和 SwarmSkill 打包、核对与确认发布。上游运行时及市场服务均未打入若境安装包。

本轮使用官方引擎、本地模拟模型、实际浏览器和上游市场校验代码验证。未测真实模型相对单路的收益，未向市场发布。版本、复现方法和局限见 [生态接入说明](openjiuwen-integration.md)。后文历史比例与原始统计口径保持不变，不能用于推算当前版本的代码占比。

## 2026-11-03 市场客户端接入补充

若境现已在源码中接入 Agentic Hub 远端市场 HTTP 服务，支持浏览、版本详情、下载、普通 Skill 安装更新、浏览器登录/用户令牌连接、发布和本人资产版本管理。客户端为独立实现，没有将上游市场源码、数据库或完整 Agent runtime 纳入安装包；其他资产类型目前支持浏览下载，尚未适配为若境可执行扩展。

已验证官方公开列表接口、隔离合成市场的客户端流程及上游 CLI 发布包格式。真实账户授权、实际发布与审核尚未联调，不应把测试夹具中的通过结果表述为线上发布成功。具体范围见 [在线市场说明](skill-market.md)。下文来源清单和代码占比仍对应原统计快照，未计入本轮新增代码。

## 2026-10-23 原始生态说明（历史记录）

> 若境使用了 openJiuwen 生态中的 jiuwenswarm 设计参考和 skillhub / Agentic Hub 技能包格式。参考 jiuwenswarm 的迭代上限终止、团队完成条件和依赖成功后放行下游任务的设计，在自研 Python Agent runtime 中独立实现；对接 skillhub 普通 Skill 的目录与 SKILL.md 元数据格式，支持将自定义技能导出为 ZIP，并已通过本地上游 CLI 的 validate、pack 兼容性验证。两项均未直接复制上游实现源码。当前未接入其托管市场的账号、审核及在线发布闭环，也未引入 openJiuwen 的完整 Agent runtime。

jiuwenswarm **应当列入**，并注明“设计参考”；skillhub 注明“格式对接”。是否满足赛事某个特定的“生态使用”资格或评分条件，仍取决于该项规则对接入程度的定义。

## 一、使用的项目、版本、来源、用途与代码占比

### openJiuwen 项目

| 项目 | 核对版本／来源 | 许可证 | 具体用途与范围 | 直接纳入的上游实现源码 |
| --- | --- | --- | --- | --- |
| jiuwenswarm | 本地 `workswarm 0.2.5.beta1`；[GitHub](https://github.com/openJiuwen-ai/jiuwenswarm) | Apache-2.0 | 完成状态、迭代上限、团队结束条件和成功依赖放行的设计参考 | 0 行，0% |
| skillhub / Agentic Hub | 本地 develop 快照，CLI 分发名 `openjiuwen-agentichub 0.0.1`；[AtomGit](https://atomgit.com/openJiuwen/skillhub) | Apache-2.0 | 普通指令型 Skill 的本地 ZIP 导出与上游 CLI 格式验证；适配代码独立实现 | 0 行，0% |

jiuwenswarm 本次核对的 HEAD 为 `bb8535704775a1205c86ce15e16505f4ae05954f`。最初参考时的提交未在既有记录中固定，不能将当前 HEAD 追认为历史参考版本。三处具体上游文件与若境实现对应关系见 [生态接入说明](openjiuwen-integration.md) 和 [专家运行时](expert-runtime.md)。

skillhub 校验依据为 `cli/cli_core/plugin.py`，验证时 SHA-256 为 `7d100e423a033b42ae6f1c79b7063b01ebb55ef38beb63da6d85e027ca0f6568`。若境实现位于 `core/ruojing/skillhub.py`、`library_api.py` 及 `web/src/components/settings/SkillHubExport.tsx`；后端 63 项相关测试、前端构建和浏览器下载验证的记录见上述生态接入说明。普通 Skill 使用 `SKILL.md`，不能将其他资产类型的 manifest 结构套用到这里。

本轮评估后未接入 `agent-memory` 和 `deepsearch`，不将其登记为已使用的运行组件。默认离线 agent-memory 不等于已有真实语义检索模型；deepsearch 也并非只能搜索公网。取舍依据为功能重叠、额外依赖和尚未验证的实际收益，详见 [组件评估](openjiuwen-integration.md)。

### 随源码分发或改编的项目

以下版本区分“随附代码的版本声明”与“当前核对的参考仓库版本”。缺少最初引入提交的项目，保留这一事实，不填入猜测的 tag。文件哈希用于标识当前留存内容，不代替上游版本号。

| 项目 | 版本与来源 | 许可证 | 若境中的用途和位置 | 统计范围／占比 |
| --- | --- | --- | --- | --- |
| three.js | npm `0.180.0`；离线文件内标记 `REVISION = 180`；[来源](https://github.com/mrdoob/three.js) | MIT | 前端 3D 能力；`core/ruojing/engines/vendor/three/` 中的构建文件及 GLTFLoader、OrbitControls、BufferGeometryUtils、SkeletonUtils、RoomEnvironment 与 EffectComposer/UnrealBloom/Output/FXAA/Film 后处理链，用于离线网页游戏 | 随附目录 58,921 行，38.82%（统计口径见下文，未含此后新增的后处理扩展与 SkeletonUtils、RoomEnvironment） |
| dsh-blender-plugin | runtime `2.1.0`；DSH Blender Bridge addon `1.7`；[来源](https://github.com/sixtysevenlf/dsh-blender-plugin) | runtime：BSD-3-Clause；addon 衍生部分：MIT | `integrations/dsh-blender-plugin/`，Blender GUI 实时通道；addon 源自 [ahujasid/blender-mcp](https://github.com/ahujasid/blender-mcp)，保留其署名 | 目录含若境修改共 37,961 行，25.01% |
| mcp-for-blender | 随附入口与打包声明为 `2.2.2`；[来源](https://github.com/ahujasid/mcp-for-blender) | MIT | `integrations/mcp-for-blender/`，Blender MCP 服务端与 addon；若境增加启动入口、缺失配置兼容补丁，内置启动配置关闭遥测 | 目录含本地补丁共 14,188 行，9.35% |
| 若灵 RuoLing | 本次核对前端清单 `0.3.1`，README 徽章仍为 `0.3.0`；[来源](https://atomgit.com/xiaofengxi/RuoLing) | Apache-2.0 | 同团队既有作品；`modeling/spec.py`、`modeling/blender_worker.py` 改编自其参数化建模与 Blender Worker | 两个改编文件全体 668 行，0.44% |
| opencode | 当前提供的 dev 源码清单 `2.0.32`；原移植提交未记录；[来源](https://github.com/anomalyco/opencode) | MIT | `tools/builtin.py` 的 `_dominant_ending`、`_align_lines`、`_with_region_endings`，用于编辑时保留 CRLF/LF 行尾 | 三个移植后函数 64 行，0.04% |
| awesome-gamedev-agent-skills | 未记录上游发布 tag；若境 `pack.json` 的 `version: 1` 是本地包元数据版本；[来源](https://github.com/gamedev-skills/awesome-gamedev-agent-skills) | Apache-2.0 | 内置精选技能，附加中文展示信息及若境适配约定；本次逐文件核对与本地上游内容一致 | 52 个技能，110 份正文／资料文件（109 Markdown、1 JSON），另计，不进入代码行分母 |

若灵本次核对的本地 HEAD 为 `d4d17c328cafdc5a151b38a39219c16ade2c3075`。该快照确认了来源和当前版本，不证明两个文件最初改编时采用的历史提交。若境没有纳入若灵的 `img2threejs` 目录。

### 代码比例的统计方法

2026-10-23 对以下目录统计，共 **320 个代码文件、151,791 个非空物理行**：

```text
core/ruojing/
web/src/
desktop/src-tauri/src/
integrations/
```

比例 = 对应文件或函数范围内的非空行 ÷ 151,791。包含注释和随附 three.js 构建文件；排除测试目录、隐藏目录、依赖安装目录、一般 dist/build 目录、锁文件及 Markdown/JSON 资料。扩展名和排除规则完整列在统计附件中。该口径不覆盖整个 Git 仓库，也不测量最终安装包大小。

| 互不重复的统计类别 | 非空行 | 占上述范围 |
| --- | ---: | ---: |
| three.js 随附目录 | 58,921 | 38.82% |
| dsh-blender-plugin 目录，含本地修改 | 37,961 | 25.01% |
| mcp-for-blender 目录，含本地补丁 | 14,188 | 9.35% |
| 若灵两个改编文件 | 668 | 0.44% |
| opencode 三个移植后函数 | 64 | 0.04% |
| 其余应用代码 | 39,989 | 26.34% |
| 合计 | 151,791 | 100.00% |

这是**来源相关文件／函数范围占比**，包含改编后新增的代码，不是逐行鉴定的“原样复制比例”。“其余应用代码”也不是经过作者身份审计的“原创率”。jiuwenswarm 和 skillhub 的上游源码纳入量为零，不表示若境没有其他第三方复用。另计的技能资料有 10,760 个非空行，其中也包含 Markdown 代码示例，不应据其未进入代码分母而省略来源。

#### 自主实现比例：两个统计口径

以下以“其余应用代码”39,989 行作为自主实现部分的范围估算，同时披露两个分母，避免将应用层比例误读为全部随附源码的比例。

| 申报口径 | 分母范围 | 自主实现部分估算 | 占比 |
| --- | --- | ---: | ---: |
| 含随附第三方代码的源码口径 | 上述四个统计目录，包含 three.js、dsh-blender-plugin、mcp-for-blender，共 151,791 行 | 39,989 行 | **26.34%** |
| 若境应用层口径 | 从上述范围剔除这三个第三方目录，保留若灵改编文件和 opencode 移植函数，共 40,721 行 | 39,989 行 | **98.20%** |

计算关系：151,791 − 58,921 − 37,961 − 14,188 = 40,721 行；应用层再扣除若灵两个改编文件 668 行和 opencode 三个移植后函数 64 行，得到 39,989 行。两个比例分别为 39,989 ÷ 151,791 和 39,989 ÷ 40,721，保留两位小数。

可直接填写申报表的文字：

> 按已登记第三方来源及文件／函数范围统计，若境自主实现部分暂估为 39,989 个非空物理行。在包含随附 three.js、Blender 插件等代码的统计范围内，占比约 26.34%（39,989／151,791）；剔除上述第三方目录后，在若境应用层代码中占比约 98.20%（39,989／40,721）。应用层另有 732 行属于若灵改编文件和 opencode 移植函数范围。统计包含注释，不含依赖安装目录、测试及另行披露的技能资料；比例反映已登记来源下的范围估算，不构成逐行原创鉴定。

参考 jiuwenswarm 设计后独立编写的若境运行逻辑，以及独立实现的 skillhub 格式适配代码，计入上述应用实现部分；它们的上游实现源码纳入量仍为 0 行。随附第三方目录中的本地修改没有另行拆出计入自主实现分子。

若申报表只提供一个比例栏且没有另定统计规则，填写“26.34%（含随附第三方代码）”，并在备注中补充“应用层口径 98.20%”；若主办方规定了统计范围，应按其规则重新计算，不能省略分母范围单独填报 98.20%。

原核对快照的合并清单指纹为 `8b7f37d62402ce92218d0e81a76caceed26e20d8d075d32c164caaad9b2e97d7`。从仓库根目录可复算：

```powershell
python core/scripts/submission_source_inventory.py --output .validation/submission-source-inventory.json
```

复算脚本只读取列出的代码与技能资料，并写入指定统计文件；不读取运行时存储、用户文档或凭据。

### 通过依赖管理器使用的主要基础组件

这些包通过正常依赖关系使用，没有再按 `node_modules`、Python 安装目录或 Cargo 缓存计入上述分母。**其占比为“不适用此源码口径”，不能写成“安装包中占 0%”。** 下表是直接使用的主要组件；传递依赖和最终分发清单由打包时生成的 `THIRD_PARTY_NOTICES.txt` 补充。

| 组件 | 锁定版本 | 许可证 | 来源与用途 |
| --- | --- | --- | --- |
| React / React DOM | 19.3.0 / 19.3.0 | MIT | [facebook/react](https://github.com/facebook/react)，界面与组件渲染 |
| lucide-react | 0.468.0 | ISC | [lucide-icons/lucide](https://github.com/lucide-icons/lucide)，界面图标 |
| Tauri | 2.12.3 | Apache-2.0 OR MIT | [tauri-apps/tauri](https://github.com/tauri-apps/tauri)，桌面壳 |
| Tauri dialog / opener / single-instance | 2.8.2 / 2.7.1 / 2.5.3 | Apache-2.0 OR MIT | [plugins-workspace](https://github.com/tauri-apps/plugins-workspace)，文件选择、打开链接、单实例 |
| FastAPI / Pydantic | 0.143.0 / 2.14.1 | MIT | [FastAPI](https://github.com/fastapi/fastapi)、[Pydantic](https://github.com/pydantic/pydantic)，本地接口与结构校验 |
| Uvicorn / HTTPX | 0.54.0 / 0.28.1 | BSD-3-Clause | [Uvicorn](https://github.com/encode/uvicorn)、[HTTPX](https://github.com/encode/httpx)，服务运行与 HTTP 调用 |
| MCP Python SDK | 1.30.0 | MIT | [modelcontextprotocol/python-sdk](https://github.com/modelcontextprotocol/python-sdk)，MCP 协议；不是 openJiuwen 的 agent-protocol |
| cryptography | 50.0.2 | Apache-2.0 OR BSD-3-Clause | [pyca/cryptography](https://github.com/pyca/cryptography)，密码学与签名相关能力 |
| websockets | 17.2 | BSD-3-Clause | [python-websockets/websockets](https://github.com/python-websockets/websockets)，WebSocket 通信 |
| Pillow | 12.3.0 | MIT-CMU | [python-pillow/Pillow](https://github.com/python-pillow/Pillow)，图像处理 |
| Vite / TypeScript | 6.4.4 / 5.9.3 | MIT / Apache-2.0 | [Vite](https://github.com/vitejs/vite)、[TypeScript](https://github.com/microsoft/TypeScript)，前端构建与类型检查 |

前端版本取自 `web/package-lock.json`，Rust 版本取自 `desktop/src-tauri/Cargo.lock`，Python 包版本与 wheel 哈希取自 `core/requirements.lock`；锁定计划不等于已重新验证整个安装包。Python 构建脚本固定 Windows embeddable 3.12.8（[Python](https://www.python.org/)，PSF-2.0 及附带许可），Node.js 当前暂存记录为 v24.14.1（[Node.js](https://nodejs.org/)，MIT 及附带依赖许可）。CI 固定使用 Node.js 24.14.1 与 Rust 1.98.1；发布包仍以构建清单记录的实际版本为准。

Godot、Unity、Unreal Engine、Blender 等由用户安装的外部工具，及调用的云端模型服务，应按演示时实际版本和服务条款另外记录；兼容这些工具不意味着将其源码纳入若境。安装器中的 WebView2 等再分发组件也不能归为若境自有开源代码。

### 其他设计参考

| 项目 | 当前可核对的版本与来源 | 许可证／参考方式 | 源码纳入量 |
| --- | --- | --- | --- |
| Codex | 用户提供的 main 源码快照；Cargo 工作区版本为占位 `0.0.0`，原参考提交未记录；[来源](https://github.com/openai/codex) | Apache-2.0；工具并发、修改校验、上下文处理与会话日志设计 | 0 行 |
| DeepSeek Harness | 设计参考为本地 `0.2.1-alpha.2`，SDK 适配对照本地 `0.3.0-rc.4`；[来源](https://github.com/deepseek-ai/deepseek-harness) | MIT；压缩、输出留存、重试、JSONL 持久化等设计；测试夹具 `core/tests/fixtures/dsh_subagent_send_message.json` 由其 `snapshots/sdk/subagent-send-message` 精简得到 | 0 行源码；1 个测试夹具 |
| PilotDeck | 本地清单 `0.1.0`；[来源](https://github.com/OpenBMB/PilotDeck) | AGPL-3.0；按既有开发记录，仅参考 README 的工作空间、白盒记忆与常驻任务产品说明 | 0 行 |
| Dify | 本地 web 清单 `1.17.1`；[来源](https://github.com/langgenius/dify) | Dify Open Source License（修改的 Apache-2.0）；只参考画布交互 | 0 行 |
| guizang-game-skill | 本地工作区快照，无版本号；[来源](https://github.com/op7418/guizang-game-skill) | AGPL-3.0；只参考动作游戏制作清单覆盖的问题范围，`ruojing_craft` 技能包为独立撰写 | 0 行 |

上述版本是本次核对信息，不能据此证明最初参考时的精确提交。若境没有因设计参考而安装这些项目的 runtime；具体采用的设计见 `NOTICE`、[专家运行时](expert-runtime.md) 和 [工作空间说明](workspace-runtime.md)。

来源声明保存在根目录 `NOTICE`，实际随附代码继续保留自己的 LICENSE、版权和修改说明。**新增一条 NOTICE 不替代这些许可证义务。** 安装包另由 `desktop/scripts/third-party-notices.mjs` 汇集许可文本；本文不将 Apache-2.0、MIT、BSD、ISC、AGPL 或 Dify 的不同条件概括为同一种许可。

## 二、数据来源、获取方式与处理

若境当前主要通过模型推理 API 执行任务，未在本项目中实现或声明自有大模型训练／微调。知识库和项目记忆用于任务检索与上下文，不应在申报中称为“自建训练数据集”。

| 数据类别 | 获取方式 | 授权与处理说明 |
| --- | --- | --- |
| 用户需求、代码工程、参考图片和本地资料 | 用户输入、上传或选择文件夹；本地知识采集为 UTF-8 Markdown/TXT | 权利来自用户自有内容或所持授权，应用无法自动证明版权；用于参赛演示的具体素材需有相应依据 |
| GitHub / AtomGit 知识资料 | 官方 API 读取指定仓库、分支／提交及子目录的 Markdown/TXT，保存固定提交与文件出处 | 公开可访问不等于可自由再分发；私有资料还需账户读取权限。按仓库及具体文件许可使用，不执行所采集仓库的代码 |
| 掘金公开文章／作者近期文章 | 公开列表与正文提取；不绕过登录、验证码，不抓图片、评论或追踪外链 | 原文权利归作者；记录原链接。检索或阅读用途不自动赋予全文公开和商业再分发许可 |
| 飞书 docx／wiki 指向的 docx | 经租户授权的应用凭据或有效令牌，读取指定文档纯文本并核对 revision | 需要文档访问权限；访问许可不自动等于公开许可。当前支持范围不含整个空间、附件、表格或图片 |
| 内置第三方技能资料 | 随应用分发的 52 个精选技能及参考文件 | Apache-2.0 来源、LICENSE 和 NOTICE 随包保留，中文展示与适配约定由若境附加 |
| 引擎 API 文档 | `lookup_api` 在运行时读取本机 Godot 源码的类文档 | 依据 Godot 对应文件的 MIT 许可使用；若境不随附该文档，版本随用户本机源码，应按演示环境记录 |
| 图像、3D 资产及模型输出 | 按用户选择调用生成服务、导入本地文件，或用参数化 Blender 流程生成 | 区分原始参考素材授权、生成服务条款和输出可用范围，不承诺所有生成内容当然可商用 |
| 验证数据 | 仓库示例、测试夹具、受控接口响应、真实任务及浏览器验收记录 | 测试夹具与模拟结果不能包装成真实用户数据或真实远端授权测试；保留失败与限额中止结果 |

已实现的数据处理包括：首次采集默认草稿；保留来源、时间、哈希、仓库提交或文档 revision；按项目、专家、引擎和发布状态筛选；运行开始时冻结引用版本；同步冲突与源文件删除不直接覆盖人工修改。详情见 [知识来源说明](knowledge-sources.md)。

本地存储不等于全程离线：选中的提示词、代码片段、知识正文，以及需要视觉处理的图片／截图，可以被发送到配置的模型或生成服务。外部服务的留存与训练使用政策取决于该服务及账号设置，若境不能代其作出承诺。自定义 Skill 的 ZIP 导出本身为本地操作，不上传市场。

知识来源令牌、飞书 App Secret 或手填令牌目前在后端本地 `library.json` 中明文保存；接口隐藏密钥，普通设置导出不包含这些密钥，但整目录备份会包含。来源删除／归档也不等于删除历史运行和不可变版本正文，目前版本正文不会自动清理。因此不能在申报中写“全部凭据均已加密”或“删除即彻底清除所有副本”。

现有记录已实网验证 GitHub `octocat/Spoon-Knife`、掘金指定文章和作者近期文章采集；AtomGit 与飞书为接口模拟和前端流程验证，尚无真实授权账户完成导入联调。支持某个来源不代表参赛演示已经使用该来源，更不代表其中每份资料都已取得公开授权。

正式提交的实际数据清单，应与演示所用资料逐项对应，记录“名称／来源、获取日期、用途、许可或授权依据、是否随作品分发”。本文说明系统能力和已知验证数据，不替用户对未检查的私有资料作出授权声明。评审材料可使用脱敏样例、来源链接、哈希和授权说明，无需附上 API Key、访问令牌或私有文档全文。

## 三、算法原理、设计思路与工程贡献

### 任务依赖与交付判定

制作人将目标拆成带 `depends_on` 和必要产出的任务图，专家拥有独立上下文、工具权限与预算。调度器只放行依赖成功的任务；达到步数上限、缺少必要产出或报告等情况保留未完成原因。最终交付取决于任务图整体状态与最终 QA，不能只凭某个 Agent 返回了一段总结认定成功。

jiuwenswarm 为部分完成判定提供设计参考。若境围绕游戏项目实现的结合点包括：必要工程文件检查、写入归属冲突约束、最终 QA 覆盖上游任务、修复与重新规划预算，以及与工程版本绑定的验收证据。实现位置为 `runtime/agent.py`、`runtime/team.py`、`runtime/workflows.py` 和 `acceptance.py`。

### 知识检索与可修订记忆

本地检索使用 BM25 词频与文档长度归一化：英文按标识词切分，中文采用相邻双字片段；参数为 `k1=1.2`、`b=0.75`。查询先按适用范围过滤，再排序并读取正文；长文按片段评分后选取，返回原文字符位置。算法是已有方法，若境的实现重点是范围隔离、来源追踪和固定版本读取，而非宣称发明 BM25。

本项目规范常驻预算为 6000 字；目录和检索按需提供其余资料，每次正文读取最多 6000 字、每专家会话累计最多 24000 字。项目记忆可人工修改、停用和恢复版本，并保留来源与工程版本关系。不能把关键词检索表述为已接入向量数据库、agent-memory 或自学习语义模型。实现见 `retrieval.py`、`tools/knowledge.py`、`project_memory.py`。

### 真实试玩、视觉检查与修复闭环

Web 游戏可在真实 Chromium 浏览器中执行操作，采集页面状态、运行错误和截图，并配合视觉模型评审。制作流程将体验问题交给相应专家修复，再重新运行与验收；工程发生修改时，旧版验收证据不能直接替代新版检查。相关实现见 `playtesting.py`、`visual.py`、`acceptance.py`，能力边界见 [游戏体验官](playtester.md) 与 [视觉审查](visual-review.md)。

浏览器和视觉模型可以检查可见结果及已执行操作，但不证明所有玩法路径、长期趣味性、音频听感或真实手机性能均已验证。“检查通过”应始终附上覆盖范围。

### 可恢复执行与资产生产

运行过程采用增量检查点和 JSONL 记录保存消息、工具结果与任务状态；恢复时可复用已经持久化确认的工具结果，不能宣称任意外部副作用都具备 exactly-once 保证。大工具输出归档、历史压缩、有界重试与成本预算用于约束长任务的上下文和资源消耗。这些机制参考了 Codex 与 DeepSeek Harness，并沿用若境自己的存储格式和 Python 实现。

参数化 3D 建模采用结构化 ModelSpec，校验零件、材质及引用后交给 Blender 生成游戏资产；该契约与 Worker 部分改编自若灵。实时 Blender 通道和 MCP 操作借助上文列明的第三方插件。贡献可表述为游戏资产生产流程的整合、约束和验证，不能将插件全部能力归为若境自行发明。

### 对评审可验证的贡献表述

若境的主要工程贡献是把游戏专家分工、任务依赖、可编辑记忆、固定版本资料、浏览器试玩、视觉检查和工程验收组合成可追踪的制作闭环，并补充可向 Agentic Hub 生态导出的技能资产。基础模型、BM25、第三方引擎和随附插件分别披露来源。

论证时可展示一次完整任务的计划、引用版本、工具执行、失败原因、修复、重测及交付证据。现有知识检索真实评测规模较小，每组每题仅一次，不能据此宣称稳定的通过率提升、普遍节省 Token 或领先性能。本说明展示设计与工程实现，不把未经检索论证的“全球首创算法”或未经测试的效果写成事实。
