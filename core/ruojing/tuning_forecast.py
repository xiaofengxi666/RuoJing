"""Read-only joint tuning estimates. No review token, approval, or write path."""
import asyncio
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictFloat

from . import web_navigation
from .game_tuning import read_tuning
from .storage import FileConflictError
from .tuning_impact import (ImpactCheck, ImpactDesign, Revision, TuningComparison, TuningRead, _checks,
                            _design, analyze_sources)


class ForecastRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    expected_revision: Revision
    expected_canvas_revision: Revision | None
    values: dict[Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")],
                 StrictFloat | tuple[StrictFloat, StrictFloat]] = Field(min_length=1, max_length=24)


class ForecastSite(BaseModel):
    path: str
    line: int
    column: int
    text: str


class ForecastRow(ForecastSite):
    parameters: list[str]
    hops: list[ForecastSite]
    fields: list[str]
    rules: list[str]
    comparison: bool
    status: Literal["changed", "possible", "unchanged", "unknown"]
    before: bool | None
    after: bool | None
    before_range: tuple[float, float] | None
    after_range: tuple[float, float] | None


class TuningForecast(BaseModel):
    revision: str
    canvas_revision: str | None
    proposed: dict[str, tuple[float, float]]
    rows: list[ForecastRow]
    design: list[ImpactDesign]
    checks: list[ImpactCheck]
    warnings: list[str]


def _inputs(store, pid, request):
    from .canvas_api import _read
    from .tools.canvas import EXCLUDED_TYPES

    if store.get_project(pid)["engine"] != "web":
        raise ValueError("联合推演仅支持带配表的 Web 项目。")
    if store.game_revision(pid, verify_content=True) != request.expected_revision:
        raise FileConflictError("工程已变化，请刷新后重新推演。")
    canvas, revision = _read(store, pid)
    if not any(node["type"] not in EXCLUDED_TYPES for node in (canvas or {}).get("nodes", ())):
        canvas, revision = None, None
    if revision != request.expected_canvas_revision:
        raise FileConflictError("画布已变化，请重新推演。")
    document, _, digest = read_tuning(store, pid)
    return document, digest, canvas, store.baselines.regression_items(pid)


async def forecast_tuning(services, pid, request):
    store = services.storage
    inputs = await asyncio.to_thread(_inputs, store, pid, request)
    document, _, canvas, baselines = inputs
    current = {row.id: row.value for row in document.parameters}
    proposed = {key: value if isinstance(value, tuple) else (value, value) for key, value in request.values.items()}
    for index in (0, 1):
        document.with_values({k: pair[index] for k, pair in proposed.items()})
    if any(low > high for low, high in proposed.values()):
        raise ValueError("拟改区间下限不能大于上限。")
    if all(low == high == current[key] for key, (low, high) in proposed.items()):
        raise ValueError("请至少调整一个参数。")
    warnings, rows = [], []
    runtime = web_navigation._runtime(services.settings)
    if runtime:
        try:
            query = dict(forecast=dict(current=current, proposed=proposed))
            result = await analyze_sources(runtime, store.game_dir(pid), (pid, "creator"), query)
            rows = [ForecastRow.model_validate(item) for item in result.get("rows", ())]
            warnings.extend(result.get("warnings", ()))
        except (OSError, ValueError, TimeoutError, AssertionError):
            warnings.append("静态分析未完成，无法判断条件是否变化。")
    if not rows:
        warnings.append("未定位到可推演的表达式。请核对 Node、TypeScript 和参数读取方式。")
    fields, design = set(), {}
    for parameter in document.parameters:
        if parameter.id in proposed:
            links, keys = _design(canvas, parameter, warnings)
            fields.update(keys)
            design.update({(item.source, item.target): item for item in links})
    reads = [TuningRead(path=row.path, line=row.line, column=row.column, fields=row.fields, rules=row.rules,
                        comparison=TuningComparison(expression=row.text, before=row.before, after=row.after)
                        if row.status == "changed" else None) for row in rows]
    checks = _checks(baselines, reads, fields)
    if await asyncio.to_thread(_inputs, store, pid, request) != inputs:
        raise FileConflictError("推演时配表、画布或体验锁发生变化，请重新推演。")
    return TuningForecast(revision=request.expected_revision, canvas_revision=request.expected_canvas_revision,
                          proposed=proposed, rows=rows, design=list(design.values()), checks=checks,
                          warnings=list(dict.fromkeys(warnings)))
