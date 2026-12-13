# 微信与 Android 本机工具链

若境沿用同一后端中的专家、模型、素材与工具注册表，新增 `wechat`、`android` 两个项目类型。专家按任务依赖调用服务；普通小程序和 Android 应用可直接使用平台工程，AOT 保留为共享游戏核心的可选路线。

```mermaid
flowchart TD
  U[用户需求 / AI 助手] --> E[专家规划与任务依赖]
  E --> L[LLM 服务：代码与文案]
  E --> A[素材服务：图像 / 模型 / 音频]
  E --> T[统一工具注册表与执行记录]
  L --> F[工程文件读写]
  A --> F
  T --> F
  T --> C[LocalToolchain：检测 / 打开 / 校验 / 运行 / 导出]
  F --> C
  C --> W[微信开发者工具 CLI + 页面自动化]
  C --> D[Gradle + Android SDK + ADB / Emulator]
  W --> R[日志 / 产物 / 截图 / 验证级别]
  D --> R
  R --> Q[QA / 修复 / 回归]
  Q --> E
  T --> O[既有 Web / AOT / 其他引擎适配器]
```

这些操作发生在后端所在电脑。桌面客户端的本地后端可以调用用户工具；部署在云端时，需要用户电脑上的执行器，浏览器本身不能直接调用本机 SDK。

## 使用入口

1. 新建项目时选“微信小程序”或“Android 应用”。现有工程也可从工程根目录导入。
2. 设置 → 引擎中填写或检测路径。缺少工具时显示官方安装说明，安装后重新检测。
3. 工程工具栏提供“检测环境”“打开开发工具”“校验”“运行”“导出”。画布完整预览中的工具栏也提供这些操作；平台项目不显示 Web 导出提示。
4. 结果显示本次日志、可下载产物和验证级别。只有 `run` 成功且具备本次运行证据，才记为运行检查通过。

当前提供安装入口和缺失项指导，不自动安装 SDK、接受协议、登录账号或创建 AVD。运行操作会自动启动已配置的 AVD。已有源码可在环境缺失时直接打包交付。

## 统一接口与证据

| 接口 | 微信 | Android |
|---|---|---|
| `environment()` / `detect` | CLI、Node、自动化包路径 | SDK、JDK、Gradle、ADB、模拟器；项目检测还列出设备和 AVD |
| `scaffold()` + 文件工具 | 小程序入口、页面、配置 | Gradle 工程、Java Activity、资源和 Manifest |
| `open` | CLI open | 启动 Android Studio |
| `validate` | 入口、JSON、JS 语法检查 | `:app:assembleDebug` 和 APK 检查 |
| `run` | 小程序用 CLI auto 检查页面重启、异常及截图。小游戏读取当前版本和本次预览的创作者真机记录 | 构建 → 选择/启动设备 → 安装 → Activity、进程、前台画面、日志、截图 |
| `export` | 默认源码；`preview` 调用平台编译生成二维码 | 默认调试 APK；`source` 打包工程 |

`BuildResult` 沿用 `ok/action/log/artifacts/target/error_code/usage`，新增 `details`。`details.verification` 区分 `environment_detected`、`source_checked`、`source_exported`、`compiled`、`open_requested`、`runtime_observed` 与 `unverified`。`open_requested` 仅表示启动请求成功，不能用于运行验收。运行检查验证启动和异常，不代替完整交互或真机兼容性测试。

取消与超时沿用进程树清理。自动启动的 Android 模拟器在启动失败、运行失败或取消时关闭；成功后保留供用户查看。已有设备不会被关闭，也不会自动选择多个设备中的任意一个。

## 配置

全部配置位于现有 `engines` 设置中：

- 微信：`wechat_cli_path`、`wechat_automator_path`；Node 复用 `node_path`。Windows CLI 为 `cli.bat`，macOS 为工具包中的 `cli`。首次需登录、开启服务端口；项目真实 AppID 写在 `project.config.json`。
- 自动化组件：安装 `miniprogram-automator@0.13.0`，把其包目录（包含 package.json）填写到 `wechat_automator_path`。也检测 `<若境数据目录>/toolchains/wechat/node_modules/miniprogram-automator`。例如在该工具目录执行 `npm install --save-exact miniprogram-automator@0.13.0`。
- Android：`android_sdk_path`、`android_java_path`、`android_gradle_path`、`android_studio_path`。支持 SDK 环境变量、JDK/Gradle 环境变量、PATH 与常见安装位置；已有工程优先使用自己的 Gradle Wrapper。
- 设备：`android_serial` 指定 ADB 序列号；留空选择唯一已授权设备。没有连接设备时，`android_avd` 指定虚拟设备名称；仅有一个 AVD 时可自动选择。

新 Android 模板固定 Gradle 9.2.1 / AGP 9.0.1 / API 36，JDK 至少 17。仅支持 app 模块输出一个通用 debug APK；release 签名、商店上传与发布不在本次接口内。

微信小游戏使用 `compileType=game`。创作者从工程面板扫码，在手机上按验收要求操作，填写机型和实测结果。再次运行时，`details.verification` 返回 `device_review_passed` 或 `device_review_failed`。缺少本次预览的真机记录时返回 `DEVICE_REVIEW_REQUIRED`。小游戏的这条流程只需要 Node.js 和微信开发者工具。

## API 与专家工具

- `GET /api/engines/toolchains`：只读组件路径、操作就绪条件和安装入口；不启动工具或安装软件。
- `POST /api/projects/{pid}/build`：`action` 支持 `detect/open/validate/run/export`；导出 `target` 可省略，由项目适配器选择。
- `engine_detect` 返回结构化环境与设备信息；`engine_open` 单独打开开发工具。引擎工程师复用已有 `engine_validate/engine_run/engine_export` 和文件工具。
- 所有接口继续使用创建者认证；执行工具保留现有本机工程调用权限机制，环境配置与本次执行状态分别呈现。

官方文档：[微信 CLI](https://developers.weixin.qq.com/miniprogram/dev/devtools/cli.html) · [小程序自动化](https://developers.weixin.qq.com/miniprogram/dev/devtools/auto/quick-start.html) · [Android Studio](https://developer.android.com/studio)
