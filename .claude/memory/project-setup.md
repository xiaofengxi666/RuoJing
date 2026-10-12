---
name: project-setup
description: 若境项目的技术栈、架构与开发命令
metadata:
  type: project
---

# 项目初始配置

若境是参加支付宝黑客松（payathon-2026）的游戏开发 Agent 客户端：AI 专家团队把自然语言创意做成可玩游戏，并经 Vibe Pay（支付宝）售卖。

**技术栈（实际，2026-10 核对）:**
- 后端 `core/`：Python 3.11+、FastAPI、Pydantic v2、httpx、uvicorn；无数据库，纯 JSON/文本文件存储
- 前端 `web/`：React 19、Vite 6、TypeScript 5.9 strict；全局纯 CSS（无 Tailwind）；无路由库（App.tsx 的 View 联合类型）；状态用 useState + Context
- 桌面 `desktop/`：Electron + NSIS（Windows x64）
- LLM：仅 OpenAI 兼容客户端，默认 DashScope qwen-plus

**Why:** CLAUDE.md 曾是通用模板（写成纯前端 React 18/Vite 5 项目），与实际的三层架构不符，会误导 AI 协作。

**How to apply:**
- 修改前先读 `.claude/CLAUDE.md`（已按实际架构重写）与 `docs/api.md`
- 后端测试：`cd core && python -m pytest`；前端：`cd web && npm test && npm run build`
- 引擎/工具路径一律走 `config.find_executable()` / `source_dir()`，禁止硬编码本机路径（已清除 E:/Harmong_Zero 等残留）
- 提交信息中文，格式 `类型: 描述`

相关记忆: [[coding-standards]]
