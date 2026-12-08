<p align="center">
  <img src="docs/screenshots/logo.png" width="128" alt="若境 RuoJing 标志">
</p>

<h1 align="center">若境 RuoJing</h1>

<p align="center"><strong>从一句游戏创意，到可试玩、可修改、可交付的作品。</strong></p>

<p align="center">Agent 专家协作 · 规则画布编排 · 真实试玩验收 · Vibe Pay 游戏变现</p>

<p align="center">
  <a href="#简介">简介</a> ·
  <a href="#安装与启动">安装与启动</a> ·
  <a href="#快速上手">快速上手</a> ·
  <a href="#文档导航">文档导航</a> ·
  <a href="CHANGELOG.md">更新记录</a> ·
  <a href="#参与贡献">参与贡献</a>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-5b67d6" alt="License: Apache-2.0"></a>
  <a href="CHANGELOG.md"><img src="https://img.shields.io/badge/version-0.4.2-5b67d6" alt="Version: 0.4.2"></a>
  <a href="CHANGELOG.md"><img src="https://img.shields.io/badge/status-development-8b5cf6" alt="Status: development"></a>
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776ab" alt="Python: 3.11+">
  <img src="https://img.shields.io/badge/Node.js-24%2B-339933" alt="Node.js: 24+">
  <img src="https://img.shields.io/badge/desktop-Windows%2010%20%2F%2011-0078d4" alt="Desktop: Windows 10 / 11">
</p>

![若境创作首页，右侧展示可拖动旋转的星灵模型](docs/screenshots/ui-moon-home.png)

*拖动首页右侧的星灵可以观察角色受光。浅色主题使用柔光。切到深色主题，掌心星球会泛起蓝紫色的光，照亮指尖和脸颊。点进输入框可展开草稿，按 Esc 收起后仍可继续编辑。[截图说明](docs/screenshots/README.md)*

## 简介

若境是一款面向游戏创作者的本地 Agent 客户端。用自然语言描述玩法、画风和交付目标，可以由一个智能体独立制作与自测，也可以由制作人协调你选择的专家完成工程、资产和验收。你也可以打开已有项目，只修改其中一项功能，或从内置示例开始改造。

工作台把制作过程保留为可查看的任务、文件差异、运行日志和版本历史。Web 游戏可以在桌面与手机尺寸下实际试玩，再对照截图检查问题；完成后下载工程，或通过独立的 Vibe Pay 商店提供付费解锁。

3D 建模会提供快速预览与[交付校验报告](docs/model-delivery.md)，明确已检测的外部依赖和未完成检查。任务卡上的「运行记录」可直接打开[只读回放](docs/run-replay.md)，查看已保存的对话和工具输出。

## 为什么选择若境

| 能力 | 你可以完成的工作 |
| --- | --- |
| 专家团队协作 | 从完整游戏、增量修改到单项资产，按任务组织制作人、策划、美术、工程师与 QA；支持自定义团队、单专家调用及运行中委派[只读子代理](docs/subagents.md)。 |
| 可选制作流程 | [单智能体](docs/creation-modes.md)独立制作与自测，专家团可勾选成员；支持项目引擎内制作、HTML 程序化或 Blender，图片与 AI 3D 生成可分别开启，项目后续修改沿用选择。 |
| 规则画布 | 用数值、角色、关卡和规则节点表达设计，查看待同步变化，并设置阶段确认、产出确认及 Token 额度。[特效工作台](docs/canvas-creation.md)支持 AI 描述制作新特效、手动编辑图层与时间线，以及像素、2D、3D 预览、保存和导出。 |
| [实际试玩与视觉验收](docs/visual-review.md) | 保存桌面/手机输入、玩法断言、关键截图与视觉问题；按负责人修复并复验，查看参考图和前后版本对照。 |
| 多引擎与游戏资产 | 支持 Web、Godot、Cocos、Unity、Unreal、微信小程序、Android 的对应适配，以及 AOT 首期 Web + Windows 运行验证；提供图像生成、3D 资产、Blender 实时建模和角色动画管线。 |
| 游戏特效 | 「像素特效」分类预览 12 款 pixelfx 效果与自制护盾，「2D 特效」分类提供若境自制的平滑 2D 动画，「3D 特效」分类提供 three.js 实时渲染的立体特效，「自制特效」分类汇总若境原创的全部特效；均可调整配色、速度和镜像，保存到项目资产，导出透明精灵图与动画 JSON。「特效训练场」可对着靶子连续释放 3D 攻击特效，调节命中时的镜头震动、顿帧、闪光与伤害数字。[用法](docs/pixel-effects.md) |
| Skill、知识与项目记忆 | 选择或定制制作方法，引用有来源和版本的知识，保留项目决定；工作空间可从失败证据创建待评测候选，支持历史与人工发布。[用法](docs/skill-evolution.md) |
| 生态开发工作台 | 对话生成和编辑 Skill、专家预设、技能与画布模板插件包；独立项目试运行，保留版本和调用记录，安装副本或导出分享。[用法](docs/ecosystem-development.md) |
| Harness 配置与评测 | 按运行冻结角色和提示词配置，通过 CLI/API 选择变体；支持工具指南版本管理、生命周期 Hook、定向源码互评及六题 Web 隔离 A/B。[用法](docs/harness.md) · [v2 配置](docs/harness-v2.md) |
| 可追溯的制作过程 | 查看任务文件差异、运行预算与估算费用；中断后核对并恢复，通过只读回放查看当时的任务与工具动态。 |
| 从交付到变现 | 导出源码、构建产物与独立商店；支持试玩、支付宝网页收款、付费访问、购买恢复和退款撤权。 |

