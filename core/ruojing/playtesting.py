"""Bounded, reproducible Web play sessions on an isolated, read-only game origin.

Uses the installed Chromium browser and CDP; no arbitrary model-authored JavaScript,
shell commands, public navigation or access to the creator API is exposed.
"""
import asyncio
import base64
import contextlib
import json
import mimetypes
import os
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Literal
from urllib.parse import unquote, urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator
from websockets.asyncio.client import connect

from .engines.base import _kill_tree
from .storage import safe_join

Area = Literal["start", "controls", "progress", "ending", "restart", "layout", "feedback"]
CORE_AREAS = {"start", "controls", "progress", "ending", "restart"}
KEYS = {"ArrowLeft": ("ArrowLeft", 37), "ArrowUp": ("ArrowUp", 38),
        "ArrowRight": ("ArrowRight", 39), "ArrowDown": ("ArrowDown", 40),
        "Space": (" ", 32), "Enter": ("Enter", 13), "Escape": ("Escape", 27),
        **{f"Key{c}": (c.lower(), ord(c)) for c in "WASDRQEZXCF"}}


class Expectation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    area: Area
    criterion_id: str | None = Field(None, pattern=r"^[a-z][a-z0-9_]{0,39}$", description="对应固定验收清单的 playtest 项 id")
    source: Literal["state", "text"] = "state"
    path: str = Field("phase", max_length=120, description="state 的点分隔字段，如 phase、player.x；text 忽略此字段")
    operator: Literal["equals", "not_equals", "greater_than", "less_than", "contains", "changed"] = "equals"
    value: str | float | bool | None = None


class PlayStep(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["inspect", "click", "key", "touch", "wait"]
    label: str = Field(min_length=1, max_length=120)
    selector: str = Field("", max_length=200, description="click/touch 可用唯一 CSS 选择器定位；Canvas 使用坐标")
    x: float = Field(0, ge=0, le=1920)
    y: float = Field(0, ge=0, le=1200)
    end_x: float | None = Field(None, ge=0, le=1920)
    end_y: float | None = Field(None, ge=0, le=1200)
    key: str = Field("Enter", max_length=30, description="ArrowLeft/Right/Up/Down、Space、Enter、Escape 或 KeyW/A/S/D/R/Q/E/Z/X/C/F")
    duration_ms: int = Field(150, ge=0, le=5000)
    capture: bool = False
    expect: Expectation | None = None

    @model_validator(mode="after")
    def valid_key(self):
        if self.action == "key" and self.key not in KEYS:
            raise ValueError("仅允许游戏操作键")
        return self


class PlayScenario(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=2, max_length=120)
    device: Literal["desktop", "mobile"] = "desktop"
    steps: list[PlayStep] = Field(min_length=1, max_length=40)

    @model_validator(mode="after")
    def bounded(self):
        if sum(step.duration_ms + 150 for step in self.steps) > 60000:
            raise ValueError("单次试玩操作时长不能超过 60 秒，请拆分场景")
        return self


def scenario_key(scenario: dict | None) -> str:
    # Python considers True == 1; test replay must preserve the assertion's type.
    # Numeric defaults may be ints before Pydantic revalidates them as floats.
    def canonical(value):
        if isinstance(value, dict):
            return {key: canonical(item) for key, item in value.items()}
        if isinstance(value, list):
            return [canonical(item) for item in value]
        return float(value) if type(value) is int else value
    return json.dumps(canonical(scenario), ensure_ascii=False, sort_keys=True)


def check_expectation(expect: Expectation, before: dict, after: dict) -> dict:
    def get(observation):
        if expect.source == "text":
            return observation.get("text")
        value = observation.get("state")
        for key in expect.path.split("."):
            if not isinstance(value, dict) or key not in value:
                return None
            value = value[key]
        return value

    actual, previous = get(after), get(before)
    expected = expect.value
    ok = False
    if actual is not None:
        if expect.operator == "equals":
            ok = type(actual) is type(expected) and actual == expected
            if type(actual) in (int, float) and type(expected) in (int, float):
                ok = actual == expected
        elif expect.operator == "not_equals":
            ok = actual != expected
        elif expect.operator == "contains":
            ok = isinstance(actual, str) and isinstance(expected, str) and bool(expected) and expected in actual
        elif expect.operator == "changed":
            ok = previous is not None and actual != previous
        elif type(actual) in (int, float) and type(expected) in (int, float):
            ok = actual > expected if expect.operator == "greater_than" else actual < expected
    return {**expect.model_dump(), "actual": actual, "previous": previous, "passed": ok}


@contextlib.contextmanager
def game_server(root: Path):
    """Only serves ordinary game files; no directory listings, mutation or backend routes."""
    root = root.resolve()
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            try:
                relative = unquote(urlsplit(self.path).path).lstrip("/") or "index.html"
                if any(part.startswith(".") for part in Path(relative).parts):
                    raise ValueError("hidden path")
                path = safe_join(root, relative)
                lexical = root / relative.replace("\\", "/")
                for part in (lexical, *lexical.parents):
                    if part == root:
                        break
                    if part.is_symlink():
                        raise ValueError("linked path")
                if not path.is_file():
                    raise ValueError("not a file")
                data = path.read_bytes()
            except (ValueError, OSError):
                self.send_error(404)
                return
            self.send_response(200)
            mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            self.send_header("Content-Type", mime + ("; charset=utf-8" if mime.startswith("text/") or mime in {"application/javascript", "application/json"} else ""))
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "sandbox allow-scripts allow-same-origin; default-src 'self' data: blob:; script-src 'self' 'unsafe-inline'; "
                             "style-src 'self' 'unsafe-inline'; connect-src 'self'; object-src 'none'; "
                             "frame-src 'none'; worker-src 'none'; base-uri 'none'; form-action 'none'")
            self.end_headers()
            with contextlib.suppress(OSError):
                self.wfile.write(data)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


