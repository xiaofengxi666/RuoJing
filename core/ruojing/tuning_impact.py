"""Read-only Web tuning impact. A matching state path is a reason to replay, never a verdict."""
import asyncio
import hashlib
import logging
import re
from time import perf_counter
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictFloat

from . import web_navigation
from .acceptance import contract_hash
from .canvas_impact import _downstream
from .engines.web import _WebDocument
from .game_tuning import TuningParameter, read_tuning
from .storage import FileConflictError
from .world.evidence import world_input

Revision = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class TuningImpactRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    expected_revision: Revision
    expected_canvas_revision: Revision | None
    parameter: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    value: StrictFloat


class TuningReview(TuningImpactRequest):
    snapshot: Revision


class TuningComparison(BaseModel):
    expression: str
    before: bool
    after: bool


class TuningRead(BaseModel):
    path: str
    line: int
    column: int
    fields: list[str]
    rules: list[str]
    comparison: TuningComparison | None


class ImpactDesign(BaseModel):
    source: str
    target: str
    name: str
    reason: str


class ImpactCheck(BaseModel):
    baseline_id: str
    revision: int
    name: str
    device: str
    seed: int | None
    step: int
    label: str
    input_label: str
    duration_ms: int | None
    field: str
    operator: str
    value: bool | float | str | None
    threshold_changed: bool


class ImpactDecision(BaseModel):
    id: str
    revision: int
    text: str


class TuningImpact(BaseModel):
    revision: str
    canvas_revision: str | None
    snapshot: str
    parameter: TuningParameter
    proposed: float
    reads: list[TuningRead]
    design: list[ImpactDesign]
    checks: list[ImpactCheck]
    baseline_count: int
    decisions: list[ImpactDecision]
    warnings: list[str]


class _InlineScripts(_WebDocument):
    """Retain original editor coordinates for each executable inline script body."""

    def __init__(self, text):
        super().__init__()
        self.starts = []
        self.lines = text.split("\n")
        self.feed(text)
        self.close()

    def handle_data(self, data):
        if self._script == [] and data:
            line, offset = self.getpos()
            column = len(self.lines[line - 1][:offset].encode("utf-16-le")) // 2 + 1
            self.starts.append((line, column))
        super().handle_data(data)


def _sources(root, allowed=lambda _: True, *, source_hash=None):
    files = web_navigation._snapshot(root, allowed, suffixes=(*web_navigation.SCRIPT_TYPES, ".html", ".htm"),
                                     source_hash=source_hash)
    if files is None:
        raise ValueError("源码过大或格式不受支持，无法完整分析。")
    origins = {}
    for path in list(files):
        if not path.lower().endswith((".html", ".htm")):
            continue
        page = _InlineScripts(files.pop(path))
        starts = iter(page.starts)
        for index, (text, _) in enumerate(page.scripts):
            if not text:
                continue
            line, column = next(starts)
            # The virtual file stays in the document's folder to resolve relative imports.
            virtual = f"{path}.__inline_{index}.js"
            if virtual in files or len(files) >= web_navigation.MAX_SCAN_FILES:
                raise ValueError("内联脚本数量超限或路径冲突，无法完整分析。")
            origins[virtual] = dict(path=path, line=line, column=column)
            files[virtual] = text
    return files, origins


async def analyze_sources(runtime, root, scope, impact, *, allowed=lambda _: True):
    started = perf_counter()
    digest = hashlib.sha256()
    files, origins = await asyncio.to_thread(_sources, root, allowed, source_hash=digest)
    logging.getLogger(__name__).debug("static source read_ms=%.1f files=%d", (perf_counter() - started) * 1000, len(files))
    if not files and "world" not in impact and "catalog" not in impact:
        return dict(reads=[], warnings=["未找到可解析的 Web 脚本。"])
    return await web_navigation.cached_analysis(runtime, root, scope, digest.digest(), files, dict(impact, origins=origins))


