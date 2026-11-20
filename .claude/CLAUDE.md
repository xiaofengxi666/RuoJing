# 若境 (RuoJing)

游戏开发 Agent 客户端：AI 驱动的游戏制作专家团队，通过支付宝 Vibe Pay 帮助创作者售卖生成的 Web 游戏。
参赛支付宝黑客松（payathon-2026）。

## 技术栈

- **后端 core/**：Python 3.11+、FastAPI、Pydantic v2（`extra="forbid"` 严格校验）、httpx、uvicorn。无数据库，全部数据为 JSON + 文本文件。
- **前端 web/**：React 19、Vite 6、TypeScript 5.9（`strict`）、全局纯 CSS（无 Tailwind / CSS Modules）、lucide-react、three.js（glb 预览）。
- **桌面 desktop/**：Tauri 2（Rust）+ 系统 WebView2，NSIS 打包（Windows x64，内置 WebView2 引导程序），生产环境加载后端伺服的 `web/dist`。
- **LLM**：仅 OpenAI 兼容流式客户端（`core/ruojing/llm.py`），默认 DashScope `qwen-plus`；视觉模型用于截图评审与建模质检。

## 架构

三层进程，全部本机运行：

1. **Python core**（`core/ruojing/`）：REST API（约 70 个端点，见 `docs/api.md`）+ WebSocket `/api/ws`。
   - `runtime/`：多 Agent 编排。`team.py`（制作人规划 → `scheduler.py` 按 DAG 并发执行 → 自动补 QA/试玩/打磨 → 修复轮/重规划）；`agent.py` 单专家采样循环（stop_tools、并行安全工具、连续错误纠正）；`context.py` 上下文压缩；`rollout.py` JSONL 检查点与重启恢复。
   - `roles/`：10 个专家角色 Markdown（frontmatter 声明 tools/engines），`engines/guides/*.md` 引擎规范。
   - `tools/`：`builtin.py` 文件/资产/引擎/协作工具，`playtest.py` CDP 真实浏览器试玩。写入带 sha256 revision 冲突检测。
   - `engines/`：godot/web/dsl/cocos/unity/unreal 适配器，`BuildResult` 统一校验/运行/导出；dsl 引擎把 .rj 编译到 export/web 再复用 Web 冒烟/预览链路；`export(target="godot")` 由同一份源码生成 export/godot，有 Godot 时无头运行并与 Web 逐帧比对逻辑轨迹。
   - `modeling/`：Blender headless 参数化建模（`spec.py` ModelSpec → `blender.py` 调 `blender_worker.py`，JSON 传参不拼接代码）。
   - `acceptance.py` 验收契约（contract_hash）；`history.py` 工程快照/diff/恢复；`project_memory.py` 跨运行记忆；`preview.py` 独立只读预览服务（能力 URL + CSP sandbox + console hook）。
   - `security.py`：一次性配对码 → session token → 短期资源票据；`CreatorBoundary` ASGI 中间件（Host/Origin/Sec-Fetch-Site 白名单、CSP、nosniff）。
   - `payments/`：Vibe Pay 独立商店导出（支付宝网页收款、RSA2 验签、恢复码、退款撤权）。
   - `skillpacks/`：随包分发的第三方技能包（awesome-gamedev，Apache-2.0）。上游文件原样保存、不要手改，中文名称/适用范围/排除项写在 `pack.json`，若境适配说明在加载时附加；更新用 `scripts/import_skillpack.py`。
2. **React SPA**（`web/src/`）：无路由库——`App.tsx` 用 `View` 判别联合类型切换页面并持久化到 localStorage；状态只用 `useState` + Context。`api.ts` fetch + Bearer，`events.ts` WebSocket 指数退避重连。
3. **Tauri 壳**（`desktop/src-tauri/src/`）：`core.rs` 随机端口启动 uvicorn 子进程（优先用安装包内置的 embeddable Python 3.12，见 `desktop/scripts/prepare-python.mjs`），子进程放入 KILL_ON_JOB_CLOSE 的 Job Object，日志写 `%APPDATA%\若境\logs\core.log`；token 走 `RUOJING_AUTH_TOKEN` 环境变量，并由 `lib.rs` 的 `initialization_script` 在页面脚本前注入 `window.ruojing`（只给应用文档本身）。桌面命令仅 `open_path`（只开目录）与 `select_directory`，capability 在运行时按 core 的确切端口下发，命令内再用 `policy.rs` 校验调用方；外链与 `_blank` 交给系统浏览器。数据目录沿用 Electron 时代的 `%APPDATA%\若境`。
   - 内置 Python 的 `sys.path` 只由 `python312._pth` 决定（不含当前目录），core 通过 `uvicorn --app-dir` 加载；core 代码不要依赖 `python -c` 时当前目录在 `sys.path` 里。
   - 新增 core 运行时依赖：同时更新 `core/requirements.txt`，并运行 `node scripts/prepare-python.mjs --lock` 刷新 `desktop/python-constraints.txt`。

**通信**：HTTP REST + WebSocket + Tauri 命令；游戏预览走独立 `ThreadingHTTPServer` 的能力 URL，与创作 API 隔离。

## 目录结构

```
core/
├── ruojing/           # Python 包（app.py 入口，结构见上）
├── tests/             # pytest 测试套件（~270 个用例）
└── requirements.txt
web/
├── src/               # App.tsx、api.ts、types.ts 等平铺 + components/、components/settings/
├── tests/             # node --test 回归测试（access、event-socket、feed、settings-transfer）
└── dist/              # 构建产物（不提交，后端伺服此目录）
desktop/               # Tauri 壳（src-tauri/、splash/、scripts/）
dsl/                   # @ruojing/dsl 游戏 DSL 编译器（src/ TS 源码、tests/ node --test、dist/rjc.mjs esbuild 产物）
docs/                  # 架构与验证文档（api.md、dsl.md、expert-runtime.md、evidence/）
storage/               # 运行时数据（RUOJING_HOME，已 gitignore）
.claude/               # 本文件
```

## 开发命令

```bash
# 后端（core/）
pip install -r requirements.txt
python -m uvicorn ruojing.app:app --port 8765 --reload   # http://127.0.0.1:8765
python -m pytest                                          # 全部测试
python -m pytest -k team                                  # 按关键字过滤
python -m ruojing.cli --help                              # 命令行客户端（create/submit/watch/approve 等，连已启动的 Core，需同一 RUOJING_AUTH_TOKEN；用法见 docs/workspace-runtime.md）

# 前端（web/）
npm install
npm run dev          # http://localhost:5173（Vite 代理 /api 到 8765）
npm run build       # tsc -b 类型检查 + 生产构建（也是类型检查入口）
npm test            # node --test tests/*.test.ts（需 Node 24+）

# DSL 编译器（dsl/）
npm test            # node --test tests/*.test.ts（设 GODOT=<Godot 4 可执行文件> 时加跑真实引擎轨迹比对，否则跳过）
npm run typecheck   # tsc --noEmit
npm run build       # esbuild → dist/rjc.mjs（打包版随包携带，Node 18+ 可跑；core 优先用它，改完 src 要重新 build）

# 桌面（desktop/）
npm run dev        # 开发模式（界面连 Vite 5173，core 固定 8765）；npm start 用已构建的 web/dist
npm run prepare:python   # 准备内置 Python 运行时（desktop/python-runtime，需联网）
npm run dist       # 内置 Python + 构建前端 + 暂存并预编译 core + tauri build（NSIS）+ 冒烟检查（需 Rust 工具链）
npm run check:core # 用内置 Python 启动 core 做冒烟检查
npm test           # cargo test：来源策略（policy.rs）
```

浏览器首次打开需输入后端终端打印的一次性配对码；桌面版自动连接。

## 代码规范

### Python（core/）
- Pydantic 模型 `ConfigDict(extra="forbid", str_strip_whitespace=True)`；对外字段尽量收紧（min/max_length、Literal）。
- 用户可见错误用中文 `HTTPException`；`PathError` 映射 400。
- 文件写入一律 `storage.py` 的 `_atomic_write`（tmp + `os.replace`）。
- 引擎/工具路径经 `config.find_executable()`（设置项 → 环境变量 → PATH → 固定候选路径），不要硬编码本机路径。

### TypeScript / React（web/）
- 函数式组件 + Hooks；类型定义集中在 `src/types.ts`，与后端 Pydantic 模型一一对应。
- 组件放 `src/components/`（settings 子目录），每个组件同名 `.css`；全局样式在 `styles.css`、`workspace.css`、`workbench.css`。
- 不引入新状态管理库/路由库前先讨论；新增页面走 `App.tsx` 的 `View` 联合类型。
- API 调用集中在 `api.ts`；错误提示已有统一映射，不要在组件里裸写 fetch。

### 命名与提交
- 提交信息中文，格式 `类型: 描述`（feat / fix / refactor / style / docs）。
- 注释与文档用中文说明关键逻辑。

## 安全边界（改动前必读）

- 密钥只存 `storage/settings.json`，API 返回时遮蔽为 `***`；变更 base_url 会清空旧 api_key。
- 所有 REST 资源需 Bearer token 或短期票据；预览能力 URL 1 小时有效且绑定项目与来源。
- 游戏预览只读、独立 origin、CSP sandbox，console hook 用 postMessage 单向回传——不要让游戏能访问创作 API。
- `preview.py` 的能力 URL 不得写入日志；MCP stdio 会启动用户配置的可执行程序，属有意的高权限设计。
- 相关测试：`core/tests/test_creator_auth.py`、`test_preview_security.py`、`desktop/src-tauri/src/policy.rs`（`npm test`）。

## 验证与文档约定

- 后端测试用 `conftest.py` 的 `FakeModel` 脚本化 LLM，不依赖真实端点；依赖外部工具（Blender、Chromium）的用例会 skip。
- 浏览器端到端脚本是手动的（`core/scripts/verify_*.mjs`），证据存 `docs/evidence/`。
- 重要机制变更请同步 `docs/`（api.md、expert-runtime.md、creator-security.md 等）。
- 改编或收录开源代码/内容时，在文件头保留出处并同步根目录 `NOTICE` 与 README「许可/致谢」；只借鉴设计时写明「未复制代码」。打包依赖的许可证由 `desktop/scripts/third-party-notices.mjs` 在 `npm run dist` 时自动收集。
