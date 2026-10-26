# 模型交付报告与运行记录验收

日期：2026-10-24。范围：P2 交付校验报告、任务卡运行记录入口，以及包含 P1 首图预览的 Windows 本地重建。

## 实现与边界

- 新报告使用 schema 2，`checks` 区分 `passed / failed / not_run / unknown`。几何硬错误、Blender 执行失败、没有执行检查不再混为通过。
- 从实际 GLB 扫描标准 buffer/image URI，记录不同外部引用和文件 SHA-256。扫描不访问引用目标；容器损坏、字段无效或扩展依赖未验证时，不填造假的零。
- 未验证的扩展使依赖总数保持未知；已经发现的标准外部引用仍保留并判定失败。这里只验证文档声明的范围，不代替完整 glTF 验证器或视觉评审。
- 两条生成链路目前都没有可注入种子；`seed: null` 并解释原因。参数化复现依赖相同 ModelSpec 和 Blender 版本，不承诺文件逐字节相同。
- 任务卡「运行记录」复用已有只读回放，能查看保存的对话和工具参数/输出。打开整次运行，可手动按任务筛选，暂不自动跳转到点击任务。
- 浏览器验收使用隔离数据目录和预置历史，禁止模型调用。真实 Blender 构建由独立后端集成测试覆盖，没有使用付费生成服务验收。

报告契约见 [模型交付报告](../model-delivery.md)，P1 历史验证见 [首图预览](model-preview-validation.md)。

## 回归结果

| 检查 | 结果 |
| --- | --- |
| 建模、交付校验、3D 服务、视觉与动画评审回归 | 71 项通过，包含真实 Blender 集成 |
| 回放与历史接口回归 | 19 项通过；保留一条现有 Starlette/httpx 弃用提示 |
| 前端完整测试 | 105 项通过 |
| TypeScript 与 Vite 生产构建 | 通过 |
| 桌面 Rust 测试 | 5 项通过，1 项默认忽略的 bundled_blender_lifecycle 未执行 |
| 目标 Python 编译、浏览器脚本语法、已跟踪修改的 whitespace 检查 | 通过 |
| 实际 Edge 浏览器验收 | 7 项通过；无浏览器异常和 console error |

后端相关回归可在仓库根目录运行，使用短临时路径避免 Windows 长路径限制：

```powershell
$env:PYTHONUTF8 = '1'
$deliveryTestRoot = Join-Path ([System.IO.Path]::GetTempPath()) ('rjd-' + [guid]::NewGuid().ToString('N').Substring(0,8))
python -m pytest core/tests/test_model_validation.py core/tests/test_modeling.py core/tests/test_model3d_providers.py core/tests/test_visual_review.py core/tests/test_animation_review.py -q -p no:cacheprovider --basetemp $deliveryTestRoot

$replayTestRoot = Join-Path ([System.IO.Path]::GetTempPath()) ('rjr-' + [guid]::NewGuid().ToString('N').Substring(0,8))
python -m pytest core/tests/test_replay_api.py core/tests/test_history.py -q -p no:cacheprovider --basetemp $replayTestRoot
npm --prefix web test
npm --prefix desktop test
npm --prefix web run build
node core/scripts/verify_model_delivery_ui.mjs
```

## 真实浏览器检查

测试使用本机 Edge、实际构建的前端、带鉴权的 Core、11 条预置事件和两个任务：

1. 报告地址返回实测依赖和未执行状态；未鉴权的回放请求返回 401。
2. 任务卡入口打开正确的运行，从记录起点开始，没有提前显示未来对话。
3. 到达末尾后，历史对话、工具参数和输出可见。
4. 任务筛选和前后拖动时间轴能还原记录状态。
5. 日志读取失败有可操作提示，重试成功。
6. 390px 触屏宽度可打开和重新读取，页面与对话框无水平溢出。
7. 仅有 1 次只读资源票据申请 `POST /api/access/url`；没有项目写入，运行/日志/模型/报告哈希不变，无浏览器错误。

证据目录：`.validation/model-delivery-1792856346817/`。其中 `result.json` 为结果，`replay-desktop.png`、`replay-mobile.png` 已目视检查，`server.log` 为测试后端日志。该目录是本机验收产物，不提交到 Git。

## 本地安装包

使用 `npm --prefix desktop run dist` 重建成功，版本保持 `0.3.1`；安装资源常规冒烟及隔离开发工具链的冒烟检查均通过。

| 项目 | 结果 |
| --- | --- |
| 安装包 | `release/0.3.1-p2-20261024/若境_0.3.1_x64-setup.exe` |
| 构建时间 | 2026-10-24 23:43:36（UTC+08:00） |
| 大小 | 58,615,937 字节，55.90 MiB |
| SHA-256 | `0fa394d2235c1370b30357b9d5b88b9bafc45c8f10211fe00e9e5436de0b3b05` |
| 校验文件 | 同目录 `若境_0.3.1_x64-setup.exe.sha256`，与副本及原始构建产物一致 |
| 来源清单 | 同目录 `build-manifest.json` 和 `source-worktree-status.txt` |

随包 Python 实际启动 Core，版本 `0.3.1`，前端、鉴权、项目、示例、Blender MCP 注册和离线 3D 脚手架均可用；微信/Android 模板与源码导出通过，未执行这两个平台的编译或运行。隔离 PATH 后能明确提示缺少 Rust 工具链。

核对 5 个 P1/P2 关键源码文件：源码、暂存资源及安装资源 SHA-256 一致；9 个 Web 构建文件也一致，打包界面包含「运行记录」，浏览器验收脚本没有进入安装资源。检查记录在 `.validation/p2-packaged-inspection-20261024.json`。

构建与冒烟日志：`.validation/p2-desktop-build-20261024.log`、`.validation/p2-packaged-without-toolchains-20261024.log`。没有执行安装向导、覆盖用户数据或公开发布；安装升级流程不在本次实测范围内。

源码基点：`e1850782279c0c47af53a605d1a6c191a3df24fa`，加本次工作区修改。工作区还包含原有画布等改动，本包不是仅含 P2 的干净提交；不把该基点当作完整可复现来源。

旧安装包及其校验文件保存在 `.validation/p2-prior-build-8fecc3ba/`，原有 [0.3.1 发布验证](release-0.3.1.md) 保持历史含义。
