"""Opt-in aggregate calibration and continuous, cancellable browser exploration."""
import asyncio
import base64
from contextlib import closing
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from websockets.exceptions import WebSocketException

from .director_api import _operation
from .example_tuning import TuningRevision
from .history_api import storage
from .iteration import ensure_idle
from .play_lab_search import LOSSES, WINS, reported_phase
from .playtesting import POST_STEP_MS, game_server, perform, probe_page
from .runtime.rollout import RunLease
from .storage import _atomic_write, safe_join
from .twin_search import HEIGHT, WIDTH, Calibration, Memory, Player, TwinRequest, TwinResult, perception
from .verification import assert_revision
from .web_artifact import DSL_WEB, public_web_files, staged_web_files, web_build_files

router = APIRouter(prefix="/api/projects/{pid}/player-twin", tags=["player-cohort"])


# Accommodate 160 screens × 3 profiles with every input tried, six JPEGs,
# and the transition graph. Check the same limit before and after writing.
MAX_MEMORY_BYTES = 3 * 1024 ** 2


def _path(store, pid):
    return safe_join(store.project_dir(pid), "runtime/player-twin.json")


def _read(store, pid, revision):
    path = _path(store, pid)
    if path.exists():
        if path.stat().st_size > MAX_MEMORY_BYTES:
            raise ValueError("校准文件异常，请清除统计后重试。")
        return Memory.model_validate_json(path.read_bytes()).migrate(revision)
    return Memory(revision=revision)


def _commit(store, pid, data):
    with store._lock:
        ensure_idle(store, pid)
        assert_revision(store, pid, data.revision)
        content = data.model_dump_json().encode()
        if len(content) > MAX_MEMORY_BYTES:
            raise ValueError("校准文件超出容量，保留上轮数据。")
        _atomic_write(_path(store, pid), content)
    return data


@router.get("")
def current(request: Request, pid: str) -> TwinResult:
    with _operation():
        store = storage(request, pid)
        with store._lock:
            return _read(store, pid, store.game_revision(pid))


@router.post("/calibrate")
def calibrate(request: Request, pid: str, body: Calibration) -> TwinResult:
    with _operation():
        store = storage(request, pid)
        with closing(RunLease(store.project_dir(pid) / "runtime" / "project")):
            data = _read(store, pid, body.expected_revision)
            data.add(body)
            return _commit(store, pid, data)


@router.post("/clear")
def clear(request: Request, pid: str, body: TuningRevision) -> TwinResult:
    with _operation():
        store = storage(request, pid)
        with closing(RunLease(store.project_dir(pid) / "runtime" / "project")):
            return _commit(store, pid, Memory(revision=body.expected_revision))


