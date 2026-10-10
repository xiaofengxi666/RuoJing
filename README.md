# 若境 (RuoJing)

游戏开发 Agent 客户端 —— AI 驱动的游戏制作专家团队。

## 特性

- **专家团队协作**：制作人规划、策划写 GDD、美术/建模师制作资产、程序员实现游戏、QA 测试验收，多任务并发执行
- **交付可靠性**：区分完成/未完成/失败，强制最终 QA 与实际检查记录，文件版本冲突保护；详见 [专家团执行与验收](docs/expert-runtime.md)
- **多引擎支持**：Godot 4、HTML5 网页小游戏、Cocos Creator、Unity、Unreal Engine 5
- **参数化建模**：Blender headless 模式，从 ModelSpec 代数构建 3D 模型并导出 glb
- **生成式资产**：图生图（通义万相、OpenAI DALL-E、ComfyUI）、生成式 3D（Tripo、Meshy、Hunyuan3D-2）
- **事件驱动**：WebSocket 实时推送任务进度和专家对话
- **设置中心**：配置总览、分类搜索、创作默认参数、浅色/深色主题、模型连接测试、生成服务、引擎路径、Agent 并发配置，以及无 API Key 的设置备份与迁移
- **Skill 与长期记忆**：6 个内置游戏制作技能、可复制定制的制作模板、Markdown 导入/导出、角色与引擎筛选，以及支持 JSON/TXT 导入和去重的长期偏好
- **首页 Skill 选择**：通过技能卡片、输入框 Skill 菜单或 `/关键词` 选择本次使用的技能；支持自定义技能、键盘选择和移除，保留已填写的创意。未指定时自动匹配，选定后仅使用该技能，并在任务中保存内容快照。
- **本地知识库**：Markdown 阅读与导出、文档模板、项目/标签筛选、草稿/发布/归档、历史版本恢复与任务检索预览；任务保存所引用内容的版本快照
- **开源架构**：FastAPI + React 19 + Electron，纯文本工程文件，方便 Agent 读写

## 环境准备

### 必需
- **Python 3.12+**（已测试 3.12.8）
- **Node.js 24+**（已测试 24.14）
- **LLM API**：需要支持工具调用的大模型（Qwen、DeepSeek、GLM、Kimi、Doubao 或兼容 OpenAI 的端点）

