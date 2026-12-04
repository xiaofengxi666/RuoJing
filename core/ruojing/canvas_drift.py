"""Reconcile saved canvas designs with observations from a revision-pinned DSL playtest."""
import re
import tempfile
from collections import Counter
from contextlib import closing
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .canvas_balance import StrategyCounts
from .canvas_experience import DSL_STRATEGIES, ExperiencePersona, Revision
from .dsl_properties import read_sources
from .runtime.rollout import RunLease
from .storage import FileConflictError, _write_json, new_id

_FILENAME = "canvas-drift.json"
_UPPER_BOUNDS = {"hp", "maxhp", "health", "maxhealth", "lives", "maxlives"}
_ENDING_LABELS = {
    "win": "win", "胜利": "win", "胜利条件": "win", "游戏胜利": "win",
    "lose": "lose", "失败": "lose", "失败条件": "lose", "游戏失败": "lose",
}
_RESULT_KEY = r"[A-Za-z_一-鿿][A-Za-z_0-9一-鿿-]*"
_END_CALL = re.compile(
    rf"""(?:^|[;；\n{{])\s*end\s*\(\s*(?:"([^"\r\n]+)"|'([^'\r\n]+)'|({_RESULT_KEY}))\s*(?=[,)])"""
)

PositiveCount = Annotated[int, Field(gt=0)]
DriftStatus = Literal["drifted", "unreachable", "unchanged", "aligned"]


class DriftModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class DriftRunIn(DriftModel):
    expected_source_revision: Revision
    runs: int = Field(default=6, ge=1, le=50)
    seconds: float = Field(default=30, gt=0, le=120)
    seed: int = Field(default=1, ge=1, le=4294967295)
    persona: ExperiencePersona | None = None


class DriftRange(DriftModel):
    min: float
    max: float

    @model_validator(mode="after")
    def ordered(self):
        if self.min > self.max:
            raise ValueError("实测最小值大于最大值")
        return self


class DriftItem(DriftModel):
    node_id: str | None
    node_title: str
    field: str
    kind: Literal["numeric_drift", "ending_reachability"]
    status: DriftStatus
    designed: float | str
    observed: DriftRange | int
    summary: str


class DriftSummary(DriftModel):
    drifted_count: int = Field(ge=0)
    unreachable_count: int = Field(ge=0)
    unchanged_count: int = Field(ge=0)
    aligned_count: int = Field(ge=0)


class DriftReport(DriftModel):
    id: str
    source_revision: Revision
    runs: int
    seconds: float
    seed: int
    persona: ExperiencePersona | None
    total_episodes: PositiveCount
    observed_states: dict[str, DriftRange]
    observed_entity_properties: dict[str, DriftRange]
    observed_endings: dict[str, PositiveCount]
    items: list[DriftItem]
    summary: DriftSummary


class DriftState(DriftModel):
    source_revision: Revision
    report: DriftReport | None


class _BotObservations(DriftModel):
    states: dict[str, DriftRange]
    entity_properties: dict[str, DriftRange] = Field(validation_alias="entityProperties")
    endings: dict[Annotated[str, Field(min_length=1)], PositiveCount]


def _require_dsl(storage, pid):
    if storage.get_project(pid)["engine"] != "dsl":
        raise ValueError("设计漂移对账仅适用于 DSL 工程，当前引擎未接入无头运行期观测")


def _require_revision(storage, pid, expected):
    if storage.source_revision(pid) != expected:
        raise FileConflictError("工程源码已改变，请按当前版本重新发起设计漂移对账")


def saved(storage, pid) -> DriftReport | None:
    try:
        data = (storage.project_dir(pid) / _FILENAME).read_bytes()
    except FileNotFoundError:
        return None
    return DriftReport.model_validate_json(data)


def latest(storage, pid) -> DriftState:
    _require_dsl(storage, pid)
    with storage._lock:
        return DriftState(source_revision=storage.source_revision(pid), report=saved(storage, pid))


def _observations(result, runs) -> tuple[_BotObservations, int]:
    if not result.ok or result.details.get("bots", {}).get("skipped"):
        raise ValueError(result.log)
    data = result.details.get("balance")
    try:
        observations = _BotObservations.model_validate({key: data[key] for key in ("states", "entityProperties", "endings")})
        stats = [StrategyCounts.model_validate(data["strategies"][name], strict=True) for name in DSL_STRATEGIES]
        truncated = data["truncated"]
    except (KeyError, TypeError, ValidationError) as error:
        raise ValueError("无头试玩缺少有效的运行期数值或结局统计，请更新 DSL 编译器") from error
    runaway = next((diag["message"] for diag in result.diagnostics if diag["code"] == "RJD5005"), None)
    if runaway:
        raise ValueError(f"无头试玩未完成全部对局，{runaway}")
    if truncated or any(s.runs != runs or s.crashed or s.win + s.lose + s.unfinished != s.runs for s in stats):
        raise ValueError("无头试玩未完成全部对局，请缩短时长或减少种子数后重试")
    wins = sum(s.win for s in stats)
    settled = wins + sum(s.lose for s in stats)
    if observations.endings.get("win", 0) != wins or sum(observations.endings.values()) != settled:
        raise ValueError("无头试玩的结局次数与各策略统计不一致，请检查 DSL 编译器版本")
    return observations, sum(s.runs for s in stats)