## 最新动态

**2026-11-25 技能评测恢复与受控试点**

技能 A/B 中断后可点击「继续本轮」，保留已完成题组并沿用剩余额度。Web 自动回归可复用核验通过的试玩报告和截图。两项提示词改动在受控试点的留出题上与基线持平。[Skill 评测](docs/skill-evolution.md) · [试玩指标与试点](docs/web-benchmark.md#自动回归的试玩次数和岗位用量)

**2026-11-22 开发分支合并验收**

在画布上可把角色、剧情、地图标记、合成配方和引用素材一起送入游戏制作，也可导出同一份设计包。Godot 的修改先在暂存工程试玩，通过后更新正式工程。Unreal 项目可从「试玩」检查并启动已导出的 Windows 游戏包。[画布用法](docs/canvas-creation.md) · [合并与试玩验收报告](docs/evidence/integration-20261122.md)

源码版本为 **0.4.2**。该版本新增[生态开发工作台](docs/ecosystem-development.md)，支持从已有项目提炼 Skill、专家预设与插件；项目「专家团」支持[多个聊天与上下文续接](docs/project-conversations.md)。首页星灵、全窗口 3D 工作台、像素特效与六项内置制作 Skill 继续保留。[完整更新记录](CHANGELOG.md)

**0.4.2 首页布局重建 · 2026-11-09**

首页右侧星灵缩小并下移，调整桌面与平板布局中的留白。版本保持 0.4.2，新的 Windows x64 安装包与验证范围见 [本次重建记录](docs/evidence/rebuild-0.4.2-20261109-185135.md)。

**0.4.2 本地测试版 · 2026-11-09**

Windows x64 安装包包含生态开发、项目能力提炼和多聊天上下文续接。已完成对应模块回归、桌面/手机浏览器检查及随包启动验证。[安装包与验证记录](docs/evidence/release-0.4.2.md)

**0.4.0 测试版重建 · 2026-11-05**

Windows 测试安装包的版本为 **0.4.0**。[安装包与验证记录](docs/evidence/rebuild-0.4.0-20261105-203207.md)

- [单文件 HTML 交付](docs/token-efficiency.md)：随包提供本地编译器，可直接试玩独立产物；调整文件读取、编辑与摘要流程，减少重复调用。
- [生成恢复](docs/async-runtime.md)：图片、视频与 3D 复用已保存结果，[画布工作流](docs/canvas-creation.md)保留完成节点并提示未知结果确认。
- [动态只读子代理](docs/subagents.md)：支持数量、并发、预算和恢复记录；[执行权限](docs/composer-controls.md)增加明确确认后生效的单次运行主机访问。

**0.4.0 测试版重建 · 2026-11-04**

- [创作画布](docs/canvas-creation.md)：编辑区随工作台切换浅色、深色或跟随系统。文本、图片、视频、3D 节点与批量工作流支持结果来源、失败重试和停止确认。
- [角色工作流](docs/character-workflow.md)：分阶段确认、Blender 编辑、VRM/VRMA 动作与版本交付；[创作模板](docs/game-templates.md)可从已验收版本复用工程。
- [应用更新](docs/app-updates.md)：新增检查、下载和安装入口及签名发布脚本；本次普通测试安装包尚未启用签名在线更新。

**0.4.0 · 2026-11-03**

- 技能与流程：[在线技能市场](docs/skill-market.md)支持浏览、安装更新与发布；新增 [6 个工作室流程技能](docs/game-studio-skills.md)及按任务加载的上下文适配。
- 六个常驻 Skill 提供基本制作方法；「技能中心 → 技能广场 → 若境实战」另有 13 项按需方法，含数值账本、白盒尺度、分支条件、界面状态、声画与试玩样例。可单独调用系统与数值、关卡、互动叙事、游戏交互专家，或在专家广场选团队模板。见[岗位与技能对照](docs/usage-guide.md#若境实战与专项专家)；运行中的「本次参考」可查实际收到的方法和版本。
- 创作与交付：简洁首页、独立试玩页、固定版本的作品站点与画廊导出；加强 [创作来源](docs/creation-actions.md)、[资产交付](docs/asset-delivery-contracts.md)和模型场景观察。
- 运行与画布：[异步运行](docs/async-runtime.md)、结构化交接及待处理事项，完善画布引用、规则与执行状态；顶部消息入口可跨页面查看待处理任务，支持键盘操作与手机布局。
- 桌面打包：Core、Web、Rust 和安装程序统一为 0.4.0，随附当前源码功能及运行时；增加 [Windows 安装验证工作流](docs/ci-validation.md)。

此前已接入 Web 快速直出、Blender GUI 实时通道、只读运行回放、模型能力与价格配置、任务行级差异。完整范围、对应提交和限制见 [更新记录](CHANGELOG.md)。

Web 游戏可通过本地编译器生成单文件 HTML。glTF/GLB 模型引用的本地网格数据和贴图也能随 HTML 一起交付；无需把素材目录另发给玩家。支持范围和离线试玩方法见[单文件打包说明](docs/token-efficiency.md#打包使用与限制)。

## 安装与启动

### 环境要求

| 环境 | 要求与用途 |
| --- | --- |
| 操作系统 | 桌面安装包面向 Windows 10 / 11 x64；后端另有 Windows/Linux 离线回归配置。 |
| Python | 源码运行需要 3.11+，已有验证环境为 3.12.8；桌面安装包内置运行时。 |
| Node.js | 前端开发与构建使用 24+；桌面安装包随附 Blender 实时通道所需的 Node.js。 |
| 模型服务 | Agent 制作需要支持工具调用的模型；图片评审还需要可用的视觉模型。内置示例试玩不需要模型 API Key。 |
| 浏览器 | 实际 Web 试玩需要 Edge、Chrome 或 Chromium，可在设置中指定可执行文件。 |
| 可选引擎与平台 | 按项目安装 Godot 4.x、Blender 4.2+、Cocos Creator、Unity、Unreal、微信开发者工具或 Android 工具链；Web 项目不要求全部安装。 |
| 桌面开发工具 | 从源码运行或构建 Tauri 桌面壳，需要 Rust stable、Windows C++ 构建工具及 WebView2。 |

### 桌面版

取得 Windows 安装包后运行安装程序，从开始菜单启动「若境」。安装包包含 Python 与 Node.js，游戏引擎和 Blender 本体按需另装；WebView2 缺失时由安装程序处理。

0.4.0 包含 [Agentic Hub 在线技能市场](docs/skill-market.md)：客户端连接官方或已有市场，支持浏览、普通 Skill 安装更新和发布；市场服务器不随安装包安装。旧安装包需升级到本版才能包含此功能。

桌面数据位于 `%APPDATA%\若境`。升级保留已有数据；仅拉取源码不会更新已安装客户端，需要重新构建并安装更新包。构建方法见 [桌面打包说明](docs/development.md#打包桌面应用)。

支持更新的新客户端可在左侧「更新」中检查版本、查看说明、下载更新并确认安装重启，默认连接 [AtomGit Release](https://atomgit.com/xiaofengxi/RuoJing/releases)。公开发布时需附带 `latest.json`、签名安装包，并在客户端配置对应公钥；尚未启用时页面会明确提示。首次接入与发布步骤见 [应用更新说明](docs/app-updates.md)。

### 源码版

取得本分支源码后，在仓库根目录的 PowerShell 中执行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\core\requirements.txt

npm --prefix web ci
npm --prefix web run build

.\.venv\Scripts\python.exe -m uvicorn ruojing.app:app --app-dir core --host 127.0.0.1 --port 8765
```

打开 [http://127.0.0.1:8765](http://127.0.0.1:8765)，在「连接若境」中输入后端终端显示的本次配对码。保持终端运行，按 `Ctrl+C` 停止；后端重启后使用新的配对码。

开发时也可分别运行 Vite 与后端，使用 [http://localhost:5173](http://localhost:5173)。热重载、端口配置、桌面开发命令和模型配置示例见 [源码开发说明](docs/development.md)。

## 快速上手

### 1. 先用内置示例试玩

首页「先玩一局」提供流星闪避、霓虹打砖块、萌宠记忆翻牌。《流星闪避》有三段护航路线。擦身可以充能，冲刺可以撞碎陨石，按住 X 可发射脉冲拦截撞向中继站的彗星。穿过信标可以修复飞船和中继站护盾。点击「立即试玩」直接体验，不创建项目。点击「复制改造」会复制为独立项目，保留示例原件和初始版本，并准备试玩版及商店商品配置。打开示例不调用模型 API。让专家修改时才需要配置模型。

### 2. 配置模型与制作工具

在「设置 → 大语言模型」选择 OpenAI Chat Completions、OpenAI Responses、Anthropic Messages 或 Google Gemini 协议，填写服务地址、API Key 和模型名称，测试连接后保存。Qwen、DeepSeek、GLM、Kimi、Doubao 等兼容端点可选 Chat Completions。专家独立连接也可单独选择协议。

配置了若境云模型网关的版本支持登录后直接创作，并在「设置 → 大语言模型」查看积分余额、任务扣费和充值订单。[若境云模型部署说明](docs/cloud-model.md)

在「设置 → 语音生成」选择 Fish Audio、MiniMax、火山引擎或阿里云百炼 Qwen-TTS，保存密钥和音色后可输入台词试听。在项目资产库的「生成资产 → 语音」生成的台词和旁白会保存为音频素材。

主模型需要支持工具调用。截图与参考图评审使用同一服务地址下配置的视觉模型；连接成功不代表所有图片、工具和长任务能力都已验证。模型连接测试会发送少量请求，相关能力与用户单价可在设置中维护。

专家团可在同一设置页启用[混合模型](docs/team-fusion.md)：配置领导模型负责规划和最终 QA，经济模型负责制作与自测；固定制作流程也会经过领导模型检查。混合模式需选择 QA，两种模型共用当前服务连接，选择随运行保存。

在运行卡片点击「暂停运行」，已开始的写入会收尾。重开若境后，点击「从中断处继续」接回原任务；已提交且有完整回执的素材会复用原任务编号。项目工作空间的「任务环境检查」可以选择项目专家、画布节点或专家团，查看执行模型、选用来源和工具能力。

在「设置 → 大语言模型」填写 `https://8888.name/v1` 和 `gpt-6.2-astra` 后，可从设置或工作台右上角的选模器选择低、中、高、最高四档。最高档发送 `max`。[真实中转与交互验收](docs/evidence/runtime-relay-20261121.md)

长任务压缩历史时，“错误与修复”保留工具失败原因，“已执行工作与证据”记录随后成功的操作。重新打开任务后可继续按原调用核对。[专家运行与历史摘要](docs/expert-runtime.md)

长任务遇到限流或过载时会等待重试，次数可在「设置 → Agent 运行」调整；等待用尽后保留成果并暂停，稍后在运行卡片中继续，重启应用不会自动重试这类暂停。「设置 → 大语言模型」还可调整截断后的输出上限，设为 0 关闭临时提升。具体限制见 [专家运行时](docs/expert-runtime.md#长上下文工具输出与恢复)。

服务端报告模型窗口后，工具输出和归档回读会自动按这个窗口分页，任务重开后继续生效。

上下文容量、单次输出额度与整次运行累计 Token 预算分别生效；DeepSeek Flash/V4 的内置窗口估算已校正为 1,048,576 Token，能力表可覆盖网关限制。计数示例及质量、输出额度等评测参数见 [Token 对照记录](docs/token-efficiency.md#2026-11-15-模型窗口与累计预算口径) 和 [Web 基准](docs/web-benchmark.md)。

自动试玩会定位唯一可交互的选择器目标；多个可操作匹配需明确指定。结算后的禁止移动可用负向状态检查，记录禁用或遮挡原因，仍须单独验证正常移动。协议与重放说明见 [游戏体验官](docs/playtester.md)。

在「设置 → 引擎」核对浏览器和所用引擎的路径。需要实时 Blender 建模时，到「扩展 → 插件」点击「启动并连接 Blender」，再开启通道供建模专家使用。详见 [Blender 实时通道](docs/dsh-blender-setup.md)。

需要同一 Rust 核心在 Web 与 Windows 上运行时，可选择 AOT（2D）。浏览器和 Windows 原生窗口均支持移动、计分、暂停与重开；工程页可选择平台导出，下载 EXE 后双击试玩。工具链要求、运行步骤和当前范围见 [AOT 桥接说明](docs/aot-bridge.md)。

制作微信小程序或 Android 应用时，选择对应项目类型，在「设置 → 引擎」检测环境并保存路径，在工程工具栏打开开发工具、校验、运行或导出。Android 模板需要 JDK 17+、Gradle 9.2.1 与 API 36；微信运行检查还需要登录开发者工具、开启服务端口并配置自动化组件。安装入口、设备选择和验证范围见 [本机工具链说明](docs/local-toolchains.md)。

### 3. 描述创意，确认制作目标

首页可直接选择单智能体或专家团，新安装默认单智能体；展开「高级设置」可选择引擎、2D/3D、制作方式与质量，分别开关 AI 图片与 3D 生成，或勾选专家团成员。Skill、灵感模板与验证卡仍可使用。写清玩法、输入方式、画面风格和胜负条件，例如：

> 做一个像素风横版跳跃游戏：小猫可以二段跳，收集星星并躲避尖刺。提供开始、暂停、结算和重开，兼容键盘与手机触屏，先完成一关可试玩版本。

专家团模式可用「先确认计划」在制作前展示任务图与验收清单；单智能体直接独立制作与自测。制作过程中均可补充要求。选择「项目引擎内制作」可直接使用 UE 等当前引擎；选择 Blender 时则保留实际建模要求。[模式与能力配置](docs/creation-modes.md)

![若境项目专家团：需求输入、制作阶段与运行记录](docs/screenshots/ui-team.png)

### 4. 用规则画布细化设计

在「画布」中组织数值、角色、关卡、规则与便签，查看节点之间的关系及待同步变化。可对阶段设置开始前确认、产出后确认和 Token 上限，在继续下游任务前检查成果。

![若境规则画布：基础数值、角色、碰撞规则与 AI 助手](docs/screenshots/ui-canvas.png)

画布执行与权限边界见 [阶段确认与预算](docs/permissions.md)。已有工程也可在「我的项目 → 打开已有项目」接入，源码位置与内部记录分别管理，详见 [项目保存位置](docs/project-locations.md)。

### 5. 试玩、复查并交付

项目使用独立的「专家团」与「试玩」标签页，分别提供完整创作区域和游戏预览。停留在试玩页时保留已加载版本，更新后可选择「试玩新版本」；创作页支持撤销本轮修改。专家团的体验官会保存桌面/手机操作、截图与问题，再由对应专家修复和重新验收。视觉面板可并排、叠加或查看上一轮同场景画面；「接受差异并反馈」会交给制作人处理，不会直接把失败报告变成通过。

顶部「发布作品」可导出独立静态网站，包含游戏版本、分享入口和部署说明，支持只公开试玩版或完整游戏免费公开。下载不等于已上线，部署到自己的服务器或静态托管后才有公网访问地址。可从当前版本的真实游戏画面（试玩截图或一键拍摄的首屏）中选封面，用于作品页和画廊卡片；也可套用内置模板生成竖版海报、分享卡等宣传图。范围与用法见 [轻量创作与独立发布](docs/creation-delivery.md)。

Web 项目可点击「验证当前版本」，固定事后清单、设备和流程范围后执行只读试玩与 QA。项目页、试玩及发布共用当前交付状态；修改文件或来源、恢复历史、新验证失败后，旧通过结论不能代表当前工程。失败时可生成可编辑修复需求。聊天、附件与试玩草稿支持切页和刷新恢复；创建和上传响应丢失后可重试原请求。机制与限制见 [Web 原型交付闭环](docs/web-delivery.md)。

「我的项目」中的「导出作品画廊」可将最多 12 个 Web 游戏打包为独立作品集，逐个选择公开范围并填写公开简介。部署后的画廊支持搜索、筛选、独立游戏链接和手机试玩，无需运行若境创作后台。

项目页的「版本历史 → 从此版试做」可从旧版创建独立项目。任务详情的「查看行级差异」可核对最终改动及逐次写入。

完成后可下载工程与构建产物，查看版本历史、文件差异或「本次需求 → 运行回放」。回放只读取日志，不重新调用模型或执行工具。

当前源码还支持[保存创作模板](docs/game-templates.md)：在项目页选择已验收版本，手动填写或由 AI 整理复用说明，关联项目 Skill；之后在首页「我的创作模板」中试玩或创建独立新项目。填写的改造要求会进入需求框，发送后才开始专家修改。模板保存在本机，已安装客户端需重新构建并更新后才能使用。

在项目「工作空间 → 失败经验与改进候选」查看历史问题及来源，按需创建待验证的方法。创建不调用模型，也不会立即启用；后续真实 A/B 会产生模型调用，通过后仍由你确认发布。详见 [Skill 演进](docs/skill-evolution.md)。

需要售卖 Web 游戏时，在「商业化」填写商品和售后信息，导出独立的 Vibe Pay 商店。无凭证演示模式可体验购买流程；真实收款还需要商户配置与联调。目前未用真实商户凭证验证交易，部署步骤见 [独立商店说明](core/ruojing/payments/DEPLOY.md)。

更多项目编辑、Skill、知识来源、MCP、存储与社区操作见 [完整使用指南](docs/usage-guide.md)。

## 配置与数据

| 位置或配置 | 作用 |
| --- | --- |
| 源码版 `storage/` | 默认保存设置、项目元数据、资产、运行记录与知识版本。 |
| 桌面版 `%APPDATA%\若境` | 保存桌面应用数据；核心日志位于其中的 `logs/core.log`。 |
| `RUOJING_HOME` | 直接运行后端时指定内部数据目录。 |
| `RUOJING_CORE_URL` | 为桌面壳或前端开发代理指定已有后端地址。 |
| `RUOJING_PYTHON` | 为桌面壳指定 Python 可执行文件。 |
| `RUOJING_NODE` | 为 Blender 实时通道指定 Node.js 可执行文件。 |
| `RUOJING_BUILD_PYTHON` | 为安装包构建指定带 pip 的 Python。 |

项目源码可放在自选目录，内部运行记录仍由若境管理。「下载工程」不包含全部设置、历史与未导入资产，不能代替完整数据备份。设置迁移不导出 API Key，换机后需重新配置模型凭据；详见 [项目位置](docs/project-locations.md)、[工作空间](docs/workspace-runtime.md) 与 [本机创作边界](docs/creator-security.md)。

## 文档导航

| 文档 | 内容 |
| --- | --- |
| [完整使用指南](docs/usage-guide.md) | 项目创建、专家团队、编辑交付、Skill、知识、扩展、存储与商业化。 |
| [源码开发与桌面打包](docs/development.md) | 模型配置示例、双终端开发、完整目录结构、测试、运行时与 NSIS 打包。 |
| [更新记录](CHANGELOG.md) · [贡献与提交规范](CONTRIBUTING.md) | 开发快照、实际变化、提交类型与验证要求。 |
| [快速直出](docs/direct-web-workflow.md) · [自动分流](docs/automatic-routing.md) | 制作流程、可选能力与任务选择。 |
| [任务验收](docs/task-acceptance.md) · [游戏体验官](docs/playtester.md) · [视觉对照](docs/visual-review.md) | 目标、真实操作、截图证据、问题修复与复验。 |
| [创作验证与真人试玩](docs/iteration-workflow.md) | 创作阶段、本轮验证卡、真人反馈与下一轮任务草稿。 |
| [Web 原型交付闭环](docs/web-delivery.md) · [创建恢复](docs/creation-recovery.md) | 双修订、当前交付状态、显式固定版本验证、草稿与持久幂等，以及实际验收边界。 |
| [权限与阶段预算](docs/permissions.md) · [运行时补强](docs/runtime-hardening.md) | 工具审批、阶段控制、模型能力、Token 与估算费用。 |
| [专家运行时](docs/expert-runtime.md) · [异步资产任务与定向补充](docs/async-runtime.md) · [运行回放](docs/run-replay.md) | 协作、后台资产执行、定向消息、上下文、故障恢复与只读时间线。 |
| [能力状态与交付](docs/capabilities-and-delivery.md) · [AOT 桥接](docs/aot-bridge.md) | 配置、连接、操作支持与执行结果分离；Web + Windows 共享核心验证。 |
| [项目位置](docs/project-locations.md) · [版本历史](docs/project-history.md) · [工作空间](docs/workspace-runtime.md) | 源码位置、回滚、项目记忆、常驻任务与入口。 |
| [项目聊天与上下文续接](docs/project-conversations.md) | 多聊天切换、交接摘要、提交顺序与每轮历史快照。 |
| [Skill 演进](docs/skill-evolution.md) · [知识来源](docs/knowledge-sources.md) · [Agentic Hub 对接](docs/openjiuwen-integration.md) | 技能版本、候选评测、来源同步与技能包导出。 |
| [生态开发工作台](docs/ecosystem-development.md) | 从开发草稿到试运行、本地安装、插件画布模板和 Skill 发布。 |
| [创作模板与方法复用](docs/game-templates.md) | 从已验收版本保存模板、AI 整理改造项、关联 Skill 和创建独立新项目。 |
| [游戏工作室技能包](docs/game-studio-skills.md) | 参考 Claude Code Game Studios 的 6 个中文流程技能：简报、交接、范围、可玩切片、试玩反馈与交付检查。 |
| [图像生成](docs/image-generation-setup.md) · [Blender 实时通道](docs/dsh-blender-setup.md) · [角色动画](docs/character-animation.md) | 外部生成能力、实时建模、绑骨与精灵图管线。 |
| [本机工具链](docs/local-toolchains.md) · [0.4.0 验证记录](docs/evidence/release-0.4.0.md) | 微信与 Android 配置、构建运行、安装包与验证范围。 |
| [Web 任务基准](docs/web-benchmark.md) · [API 文档](docs/api.md) | 必需规范校验、配对评测、浏览器错误与行为断言、cassette 和接口协议。 |
| [游戏 DSL 试点](docs/dsl.md) | `.rj` / TS 子集共享编译到 Web 与 Godot 4；[五题实测](docs/evidence/dsl-stage0-20261116.md)中 DSL 估算费用较原生 Web 低 53.3%，试玩成功率待同等运行库下重测。[Godot 导出](docs/evidence/dsl-godot-20261116.md)不调用模型，与 Web 逐帧比对逻辑轨迹。 |
| [申报说明](docs/submission-disclosure.md) · [NOTICE](NOTICE) | 组件来源、使用范围、数据与算法说明、许可和署名。 |

### 项目结构

```text
RuoJing/
├── core/                  Python 后端、Agent 运行时、引擎适配与测试
├── dsl/                   游戏 DSL / TS 子集编译器与 Web 代码生成
├── web/                   React + TypeScript + Vite 创作界面
├── desktop/               Tauri 桌面壳、运行时与安装包构建
├── integrations/          随项目分发的 Blender 集成
├── docs/                  功能说明、界面图片与验证记录
├── CHANGELOG.md           按开发快照整理的更新记录
├── CONTRIBUTING.md        开发、验证与提交规范
├── LICENSE                Apache License 2.0
└── NOTICE                 项目与第三方署名
```

<details>
<summary>查看任务分流架构</summary>

![若境任务分流架构](docs/mermaid-diagram.png)

</details>

## 开发与验证

### 测试

完成源码安装后，在仓库根目录执行：

```powershell
Push-Location core
..\.venv\Scripts\python.exe -m pytest
Pop-Location

npm --prefix web test
npm --prefix web run build
```

后端定向回归与前端检查的 CI 配置见 [offline-regression.yml](.github/workflows/offline-regression.yml)。每日北京时间 04:00 增加 Windows/Linux 全量后端回归，也可手动勾选 `full_suite`。Windows 安装包提供独立的手动构建与安装检查，触发方式、产物和验收边界见 [CI 与安装包验证](docs/ci-validation.md)。按改动范围选择检查，并记录真实结果；受控模型回归、浏览器交互和真实服务验证分别说明，不把离线通过当作生成质量或支付交易已验证。

### 构建桌面安装包

准备好 Rust 和 Windows C++ 构建工具后，从仓库根目录执行：

```powershell
npm --prefix desktop ci
npm --prefix desktop run dist
```

流程会准备内置 Python、构建前端、暂存后端与 Blender 集成、收集许可、生成 NSIS 安装包并执行冒烟检查。产物位于 `desktop/src-tauri/target/release/bundle/nsis/`。依赖锁定、离线 Node.js 许可、单独检查与运行时选择见 [详细打包说明](docs/development.md#打包桌面应用)。

## 常见问题

**没有模型 API Key，可以先体验吗？**

可以打开并试玩内置示例，查看工程和现有界面。专家制作、模型评审和候选技能真实 A/B 需要对应的模型配置；生成式资产服务按需配置。

**更新了源码，为什么界面没有变化？**

后端提供的是 `web/dist` 构建结果，需要重新运行 `npm --prefix web run build` 并重启服务。已安装的桌面客户端还需重新打包并安装；源码分支更新不会自动替换安装版。

**连接模型成功，为什么不能看图？**

连接可用不代表模型支持所有能力。检查视觉模型、服务地址、账户权限及能力声明，实际问题以任务记录为准；图片评审的 Token 在有运行上下文时计入对应用量。

**制作中断后要从头开始吗？**

有有效检查点的运行可继续；已记录结果的工具不重复执行。未确认写入、待审批调用或预算不足会要求核对后继续，用户取消的运行不会自动恢复。详见 [恢复机制](docs/expert-runtime.md#会话持久化与重启恢复)。

**可以把若境创作后台直接公开给玩家吗？**

若境是本机创作工具。玩家访问应使用导出的独立游戏或商店服务，创作后台包含工程编辑和模型配置；部署范围见 [独立商店说明](core/ruojing/payments/DEPLOY.md)。

## 参与贡献

欢迎通过仓库的问题与 Pull Request 入口提交改进。报告问题时附上分支或提交号、操作步骤、预期与实际结果，以及已脱敏日志；涉及模型、浏览器或引擎时说明版本和实际验证方式。

功能变化同步更新使用说明与更新记录，提交标题描述具体行为。详细约定见 [CONTRIBUTING](CONTRIBUTING.md)。

## 开源协议

若境采用 [Apache-2.0](LICENSE) 许可。包含的第三方作品与设计参考见 [NOTICE](NOTICE)。

参赛申报所需的组件版本、用途与代码占比、数据来源和算法原理见 [申报说明](docs/submission-disclosure.md)，其中区分了 openJiuwen 的设计参考、格式对接与实际源码复用。

- **ModelSpec 与 Blender Worker**：改编自妹妹产品若灵 RuoLing（Apache-2.0，与若境同属一个团队的姊妹产品），文件开头保留出处与改动说明
- **游戏开发精选技能包**：收录 awesome-gamedev-agent-skills（Apache-2.0），原文未修改，随附上游 LICENSE 与 NOTICE
- **编辑工具的行尾保留**：`edit_file` / `patch_files` 中保留 CRLF/LF 行尾的三个函数移植自 [opencode](https://github.com/anomalyco/opencode)（MIT），代码处注明出处，许可文本见 NOTICE
- **Godot 引擎 API 文档**：MIT License。`lookup_api` 在运行时读取本机 Godot 源码中的文档，若境不随附该文档
- **第三方依赖**：`npm run dist` 时由 `desktop/scripts/third-party-notices.mjs` 收集前端、内置 Python 和 Rust 依赖的许可证文本，与 LICENSE、NOTICE 一起放入安装目录的 `legal/`。生成的网页游戏会复制 three.js，并附带其许可证 `vendor/three/LICENSE`

## 致谢

- Qwen、DeepSeek、GLM、Kimi、Doubao 等 OpenAI 兼容端点：LLM 驱动的专家团队
- Godot、Cocos、Unity、Unreal：游戏引擎
- TypeScript（Apache-2.0）：游戏 TS 子集的语法解析；随编译器分发的许可证由桌面打包脚本收集。
- Blender：参数化建模后端
- 通义万相、Tripo、Meshy：生成式资产后端
- [awesome-gamedev-agent-skills](https://github.com/gamedev-skills/awesome-gamedev-agent-skills)：技能广场中的游戏开发精选技能
- 若灵 RuoLing（若境的妹妹产品）：参数化建模契约与 Blender Worker
- [dsh-blender-plugin](https://github.com/sixtysevenlf/dsh-blender-plugin)（BSD-3-Clause，addon 衍生部分保留 MIT 声明）：`integrations/dsh-blender-plugin/` 内置的 Blender GUI 实时通道后端与 addon（见 [dsh-blender-setup.md](docs/dsh-blender-setup.md)）
- Codex、DeepSeek Harness、jiuwenswarm：专家运行时的工具并发、文件修改匹配与代码搜索、上下文压缩、重试、重复调用提醒、思考内容回传、缓存命中统计与完成条件设计（只参考设计，见 [expert-runtime.md](docs/expert-runtime.md)）
- opencode：编辑工具按行对齐保留行尾（移植，MIT，见 NOTICE）；显式提示词缓存断点策略（只参考设计，未复制代码）
- [FreeHand](https://github.com/microsoft/FreeHand)（MIT）：原生 Anthropic 协议的滚动缓存断点、Responses 会话级缓存路由、模型窗口数值与每步运行状态行（只参考设计和数值，未复制代码，见 [expert-runtime.md](docs/expert-runtime.md)）
- [codegraph](https://github.com/colbymchenry/codegraph)（MIT）：一次调用带回所需源码、内容一致才省略或登记的取舍，用于 DSL 检查失败时附带出错源码的实验开关（只参考设计，未复制代码，见 [expert-runtime.md](docs/expert-runtime.md)）
- PilotDeck：工作空间、白盒记忆与常驻任务的产品设计（只参考 README，见 [workspace-runtime.md](docs/workspace-runtime.md)）
- Dify：规则画布的右键菜单、对齐分布、吸附辅助线、一键整理、连线插入与小地图等编辑交互（只参考设计，未复制代码，见 [api.md](docs/api.md)「规则画布」）
- [guizang-game-skill](https://github.com/op7418/guizang-game-skill)（AGPL-3.0）：动作游戏制作清单覆盖的问题范围（只参考设计，未复制代码，见 `core/ruojing/skillpacks/ruojing_craft/NOTICE`）
- [Pixelle-Video](https://github.com/AIDC-AI/Pixelle-Video)（Apache-2.0）：作品宣传图的 HTML 模板截图合成与 `{{参数:类型=默认值}}` 模板参数（只参考设计，未复制代码，见 [creation-delivery.md](docs/creation-delivery.md)「作品封面与宣传图」）
- RSIGame（Apache-2.0）：盲审三态视觉复验与算术合成、机械代码地图与静态资产/图元客观事实表、单主目标聚焦修复及多轮修复 Champion 检查点保底与饱和早停（只参考设计，未复制代码，见 [visual-review.md](docs/visual-review.md)、[expert-runtime.md](docs/expert-runtime.md)）
