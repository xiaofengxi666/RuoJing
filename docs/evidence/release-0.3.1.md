# 0.3.1 本地打包验证

日期：2026-10-24。分支：`develop/project-package-20261024`，基线：`f5e7366`（0.3.0）。本记录随 0.3.1 源码提交保存；本次生成本地 Windows 安装包，未推送远端或公开发布。

## 版本与产物

Core、Web、桌面客户端、Rust 清单和对应锁文件的项目版本均为 `0.3.1`。Tauri 使用桌面 package.json 版本；随包 Core 的 `/api/health` 实际返回 `{"ok":true,"version":"0.3.1"}`。桌面主程序及安装器的 FileVersion、ProductVersion 均为 `0.3.1`。

| 项目 | 结果 |
| --- | --- |
| 安装包 | `desktop/src-tauri/target/release/bundle/nsis/若境_0.3.1_x64-setup.exe` |
| 大小 | 58,603,603 字节（55.89 MiB） |
| SHA-256 | `aad9c3f26e95a4878132c9cfade5b6eb7f6f54672a127950bc6f4770112d5e5d` |
| 校验文件 | 同目录 `若境_0.3.1_x64-setup.exe.sha256` |
| 内置运行时 | Windows x64 Python 3.12.8、Node.js v24.14.1 |

安装包和本机原始日志保留在忽略目录中，不提交到 Git。打包范围包含 Core、前端、Blender 集成、内置运行时与第三方许可；临时测试目录、用户工程及设置不在暂存白名单内。已逐文件核对随包 Core 的 **274 个源码/资源文件**与当前源码一致，随包 Web 资源也与本次 `web/dist` 一致。

## 本次执行的检查

| 检查 | 结果 |
| --- | --- |
| 后端全量 `python -m pytest tests -q -rs --basetemp=../.validation/release-0.3.1-pytest`（core 目录） | **1306 passed / 11 skipped / 1 warning**，229.29 秒 |
| 前端 `npm test`（web 目录） | **79 passed** |
| 桌面 `npm test`（desktop 目录） | **5 passed / 1 ignored**；需暂存资源的一项另行执行，见下行 |
| `cargo test --manifest-path src-tauri/Cargo.toml bundled_blender_lifecycle -- --ignored`（desktop 目录） | **1 passed**，验证随包 Node/插件后端生命周期；未启动 Blender GUI |
| `npm run dist`（desktop 目录） | 通过：内置 Python、TypeScript/Vite、Core 暂存预编译、许可、Tauri/NSIS、随包冒烟 |
| `node scripts/check-core.mjs --packaged src-tauri/target/release --without-toolchains`（desktop 目录） | 通过：隔离 PATH 后重复检查安装资源，并确认缺少 Rust 时明确失败 |
| 版本、文档链接与 `git diff --check` | 通过；只修改项目自身版本，第三方锁定版本保持原值 |

后端跳过项：2 项 AOT 真实集成未开启运行开关，1 项缺少 Godot 源码，2 项本机不允许创建符号链接，6 项开发解释器缺少可选 MCP SDK。安装包自带 MCP SDK，其导入和 Blender MCP 注册另由随包冒烟检查通过。唯一警告为已有的 Starlette/httpx 弃用提示。

本机日志：`.validation/release-0.3.1-pytest.log`、`release-0.3.1-web-test.log`、`release-0.3.1-desktop-test.log`、`release-0.3.1-blender-lifecycle.log`、`release-0.3.1-dist.log`、`release-0.3.1-isolated-smoke.log`；安装器元数据在同目录 `release-0.3.1-installer.json`。

## 随包冒烟覆盖

冒烟脚本使用安装资源中的 Python 启动隔离数据目录下的后端，检查健康版本、前端页面、认证边界、项目和示例接口、Blender MCP 注册、离线 Three.js 及 AOT 模板。新增检查确认微信/Android 适配器、指南和微信自动化脚本已打入资源，检测 API 需要认证，两种平台模板能够创建并成功导出源码，结果标记为 `source_exported`。

`--without-toolchains` 清理 PATH 和 Rust 路径覆盖，只用于缺少 Rust 的负向验证；微信/Android 仍可能从常见安装目录发现组件，不能据此声称两套平台 SDK 均已隔离。

本次验证使用 Tauri 生成的随包资源目录，未运行安装向导、覆盖本机已安装客户端或验证升级/卸载。源码导出通过不代表微信平台编译或 Android 设备运行通过。

## 功能证据与剩余限制

- 本轮功能开发已完成桌面/手机浏览器界面检查，以及普通路径、中文空格路径下的真实 Android debug APK 构建；详情见 [工具链验证](local-toolchains-validation.md)。本机没有已授权 Android 设备或 AVD，设备运行尚未实测。
- 本机缺少微信开发者工具 CLI 和自动化组件，真实登录环境中的预览编译、页面自动化仍待验证；相关协议及失败路径已由回归覆盖。
- 缺失环境提供官方入口和安装指导，当前不自动安装 SDK、接受协议、登录或创建 AVD。已有 AVD 可在运行时启动。
- 长文件恢复、试玩诊断、场景重放与浏览器复用实验的独立记录见 [试玩优化验证](playtest-optimizations-validation.md)。真实模型恢复测试此前因 API 鉴权失败受阻，本次打包没有重试付费模型或把离线测试当作真实模型验证。
- 0.3.0 的 AOT 原生/Web 验证属于历史证据，见 [AOT 记录](aot-native-validation.md)；本次未重新执行其完整真实集成。

本次变化与使用入口见 [更新记录](../../CHANGELOG.md)、[本机工具链](../local-toolchains.md)和[开发打包说明](../development.md)。