async def _analyse(settings, root, parameter, proposed, pid):
    runtime = web_navigation._runtime(settings)
    if not runtime:
        return [], ["本机缺少 Node.js 或 TypeScript，未分析代码。"]
    try:
        query = dict(parameter=parameter.id, before=parameter.value, after=proposed)
        result = await analyze_sources(runtime, root, (pid, "creator"), query)
        if "unavailable" in result:
            return [], ["本地语义分析未完成，需人工检查。"]
        return [TuningRead.model_validate(item) for item in result["reads"]], result["warnings"]
    except (OSError, ValueError, TimeoutError, AssertionError):
        return [], ["未能解析当前源码，可能超出扫描范围、格式不受支持或解析超时。"]


def _design(canvas, parameter, warnings):
    if not canvas:
        return [], set()
    nodes = {node["id"]: node for node in canvas["nodes"] if node["data"].get("enabled", True)}
    fields = {f"{key}/{item['id']}": item for key, node in nodes.items()
              for item in node["data"].get("actions" if node["type"] == "input" else "items", ())}
    roots = [key for key, item in fields.items() if (item.get("binding") or {}).get("parameter") == parameter.id]
    if not roots:
        return [], set()
    if any(fields[key]["binding"]["expected"] != parameter.value for key in roots):
        warnings.append("画布绑定的预期值已偏离当前配表，请核对后再制作。")
    links, truncated = _downstream(nodes, canvas["edges"], fields, roots)
    if truncated or len(roots) > 30:
        warnings.append("画布关系达到追踪上限，仅展示部分影响。")
    design = []
    states = set()

    def add(source, target, reason):
        owner, _, item = target.partition("/")
        name = nodes[owner]["name"]
        if item:
            name += " · " + fields[target]["label"]
            states.add(f"canvasState.{owner}.{item}")
        design.append(ImpactDesign(source=source, target="canvas:" + target, name=name, reason=reason))

    for root in roots[:30]:
        add("tuning:" + parameter.id, root, "参数绑定")
    for link in links:
        add("canvas:" + link["source"], link["target"], link["reason"])
    return design, states


def _checks(baselines, reads, fields):
    crossed = set()
    for read in reads:
        fields.update(read.fields)
        if read.comparison and read.comparison.before != read.comparison.after:
            crossed.update(read.fields)
    checks = []
    for baseline in baselines:
        scenario = baseline["scenario"]
        for i, step in enumerate(scenario["steps"], 1):
            expect = step.get("expect")
            if not expect or expect.get("source", "state") != "state":
                continue
            targets = [(expect.get("path", "phase"), expect.get("operator", "equals"), expect.get("value"))]
            targets.extend((key, "equals", value) for key, value in (expect.get("win_guard") or {}).items())
            for key, operator, value in targets:
                if key not in fields:
                    continue
                action = world_input(step)
                control = action[1] if action else "等待" if step["action"] == "wait" else "观察"
                checks.append(ImpactCheck(baseline_id=baseline["id"], revision=baseline["revision"],
                    name=scenario["name"], device=scenario["device"], seed=scenario.get("seed"),
                    step=i, label=step.get("label", ""), input_label=control,
                    duration_ms=None if step["action"] == "inspect" else step.get("duration_ms"),
                    field=key, operator=operator, value=value,
                    threshold_changed=key in crossed))
    return sorted(checks, key=lambda check: not check.threshold_changed)


def _decisions(services, pid, parameter):
    # Explicit node references in author decisions only. Never infer intent from a similar name.
    if not services.settings.get("memory.enabled", True):
        return []
    memory = services.storage.memory
    anchor = re.compile(r"(?<![\w:])tuning:" + re.escape(parameter) + r"(?![a-zA-Z0-9_])", re.ASCII)
    rows = [item for item in memory.context_items(pid)
            if item["kind"] == "decision" and item["source"] == "user" and item["state"] == "active"
            and item["enabled"] and anchor.search(item["text"])]
    stale, _ = memory.version_flags(pid, rows)
    return [ImpactDecision(id=row["id"], text=row["text"], revision=row["revision"])
            for row in reversed(rows) if row["id"] not in stale]


