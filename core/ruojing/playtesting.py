"""Bounded, reproducible Web play sessions on an isolated, read-only game origin.

Uses the installed Chromium browser and CDP; no arbitrary model-authored JavaScript,
shell commands, public navigation or access to the creator API is exposed.
"""
import asyncio
import base64
import contextlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from .preview import EDIT_ASSETS, game_content_type
from .round_outcome import ending as round_ending
from .production_audio import trial_issue
from .playtest_audio import _infer_audio_route, _rearm_gap, audio_recheck, verified_custom_play_frame
from .playtest_probes import (
    CONTROL_ANIMATING, CONTROL_STATUS, FIND_MUTE_SELECTOR, MODEL_OBSERVE, OBSERVE, SELF_TESTS,
    SHORT_LINE, UI_TYPE, _LAB_OBSERVE, _narrow_layout,
)
# Keep the scenario types and assertion helpers available through the original runner API.
from .playtest_scenarios import (
    CORE_AREAS, DEVICE_INPUTS, HOLD_LEAD_MS, KEYS, LAB_CLOCK, MANUAL_AUDIO, MAX_INPUT_STEP_MS,
    POST_STEP_MS, SHIFT, SHIFTED_DIGITS, Area, AudioCheck, Expectation, PlayAssertion, PlayScenario,
    PlayStep, RecordOptions, ReplayScenario, ReplayStep, VisualSetup, _state_value, check_expectation,
    confirmed_event_count, expectation_holds, is_controlled_visual, planned_captures, scenario_key,
    timed_feedback_frame,
)
from .playtest_source import key_sources
from .process_env import child_environment
from .sandbox import kill_tree, start_process, stop_job
from .slide_evidence import capture_board, settle_slide, slide_frames
from .storage import content_revision, safe_join
from .playtest_diagnostics import FRAMING_PROBE, PerformanceProbe, tracked_profile
from .mind_motion import capture_tail, idle_window
from .game_capture import blank_canvas, burst_pixel_changes, compose_burst, confirm_layered_assets
from .visual_temporal import TemporalRecorder


@contextlib.contextmanager
def game_server(root: Path, *, only_file: str | None = None, allowed_files=None, dependency_trace=None, file_hashes=None):
    """Only serves ordinary game files; no directory listings, mutation or backend routes."""
    root = root.resolve()
    only_path = safe_join(root, only_file) if only_file is not None else None
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            try:
                relative = unquote(urlsplit(self.path).path).lstrip("/") or "index.html"
                if allowed_files is not None and relative not in allowed_files:
                    raise ValueError("not part of the published build")
                if any(part.startswith(".") for part in Path(relative).parts):
                    raise ValueError("hidden path")
                path = safe_join(root, relative)
                if only_path is not None and path != only_path:
                    raise ValueError("not part of the standalone artifact")
                lexical = root / relative.replace("\\", "/")
                for part in (lexical, *lexical.parents):
                    if part == root:
                        break
                    if part.is_symlink():
                        raise ValueError("linked path")
                if not path.is_file():
                    raise ValueError("not a file")
                data = path.read_bytes()
                if file_hashes is not None and content_revision(data) != file_hashes.get(relative, {}).get("hash"):
                    raise ValueError("文件与本次试玩快照不符")
                if dependency_trace is not None:
                    dependency_trace.served(path.relative_to(root).as_posix(), data)
            except (ValueError, OSError):
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", game_content_type(path))
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            # GLTFLoader fetches embedded GLB textures through blob: URLs; blob:/data: stay in-page.
            self.send_header("Content-Security-Policy", "sandbox allow-scripts allow-same-origin; default-src 'self' data: blob:; script-src 'self' 'unsafe-inline'; "
                             "style-src 'self' 'unsafe-inline'; connect-src 'self' blob: data:; object-src 'none'; "
                             "frame-src 'none'; worker-src 'none'; base-uri 'none'; form-action 'none'")
            self.end_headers()
            with contextlib.suppress(OSError):
                self.wfile.write(data)

        def do_PUT(self):
            raw_length = self.headers.get("Content-Length", "0")
            if raw_length.isdecimal() and int(raw_length) <= 1_048_576:
                self.rfile.read(int(raw_length))
            self.send_error(501)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    # Each replay closes its own server. Avoid waiting up to 500 ms per page at shutdown.
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .05}, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


class BrowserProtocolError(ValueError):
    """The browser transport could not carry out an oracle command."""


class CDP:
    # Software WebGL can stall the first frame while compiling shaders.
    # The enclosing scenario deadline still bounds the entire replay.
    PAGE_TIMEOUTS = {"Page.navigate": 60, "Page.captureScreenshot": 60}
    # SwiftShader can delay the first user input just as much as a state read.
    # Only standalone replays get this allowance. Never dispatch an input twice.
    REPLAY_TIMEOUTS = {"Runtime.evaluate": 30, "Input.dispatchTouchEvent": 30,
                       "Input.dispatchMouseEvent": 30, "Input.dispatchKeyEvent": 30}

    def __init__(self, socket, dependency_trace=None):
        self.socket = socket
        self.dependency_trace = dependency_trace
        self.timeouts = self.PAGE_TIMEOUTS.copy()
        self.sequence = 0
        self.pending = {}
        self.errors = []
        self.console_logs = deque(maxlen=50)
        self.started = time.monotonic()
        self.blocked = []
        self.origin = ""
        self.session = None
        self.main_loader = None
        self.screencast_frame = None
        self.reader = asyncio.create_task(self._read())

    async def send(self, method, params=None, *, session=True):
        self.sequence += 1
        number = self.sequence
        future = asyncio.get_running_loop().create_future()
        self.pending[number] = future
        message = {"id": number, "method": method, "params": params or {}}
        if session and self.session:
            message["sessionId"] = self.session
        timeout = self.timeouts.get(method, 10)
        try:
            await self.socket.send(json.dumps(message))
            return await asyncio.wait_for(future, timeout)
        except TimeoutError as error:
            raise BrowserProtocolError(f"{method}：浏览器操作超时（{timeout} 秒）") from error
        except (ValueError, WebSocketException, OSError) as error:
            raise BrowserProtocolError(f"{method}：{str(error) or type(error).__name__}") from error
        finally:
            self.pending.pop(number, None)

    async def _read(self):
        failure = "试玩浏览器连接中断"
        try:
            async for raw in self.socket:
                message = json.loads(raw)
                if self.dependency_trace is not None and message.get("method") in {
                        "Network.requestWillBeSent", "Network.responseReceived"}:
                    try:
                        self.dependency_trace.network(self.origin, message["method"], message["params"])
                    except (AttributeError, KeyError, TypeError, ValueError):
                        self.dependency_trace.issues.add("浏览器网络记录不完整")
                if "id" in message:
                    future = self.pending.get(message["id"])
                    if future and not future.done():
                        if "error" in message:
                            future.set_exception(ValueError(message["error"].get("message", "浏览器操作失败")))
                        else:
                            future.set_result(message.get("result", {}))
                elif message.get("method") == "Page.frameNavigated" and message.get("sessionId") == self.session:
                    frame = message["params"]["frame"]
                    if not frame.get("parentId"):
                        self.main_loader = frame.get("loaderId")
                elif message.get("method") == "Page.screencastFrame" and message.get("sessionId") == self.session:
                    params = message["params"]
                    self.sequence += 1
                    await self.socket.send(json.dumps({"id": self.sequence, "sessionId": self.session,
                        "method": "Page.screencastFrameAck", "params": {"sessionId": params["sessionId"]}}))
                    if self.screencast_frame is not None:
                        self.screencast_frame(params["data"])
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
                elif message.get("method") == "Runtime.consoleAPICalled":
                    params = message["params"]
                    text = " ".join(str(x.get("value", x.get("unserializableValue", x.get("description", ""))))
                                    for x in params.get("args", []))[:1500]
                    self.console_logs.append({"level": params["type"], "text": text[:500],
                                              "elapsed_ms": round((time.monotonic() - self.started) * 1000)})
                    # Keep the most recent diagnostics within both count and text budgets.
                    while sum(len(entry["text"]) for entry in self.console_logs) > 8000:
                        self.console_logs.popleft()
                    if params["type"] == "error" and len(self.errors) < 30:
                        self.errors.append(text)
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

    async def evaluate(self, expression, *, await_promise=False):
        params = {"expression": expression, "returnByValue": True}
        if await_promise:
            params["awaitPromise"] = True
        result = await self.send("Runtime.evaluate", params)
        if details := result.get("exceptionDetails"):
            message = details.get("exception", {}).get("description") or details.get("text") or "脚本异常"
            raise ValueError("页面观测失败：" + message[:1500])
        return result.get("result", {}).get("value")

    async def close(self):
        self.reader.cancel()
        await asyncio.gather(self.reader, return_exceptions=True)


