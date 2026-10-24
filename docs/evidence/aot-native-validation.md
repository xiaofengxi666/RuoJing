# AOT 原生窗口与独立交付验收

日期：2026-10-24（Asia/Shanghai）。本次在 Windows x64 上使用真实 Rust/MSVC、WASM、Edge 与 Windows GDI 验证。示例为同一共享核心的 2D 收集目标游戏。

## 已执行检查

- 后端：开启 `RUOJING_AOT_INTEGRATION=1`，执行 `test_aot_engine.py`、`test_team.py`、`test_acceptance.py`、`test_direct_workflow.py`、`test_operation_status.py`、`test_permissions.py`，共 **115 项通过**。一条 Starlette/httpx 弃用提示不影响结果。
- 真实 Cargo 校验、双目标构建、EXE 和 WASM 执行、原生窗口检查及浏览器初始化通过。
- 同一输入回放 240 步后：`hash=3171279699`、`score=1`、`player=(80,104)`，Windows 控制台检查、Windows 窗口输入回放和 WASM 结果一致。
- 真实 QA 回归：先通过校验和运行，再注入 Rust 编译错误；旧版本 QA 被拒绝，新校验失败。恢复源码后重新校验、运行、提交 QA 成功。
- 前端：**79 项测试通过**，TypeScript 与生产构建通过。
- 桌面壳：**5 项通过、1 项按既有规则忽略**；忽略项为 Blender 生命周期检查，本次未修改 Blender。

## 下载后独立运行

执行 `node core/scripts/verify_capabilities_ui.mjs`，记录在本机目录 [result.json](../../.validation/aot-capabilities-1792826231307/result.json)。

1. 通过真实项目 API 创建 AOT 工程、校验、运行；设置页区分配置、连接、操作与执行结果。
2. 浏览器在工程页选择「Windows 原生窗口」后导出，展示实际平台和 EXE 下载入口。
3. 从受鉴权的产物接口下载 EXE，在新的工作目录、仅 `C:\Windows\System32` 的 PATH 下普通启动。进程创建可见窗口；测试向该 HWND 发送键盘消息，验证绘制、移动、计分 HUD、释放按键、暂停、重开、缩放、失焦和正常关闭。
4. 移动后蓝色玩家的画面中心从 `(79,227)` 到 `(175,227)`，重开回到 `(79,227)`；这些是截图坐标，不是共享核心坐标。缩放后客户区为 `938×544`。EXE 大小为 237,568 字节。
5. Web HTML 产物下载为 ZIP，包含 HTML、JS、CSS、WASM 四个文件；解压后由独立静态服务器提供，无需若境后端。真实浏览器输入可移动和计分，暂停停止步进、重开清零、左边界碰撞和手机控制按钮检查通过。
6. 浏览器无运行异常和控制台错误；读取能力状态未触发模型或素材生成。

交付副本保存在本机 `release/aot-native-20261024/`（EXE、Web ZIP 与启动说明）。EXE 的 PE 子系统为 Windows GUI，仅导入 `KERNEL32.dll`、`USER32.dll`、`GDI32.dll`、`api-ms-win-core-synch-l1-2-0.dll`、`ntdll.dll`；未导入 VCRUNTIME、MSVCP、Python 或 Node 运行库。

截图：[Windows 试玩](../../.validation/aot-capabilities-1792826231307/windows-interactive/windows-moved.png)、[窗口缩放](../../.validation/aot-capabilities-1792826231307/windows-interactive/windows-resized.png)、[Windows 导出](../../.validation/aot-capabilities-1792826231307/aot-windows-export.png)、[Web 手机](../../.validation/aot-capabilities-1792826231307/aot-web-mobile.png)。普通窗口检查明细见 [windows-result.json](../../.validation/aot-capabilities-1792826231307/windows-interactive/windows-result.json)。

## 桌面安装包

- `cd desktop; npm run dist` 成功，完成内置 Python、前端构建、源码暂存、许可文件、Tauri release 与 NSIS 打包。随包运行时实际启动 core，前端、鉴权、项目、示例、Blender MCP 注册及 AOT 模板检查均通过。
- `node scripts/check-core.mjs --packaged src-tauri/target/release --without-toolchains` 成功；后端子进程仅使用系统 PATH，仍可启动平台并创建 AOT 工程。Windows 导出明确返回 `AOT_TOOLCHAIN_UNAVAILABLE`，提示缺少 Cargo。
- 暂存与源码的 `aot.py`、`windows.rs`、AOT 工程指南 SHA-256 一致，未打入旧控制台模板。`git diff --check` 与新增文件空白检查通过。
- 产物：[若境_0.2.0_x64-setup.exe](../../desktop/src-tauri/target/release/bundle/nsis/若境_0.2.0_x64-setup.exe)，58,538,246 字节（55.83 MiB），本地开发快照，未发布或安装。
- 安装包 SHA-256：`FC134FD93AAE723E0DE7F18A994C25299CBDB7C1094B269D41FA8F25AD767C58`。
- 示例 EXE SHA-256：`AE2B058003AEFB4A5AD1D841A09E7D915748DF8E9F9F322CA7E48C03EF487EA8`；Web ZIP：`73560D3C868EE8B3930A8CCAD36806F5C904DE66524492AD9F0DE1CFBB6BE91B`。

## 0.3.0 版本更新

2026-10-24 按版本升级要求，将桌面客户端、Rust、Core、Web 及其锁文件中的项目版本统一为 `0.3.0`。Tauri 继续读取桌面 `package.json`；MCP 客户端声明读取 Core 的 `__version__`。生成游戏的独立 Cargo 项目版本与第三方依赖版本不随平台版本修改。

版本字段一致性检查与 Cargo `--locked --offline` 元数据检查通过；MCP 客户端与信任边界回归 **15 项通过**。新版桌面 EXE 的 `FileVersion`、`ProductVersion` 均为 `0.3.0`。

`npm run dist` 完成，包内 Core 启动后健康接口返回 `{"ok":true,"version":"0.3.0"}`，前端、鉴权、示例与 AOT 模板检查通过。新版安装器：[若境_0.3.0_x64-setup.exe](../../desktop/src-tauri/target/release/bundle/nsis/若境_0.3.0_x64-setup.exe)，58,545,164 字节，安装器文件版本和产品版本均为 `0.3.0`；SHA-256 为 `A252DD2030CA83618D27D49BE23F9F41FC5142A47E6D359EB3ED11BC2991BF58`。此前 `0.2.0` 的产物记录保留用于追溯。

## 范围

原生窗口检查覆盖当前 2D 示例宿主及 Win32 消息处理；没有模拟真实物理键盘设备或证明任意 AI 生成玩法正确。专家依赖、修复编排与权限使用受控模型回归，未调用真实付费模型或素材服务。视觉与手感仍需人工试玩。音频、手柄、3D 和其他操作系统不在本次交付范围内。

旧工程宿主不会自动覆盖；升级步骤见 [AOT 使用说明](../aot-bridge.md)。验证使用隔离目录，未更改用户项目或已安装应用。仅隔离数据、运行时和 PATH，不等同于全新 Windows 虚拟机验收；未执行安装向导。`.validation/` 和 `release/` 为本机产物，不随源码分发，可用脚本重建。
