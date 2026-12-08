"""Android SDK/Gradle adapter with device-specific, observable startup checks."""
import asyncio
import hashlib
import html
import os
import re
import socket
import subprocess
import sys
import zipfile
from pathlib import Path

from ..config import find_executable
from ..process_env import child_environment
from ..sandbox import kill_tree, start_process
from ..storage import safe_join
from .base import BuildResult, run_process
from .toolchain import LocalToolchain, capture, command, component, output_path, read_object, write_sources

ANDROID_URL = "https://developer.android.com/studio"
GRADLE_VERSION = "9.2.1"
AGP_VERSION = "9.0.1"


class DeviceUnavailable(ValueError):
    error_code = "DEVICE_UNAVAILABLE"


class AndroidEngine(LocalToolchain):
    id = "android"
    name = "Android 应用"
    guide_file = "android.md"
    asset_root = "app/src/main/assets"

    def asset_reference(self, relative):
        return relative.removeprefix(self.asset_root + "/")

    def sdk(self):
        configured = self.settings.get("engines.android_sdk_path", "")
        candidates = [configured] if configured else [os.environ.get("ANDROID_HOME"), os.environ.get("ANDROID_SDK_ROOT"),
            str(Path.home() / "AppData/Local/Android/Sdk"), str(Path.home() / "Library/Android/sdk"), str(Path.home() / "Android/Sdk")]
        return next((Path(p).resolve() for p in candidates if p and Path(p).is_dir()), None)

    def sdk_tool(self, name):
        sdk = self.sdk()
        if not sdk:
            return None
        patterns = {"adb": "platform-tools/adb", "emulator": "emulator/emulator", "aapt2": "build-tools/*/aapt2"}
        suffix = ".exe" if sys.platform == "win32" else ""
        paths = sorted(sdk.glob(patterns[name] + suffix), key=lambda p: tuple(int(n) for n in re.findall(r"\d+", str(p))), reverse=True)
        return next((str(p) for p in paths if p.is_file()), None)

    def java(self):
        sdk = self.sdk()
        candidates = []
        if os.environ.get("JAVA_HOME"):
            candidates.append(str(Path(os.environ["JAVA_HOME"]) / ("bin/java.exe" if sys.platform == "win32" else "bin/java")))
        candidates += ["C:/Program Files/Android/Android Studio/jbr/bin/java.exe",
                       "/Applications/Android Studio.app/Contents/jbr/Contents/Home/bin/java"]
        if sdk:
            candidates.extend(str(p) for p in sdk.parent.glob("Studio/*/jbr/bin/java.exe"))
        return find_executable(self.settings.get("engines.android_java_path", ""), "RUOJING_ANDROID_JAVA", ["java"], candidates)

    def executable(self):
        candidates = []
        if os.environ.get("GRADLE_HOME"):
            candidates.append(str(Path(os.environ["GRADLE_HOME"]) / ("bin/gradle.bat" if sys.platform == "win32" else "bin/gradle")))
        filename = "gradle.bat" if sys.platform == "win32" else "gradle"
        candidates.extend(str(p) for p in (Path.home() / ".gradle/wrapper/dists").glob(
            f"gradle-{GRADLE_VERSION}-*/*/gradle-{GRADLE_VERSION}/bin/{filename}"))
        return find_executable(self.settings.get("engines.android_gradle_path", ""), "RUOJING_GRADLE", ["gradle"], candidates)

    def studio(self):
        sdk = self.sdk()
        candidates = ["C:/Program Files/Android/Android Studio/bin/studio64.exe",
                      "/Applications/Android Studio.app/Contents/MacOS/studio", "/opt/android-studio/bin/studio"]
        if sdk:
            candidates.extend(str(p) for p in sdk.parent.glob("Studio/*/bin/studio64.exe"))
        return find_executable(self.settings.get("engines.android_studio_path", ""), "ANDROID_STUDIO", ["studio", "studio64"], candidates)

    def environment(self):
        sdk, java, gradle = self.sdk(), self.java(), self.executable()
        adb, emulator, aapt2, studio = (self.sdk_tool("adb"), self.sdk_tool("emulator"), self.sdk_tool("aapt2"), self.studio())
        platform = str(sdk / "platforms/android-36/android.jar") if sdk and (sdk / "platforms/android-36/android.jar").is_file() else None
        build = bool(sdk and java and gradle and platform and aapt2)
        return dict(platform=self.id, execution_host="backend", components={
            "sdk": component("Android SDK", str(sdk) if sdk else None, "在 Android Studio 的 SDK Manager 安装并配置 SDK 路径。", ANDROID_URL),
            "java": component("JDK", java, "需要 JDK 17+；可使用 Android Studio 自带的 jbr/bin/java。", ANDROID_URL),
            "gradle": component("Gradle", gradle, f"新工程使用 Gradle {GRADLE_VERSION} / AGP {AGP_VERSION}；已有工程优先使用自己的 Wrapper。", "https://gradle.org/releases/"),
            "platform": component("Android API 36", platform, "在 SDK Manager 安装 Android SDK Platform 36。", ANDROID_URL),
            "build_tools": component("SDK Build Tools", aapt2, "在 SDK Manager 安装 Build Tools 36。", ANDROID_URL),
            "adb": component("ADB", adb, "安装 SDK Platform Tools；真机需开启 USB 调试并在设备上授权。", ANDROID_URL),
            "emulator": component("Android Emulator", emulator, "安装 Android Emulator 与系统镜像，然后在 Device Manager 创建虚拟设备；也可连接真机。", ANDROID_URL),
            "studio": component("Android Studio", studio, "配置 Android Studio 可执行文件以打开工程。", ANDROID_URL),
        }, ready={"validate": build, "build": build, "run": bool(build and adb), "open": bool(studio), "source_export": True},
            notes=["运行还需要已授权设备或可启动的 AVD。", "新工程仅需 Java 与 SDK；不需要 NDK。", "首次构建可能下载 Gradle 插件依赖；SDK 协议需先在官方工具中接受。"])

    def scaffold(self, game_dir, project):
        suffix = hashlib.sha256(str(project.get("id") or project["name"]).encode()).hexdigest()[:12]
        package = "com.ruojing.p" + suffix
        label = '"' + project["name"].replace('\\', '\\\\').replace('"', '\\"').replace("'", "\\'") + '"'
        write_sources(game_dir, {
            "settings.gradle": 'pluginManagement { repositories { google(); mavenCentral(); gradlePluginPortal() } }\ndependencyResolutionManagement { repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS); repositories { google(); mavenCentral() } }\nrootProject.name = "RuoJingApp"\ninclude(":app")\n',
            "build.gradle": f"plugins {{ id 'com.android.application' version '{AGP_VERSION}' apply false }}\n",
            "gradle.properties": "org.gradle.jvmargs=-Xmx2048m -Dfile.encoding=UTF-8\nandroid.useAndroidX=true\n# Allow Chinese workspace paths; actual compilation still verifies tool compatibility.\nandroid.overridePathCheck=true\n",
            "app/build.gradle": f"""plugins {{ id 'com.android.application' }}
android {{
    namespace '{package}'
    compileSdk 36
    defaultConfig {{ applicationId '{package}'; minSdk 23; targetSdk 36; versionCode 1; versionName '1.0' }}
    compileOptions {{ sourceCompatibility JavaVersion.VERSION_17; targetCompatibility JavaVersion.VERSION_17 }}
}}
""",
            "app/src/main/AndroidManifest.xml": '<manifest xmlns:android="http://schemas.android.com/apk/res/android"><application android:label="@string/app_name" android:theme="@android:style/Theme.Material.Light.NoActionBar" android:allowBackup="false"><activity android:name=".MainActivity" android:exported="true"><intent-filter><action android:name="android.intent.action.MAIN"/><category android:name="android.intent.category.LAUNCHER"/></intent-filter></activity></application></manifest>\n',
            "app/src/main/res/values/strings.xml": f'<resources><string name="app_name">{html.escape(label, quote=False)}</string></resources>\n',
            f"app/src/main/java/{package.replace('.', '/')}/MainActivity.java": f"""package {package};
import android.app.Activity;
import android.os.Bundle;
import android.view.Gravity;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

public class MainActivity extends Activity {{
    private int count = 0;
    @Override public void onCreate(Bundle savedInstanceState) {{
        super.onCreate(savedInstanceState);
        if (savedInstanceState != null) count = savedInstanceState.getInt("count", 0);
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        layout.setGravity(Gravity.CENTER);
        layout.setPadding(32, 64, 32, 64);
        TextView title = new TextView(this);
        title.setText(getString(com.ruojing.p{suffix}.R.string.app_name));
        title.setTextSize(28);
        TextView counter = new TextView(this);
        counter.setText("已点击 " + count + " 次");
        Button button = new Button(this);
        button.setText("试一下");
        button.setOnClickListener(view -> counter.setText("已点击 " + (++count) + " 次"));
        layout.addView(title); layout.addView(counter); layout.addView(button);
        setContentView(layout);
    }}
    @Override public void onSaveInstanceState(Bundle outState) {{
        outState.putInt("count", count);
        super.onSaveInstanceState(outState);
    }}
}}
""",
            ".gitignore": ".gradle/\n.idea/\nbuild/\napp/build/\nlocal.properties\n*.jks\n*.keystore\n",
        })

    def gradle_command(self, game_dir, *args):
        wrapper = game_dir / ("gradlew.bat" if sys.platform == "win32" else "gradlew")
        executable = str(wrapper) if wrapper.is_file() else self.executable()
        return command(executable, *args) if executable else None

    async def detect(self, game_dir):
        result = await super().detect(game_dir)
        if self.sdk_tool("adb"):
            code, log = await run_process([self.sdk_tool("adb"), "devices", "-l"], timeout=20, detach=True)
            result.details["devices"] = self.parse_devices(log) if not code else []
            result.log += "\n\nADB 设备：\n" + log
        if self.sdk_tool("emulator"):
            code, log = await run_process([self.sdk_tool("emulator"), "-list-avds"], timeout=20)
            result.details["avds"] = log.splitlines() if not code else []
            result.log += "\n虚拟设备：\n" + log
        if self.gradle_command(game_dir):
            result.details["environment"]["project_gradle_available"] = True
        return result

    async def validate(self, game_dir):
        if not (game_dir / "settings.gradle").is_file() and not (game_dir / "settings.gradle.kts").is_file():
            return BuildResult(False, "validate", "缺少 settings.gradle 或 settings.gradle.kts。", error_code="INVALID_PROJECT")
        sdk, java = self.sdk(), self.java()
        gradle = self.gradle_command(game_dir, ":app:assembleDebug", "--no-daemon", "--console=plain")
        if not all((sdk, java, gradle)):
            return self.missing("validate", "构建需要 Android SDK、JDK 17+ 和 Gradle（或工程自带的 Wrapper）。请执行环境检测。")
        code, log = await run_process(gradle, cwd=game_dir,
            timeout=600, env={"ANDROID_HOME": str(sdk), "ANDROID_SDK_ROOT": str(sdk), "JAVA_HOME": str(Path(java).parent.parent)})
        if code:
            return self.failed("validate", code, log[-12000:], usage={"processes": 1})
        try:
            metadata_dir = safe_join(game_dir, "app/build/outputs/apk/debug")
            metadata = read_object(metadata_dir / "output-metadata.json")
            entries = metadata.get("elements", [])
            if (not isinstance(entries, list) or len(entries) != 1 or not isinstance(entries[0], dict)
                    or entries[0].get("filters") or not isinstance(entries[0].get("outputFile"), str)):
                raise ValueError("本适配器需要一个通用 debug APK；分包工程需配置通用调试产物。")
            apk = safe_join(metadata_dir, entries[0]["outputFile"])
            with zipfile.ZipFile(apk) as archive:
                if "AndroidManifest.xml" not in archive.namelist():
                    raise ValueError("产物不是有效 APK")
        except (OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
            return BuildResult(False, "validate", log[-8000:] + f"\n未找到本次 Gradle 调试产物：{error}", error_code="BUILD_ARTIFACT_MISSING")
        return BuildResult(True, "validate", log[-10000:] + "\nDebug APK 编译通过，尚未验证设备运行。",
            [apk.relative_to(game_dir).as_posix()], target="android", usage={"processes": 1},
            details={"verification": "compiled"})

    async def export(self, game_dir, target=None):
        if target == "source":
            return self.source_export(game_dir)
        if target not in {None, "android", "debug"}:
            return BuildResult(False, "export", "支持 android/debug（调试 APK）或 source（工程源码）。", error_code="UNSUPPORTED_TARGET", target=target)
        result = await self.validate(game_dir)
        result.action = "export"
        if result.ok:
            result.log += "\n此 APK 使用调试签名；商店发布需要另行配置 release 签名。"
        return result

    async def open(self, game_dir):
        studio = self.studio()
        if not studio:
            return self.missing("open", "未找到 Android Studio；请在设置中配置可执行文件。")
        # The GUI owns its lifetime. Do not wait for the editor to exit.
        options = {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == "win32" else {"start_new_session": True}
        process = await asyncio.create_subprocess_exec(*command(studio, str(game_dir)), cwd=game_dir, env=child_environment(),
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL, **options)
        return BuildResult(True, "open", "已请求 Android Studio 打开工程；编译与运行请分别执行。",
            details={"verification": "open_requested", "pid": process.pid})

    @staticmethod
    def parse_devices(log):
        return [{"serial": parts[0], "state": parts[1]} for line in log.splitlines()
                if len(parts := line.split()) >= 2 and parts[1] in {"device", "offline", "unauthorized", "recovery"}]

    async def select_device(self, game_dir):
        """Return serial + only the emulator process owned by this invocation."""
        adb = self.sdk_tool("adb")
        # ADB may start an SDK daemon shared with Android Studio and later device commands.
        code, log = await run_process([adb, "devices", "-l"], timeout=20, detach=True)
        if code == -1:
            raise TimeoutError(log)
        if code:
            raise RuntimeError(log)
        devices = self.parse_devices(log)
        serial = self.settings.get("engines.android_serial", "")
        if serial:
            if not any(d["serial"] == serial and d["state"] == "device" for d in devices):
                raise DeviceUnavailable(f"所选设备 {serial} 未连接或尚未授权。")
            return serial, None
        ready = [d["serial"] for d in devices if d["state"] == "device"]
        if len(ready) == 1:
            return ready[0], None
        if len(ready) > 1:
            raise DeviceUnavailable("存在多个已连接设备，请在设置中填写 Android 设备序列号。")
        if devices:
            raise DeviceUnavailable("设备处于 offline/unauthorized 状态，请解锁设备并授权 USB 调试后重试。")
        emulator = self.sdk_tool("emulator")
        if not emulator:
            raise DeviceUnavailable("没有可用设备；请连接已授权真机，或在 SDK Manager 安装模拟器和镜像。")
        code, log = await run_process([emulator, "-list-avds"], timeout=20)
        if code == -1:
            raise TimeoutError(log)
        avds = [line.strip() for line in log.splitlines() if line.strip()] if not code else []
        avd = self.settings.get("engines.android_avd", "")
        if not avd and len(avds) == 1:
            avd = avds[0]
        if not avd or avd not in avds:
            raise DeviceUnavailable("请在 Android Studio Device Manager 创建虚拟设备，并在设置中选择其 AVD 名称。")
        port = None
        for candidate in range(5554, 5682, 2):
            try:
                with socket.socket() as console, socket.socket() as transport:
                    console.bind(("127.0.0.1", candidate))
                    transport.bind(("127.0.0.1", candidate + 1))
                port = candidate
                break
            except OSError:
                continue
        if port is None:
            raise DeviceUnavailable("未找到可用的模拟器端口。")
        serial = f"emulator-{port}"
        log_path = output_path(game_dir, "emulator", ".log")
        options = {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == "win32" else {"start_new_session": True}
        with log_path.open("wb") as output:
            process = await start_process(emulator, "-avd", avd, "-port", str(port), "-no-snapshot-save",
                stdin=asyncio.subprocess.DEVNULL, stdout=output, stderr=output, env=child_environment(), **options)
        try:
            deadline = asyncio.get_running_loop().time() + 120
            while asyncio.get_running_loop().time() < deadline:
                if process.returncode is not None:
                    raise DeviceUnavailable(f"模拟器启动失败，日志：{log_path.relative_to(game_dir).as_posix()}")
                code, boot = await run_process([adb, "-s", serial, "shell", "getprop", "sys.boot_completed"],
                    timeout=min(5, max(.1, deadline - asyncio.get_running_loop().time())), detach=True)
                if code == 0 and boot.strip() == "1":
                    return serial, process
                await asyncio.sleep(2)
            raise TimeoutError("模拟器启动超时，请检查硬件虚拟化和镜像架构。")
        except BaseException:
            await kill_tree(process)
            await process.wait()
            raise

    async def run(self, game_dir, seconds=3):
        result = await self.validate(game_dir)
        result.action = "run"
        if not result.ok:
            return result
        # Device selection can include a variable number of boot probes. Do not
        # report the build's one process as if it were the complete run's usage.
        result.usage.pop("processes", None)
        result.details = {"verification": "unverified"}
        adb, aapt2 = self.sdk_tool("adb"), self.sdk_tool("aapt2")
        if not adb or not aapt2:
            result.ok = False
            result.error_code = "NOT_CONFIGURED"
            result.log += "\n设备运行需要 SDK Platform Tools（ADB）与 Build Tools（aapt2）；可下载已编译的 APK 人工复核。"
            return result
        apk = safe_join(game_dir, result.artifacts[0])
        code, badging = await run_process([aapt2, "dump", "badging", str(apk)], timeout=30)
        package_match = re.search(r"^package: name='([A-Za-z0-9_.]+)'", badging, re.M)
        activity_match = re.search(r"^launchable-activity: name='([A-Za-z0-9_.$]+)'", badging, re.M)
        if code or not package_match or not activity_match:
            result.ok = False
            result.error_code = "TIMEOUT" if code == -1 else "INVALID_PROJECT"
            result.log += "\n无法从 APK 确认包名和启动 Activity。\n" + badging
            return result
        package, activity = package_match[1], activity_match[1]
        owned = None
        success = False
        logs = []
        log_path = output_path(game_dir, "android-run", ".log")
        screenshot = log_path.with_suffix(".png")
        serial = None
        try:
            serial, owned = await self.select_device(game_dir)
            async def device(*args):
                code, text = await run_process([adb, "-s", serial, *args], timeout=90, detach=True)
                logs.append(" ".join(args[:3]) + "\n" + text)
                if code == -1:
                    raise TimeoutError(text)
                if code:
                    raise RuntimeError(text)
                return text
            await device("install", "-r", "-t", str(apk))
            await device("shell", "am", "force-stop", package)
            launched = await device("shell", "am", "start", "-W", "-n", package + "/" + activity)
            if "Status: ok" not in launched or re.search(r"(?:Error|Exception):", launched):
                raise RuntimeError("Activity 未成功启动。")
            await asyncio.sleep(min(15, max(1, seconds)))
            pid = (await device("shell", "pidof", package)).strip()
            if not re.fullmatch(r"\d+", pid):
                raise RuntimeError("未观察到应用进程存活。")
            runtime = await device("logcat", "-d", "--pid=" + pid, "-t", "200")
            if "FATAL EXCEPTION" in runtime or "Fatal signal" in runtime:
                raise RuntimeError("运行时日志发现崩溃。")
            activity_state = await device("shell", "dumpsys", "activity", "activities")
            if not any(("mResumedActivity" in line or "topResumedActivity" in line) and package + "/" in line
                       for line in activity_state.splitlines()):
                raise RuntimeError("应用已离开前台，无法确认当前画面属于本次运行。")
            code, error = await capture([adb, "-s", serial, "exec-out", "screencap", "-p"], screenshot, detach=True)
            if code or not screenshot.is_file() or not screenshot.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"):
                raise RuntimeError("未取得设备截图：" + error)
            success = True
            logs.append("已安装当前 APK，Activity 启动成功，应用进程存活，截图已保存。此检查不覆盖全部交互和真机兼容性。")
        except (OSError, ValueError, RuntimeError) as error:
            logs.append(str(error))
            result.error_code = "TIMEOUT" if isinstance(error, TimeoutError) else getattr(error, "error_code", "RUNTIME_CHECK_FAILED")
        finally:
            if owned and not success:
                await kill_tree(owned)
                await owned.wait()
            log_path.write_text("\n\n".join(logs), "utf-8")
        result.ok = success
        result.log = "\n\n".join(logs)[-12000:]
        result.artifacts += [p.relative_to(game_dir).as_posix() for p in (log_path, screenshot) if p.is_file()]
        result.details = {"verification": "runtime_observed" if success else "unverified", "device": serial, "package": package}
        return result