def gameplay_checks(entry):
    return [check for check in entry.get("checks", []) if check.get("source") != "self_test"]


def long_task_issue(report):
    metrics = report.get("performance") or {}
    longest = metrics.get("max_long_task_ms") or 0
    if longest < 200:
        return ""
    index = metrics.get("max_long_task_step")
    steps = report.get("steps", [])
    detail = f"试玩主线程最长任务 {longest:g} ms，达到 200 ms 门槛"
    if type(index) is int and 0 <= index < len(steps):
        label = steps[index].get("action", {}).get("label", "")
        detail += f"（步骤 {index}「{label}」）"
    if forced := metrics.get("max_long_task_forced_layout_ms"):
        detail += f"，其中单次脚本的强制样式与布局耗时 {forced:g} ms"
    if audio := metrics.get("max_long_task_audio_context_ms"):
        detail += f"，合成器记录 AudioContext 创建耗时 {audio:g} ms"
        if audio >= longest / 2:
            detail += "。可在资源加载时 await audio.prepare()，仍由玩家手势启动声音；同时复测加载耗时和首个操作"
    return detail


CONTROL_SETTLE_SECONDS = 1.0


async def settle_controls(cdp, *, sample_by=None):
    """Wait for finite UI transitions. A scheduled observation can interrupt the wait."""
    deadline = time.perf_counter() + CONTROL_SETTLE_SECONDS
    while await cdp.evaluate(CONTROL_ANIMATING):
        now = time.perf_counter()
        if now >= deadline:
            return False
        if sample_by is not None and now >= sample_by:
            return None
        await asyncio.sleep(.05 if sample_by is None else min(.05, sample_by - now))
    return True


def key_event(kind: str, name: str, shift: bool) -> dict:
    """shift：派发时 Shift 是否已被按住。Shift 自身按下时带修饰位，松开后不带，与真实键盘一致。"""
    key, code = KEYS[name]
    if shift and name != SHIFT:
        key = SHIFTED_DIGITS.get(key, key.upper() if len(key) == 1 else key)
    event = {"type": kind, "key": key, "code": name, "windowsVirtualKeyCode": code, "nativeVirtualKeyCode": code}
    if name == "Enter" and kind == "keyDown":
        # Chromium needs the carriage return to activate a focused native
        # button. Dispatch it with keyDown so preventDefault still cancels it.
        event["text"] = "\r"
    if shift or name == SHIFT and kind == "keyDown":
        event["modifiers"] = 8
    if name == SHIFT:
        event["location"] = 1
    return event


class _InputTimeline:
    """One monotonic clock per browser page. Dispatch times are not game response times."""
    origin = None
    observation_lead = .075

    def sample_deadline(self, steps, index):
        # Keep the usual observation and target checks before the next timed press.
        # An in-progress button transition must not move that press to a later window.
        if self.origin is not None and steps[index].at_ms is not None and index + 1 < len(steps):
            target = steps[index + 1].at_ms
            if target is not None:
                return self.origin + target / 1000 - self.observation_lead

    async def wait(self, target_ms, lead=0):
        if target_ms:
            deadline = self.origin + target_ms / 1000 - lead
            # The event loop can wake up one clock tick early on Windows.
            while (delay := deadline - time.perf_counter()) > .0001:
                await asyncio.sleep(delay)

    async def dispatch(self, entry):
        target = entry["action"]["at_ms"]
        await self.wait(target)
        now = time.perf_counter()
        if target == 0:
            self.origin = now
        actual = round((now - self.origin) * 1000)
        entry["dispatch"] = dict(target_ms=target, actual_ms=actual, late_ms=actual - target)


