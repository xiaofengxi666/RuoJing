"""WeChat DevTools adapter. Source export, preview compilation and live page checks differ."""
import json
import os
import socket
from io import BytesIO
from pathlib import Path

from PIL import Image

from ..config import find_executable
from ..storage import IGNORED_DIRS, content_revision, safe_join
from .base import BuildResult, run_process
from .toolchain import LocalToolchain, command, component, output_path, read_object, write_sources

DEVTOOLS_URL = "https://developers.weixin.qq.com/miniprogram/dev/devtools/download.html"
AUTOMATOR_URL = "https://developers.weixin.qq.com/miniprogram/dev/devtools/auto/quick-start.html"


class WechatEngine(LocalToolchain):
    id = "wechat"
    name = "微信小程序"
    guide_file = "wechat.md"

    def executable(self):
        roots = [os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)"),
                 os.environ.get("ProgramFiles", "C:/Program Files"),
                 os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData/Local"))]
        candidates = [str(Path(root) / "Tencent/微信web开发者工具/cli.bat") for root in roots]
        candidates += ["/Applications/wechatwebdevtools.app/Contents/MacOS/cli"]
        return find_executable(self.settings.get("engines.wechat_cli_path", ""), "WECHAT_DEVTOOLS_CLI",
                               ["wechat-devtools-cli"], candidates)

    def node(self):
        return find_executable(self.settings.get("engines.node_path", ""), "NODE", ["node"])

    def automator(self):
        configured = self.settings.get("engines.wechat_automator_path", "")
        roots = ([Path(configured)] if configured else [
            Path(os.environ.get("RUOJING_HOME") or self.settings.path.parent) / "toolchains/wechat/node_modules/miniprogram-automator",
            Path(__file__).resolve().parents[3] / "web/node_modules/miniprogram-automator"])
        return next((str(root.resolve()) for root in roots if (root / "package.json").is_file()), None)

    def environment(self):
        cli, node, automator = self.executable(), self.node(), self.automator()
        return dict(platform=self.id, execution_host="backend", components={
            "cli": component("微信开发者工具 CLI", cli, "安装开发者工具，配置 cli.bat（macOS 为 cli）；首次登录并开启服务端口。", DEVTOOLS_URL),
            "node": component("Node.js", node, "安装 Node.js 并配置路径。", "https://nodejs.org/en/download"),
            "automator": component("小程序自动化组件", automator,
                "安装 miniprogram-automator@0.13.0，将其包目录填入自动化组件路径。", AUTOMATOR_URL),
        }, ready={"validate": bool(node), "build": bool(cli), "open": bool(cli),
                  "run": bool(cli and node and automator), "source_export": True},
            notes=["检测路径不代表已登录或服务端口可用。", "小游戏在编译预览后登记真机验收。页面自动化适用于小程序。"])

    async def detect(self, game_dir):
        result = await super().detect(game_dir)
        try:
            _, _, kind = self.project_config(game_dir)
        except (OSError, ValueError):
            return result
        if kind == "game":
            ready = result.details["environment"]["ready"]
            ready["run"] = ready["validate"]
            result.log += "\n小游戏由创作者扫码实测。预览编译需要 CLI 和 Node.js，读取已有真机记录需要 Node.js。"
        return result

    def scaffold(self, game_dir, project):
        config = safe_join(game_dir, "project.config.json")
        if config.is_file():
            try:
                if read_object(config).get("compileType") == "game":
                    return
            except ValueError:
                return  # Leave an incomplete user configuration available for repair.
        write_sources(game_dir, {
            "project.config.json": json.dumps({"projectname": project["name"], "appid": "touristappid",
                "compileType": "miniprogram", "miniprogramRoot": "./", "setting": {"es6": True},
                "packOptions": {"ignore": [{"type": "folder", "value": "build"}]}}, ensure_ascii=False, indent=2),
            "app.json": json.dumps({"pages": ["pages/index/index"], "window": {
                "navigationBarTitleText": project["name"], "backgroundColor": "#f5f7fb"}}, ensure_ascii=False, indent=2),
            "app.js": "App({ globalData: {} });\n",
            "app.wxss": "page { background: #f5f7fb; color: #183153; font-family: sans-serif; }\n",
            "pages/index/index.js": "Page({ data: { count: 0 }, increment() { this.setData({ count: this.data.count + 1 }); } });\n",
            "pages/index/index.json": "{}\n",
            "pages/index/index.wxml": '<view class="page"><text class="title">开始你的创作</text><text>已点击 {{count}} 次</text><button bindtap="increment">试一下</button></view>\n',
            "pages/index/index.wxss": ".page { padding: 80rpx 40rpx; display: flex; flex-direction: column; gap: 32rpx; } .title { font-size: 48rpx; font-weight: bold; }\n",
            ".gitignore": "node_modules/\nbuild/\nproject.private.config.json\n",
        })

    @staticmethod
    def project_config(game_dir):
        config = read_object(safe_join(game_dir, "project.config.json"))
        kind = config.get("compileType", "miniprogram")
        if kind not in ("miniprogram", "game"):
            raise ValueError("仅支持 compileType=miniprogram 或 game")
        relative = config.get("miniprogramRoot", ".")
        relative = config.get("gameRoot", relative) if kind == "game" else relative
        if not isinstance(relative, str):
            raise ValueError("工程入口目录必须为相对路径")
        root = safe_join(game_dir, relative)
        return config, root, kind

    async def validate(self, game_dir):
        try:
            _, root, kind = self.project_config(game_dir)
            entry = read_object(safe_join(root, "app.json" if kind == "miniprogram" else "game.json"))
            required = ["app.js"] if kind == "miniprogram" else ["game.js"]
            if kind == "miniprogram":
                pages = entry.get("pages")
                if not isinstance(pages, list) or not pages or not all(isinstance(p, str) and p for p in pages):
                    raise ValueError("app.json 需要非空的 pages 列表")
                for page in pages:
                    required.extend([page + ".js", page + ".wxml"])
            for relative in required:
                if not safe_join(root, relative).is_file():
                    raise ValueError(f"缺少入口文件：{relative}")
            scripts = []
            for folder, dirs, names in os.walk(root, followlinks=False):
                dirs[:] = [d for d in dirs if d not in IGNORED_DIRS and not (Path(folder) / d).is_symlink()
                           and not getattr(Path(folder) / d, "is_junction", lambda: False)()]
                for name in names:
                    path = safe_join(root, (Path(folder) / name).relative_to(root).as_posix())
                    if path.suffix == ".json":
                        json.loads(path.read_text("utf-8-sig"))
                    elif path.suffix == ".js":
                        scripts.append(path)
            node = self.node()
            if not node:
                return self.missing("validate", "需要 Node.js 才能完成 JavaScript 语法检查。")
            for script in scripts:
                code, log = await run_process([node, "--check", str(script)], cwd=game_dir, timeout=20)
                if code:
                    return self.failed("validate", code, log)
            return BuildResult(True, "validate", f"工程入口、JSON 与 {len(scripts)} 个 JavaScript 文件检查通过；平台编译请使用预览导出。",
                usage={"processes": len(scripts)}, details={"verification": "source_checked", "compile_type": kind})
        except (OSError, ValueError, TypeError) as error:
            return BuildResult(False, "validate", str(error), error_code="INVALID_PROJECT")

    async def open(self, game_dir):
        self.project_config(game_dir)
        cli = self.executable()
        if not cli:
            return self.missing("open", "未找到微信开发者工具 CLI，请在设置中配置。")
        # The CLI may start the interactive IDE, which the user continues to use.
        code, log = await run_process(command(cli, "open", "--project", str(game_dir)), cwd=game_dir, timeout=90, detach=True)
        if code:
            return self.failed("open", code, log + "\n请检查开发者工具登录状态和 设置 → 安全设置 → 服务端口。")
        return BuildResult(True, "open", log + "\n已请求打开工程；请在开发者工具中查看。", usage={"processes": 1},
                           details={"verification": "open_requested"})

    async def export(self, game_dir, target=None):
        if target not in {None, "source", "wechat", "preview"}:
            return BuildResult(False, "export", "微信工程支持 source（源码）或 preview（平台编译和预览二维码）。",
                               error_code="UNSUPPORTED_TARGET", target=target)
        if target in {None, "source", "wechat"}:
            _, root, kind = self.project_config(game_dir)
            return self.source_export(game_dir, source_subtree=root if kind == "game" else None)
        check = await self.validate(game_dir)
        if not check.ok:
            check.action = "export"
            return check
        cli = self.executable()
        if not cli:
            return self.missing("export", "预览编译需要微信开发者工具、已登录账号及项目 AppID。")
        qr = output_path(game_dir, "preview", ".png")
        code, log = await run_process(command(cli, "preview", "--project", str(game_dir),
            "--qr-format", "image", "--qr-output", str(qr)), cwd=game_dir, timeout=180, detach=True)
        data = qr.read_bytes() if not code and qr.is_file() else b""
        try:
            with Image.open(BytesIO(data), formats=["PNG"]) as png:
                png.verify()
        except (OSError, ValueError, SyntaxError):
            return self.failed("export", code, log + "\n未取得本次预览二维码；请检查 AppID、登录与服务端口。")
        return BuildResult(True, "export", log + "\n平台预览编译完成；扫码后仍需真机复核。",
            [qr.relative_to(game_dir).as_posix()], target="preview", usage={"processes": check.usage.get("processes", 0) + 1},
            details={"verification": "compiled", "compile_type": check.details.get("compile_type"),
                     "qr_sha256": content_revision(data)})

    async def run(self, game_dir, seconds=3):
        check = await self.validate(game_dir)
        if not check.ok:
            check.action = "run"
            return check
        _, root, kind = self.project_config(game_dir)
        if kind == "game":
            return BuildResult(False, "run", "请导出微信编译预览，在工程面板扫码并记录本版本的真机操作结果。",
                               error_code="DEVICE_REVIEW_REQUIRED", usage=check.usage,
                               details={"verification": "unverified", "compile_type": kind})
        cli, node, automator = self.executable(), self.node(), self.automator()
        if not all((cli, node, automator)):
            return self.missing("run", "自动运行需要开发者工具 CLI、Node.js 和 miniprogram-automator；见环境检测结果。")
        # Restrict the temporary automation server to a local client.
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        code, log = await run_process(command(cli, "auto", "--project", str(game_dir), "--auto-port", str(port)),
                                      cwd=game_dir, timeout=90, detach=True)
        if code:
            return self.failed("run", code, log + "\n请先登录开发者工具并开启服务端口。")
        report = output_path(game_dir, "wechat-run", ".json")
        screenshot = report.with_suffix(".png")
        token = report.stem
        page = read_object(safe_join(root, "app.json"))["pages"][0]
        script = Path(__file__).with_name("scripts") / "wechat_probe.cjs"
        code, probe_log = await run_process([node, str(script), automator, str(port), page, str(report),
            str(screenshot), token, str(min(15, max(1, seconds)))], cwd=game_dir, timeout=60)
        artifacts = [p.relative_to(game_dir).as_posix() for p in (report, screenshot) if p.is_file()]
        evidence = read_object(report) if report.is_file() else {}
        ok = (code == 0 and evidence.get("token") == token and evidence.get("page") == page
              and evidence.get("ok") is True and evidence.get("errors") == [] and screenshot.is_file()
              and screenshot.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
        return BuildResult(ok, "run", log + "\n" + probe_log +
            ("\n已观察到目标页面并保存截图；检查范围为页面启动与运行时异常。" if ok else "\n未取得本次页面运行通过的证据。"),
            artifacts, error_code=None if ok else "TIMEOUT" if code == -1 else "RUNTIME_CHECK_FAILED",
            usage={"processes": check.usage.get("processes", 0) + 2},
            details={"verification": "runtime_observed" if ok else "unverified", "page": evidence.get("page")})
