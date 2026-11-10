# 0.4.2 首页布局重建与验证

2026-11-09 在 `develop/0.4.2` 重新构建 Windows x64 本地测试版。版本保持 `0.4.2`，前一份构建源码提交为 `529f0856f4fe749eebda71f381d550d64133e9c5`。本次仅调整首页星灵布局和日志忽略规则，并更新交付记录。

## 交付

- 安装包：`若境_0.4.2_x64-setup.exe`。
- 大小：**66,192,711 字节（63.13 MiB）**。
- 安装包与桌面程序的文件版本：`0.4.2`。
- 构建完成时间：**2026-11-09 19:02（Asia/Shanghai）**。
- 本机交付目录：`E:/2/RuoJing-main/release/0.4.2-20261109-185135`。
- 同目录提供最终提交的 `RuoJing-0.4.2-source.zip`、`release-notes.md`、`build-manifest.json` 和 `SHA256SUMS.txt`；最终提交编号以清单和源码 ZIP 注释为准。
- 上一份 `release/0.4.2-20261109-165648` 交付保留。安装包、依赖、构建缓存与本机验证数据不进入 Git。

安装包 SHA-256：

```text
7e41e6c9c6383f926bca99a37fd65525f5f01be3a7b8eab0f2f5d268c02dc624
```

## 本次变化

- 首页右侧星灵宽度缩至原可用宽度的 84%，桌面高度由 416px 调至 352px，顶部位置由 2px 调至 34px。
- 1100px 及以下的平板布局高度由 370px 调至 314px，顶部位置由 20px 调至 48px；现有手机布局覆盖规则不变。
- `web/debug.log` 加入忽略规则，本机原日志保留。

## 本次实际检查

| 检查 | 结果 |
| --- | --- |
| `npm --prefix web test` | 209 项通过，0 失败、0 跳过 |
| `npm --prefix web run build` | TypeScript、Vite 与离线动作组件构建通过 |
| 真实 Edge 首页布局检查 | 7 个场景通过，运行时异常与控制台错误均为 0 |
| 暂存 Core 与源码逐文件 SHA-256 核对 | 367 个文件一致，复用已有运行时与依赖 |
| `npx --no-install tauri build -- --locked` | 在独立构建目录生成 NSIS 安装包 |
| 随包 Core 冒烟，附加 `--without-toolchains` | 1.6 秒启动，健康接口报告 0.4.2；前端、示例、扩展、模板和源码导出检查通过，缺少 Rust 时明确提示前提不足 |
| 最终随包资源与源码逐文件 SHA-256 核对 | Core 发布白名单中的 367 个文件、Web 的 32 个文件及对应清单一致 |
| Core、Web、桌面与 Rust 版本及锁文件 | 10 处均为 0.4.2，安装包与桌面程序文件版本一致 |
| `git diff --check` | 通过 |

浏览器使用独立数据与配置目录，实际载入本次构建的 Web 页面和星灵 GLB。7 个场景包括 1440px 桌面浅色/深色与展开输入框、1024px 平板浅色，以及 390px 手机浅色/深色与展开输入框。检查页面横向溢出、模型加载、输入框展开后隐藏模型、Esc 收起和草稿保留；已目视核对全部截图中的文字、模型与输入区域。

原始日志和截图位于本机 `.validation/rebuild-0.4.2-20261109-185135/`，主要文件为 `web-tests.log`、`web-build.log`、`home-layout-report.json`、`tauri-build.log`、`packaged-smoke.log` 与 `package-integrity.json`。

本次构建与冒烟使用以下命令（在 `desktop/` 下执行）：

```powershell
$env:CARGO_TARGET_DIR = (Resolve-Path '../.validation/rebuild-0.4.2-20261109-185135/cargo-target').Path
$env:CARGO_NET_OFFLINE = 'true'
npx --no-install tauri build -- --locked
node scripts/check-core.mjs --packaged "$env:CARGO_TARGET_DIR/release" --without-toolchains
```

## 首次失败与验证边界

- 默认构建目录中的若境及随包运行时正在运行，首次构建因文件占用返回 Windows 错误 32。改用独立 `CARGO_TARGET_DIR`，复用编译缓存并重新编译应用后成功；现有实例未被关闭。
- 布局脚本首次将 DOM 元素直接按值返回，触发 CDP 序列化错误，改为布尔状态后继续。手机检查最初将含空白的标题容器边界当作文字遮挡判据；改为截图目视核对实际文字，保留模型加载、溢出与交互断言。首次失败日志保留，不计为通过。
- 本次未重跑后端单元测试、Rust 单元测试、更新脚本单元测试或前次浏览器功能套件；这些历史结果仅见 [上一份打包记录](release-0.4.2.md)，不计入本次结果。
- 未执行安装、卸载、跨版本升级或新包原生窗口启动。随包 Core 已实际启动，相关冒烟使用隔离的合成项目数据；未调用真实模型、执行收款或向市场发布。
- 这是同版本普通安装包重建，未启用签名在线更新。只创建本地提交，推送由用户完成。
