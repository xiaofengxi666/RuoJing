# 微信与 Android 适配器验证记录

日期：2026-10-24。验证环境为 Windows、Python 3.12、Node.js 24；没有调用真实模型或素材生成服务。

下述记录对应适配器功能开发阶段；0.3.1 的后端全量回归、安装包校验与随包冒烟结果见 [本地打包验证](release-0.3.1.md)。

## 自动化回归

- 新增工具链测试 39 项：覆盖源码保护、路径边界、源码导出、微信当前页面/截图证据、Android APK 产物、安装/启动失败、前台状态、设备选择、模拟器取消清理、二进制截图、Windows 批处理参数、API 鉴权、权限机制及默认任务依赖。
- 相关工程、文件安全、存储、能力、AOT、超时、QA、验收和团队回归：251 通过、2 跳过。
- 最终针对工具链、API、能力状态、权限、协议快照和文件安全的复测：101 通过（包含上述 39 项新测试）。
- 前端：79 项测试通过，TypeScript 检查和 Vite 生产构建通过。

复现主要检查：

```powershell
cd core
python -m pytest tests/test_local_toolchains.py tests/test_api.py tests/test_operation_status.py tests/test_permissions.py tests/test_runtime_snapshots.py tests/test_file_safety.py -q
cd ../web
npm test
npm run build
cd ..
node core/scripts/verify_local_toolchains_ui.mjs
```

浏览器脚本使用隔离的数据目录、测试令牌和 Chromium 配置，不调用模型、不安装 SDK、不向设备安装应用。已检查桌面/手机宽度的设置页、官方安装入口、两种工程的工具栏与源码导出；源码导出不会生成运行通过记录。截图和 JSON 报告写入 `.validation/local-toolchains-ui-*`。

## 真实 Android 构建

本机自动发现 Android SDK、API 36、Build Tools 36.0.0、Android Studio 的 JDK 21，以及 Gradle 9.2.1。新模板使用 Android Gradle Plugin 9.0.1。

真实构建了两个独立示例：普通临时目录，以及含中文和空格的工程目录。两者均完成 `:app:assembleDebug` 并生成有效的 `app-debug.apk`。中文路径最初被 AGP 的路径预检查拒绝；模板加入官方提供的 `android.overridePathCheck=true` 后实际编译通过。带 `@`、引号和 `&` 的应用名称也完成资源编译。

本机原始构建结果保留在 `.validation/local-toolchains-native/android-ascii-build.json` 和 `android-unicode-build.json`。

本次 ADB 检查未发现连接设备，模拟器未配置 AVD，因此没有宣称 Android 设备运行已验证。设备安装、启动、崩溃识别、截图及取消路径目前由协议夹具测试覆盖；需创建 AVD 或连接授权真机后执行真实运行。

## 微信验证范围

小程序模板通过真实 Node.js 语法检查；CLI 参数依据官方开发者工具文档核对，自动化调用签名与 miniprogram-automator 0.13.0 的发布包声明核对。

本次自动检测未找到微信开发者工具 CLI 和自动化组件，因此打开工具、平台预览编译及页面自动化通过受控协议测试验证，尚未做真实登录环境中的端到端验证。需要安装并配置工具、登录、开启服务端口，再使用实际 AppID 复核。

安装组件、接受 SDK 协议、登录及创建 AVD 当前提供官方入口和操作指导，不自动执行。源码仍可直接导出交付。
