"""Match one observed world transition to JS functions in two disposable replays."""
import asyncio
import json
import re
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .iteration import ensure_idle
from .playtest_assets import source_manifest
from .playtest_dependencies import DependencyTrace
from .playtesting import HOLD_LEAD_MS, ReplayScenario, ReplayStep, run_scenario
from .preview import ordinary_file
from .runtime.rollout import RunLease
from .storage import FileConflictError
from .verification import assert_revision
from .web_artifact import DSL_ENTRY, DSL_WEB, public_web_files, staged_web_files, web_build_files
from .web_navigation import describe_functions
from .world_evidence import state_fields, world_input
from .world_model import Scalar, _same, world_snapshot
from .world_state import read_state, same_entity


class WorldSourceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    route_id: str = Field(pattern=r"^pt_[a-f0-9]{32}$")
    step: int = Field(ge=1, le=64, strict=True)
    field: str = Field(min_length=1, max_length=500)


class AuthorPosition(BaseModel):
    path: str
    line: int
    column: int


class SourcePosition(AuthorPosition):
    text: str
    author: AuthorPosition | None = None


class SourceFunction(SourcePosition):
    symbol: str | None
    calls: int
    idle_calls: int
    write_site: SourcePosition | None
    displays_output: bool
    input_event: str | None
    references: list[SourcePosition]


class WorldSourceResult(BaseModel):
    revision: str
    dsl: bool = False
    route_id: str
    step: int
    field: str
    action: str
    device: str
    seed: int
    duration_ms: int
    before: Scalar
    after: Scalar
    idle: Scalar
    before_frame: str | None
    after_frame: str | None
    status: Literal["matched", "also_idle", "no_match"]
    shared: int
    matched: int
    candidates: list[SourceFunction]


def _select(store, pid, request):
    model, reports = world_snapshot(store, pid, include_lab=True)
    sample = next((item for link in model.links if link.kind == "observed" and link.target == "state:" + request.field
                   for item in link.samples if item.route == request.route_id and item.step == request.step), None)
    report = next((report for _, report in reports if report["id"] == request.route_id), None)
    if model.revision != request.expected_revision or not sample or not report:
        raise FileConflictError("未找到当前版本可核对的这一步状态变化，请刷新世界模型。")
    return sample, report


def _routes(report, step, *, dsl=False):
    original = ReplayScenario.model_validate(report["scenario"])
    rows = report["steps"][:step]
    prefix = original.steps[:step]
    if (original.entry != (DSL_ENTRY if dsl else "index.html") or original.visual_setup or original.standalone
            or len(rows) != step or len(prefix) != step or report["device"] != original.device
            or any(row.get("reloaded") or item.allow_blocked
                   or ReplayStep.model_validate(row["action"]) != item for row, item in zip(rows, prefix))):
        raise ValueError("这条记录含换页、受控画面或无法核对的操作，请选用本版普通网页试玩。")
    if any(item.at_ms is not None for item in prefix):
        raise ValueError("函数采样可能干扰定时输入，请选用不带定时节拍的试玩。")
    if not world_input(prefix[-1].model_dump()):
        raise ValueError("请选择一次按键、点击或触控操作。")
    steps = [item.model_copy(update=dict(expect=None, burst=False, purpose=None, capture=False, framing=[]))
             for item in prefix]
    seed = original.seed if original.seed is not None else 123
    action = original.trial_scenario(steps).model_copy(update=dict(seed=seed, entry="index.html"))
    duration = steps[-1].duration_ms + (HOLD_LEAD_MS if steps[-1].hold else 0)
    wait = ReplayStep(action="wait", duration_ms=duration, label="同一局面等待")
    return action, action.trial_scenario([*steps[:-1], wait])


def _dsl_positions(store, pid, candidates):
    """Keep the sampled JS position. Only a mapped project source can be opened for editing."""
    from .engines.dsl import _parse_source_map

    root = store.game_dir(pid)
    authors = {name for name in store.revision_files(pid, authoring_only=True) if name.endswith((".rj", ".rj.ts"))}
    lines = {}
    try:
        # The private map belongs to the verified build. Never serve it to the test page.
        path = ordinary_file(root, (DSL_WEB / "src/main.js.map").as_posix())
        if path.stat().st_size <= 2_000_000:
            lines = _parse_source_map(json.loads(path.read_bytes()), root, path.parent)
    except (OSError, ValueError, TypeError, AttributeError, KeyError, IndexError, RecursionError):
        pass
    for hit in candidates:
        for site in (hit, hit.get("write_site"), *hit.get("references", ())):
            if not site:
                continue
            name = site["path"]
            site["path"] = (DSL_WEB / name).as_posix()
            if name != "src/main.js":
                continue
            segments = [s for s in lines.get(site["line"], ()) if s[0] < site["column"]]
            if not segments:
                continue
            _, source, line, column = max(segments, key=lambda seg: seg[0])
            if source in authors and min(line, column) >= 0:
                site["author"] = dict(path=source, line=line + 1, column=column + 1)