def _inputs(services, pid, request, *, check_game=True):
    from .canvas_api import _read
    from .tools.canvas import EXCLUDED_TYPES

    store = services.storage
    started = perf_counter()
    if store.get_project(pid)["engine"] != "web":
        raise ValueError("参数影响预查仅支持 Web 项目。")
    canvas, revision = _read(store, pid)
    if not any(node["type"] not in EXCLUDED_TYPES for node in (canvas or {}).get("nodes", ())):
        canvas, revision = None, None
    if (revision != request.expected_canvas_revision
            or check_game and store.game_revision(pid, verify_content=True) != request.expected_revision):
        raise FileConflictError("工程或画布已变化，请刷新概览后重新预查。")
    baselines = store.baselines.regression_items(pid)
    decisions = _decisions(services, pid, request.parameter)
    snapshot = contract_hash(dict(analyzer=1, project=pid, change=request.model_dump(exclude={"snapshot"}), baselines=baselines,
                                  decisions=[item.model_dump() for item in decisions]))
    logging.getLogger(__name__).debug("impact inputs verify_ms=%.1f", (perf_counter() - started) * 1000)
    return snapshot, canvas, baselines, decisions


def verify_review_context(services, pid, review):
    """Recheck non-file inputs while resuming a partially published, journaled file batch."""
    request = TuningReview.model_validate(review)
    if _inputs(services, pid, request, check_game=False)[0] != request.snapshot:
        raise FileConflictError("体验锁或关联决定已变化，请重新预查。")


def verify_review(services, pid, review):
    """Check original inputs, including the published tree when a run uses a staging directory."""
    request = TuningReview.model_validate(review)
    store = services.storage
    try:
        if _inputs(services, pid, request)[0] != request.snapshot:
            raise FileConflictError("体验锁或关联决定已变化，请重新预查。")
        if store.game_dir(pid) != store.published_game_dir(pid):
            with store.use_game_dir(pid, store.published_game_dir(pid)):
                if _inputs(services, pid, request)[0] != request.snapshot:
                    raise FileConflictError("正式版本已变化，请重新预查。")
    except OSError:
        raise FileConflictError("无法核对最新工程，请重新预查。") from None
    return request


async def tuning_impact(services, pid, request: TuningImpactRequest) -> TuningImpact:
    store = services.storage
    snapshot, canvas, baselines, decisions = await asyncio.to_thread(_inputs, services, pid, request)
    try:
        tuning, _, file_sha = read_tuning(store, pid)
    except FileNotFoundError:
        raise ValueError("工程根目录缺少 tuning.json，无法预查。") from None
    tuning.with_values({request.parameter: request.value})
    parameter = next(row for row in tuning.parameters if row.id == request.parameter)
    if request.value == parameter.value:
        raise ValueError("拟改值与当前值相同，请选择不同的值。")
    reads, warnings = await _analyse(services.settings, store.game_dir(pid), parameter, request.value, pid)
    if not reads:
        warnings.append("没有定位到明确的参数读取位置，不能排除动态访问或自定义加载方式。")
    design, fields = _design(canvas, parameter, warnings)
    try:
        checks = _checks(baselines, reads, fields)
    except (KeyError, TypeError, AttributeError, ValueError):
        raise ValueError("体验锁记录无效，请检查项目回归基线。") from None
    latest = await asyncio.to_thread(_inputs, services, pid, request)
    if latest[0] != snapshot or read_tuning(store, pid)[2] != file_sha:
        raise FileConflictError("预查期间配表、基线或决定已变化，请重新预查。")
    if len(decisions) > 6:
        warnings.append("仅显示最近六条关联决定。")
    return TuningImpact(revision=request.expected_revision, canvas_revision=request.expected_canvas_revision,
                        snapshot=snapshot, parameter=parameter, proposed=request.value, reads=reads,
                        design=design, checks=checks, baseline_count=len(baselines),
                        decisions=decisions[:6], warnings=warnings)
