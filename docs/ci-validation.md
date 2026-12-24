# CI 与安装包验证

## 独立测试环境

在 Windows 上复现后端 CI 时，可从仓库根目录用 uv 建立独立的 Python 3.12.8 环境。以下命令只同步 `.validation\ci-py312`，保留本机已有的开发环境。请将该目录专用于回归测试，`uv pip sync` 会移除其中未列入锁文件的包。

```powershell
$venv = Join-Path (Get-Location) '.validation\ci-py312'
$python = Join-Path $venv 'Scripts\python.exe'
if (-not (Test-Path -LiteralPath $venv)) {
    uv venv --python 3.12.8 $venv
    if ($LASTEXITCODE -ne 0) { throw '创建测试环境失败' }
}
uv pip sync --python $python --require-hashes --only-binary :all: --strict core\requirements.lock core\requirements-test.lock
if ($LASTEXITCODE -ne 0) { throw '同步锁定依赖失败' }

Push-Location core
try {
    $temp = '..\.pt-' + [guid]::NewGuid().ToString('N').Substring(0, 8)
    & $python -m pytest tests -q -rs "@tests/fast-ci.args" -p no:cacheprovider --basetemp=$temp --durations=30
} finally {
    Pop-Location
}
```

去掉 `"@tests/fast-ci.args"` 可运行全量测试。每次使用新的短临时目录，避免 Windows 路径过长或并发测试共用目录。pytest 会清空指定的 `--basetemp`，请勿指向存放个人文件的目录。

后端回归使用 DSL 编译器以及 Web 的 esbuild 和 Babel 解析器。首次运行前，在仓库根目录执行 `npm --prefix dsl ci` 和 `npm --prefix web ci`。浏览器用例需要可启动的 Edge 或 Chrome。引擎未被自动发现时，可在当前 PowerShell 会话用 `$env:GODOT` 指定 Godot 4 的可执行文件。Web 的原生粒子渲染用例还需设置 `$env:RUOJING_RENDER_TESTS = '1'`。

## 快速与全量回归

[Offline regression](../.github/workflows/offline-regression.yml) 保留 push、pull request 和手动触发时的后端定向回归、前端完整测试及生产构建，并增加以下全量后端入口：

快速回归由 pytest 从 `core/tests/` 发现用例。新测试默认参加每次 push 和 pull request。若某个文件只需全量运行，在 `core/tests/fast-ci.args` 加一行 `--ignore=tests/test_文件名.py`。Windows 开发机可在 `core/` 执行 `python -m pytest tests -q "@tests/fast-ci.args" -p no:cacheprovider --basetemp=E:/rjpt` 复现 CI 的选择，加 `--collect-only` 可查看用例清单。`E:/rjpt` 应指向本机专供 pytest 使用的短临时目录。

快速和全量回归在每个平台各分 6 组。pytest 先按原有规则收集用例，再按文件相对路径排序，轮流分配给各组。同一文件的参数化用例和模块级夹具保留在同一组。要复现某次运行的第 2 组，在上面的 pytest 命令加 `-p scripts.ci_shard --ci-shard=2/6`。省略这两个参数即可运行所选套件的全部用例。新增文件可能改变分组，复现时请使用相同提交。

Ubuntu 上的后端作业安装 `fonts-noto-cjk` 并使用预装的 Google Chrome。两个平台都会用实际浏览器渲染本地测试页，验证 8 个汉字在 7em 宽度下的自动换行，并检查“开始”和“种树”的像素是否不同。预检成功后通过 `RUOJING_BROWSER` 指定同一浏览器。

Windows 作业在运行账号的用户目录内使用短路径 `rjpt` 和 `rjhome`，供 pytest 和 Core 使用。管理员运行 pytest 时，测试目录的所有者可能是管理员组。需要启动受限子进程的用例单独为当前账号授予该用例临时目录的修改权限。低完整性限制保持启用，测试会验证子进程读得到夹具、能写入自己的缓存，同时无法写入上层测试目录。

每组都用 `--durations=30` 输出耗时最长的 30 个阶段。比较耗时时，先核对测试范围、平台、跳过项和实际运行的浏览器。日志中的 `setup`、`call` 和 `teardown` 分别表示准备、测试调用和清理，同一用例可能出现多次。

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

后端与桌面共用带 SHA-256 的 `core/requirements.lock`，CI 额外安装 `core/requirements-test.lock`。工作流指定 Python 3.12.8 和 Node.js 24.14.1，桌面壳测试与安装包构建指定 Rust 1.98.1。需要 Python 的 Linux 作业固定在 Ubuntu 24.04，GitHub 没有为 Ubuntu 26.04 提供 Python 3.12.8 安装包。Ubuntu 快速回归的第 1 组运行 `python scripts/lock_requirements.py --check` 检查声明与锁文件一致。

`desktop` 作业在 Windows runner 上运行更新清单脚本测试（`desktop/scripts/tests/updates.test.mjs`）和桌面壳的 `cargo test --locked`（来源策略、更新、后端识别）。`tauri-build` 在编译期检查随包资源目录，作业先创建空的占位目录；它不构建安装包，也不启动窗口。

- **定时**：每天 UTC 20:00，即北京时间次日 04:00，在 Windows 和 Ubuntu 上运行 `core/tests` 全部用例。GitHub 定时任务只使用默认分支，可能因平台排队延迟。
- **手动**：在 Actions 中选择 Offline regression → Run workflow，选择分支并勾选 `full_suite`。不勾选时沿用快速回归。工作流需先进入默认分支，才会显示手动触发入口。

全量任务使用 runner 临时目录，禁用 pytest 缓存写入和协议快照刷新。每组的 JUnit 结果分别上传为 `full-core-ubuntu-24.04-<组号>` 或 `full-core-windows-latest-<组号>`，保留 14 天。作业被强制终止时可能没有完整 XML，应查看 Actions 日志。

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
