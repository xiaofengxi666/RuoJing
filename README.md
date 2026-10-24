# 若境 (RuoJing)

游戏开发 Agent 客户端 —— AI 驱动的游戏制作专家团队，通过支付宝 Vibe Pay 帮助创作者售卖生成的 Web 游戏。

[快速开始](#快速开始) · [使用示例](#使用示例) · [更新记录](CHANGELOG.md) · [贡献与提交规范](CONTRIBUTING.md)

![若境任务分流架构](docs/mermaid-diagram.png)

## 特性

- **项目工作空间与常驻创作**：项目专属技能、明确的共享资料边界、可修订回滚的白盒记忆、持久化定时任务，以及复用同一执行链的 CLI / MCP / IM 桥接入口。新项目默认隔离，已有项目保留兼容行为。设计参考 PilotDeck 的产品说明，代码独立实现，未引入其源码。详见 [工作空间与长周期创作](docs/workspace-runtime.md)。
- **专家团队协作**：制作人规划、策划写 GDD、美术/建模师制作资产、音效师制作声音反馈与音频模块、动作设计师调校手感、特效工程师制作视觉反馈、程序员实现游戏、QA 测试验收，多任务并发执行
- **Web 快速直出**：网页工程师直接设计、制作与自测，保留桌面/手机交互及最终验收；未配置的可选资产能力可明确跳过并交接替代方案，离线安装包复用自带 Three.js。详见 [快速直出与可选能力](docs/direct-web-workflow.md)。
- **制作方式选择**：可选自动选择技术、HTML 程序化或 Blender 建模，独立于制作流程；规划、制作和修复沿用所选方式，必需的 Blender 建模不会被静默跳过。
- **交付可靠性**：区分完成/未完成/失败，强制最终 QA 与实际检查记录，文件版本冲突保护；详见 [专家团执行与验收](docs/expert-runtime.md)
- **按任务验收与修复回归**：制作前固定本次目标、检查方法与必须保留的行为，支持完整游戏、增量修改、资产和演出；分别记录真实运行、试玩、源码审查及人工未验证项。Web 修复后自动重跑本轮保存的试玩场景。详见 [按制作任务验收](docs/task-acceptance.md)。
- **游戏体验官**：Web 专家团在最终 QA 前实际试玩桌面与手机游戏，保存输入、玩法断言和截图，再调用视觉模型检查布局与反馈。体验问题进入修复与重新试玩，缺少证据或代码更新后不能沿用旧结论；主观建议、未验证项单独展示。
- **专家识图**：专家可用 `view_image` 查看资产库参考图、工程内图片或试玩截图，也可附参考图与当前图片对照，交给视觉模型按指定问题检查；主模型只收到文字结论，不保留图片历史。
- **视觉对照与验收**：固定参考图和视觉标准，保存关键截图、问题负责人及修复记录；支持并排、叠加、局部放大和前后版本对照，未解决的必需问题会阻止交付。同条件受控场景可查看像素变化图。详见 [视觉对照与验收](docs/visual-review.md)。
- **长任务与故障恢复**：保留可回读的完整工具输出、按整轮调用压缩历史、上下文超限时尝试恢复；流式完整性检查、有界重试与重复错误纠正，执行动态展示恢复过程。
- **多引擎支持**：Godot 4、HTML5 网页小游戏、Cocos Creator、Unity、Unreal Engine 5
- **Blender 建模**：支持 headless 参数化建模与 GUI 实时建模；桌面版内置实时通道后端，可一键启动 Blender、连接插件、截图评审并导出 glb。Blender 本体仍需安装，详见 [Blender 实时通道](docs/dsh-blender-setup.md)。
- **生成式资产**：图生图（通义万相、OpenAI DALL-E、ComfyUI）、生成式 3D（Tripo、Meshy、Hunyuan3D-2）
- **角色动画**：生成式 3D 角色自动绑骨并套用标准动作（Tripo/Meshy），可用 Blender 渲染成锚点一致的 2D 精灵图与帧信息，再由视觉模型评审穿插与变形；详见 [角色动画管线](docs/character-animation.md)
- **事件驱动**：WebSocket 实时推送任务进度和专家对话
- **运行恢复**：逐会话 JSONL 检查点支持核心重启后续跑，已记录结果的工具不重复执行；未确认的写入由用户核对后继续，连接恢复后自动补齐项目、任务与执行动态
- **只读运行回放**：按时间线重建任务板和执行动态，支持倍速、逐事件查看与本地日志导入；回放不会重新调用模型或执行工具。详见 [运行回放](docs/run-replay.md)。
- **模型能力、预算与费用**：可声明模型上下文、输出及工具/视觉/思考能力，设置运行 Token 上限，并按用户填写的单价估算费用；历史请求保留当时单价，费用按币种展示。详见 [运行时补强](docs/runtime-hardening.md)。
- **权限与阶段确认**：Blender 实时操作与原生引擎执行支持单次批准，画布任务可设置执行前确认、产出后确认及阶段 Token 上限；权限决定和人工操作保留审计记录。详见 [权限说明](docs/permissions.md)。
- **工程交付**：项目资料编辑、源码 ZIP 下载、构建产物下载；在线编辑文本文件，支持草稿恢复、快捷保存与专家并发修改时的版本冲突保护
- **版本历史与项目记忆**：每轮工程快照、文件差异、关联验收与试玩证据、恢复前自动备份；跨运行保留设计决定、用户修正、否定方案与失败经验，可按需检索和停用。详见 [工程版本历史](docs/project-history.md)。
- **Vibe Pay 游戏变现**：商品定价与独立商店导出，支付宝网页收款、订单查验、付款后游戏访问、购买恢复码、退款撤权；试玩与完整游戏分离，支持无需凭证的本地演示
- **设置中心**：配置总览、分类搜索、创作默认参数、浅色/深色主题、模型连接测试、生成服务、引擎路径、Agent 并发配置，以及无 API Key 的设置备份与迁移
- **Skill 与长期记忆**：6 个内置游戏制作技能、可复制定制的制作模板、Markdown 导入/导出、角色与引擎筛选，以及支持 JSON/TXT 导入和去重的长期偏好
- **Skill 版本与评测发布**：自定义技能保留历史并支持回滚；项目技能可创建独立候选，通过 Web 固定任务的真实模型 A/B 和独立检查后，由用户确认发布。详见 [Skill 演进说明](docs/skill-evolution.md)。
- **首页 Skill 选择**：通过技能卡片、输入框 Skill 菜单或 `/关键词` 选择本次使用的技能；支持自定义技能、键盘选择和移除，保留已填写的创意。未指定时自动匹配，选定后仅使用该技能，并在任务中保存内容快照。
- **本地知识库**：Markdown 阅读与导出、文档模板、项目/标签筛选、草稿/发布/归档、历史版本恢复与任务检索预览；任务保存所引用内容的版本快照
- **个人知识来源**：支持 GitHub、稀土掘金文章/作者、AtomGit、飞书指定文档与本地 Markdown/TXT 文件夹；手动或定时增量同步、相同正文去重、主题目录、文档关联和引用检查，保留出处与版本；采集与任务使用独立控制。详见 [个人知识来源](docs/knowledge-sources.md)。
- **开源架构**：FastAPI + React 19 + Tauri 2，纯文本工程文件，方便 Agent 读写

## 环境准备

### 必需
- **Python 3.11+**（已测试 3.12.8）
- **Node.js 24+**（已测试 24.14）
- **LLM API**：需要支持工具调用的大模型（Qwen、DeepSeek、GLM、Kimi、Doubao 或兼容 OpenAI 的端点）

### 可选引擎
- **Godot 4.x**：首选引擎，headless 模式完整支持（[下载](https://godotengine.org/download/archive/)）
- **Blender 4.2+**：参数化 3D 建模、动画合并与精灵图渲染（[下载](https://www.blender.org/download/)）
- **Cocos Creator 4.x**：需本机安装编辑器
- **Unity 2022.3+**：批处理模式编译
- **Unreal Engine 5.x**：C++ 工程构建

## 快速开始

### 1. 安装依赖

```bash
# 后端
cd core
pip install -r requirements.txt

# 前端
cd ../web
npm install

# 桌面壳（可选，桌面应用开发与打包时需要）
cd ../desktop
npm install
```

> **注意**：桌面壳基于 Tauri 2，需要 [Rust 工具链](https://rustup.rs/)（stable）。界面使用系统自带的 WebView2（Windows 11 已内置，Windows 10 由安装包自动安装）。国内拉取 crates 较慢时，可在 `~/.cargo/config.toml` 配置 [rsproxy](https://rsproxy.cn/) 镜像。

### 2. 配置 LLM

启动后在「设置 → 大语言模型」填写服务地址、API Key 和模型名称，测试连接后保存。配置默认保存在项目的 `storage/settings.json`，也可用 `RUOJING_HOME` 指定存储目录。手动配置示例：

```json
{
  "llm": {
    "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
    "api_key": "sk-your-key",
    "model": "qwen-max"
  }
}
```

支持的端点：
- **通义千问**：`https://dashscope.aliyuncs.com/compatible-mode/v1` + `qwen-max` / `qwen-plus`
- **DeepSeek**：`https://api.deepseek.com` + `deepseek-chat`
- **智谱 GLM**：`https://open.bigmodel.cn/api/paas/v4` + `glm-4-plus` / `glm-4-flash`
- **Kimi**：`https://api.moonshot.cn/v1` + `moonshot-v1-128k`
- **豆包**：`https://ark.cn-beijing.volces.com/api/v3` + endpoint ID
- **本地模型（vLLM/Ollama）**：`http://localhost:8000/v1` + 模型名

### 3. 运行开发环境

**方式 A：分别启动前后端**

```bash
# 终端 1：启动后端（http://127.0.0.1:8765）
cd core
python -m uvicorn ruojing.app:app --host 127.0.0.1 --port 8765 --reload --reload-dir ruojing

# 终端 2：启动前端（http://localhost:5173）
cd web
npm run dev
```

浏览器首次打开时，在「连接若境」页面输入后端终端显示的本次配对码。配对成功后可刷新继续使用；后端重启后需重新配对。桌面版自动连接。自定义开发端口和脚本调用的鉴权方式见 [本机创作安全边界](docs/creator-security.md)。

浏览器打开 http://localhost:5173 。开发时使用前端地址；后端的 `http://127.0.0.1:8765/` 仅在已有 `web/dist` 构建时提供界面。

`--reload-dir ruojing` 将自动重启的监听范围限制为后端源码，避免测试临时目录中的 Python 文件触发重启。每次后端重启都会更换配对码，请使用终端中最新的一枚。

**方式 B：桌面应用**

```bash
cd desktop
npm run dev    # 自动启动后端（8765）并打开窗口，界面连接 Vite（需先在 web/ 运行 npm run dev）
npm start      # 同上，但界面使用已构建的 web/dist
```

> 如果你已经在终端 1 中启动了后端，设置 `RUOJING_CORE_URL=http://127.0.0.1:8765` 让桌面壳直接连接它。core 日志写在 `%APPDATA%\若境\logs\core.log`。

## 使用示例

左侧「创作」是首页，用于描述新创意；「项目」集中查看、搜索和继续已有项目，也可新建空项目。项目详情顶部的「我的项目」返回列表。应用会记住当前主菜单和项目标签页，回到创作页后刷新会留在首页。

### 1. 创建项目
- 点击「新建项目」
- 选择引擎（推荐 Godot 或 Web）和维度（2D / 3D）
- 输入项目名称和描述

新建项目可保留默认保存位置，也可指定父文件夹，若境会在其中新建以项目命名的子文件夹，同名文件夹不会覆盖。「设置 → 创作偏好 → 默认项目目录」同时用于首页直接创作；留空继续使用应用管理的位置。桌面版提供系统文件夹选择框，浏览器版可填写后端所在电脑的绝对路径。

「我的项目 → 打开已有项目」可接入现有游戏工程，选择实际工程根目录并核对引擎；打开和开始任务时不会向已有工程写入模板。项目顶部显示实际源码位置，桌面版可打开文件夹，浏览器版可复制路径。自选位置的项目从列表移除后保留源码，运行记录、历史和未导入工程的资产会删除。目录、备份与恢复的详细约定见 [项目保存位置](docs/project-locations.md)。

网页游戏可以在首页输入框底部工具栏、新建项目和继续制作时，下拉选择制作质量，默认 **高质量**。高档侧重玩法、统一视觉和操作反馈，专家团在最终 QA 前增加独立体验打磨；中档制作完整体验；低档精简内容和特效以验证核心玩法，仍要求开始、游玩、结算和重开完整。高档通常需要更多时间与模型用量。

「设置 → 通用」可调整默认网页游戏制作质量。每次任务保存独立的质量与预算快照，后续切换不修改历史任务。高档沿用 Agent 设置的步数与修复上限；中档每任务最多 20 步、1 轮修复；低档最多 12 步、1 轮修复，均不超过用户配置的上限。单专家模式使用质量要求，但不额外创建专家团打磨任务。

「制作流程」中的 **快速直出** 适用于 Web，由网页工程师直接设计、实现和自测，再执行体验检查与最终 QA；不能与指定单专家或自定义专家团同时使用。详见 [快速直出](docs/direct-web-workflow.md)。

「制作方式」独立决定使用哪些技术：**自动选择技术** 按需求与已配置能力选择；**HTML 程序化** 仅用于 Web，以 HTML/CSS/JavaScript 和 Three.js 构建内容；**Blender 建模** 要求建模专家实际制作并导出模型后接入工程。后续修复沿用该选择，缺少必需能力时会明确提示。

### 2. 专家团队模式
在「专家团」标签页：
- 输入需求，例如："做一个躲避方块的 2D 小游戏，玩家用方向键控制角色躲避从上方掉落的方块"
- 点击「开始制作」
- 制作人会规划任务图，专家们并发工作
- 实时查看任务进度、专家对话和资产生成

Web 专家团自动包含「游戏体验官」，已有自定义 Web 团队在新运行的快照中补齐。制作和打磨后，体验官使用真实键盘、鼠标与触屏操作，分别检查开始、控制、目标进展、结算与重开；工程师按只读观测规范提供真实状态。展开体验任务可查看问题、截图、完整操作记录、主观建议和未验证内容。严重问题修复后重新试玩，最后由 QA 做工程验收。

「音效师」适用于所有引擎，可单独调用，也可加入自定义专家团。新建团队默认选中音效师，三套内置团队模板均包含该角色；已有自定义团队可在编辑中添加。制作人按需求安排音效任务，音效师交付独立音频模块与 `AUDIO.md`，工程师接入玩法事件、音量和静音控制。Web 优先使用本地 WebAudio 合成，无需额外音频服务；听感与混音仍需实际试听确认。

「动作设计师」与「特效工程师」同样适用于所有引擎，可在专家广场查看，并通过内置模板「动作打击工坊」或自定义专家团加入。动作设计师交付手感参数、输入容错、动作帧数据与动画状态机（`MOTION.md`，Web 为 `src/motion.js`）；特效工程师交付粒子、闪白、拖尾、震屏等特效模块（`VFX.md`，Web 为 `src/vfx.js`）。两者都由工程师接入玩法事件；手感与观感无法由工具证明，保留为人工确认项。

界面与交互不设单独专家：策划在 GDD 中写「界面与交互规格」（安全区、触控热区尺寸、首屏引导、文字对比度、暂停与结算按钮），工程师按规格实现，体验官对照规格检查。界面问题按归属派发：规格缺失或不合理交给策划，实现不符合规格交给工程师，UI 素材问题交给原画师；同一轮修复中工程师任务排在策划修订之后，只有规格问题时也会自动安排工程师落实。负责人不在自定义团队中时改派给对应引擎工程师。

实际试玩需要已安装的 Edge/Chrome/Chromium，可在「设置 → 引擎」配置浏览器路径；截图评审使用「设置 → 大语言模型」的视觉模型，须支持图像输入且可由同一服务地址调用，相关 Token 计入运行用量。单次试玩最多 40 步、60 秒操作时间，每个任务最多 12 次；每次从空存储开始。当前覆盖 Web 基础玩法与视觉，不替代真人对长期趣味性、音频和操作手感的评价。详情见 [游戏体验官](docs/playtester.md)。

**视觉对照**：在任务详情或历史报告中查看参考图、当前截图和上一轮同场景画面，可同步缩放、叠加或定位问题区域。运行进行中，可对问题选择「接受差异并反馈」或「要求修改」并填写理由；反馈会交给制作人安排和复验，不会直接把失败报告改成通过。像素变化图只用于同条件受控场景，不能单独证明画面质量提高。详见 [视觉对照与验收](docs/visual-review.md)。

**先确认计划**：首页和专家团页的输入框旁有「先确认计划」开关（默认开启，按浏览器记住）。开启后，制作人拟好任务图和验收清单会先暂停。如果存在影响方案的关键取舍，制作人会提出最多 3 个选择题，推荐项已预选。你可以直接「批准并开始制作」；也可以改选其他选项或写修改意见，制作人会按意见重新规划，最多修改 3 次。确认前不会开始制作，可以随时取消。核心服务重启后，等待确认的计划会保留，不会重新规划。

**阶段确认与预算**：画布卡片可设置「专家开始前需要我确认」「产出后由我确认，再继续下游」和「本阶段 Token 上限」。运行详情会显示待确认调用与「审批与权限记录」；额度不足时暂停并保留成果，需要显式提高对应上限后继续。费用按用户填写的模型单价估算，不是硬性支出上限。详见 [阶段权限与预算](docs/permissions.md) 和 [模型用量与费用](docs/runtime-hardening.md)。

### 3. 专家模式
快速调用单个专家：
- **3D 建模师**："做一个宝箱模型"（参数化建模，输出 glb）
- **2D 美术师**："画一个像素风格的主角精灵图"
- **程序员**："给角色添加二段跳"

### 4. 试玩游戏
在「试玩」标签页加载游戏，或在新窗口打开。游戏使用独立只读来源与 sandbox，模块加载和本地存储可用；嵌入试玩的运行日志通过受限消息桥回传，游戏不能直接访问创作 API。此预览面向本机使用，外部资源需本地化。

试玩时出现的运行错误会在画面上方汇总：相同位置的同一错误合并计数，可展开查看文件和行号。点击「让专家修复」会切到专家团页并填好修复请求，列出错误与位置，要求修复后复查。运行进行中时填入「补充本次要求」，否则作为新任务，确认后再发送。请求中只包含工程内的相对路径，不含预览访问凭据。浏览器验收夹具：`python -B core/scripts/serve_plan_review_acceptance.py --output <新目录>`。

固定的新建、追加功能和修复任务可通过命令行重复评测，记录独立桌面/手机验收、退化、耗时、模型用量和估算费用。运行方法与隔离边界见 [Web 真实任务基准](docs/web-benchmark.md)。

### 工程编辑与交付

- 在任务详情的「文件变更」中查看本任务记录的文件与行级差异；这是审阅记录，外部引擎、Blender 或 MCP 直接写盘的变化不在完整捕获范围内。
- 在「本次需求」卡片点击「运行回放」，按时间线查看任务、工具事件与 Token 预算；也可导入单次运行的 `.jsonl` / `.ndjson` 日志。播放器只读，本地导入不会上传，详见 [运行回放](docs/run-replay.md)。
- 项目详情顶部可「编辑资料」修改名称和描述；「下载工程」打包 `game/` 中的源码与已导入资源，保留原目录结构，排除引擎缓存、依赖目录、构建输出与链接。制作进行中请先等待完成或取消任务再下载。此功能不包含运行记录、设置或未导入工程的资产，不能替代完整数据备份。
- 在「工程」页选择文本文件即可编辑，点击「保存」或按 `Ctrl / ⌘ + S`。切换文件、标签页或项目时，在当前浏览器标签页保留草稿。关闭标签页可能丢失草稿，请及时保存或下载草稿。
- 若专家或其他窗口在此期间修改文件，保存会提示版本冲突并保留输入。可先「下载草稿」，再「重新加载」最新版本并合并。超过 200000 字的文件仅显示只读节选，非 UTF-8 文本和二进制文件需下载后使用本地软件编辑。
- 校验、运行或导出后可从结果中「下载产物」。目录会打包 ZIP，Godot 等引擎的 Web HTML 产物会连同同目录的脚本、WASM 和资源一起下载。
- 服务意外退出后，新格式运行从持久检查点自动续跑，保留已有任务、压缩摘要和工具结果。存在未确认写入时显示「待恢复」，在制作记录中核对后选择是否重试；用户取消的运行不自动恢复。旧格式没有检查点，仍标为「未完成」并保留产出。运行详情保存最近 500 条非流式增量动态，工具执行与检查点另存完整会话日志。详见 [恢复机制](docs/expert-runtime.md#会话持久化与重启恢复) 和 [真实模型验收](docs/evidence/agent-recovery-validation.md)。

### 5. 管理 Skill、记忆与知识

- 在「设置 → Skill 技能」启停内置技能，复制现有技能，或从玩法策划、美术规范、交付验收模板开始。支持导入 `.md` / `.txt`，导出时保留角色、引擎范围和启用状态；可按角色、引擎与状态筛选。保存与启停立即生效于新任务。
- 自定义 Skill 可在「历史与回滚」查看并恢复旧方法，恢复会新增版本。在项目工作空间中，可「创建改进候选」，通过「候选技能与发布」执行真实模型 A/B，再人工确认发布。评测会使用已配置的模型和本机 Chromium，产生模型用量；目前仅覆盖 Web 固定任务，不会自动激活候选。详见 [Skill 演进说明](docs/skill-evolution.md)。
- 在「设置 → 长期记忆」从偏好模板起步，或导入 JSON/TXT（每行一条）。导入自动去重，最多 50 条，每条 500 字；支持搜索、暂停与导出。添加或完成编辑后，点击「保存设置」生效。
- 在「设置 → 知识库」新建或导入 Markdown/TXT，填写来源后发布。支持阅读预览、按项目/标签筛选、导出、最近 20 次修订与恢复旧版；恢复会创建新版本。草稿与归档内容不用于新任务。
- 「设置 → 知识库 → 资料来源」添加 GitHub/AtomGit 仓库、掘金公开文章或作者主页、飞书 docx/wiki 文档、本地文件夹。支持立即同步、15 分钟至 7 天的定时同步和停止本轮采集。仓库可限定分支与子目录；默认导入为草稿，保留增量版本。手工编辑冲突与源文件删除明确提示；远端失败不误删已有知识。AtomGit 需只读令牌，飞书需应用凭据或有效访问令牌及文档授权；作者页只更新配置数量内的最近文章。
- 来源的「用于新任务」决定该来源能否被引用；首页和项目任务输入区的「+ → 使用知识库」决定本次任务是否使用知识。两者都不影响继续同步和浏览；Skill 与项目记忆单独控制。
- 「检索预览」根据需求与项目展示当前会参考的 Skill、记忆和知识，不启动任务或调用模型。本项目规范在 6000 字预算内直接提供，其余相关知识最多列出 20 条目录摘要；更多适用知识保存为扩展版本索引，专家可用 `search_knowledge` 搜索、`read_knowledge` 按需读取，每次最多 6000 字、每个专家会话合计最多 24000 字。无需额外向量服务；项目历史记忆独立按来源检索与限额注入。
- 「设置 → 备份与迁移」可导出当前表单与记忆（不含 API Key）。导入时先勾选分类再应用到表单，保存后生效；选中记忆会替换整个列表。若导入改变服务地址，会清空该服务的旧密钥。各设置分类支持恢复本页默认值，再保存生效。
- 任务详情的「本次参考」可查看 Skill、记忆、知识与版本。启动时保存快照，之后修改或删除内容不会改写历史任务。参考内容不能覆盖当次需求或扩大工具权限。

配置保存在 `storage/settings.json`，自定义 Skill、知识和资料来源保存在 `storage/library.json`，任务快照随项目运行记录保存。扩展知识索引的固定版本正文保存在 `storage/knowledge_versions/`，备份和迁移时需一起保留。模型连接测试会向当前表单中的服务发送一条简短请求；其他设置保存不调用模型。

### 6. 专家广场、技能广场与扩展

- **专家菜单**：专家广场展示内置角色与团队模板；复制模板或创建专家团，配置成员、协作说明、各成员的补充指令和绑定 Skill。制作人、对应引擎工程师和 QA 为必选成员。保存后可从「我的专家团」点击使用，也可在首页和项目的需求输入框中选择；团队须匹配项目引擎。每次任务保存独立团队快照，后续编辑不影响已启动的任务。
- **技能菜单**：技能广场浏览若境内置、游戏开发精选与插件技能，可按来源与分类（通用技术、玩法类型、Godot、Unity、Unreal、网页 three.js、制作流程）筛选；查看指令后可复制定制。「我的 Skill」和「创建 Skill」复用现有编辑、导入导出及范围筛选。首页同时提供专家、技能和扩展的快捷入口。
- **Agentic Hub 技能包导出**：自定义 Skill 编辑器可导出与 openJiuwen skillhub 兼容的普通 Skill ZIP，填写发布标识、作者和版本后下载，供对外发布使用。仅打包当前指令，不自动上传；所需工具、附加文件和内容许可由作者补齐。接入范围与三个仓库的评估见 [openJiuwen 组件接入](docs/openjiuwen-integration.md)。
- **游戏开发精选**：内置 [awesome-gamedev-agent-skills](https://github.com/gamedev-skills/awesome-gamedev-agent-skills)（Apache-2.0）中的 52 个技能，配有中文名称与简介，并按若境的专家和引擎设定适用范围。正文保留英文原文，加载时附加若境使用约定：引擎规范优先，不运行命令行，相关技能与资料通过 `use_skill` 读取。与若境引擎规范冲突的技能不收录，例如 Unreal 蓝图/Niagara、Unity Input System、Phaser/PixiJS、Godot C#、itch/Steam 上传以及若境不支持的引擎；清单与原因见 `core/ruojing/skillpacks/awesome_gamedev/pack.json`。精选技能默认不启用，可在广场中单个或按当前筛选整组启用，启用后固定按需加载。更新上游时运行 `python scripts/import_skillpack.py <上游仓库目录>`。
- **扩展 → 插件**：支持若境 JSON 技能包，下载示例后填写 `name`、`description`、`version` 和 `skills` 列表再导入。安装前可预览；支持启停与卸载。插件技能加入技能广场，复制出的自定义 Skill 独立保留。当前插件格式用于打包技能，不执行任意插件代码。
- **扩展 → MCP 服务**：支持 Streamable HTTP 地址和 stdio 可执行程序；可配置参数、环境变量、鉴权请求头及允许使用的专家。保存不会连接；「测试连接」执行 MCP 初始化与工具发现，stdio 测试会启动填写的程序。启用后专家获得 `mcp_list_tools` / `mcp_call_tool`，每次调用重新校验服务启用状态和专家范围。HTTP 不跟随重定向，单次连接/调用超时 60 秒；不支持旧式 HTTP+SSE 端点。stdio 使用可执行程序（如 `node.exe` / `python.exe`）与逐行参数，不解析 shell 命令。

专家团、插件与 MCP 配置一并保存在 `storage/library.json`，已有文件会自动补充新分类。MCP 请求头和环境变量在接口中以 `***` 显示，实际值保存在本机；变更连接目标时需要重新填写。广场目前提供内置内容和本机安装内容，尚未接入在线发布与分享服务。

### 7. 存储管理

「存储」展示数据目录所在磁盘的总容量、可用空间，以及若境数据的实际文件大小；可查看项目、生成资源、应用缓存、其他数据的分类占用和各项目明细。若境占用不等同于整块磁盘已用空间，链接与不可访问的内容会跳过并提示。

「清理缓存」只删除 `storage/cache`（自定义 `RUOJING_HOME` 时为该目录下的 `cache`）中的普通文件，保留项目、资源、运行记录、设置和引擎缓存；无缓存时按钮禁用，制作任务进行中后端会拒绝清理。

### 8. 示例游戏与本机社区

- **示例游戏**：首页「示例游戏」提供流星闪避、霓虹打砖块、萌宠记忆翻牌三个完整的 HTML5 游戏。点击「试玩并改造」会复制为新项目并打开试玩页，同时生成 `trial/` 试玩版、预填商品配置并保存一个初始版本，可以直接导出 Vibe Pay 商店，也可以让专家团在此基础上修改。示例源码在 `core/ruojing/examples/`，每个游戏都提供只读观测接口 `window.__ruojingInspect`，用于体验官试玩。浏览器验收：`node core/scripts/verify_examples.mjs <Edge/Chrome 路径>`。
- **社区（本机）**：将做好的项目发布为作品，可按标签筛选、点赞、评论和撤下；同一项目再次发布时更新原作品。作品卡片实时显示试玩与商店状态（定价、是否可导出），详情页可直接试玩、跳转商业化设置或导出商店包。数据保存在 `storage/community.json`，只存在于本机，尚未接入在线发布与分享服务。

## Vibe Pay：让生成的游戏支持付费解锁

在 Web 项目的 **商业化** 页填写商品名称、价格、介绍与售后联系方式，点击 **保存并导出商店**。ZIP 包含游戏快照、玩家商店、独立支付服务和部署说明，不依赖若境创作后台。每位创作者独立部署并使用自己的支付宝应用收款。

- **无需凭证体验**：按包内 README 启动 `demo` 模式，验证下单→保存恢复码→模拟付款→游玩→跨浏览器恢复。演示明确标记不扣费，不调用支付宝。
- **真实收款**：使用 Vibe Pay 基础网页收款 `alipay.trade.page.pay`，需要开通网页支付、配置 HTTPS 域名及服务端凭证，并完成沙箱和正式小额联调。目前代码与本地测试已完成，未使用真实商户凭证验证交易。
- **权限交付**：服务端验证支付宝 RSA2 签名、应用、收款人、订单和金额；回跳页面不视为支付成功。完整游戏资源仅在付费会话下返回，全额退款或订单关闭撤销权益。
- **试玩**：可选 `game/trial/index.html` 与独立试玩资源。完整游戏根目录为 `game/index.html`，资源使用相对路径。当前商店导出支持 HTML5 / Web 项目。
- **部署边界**：只公开独立商店服务；若境创作后台含工程编辑及模型配置，不用于玩家公网访问。商店持久化数据库保留在服务器，更新游戏时保留数据库和商品 ID。

详细步骤与限制见 [独立商店部署说明](core/ruojing/payments/DEPLOY.md)。参考 [Vibe Pay 官方产品](https://aipay.alipay.com/products/vibe-pay) 与 [支付宝黑客松活动](https://aipay.alipay.com/community/events/payathon-2026)。

## 项目结构

```
若境/
├── CHANGELOG.md            # 按开发快照整理的更新记录
├── CONTRIBUTING.md         # 开发、验证与提交规范
├── docs/                   # 功能说明、API 与验证记录
├── integrations/            # 随项目分发的外部集成
│   └── dsh-blender-plugin/  # Blender GUI 实时通道（runtime + addon）
├── core/                   # Python 后端
│   ├── ruojing/
│   │   ├── roles/          # 专家角色定义
│   │   │   ├── producer.md
│   │   │   ├── designer.md
│   │   │   ├── artist.md
│   │   │   ├── modeler.md
│   │   │   ├── *_engineer.md
│   │   │   └── qa.md
│   │   ├── tools/          # 专家工具
│   │   │   ├── builtin.py  # 内置工具
│   │   │   └── playtest.py
│   │   ├── acceptance.py    # 任务验收契约
│   │   ├── visual.py        # 视觉问题、证据与复验
│   │   ├── visual_context.py # 专家看图上下文
│   │   ├── visual_diff.py   # 同条件截图像素变化
│   │   ├── skilldev.py      # Skill 候选评测与发布
│   │   ├── skillhub.py      # Agentic Hub 技能包导出
│   │   ├── history.py       # 工程版本历史
│   │   ├── playtesting.py  # 体验官执行
│   │   ├── preview.py       # 独立游戏预览服务
│   │   ├── security.py      # 配对、票据与来源边界
│   │   ├── payments/        # Vibe Pay 独立商店
│   │   ├── app.py          # FastAPI 应用
│   │   ├── llm.py          # LLM 客户端
│   │   ├── events.py       # 事件总线
│   │   ├── storage.py      # 项目存储
│   │   ├── services.py     # 全局服务
│   │   ├── runtime/        # Agent 运行时
│   │   │   ├── agent.py    # 采样循环
│   │   │   ├── team.py     # 专家团队编排
│   │   │   ├── tools.py    # 工具系统
│   │   │   ├── budget.py   # 运行与阶段 Token 预算
│   │   │   ├── permissions.py # 工具权限与审计
│   │   │   ├── task_approval.py # 阶段与产出确认
│   │   │   ├── roles.py    # 角色管理
│   │   │   └── scheduler.py # 任务调度器
│   │   ├── engines/        # 引擎适配器
│   │   │   ├── godot.py
│   │   │   ├── web.py
│   │   │   └── guides/     # 工程规范文档
│   │   ├── modeling/       # 参数化建模
│   │   │   ├── spec.py
│   │   │   ├── blender_worker.py
│   │   │   └── blender.py
│   │   └── providers/      # 生成式后端
│   │       ├── image/
│   │       └── model3d/
│   └── tests/             # 后端测试与协议快照
├── web/                    # React 前端
│   ├── src/
│   │   ├── api.ts
│   │   ├── events.ts
│   │   ├── feed.ts
│   │   └── components/
│   └── dist/               # 构建产物（后端会伺服这个目录）
└── desktop/                # Tauri 2 桌面壳
    ├── src-tauri/          # Rust：启动 core、窗口、桌面命令、NSIS 配置
    ├── splash/             # 启动画面
    └── scripts/            # 内置 Python、暂存 core、冒烟检查
```

## 测试

```bash
cd core
python -m pytest          # 运行全部测试
python -m pytest -k team  # 只测试团队编排
python -m pytest -v       # 详细输出
```

```bash
cd web
npm test                 # 前端单元与回归测试（Node.js 24+）
npm run test:settings     # 设置备份、密钥隔离与导入校验（Node.js 24+）
npm run build             # TypeScript 检查与生产构建
```

仓库提供 [离线回归 CI 配置](.github/workflows/offline-regression.yml)，覆盖 Windows/Linux 后端定向回归及前端测试、构建。模型相关离线用例使用受控响应；通过这些测试不代表真实生成质量、付费交易或所有 Blender/GPU 组合已验证。提交前按改动范围选择检查，要求见 [贡献与提交规范](CONTRIBUTING.md)。

## 打包桌面应用

```bash
cd desktop
npm run dist      # 准备内置 Python → 构建前端 → 暂存并预编译 core → tauri build（NSIS）→ 冒烟检查
npm test          # 桌面壳来源策略、后端识别与端口占用保护测试（cargo test）
# stage:core 后可单独运行真实后端进程测试（不需要 Blender GUI）：
cargo test --manifest-path src-tauri/Cargo.toml bundled_blender_lifecycle -- --ignored
```

安装包自带 Python 与 Node.js 运行时，**用户电脑无需另装 Python 或 Node.js**：

- `npm run prepare:python` 下载官方 Windows embeddable Python 3.12.8（SHA-256 锁定在 `scripts/prepare-python.mjs`），按 `python-constraints.txt` 锁定的版本安装 `core/requirements.txt` 的依赖，产物在 `desktop/python-runtime/`（约 58 MB），打包为安装目录下的 `python/`。构建机需要任意带 pip 的 Python，或用 `RUOJING_BUILD_PYTHON` 指定。升级依赖时运行 `node scripts/prepare-python.mjs --lock`，重新生成锁定文件。
- `npm run stage:core` 把 core 白名单、`integrations/dsh-blender-plugin` 和 Node.js 运行时复制到 `desktop/.stage/`，避免把测试临时目录、浏览器验收配置等开发数据打进安装包；并用内置 Python 预编译字节码，加快首次启动。桌面应用会自动启动 Blender 实时后端；在「扩展 → 插件」点击「启动并连接 Blender」即可自动打开 GUI、加载 addon 并 Connect，启用通道后 AI 建模师也能自动启动。关闭若境会保留 Blender 窗口。开发环境或排查问题时仍可在插件目录手动运行 `node start-server.mjs`。
- Node.js 完整许可证优先从构建所用的 Node 分发目录读取；未随附时从官方源码的对应版本下载，并按版本缓存到 `desktop/.cache/`。离线构建请使用自带 `LICENSE` 的 Node 分发包运行暂存脚本。
- 打包完成后，`scripts/check-core.mjs --packaged` 会用安装包里的 Python 实际启动 core，检查健康接口、前端页面、鉴权与示例接口。也可以单独运行 `npm run check:core` 检查开发目录。
- 桌面端按以下顺序选择 Python：环境变量 `RUOJING_PYTHON` → 内置运行时 → 系统 Python。开发时运行一次 `npm run prepare:python`，`npm run dev` 也会使用内置运行时。

生成的安装包在 `desktop/src-tauri/target/release/bundle/nsis/`（`若境_<版本>_x64-setup.exe`；内置 Node.js 后体积以实际构建为准，界面使用系统 WebView2，缺失时安装程序会自动静默安装）。首次打包时，tauri 会从 GitHub 下载 NSIS 工具（带哈希校验），国内网络可为该命令设置 `HTTPS_PROXY`。数据目录为 `%APPDATA%\若境`；从旧版 Electron 安装包升级时，会自动卸载旧程序并保留数据。

## 许可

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
- Blender：参数化建模后端
- 通义万相、Tripo、Meshy：生成式资产后端
- [awesome-gamedev-agent-skills](https://github.com/gamedev-skills/awesome-gamedev-agent-skills)：技能广场中的游戏开发精选技能
- 若灵 RuoLing（若境的妹妹产品）：参数化建模契约与 Blender Worker
- [dsh-blender-plugin](https://github.com/sixtysevenlf/dsh-blender-plugin)（BSD-3-Clause，addon 衍生部分保留 MIT 声明）：`integrations/dsh-blender-plugin/` 内置的 Blender GUI 实时通道后端与 addon（见 [dsh-blender-setup.md](docs/dsh-blender-setup.md)）
- Codex、DeepSeek Harness、jiuwenswarm：专家运行时的工具并发、文件修改匹配与代码搜索、上下文压缩、重试、重复调用提醒、思考内容回传、缓存命中统计与完成条件设计（只参考设计，见 [expert-runtime.md](docs/expert-runtime.md)）
- opencode：编辑工具按行对齐保留行尾（移植，MIT，见 NOTICE）；显式提示词缓存断点策略（只参考设计，未复制代码）
- PilotDeck：工作空间、白盒记忆与常驻任务的产品设计（只参考 README，见 [workspace-runtime.md](docs/workspace-runtime.md)）
- Dify：规则画布的右键菜单、对齐分布、吸附辅助线、一键整理、连线插入与小地图等编辑交互（只参考设计，未复制代码，见 [api.md](docs/api.md)「规则画布」）
