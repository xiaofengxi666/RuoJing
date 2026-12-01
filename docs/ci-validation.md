# CI 与安装包验证

## 快速与全量回归

[Offline regression](../.github/workflows/offline-regression.yml) 保留 push、pull request 和手动触发时的后端定向回归、前端完整测试及生产构建，并增加以下全量后端入口：

快速回归由 pytest 从 `core/tests/` 发现用例。新测试默认参加每次 push 和 pull request。若某个文件只需全量运行，在 `core/tests/fast-ci.args` 加一行 `--ignore=tests/test_文件名.py`。Windows 开发机可在 `core/` 执行 `python -m pytest tests -q "@tests/fast-ci.args" -p no:cacheprovider --basetemp=E:/rjpt` 复现 CI 的选择，加 `--collect-only` 可查看用例清单。`E:/rjpt` 应指向本机专供 pytest 使用的短临时目录。

协议测试记录创作端和独立商店的 OpenAPI 声明及运行时工具定义，还通过 HTTP 检查项目创建、列表、详情和商店状态的实际响应。协议有意变更时，在 `core/` 选择对应的测试更新基线。例如，以下 PowerShell 命令仅更新创作端 OpenAPI 快照。检查快照差异后，在常规模式重跑该测试。

```powershell
$env:RUOJING_UPDATE_SNAPSHOTS = '1'
try {
    python -m pytest tests/test_runtime_snapshots.py::test_creator_openapi_snapshot -q -p no:cacheprovider --basetemp=E:/rjpt
} finally {
    Remove-Item Env:RUOJING_UPDATE_SNAPSHOTS
}
```

定向回归包含模型协议、上下文压缩、Agent 与任务预算、协作暂停、运行状态、项目记忆及运行中补充要求。`test_settings_contract.py` 将后端真实 `DEFAULTS` 交给前端设置备份解析器，再校验往返结果，防止新增设置只更新一端。此项使用工作流已有的 Node.js 24。

修改创作端 HTTP 模型、WebSocket 消息结构或运行时注册表后，在 `web/` 执行 `npm run contracts:generate`。它读取 FastAPI 的 OpenAPI 和 WebSocket 类型，更新 `src/generated/creator-api.ts` 与离线运行时目录。生成器优先使用仓库的 Python 虚拟环境，也可通过 `RUOJING_CONTRACT_PYTHON` 指定装有 Core 依赖的解释器。CI 用 `npm run contracts:check` 比较生成结果。

创作鉴权（`test_creator_auth.py`）、预览隔离（`test_preview_security.py`）、支付（`test_payments.py`）和对话框权限模式（`test_composer_permissions.py`）也在每次 push 和 pull request 运行。

后端与桌面共用带 SHA-256 的 `core/requirements.lock`，CI 额外安装 `core/requirements-test.lock`。工作流指定 Python 3.12.8 和 Node.js 24.14.1，桌面壳测试与安装包构建指定 Rust 1.98.1。Ubuntu 作业运行 `python scripts/lock_requirements.py --check` 检查声明与锁文件一致。

`desktop` 作业在 Windows runner 上运行更新清单脚本测试（`desktop/scripts/tests/updates.test.mjs`）和桌面壳的 `cargo test --locked`（来源策略、更新、后端识别）。`tauri-build` 在编译期检查随包资源目录，作业先创建空的占位目录；它不构建安装包，也不启动窗口。

- **定时**：每天 UTC 20:00，即北京时间次日 04:00，在 Windows 和 Ubuntu 上运行 `core/tests` 全部用例。GitHub 定时任务只使用默认分支，可能因平台排队延迟。
- **手动**：在 Actions 中选择 Offline regression → Run workflow，选择分支并勾选 `full_suite`。不勾选时沿用快速回归。工作流需先进入默认分支，才会显示手动触发入口。

全量任务采用 Python 3.12、Node.js 24，使用 runner 临时目录并禁用 pytest 缓存写入；不刷新协议快照。测试过程中的失败由 pytest 保留，JUnit 结果上传为 `full-core-ubuntu-latest` 和 `full-core-windows-latest`，保留 14 天。作业被强制终止时可能没有完整 XML，应查看 Actions 日志。

“全量”表示没有显式选择测试文件；需要特定引擎、源码、设备或可选组件的测试仍按现有条件跳过，跳过原因通过 `-rs` 输出。浏览器集成用例在 runner 检测到浏览器后执行，模型调用使用既有受控夹具，不提供真实付费服务凭据。

## Windows 安装包检查

[Windows package validation](../.github/workflows/windows-package-validation.yml) 仅手动触发。在 Actions 中选择该工作流、选择待验证分支并运行。它在一次性的 GitHub-hosted Windows runner 上执行，步骤为：

1. 安装构建依赖，执行 `npm --prefix desktop run dist`，完成内置运行时、前端、Core 暂存、许可、Tauri/NSIS 构建及既有随包冒烟。
2. 静默安装到 runner 临时目录中的 `若境 安装验收`，覆盖中文与空格路径；检查桌面可执行文件与 Tauri 的 `uninstall.exe`。
3. 从安装落盘目录执行 `check-core.mjs --packaged <安装目录> --without-toolchains`，实际启动随包 Python/Core，检查鉴权、前端、示例、模板与源码导出。该脚本使用临时数据目录。
4. 在 runner 的 `%APPDATA%\若境` 写入数据哨兵，用同一安装包再次覆盖安装，检查哨兵内容不变并重新执行 Core 冒烟。
5. 静默卸载，检查桌面可执行文件已移除且数据哨兵仍保留。
6. 成功后上传 `ruojing-windows-installer` 工件：安装包、SHA-256 和 `validation.json`（包含源码提交、路径、完成的检查与未检查范围），保留 14 天。

安装器会写入当前用户的安装注册表，所以安装验证步骤限制在一次性的 GitHub-hosted runner，不应复制到日常开发机直接执行。工作流不创建 GitHub Release，也不部署服务。

## 证据边界

工作流中的 GitHub Actions 固定到完整提交 SHA。新增 YAML 的存在不代表安装器已经验收通过。实际结果应以对应运行日志和成功产出的验证清单为准。

同版本覆盖安装只能检查重装和一个数据文件的保留行为，不能证明旧版本到新版本的数据迁移、完整工程兼容或 Electron 升级流程。Core 冒烟也不等于 Tauri 窗口/WebView2 的首次启动、完整界面创作流程、真实模型生成质量或支付退款闭环已经验证，这些仍需分别记录。