def _frame(report, index):
    for shot in report["screenshots"]:
        if (shot.get("step_index") == index and not shot.get("sequence")
                and re.fullmatch(r"[\w.-]+\.(?:png|jpg|webp)", shot.get("file", ""))):
            return report["report_url"].removesuffix("report.json") + shot["file"]
    return None


def _check_replay(page, trace, field, sample, original, *, idle):
    if (not page.get("ok") or not page.get("evaluated") or page.get("blocked_inputs")
            or page.get("blocked_requests") or page.get("control_settle_timeouts")
            or len(page["steps"]) != sample.step or any(row.get("reloaded") for row in page["steps"])):
        raise ValueError("诊断重放未完整执行，请核对游戏加载和输入。")
    if not trace.report("index.html")["complete"]:
        raise ValueError("无法核对诊断页面加载的脚本，已停止定位。")
    last = page["steps"][-1]
    previous = read_state(last.get("before_sample") or {}, {field, *sample.context})
    current = read_state(last.get("observation") or {}, {field})
    before, after = previous.fields, current.fields
    if (not _same(before.get(field), sample.before) or field not in after
            or any(not _same(before.get(key), value) for key, value in sample.context.items())
            or any(key in original and not _same(before.get(key), original[key])
                   for key in ("level", "stage", "levelId", "level_id", "phase"))):
        raise ValueError("重放时操作前的局面或目标字段与记录不符，无法比较。")
    if not idle and not _same(after[field], sample.after):
        raise ValueError("未复现原报告中的状态变化，暂不推荐函数。")
    # The same array slot can belong to a different object after the replay or wait.
    if entity := re.match(r"^entities\.\d+\.", field):
        if not same_entity(field, previous, current):
            raise ValueError("重放时目标实体缺少唯一标识或已更换，无法比较。")
        for suffix in ("id", "type"):
            key = entity.group() + suffix
            if key not in original or type(original[key]) is not type(before.get(key)) or original[key] != before.get(key):
                raise ValueError("重放时目标实体已更换，无法比较同一对象的状态。")
    return after[field]


async def trace_world_step(services, pid, request):
    store = services.storage
    project = store.get_project(pid)
    dsl = project["engine"] == "dsl"
    if not dsl and project["engine"] != "web":
        raise ValueError("从试玩定位源码目前只支持 Web 和 DSL 网页。")
    revision = request.expected_revision
    with closing(RunLease(store.project_dir(pid) / "runtime" / "project")):
        ensure_idle(store, pid)
        assert_revision(store, pid, revision)
        sample, report = await asyncio.to_thread(_select, store, pid, request)
        action, wait = _routes(report, sample.step, dsl=dsl)
        original = state_fields(report["steps"][sample.step - 2]["observation"] if sample.step > 1 else report["initial"],
                                {request.field})
        browser = services.engine_for(project).browser()
        if not browser:
            raise ValueError("请先在设置中配置 Edge 或 Chrome，才能重放定位。")
        game = store.game_dir(pid)
        files = web_build_files(store, pid, revision) if dsl else public_web_files(store.list_game_files(pid))
        with staged_web_files(game / DSL_WEB if dsl else game, files) as root, TemporaryDirectory() as output:
            manifest = await asyncio.to_thread(source_manifest, root)

            async def replay(route, *, idle):
                trace = DependencyTrace(manifest, sample_step=sample.step - 1)
                target = Path(output) / ("idle" if idle else "action")
                async with services.lanes.use("engine"):
                    ensure_idle(store, pid)
                    assert_revision(store, pid, revision)
                    page = await run_scenario(browser, root, target, route, allowed_files=manifest,
                                              dependency_trace=trace, source_locations=False,
                                              capture_frames=False, require_performance=False)
                return trace, _check_replay(page, trace, request.field, sample, original, idle=idle)

            active, observed = await replay(action, idle=False)
            background, idle_value = await replay(wait, idle=True)
            common = active.functions.keys() & background.functions.keys()
            result = dict(matched=0, candidates=[])
            if _same(idle_value, observed):
                status = "also_idle"
            else:
                if active.functions:
                    result = await describe_functions(
                        services.settings, root, active, background, request.field, action.steps[-1])
                    if dsl:
                        await asyncio.to_thread(_dsl_positions, store, pid, result["candidates"])
                status = "matched" if result["candidates"] else "no_match"
        ensure_idle(store, pid)
        if dsl and web_build_files(store, pid, revision) != files:
            raise FileConflictError("定位期间 DSL 构建发生变化，请重新导出后复测。")
        assert_revision(store, pid, revision)
        return WorldSourceResult(revision=revision, dsl=dsl, route_id=request.route_id, step=sample.step, field=request.field,
                                 action=world_input(action.steps[-1].model_dump())[1], device=action.device,
                                 seed=action.seed, duration_ms=wait.steps[-1].duration_ms, shared=len(common),
                                 before=sample.before, after=sample.after, idle=idle_value, status=status,
                                 before_frame=_frame(report, sample.step - 2), after_frame=_frame(report, sample.step - 1),
                                 **result)
