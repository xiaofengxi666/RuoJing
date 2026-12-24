"""Isolated, non-delivery captures shared by experiments and the development film."""
import base64
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageOps
from pydantic import BaseModel, Field

from .example_tuning import TuningRevision
from .history import evidence_revision
from .play_lab_search import reported_phase
from .playtesting import DEVICE_INPUTS, PlayScenario, PlayStep, RecordOptions, check_expectation, run_scenario, scenario_key
from .storage import FileConflictError, content_revision, safe_join
from .tuning_trials import guard_scenario
from .verification import assert_revision
from .web_artifact import DSL_WEB, public_web_files, staged_web_files, web_build_files
from .world.evidence import state_fields, world_input


class VersionTrial(TuningRevision):
    version_id: str = Field(pattern=r"^ver_[a-f0-9]{12}$")
    baseline_id: str = Field(min_length=1, max_length=100)
    baseline_revision: int = Field(ge=1, strict=True)


class TrialFrame(BaseModel):
    revision: str
    picture: str = Field(max_length=660000)
    passed: int
    total: int
    phase: str
    fields: dict[str, str | float | bool | int]


class TrialPair(BaseModel):
    before: TrialFrame
    after: TrialFrame
    route: str
    device: str
    seed: int
    actions: list[str]
    differences: list[str]
    first_step: int | None
    scenario_sha: str


class ComparisonProof(BaseModel):
    pair: TrialPair
    ticket: str


def picture(data, size=(960, 540)):
    # A self-contained, re-encoded image is safe to include in the offline export.
    with Image.open(BytesIO(data)) as src, BytesIO() as out:
        if src.width * src.height > 16_000_000:
            raise ValueError("画面尺寸过大，无法纳入复盘。")
        image = src.convert("RGB")
        image.thumbnail(size, Image.Resampling.LANCZOS)
        image.save(out, "JPEG", quality=82, optimize=True)
        if out.tell() > 490000:
            raise ValueError("画面过大，无法纳入复盘。")
        return base64.b64encode(out.getvalue()).decode()


@contextmanager
def stage(store, pid, revision, version_id=None):
    project = store.get_project(pid)
    if version_id:
        if project["engine"] != "web":
            raise ValueError("历史工程截图目前需要 Web 工程。")
        version = store.history.get(pid, version_id)
        files = version["files"]
        names = public_web_files(list(files))
        if sum(files[name]["size"] for name in names) > 128 * 1024**2:
            raise ValueError("历史网页资源超过 128 MiB，未进行历史重放。")
        with TemporaryDirectory() as temp:
            for name in names:
                target = safe_join(Path(temp), name)
                target.parent.mkdir(exist_ok=True, parents=True)
                target.write_bytes(store.history.blob(pid, files[name]))
            yield Path(temp), evidence_revision(version)
    else:
        root = store.game_dir(pid)
        if project["engine"] == "dsl":
            root, names = root / DSL_WEB, web_build_files(store, pid, revision)
        elif project["engine"] == "web":
            names = public_web_files(store.list_game_files(pid))
        else:
            raise ValueError("当前引擎不支持浏览器画面重建。")
        with staged_web_files(root, names) as path:
            assert_revision(store, pid, revision)
            yield path, revision


def samples(frames, limit=24):
    if len(frames) <= limit:
        return frames
    return [frames[round(i * (len(frames) - 1) / (limit - 1))] for i in range(limit)]