class CDP:
    def __init__(self, socket):
        self.socket = socket
        self.sequence = 0
        self.pending = {}
        self.errors = []
        self.blocked = []
        self.origin = ""
        self.session = None
        self.reader = asyncio.create_task(self._read())

    async def send(self, method, params=None, *, session=True):
        self.sequence += 1
        number = self.sequence
        future = asyncio.get_running_loop().create_future()
        self.pending[number] = future
        message = {"id": number, "method": method, "params": params or {}}
        if session and self.session:
            message["sessionId"] = self.session
        try:
            await self.socket.send(json.dumps(message))
            return await asyncio.wait_for(future, 10)
        except (ValueError, TimeoutError) as error:
            raise ValueError(f"{method}：{error or '浏览器操作超时'}") from error
        finally:
            self.pending.pop(number, None)

    async def _read(self):
        failure = "试玩浏览器连接中断"
        try:
            async for raw in self.socket:
                message = json.loads(raw)
                if "id" in message:
                    future = self.pending.get(message["id"])
                    if future and not future.done():
                        if "error" in message:
                            future.set_exception(ValueError(message["error"].get("message", "浏览器操作失败")))
                        else:
                            future.set_result(message.get("result", {}))
                elif message.get("method") == "Fetch.requestPaused":
                    params = message["params"]
                    url = params["request"]["url"]
                    parts = urlsplit(url)
                    allowed = f"{parts.scheme}://{parts.netloc}" == self.origin
                    if not allowed and len(self.blocked) < 20:
                        self.blocked.append(url[:300])
                    # Do not await a response inside the reader loop.
                    self.sequence += 1
                    await self.socket.send(json.dumps({"id": self.sequence, "sessionId": self.session,
                        "method": "Fetch.continueRequest" if allowed else "Fetch.failRequest",
                        "params": {"requestId": params["requestId"], **({} if allowed else {"errorReason": "BlockedByClient"})}}))
                elif message.get("method") == "Runtime.exceptionThrown" and len(self.errors) < 30:
                    details = message["params"]["exceptionDetails"]
                    self.errors.append(str(details.get("exception", {}).get("description") or details.get("text"))[:1500])
                elif message.get("method") == "Runtime.consoleAPICalled" and message["params"]["type"] == "error" and len(self.errors) < 30:
                    self.errors.append(" ".join(str(x.get("value", x.get("description", "")))
                                                for x in message["params"].get("args", []))[:1500])
                elif message.get("method") == "Network.loadingFailed" and not message["params"].get("canceled") and len(self.errors) < 30:
                    self.errors.append("资源请求失败：" + message["params"].get("errorText", "未知"))
                elif message.get("method") == "Network.responseReceived" and message["params"]["response"]["status"] >= 400 and len(self.errors) < 30:
                    response = message["params"]["response"]
                    if not response["url"].endswith("/favicon.ico"):
                        self.errors.append(f"资源 HTTP {response['status']}：{response['url'][:300]}")
        except Exception as error:
            failure += f"（{type(error).__name__}: {str(error)[:300]}）"
        finally:
            for future in self.pending.values():
                if not future.done():
                    future.set_exception(ValueError(failure))

    async def evaluate(self, expression):
        result = await self.send("Runtime.evaluate", {"expression": expression, "returnByValue": True})
        if result.get("exceptionDetails"):
            raise ValueError("页面观测失败：" + result["exceptionDetails"].get("text", "脚本异常"))
        return result.get("result", {}).get("value")

    async def close(self):
        self.reader.cancel()
        await asyncio.gather(self.reader, return_exceptions=True)


