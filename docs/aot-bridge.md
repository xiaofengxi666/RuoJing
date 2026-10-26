# AOT 桥接：Web + Windows 原生试玩

[返回首页](../README.md) · [源码开发](development.md) · [任务验收](task-acceptance.md)

AOT 是现有后端中的一个 Engine 适配器。选用 `aot`、`2d` 创建项目后，同一份 `src/lib.rs` 游戏核心分别编译为浏览器使用的 WebAssembly 和 Windows x64 原生程序，继续使用现有工具注册表、预览、产物下载与 QA 记录。

两个宿主均通过 `rj_*` 导出调用共享核心，并检查 `rj_abi_version() == 1`。这是 Rust 共享核心的首期实现，不提供任意 TypeScript 自动转原生或仓颉引擎。能力概览、结果与取消约定见 [能力状态与交付](capabilities-and-delivery.md)。

## 当前交付范围

- Web 宿主提供 Canvas 画面、键盘和触控输入；Windows 宿主提供 Win32/GDI 原生窗口、双缓冲绘制和等比例缩放。玩法、边界碰撞、位置、计分及固定步进在 Rust 核心中实现。
- 两端支持方向键 / WASD 移动、P / Esc 暂停、R 重新开始；失焦会清空按键并暂停。Web 另有暂停、重开按钮和触控移动。下载后的 Windows EXE 双击进入游戏，无需 Rust、Node 或 Python。
- `engine_run` 依次构建两个目标，执行 EXE `--smoke` 和 Node 中的 WASM，比对状态哈希、得分、步数和位置；然后创建隐藏的原生 HWND，通过窗口消息验证输入、计分、碰撞、暂停、重开、失焦和实际绘制，保存 `window-smoke.bmp`；最后用真实浏览器加载页面，必须提供脚本执行凭据及 `aot-ready` 初始化标记。
- 支持的导出目标是 `web` 和 `windows`；不支持的目标返回明确失败。Web 与 Windows 使用同一份源码，产物分别编译，不共享二进制文件。
- 快速直出仍用于普通 Web 项目；AOT 由现有引擎工程师负责，当前支持 2D 收集目标示例。音频、手柄、复杂场景和 3D 尚未接入；视觉与手感仍使用 `human_review`，冒烟通过不等于完整游戏验收。

## 本机准备

双平台运行验收需要 Windows x64、Rust stable（MSVC 工具链）、Visual Studio C++ 构建工具和 Windows SDK、Node.js，以及 Edge 或 Chrome。Rust 编译目标需包含：

```powershell
rustup target add wasm32-unknown-unknown
rustup target list --installed
```

输出应包含 `wasm32-unknown-unknown` 和 `x86_64-pc-windows-msvc`。模板不依赖第三方 Rust crate；Windows FFI 只链接系统库，`.cargo/config.toml` 为原生目标静态链接 CRT。Node 与浏览器沿用「设置 → 引擎」中的配置；Cargo、rustc、rustup 默认从 PATH 查找，也可分别通过 `RUOJING_CARGO`、`RUOJING_RUSTC`、`RUOJING_RUSTUP` 指定路径。桌面安装包自带 Python 和 Node，但不包含 Rust、MSVC 或 Windows SDK；构建 AOT 仍需安装上述工具。

引擎 API 的 `targets.web` 与 `targets.windows` 分别返回 `supported`、`configured`、`connection`、`available`、`detail` 和 `actions.validate/run/export`。例如缺少浏览器时，Web 可以具备构建能力，但运行能力仍未就绪。能力检测表示先决条件状态，最终是否可编译或可运行以本次构建结果为准。

## 创建、运行和下载

1. 在首页选择 **AOT** 和 **2D** 创建项目。
2. 在工程页先点「校验」，再点「运行」。运行成功后可以在「试玩」页操作 Web 版本；结果中会同时列出 Web 与 Windows 产物。
3. 点击 `build/web/index.html` 旁的「下载产物」，现有下载接口会打包同目录中的 HTML、JS、CSS、WASM。解压后通过 HTTP 静态服务器访问，不能直接双击 HTML 加载 WASM。
4. 在工程页或试玩工程台选择「Windows 原生窗口」并导出，下载 `build/windows/game.exe`，双击即可进入游戏。也可从双端「运行」结果直接下载 EXE。

