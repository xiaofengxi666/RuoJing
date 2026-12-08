"""Record a real-input replay of the current verified browser game."""
import asyncio
import base64
import hashlib
import json
import math
import tempfile
from pathlib import Path, PurePosixPath

from .capabilities import BROWSER_ENGINES
from .delivery import current_delivery
from .config import find_executable
from .engines.base import run_process
from .playtesting import HOLD_LEAD_MS, ReplayScenario, gameplay_checks, is_controlled_visual, run_scenario
from .promo import PLAYTEST_ID
from .storage import FileConflictError
from .verification import assert_revision
from .web_artifact import DSL_ENTRY, DSL_WEB, staged_web_files

WIDTH, HEIGHT, FPS = 1280, 720, 24
MIN_SECONDS, TARGET_SECONDS, MAX_SECONDS = 15, 18, 20
ROUTE_BUDGET_MS = 15_000


class TrailerError(ValueError):
    """Capture or media validation failed."""


def media_tools(settings):
    return tuple(find_executable(settings.get(f"engines.{name}_path", ""), f"RUOJING_{name.upper()}", [name])
                 for name in ("ffmpeg", "ffprobe"))


def _has_input(steps, device):
    if device == "mobile":
        return any(step.action == "touch" and not step.allow_blocked for step in steps)
    return any(step.action == "key" or (step.action == "click" and not step.allow_blocked) or step.hold
               for step in steps)


def _clip_route(report):
    if is_controlled_visual(report):
        return None
    scenario = ReplayScenario.model_validate(report["scenario"])
    prefix = []
    budget = 0
    for step in scenario.steps:
        budget += step.duration_ms + 150 + (HOLD_LEAD_MS if step.hold else 0)
        if budget > ROUTE_BUDGET_MS:
            break
        prefix.append(step.model_copy(update={"capture": False, "burst": False}))
    if not _has_input(prefix, scenario.device) or not any(step.expect for step in prefix):
        return None
    return scenario.model_copy(update={"steps": prefix})


def verified_routes(store, pid, revision):
    """Only allow intact, passed reports used by the current delivery verdict."""
    from .tools.playtest import verify_playtest_files

    if store.get_project(pid)["engine"] not in BROWSER_ENGINES:
        return None, {}
    if store.game_revision(pid) != revision:
        raise FileConflictError("工程版本已改变，请重新检查后录制")
    verdict = current_delivery(store, pid, revision=revision)
    if not verdict["accepted"] or not verdict["run_id"]:
        return None, {}
    run_id = verdict["run_id"]
    run = store.find_run(run_id, include_events=False)
    task = next((task for task in run.get("tasks", []) if task["id"] == run.get("final_playtest_id")
                 and not task.get("superseded")), {})
    experience = task.get("experience") or {}
    routes = {}
    for entry in experience.get("evidence", []):
        identity = entry.get("id", "")
        if (not PLAYTEST_ID.fullmatch(identity) or entry.get("revision") != revision
                or entry.get("run_id") != run_id or entry.get("contract_hash") != experience.get("contract_hash")
                or entry.get("ok") is not True):
            continue
        try:
            report = verify_playtest_files(store, pid, entry)
            inputs = {"touch"} if report["device"] == "mobile" else {"key", "click"}
            checks = gameplay_checks(report)
            if not inputs.intersection(report["input_actions"]) or not checks or not all(c["passed"] for c in checks):
                continue
            if route := _clip_route(report):
                routes[identity] = route
        except (KeyError, OSError, TypeError, ValueError):
            continue
    return run_id, routes


class Screencast:
    """Sample composited Chromium frames on a wall-clock timeline."""

    def __init__(self, stream):
        self.stream = stream
        self.loop = asyncio.get_running_loop()
        self.ready = asyncio.Event()
        self.started = None
        self.frame = b""
        self.written = 0
        self.updates = 0
        self.seconds = None

    def _fill(self, end):
        while self.written < end:
            self.stream.write(self.frame)
            self.written += 1

    def receive(self, encoded):
        now = self.loop.time()
        if self.started is None:
            self.frame = base64.b64decode(encoded)
            self.started = now
            self.ready.set()
            return
        slot = int((now - self.started) * FPS)
        if self.written < slot < MAX_SECONDS * FPS:
            self._fill(slot)
            frame = base64.b64decode(encoded)
            self.updates += frame != self.frame
            self.frame = frame

    async def start(self, cdp):
        await cdp.send("Page.bringToFront")
        cdp.screencast_frame = self.receive
        await cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 92, "everyNthFrame": 1,
                                              "maxWidth": WIDTH, "maxHeight": HEIGHT})
        try:
            await asyncio.wait_for(self.ready.wait(), 5)
        except TimeoutError:
            raise TrailerError("浏览器没有返回可录制的画面") from None
        await asyncio.sleep(.65)

    async def finish(self, cdp):
        elapsed = self.loop.time() - self.started
        seconds = max(TARGET_SECONDS, math.ceil(elapsed + .4))
        if seconds > MAX_SECONDS:
            raise TrailerError("路线未能在 20 秒内完成，请选择更短的已验证试玩路线")
        await asyncio.sleep(max(0, self.started + seconds - self.loop.time()))
        cdp.screencast_frame = None
        await cdp.send("Page.stopScreencast")
        if not self.updates:
            raise TrailerError("录制期间没有采集到画面变化")
        self._fill(seconds * FPS)
        self.seconds = seconds