OBSERVE = """(() => {
  let state = null, stateError = '';
  try { if (typeof window.__ruojingInspect === 'function') {
    const raw = JSON.stringify(window.__ruojingInspect());
    if (raw.length <= 8000) state = JSON.parse(raw); else stateError = '观测状态超过 8000 字符';
  }} catch (e) { stateError = String(e).slice(0, 500); }
  const controls = [...document.querySelectorAll('button, [role=button], input')].slice(0, 30).map(el => {
    const r = el.getBoundingClientRect();
    return {text:(el.innerText || el.getAttribute('aria-label') || '').slice(0,80), x:r.x, y:r.y, width:r.width, height:r.height};
  });
  return {state, stateError, text:(document.body?.innerText || '').slice(0,4000), controls,
    viewport:{width:innerWidth,height:innerHeight}, overflow:document.documentElement.scrollWidth > innerWidth + 1,
    canvases:[...document.querySelectorAll('canvas')].slice(0,8).map(c => ({width:c.width,height:c.height}))};
})()"""


async def perform(cdp: CDP, step: PlayStep):
    if step.action == "key":
        key, code = KEYS[step.key]
        params = {"key": key, "code": step.key, "windowsVirtualKeyCode": code, "nativeVirtualKeyCode": code}
        await cdp.send("Input.dispatchKeyEvent", {"type": "keyDown", **params})
        try:
            await asyncio.sleep(step.duration_ms / 1000)
        finally:
            await cdp.send("Input.dispatchKeyEvent", {"type": "keyUp", **params})
    elif step.action in {"click", "touch"}:
        x, y = step.x, step.y
        if step.selector:
            position = await cdp.evaluate("(() => {const es=document.querySelectorAll(" + json.dumps(step.selector) + ");"
                "if(es.length!==1) throw Error('选择器需要唯一命中'); const r=es[0].getBoundingClientRect();"
                "if(!r.width||!r.height) throw Error('目标不可见'); return {x:r.x+r.width/2,y:r.y+r.height/2};})()")
            x, y = position["x"], position["y"]
        viewport = await cdp.evaluate("({width:innerWidth,height:innerHeight})")
        if not (0 <= x < viewport["width"] and 0 <= y < viewport["height"]):
            raise ValueError("操作坐标超出当前视口")
        if step.action == "touch":
            await cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
            try:
                if step.end_x is not None and step.end_y is not None:
                    if not (0 <= step.end_x < viewport["width"] and 0 <= step.end_y < viewport["height"]):
                        raise ValueError("触摸结束坐标超出当前视口")
                    await cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": step.end_x, "y": step.end_y}]})
                await asyncio.sleep(step.duration_ms / 1000)
            finally:
                await cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        else:
            await cdp.send("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1})
            await cdp.send("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1})
            await asyncio.sleep(step.duration_ms / 1000)
    elif step.action == "wait":
        await asyncio.sleep(step.duration_ms / 1000)
    await asyncio.sleep(0.1)


# Chromium 在 Windows 上可能把真正的浏览器进程移交给一个脱离父进程的新进程：
# 启动器随即以退出码 0 结束，既不继承 stderr 也不发布调试端口，端口稍后才由
# 被移交的进程写出。因此“启动器已退出”不能直接判为启动失败。
BROWSER_START_TIMEOUT = 15
BROWSER_EXIT_GRACE = 10
BROWSER_ARGS = ["--headless=new", "--remote-debugging-port=0", "--no-first-run", "--no-default-browser-check",
                "--disable-background-networking", "--disable-component-update", "--disable-extensions",
                "--no-proxy-server", "--disable-sync", "--enable-logging=stderr", "--v=0", "about:blank"]
PROBE_ARGS = ["--disable-gpu", "--use-angle=swiftshader", "--enable-unsafe-swiftshader",
              "--autoplay-policy=no-user-gesture-required"]


def _launch_args(browser: str, profile: str, extra: tuple[str, ...] = ()) -> list[str]:
    return [browser, *extra, f"--user-data-dir={profile}", *BROWSER_ARGS]


def _spawn_options() -> dict:
    if os.name == "nt":
        return {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


async def _debug_port(profile: Path, process, browser: str, log: Path) -> list[str]:
    """Wait for DevToolsActivePort, tolerating a launcher that hands off and exits first."""
    loop = asyncio.get_running_loop()
    alive_deadline = loop.time() + BROWSER_START_TIMEOUT
    exited_at = None
    while True:
        try:
            lines = (profile / "DevToolsActivePort").read_text().splitlines()
        except (FileNotFoundError, PermissionError):
            # Chromium may briefly hold this file while publishing its port on Windows.
            lines = []
        if len(lines) >= 2:
            if exited_at is not None:
                # Keep this visible in core.log: it explains otherwise puzzling exit codes.
                print(f"[playtest] 浏览器启动器以退出码 {process.returncode} 结束，"
                      f"移交后的浏览器在 {loop.time() - exited_at:.1f}s 后发布调试端口", flush=True)
            return lines
        now = loop.time()
        if process.returncode is not None:
            if process.returncode != 0:
                # 非零退出是真失败，保持原来的快速报错。
                raise ValueError(_browser_start_error(browser, log, process.returncode))
            if exited_at is None:
                exited_at = now
            elif now - exited_at >= BROWSER_EXIT_GRACE:
                raise ValueError(_browser_start_error(browser, log, process.returncode))
        elif now >= alive_deadline:
            raise ValueError(_browser_start_error(browser, log, None))
        await asyncio.sleep(0.1)


def _browser_start_error(browser: str, log: Path, code: int | None) -> str:
    try:
        with log.open("rb") as stream:
            stream.seek(0, 2)
            stream.seek(max(0, stream.tell() - 3000))
            tail = stream.read().decode("utf-8", "replace").strip()
    except OSError:
        tail = ""
    status = f"退出码 {code}" if code is not None else "等待调试端口超时"
    return (f"试玩浏览器启动失败（{status}）；浏览器：{browser}。\n"
            + (tail or "浏览器未输出诊断日志；请检查浏览器路径、系统权限及安全软件拦截。"))


async def run_scenario(browser: str, game_dir: Path, output: Path, scenario: PlayScenario) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    result = {"name": scenario.name, "device": scenario.device, "ok": False, "steps": [], "checks": [],
              "screenshots": [], "errors": [], "blocked_requests": [], "input_actions": []}
    process = None
    with tempfile.TemporaryDirectory(prefix="ruojing-play-", ignore_cleanup_errors=True) as profile, game_server(game_dir) as origin, (output / "browser.log").open("wb") as browser_log:
        try:
            process = await asyncio.create_subprocess_exec(
                *_launch_args(browser, profile), stdout=asyncio.subprocess.DEVNULL, stderr=browser_log,
                **_spawn_options())
            async with asyncio.timeout(90):
                lines = await _debug_port(Path(profile), process, browser, output / "browser.log")
                async with connect(f"ws://127.0.0.1:{int(lines[0])}{lines[1]}", max_size=16_000_000, proxy=None) as socket:
                    cdp = CDP(socket)
                    cdp.origin = origin
                    try:
                        target = await cdp.send("Target.createTarget", {"url": "about:blank"}, session=False)
                        session = await cdp.send("Target.attachToTarget", {"targetId": target["targetId"], "flatten": True}, session=False)
                        cdp.session = session["sessionId"]
                        await cdp.send("Browser.setDownloadBehavior", {"behavior": "deny"}, session=False)
                        for domain in ("Page", "Runtime", "Network"):
                            await cdp.send(domain + ".enable")
                        await cdp.send("Fetch.enable", {"patterns": [{"urlPattern": "*"}]})
                        mobile = scenario.device == "mobile"
                        width, height = (390, 844) if mobile else (1440, 900)
                        await cdp.send("Emulation.setDeviceMetricsOverride", {"width": width, "height": height,
                            "deviceScaleFactor": 1, "mobile": mobile})
                        await cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 1})
                        await cdp.send("Page.navigate", {"url": origin + "/index.html"})
                        for _ in range(100):
                            if await cdp.evaluate("document.readyState") == "complete" and await cdp.evaluate("location.origin") == origin:
                                break
                            await asyncio.sleep(0.1)
                        else:
                            raise ValueError("游戏页面未能完成加载")
                        await asyncio.sleep(0.25)
                        before = await cdp.evaluate(OBSERVE)
                        result["initial"] = before

                        async def capture(label, final=False):
                            if len(result["screenshots"]) >= (8 if final else 7):
                                return None
                            name = f"frame-{len(result['screenshots']):02}.png"
                            frame = await cdp.send("Page.captureScreenshot", {"format": "png"})
                            (output / name).write_bytes(base64.b64decode(frame["data"]))
                            result["screenshots"].append({"file": name, "label": label})
                            return name

                        await capture("初始画面")
                        for index, step in enumerate(scenario.steps):
                            entry = {"index": index, "action": step.model_dump()}
                            result["steps"].append(entry)
                            try:
                                await perform(cdp, step)
                                after = await cdp.evaluate(OBSERVE)
                                entry["observation"] = after
                                if step.action in {"click", "key", "touch"}:
                                    result["input_actions"].append(step.action)
                                if step.expect:
                                    check = check_expectation(step.expect, before, after)
                                    result["checks"].append({"step": index, "label": step.label, **check})
                                    entry["check"] = check
                                if step.capture or step.expect or index == len(scenario.steps) - 1:
                                    entry["screenshot"] = await capture(step.label, final=index == len(scenario.steps) - 1)
                                before = after
                            except (ValueError, TimeoutError) as error:
                                entry["error"] = str(error)
                                result["errors"].append(str(error))
                                await capture("操作失败：" + step.label, final=True)
                                break
                        result["errors"].extend(cdp.errors[:30])
                        result["blocked_requests"] = cdp.blocked[:20]
                        result["ok"] = (not result["errors"] and len(result["steps"]) == len(scenario.steps)
                                        and all(c["passed"] for c in result["checks"]))
                    finally:
                        with contextlib.suppress(Exception):
                            await cdp.send("Browser.close", session=False)
                        await cdp.close()
        except (ValueError, OSError, TimeoutError) as error:
            result["errors"].append(str(error) or "试玩超时")
        finally:
            if process and process.returncode is None:
                try:
                    await asyncio.wait_for(process.wait(), 3)
                except TimeoutError:
                    _kill_tree(process.pid)
                    await process.wait()
    return result


async def probe_document(browser: str, url: str, seconds: float = 6) -> tuple[str, str]:
    """Load one page in a throwaway headless browser; return (DOM HTML, diagnostics).

    Used when the dump-dom probe cannot see the page: a handed-off browser does not
    inherit the caller's stdout, so the DOM has to be read over CDP instead.
    """
    with tempfile.TemporaryDirectory(prefix="ruojing-probe-", ignore_cleanup_errors=True) as folder:
        profile = Path(folder)
        log = profile / "browser.log"
        process = None
        html, details = "", ""
        try:
            with log.open("wb") as browser_log:
                process = await asyncio.create_subprocess_exec(
                    *_launch_args(browser, folder, tuple(PROBE_ARGS)), stdout=asyncio.subprocess.DEVNULL,
                    stderr=browser_log, **_spawn_options())
                async with asyncio.timeout(seconds + 60):
                    lines = await _debug_port(profile, process, browser, log)
                    parts = urlsplit(url)
                    async with connect(f"ws://127.0.0.1:{int(lines[0])}{lines[1]}", max_size=16_000_000, proxy=None) as socket:
                        cdp = CDP(socket)
                        cdp.origin = f"{parts.scheme}://{parts.netloc}"
                        try:
                            target = await cdp.send("Target.createTarget", {"url": "about:blank"}, session=False)
                            session = await cdp.send("Target.attachToTarget",
                                                     {"targetId": target["targetId"], "flatten": True}, session=False)
                            cdp.session = session["sessionId"]
                            for domain in ("Page", "Runtime", "Network"):
                                await cdp.send(domain + ".enable")
                            await cdp.send("Page.navigate", {"url": url})
                            for _ in range(max(10, int(seconds * 10))):
                                if await cdp.evaluate("document.readyState") == "complete":
                                    break
                                await asyncio.sleep(0.1)
                            else:
                                raise ValueError("页面未能完成加载")
                            await asyncio.sleep(0.25)
                            html = await cdp.evaluate("document.documentElement.outerHTML") or ""
                            details = "\n".join(cdp.errors[:80])
                        finally:
                            with contextlib.suppress(Exception):
                                await cdp.send("Browser.close", session=False)
                            await cdp.close()
        finally:
            if process and process.returncode is None:
                try:
                    await asyncio.wait_for(process.wait(), 3)
                except TimeoutError:
                    _kill_tree(process.pid)
                    await process.wait()
        return html, details