「导出」默认选择 Web，结果显示实际目标平台。专家工具可分别调用 `engine_export(target="web")`、`engine_export(target="windows")`；构建 API 也接受这两个目标。自动「运行」检查会自行退出隐藏窗口，避免留下后台游戏进程；交互试玩通过下载 EXE 启动。

已有工程文件不会被新版模板自动覆盖。旧控制台工程需要对照新建 AOT 项目更新 `src/main.rs`、`src/windows.rs`、`.cargo/config.toml`；Web 重开控件还涉及 `web/index.html`、`web/main.js`、`web/style.css`。保留自己的 `src/lib.rs` 玩法及 ABI 导出，再做双端校验。旧宿主只通过控制台检查时，`engine_run` 会返回 `AOT_NATIVE_WINDOW_FAILED`，不会冒充窗口验收通过。

## 源码与构建约定

| 文件 | 作用 |
| --- | --- |
| `src/lib.rs` | 共享核心、`rj_*` C ABI 导出、确定性演示 |
| `src/main.rs` | 原生入口：默认窗口模式，`--smoke` 为确定性核心验证；Cargo 二进制名为 `ruojing_aot_host` |
| `src/windows.rs` | Win32 消息循环、输入映射、固定步进、GDI 绘制、窗口检查 |
| `.cargo/config.toml` | Windows 目标静态 CRT 链接设置 |
| `web/main.js` | WASM 加载、输入、绘制、只读状态检查 |
| `web/smoke.mjs` | Node 执行 WASM 并输出验证快照 |
| `build/web/` | 可通过 HTTP 部署的 Web 产物 |
| `build/windows/game.exe` | 可独立运行的 Windows 原生窗口游戏 |
| `build/windows/window-smoke.bmp` | 最近一次窗口自动检查产生的画面凭据 |
| `build/cargo/` | 编译缓存，不属于源码版本验收范围 |

Web 必须只构建库，Windows 只构建宿主。适配器将 `CARGO_TARGET_DIR` 指向工程的 `build/cargo`，使用以下目标选择方式：

```powershell
cargo build --locked --release --target wasm32-unknown-unknown --lib
cargo build --locked --release --target x86_64-pc-windows-msvc --bin ruojing_aot_host
```

校验使用相同的 release 配置并把 `build` 换成 `check`，确保 `no_std` WASM 使用 `panic=abort`。不能在 WASM 目标下同时构建使用 `std` 的 Windows 宿主，否则会出现 `panic_impl` 冲突。

运行结果沿用 `BuildResult`，增加 `target`、`error_code` 和 `usage`。错误区分工程缺失、工具链缺失、编译失败、产物缺失、进程失败、快照缺失或不一致、原生窗口检查失败、浏览器失败。窗口检查前删除旧截图，只有本次进程成功、检查完整、状态一致并生成新截图才能通过。运行中失败时保留已完成构建的产物；QA 记录仍绑定当前源码版本，失败不能升级为已通过。

## 可重复验证

在仓库根目录、已安装后端测试依赖的环境执行：

```powershell
python -m pytest -q core/tests/test_aot_engine.py
```

默认运行受控契约与失败路径测试，跳过真实工具链集成。双平台真实校验、运行与导出使用：

```powershell
$env:RUOJING_AOT_INTEGRATION = '1'
python -m pytest -q core/tests/test_aot_engine.py -vv
Remove-Item Env:RUOJING_AOT_INTEGRATION
```

这些测试不调用模型服务，实际执行 Cargo、Windows EXE、Node WASM 和浏览器，并检查源码破坏后旧 QA 失效、修复后重新运行。显式启用后，缺少工具链或运行失败都会报错，不会降级为跳过。

前端构建后运行 `node core/scripts/verify_capabilities_ui.mjs`，覆盖设置页、Windows 导出选择、下载后的 EXE 正常窗口及解压后的 Web 包。脚本会短暂打开示例游戏窗口；EXE 子进程仅保留系统 PATH，并在新目录中运行。证据保存在 `.validation/`。可单独运行 `python core/scripts/verify_aot_windows.py <game.exe> <证据目录>` 检查 Windows 普通启动、绘制、输入、计分、暂停、重开、缩放和关闭。

本轮实际执行结果、截图与安装包信息见 [原生试玩验收记录](evidence/aot-native-validation.md)。