async def capture(services, pid, revision, *, version_id=None, route=None, clip=None):
    store = services.storage
    browser = services.engine_for(store.get_project(pid)).browser()
    if not browser:
        raise ValueError("请安装 Edge 或 Chrome 后再生成画面。")
    if route is None:
        route = PlayScenario(name="复盘画面", width=960, height=640, seed=123, steps=[
            PlayStep(action="wait", duration_ms=450, label="入口画面")])
    # Evaluate the original assertions *after* the run so an early mismatch
    # cannot stop one half of the pair or change the timing of later inputs.
    scripted = route.model_copy(deep=True)
    scripted.record = RecordOptions(fps=8, max_seconds=10) if clip is not None else None
    scripted.seed = route.seed if route.seed is not None else 123
    for index, step in enumerate(scripted.steps):
        step.burst = False
        step.framing = []
        step.capture = index == len(scripted.steps) - 1
        step.expect = None
    async with services.lanes.use("engine"):
        with stage(store, pid, revision, version_id) as (root, identity), TemporaryDirectory() as output:
            report = await run_scenario(browser, root, Path(output), scripted, source_locations=False,
                                        require_performance=False)
            assert_revision(store, pid, revision)
            inputs = [s.action if s.action != "wait" else "key" for s in scripted.steps
                      if s.action in DEVICE_INPUTS[scripted.device] or s.hold]
            if (not report["ok"] or report.get("blocked_requests") or report.get("blocked_inputs")
                    or report.get("control_settle_timeouts") or report["input_actions"] != inputs
                    or not report.get("initial") or len(report["steps"]) != len(scripted.steps)
                    or any(s.get("reloaded") or not s.get("observation") for s in report["steps"])):
                raise ValueError("浏览器未能完整重放路线或画面。" + " ".join(report["errors"])[:180])
            shot = next((s for s in report["screenshots"] if s["step_index"] == len(scripted.steps) - 1), None)
            if not shot:
                raise ValueError("没有可用的结尾画面。")
            jpeg = picture(safe_join(Path(output), shot["file"]).read_bytes())
            if clip is not None:
                recording = report.get("recording") or {}
                for frame in samples(recording.get("frames", [])):
                    data = safe_join(Path(output), frame["file"]).read_bytes()
                    if content_revision(data) != frame["sha256"]:
                        raise ValueError("录制帧校验失败。")
                    clip.append(picture(data, (640, 360)))
    observations = [report["initial"], *(s["observation"] for s in report["steps"])]
    checks = [check_expectation(step.expect, observations[i], observations[i + 1])
              for i, step in enumerate(route.steps) if step.expect]
    states = [state_fields(value) for value in observations]
    fields = states[-1]
    return TrialFrame(revision=identity, passed=sum(bool(c["passed"]) for c in checks), total=len(checks), picture=jpeg,
                      phase=reported_phase(fields)[:60], fields=fields), states


def baseline(store, pid, request):
    item = next((b for b in store.baselines.regression_items(pid) if b["id"] == request.baseline_id), None)
    if not item or item["revision"] != request.baseline_revision:
        raise FileConflictError("选择的路线已变化，请刷新后重试。")
    return usable_route(item)


def scenario_hash(route):
    return content_revision(scenario_key(route.model_dump()).encode())


def usable_route(item):
    route = guard_scenario(item)
    if any(step.allow_blocked for step in route.steps) or not any(world_input(step.model_dump()) for step in route.steps):
        raise ValueError("请选择可实际操作且不含阻止输入测试的路线。")
    if not any(step.expect for step in route.steps):
        raise ValueError("对照实验需要至少一项可验证的断言。")
    return route


async def contrast(services, pid, request):
    store, current = services.storage, request.expected_revision
    route = baseline(store, pid, request)
    if evidence_revision(store.history.get(pid, request.version_id)) == current:
        raise ValueError("请选择不同于当前工程的对照版本。")
    before, a = await capture(services, pid, current, version_id=request.version_id, route=route)
    after, b = await capture(services, pid, current, route=route)
    if baseline(store, pid, request) != route:
        raise FileConflictError("对照过程中路线已改变。")
    fields = sorted(k for k in set(before.fields) | set(after.fields)
                    if (type(before.fields.get(k)), before.fields.get(k)) != (type(after.fields.get(k)), after.fields.get(k)))
    first = next((i for i, (x, y) in enumerate(zip(a, b, strict=True))
                  if any((type(x.get(k)), x.get(k)) != (type(y.get(k)), y.get(k)) for k in set(x) | set(y))), None)
    return TrialPair(before=before, after=after, route=route.name, device=route.device, differences=fields, first_step=first,
                     actions=[info[1][:120] for step in route.steps if (info := world_input(step.model_dump()))],
                     seed=route.seed if route.seed is not None else 123, scenario_sha=scenario_hash(route))