class _LabClock:
    """Advance only game time. CDP, loading, control checks and watchdogs stay on wall time."""

    def __init__(self, cdp):
        self.cdp = cdp
        self.now = 0

    async def install(self):
        source = (EDIT_ASSETS / "timeline.js").read_text("utf-8")
        await self.cdp.send("Page.addScriptToEvaluateOnNewDocument", {"source": (
            "if (self === top) {\n" + source + """
            const advance = window.__ruojingTimeline({clockOnly: true});
            delete window.__ruojingTimeline;
            Object.defineProperty(window, '__rjAdvanceLabClock', {value: advance});
        }""")})

    async def sleep(self, seconds):
        end = self.now + round(seconds * 1000)
        # Keep individual CDP calls bounded even with software WebGL rendering.
        while self.now < end:
            target = min(end, self.now + 100)
            tick = await self.cdp.evaluate(f"window.__rjAdvanceLabClock({target})", await_promise=True)
            if tick != {"at": target, "frames": target * 60 // 1000}:
                raise ValueError("虚拟时钟未能按 60 Hz 推进。")
            self.now = target


async def perform(cdp: CDP, step: PlayStep, *, on_input=None, trace=None, before_dispatch=None, observer_trace=None,
                  clock=None):
    sleep = clock.sleep if clock else asyncio.sleep
    held = []
    try:
        for index, name in enumerate(step.hold):
            held.append((name, SHIFT in step.hold[:index]))
            await cdp.send("Input.dispatchKeyEvent", key_event("keyDown", name, held[-1][1]))
        if held:
            await sleep(HOLD_LEAD_MS / 1000)
        blocked = await _act(cdp, step, SHIFT in step.hold, on_input, trace, before_dispatch, observer_trace,
                             sleep=sleep)
    finally:
        # 无论本步成功与否都松开，不能把按住的键留给后面的步骤。
        for name, shift in reversed(held):
            await cdp.send("Input.dispatchKeyEvent", key_event("keyUp", name, shift))
    await sleep(POST_STEP_MS / 1000)
    return blocked


async def _burst_input(cdp, step, capture, **options):
    """Request the first sample on dispatch, without waiting for the screenshot to release the input."""
    first = None

    def start_capture():
        nonlocal first
        first = asyncio.create_task(capture())

    try:
        blocked = await perform(cdp, step, on_input=start_capture, **options)
        return blocked, await first if first is not None else None
    except BaseException:
        if first is not None:
            first.cancel()
            await asyncio.gather(first, return_exceptions=True)
        raise


async def _act(cdp: CDP, step: PlayStep, shift: bool, on_input=None, trace=None, before_dispatch=None,
               observer_trace=None, *, key_delay=None, sleep=None):
    sleep = sleep or asyncio.sleep

    async def input_delay(delay=None):
        if on_input is not None:
            on_input()
        await (delay or sleep)(step.duration_ms / 1000)

    if step.action == "key":
        if before_dispatch:
            await before_dispatch()
        await cdp.send("Input.dispatchKeyEvent", key_event("keyDown", step.key, shift))
        try:
            await input_delay(key_delay)
        finally:
            await cdp.send("Input.dispatchKeyEvent", key_event("keyUp", step.key, shift))
    elif step.action in {"click", "touch"}:
        x, y = step.x, step.y
        if step.selector:
            expression = ("(() => {const es=[...document.querySelectorAll(" + json.dumps(step.selector) + ")];"
                "if(!es.length) return {error:'选择器未命中任何目标'};"
                "const states=es.map(" + CONTROL_STATUS + "), active=states.filter(s=>s.interactable);"
                "const index=" + json.dumps(step.selector_index) + ";"
                "if(index!==null) return active[index] || {error:'selector_index 超出可交互匹配范围',interactable:active.length};"
                "if(active.length===1) return active[0]; if(states.length===1) return states[0];"
                "return {error:'选择器需要唯一命中可交互目标',matches:states.length,interactable:active.length};})()")
            deadline = asyncio.get_running_loop().time() + CONTROL_SETTLE_SECONDS
            while True:
                position = await cdp.evaluate(expression)
                if position.get("interactable") is True:
                    break
                # Do not guess among available targets or hide an invalid index.
                if (position.get("error") and position.get("interactable", 0) > 0
                        or step.allow_blocked and not position.get("error")
                        or asyncio.get_running_loop().time() >= deadline):
                    break
                await asyncio.sleep(0.05)
            if position.get("error"):
                raise ValueError(json.dumps(position, ensure_ascii=False))
            if not position["interactable"]:
                if step.allow_blocked:
                    await sleep(step.duration_ms / 1000)
                    return position
                raise ValueError("目标不可交互（检查可见性、透明度、禁用状态与点击命中）：" +
                                 json.dumps(position, ensure_ascii=False))
            x, y = position["x"] + position["width"] / 2, position["y"] + position["height"] / 2
        viewport = await cdp.evaluate("({width:innerWidth,height:innerHeight})")
        if not (0 <= x < viewport["width"] and 0 <= y < viewport["height"]):
            raise ValueError("操作坐标超出当前视口")
        if trace is not None:
            trace["input_point"] = [x, y]
        if observer_trace is not None and step.selector and position.get("tag") == "button":
            # Evaluator only. Coordinates refer to the CSS viewport at dispatch.
            observer_trace["input_point"] = [x, y]
            observer_trace["input_button"] = [position["x"] * 1000 / viewport["width"],
                                               position["y"] * 1000 / viewport["height"],
                                               (position["x"] + position["width"]) * 1000 / viewport["width"],
                                               (position["y"] + position["height"]) * 1000 / viewport["height"]]
        if before_dispatch:
            await before_dispatch()
        if step.action == "touch":
            await cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
            try:
                if step.end_x is not None and step.end_y is not None:
                    if not (0 <= step.end_x < viewport["width"] and 0 <= step.end_y < viewport["height"]):
                        raise ValueError("触摸结束坐标超出当前视口")
                    await cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": step.end_x, "y": step.end_y}]})
                await input_delay()
            finally:
                await cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        else:
            mouse = {"x": x, "y": y, "button": step.button, "clickCount": 1, **({"modifiers": 8} if shift else {})}
            if step.button == "right":
                # 右键多用于格挡、瞄准这类按住的操作，所以按住整个时长再松开。
                await cdp.send("Input.dispatchMouseEvent", {"type": "mousePressed", "buttons": 2, **mouse})
                try:
                    await input_delay()
                finally:
                    await cdp.send("Input.dispatchMouseEvent", {"type": "mouseReleased", **mouse})
            else:
                await cdp.send("Input.dispatchMouseEvent", {"type": "mousePressed", **mouse})
                await cdp.send("Input.dispatchMouseEvent", {"type": "mouseReleased", **mouse})
                await input_delay()
    elif isinstance(step, ReplayStep) and step.wait_for_state:
        # A software renderer may advance the simulation more slowly than wall
        # time. Observe the real state, then let the normal post-step check verify it.
        actual = None
        try:
            async with asyncio.timeout(step.duration_ms / 1000):
                while True:
                    check = check_expectation(step.expect, {}, await cdp.evaluate(OBSERVE))
                    if check["passed"]:
                        break
                    actual = check["actual"]
                    await sleep(0.25)
        except TimeoutError as error:
            raise ValueError(f"等待状态超时：{step.expect.path} 期望 {step.expect.value!r}，实际 {actual!r}") from error
    elif step.action == "wait":
        await sleep(step.duration_ms / 1000)


# Chromium 在 Windows 上可能把真正的浏览器进程移交给一个脱离父进程的新进程：
# 启动器随即以退出码 0 结束，既不继承 stderr 也不发布调试端口，端口稍后才由
# 被移交的进程写出。因此“启动器已退出”不能直接判为启动失败。
BROWSER_START_TIMEOUT = 15
BROWSER_EXIT_GRACE = 10
SCENARIO_TIMEOUT_SECONDS = 90
BROWSER_ARGS = ["--headless=new", "--remote-debugging-port=0", "--no-first-run", "--no-default-browser-check",
                "--disable-background-networking", "--disable-component-update", "--disable-extensions",
                "--no-proxy-server", "--disable-sync", "--enable-logging=stderr", "--v=0", "about:blank"]
PROBE_ARGS = ["--disable-gpu", "--use-angle=swiftshader", "--enable-unsafe-swiftshader",
              "--autoplay-policy=no-user-gesture-required"]


async def _capture_still(cdp, png, replay_timeout=None):
    if replay_timeout is None:
        return await cdp.send("Page.captureScreenshot", png)
    # Standalone routes take up to eight stills. Charge the actual WebGL readback
    # time to the bounded screenshot command, not to the scripted gameplay.
    loop = asyncio.get_running_loop()
    started = loop.time()
    deadline = replay_timeout.when()
    limit = cdp.timeouts["Page.captureScreenshot"]
    replay_timeout.reschedule(deadline + limit)
    try:
        return await cdp.send("Page.captureScreenshot", png)
    finally:
        if not replay_timeout.expired():
            replay_timeout.reschedule(deadline + min(limit, loop.time() - started))


def _launch_args(browser: str, profile: str, extra: tuple[str, ...] = ()) -> list[str]:
    return [browser, *extra, f"--user-data-dir={profile}", *BROWSER_ARGS]


def _spawn_options() -> dict:
    if os.name == "nt":
        return {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


async def _stop_browser(process):
    if process is None:
        return
    try:
        if process.returncode is None:
            try:
                await asyncio.wait_for(process.wait(), 3)
            except TimeoutError:
                await kill_tree(process)
                await process.wait()
    finally:
        await stop_job(process)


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
                      f"移交后的浏览器在 {loop.time() - exited_at:.1f}s 后发布调试端口", file=sys.stderr, flush=True)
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


def _timed_outcome(page):
    # Keep asserted values and discrete outcomes. Clocks and animation progress
    # can legitimately differ between the two pages.
    checks = [{key: check.get(key) for key in ("step", "path", "source", "actual", "passed")}
              for check in page["checks"]]
    states = []
    for row in page["steps"]:
        state = row.get("observation", {}).get("state")
        states.append({k: state[k] for k in ("phase", "score", "hits", "misses", "combo", "best", "ending", "result")
                       if isinstance(state, dict) and k in state and type(state[k]) in (bool, int, float, str)})
    return dict(checks=checks, states=states, actions=page.get("input_actions", []))


def _timed_contacts(page):
    contacts = {}
    for index, row in enumerate(page["steps"]):
        if isinstance(received := row.get("input_state"), dict):
            # A retry one frame after landing may have the same final phase.
            # Compare the contact at keydown, not absolute animation clocks.
            at_input = {k: received[k] for k in ("grounded", "isGrounded", "onGround", "on_ground",
                                                "phase", "status", "screen", "justLanded") if k in received}
            landed = received.get("lastLandingFrame", received.get("landedFrame"))
            if type(landed) is int and type(received.get("frame")) is int:
                at_input["landing_frame"] = received["frame"] == landed >= 0
            contacts[str(index)] = at_input
    return contacts


def _timed_assertion_failed(page):
    """Use the reserved capture page only for an on-time, observed input failure."""
    from .playtest_evidence import LATE_MS

    if (page["ok"] or page.get("errors") or page.get("blocked_inputs") or page.get("blocked_requests")
            or page.get("nonfinite_state")):
        return False
    failed = {check.get("step") for check in page["checks"] if not check.get("passed")}
    on_time = {t["step"] for t in page.get("input_timing", ()) if 0 <= t.get("late_ms", LATE_MS) < LATE_MS
               and t.get("actual_ms") is not None}
    return bool(failed) and failed <= on_time


def _join_timed_pages(inputs, frames):
    first, second = _timed_outcome(inputs), _timed_outcome(frames)
    consistent = frames["ok"] if inputs["ok"] else _timed_assertion_failed(inputs) and _timed_assertion_failed(frames)
    same_outcome = bool(consistent and not frames.get("blocked_inputs") and not frames.get("blocked_requests")
                        and scenario_key(first) == scenario_key(second))
    aligned = same_outcome and scenario_key(_timed_contacts(inputs)) == scenario_key(_timed_contacts(frames))
    inputs["browser_runs"] = 2
    inputs["capture_trial"] = dict(aligned=aligned, input_timing=frames.get("input_timing", []),
                                   outcome=second, errors=frames["errors"],
                                   blocked=bool(frames.get("blocked_inputs") or frames.get("blocked_requests")))
    if not aligned:
        if not inputs["ok"]:
            # The first failure remains actionable without a corroborating frame.
            return
        if same_outcome:
            inputs["capture_trial"]["contact_mismatch"] = True
        mismatches = [i for i, (a, b) in enumerate(zip(first["states"], second["states"]))
                      if "observation" in frames["steps"][i] and scenario_key(a) != scenario_key(b)]
        mismatches.extend(b["step"] for a, b in zip(first["checks"], second["checks"])
                          if type(b["step"]) is int and scenario_key(a) != scenario_key(b))
        inputs["capture_trial"]["first_difference"] = min(mismatches, default=None)
        if frames["errors"]:
            # _run_page appends the step before dispatch. A connection loss
            # can leave one final step without an observation.
            observed = len(second["states"])
            if observed and "observation" not in frames["steps"][-1]:
                observed -= 1
            actual = dict(second, states=second["states"][:observed])
            prefix = {key: first[key][:len(items)] for key, items in actual.items()}
            inputs["capture_trial"]["matching_prefix"] = (
                all("observation" in step for step in frames["steps"][:observed])
                and scenario_key(actual) == scenario_key(prefix))
        inputs["ok"] = False
        inputs["errors"].append("定时玩法与截图复测结果不一致，未合并截图。请核对取证延迟和两次断言。")
        return
    inputs["screenshots"] = frames["screenshots"]
    for key in ("burst", "narrow_layout", "warnings"):
        if key in frames:
            inputs[key] = frames[key]
    for step, frame in zip(inputs["steps"], frames["steps"], strict=True):
        if frame.get("screenshot"):
            step["screenshot"] = frame["screenshot"]


async def run_scenario(browser: str, game_dir: Path, output: Path, scenario: PlayScenario, *,
                       production=False, require_performance=True, require_audio: bool | None = None,
                       extra_pages=2, split_timing=True, **options) -> dict:
    eligible = (production and scenario.entry == "index.html" and not scenario.standalone and not scenario.visual_setup
                and not options.get("first_screen_only") and options.get("recording") is None)
    split = eligible and split_timing and scenario.timed_capture() and options.get("capture_frames", True)
    if split and scenario.seed is None:
        scenario = scenario.model_copy(update={"seed": 123})
    audio_plan = scenario.audio_route() if eligible and require_audio is not False and scenario.auto_audio() else None
    if split:
        if extra_pages < 1 + int(bool(audio_plan)):
            raise ValueError("定时玩法验证和截图取证需分别预留页面")
        extra_pages -= 1
    if audio_plan and extra_pages < 1:
        raise ValueError("音频复测需要一次额外试玩额度")
    # Catalog/standalone replays without a production policy only run configured trials.
    discover = (scenario.audio_core_indices() if eligible and require_audio is True and scenario.audio_check is None
                and not scenario.has_manual_audio() else ())
    peak = next((i for i, s in enumerate(scenario.steps) if s.purpose == "peak"), None)
    performance = eligible and require_performance and peak is not None
    hashes = None
    if split or audio_plan or performance or (discover and extra_pages > 0):
        from .playtest_assets import source_manifest
        hashes = await asyncio.to_thread(source_manifest, game_dir)
    if split:
        inputs = scenario.model_copy(update={"record": None})
        result = await _run_page(browser, game_dir, output / "input-check", inputs, production=True,
                                 require_performance=require_performance, file_hashes=hashes, detect_mute_at=discover,
                                 **{**options, "capture_frames": False, "narrow_layout": False})
        capture_failure = options.get("trace_controls") and _timed_assertion_failed(result)
        if (result["ok"] or capture_failure) and not result.get("blocked_inputs") and not result.get("blocked_requests"):
            frames = await _run_page(browser, game_dir, output, scenario, production=True,
                                     require_performance=False, file_hashes=hashes, **options)
            _join_timed_pages(result, frames)
            if "recording" in frames and result["ok"]:
                result["recording"] = frames["recording"]
        else:
            result["ok"] = False
    else:
        result = await _run_page(browser, game_dir, output, scenario, production=production,
                                 require_performance=require_performance, file_hashes=hashes, detect_mute_at=discover, **options)
    if not result["ok"]:
        return result
    if discover:
        audio_plan, issue = _infer_audio_route(scenario, result["steps"], discover, extra_pages)
        if issue:
            result["audio_check_skipped"] = issue

    async def replay(name, route, **settings):
        nonlocal extra_pages
        extra_pages -= 1
        result["browser_runs"] = result.get("browser_runs", 1) + 1
        start = time.monotonic()
        page = await _run_page(browser, game_dir, output / name, route, production=True, file_hashes=hashes,
                               allowed_files=options.get("allowed_files"), initial_storage=options.get("initial_storage"),
                               reload_before=options.get("reload_before"), source_locations=False,
                               capture_frames=False, require_performance=False, **settings)
        page["elapsed_ms"] = round((time.monotonic() - start) * 1000)
        return page

    if audio_plan:
        index, route = audio_plan
        page = await replay("audio-check", route)
        steps = [{k: s[k] for k in ("index", "action", "runtime", "check", "blocked_input", "error", "dispatch") if k in s}
                 for s in page["steps"]]
        main_check = result["steps"][index].get("check") or {}
        issue = trial_issue(steps, main_check, page)
        if (issue and issue["reason"] == "input_unconfirmed" and scenario.audio_check
                and (gap := _rearm_gap(scenario, result["steps"], index, steps))):
            target = gap["input"].get("selector") or gap["input"]["key"]
            issue["rearm_gap"] = gap
            issue["detail"] = (f"与已通过的主路相比，重开前少一次输入。若要复走主路，请在 audio_check.rearm_steps"
                               f"[{gap['before_rearm_step']}] 前补主路第 {gap['source_step']} 步 {target!r}"
                               "（下标从 0 开始），核对等待时间后重测静音和恢复。" + issue["detail"])
        result["audio_trial"] = dict(source_step=index, mode="detected" if discover else "configured",
                                     device=scenario.device, elapsed_ms=page["elapsed_ms"],
                                     ok=issue is None, steps=steps, errors=page["errors"], issue=issue)
        if "input_timing" in page:
            result["audio_trial"]["input_timing"] = page["input_timing"]
        if discover and scenario.steps[index].at_ms is None:
            count = sum(step.purpose is None for step in route.steps[index:])
            if count:
                result["audio_trial"]["rearm_source_steps"] = list(range(index + 1, index + count + 1))
    metrics = result.get("performance", {})
    if (performance and extra_pages > 0 and metrics.get("available") and
            not metrics.get("frames", {}).get("sufficient_sample")):
        prefix = [s.model_copy(update=dict(capture=False, burst=False)) for s in scenario.steps[:peak + 1]]
        route = scenario.trial_scenario(prefix)
        used_steps = len(scenario.steps) + (len(audio_plan[1].steps) if audio_plan else 0)
        used_ms = scenario.step_budget_ms() + (audio_plan[1].step_budget_ms() if audio_plan else 0)
        budget = scenario.max_step_ms - used_ms - route.step_budget_ms()
        if budget > 0 and used_steps + len(route.steps) <= (64 if isinstance(scenario, ReplayScenario) else 40):
            page = await replay("peak-sample", route, peak_budget_ms=budget)
            result["performance_trial"] = dict(source_step=peak, ok=page["ok"], errors=page["errors"],
                                               elapsed_ms=page["elapsed_ms"], performance=page.get("performance", {}))
    return result


async def _run_page(browser: str, game_dir: Path, output: Path, scenario: PlayScenario, *,
                       allowed_files=None, first_screen_only=False, production=False, dependency_trace=None,
                       recording=None, initial_storage: dict[str, str] | None = None,
                       reload_before: str | None = None, source_locations: bool = True,
                       require_performance: bool = True, file_hashes=None, capture_frames=True, peak_budget_ms=0,
                       detect_mute_at=(), slide_choice=False, stop_at_ending=False, strategy_move=None,
                       teaching_window=None, probe_goals=None, narrow_layout=False, measure_text_wrap=False,
                       mind_loop=None, mind_motion=False, player_observer=False, trace_controls=False,
                       measure_peak_only=False, boundary_probe=None, lab_timing=False, lab_virtual_clock=False) -> dict:
    steps = scenario.steps
    if lab_virtual_clock and (not lab_timing or production or scenario.seed is None or scenario.record
                              or scenario.visual_setup or scenario.audio_check or scenario.standalone
                              or recording is not None or reload_before is not None or first_screen_only
                              or any(s.at_ms is not None or s.burst or s.expect or s.allow_blocked for s in steps)):
        raise ValueError("虚拟时钟仅用于固定种子、非定时的自主探索预演。")
    if boundary_probe is not None and (production or capture_frames or any(s.at_ms is not None for s in steps)):
        raise ValueError("边界对照只用于独立的非定时诊断页面。")
    peak_step = next((i for i, s in enumerate(steps) if s.purpose == "peak"), None) if measure_peak_only else None
    slide_indices = slide_frames(steps) if slide_choice else set()
    if strategy_move is not None:
        slide_indices.update((strategy_move - 1, strategy_move))
    entry = safe_join(game_dir, scenario.entry).relative_to(game_dir.resolve()).as_posix()
    output.mkdir(parents=True, exist_ok=True)
    result = {"name": scenario.name, "device": scenario.device, "entry": entry, "standalone": scenario.standalone,
              "ok": False, "evaluated": False, "steps": [], "checks": [],
              "screenshots": [], "errors": [], "blocked_requests": [], "input_actions": [], "console_logs": []}
    process = None
    with tracked_profile(result) as profile, game_server(game_dir, only_file=entry if scenario.standalone else None,
            allowed_files=allowed_files, dependency_trace=dependency_trace, file_hashes=file_hashes) as origin, (output / "browser.log").open("wb") as browser_log:
        try:
            process = await start_process(
                *_launch_args(browser, profile, tuple(PROBE_ARGS)), stdout=asyncio.subprocess.DEVNULL, stderr=browser_log,
                env=child_environment(), keep_descendants=True, **_spawn_options())
            timeout = SCENARIO_TIMEOUT_SECONDS
            if isinstance(scenario, ReplayScenario):
                # Budget separately for WebGL startup, input/observation round trips and scripted waits.
                # The clock starts before navigation, including the initial scene at full quality.
                timeout += 2 * SCENARIO_TIMEOUT_SECONDS + scenario.step_budget_ms() / 1000
            # Edge may hand off to another process before it exposes a tab. Bound the
            # launcher and CDP setup separately from the game loading and input budget.
            lines = await _debug_port(Path(profile), process, browser, output / "browser.log")
            async with asyncio.timeout(BROWSER_START_TIMEOUT) as scenario_timeout:
                # PNG is already compressed. Recompressing its base64 representation
                # on loopback can delay subsequent input dispatch by a whole beat.
                async with connect(f"ws://127.0.0.1:{int(lines[0])}{lines[1]}", max_size=16_000_000,
                                   proxy=None, compression=None) as socket:
                    cdp = CDP(socket, dependency_trace)
                    if isinstance(scenario, ReplayScenario):
                        cdp.timeouts.update(CDP.REPLAY_TIMEOUTS)
                    cdp.origin = origin
                    performance = PerformanceProbe(cdp)
                    clock = _LabClock(cdp) if lab_virtual_clock else None
                    performance.measure_inputs = (lab_timing and not clock and not production and scenario.device == "desktop"
                                                  and not any(s.at_ms is not None or s.hold for s in steps))
                    temporal = None
                    motion_task = None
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
                        width, height = scenario.width or width, scenario.height or height
                        result["capture_environment"] = dict(width=width, height=height, device_scale_factor=1,
                                                             seed=scenario.seed, touch_emulation_enabled=mobile)
                        await cdp.send("Emulation.setDeviceMetricsOverride", {"width": width, "height": height,
                            "deviceScaleFactor": 1, "mobile": mobile})
                        await cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": mobile, "maxTouchPoints": 1})
                        if scenario.seed is not None:
                            await cdp.send("Page.addScriptToEvaluateOnNewDocument", {"source":
                                "(() => { let s=" + str(scenario.seed) + "; Object.defineProperty(window,'__ruojingSeed',{value:s});"
                                "Math.random=()=>{s=(Math.imul(s,1664525)+1013904223)>>>0;return s/4294967296;}; })();"})
                        if clock:
                            await clock.install()
                            result["capture_environment"]["virtual_clock"] = LAB_CLOCK
                        if production:
                            await cdp.send("Page.addScriptToEvaluateOnNewDocument", {
                                "source": Path(__file__).with_name("game_probe.js").read_text("utf-8")})
                        trace_keys = source_locations and any(s.action == "key" or s.hold for s in steps)
                        key_definitions = {}
                        if trace_keys:
                            await cdp.send("Page.addScriptToEvaluateOnNewDocument", {
                                "source": Path(__file__).with_name("key_source_probe.js").read_text("utf-8")})
                        storage_script = None
                        if initial_storage:
                            # Only fixed, trusted benchmark inputs can seed the isolated origin.
                            source = (f"if (self === top && location.origin === {json.dumps(origin)}) "
                                      f"for (const [key, value] of Object.entries({json.dumps(initial_storage)})) "
                                      "localStorage.setItem(key, value);")
                            storage_script = (await cdp.send("Page.addScriptToEvaluateOnNewDocument", {"source": source}))["identifier"]
                        if dependency_trace is not None:
                            result["capture_environment"]["dependency_trace"] = True
                            await dependency_trace.start(cdp)
                        scenario_timeout.reschedule(asyncio.get_running_loop().time() + timeout)
                        await cdp.send("Page.navigate", {"url": origin + "/" + quote(entry, safe="/")})
                        result["evaluated"] = True
                        async def wait_for_document(previous_origin=None):
                            for _ in range(100):
                                ready = await cdp.evaluate("document.readyState") == "complete"
                                if ready and await cdp.evaluate("location.origin") == origin:
                                    if previous_origin is None or await cdp.evaluate("performance.timeOrigin") != previous_origin:
                                        return
                                await asyncio.sleep(0.1)
                            raise ValueError("游戏页面未能完成加载")
                        await wait_for_document()
                        if storage_script:
                            await cdp.send("Page.removeScriptToEvaluateOnNewDocument", {"identifier": storage_script})
                        async def wait_ready():
                            for _ in range(100):
                                ready = await cdp.evaluate("document.fonts.status === 'loaded' && Array.from(document.images).every(i => i.complete && i.naturalWidth > 0) && window.__ruojingReady !== false")
                                if ready:
                                    return
                                await asyncio.sleep(0.1)
                            raise ValueError("字体、图片或项目资源尚未准备完成，不能把加载中画面当作视觉证据")
                        await wait_ready()
                        if scenario.visual_setup is not None:
                            checkpoint = {**scenario.visual_setup.model_dump(), "seed": scenario.seed}
                            result["capture_environment"]["visual_setup"] = checkpoint
                            async with asyncio.timeout(10):
                                applied = await cdp.evaluate(
                                    "(async()=>{const hook=window.__ruojingVisualCheckpoint;"
                                    "if(typeof hook!=='function') return null;"
                                    "const value=await hook.call(window," + json.dumps(checkpoint, ensure_ascii=True) + ");"
                                    "const text=JSON.stringify(value);"
                                    "return text&&text.length<=8000?JSON.parse(text):null;})()", await_promise=True)
                            if not isinstance(applied, dict) or any(type(applied.get(key)) is not type(value) or applied.get(key) != value for key, value in checkpoint.items()) or applied.get("frozen") is not True:
                                raise ValueError("项目未确认受控视觉场景、状态、镜头、时点与冻结状态，请实现 __ruojingVisualCheckpoint 后重试")
                            result["capture_environment"]["checkpoint_ack"] = {**checkpoint, "frozen": True}
                            await wait_ready()
                        started = time.monotonic()
                        await (clock.sleep if clock else asyncio.sleep)(0.1)
                        if (any(step.expect and step.expect.source in {"state", "event"} for step in scenario.steps)
                                and not await cdp.evaluate("typeof window.__ruojingInspect === 'function'")):
                            raise ValueError("场景包含 state 断言，但页面初始化后缺少可调用的 window.__ruojingInspect()。"
                                             "请在正常游戏入口提供同步、无副作用的真实状态快照；"
                                             "异步初始化时用 __ruojingReady=false/true 标记准备状态。"
                                             "只有验收目标确实对应可见 DOM 文字时，才改用 source=\"text\" 断言。")
                        if not await settle_controls(cdp):
                            result["control_settle_timeouts"] = 1
                        before = await cdp.evaluate(OBSERVE)
                        result["initial"] = before
                        observed_loader = cdp.main_loader
                        async def observe_models(step_index):
                            sample = await cdp.evaluate(MODEL_OBSERVE)
                            if sample is not None:
                                if isinstance(sample, dict):
                                    # Samples can be absent before the loader is ready. Never infer
                                    # the step from the position in the compact list.
                                    sample["step_index"] = step_index
                                result.setdefault("model_observations", []).append(sample)
                        # Optional diagnostics have their own bound and must not consume
                        # the gameplay watchdog or turn a passed scene into a timeout.
                        deadline = scenario_timeout.when()
                        sampling_started = time.monotonic()
                        scenario_timeout.reschedule(None)
                        try:
                            if not peak_budget_ms:
                                await performance.start()
                        finally:
                            scenario_timeout.reschedule(deadline + time.monotonic() - sampling_started)

                        png = {"format": "png"}
                        if any(s.at_ms for s in steps):
                            png["optimizeForSpeed"] = True
                        pending_burst = None
                        check_wrap = (narrow_layout or measure_text_wrap) and not any(s.at_ms is not None for s in steps)
                        read_scene = mind_loop and not any(s.at_ms is not None for s in steps)
                        snapshot = ("window.__rjProductionProbe.snapshot(" + ("true" if mobile else "false") + ", true)"
                                    if read_scene else "window.__rjProductionProbe.snapshot()")

                        async def capture(label, final=False, step_index=-1):
                            if not capture_frames or len(result["screenshots"]) >= (8 if final else 7):
                                return None
                            name = f"frame-{len(result['screenshots']):02}.png"
                            await wait_ready()
                            targets = steps[step_index].framing if step_index >= 0 else []
                            expression = OBSERVE
                            if targets:
                                expression = f"({{...{OBSERVE}, framing: ({FRAMING_PROBE})({json.dumps(targets)})}})"
                            # Measure actual type at the original viewport, before the review sheet downsizes it.
                            if production and scenario.device == "desktop" and width >= 1280 and height >= 720:
                                expression = f"({{...{expression}, desktop_type: ({UI_TYPE})(true)}})"
                            if check_wrap:
                                expression = f"({{...{expression}, short_line: {SHORT_LINE}}})"
                            observation = await cdp.evaluate(expression)
                            runtime = await cdp.evaluate(snapshot) if production else None
                            requested = round((time.monotonic() - started) * 1000)
                            frame = await _capture_still(cdp, png, scenario_timeout if isinstance(scenario, ReplayScenario) else None)
                            if runtime and runtime.pop("tracking_paints", False):
                                runtime["paint_transforms"] = await cdp.evaluate("window.__rjProductionProbe.paintTransforms()")
                            (output / name).write_bytes(base64.b64decode(frame["data"]))
                            rects = observation.get("canvas_rects", [])
                            result["screenshots"].append({"file": name, "label": label,
                                "elapsed_ms": requested, "width": width, "height": height,
                                "state": observation.get("state"), "state_error": observation.get("stateError", ""),
                                "blank_canvas": bool(rects and blank_canvas(output / name, rects)),
                                "step_index": step_index})
                            if targets:
                                result["screenshots"][-1]["framing"] = observation["framing"]
                            if "desktop_type" in observation:
                                result["screenshots"][-1]["desktop_type"] = observation["desktop_type"]
                            if observation.get("short_line"):
                                result["screenshots"][-1]["short_line"] = observation["short_line"]
                            if step_index in slide_indices:
                                await capture_board(cdp, output, result["screenshots"])
                            if runtime is not None:
                                confirm_layered_assets(output / name, runtime)
                                result["screenshots"][-1]["runtime"] = runtime
                            return name

                        async def burst_frame(number=1):
                            elapsed = round((time.monotonic() - started) * 1000)
                            frame = await cdp.send("Page.captureScreenshot", png)
                            name = f"burst-{number}.png"
                            (output / name).write_bytes(base64.b64decode(frame["data"]))
                            return dict(file=name, elapsed_ms=elapsed)

                        async def capture_burst(first_frame, second_frame):
                            frames = [first_frame] if first_frame else []
                            if first_frame and second_frame:
                                frames.append(second_frame)
                            for number in range(len(frames) + 1, 5):
                                tick = time.monotonic()
                                frames.append(await burst_frame(number))
                                if number < 4:
                                    await asyncio.sleep(max(0, tick + .1 - time.monotonic()))
                            return frames

                        if first_screen_only:
                            from .player_strategies import hint_steps, read_first_screen
                            screen = await read_first_screen(cdp)
                            result["first_screen"] = screen
                            steps = hint_steps(screen, scenario.device)
                        await capture("初始画面")
                        await observe_models(-1)
                        if recording is not None:
                            await recording.start(cdp)
                        elif getattr(scenario, "record", None) is not None:
                            # Opt-in temporal recording shares the single screencast slot with trailers.
                            temporal = TemporalRecorder(output, fps=scenario.record.fps,
                                                        max_seconds=scenario.record.max_seconds)
                            await temporal.start(cdp, started)
                        capture_indices = planned_captures(steps, reserved=slide_indices)
                        probe_args = "true,true" if read_scene else "true" if mind_loop else ""
                        if mind_loop == "draft" and read_scene:
                            # A draft need not expose inspect(). Use spare stills for the
                            # first two actions, without taking a slot from an explicit capture.
                            actions = [i for i, s in enumerate(steps) if s.action in {"key", "touch", "click"}][:2]
                            if len(actions) == 2 and len(capture_indices.union(actions)) <= 7:
                                capture_indices.update(actions)
                        failed_assertion = False
                        timeline = _InputTimeline()
                        for index, step in enumerate(steps):
                            entry = {"index": index, "action": step.model_dump()}
                            result["steps"].append(entry)
                            try:
                                if step.label == reload_before:
                                    previous_origin = await cdp.evaluate("performance.timeOrigin")
                                    await cdp.send("Page.reload")
                                    await wait_for_document(previous_origin)
                                    await wait_ready()
                                    observed_loader = cdp.main_loader
                                    entry["reloaded"] = True
                                before_frame = None
                                # A draft can ask to see motion without declaring a
                                # production milestone. Keep it out of timed routes.
                                draft_action = (mind_loop == "draft" and read_scene
                                                and step.action in {"key", "click", "touch"})
                                if capture_frames and production and step.burst and (step.purpose == "core" or draft_action):
                                    await timeline.wait(step.at_ms, lead=.35)
                                    elapsed = round((time.monotonic() - started) * 1000)
                                    last = result["screenshots"][-1] if result["screenshots"] else None
                                    if ((step.at_ms is not None or draft_action) and last and last["step_index"] == index - 1
                                            and not entry.get("reloaded") and elapsed - last["elapsed_ms"] <= 500):
                                        before_frame = {key: last[key] for key in ("file", "elapsed_ms")}
                                    else:
                                        shot = await cdp.send("Page.captureScreenshot", png)
                                        (output / "before-burst.png").write_bytes(base64.b64decode(shot["data"]))
                                        before_frame = dict(file="before-burst.png", elapsed_ms=elapsed)
                                # Take a fresh observation after waiting so a missed beat cannot
                                # be counted as a change caused by the following input.
                                await timeline.wait(step.at_ms, lead=timeline.observation_lead)
                                if index in slide_indices and (step.label in {"wait-turn", "choice-result"} or index == strategy_move):
                                    before = await cdp.evaluate(OBSERVE)
                                    entry["before_slide_input"] = before.get("state")
                                elif step.at_ms is not None or step.expect and step.expect.source == "event":
                                    before = await cdp.evaluate(OBSERVE)
                                if index in detect_mute_at:
                                    entry["mute_selector"] = await cdp.evaluate(FIND_MUTE_SELECTOR)
                                trace = entry if trace_controls and step.action in {"click", "touch"} else None
                                if teaching_window and index == teaching_window[0]:
                                    from .choice_teaching import before_choice
                                    with contextlib.suppress(ValueError, OSError):
                                        entry["teaching"] = await before_choice(cdp, scenario.device)
                                        trace = entry
                                if production:
                                    spec = step.expect.model_dump() if step.expect else None
                                    if spec and step.at_ms is not None:
                                        spec["at_input"] = True
                                    await cdp.evaluate("window.__rjProductionProbe.arm(" + json.dumps(spec) + ")")
                                if temporal is not None:
                                    temporal.step(index, step)
                                if peak_step is None or peak_step == index:
                                    await performance.interval(True, index)
                                trace_step = trace_keys and step.expect and (step.action == "key" or step.hold)
                                if trace_step:
                                    await cdp.evaluate("window.__rjKeyRegistrations?.(true)")
                                slide_input = index in slide_indices and (step.label == "choice-result" or index == strategy_move)
                                first_frame = None
                                options = {"trace": trace} if trace is not None else {}
                                if clock:
                                    options["clock"] = clock
                                if player_observer and step.action in {"click", "touch"} and step.at_ms is None:
                                    options["observer_trace"] = entry
                                if step.at_ms is not None:
                                    options["before_dispatch"] = lambda row=entry: timeline.dispatch(row)
                                # Only an explicit diagnostic replay samples a single input.
                                # Keep ordinary playtests and timed delivery free of profiler calls.
                                sample_source = dependency_trace is not None and getattr(dependency_trace, "sample_step", None) == index
                                if sample_source:
                                    entry["before_sample"] = await cdp.evaluate(OBSERVE)
                                    await dependency_trace.sample(cdp)
                                if boundary_probe is not None and index == len(steps) - 1:
                                    await boundary_probe.arm(cdp)
                                # In a timed replay the first sample must start with the press even
                                # without the production probe. Otherwise we take a still *and*
                                # four later frames, often overrunning the next scheduled input.
                                if capture_frames and step.burst and (slide_input or step.at_ms is not None
                                                   or before_frame and step.action in {"click", "touch", "key"}):
                                    blocked, first_frame = await _burst_input(cdp, step, burst_frame, **options)
                                else:
                                    blocked = await perform(cdp, step, **options)
                                    if motion_task is not None:
                                        # This step was checked to be an ordinary wait. Finish
                                        # the last exposure before any subsequent input.
                                        timing = await motion_task
                                        result["motion_sampling"] = dict(step_index=index - 1, **timing)
                                        motion_task = None
                                if clock:
                                    entry["virtual_ms"] = clock.now
                                if "dispatch" in entry:
                                    result.setdefault("input_timing", []).append(dict(step=index, **entry["dispatch"]))
                                # On ordinary GameMind actions, sample again after release,
                                # before control animations, layout checks and the full still.
                                # Timed replays keep sharing their existing second keyframe.
                                second_frame = None
                                if read_scene and first_frame and before_frame and not slide_input:
                                    # The controls themselves may be animating for the whole
                                    # handoff. Sample while they settle, then observe as usual.
                                    if (mind_motion and not failed_assertion and not entry.get("reloaded")
                                            and cdp.main_loader == observed_loader and not slide_choice and not slide_indices
                                            and not stop_at_ending and not probe_goals and idle_window(steps, index, reload_before)):
                                        samples = [first_frame]
                                        motion_task = asyncio.create_task(
                                            capture_tail(cdp, samples, steps[index + 1].duration_ms, started, burst_frame))
                                        settled = await settle_controls(cdp)
                                    else:
                                        settled, second_frame = await asyncio.gather(settle_controls(cdp), burst_frame(2))
                                else:
                                    settled = await settle_controls(cdp, sample_by=timeline.sample_deadline(steps, index))
                                # A click may reload the game. Wait for the replacement game's
                                # async initialization and mark the break in the recorded trace.
                                if cdp.main_loader != observed_loader:
                                    entry["reloaded"] = True
                                    await wait_for_document()
                                    await wait_ready()
                                    settled = await settle_controls(cdp)
                                    observed_loader = cdp.main_loader
                                if settled is None:
                                    entry["control_animation_at_sample"] = True
                                elif not settled:
                                    result["control_settle_timeouts"] = result.get("control_settle_timeouts", 0) + 1
                                    if player_observer:
                                        entry["observer_unsettled"] = True
                                if sample_source:
                                    await dependency_trace.sample(cdp, keep_functions=True)
                                if boundary_probe is not None and index == len(steps) - 1:
                                    await boundary_probe.finish(cdp)
                                if slide_input:
                                    after = await settle_slide(cdp, OBSERVE)
                                elif performance.measure_inputs and performance.report["available"]:
                                    stamp, after = await cdp.evaluate(_LAB_OBSERVE)
                                    if type(stamp) in (float, int):
                                        performance.input_samples[index] = stamp
                                else:
                                    after = await cdp.evaluate(OBSERVE)
                                if temporal is not None:
                                    temporal.step_done(index)
                                await performance.interval(False)
                                if production:
                                    entry["runtime"] = await cdp.evaluate(f"window.__rjProductionProbe.result({probe_args})")
                                    if step.at_ms is not None:
                                        # A timer can fire between the last CDP observation and a trusted press.
                                        # Use the capture-phase baseline for both checks and feedback.
                                        at_input = (entry["runtime"] or {}).pop("at_input", None)
                                        if at_input is not None:
                                            before = {**before, **at_input}
                                            if trace_controls:
                                                entry["input_state"] = at_input.get("state")
                                        entry["text_changed"] = before.get("text") != after.get("text")
                                if teaching_window and index in teaching_window:
                                    from .choice_teaching import after_choice
                                    if teaching := result["steps"][teaching_window[0]].get("teaching"):
                                        with contextlib.suppress(ValueError, OSError):
                                            await after_choice(cdp, teaching, scenario.device)
                                entry["observation"] = after
                                if mind_loop == "delivery" and step.expect:
                                    from .mind_endings import check_ending, passive_problem
                                    if step.expect.check_id == "idle_end" and (problem := passive_problem(after.get("state"))):
                                        raise ValueError(problem)
                                    if (step.expect.area == "ending" and step.expect.check_id == "ending"
                                            and check_expectation(step.expect, before, after)["passed"]):
                                        if evidence := await check_ending(cdp, steps, index):
                                            entry["ending_ui"] = evidence
                                    if step.expect.check_id == "restart" and step.expect.area == "restart":
                                        old, new = before.get("state"), after.get("state")
                                        if (isinstance(old, dict) and isinstance(new, dict)
                                                and old.get("phase") in ("end", "ended", "won", "lost", "ending", "done")
                                                and old["phase"] == new.get("phase")):
                                            raise ValueError("重开输入后仍在相同的终局阶段。请核对真实输入与开局状态。")
                                if blocked is not None:
                                    entry["blocked_input"] = blocked
                                    result.setdefault("blocked_inputs", []).append({"step": index, "label": step.label, "target": blocked})
                                elif step.action in {"click", "key", "touch"}:
                                    result["input_actions"].append(step.action)
                                elif step.hold:
                                    # wait 期间按住的键同样是真实键盘输入。
                                    result["input_actions"].append("key")
                                first_failure = False
                                if step.expect:
                                    check = check_expectation(step.expect, before, after)
                                    runtime = entry.get("runtime") or {}
                                    if (not check["passed"] and step.action == "touch" and runtime.get("touch_click")
                                            and (runtime.get("target") or {}).get("id")):
                                        check["touch_retarget"] = dict(
                                            pressed=runtime["target"]["id"][:64], clicked=runtime["touch_click"],
                                            advice="检查换屏误触；单次操作只用 click，按下即执行的方向区可局部取消 touchstart 默认行为。")
                                    result["checks"].append({"step": index, "label": step.label, **check})
                                    entry["check"] = check
                                    if step.expect.area == "start" and check["passed"] and blocked is None:
                                        response = (entry.get("runtime") or {}).get("response_ms")
                                        if type(response) is int and step.action in {"click", "key", "touch"}:
                                            performance.report.setdefault("start_response_ms", response)
                                    if trace_step and not check["passed"]:
                                        with contextlib.suppress(ValueError, OSError):
                                            bindings = await cdp.evaluate("window.__rjKeyRegistrations?.()")
                                            sources = key_sources(game_dir, origin, bindings, key_definitions)
                                            if sources:
                                                check["input_bindings"] = sources
                                                result["checks"][-1]["input_bindings"] = sources
                                    first_failure = not check["passed"] and not failed_assertion
                                    failed_assertion = failed_assertion or first_failure
                                state = after.get("state")
                                if (stop_at_ending and index + 1 < len(steps) and isinstance(state, dict)
                                        and (ending := round_ending(state))):
                                    result["early_ending"] = dict(index=index, phase=ending, planned_steps=len(steps))
                                    steps = steps[:index + 1]
                                    capture_indices.add(index)
                                elif (probe_goals and index in probe_goals
                                      and not check_expectation(probe_goals[index], before, after)["passed"]):
                                    result["probe_stop"] = dict(index=index, planned_steps=len(steps))
                                    steps = steps[:index + 1]
                                    capture_indices.add(index)
                                if first_failure or index in capture_indices:
                                    label = "断言失败：" + step.label if first_failure else step.label
                                    entry["screenshot"] = await capture(
                                        label, final=first_failure or index == len(steps) - 1, step_index=index)
                                    if step.at_ms is not None and step.burst and entry["screenshot"]:
                                        second_frame = {k: result["screenshots"][-1][k] for k in ("file", "elapsed_ms")}
                                if capture_frames and step.burst and blocked is None:
                                    track = (mind_motion and read_scene and first_frame and second_frame
                                             and before_frame and not slide_choice and not slide_indices)
                                    if motion_task is not None:
                                        frames = samples
                                    else:
                                        frames = await capture_burst(first_frame, second_frame)
                                        if track:
                                            result["motion_sampling"] = dict(step_index=index, source="immediate",
                                                coverage="missed", targets_ms=[], samples_ms=[
                                                    f["elapsed_ms"] - frames[0]["elapsed_ms"] for f in frames])
                                    pending_burst = step.label, index, frames, before_frame
                                before = after
                                await observe_models(index)
                                if "early_ending" in result or "probe_stop" in result:
                                    break
                            except BrowserProtocolError:
                                raise
                            except (ValueError, TimeoutError) as error:
                                await performance.interval(False)
                                entry["error"] = str(error)
                                result["errors"].append(str(error))
                                await capture("操作失败：" + step.label, final=True, step_index=index)
                                break
                        # PNG decoding, contact sheet composition and pixel comparisons
                        # must not consume the time between consecutive player inputs.
                        if pending_burst and len(pending_burst[2]) == 4:
                            caption, action_index, frames, baseline = pending_burst
                            if (timing := result.get("motion_sampling")) and any(
                                    row.get("reloaded") or row.get("error")
                                    for row in result["steps"][action_index:action_index + 2]):
                                timing["coverage"] = "missed"
                            result["burst"] = {**compose_burst(output, frames, caption, before=baseline),
                                               "step_index": action_index}
                            if baseline:
                                changes = burst_pixel_changes(output, baseline, frames)
                                result["burst"].update(before=baseline, changed_pixel_fraction=max(changes),
                                                       changed_pixel_fractions=changes)
                        if peak_budget_ms and not failed_assertion and not result["errors"]:
                            phase = (before.get("state") or {}).get("phase") if isinstance(before.get("state"), dict) else None
                            if phase in {"menu", "won", "lost", "paused"}:
                                result["errors"].append("峰值采样步骤未处于可玩状态")
                            else:
                                # Count only frames at the peak of this replay, after the input prefix.
                                await performance.start()
                                await performance.sample_peak(peak_budget_ms, len(steps) - 1)
                                if phase and await cdp.evaluate("window.__ruojingInspect?.()?.phase") != phase:
                                    result["errors"].append("补采样期间已离开峰值玩法阶段")
                        if production and mind_loop:
                            result["co_play"] = await cdp.evaluate("window.__rjProductionProbe.coPlay()")
                        result["checks"].extend(await cdp.evaluate(SELF_TESTS))
                        if recording is not None and not result["errors"] and all(c["passed"] for c in result["checks"]):
                            await recording.finish(cdp)
                    finally:
                        if not scenario_timeout.expired():
                            scenario_timeout.reschedule(None)
                        if motion_task is not None:
                            motion_task.cancel()
                            await asyncio.gather(motion_task, return_exceptions=True)
                        if temporal is not None:
                            try:
                                async with asyncio.timeout(5):
                                    result["recording"] = await temporal.finish(cdp)
                            except Exception as error:  # A failed recording never changes the gameplay verdict.
                                temporal.error = temporal.error or "结束录制失败：" + str(error)[:200]
                                result["recording"] = temporal.manifest()
                            finally:
                                if temporal.ticker is not None:
                                    temporal.ticker.cancel()
                        cdp.screencast_frame = None
                        try:
                            result["performance"] = await performance.finish()
                            if dependency_trace is not None:
                                await dependency_trace.finish(cdp)
                        finally:
                            # Preserve logs and close the browser even if diagnostics are cancelled.
                            result["errors"].extend(cdp.errors[:30])
                            result["blocked_requests"] = cdp.blocked[:20]
                            result["console_logs"] = list(cdp.console_logs)
                            try:
                                # This extra layout sample is not part of the recorded route or a second play.
                                if (narrow_layout and result["evaluated"] and not result["errors"]
                                        and not cdp.blocked and not result.get("blocked_inputs")
                                        and len(result["steps"]) == len(steps)
                                        and all(c["passed"] for c in result["checks"])):
                                    result["narrow_layout"] = await _narrow_layout(cdp)
                                with contextlib.suppress(Exception):
                                    await cdp.send("Browser.close", session=False)
                            finally:
                                await cdp.close()
        except (BrowserProtocolError, WebSocketException, OSError, TimeoutError) as error:
            result["evaluated"] = False
            result["errors"].append(str(error) or "试玩超时")
        except ValueError as error:
            result["errors"].append(str(error) or "试玩超时")
        finally:
            await _stop_browser(process)
    if burst := result.get("burst"):
        result["screenshots"].append(burst)
    if any(frame.get("blank_canvas") for frame in result["screenshots"]):
        result["warnings"] = ["画布在部分关键帧接近单色，请对照操作前后确认"]
        core = [frame for frame in result["screenshots"] if not frame.get("sequence") and frame["step_index"] >= 0
                and steps[frame["step_index"]].purpose in {"core", "peak", "climax"}]
        if core and all(frame.get("blank_canvas") for frame in core):
            result["errors"].append("进入实际玩法后画布持续空白")
    nonfinite: list[str] = []
    seen_nonfinite: set[str] = set()
    overlaps: list[dict] = []
    seen_overlaps: set[tuple[str, str]] = set()
    for obs in (result.get("initial"), *(step.get("observation") for step in result.get("steps", []))):  # type: ignore[misc]
        if not isinstance(obs, dict):
            continue
        for item in obs.get("nonfinite") or ():
            if isinstance(item, str) and item not in seen_nonfinite:
                seen_nonfinite.add(item)
                nonfinite.append(item)
        for pair in obs.get("ui_overlaps") or ():
            if not isinstance(pair, dict):
                continue
            key = (str(pair.get("a") or ""), str(pair.get("b") or ""))
            if key not in seen_overlaps and len(overlaps) < 12:
                seen_overlaps.add(key)
                overlaps.append(pair)
    if nonfinite:
        result["nonfinite_state"] = nonfinite[:16]
        result["errors"].append("观测状态含非有限数值（NaN/Infinity）：" + "、".join(nonfinite[:6]))
    if overlaps:
        result["ui_overlaps"] = overlaps
    if peak_step is not None and result.get("performance"):
        result["performance"]["source_step"] = peak_step
    if production and require_performance and (detail := long_task_issue(result)):
        result["errors"].append(detail)
    result["ok"] = (not result["errors"] and len(result["steps"]) == len(steps)
                    and all(c["passed"] for c in result["checks"]))
    return result


@contextlib.asynccontextmanager
async def probe_page(browser: str, url: str, *, local_only=False, prepare=None):
    """Open a SwiftShader-capable page in a disposable browser profile."""
    with tempfile.TemporaryDirectory(prefix="ruojing-probe-", ignore_cleanup_errors=True) as folder:
        profile = Path(folder)
        log = profile / "browser.log"
        process = None
        try:
            with log.open("wb") as browser_log:
                process = await start_process(
                    *_launch_args(browser, folder, tuple(PROBE_ARGS)), stdout=asyncio.subprocess.DEVNULL,
                    stderr=browser_log, env=child_environment(), keep_descendants=True, **_spawn_options())
                lines = await _debug_port(profile, process, browser, log)
                parts = urlsplit(url)
                async with connect(f"ws://127.0.0.1:{int(lines[0])}{lines[1]}", max_size=16_000_000, proxy=None) as socket:
                    cdp = CDP(socket)
                    cdp.origin = f"{parts.scheme}://{parts.netloc}"
                    try:
                        target = await cdp.send("Target.createTarget", {"url": "about:blank"}, session=False)
                        session = await cdp.send("Target.attachToTarget", {"targetId": target["targetId"], "flatten": True}, session=False)
                        cdp.session = session["sessionId"]
                        for domain in ("Page", "Runtime", "Network"):
                            await cdp.send(domain + ".enable")
                        if local_only:
                            await cdp.send("Browser.setDownloadBehavior", {"behavior": "deny"}, session=False)
                            await cdp.send("Fetch.enable", {"patterns": [{"urlPattern": prefix + "://*"} for prefix in ("http", "https")]})
                        if prepare is not None:
                            await prepare(cdp)
                        await cdp.send("Page.navigate", {"url": url})
                        yield cdp
                    finally:
                        with contextlib.suppress(Exception):
                            await cdp.send("Browser.close", session=False)
                        await cdp.close()
        finally:
            await _stop_browser(process)


async def probe_document(browser: str, url: str, seconds: float = 6) -> tuple[str, str]:
    """Read the DOM over CDP even when the browser launcher hands off to a child."""
    async with asyncio.timeout(seconds + 60), probe_page(browser, url) as cdp:
        for _ in range(max(10, int(seconds * 10))):
            if await cdp.evaluate("document.readyState === 'complete' && location.href !== 'about:blank'"):
                break
            await asyncio.sleep(0.1)
        else:
            raise ValueError("页面未能完成加载")
        await asyncio.sleep(0.25)
        return await cdp.evaluate("document.documentElement.outerHTML") or "", "\n".join(cdp.errors[:80])
