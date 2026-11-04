# 0.4.0 测试版重建：创作工作台与桌面更新

日期：2026-11-04（北京时间）。分支：`develop/0.4.0`。上次打包基线：`e4f04e0`。按用户要求再次打包并创建本地提交，版本保持 `0.4.0`，未推送远端或公开发布。

## 本次源码

- `784f0fb`：应用更新页面、AtomGit Release 适配、Tauri 签名更新与清单脚本。
- `a556368`：创作画布与批量工作流、角色分阶段确认、VRM/VRMA 动作、Blender 编辑与交付、固定版本创作模板，以及任务结果和评审来源。
- 随包补齐离线 Draco 解码器、动作组件及第三方许可。临时项目、浏览器资料、个人配置、外部仓库及构建缓存未提交。

## 交付产物

| 项目 | 结果 |
| --- | --- |
| Windows x64 安装包 | `release/0.4.0-rebuild-20261104-192127/若境_0.4.0_x64-setup.exe` |
| 大小 | 60,260,413 字节，约 57.47 MiB |
| SHA-256 | `78bcfb2dbc60e27e7dc1367f208f25efa00b7c4770ed32e02598fae05c28e533` |
| 生成时间 | 2026-11-04 19:27:27 +08:00 |
| EXE 文件版本 / 产品版本 | 安装器与桌面程序均为 `0.4.0` |
| 源码归档 | 同目录 `RuoJing-source-0.4.0.zip`，由最终提交生成 |
| 交付校验与关联 | 同目录 `.sha256`、`SHA256SUMS.txt` 和 `build-info.json` |

旧的 `release/0.4.0/` 与 `release/0.4.0-rebuild-20261103-183610/` 安装包均核对原 SHA-256，保持不变。构建输出目录中的 `0.4.0` 安装包已经更新。

## 本轮实际验证

| 检查 | 结果 |
| --- | --- |
| `npm --prefix web test` | 182 passed |
| 后端 27 个受影响测试模块 | 308 passed、1 skipped |
| `npm --prefix desktop run test:updates` | 3 passed |
| `cargo test --manifest-path desktop/src-tauri/Cargo.toml --locked` | 11 passed、1 ignored |
| `npm --prefix desktop run dist` | TypeScript、Vite、离线动作组件、资源暂存、Rust Release、NSIS 与随包 Core 冒烟通过 |
| `check-core.mjs --packaged desktop/src-tauri/target/release --without-toolchains` | 隔离 PATH 启动成功，健康接口版本为 `0.4.0` |
| 安装器资源 | 4,069 个文件逐项 SHA-256 一致，全部 7 组资源清单与输入一致 |
| 模板真实浏览器验收 | 4 组通过 |
| 画布工作流真实浏览器验收 | 7 组通过，页面异常与控制台错误为 0 |
| 角色工作台真实浏览器验收 | 11 组通过，页面异常与控制台错误为 0 |

资源分布：Web 18、Core 515、Blender 插件 97、Blender MCP 31、Node 3、许可 3、Python 3,402。检查明确包含角色与模板后端、离线动作组件及 Draco WASM。

后端覆盖画布生成/工作流/引用、角色/动作、模板、任务结果、定价、3D 服务商、团队运行、预算、历史与工作空间等模块。本机测试 Python 未安装可选 `mcp` SDK，因此 `test_mcp_forwards_explicit_total` 跳过；安装包内置 Python 的 `import mcp` 已由冒烟检查通过。Rust 忽略项为需单独运行的随包 Blender 后端生命周期测试，本轮未将其计作通过。

首次后端运行在较长的隔离目录中出现模板文件读写失败；后续诊断还观察到 Windows `WinError 3` 长路径清理错误。保留首次失败及诊断日志，改用 `.validation/r04-192127/` 后，同一组 309 项得到 308 通过、1 跳过。本轮未修改生产文件系统逻辑，也不据此宣称所有长路径行为已经验证。

Git 空白检查覆盖手写源码与文档；构建生成的 `core/ruojing/modeling/vendor/avatar-baker.mjs` 保留了上游着色器字符串的 5 处行尾空白，单独记录并排除该文件的空白诊断，未手工改写生成结果。

## 浏览器证据

使用 Edge、独立浏览器资料目录与临时项目；生成模型和 Blender 连接均为明确标注的合成夹具，没有调用付费服务。实际检查了模板手机复用窗口、画布窄屏停止确认和角色桌面效果对比截图。

- `.validation/templates-ui-1793791621719/`：固定版本保存、Skill 候选、首页试玩、独立工程复用及 390px 手机布局。
- `.validation/canvas-workflows-1793791620870/`：范围预检查、失败恢复、GLB 显示、停止与确认、丢失响应恢复、输入循环和后台轮询。
- `.validation/character-workflow-1793791621416/`：阶段确认、内嵌 Agent 交互、候选选择、Blender 回填、比例编辑、动作与版本交付、分支恢复及窄屏布局。

构建、测试、诊断、冒烟和资源校验原始记录位于 `.validation/rebuild-0.4.0-20261104-192127/`，后端最终结果为 `backend-shortpath.xml`。

## 验证边界

本次执行受影响模块的定向回归，未重跑全仓库后端测试，也未重复真实 Blender/VRM 文件生成验收；此前相关记录保留在对应功能文档中，不计作本次实测。浏览器流程不代表真实模型生成质量。

本次为普通 `dist` 测试包，没有生成发布密钥或签名更新清单，在线更新尚未启用。同版本重建不会触发语义化版本更新检查，需要手动安装新包。未执行安装向导、覆盖本机客户端、跨版本升级或卸载，未验证实际安装后的 WebView 交互、真实交易或公开更新源。
