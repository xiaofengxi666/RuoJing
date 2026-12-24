# 源码开发与桌面打包

[返回项目首页](../README.md) · [贡献与提交规范](../CONTRIBUTING.md)

以下保留完整的源码配置、开发启动、项目结构、测试和打包说明。独立终端与独立代码块均从仓库根目录开始，再按块内的 `cd` 切换目录。

Agent 配置变体、运行快照、离线校验与提示词预算见 [Harness 开发说明](harness.md)。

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
- **微信开发者工具**：CLI 打开、预览编译；运行检查另需登录、服务端口与 `miniprogram-automator@0.13.0`
- **Android 工具链**：JDK 17+、Gradle 9.2.1、SDK API 36；Android Studio 用于打开工程，ADB / 已有 AVD 用于运行。配置见 [本机工具链](local-toolchains.md)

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

浏览器首次打开时，在「连接若境」页面输入后端终端显示的本次配对码。配对成功后可刷新继续使用；后端重启后需重新配对。桌面版自动连接。自定义开发端口和脚本调用的鉴权方式见 [本机创作安全边界](creator-security.md)。

浏览器打开 http://localhost:5173 。开发时使用前端地址；后端的 `http://127.0.0.1:8765/` 仅在已有 `web/dist` 构建时提供界面。

`--reload-dir ruojing` 将自动重启的监听范围限制为后端源码，避免测试临时目录中的 Python 文件触发重启。每次后端重启都会更换配对码，请使用终端中最新的一枚。

**方式 B：桌面应用**

```bash
cd desktop
npm run dev    # 自动启动后端（8765）并打开窗口，界面连接 Vite（需先在 web/ 运行 npm run dev）
npm start      # 同上，但界面使用已构建的 web/dist
```

> 如果你已经在终端 1 中启动了后端，设置 `RUOJING_CORE_URL=http://127.0.0.1:8765` 让桌面壳直接连接它。core 日志写在 `%APPDATA%\若境\logs\core.log`。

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
│   │   │   ├── builtin.py  # 内置工具注册与模型、引擎操作
│   │   │   ├── project_files.py # 工程概览、文件读取和符号导航
│   │   │   ├── file_edits.py # 文件写入、编辑与批量修改
│   │   │   ├── coordination.py # 提交计划和团队笔记
│   │   │   └── playtest.py
│   │   ├── acceptance.py    # 任务验收契约
│   │   ├── visual.py        # 视觉问题、证据与复验
│   │   ├── visual_context.py # 专家看图上下文
│   │   ├── visual_diff.py   # 同条件截图像素变化
│   │   ├── skilldev.py      # Skill 候选评测与发布
│   │   ├── skillhub.py      # Agentic Hub 技能包导出
│   │   ├── history.py       # 工程版本历史
│   │   ├── world/          # 世界状态、证据、预测和源码追溯
│   │   ├── round_outcome.py # 搜索、报告和回放共用的回合判定
│   │   ├── playtesting.py  # 浏览器生命周期与输入执行
│   │   ├── playtest_scenarios.py # 试玩脚本、断言与截图安排
│   │   ├── playtest_probes.py # 页面观测
│   │   ├── playtest_audio.py # 声音复验路线
│   │   ├── canvas_api.py   # 画布接口、保存和工作流编译
│   │   ├── canvas_document.py # 文档结构与节点校验
│   │   ├── canvas_brief.py # 设计文档、节点分组与任务说明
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
│   │   │   ├── team.py     # 运行生命周期与专家团队编排
│   │   │   ├── team_admission.py # 能力校验、附件和启动上下文
│   │   │   ├── team_production.py # 制作策略、试玩与验收项
│   │   │   ├── team_execution.py # 计划执行、候选验证与交接
│   │   │   ├── team_tasks.py # 任务调度、执行与结果记账
│   │   │   ├── team_repairs.py # 中断恢复与限次修复
│   │   │   ├── team_planning.py # 制作计划与审批
│   │   │   ├── team_steering.py # 运行中的补充要求
│   │   │   ├── team_context.py # 工具上下文与会话选项
│   │   │   ├── team_usage.py # 用量记账与预算恢复
│   │   │   ├── team_champions.py # 最佳候选的保存与恢复
│   │   │   ├── team_publication.py # 候选校验、发布与记忆同步
│   │   │   ├── prompts.py  # 系统提示、专家名单与任务说明拼装
│   │   │   ├── plan_tasks.py # 任务记录与自动补齐的打磨/试玩/最终 QA
│   │   │   ├── tools.py    # 工具系统
│   │   │   ├── budget.py   # 运行与阶段 Token 预算
│   │   │   ├── permissions.py # 工具权限与审计
│   │   │   ├── task_approval.py # 阶段与产出确认
│   │   │   ├── roles.py    # 角色管理
│   │   │   └── scheduler.py # 任务调度器
│   │   ├── engines/        # 引擎适配器
│   │   │   ├── godot.py
│   │   │   ├── web.py
│   │   │   ├── toolchain.py # 微信 / Android 共用本机工具链接口
│   │   │   ├── wechat.py
│   │   │   ├── android.py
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
│   │       └── canvas/
│   │           ├── CanvasPage.tsx # 项目选择与文档加载
│   │           ├── CanvasEditor.tsx # 组合编辑器状态、工具和视图
│   │           ├── useCanvasScope.ts / useCanvasViewport.ts # 可见节点与视口几何
│   │           ├── useCanvasHistory.ts / useCanvasCommands.ts # 历史、选择与编辑指令
│   │           ├── useCanvasInput.ts # 指针、键盘和拖拽
│   │           ├── useCanvasAssistant.ts / useCanvasDelivery.ts # 辅助创作与工作流交付
│   │           ├── CanvasChanges.tsx # 变更对照和冲突选择
│   │           ├── useCanvasEdits.ts # 字段修改来源与待同步统计
│   │           ├── useCanvasPanels.ts # 两侧面板布局
│   │           └── useCanvasRunJournal.ts # 执行记录恢复与保存确认
│   └── dist/               # 构建产物（后端会伺服这个目录）
└── desktop/                # Tauri 2 桌面壳
    ├── src-tauri/          # Rust：启动 core、窗口、桌面命令、NSIS 配置
    ├── splash/             # 启动画面
    └── scripts/            # 内置 Python、暂存 core、冒烟检查
