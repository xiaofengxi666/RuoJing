"""On-demand source references and comparable state changes for one Web graph node."""
import asyncio
from itertools import combinations
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from . import web_navigation
from .game_tuning import read_tuning
from .storage import FileConflictError
from .tuning_impact import Revision, analyze_sources
from .world_evidence import world_input
from .world_experiments import WorldExperimentPlan, prepare_experiments
from .world_model import Scalar, _same, world_snapshot
from .world_state import LEVEL_FIELDS, read_state, same_entity

PREFIXES = ("state:", "tuning:", "key:", "hold:", "click:", "touch:")


class WorldBindingsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: Revision
    expected_canvas_revision: Revision | None
    node_id: str = Field(min_length=1, max_length=256)


class WorldExperimentRequest(WorldBindingsRequest):
    plan_id: Revision
    compare_idle: bool = Field(False, strict=True)


class WorldCodeSite(BaseModel):
    kind: Literal["expose", "write", "config", "read", "key", "listener", "selector"]
    path: str
    line: int = Field(ge=1)
    column: int = Field(ge=1)
    symbol: str | None
    event: str | None
    fields: list[str]
    rules: list[str]


class TransitionResult(BaseModel):
    after: Scalar
    count: int
    route: str
    step: int


class WorldTransition(BaseModel):
    action: str
    device: str
    duration_ms: int
    before: Scalar
    context: dict[str, Scalar]
    missing: list[str]
    outcomes: list[TransitionResult]


class WorldContrast(BaseModel):
    field: str
    seed: int
    first: int
    second: int


class WorldBindings(BaseModel):
    revision: str
    canvas_revision: str | None
    node_id: str
    sites: list[WorldCodeSite]
    transitions: list[WorldTransition]
    comparable_count: int
    unknown_count: int
    warnings: list[str]
    contrast: WorldContrast | None = None
    experiments: list[WorldExperimentPlan] = Field(default_factory=list)

    def expert_view(self):
        groups = self.transitions[:3]
        # Keep both references in the compact view, even if a candidate was ranked lower.
        if self.contrast:
            groups = [self.transitions[i] for i in (self.contrast.first, self.contrast.second)]
        experiments = []
        for p in self.experiments:
            if not p.result or p.result.status not in {"changed", "same"}:
                continue
            record = dict(condition=p.condition, route=p.route, step=p.step, status=p.result.status,
                          source=[p.path, p.line, p.column], action=p.action, seed=p.seed, target=p.target,
                          before=p.before, control=[p.control_value, p.result.control[0].after],
                          variant=[p.test_value, p.result.variant[0].after])
            if p.limit_field:
                record["threshold"] = [p.limit_field, p.limit_value]
            if p.rule and p.result.control[0].rule and p.result.variant[0].rule:
                record["rule"] = dict(**p.rule.model_dump(), control=p.result.control[0].rule.model_dump(),
                                      variant=p.result.variant[0].rule.model_dump())
            if idle := p.result.idle:
                record["idle"] = dict(status=idle.status, control=[r.after for r in idle.control],
                                      variant=[r.after for r in idle.variant])
            experiments.append(record)
        return dict(
            guide="静态位置是候选线索，listener 仅匹配事件类型。观测分组不能证明因果。边界对照仅为副本诊断，不计入验收。仅 idle.status=supported 支持本次操作下的局部影响，counterexample 表示条件翻转但目标相同。编辑前先读取原文件。",
            boundary_experiments=experiments[:2],
            sites=[site.model_dump() for site in self.sites[:6]],
            comparable_count=self.comparable_count, unknown_count=self.unknown_count,
            transitions=[dict(**group.model_dump(exclude={"outcomes"}), outcomes=[o.model_dump() for o in group.outcomes[:3]])
                         for group in groups],
            contrast_field=self.contrast.field if self.contrast else None,
            truncated=(len(experiments) > 2 or len(self.sites) > 6 or len(self.transitions) > len(groups)
                       or any(len(g.outcomes) > 3 for g in groups)),
            warnings=self.warnings[:3])