async def _media_process(executable, args):
    status, log = await run_process([executable, *args], timeout=45)
    if status:
        raise TrailerError(f"{Path(executable).stem} 处理失败。{log.strip()[-800:]}")
    return log


async def _encode(ffmpeg, ffprobe, frames, output, seconds):
    scale = (f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
             f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2,setsar=1")
    await _media_process(ffmpeg, ["-hide_banner", "-loglevel", "error", "-nostdin", "-f", "mjpeg", "-framerate",
                                 str(FPS), "-i", str(frames), "-vf", scale, "-c:v", "libx264", "-preset", "veryfast",
                                 "-crf", "19", "-maxrate", "6M", "-bufsize", "8M", "-pix_fmt", "yuv420p",
                                 "-movflags", "+faststart", str(output)])
    raw = await _media_process(ffprobe, ["-v", "error", "-select_streams", "v", "-show_entries",
                                       "stream=width,height,codec_name,avg_frame_rate,nb_frames:format=duration,format_name",
                                       "-of", "json", str(output)])
    try:
        result = json.loads(raw)
        stream, = result["streams"]
        duration = float(result["format"]["duration"])
        if (stream["width"] == WIDTH and stream["height"] == HEIGHT and stream["codec_name"] == "h264"
                and stream["avg_frame_rate"] == f"{FPS}/1" and int(stream["nb_frames"]) == FPS * seconds
                and "mp4" in result["format"]["format_name"].split(",")
                and MIN_SECONDS <= duration <= MAX_SECONDS and abs(duration - seconds) < 1 / FPS):
            return
    except (KeyError, TypeError, ValueError):
        pass
    raise TrailerError("ffprobe 核验失败，预告片需要 1280×720、15–20 秒的 H.264 MP4")


async def record_trailer(services, pid, revision, evidence_id):
    store = services.storage
    run_id, routes = verified_routes(store, pid, revision)
    if evidence_id not in routes:
        raise FileConflictError("请选择当前已验证版本中含真实操作和玩法断言的短路线")
    browser = services.engines["web"].browser()
    ffmpeg, ffprobe = media_tools(services.settings)
    if not browser or not ffmpeg or not ffprobe:
        raise FileConflictError("录制需要配置 Edge/Chrome、FFmpeg 和 ffprobe，请检查引擎与工具设置")
    scenario = routes[evidence_id]
    async with services.lanes.use("engine"):
        with store._lock:
            allowed = assert_revision(store, pid, revision)
            root = store.game_dir(pid)
            if allowed is not None:
                if scenario.entry not in {"index.html", DSL_ENTRY}:
                    raise FileConflictError("DSL 预告片只支持已验证的网页入口")
                paths = {name: (DSL_WEB / name).as_posix() for name in allowed}
                root = root / DSL_WEB
                scenario = scenario.model_copy(update={"entry": "index.html"})
            else:
                paths = {name: name for name in store.revision_files(pid, authoring_only=False)
                         if not any(part.startswith(".") for part in PurePosixPath(name).parts)}
            hashes = {name: store.game_file_digest(pid, path)[0] for name, path in paths.items()}
        with staged_web_files(root, hashes) as playable, tempfile.TemporaryDirectory(prefix="rj-trailer-") as folder:
            for name, digest in hashes.items():
                with (playable / name).open("rb") as game_file:
                    if hashlib.file_digest(game_file, "sha256").hexdigest() != digest:
                        raise FileConflictError("准备录制时工程发生变化，请重新验证当前版本")
            assert_revision(store, pid, revision)
            temp = Path(folder)
            frames = temp / "frames.mjpeg"
            with frames.open("wb") as stream:
                recording = Screencast(stream)
                result = await run_scenario(browser, playable, temp / "replay", scenario,
                                            allowed_files=hashes, recording=recording)
            assert_revision(store, pid, revision)
            inputs = {"touch"} if scenario.device == "mobile" else {"key", "click"}
            if (not result["ok"] or not recording.seconds or not inputs.intersection(result["input_actions"])
                    or not gameplay_checks(result)):
                detail = "；".join(result["errors"][:2] or
                                  [c["label"] for c in gameplay_checks(result) if not c["passed"]][:3])
                raise TrailerError("实机录制未通过路线重放" + ("。" + detail if detail else ""))
            output = temp / "trailer.mp4"
            await _encode(ffmpeg, ffprobe, frames, output, recording.seconds)
            with store._lock:
                assert_revision(store, pid, revision)
                current_run, current_routes = verified_routes(store, pid, revision)
                if current_run != run_id or evidence_id not in current_routes:
                    raise FileConflictError("录制期间验收状态发生变化，请重新选择试玩路线")
                return output.read_bytes()
