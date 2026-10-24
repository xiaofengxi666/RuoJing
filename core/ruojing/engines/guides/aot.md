# AOT 跨平台运行时（首期）

## 边界

- 同一 `src/lib.rs` Rust 核心分别编译为 WebAssembly 和 Windows x86_64 原生程序；`web/main.js`、`src/main.rs` 与 `src/windows.rs` 只是平台宿主。
- 当前为 2D 最小运行时，Windows 默认打开可交互原生窗口。自动运行覆盖核心一致性及窗口输入/绘制检查；主观视觉和手感仍需人工试玩。
- 本地工具链按 Web/Windows 和 validate/run/export 分别报告。`available` 只表示先决条件就绪；一次操作是否成功只看本次 BuildResult。
- 仅接受 `web`、`windows` 导出目标。其他目标必须明确失败，不能回退到 Web。

## 实现约束

1. 玩法、状态推进、计分和确定性演示只放在 `src/lib.rs`。禁止在 JavaScript 或 Windows 宿主复制玩法规则。
2. 保留 `rj_*` C ABI 导出及参数类型，两个宿主均检查 `rj_abi_version() == 1`。首期为单实例、单线程调用；新增能力先在共享核心实现，再由两个宿主接入。
3. 使用固定步进和确定性整数运算。`demo()` 必须实际推进 240 tick 且至少得 1 分，供双平台快照比对。
4. 首期不引入 wasm-bindgen、外部 crate 或持久 sidecar。素材可经 `include_bytes!` 编进共享核心；不要把资产路径当成运行时自动可访问的 HTTP 文件。
5. `web/main.js` 负责 Canvas、键鼠/触控、暂停/重开控件和 `window.__ruojingInspect()` 只读状态。`src/main.rs` 默认进入 `src/windows.rs` 窗口循环，`--smoke` 输出核心凭据，`--window-smoke <bmp>` 输出窗口凭据与截图。保持无参数启动可玩、检查模式自行退出、未知参数明确失败。
6. 修改后依次执行 `engine_validate`、`engine_run`，再分别 `engine_export(target="web")` 和 `engine_export(target="windows")`。编译成功不能代替运行成功。
7. 自动 QA 使用真实的 engine_validate/engine_run/source_review。视觉、手感与 Windows 原生交互未被自动覆盖时，必须保留 human_review，不能伪造通过记录。
8. Cargo 校验与构建均使用 release 配置；Web 只选 `--lib`，Windows 只选 `--bin ruojing_aot_host`。禁止在 WASM 目标下编译使用 std 的原生宿主。Windows 中间产物名为 `ruojing_aot_host.exe`，适配器复制为 `build/windows/game.exe`。
9. 输入仅映射为共享核心动作；移动使用 held 状态，暂停/重开使用首次按下，失焦/最小化清空输入。Windows 与 Web 均以 60 Hz 推进，限制长帧补偿。保留 `.cargo/config.toml` 的 Windows 静态 CRT 设置，导出 EXE 不依赖开发机工具链。

本机缺少 Web 编译目标时安装：`rustup target add wasm32-unknown-unknown`。可通过 `RUOJING_CARGO`、`RUOJING_RUSTC`、`RUOJING_RUSTUP` 指定工具路径；Node 和浏览器沿用现有引擎设置。