def numeric_target(node, item) -> str | None:
    target = (item.get("binding") or {}).get("target")
    if target:
        return target if "." in target else f"state.{target}"
    key = item["key"]
    if not key or "." in key:
        return key or None
    if node["type"] != "entity":
        return f"state.{key}"
    owner_key = node.get("source_key") or ""
    owner = node["name"]
    if owner_key.startswith("dsl:owner:"):
        owner = owner_key.removeprefix("dsl:owner:").rsplit(":", 1)[0]
    return f"{owner}.{key}"


def numeric_bounds(field, item):
    lower, upper = item["min"], item["max"]
    key = field.partition(".")[2]
    if upper is None and key.casefold().replace("_", "") in _UPPER_BOUNDS:
        upper = item["value"]
    return lower, upper


def reconcile_number(designed, lower, upper, observed: DriftRange) -> tuple[DriftStatus, str]:
    summary = f"设计 {designed:g}，实测区间 [{observed.min:g}, {observed.max:g}]"
    if lower is not None and observed.min < lower:
        return "drifted", f"{summary}，低于设计下限 {lower:g}"
    if upper is not None and observed.max > upper:
        return "drifted", f"{summary}，超过设计上限 {upper:g}"
    if observed.min == observed.max == designed:
        return "unchanged", f"{summary}，试玩期间观测值未变"
    if lower is None and upper is None and not observed.min <= designed <= observed.max:
        return "drifted", f"{summary}，实测区间未覆盖设计值"
    return "aligned", summary


def _numeric_items(nodes, observations):
    for node in nodes:
        for item in node["data"].get("items", []):
            if item["kind"] != "number":
                continue
            if not (field := numeric_target(node, item)):
                continue
            owner, _, key = field.partition(".")
            observed = observations.states.get(key) if owner == "state" else observations.entity_properties.get(field)
            if observed is None:
                continue

            designed = item["value"]
            lower, upper = numeric_bounds(field, item)
            status, summary = reconcile_number(designed, lower, upper, observed)
            yield DriftItem(node_id=node["id"], node_title=node["name"], field=field, kind="numeric_drift",
                            status=status, designed=designed, observed=observed, summary=summary)


def _end_calls(text):
    return {next(group for group in match.groups() if group is not None) for match in _END_CALL.finditer(text)}


def _ending_keys(node):
    data = node["data"]
    keys = _end_calls(data["then"])
    for statement in re.split(r"[;；\n]", data["then"]):
        if key := _ENDING_LABELS.get(statement.strip().casefold()):
            keys.add(key)
    for action in (data.get("structure") or {}).get("actions", []):
        if action["kind"] != "custom" or action.get("target_ref"):
            continue
        target, value = action["target"], action["value"]
        if target == "end" and re.fullmatch(_RESULT_KEY, value):
            keys.add(value)
        else:
            keys.update(_end_calls(target), _end_calls(value))
    if not keys and (key := _ENDING_LABELS.get(node["name"].casefold())):
        keys.add(key)
    return sorted(keys)


def ending_definitions(nodes):
    definitions = [(node, key) for node in nodes if node["type"] == "rule" and node["data"]["enabled"]
                   for key in _ending_keys(node)]
    if definitions:
        return definitions
    game = next((node for node in nodes if node["type"] == "game"), {"id": None, "name": "标准结局"})
    return [(game, key) for key in ("win", "lose")]


def _ending_items(nodes, endings, total_episodes):
    for node, key in ending_definitions(nodes):
        count = endings.get(key, 0)
        yield DriftItem(node_id=node["id"], node_title=node["name"], field=key, kind="ending_reachability",
                        status="aligned" if count else "unreachable", designed=key, observed=count,
                        summary=f"结局 {key} 在本次 {total_episodes} 局试玩中到达 {count} 次")


async def run(storage, engine, pid, body: DriftRunIn, *, read_canvas, canvas_lock) -> DriftReport:
    _require_dsl(storage, pid)
    revision = body.expected_source_revision
    with closing(RunLease(storage.project_dir(pid) / "runtime" / "canvas-drift")):
        with storage._lock:
            _require_revision(storage, pid, revision)
            sources = read_sources(storage, pid)
        with tempfile.TemporaryDirectory(prefix="rj-drift-") as folder:
            root = Path(folder)
            for name, source in sources.items():
                (root / name).write_bytes(source)
            result = await engine.bots(root, seeds=body.runs, first_seed=body.seed, seconds=body.seconds,
                                       persona=body.persona.dsl_options() if body.persona is not None else None)
        # The canvas save route takes these locks in the same order.
        with canvas_lock, storage._lock:
            _require_revision(storage, pid, revision)
            observed, total = _observations(result, body.runs)
            doc, _ = read_canvas(storage, pid)
            nodes = doc["nodes"] if doc else []
            items = [*_numeric_items(nodes, observed), *_ending_items(nodes, observed.endings, total)]
            counts = Counter(item.status for item in items)
            report = DriftReport(
                id=new_id("drift"), source_revision=revision, runs=body.runs, seconds=body.seconds, seed=body.seed,
                persona=body.persona, total_episodes=total, observed_states=observed.states,
                observed_entity_properties=observed.entity_properties, observed_endings=observed.endings, items=items,
                summary=DriftSummary(drifted_count=counts["drifted"], unreachable_count=counts["unreachable"],
                                     unchanged_count=counts["unchanged"], aligned_count=counts["aligned"]),
            )
            _write_json(storage.project_dir(pid) / _FILENAME, report.model_dump())
            return report