async def _screen(cdp):
    shot = await cdp.send("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False})
    png = base64.b64decode(shot["data"])
    return png, *await asyncio.to_thread(perception, png)


async def _press(cdp, step):
    if step.action != "click":
        await perform(cdp, step)
        return
    # Regular route clicks use duration as settling time after release.
    # A twin instead reproduces the sampled press-to-release interval.
    if not (0 <= step.x < WIDTH and 0 <= step.y < HEIGHT):
        raise ValueError("校准的鼠标坐标超出画面。")
    event = {"x": step.x, "y": step.y, "button": "left", "clickCount": 1}
    await cdp.send("Input.dispatchMouseEvent", {"type": "mousePressed", "buttons": 1, **event})
    try:
        await asyncio.sleep(step.duration_ms / 1000)
    finally:
        await cdp.send("Input.dispatchMouseEvent", {"type": "mouseReleased", **event})
    await asyncio.sleep(POST_STEP_MS / 1000)


async def _explore(browser, root, player, steps, disconnected):
    # This is the same audio analyser registration used for production checks.
    # Only the presence of a signal is exposed to the policy.
    audio_probe = Path(__file__).with_name("game_probe.js").read_text("utf-8")

    async def configure(cdp):
        await cdp.send("Emulation.setDeviceMetricsOverride", {
            "width": WIDTH, "height": HEIGHT, "deviceScaleFactor": 1, "mobile": False})
        await cdp.send("Page.addScriptToEvaluateOnNewDocument", {"source": audio_probe + """
        (() => {
          let seed = """ + str(player.seed) + """, signal = false;
          Object.defineProperty(window, '__ruojingSeed', {value: seed});
          Math.random = () => ((seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0) / 4294967296);
          setInterval(() => {
            signal ||= Object.values(window.__rjProductionProbe.levels()).some(v => v > .002);
          }, 40);
          window.__rjHeard = () => { const sampled = signal; signal = false; return sampled; };
        })();"""})

    with game_server(root) as origin:
        async with asyncio.timeout(130), probe_page(browser, origin + "/index.html", local_only=True, prepare=configure) as cdp:
            for _ in range(100):
                if await disconnected():
                    raise ValueError("本轮探索已取消。")
                if await cdp.evaluate("document.readyState === 'complete' && location.href !== 'about:blank' && window.__ruojingReady !== false"):
                    break
                await asyncio.sleep(.1)
            else:
                raise ValueError("未能载入游戏，请检查入口和资源。")
            png, pixels, cells = await _screen(cdp)
            screen, _ = player.memory.register(pixels)
            loop = asyncio.get_running_loop()
            released = loop.time()
            for _ in range(steps):
                if await disconnected():
                    raise ValueError("本轮探索已取消。")
                choice = player.choose(screen, cells)
                # Sampling the last frame and waiting for feedback are part of
                # the interval. Avoid adding them to a full extra human pause.
                delay = released + choice[2] / 1000 - loop.time()
                if delay > 0:
                    await asyncio.sleep(delay)
                await cdp.evaluate("window.__rjHeard()")
                await _press(cdp, choice[1])
                released = loop.time() - POST_STEP_MS / 1000
                sound = await cdp.evaluate("window.__rjHeard()") is True
                if cdp.blocked or cdp.errors:
                    raise ValueError("探索遇到资源拦截或页面错误，本轮结果未保存。")
                png, pixels, cells = await _screen(cdp)
                after, novel = player.memory.register(pixels)
                player.record(choice, screen, after, novel, sound)
                screen = after
                if player.idle >= 8:
                    break
            # There will be no further decisions on this page. The optional
            # outcome label is stored with the report, never in the policy.
            labels = await cdp.evaluate("""(() => { try {
                const end = window.__ruojingInspect?.();
                const labels = {};
                for (const key of ['phase', 'status', 'result', 'outcome']) {
                    const value = end?.[key];
                    if (typeof value === 'string') labels[key] = value.slice(0, 24);
                }
                return labels;
            } catch { return {}; } })()""")
            phase = reported_phase(labels)
            player.finish(png, "won" if phase in WINS else "lost" if phase in LOSSES else "unknown")


@router.post("/explore")
async def explore(request: Request, pid: str, body: TwinRequest) -> TwinResult:
    with _operation():
        store = storage(request, pid)
        services = request.app.state.services
        project = store.get_project(pid)
        if project["engine"] not in ("web", "dsl"):
            raise ValueError("玩家分身需要 Web 或已导出网页的 DSL 工程。")
        browser = services.engine_for(project).browser()
        if not browser:
            raise ValueError("请安装 Edge 或 Chrome 后再探索。")
        with closing(RunLease(store.project_dir(pid) / "runtime" / "project")):
            ensure_idle(store, pid)
            assert_revision(store, pid, body.expected_revision)
            data = _read(store, pid, body.expected_revision)
            player = Player(data, body)
            root = store.game_dir(pid)
            if project["engine"] == "dsl":
                root, files = root / DSL_WEB, web_build_files(store, pid, body.expected_revision)
            else:
                files = public_web_files(store.list_game_files(pid))
            try:
                async with services.lanes.use("engine"):
                    with staged_web_files(root, files) as game:
                        assert_revision(store, pid, body.expected_revision)
                        await _explore(browser, game, player, body.steps, request.is_disconnected)
            except (TimeoutError, WebSocketException):
                raise HTTPException(409, "浏览器超时或断开，本轮结果未保存。") from None
            if await request.is_disconnected():
                raise ValueError("探索已停止。")
            return _commit(store, pid, data)
