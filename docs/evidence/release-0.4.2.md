# 0.4.2 本地打包与验证

本次在 `develop/0.4.2` 分支构建 Windows x64 测试版，版本统一为 `0.4.2`。分支基于 AtomGit `develop/0.4.1` 的 `198756c6052c4f4fd93ae312f66826a77d80c176`，保留源码目录中已有的生态开发和项目聊天改动。

## 交付

- 安装包：`若境_0.4.2_x64-setup.exe`。
- 大小：**66,190,068 字节（63.12 MiB）**。
- 安装包与桌面程序的文件版本：`0.4.2`。
- 构建完成时间：**2026-11-09 17:14（Asia/Shanghai）**。
- 本机交付目录：`E:/2/RuoJing-main/release/0.4.2-20261109-165648`。
- 同目录提供最终 Git 提交的源码 ZIP、`SHA256SUMS.txt` 和 `build-manifest.json`；最终提交编号以该清单为准。安装包、依赖和本机测试数据不进入 Git。

安装包 SHA-256：

```text
1d0afa5702a953ed86fa970705a8cc6cf895565a27cbc0f3378dbd87a248ac4e
```

## 本次功能与修正

- 生态开发工作台：Skill、专家预设与插件的编辑、生成记录、版本恢复、独立试运行、幂等安装、导入导出，以及从已有项目提炼能力和插入插件画布模板。
- 项目聊天：多个聊天、当前选择恢复、交接摘要、独立页面草稿、按提交顺序冻结历史上下文；CLI、MCP 与分页接口支持聊天编号。
- 修复任务通知定位后切换项目标签页会重新打开旧聊天的问题。标签切换清除一次性运行定位，返回专家团时继续当前聊天。

## 实际验证

| 检查 | 结果 |
| --- | --- |
| Core、Web、桌面包与 Rust 项目及锁文件的版本一致性 | 10 处均为 0.4.2 |
| `npm --prefix web test` | 最终源码 209 项通过 |
| `npm --prefix web run build` | TypeScript、Vite 与离线动作组件构建通过 |
| 后端 8 个相关模块 | 166 项通过，1 条 Starlette/httpx 弃用提示 |
| `npm --prefix desktop test -- --locked` | 11 项通过，生命周期项按原标记跳过 |
| 单独执行 `bundled_blender_lifecycle -- --ignored` | 1 项通过，Rust 合计 12 项通过 |
| `npm --prefix desktop run test:updates` | 3 项通过 |
| 聊天真实浏览器验收 | 5 组通过 |
| 生态开发真实浏览器验收 | 12 组通过 |
| 最终 `npx --no-install tauri build -- --locked`（在 `desktop/` 下执行） | Windows NSIS 安装包生成成功 |
| 最终随包 Core 冒烟，附加 `--without-toolchains` | 1.3 秒启动，健康接口报告 0.4.2；前端、示例、扩展、模板和源码导出通过，缺少 Rust 时明确返回前提不足 |
| 源码与最终随包资源逐文件 SHA-256 核对 | 367 个 Core 文件、32 个 Web 文件一致 |

后端回归使用项目虚拟环境的 Python 3.12.8 与 pytest 9.1.1，命令如下：

```powershell
.\.venv\Scripts\python.exe -m pytest core/tests/test_conversations.py core/tests/test_development.py core/tests/test_development_project.py core/tests/test_run_index.py core/tests/test_library.py core/tests/test_workspace_transports.py core/tests/test_workspace_runtime.py core/tests/test_team.py -q --basetemp '.validation/release-0.4.2-recheck'
```

浏览器验收使用 Edge、独立数据目录和明确标注的合成模型。实际检查桌面及 390px 手机布局、通知定位、聊天切换、连续提交、刷新恢复、编辑冲突、版本恢复、安装副本、下载、试运行、项目提炼与插件模板。已目视核对聊天和生态开发的桌面、手机截图。

本机原始日志位于 `.validation/release-0.4.2-20261109-165648/`，生态开发浏览器报告位于 `.validation/development-ui-1794215213490/result.json`。聊天最终报告为该发布验证目录下的 `conversations-ui-final/report.json`。

## 首次失败与验证边界

- 初次依赖准备因失效的本机代理失败；构建进程清除该代理后按原锁定版本完成准备。
- 项目虚拟环境最初缺少 pytest，补齐测试工具后执行后端回归。
- 首次受限浏览器连接超时；使用独立浏览器环境重试后发现聊天标签恢复问题，修复后 5 组聊天检查通过，并重新构建最终安装包。
- 本次没有执行安装、卸载、跨版本升级或原生桌面窗口启动检查；随包 Core 已实际启动。未调用真实付费模型、执行真实收款或向市场发布。合成模型结果只用于验证产品流程。
- 使用普通安装包构建流程，未启用签名在线更新。本次仅创建本地提交，由用户自行推送。