def _typed(value):
    # False and 0 compare equal as Python dict keys but represent distinct game states.
    return isinstance(value, bool), value


def _contrast(groups, reads, reports):
    """Suggest one pair to replay. No assertion that the different field caused the change."""
    scenarios = {report["id"]: report["scenario"] for _, report in reports}
    for (i, a), (j, b) in combinations(enumerate(groups), 2):
        if (a.missing or b.missing or len(a.outcomes) != 1 or len(b.outcomes) != 1
                or (a.action, a.device, a.duration_ms) != (b.action, b.device, b.duration_ms)
                or not _same(a.before, b.before) or _same(a.outcomes[0].after, b.outcomes[0].after)
                or a.context.keys() != b.context.keys()):
            continue
        diff = [k for k in a.context if not _same(a.context[k], b.context[k])]
        if len(diff) != 1 or diff[0] not in reads:
            continue
        left, right = (scenarios[g.outcomes[0].route] for g in (a, b))
        if left.get("seed") is None or any(left.get(k) != right.get(k) for k in ("seed", "width", "height", "entry")):
            continue
        return WorldContrast(field=diff[0], seed=left["seed"], first=i, second=j)


def _transitions(result, reports):
    """Regroup original inputs, never the graph's per-outcome display samples."""
    field = result.node_id.removeprefix("state:")
    reads = sorted({name for site in result.sites if site.kind == "write" for name in site.fields})
    if len(reads) > 8:
        result.warnings.append("分组仅采用前 8 个代码读取字段及关卡和阶段。")
    context = list(dict.fromkeys(["phase", *LEVEL_FIELDS, *reads[:8]]))
    if field.startswith("entities."):
        owner = ".".join(field.split(".")[:2])
        context = list(dict.fromkeys([*context, owner + ".type", owner + ".id"]))
    required = {field, *context}
    groups = {}
    for _, report in reports:
        reading = read_state(report["initial"], required)
        for index, row in enumerate(report["steps"], 1):
            previous, reading = reading, read_state(row["observation"], required)
            before, current = previous.fields, reading.fields
            action = world_input(row["action"])
            if not action:
                continue
            if (row.get("reloaded") or field not in before or field not in current
                    or not same_entity(field, previous, reading)):
                result.unknown_count += 1
                continue
            result.comparable_count += 1
            values = {k: before[k] for k in context if k != field and k in before}
            duration = row["action"].get("duration_ms", 150)
            key = (action[0], report["device"], duration, _typed(before[field]),
                   tuple((k, _typed(v)) for k, v in values.items()))
            if key not in groups:
                groups[key] = WorldTransition(action=action[0], device=report["device"], duration_ms=duration,
                                              before=before[field], context=values,
                                              missing=[name for name in reads[:8] if name not in values], outcomes=[])
            group = groups[key]
            after = current[field]
            outcome = next((o for o in group.outcomes if _same(o.after, after)), None)
            if outcome:
                outcome.count += 1
            else:
                group.outcomes.append(TransitionResult(after=after, count=1, route=report["id"], step=index))

    def rank(group):
        return (len(group.outcomes) < 2, all(_same(o.after, group.before) for o in group.outcomes),
                -sum(o.count for o in group.outcomes))

    result.transitions = sorted(groups.values(), key=rank)[:12]
    if reads and len(reads) <= 8 and not result.warnings:
        result.contrast = _contrast(result.transitions, reads, reports)
    if len(groups) > len(result.transitions):
        result.warnings.append(f"共有 {len(groups)} 组可比输入，优先展示结果分叉或有变化的 12 组。")
    if any(len(group.outcomes) > 1 for group in result.transitions):
        result.warnings.append("相同分组下观察到不同结果，请核对缺失状态、随机种子和输入时机。")