```

世界模型的 Python 模块已移到 [ruojing/world](../core/ruojing/world/)。直接引用内部实现的脚本需将 `from ruojing.world_model import world_snapshot` 改为 `from ruojing.world.model import world_snapshot`。其他模块同样把文件名前的 `world_` 改为包路径 `world.`。HTTP 路由和已有项目的存储格式保持不变。

### 迁移仓库外的 Python 脚本

在仓库根目录用 [迁移工具](../core/scripts/migrate_world_imports.py) 指定一个或多个文件。先看差异，备份或提交脚本原件后再写入，最后在原脚本的运行环境里复测。

```powershell
.\.venv\Scripts\python.exe -X utf8 core/scripts/migrate_world_imports.py ..\analysis.py
.\.venv\Scripts\python.exe -X utf8 core/scripts/migrate_world_imports.py --write ..\analysis.py
```

工具只处理已迁移的 15 个模块。支持 `import ruojing.world_rules as rules`、`from ruojing.world_rules import …`、`from ruojing import world_rules` 和形如 `ruojing.world_rules` 的直接属性访问。它保留原来的局部名称、注释、换行和编码。混合导入如 `from ruojing import world_rules, storage` 需先分行。动态导入、字符串配置、包别名（如 `r.world_rules`）和同名局部变量需要人工核对。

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

仓库提供 [离线回归 CI 配置](../.github/workflows/offline-regression.yml)，覆盖 Windows/Linux 后端定向回归及前端测试、构建。模型相关离线用例使用受控响应；通过这些测试不代表真实生成质量、付费交易或所有 Blender/GPU 组合已验证。提交前按改动范围选择检查，要求见 [贡献与提交规范](../CONTRIBUTING.md)。

## 打包桌面应用

当前源码版本为 `0.4.2`，开发分支为 `develop/0.4.2`。升级时同步 `core/pyproject.toml`、`core/ruojing/__init__.py`、`web/package.json`、`desktop/package.json` 及对应 npm 锁文件、`desktop/src-tauri/Cargo.toml` 与 Cargo 锁文件中若境自身的版本。Tauri 从 `desktop/package.json` 读取版本。

```bash
cd desktop
npm ci            # 安装锁定的桌面依赖和随包 MCP 程序
npm run dist      # 准备内置 Python → 构建前端 → 暂存并预编译 core → tauri build（NSIS）→ 冒烟检查
npm test          # 桌面壳来源策略、后端识别与端口占用保护测试（cargo test）
node scripts/check-core.mjs --packaged src-tauri/target/release --without-toolchains
# 上一命令用隔离 PATH 验证安装资源及缺少 Rust 时的明确提示，不改变本机环境。
# stage:core 后可单独运行真实后端进程测试（不需要 Blender GUI）：
cargo test --manifest-path src-tauri/Cargo.toml bundled_blender_lifecycle -- --ignored
```

安装包自带 Python 与 Node.js 运行时，**用户电脑无需另装 Python 或 Node.js**：

- `npm run prepare:python` 下载官方 Windows embeddable Python 3.12.8，校验归档及 `core/requirements.lock` 中各 wheel 的 SHA-256。产物在 `desktop/python-runtime/`，打包到安装目录的 `python/`。构建机需要带 pip 的 Python，可用 `RUOJING_BUILD_PYTHON` 指定。
- 维护依赖锁时使用 Python 3.12 和 uv 0.11.15。在 `core/` 执行 `python scripts/lock_requirements.py` 以保留满足声明的现有版本，加 `--upgrade` 可更新版本，加 `--check` 可检查两个锁文件。CI 额外安装 `requirements-test.lock` 中的测试依赖。在 `desktop/` 执行 `node scripts/prepare-python.mjs --lock` 会先升级两个锁文件，再按新版本准备内置 Python。
- `npm run stage:core` 把 core 白名单、`integrations/dsh-blender-plugin` 和 Node.js 运行时复制到 `desktop/.stage/`，避免把测试临时目录、浏览器验收配置等开发数据打进安装包；并用内置 Python 预编译字节码，加快首次启动。桌面应用会自动启动 Blender 实时后端；在「我的扩展 → 内置扩展」点击「启动并连接 Blender」即可自动打开 GUI、加载 addon 并 Connect，启用通道后 AI 建模师也能自动启动。关闭若境会保留 Blender 窗口。开发环境或排查问题时仍可在插件目录手动运行 `node start-server.mjs`。
- Node.js 完整许可证优先从构建所用的 Node 分发目录读取；未随附时从官方源码的对应版本下载，并按版本缓存到 `desktop/.cache/`。离线构建请使用自带 `LICENSE` 的 Node 分发包运行暂存脚本。
- `stage:core` 还会把 Godot MCP、PINOC 的 `mcp-remote` 桥接程序及锁定依赖复制到随包 Node 目录。安装后通过内置 Node 运行，`legal` 会汇总这些依赖的许可文本。
- 打包完成后，`scripts/check-core.mjs --packaged` 会用安装资源里的 Python 实际启动 core，核对健康接口版本、前端页面、鉴权、示例和微信 / Android 模板与源码导出。该检查不启动外部开发工具或设备；平台编译与运行需单独验证。也可以单独运行 `npm run check:core` 检查开发目录。
- 桌面端按以下顺序选择 Python：环境变量 `RUOJING_PYTHON` → 内置运行时 → 系统 Python。开发时运行一次 `npm run prepare:python`，`npm run dev` 也会使用内置运行时。

生成的安装包在 `desktop/src-tauri/target/release/bundle/nsis/`（`若境_<版本>_x64-setup.exe`；内置 Node.js 后体积以实际构建为准，界面使用系统 WebView2，缺失时安装程序会自动静默安装）。首次打包时，tauri 会从 GitHub 下载 NSIS 工具（带哈希校验），国内网络可为该命令设置 `HTTPS_PROXY`。数据目录为 `%APPDATA%\若境`；从旧版 Electron 安装包升级时，会自动卸载旧程序并保留数据。

构建目录不提交到 Git；同版本的不同重建通过对应源码提交和校验值核对安装包。
