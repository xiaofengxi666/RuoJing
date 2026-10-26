# Android 工具链适配

这是原生 Android 工程。默认模板为 Java Activity，Gradle 9.2.1、Android Gradle Plugin 9.0.1、JDK 17+、compileSdk/targetSdk 36、minSdk 23；新项目不需要 NDK。按用户的页面、功能和交互目标实现。

- 先用 `engine_detect` 检查 SDK、JDK、Gradle、ADB、模拟器和设备；检测对象是若境后端所在电脑。
- 工程自带 Gradle Wrapper 时优先使用 Wrapper；否则使用设置中的 Gradle 或已检测到的本地发行版。首次构建可能联网下载官方构建依赖。
- `engine_validate` 执行 `:app:assembleDebug`，校验返回的单一通用 debug APK。默认支持 app 模块；多模块和分包需调整工程输出，不能随意选一个 APK。
- `engine_run` 先构建，再选择指定序列号或唯一已连接设备；没有设备时启动指定或唯一 AVD。多个设备、设备未授权或无 AVD 时明确报告所需配置。
- 实际安装 APK 后从 aapt2 读取真实包名/Activity，定向使用 `adb -s` 启动；记录进程、前台 Activity、运行日志和截图。启动检查不代表所有交互或机型验收完成。
- `engine_open` 打开 Android Studio；打开编辑器不计为编译或运行通过。
- `engine_export(target="android")` 输出调试签名 APK；商店 release 签名不在此适配器中。`target="source"` 打包源码，不需要安装 SDK，且排除 local.properties、签名文件和缓存。
- 在现有工程中修改前先读文件，不覆盖用户配置。导入资产到 `app/src/main/assets`；代码中使用 Android AssetManager 读取。
- 新模板允许中文工程路径，实际编译仍需通过。平台版本、资源和依赖不兼容时保留构建日志，修复后重跑；不要把构建错误包装成环境已就绪。

官方工具：https://developer.android.com/studio
Gradle：https://gradle.org/releases/