def _action(node_id, reports, baselines):
    if node_id.startswith(("key:", "hold:")):
        return dict(code=node_id.split(":", 1)[1].split("+")[-1])
    # Click IDs are opaque. Recover the recorded selector, never parse a translated node label.
    for source in [*(r for _, r in reports), *baselines]:
        for step in source["scenario"].get("steps", ()):
            target = world_input(step)
            if target and target[0] == node_id and step.get("selector"):
                return dict(action=step["action"], selector=step["selector"])


async def _locate(services, pid, result, reports, baselines, allowed, role):
    runtime = web_navigation._runtime(services.settings)
    if not runtime:
        result.warnings.append("本机缺少 Node.js 或 TypeScript，无法解析源码。")
        return
    store = services.storage
    node_id = result.node_id
    parameter = None
    if node_id.startswith("tuning:"):
        if not allowed("tuning.json"):
            result.warnings.append("当前任务不可读取调参表。")
            return
        _, raw, _ = await asyncio.to_thread(read_tuning, store, pid)
        parameter = node_id.removeprefix("tuning:")
        query = dict(config=raw.decode("utf-8-sig"))
    elif node_id.startswith("state:"):
        query = dict(field=node_id.removeprefix("state:"))
    else:
        query = _action(node_id, reports, baselines)
        if not query:
            result.warnings.append("坐标输入缺少可核对的元素选择器，请从实测步骤定位源码。")
            return
        if "code" in query and "+" in node_id:
            result.warnings.append("组合按键只定位最后一个键，请核对其他按键的按住条件。")
    data = await analyze_sources(runtime, store.game_dir(pid), (pid, role),
                                 dict(parameter=parameter, world=query), allowed=allowed)
    if "unavailable" in data:
        result.warnings.append("本地语义分析未完成，请检查脚本和解析环境。")
        return
    result.sites = [WorldCodeSite.model_validate(site) for site in data["sites"]]
    result.warnings.extend(data["warnings"])
    if query.get("field") and not result.warnings:
        return data.get("probes", [])


async def node_bindings(services, pid, model, reports, node_id, *, allowed=lambda _: True, frozen=False, role="creator"):
    from .tools.canvas import freeze_canvas_snapshot

    store = services.storage
    if not any(n.id == node_id for n in model.nodes):
        raise FileConflictError("当前版本没有该节点，请刷新世界模型。")
    if not node_id.startswith(PREFIXES):
        raise ValueError("请选择实测状态、操作或调参表参数。")
    baselines = store.baselines.regression_items(pid)
    result = WorldBindings(revision=model.revision, canvas_revision=model.canvas_revision, node_id=node_id,
                           sites=[], transitions=[], comparable_count=0, unknown_count=0, warnings=[])
    probes = None
    try:
        probes = await _locate(services, pid, result, reports, baselines, allowed, role)
    except (OSError, ValueError, TimeoutError, AssertionError):
        result.warnings.append("未能完整读取或解析工程，无法提供可靠的源码位置。")
    if node_id.startswith("state:"):
        await asyncio.to_thread(_transitions, result, reports)
        if probes:
            result.experiments = await asyncio.to_thread(prepare_experiments, store, pid, result, probes, reports)
    if (await asyncio.to_thread(store.game_revision, pid, verify_content=True) != model.revision
            or store.baselines.regression_items(pid) != baselines
            or not frozen and (freeze_canvas_snapshot(store, pid) or {}).get("revision") != model.canvas_revision):
        raise FileConflictError("分析期间工程、画布或基线已变化，请刷新世界模型。")
    return result


async def inspect_bindings(services, pid, request):
    store = services.storage
    if store.get_project(pid)["engine"] != "web":
        raise ValueError("源码关联目前仅支持 Web 游戏。")
    model, reports = await asyncio.to_thread(world_snapshot, store, pid, include_lab=True)
    if model.revision != request.expected_revision or model.canvas_revision != request.expected_canvas_revision:
        raise FileConflictError("工程或画布已更新，请刷新世界模型。")
    return await node_bindings(services, pid, model, reports, request.node_id)