### 可选引擎
- **Godot 4.x**：首选引擎，headless 模式完整支持（[下载](https://godotengine.org/download/archive/)）
- **Blender 5.x**：参数化 3D 建模（[下载](https://www.blender.org/download/)）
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

# Electron（可选，仅打包桌面应用时需要）
cd ../desktop
npm install
```

> **注意**：Electron 44 首次运行时会下载二进制文件。国内镜像加速：
> ```bash
> export ELECTRON_MIRROR=https://npmmirror.com/mirrors/electron/
> node node_modules/electron/install.js
> ```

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
python -m uvicorn ruojing.app:app --port 8765 --reload

# 终端 2：启动前端（http://localhost:5173）
cd web
npm run dev
```

浏览器打开 http://localhost:5173

**方式 B：Electron 桌面应用**

```bash
cd desktop
npm run dev  # 自动启动后端并打开窗口
```

> 如果你已经在终端 1 中启动了后端，设置 `RUOJING_CORE_URL=http://127.0.0.1:8765` 让 Electron 直接连接它。

## 使用示例

左侧「创作」是首页，用于描述新创意；「项目」集中查看、搜索和继续已有项目，也可新建空项目。项目详情顶部的「我的项目」返回列表。应用会记住当前主菜单和项目标签页，回到创作页后刷新会留在首页。

### 1. 创建项目
- 点击「新建项目」
- 选择引擎（推荐 Godot 或 Web）和维度（2D / 3D）
- 输入项目名称和描述

### 2. 专家团队模式
在「专家团」标签页：
- 输入需求，例如："做一个躲避方块的 2D 小游戏，玩家用方向键控制角色躲避从上方掉落的方块"
- 点击「开始制作」
- 制作人会规划任务图，专家们并发工作
- 实时查看任务进度、专家对话和资产生成

### 3. 专家模式
快速调用单个专家：
- **3D 建模师**："做一个宝箱模型"（参数化建模，输出 glb）
- **2D 美术师**："画一个像素风格的主角精灵图"
- **程序员**："给角色添加二段跳"

### 4. 试玩游戏
在「试玩」标签页点击运行按钮，游戏会在 iframe 中加载。运行时错误会自动回传到后端的 console 缓存。

### 5. 管理 Skill、记忆与知识

- 在「设置 → Skill 技能」启停内置技能，复制现有技能，或从玩法策划、美术规范、交付验收模板开始。支持导入 `.md` / `.txt`，导出时保留角色、引擎范围和启用状态；可按角色、引擎与状态筛选。保存与启停立即生效于新任务。
- 在「设置 → 长期记忆」从偏好模板起步，或导入 JSON/TXT（每行一条）。导入自动去重，最多 50 条，每条 500 字；支持搜索、暂停与导出。添加或完成编辑后，点击「保存设置」生效。
- 在「设置 → 知识库」新建或导入 Markdown/TXT，填写来源后发布。支持阅读预览、按项目/标签筛选、导出、最近 20 次修订与恢复旧版；恢复会创建新版本。草稿与归档内容不用于新任务。
- 「检索预览」根据需求与项目展示当前会参考的 Skill、记忆和知识，不启动任务或调用模型。知识通过本地关键词检索相关全局文档，并包含当前项目的已发布规范；最多收录 6 条，每条前 6000 字。无需额外向量服务，长文档建议按主题拆分。
- 「设置 → 备份与迁移」可导出当前表单与记忆（不含 API Key）。导入时先勾选分类再应用到表单，保存后生效；选中记忆会替换整个列表。若导入改变服务地址，会清空该服务的旧密钥。各设置分类支持恢复本页默认值，再保存生效。
- 任务详情的「本次参考」可查看 Skill、记忆、知识与版本。启动时保存快照，之后修改或删除内容不会改写历史任务。参考内容不能覆盖当次需求或扩大工具权限。

配置保存在 `storage/settings.json`，自定义 Skill 和知识保存在 `storage/library.json`，任务快照随项目运行记录保存。模型连接测试会向当前表单中的服务发送一条简短请求；其他设置保存不调用模型。

### 6. 专家广场、技能广场与扩展

- **专家菜单**：专家广场展示内置角色与团队模板；复制模板或创建专家团，配置成员、协作说明、各成员的补充指令和绑定 Skill。制作人、对应引擎工程师和 QA 为必选成员。保存后可从「我的专家团」点击使用，也可在首页和项目的需求输入框中选择；团队须匹配项目引擎。每次任务保存独立团队快照，后续编辑不影响已启动的任务。
- **技能菜单**：技能广场浏览内置精选与插件技能；查看指令后可复制定制。「我的 Skill」和「创建 Skill」复用现有编辑、导入导出及范围筛选。首页同时提供专家、技能和扩展的快捷入口。
- **扩展 → 插件**：支持若境 JSON 技能包，下载示例后填写 `name`、`description`、`version` 和 `skills` 列表再导入。安装前可预览；支持启停与卸载。插件技能加入技能广场，复制出的自定义 Skill 独立保留。当前插件格式用于打包技能，不执行任意插件代码。
- **扩展 → MCP 服务**：支持 Streamable HTTP 地址和 stdio 可执行程序；可配置参数、环境变量、鉴权请求头及允许使用的专家。保存不会连接；「测试连接」执行 MCP 初始化与工具发现，stdio 测试会启动填写的程序。启用后专家获得 `mcp_list_tools` / `mcp_call_tool`，每次调用重新校验服务启用状态和专家范围。HTTP 不跟随重定向，单次连接/调用超时 60 秒；不支持旧式 HTTP+SSE 端点。stdio 使用可执行程序（如 `node.exe` / `python.exe`）与逐行参数，不解析 shell 命令。

专家团、插件与 MCP 配置一并保存在 `storage/library.json`，已有文件会自动补充新分类。MCP 请求头和环境变量在接口中以 `***` 显示，实际值保存在本机；变更连接目标时需要重新填写。广场目前提供内置内容和本机安装内容，尚未接入在线发布与分享服务。

### 7. 存储管理

「存储」展示数据目录所在磁盘的总容量、可用空间，以及若境数据的实际文件大小；可查看项目、生成资源、应用缓存、其他数据的分类占用和各项目明细。若境占用不等同于整块磁盘已用空间，链接与不可访问的内容会跳过并提示。

「清理缓存」只删除 `storage/cache`（自定义 `RUOJING_HOME` 时为该目录下的 `cache`）中的普通文件，保留项目、资源、运行记录、设置和引擎缓存；无缓存时按钮禁用，制作任务进行中后端会拒绝清理。「社区」的在线浏览与发布服务目前尚未接入，页面会明确提示并暂停发布入口。

## 项目结构

```
若境/
├── core/                   # Python 后端
│   ├── ruojing/
│   │   ├── app.py          # FastAPI 应用
│   │   ├── llm.py          # LLM 客户端
│   │   ├── events.py       # 事件总线
│   │   ├── storage.py      # 项目存储
│   │   ├── services.py     # 全局服务
│   │   ├── runtime/        # Agent 运行时
│   │   │   ├── agent.py    # 采样循环
│   │   │   ├── team.py     # 专家团队编排
│   │   │   ├── tools.py    # 工具系统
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
│   │   ├── providers/      # 生成式后端
│   │   │   ├── image/
│   │   │   └── model3d/
│   │   └── tools/
│   │       └── builtin.py  # 内置工具
│   ├── roles/              # 专家角色定义
│   │   ├── producer.md
│   │   ├── designer.md
│   │   ├── artist.md
│   │   ├── modeler.md
│   │   ├── *_engineer.md
│   │   └── qa.md
│   └── tests/              # 测试套件
├── web/                    # React 前端
│   ├── src/
│   │   ├── api.ts
│   │   ├── events.ts
│   │   ├── feed.ts
│   │   └── components/
│   └── dist/               # 构建产物（后端会伺服这个目录）
└── desktop/                # Electron 壳
    ├── main.js
    └── preload.js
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
npm run test:settings     # 设置备份、密钥隔离与导入校验（Node.js 24+）
npm run build             # TypeScript 检查与生产构建
```

## 打包桌面应用

```bash
cd desktop
npm run dist  # 构建前端 → 打包 Electron（输出到 desktop/dist/）
```

生成的安装包在 `desktop/dist/`。**注意**：安装后的应用需要系统已安装 Python 3.12+ 和 `uvicorn`、`fastapi` 等依赖，否则启动时会报错。

## 许可

- **若境**：MIT License
- **ModelSpec 与 Blender Worker**：改编自 [若灵](https://github.com/example/ruoling)（Apache-2.0），保留原作者署名
- **Godot 引擎 API 文档**：MIT License（用于 `lookup_api` 工具）

## 致谢

- Anthropic Claude：LLM 驱动的专家团队
- Godot、Cocos、Unity、Unreal：游戏引擎
- Blender：参数化建模后端
- 通义万相、Tripo、Meshy：生成式资产后端
