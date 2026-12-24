"""Source-guided numeric boundary trials. Only disposable copies receive a probe."""
import asyncio
import json
import math
import re
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr

from .iteration import ensure_idle
from .playtest_assets import source_manifest
from .playtest_dependencies import DependencyTrace
from .playtesting import HOLD_LEAD_MS, OBSERVE, ReplayScenario, ReplayStep, run_scenario
from .preview import ordinary_file
from .runtime.rollout import RunLease
from .storage import FileConflictError, _write_json, safe_join
from .tuning_impact import Revision
from .verification import assert_revision
from .web_artifact import is_public_web_file, public_web_files, staged_web_files
from .world_evidence import INVALID_RECORD, world_input
from .world_model import Scalar, _same
from .world_source import _routes
from .world_state import read_state, same_entity

MAX_PLANS = 8
MAX_HISTORY = 16
MAX_PREFIX_MS = 20_000


class WorldConditionCounts(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    true_count: int = Field(ge=0)
    false_count: int = Field(ge=0)


class WorldTrial(WorldConditionCounts):
    after: Scalar
    state_sha: Revision
    rule: WorldConditionCounts | None = None


class WorldIdleComparison(BaseModel):
    """Repeat both values without the last input. A wait is never an acceptance run."""
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    before: Scalar
    control: list[WorldTrial] = Field(min_length=2, max_length=2)
    variant: list[WorldTrial] = Field(min_length=2, max_length=2)
    status: Literal["supported", "counterexample", "also_idle", "unstable", "inconclusive"]


class WorldExperimentResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_id: Revision
    created_at: str
    status: Literal["changed", "same", "not_reached", "not_crossed", "unstable"]
    control: list[WorldTrial] = Field(min_length=2, max_length=2)
    variant: list[WorldTrial] = Field(min_length=2, max_length=2)
    idle: WorldIdleComparison | None = None


class WorldRuleGuard(BaseModel):
    path: Literal["src/rules.js"]
    line: int = Field(ge=1)
    column: int = Field(ge=1)
    action: str


class WorldExperimentPlan(BaseModel):
    id: Revision
    route: str
    step: int
    action: str
    device: str
    duration_ms: int
    seed: int
    target: str
    before: Scalar
    original: Scalar
    field: str
    control_value: int | float
    test_value: int | float
    condition: str
    limit_field: str | None = None
    limit_value: int | float | None = None
    rule: WorldRuleGuard | None = None
    path: str
    line: int
    column: int
    result: WorldExperimentResult | None = None

    # Only the server may supply an AST span and the verified input sequence.
    _probe: dict = PrivateAttr()
    _report: dict = PrivateAttr()


def _digest(data):
    return sha256(json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _opposite(value, probe):
    """Choose the threshold itself or its neighbour on the other side."""
    limit, op = probe["limit"], probe["op"]
    if probe["reversed"]:
        op = {"<": ">", ">": "<", "<=": ">=", ">=": "<="}.get(op, op)
    if op in ("<", ">="):
        direction = 0 if value < limit else -1
    elif op in (">", "<="):
        direction = 0 if value > limit else 1
    else:
        direction = 0 if value != limit else (-1 if limit > 0 else 1)
    if not direction:
        return limit
    if type(value) is int and type(limit) is int:
        return limit + direction
    return math.nextafter(limit, math.inf * direction)


def _observable(obs):
    return isinstance(obs.get("state"), dict) and not obs.get("nonfinite") and not obs.get("stateError")


def _number(value):
    return type(value) in (int, float) and abs(value) < 2**53


def _matches_environment(route, environment):
    mobile = route.device == "mobile"
    return (environment.get("seed") == route.seed
            and environment.get("width") == (route.width or (390 if mobile else 1440))
            and environment.get("height") == (route.height or (844 if mobile else 900)))


def _inputs(report):
    """Admit the same ordinary inputs as source tracing, including unchanged outcomes."""
    try:
        route = ReplayScenario.model_validate(report["scenario"])
        if (route.seed is None or route.entry != "index.html" or route.visual_setup or route.standalone
                or route.device != report["device"] or not _observable(report["initial"])
                or len(route.steps) != len(report["steps"])):
            return
        environment = report.get("capture_environment")
        if environment and not _matches_environment(route, environment):
            return
        elapsed = 0
        before = report["initial"]
        for step, (item, row) in enumerate(zip(route.steps, report["steps"]), 1):
            elapsed += item.duration_ms + 150 + (HOLD_LEAD_MS if item.hold else 0)
            if (elapsed > MAX_PREFIX_MS or item.at_ms is not None or item.allow_blocked or row.get("reloaded")
                    or ReplayStep.model_validate(row["action"]) != item or not _observable(row["observation"])):
                return
            if action := world_input(row["action"]):
                yield step, item, action, before, row["observation"]
            before = row["observation"]
    except INVALID_RECORD:
        return


def proposals(bindings, probes, reports):
    """Prefer a recorded check on the target and a condition stable across that input."""
    if not probes:
        return []
    target = bindings.node_id.removeprefix("state:")
    candidates = {}
    required = {target, *(p["field"] for p in probes), *(p["limitField"] for p in probes if "limitField" in p)}
    for _, report in reports:
        if not re.fullmatch(r"pt_[0-9a-f]{32}", report["id"]):
            continue
        for index, item, action, before, after in _inputs(report):
            previous, current = read_state(before, required), read_state(after, required)
            start, end = previous.fields, current.fields
            if target not in start or target not in end or not same_entity(target, previous, current):
                continue
            checked = item.expect and item.expect.source == "state" and item.expect.path == target
            for source in probes:
                field = source["field"]
                value = start.get(field)
                limit_field = source.get("limitField")
                limit = start.get(limit_field) if limit_field else source["limit"]
                if (not _number(value) or not _number(limit) or field.startswith("entities.")
                        or not is_public_web_file(source["path"])
                        or limit_field and (limit_field.startswith("entities.") or not _same(limit, end.get(limit_field)))):
                    continue
                probe = dict(source, limit=limit)
                test_value = _opposite(value, probe)
                if not _number(test_value) or test_value == value:
                    continue
                rank = (not checked, not _same(value, end.get(field)), index != len(report["steps"]),
                        abs(value - probe["limit"]), -index)
                key = (action[0], report["device"], item.duration_ms, field, limit,
                       probe["path"], probe["line"], probe["column"])
                if key in candidates and candidates[key][0] <= rank:
                    continue
                left, right = field, limit_field or str(limit)
                if probe["reversed"]:
                    left, right = right, left
                spec = dict(route=report["id"], step=index, action=action[1], device=report["device"],
                            duration_ms=item.duration_ms, seed=report["scenario"]["seed"], target=target,
                            before=start[target], original=end[target], field=field, control_value=value,
                            test_value=test_value, condition=f"{left} {probe['op']} {right}",
                            path=probe["path"], line=probe["line"], column=probe["column"])
                if limit_field:
                    spec.update(limit_field=limit_field, limit_value=limit)
                if rule := probe.get("rule"):
                    spec["rule"] = WorldRuleGuard.model_validate(rule).model_dump()
                candidates[key] = rank, report, probe, spec
    plans = []
    for _, report, probe, spec in sorted(candidates.values(), key=lambda entry: entry[0])[:MAX_PLANS]:
        identity = _digest([1, bindings.revision, bindings.canvas_revision, probe, spec, report["scenario"],
                            report["initial"]["state"], [s["observation"]["state"] for s in report["steps"][:spec["step"]]]])
        plan = WorldExperimentPlan(id=identity, **spec)
        plan._probe, plan._report = probe, report
        plans.append(plan)
    if len(candidates) > MAX_PLANS:
        bindings.warnings.append(f"本次有 {len(candidates)} 个边界对照候选，优先展示 {MAX_PLANS} 个。")
    return plans


def _patch_comparison(root, site, handle, *, setup=None, op=None):
    """TypeScript source positions and widths use UTF-16 units."""
    path = ordinary_file(root, site["path"])
    raw = path.read_bytes()
    text = raw.decode("utf-8-sig")
    source = text.encode("utf-16-le")
    starts = [0]
    for line in text.split("\n")[:-1]:
        starts.append(starts[-1] + len(line.encode("utf-16-le")) + 2)

    def span(site):
        start = starts[site["line"] - 1] + 2 * (site["column"] - 1)
        return start, start + 2 * site["width"]

    start, end = span(site)
    if not 0 <= start < end <= len(source):
        raise ValueError("源码位置已变化，无法安全对照。")
    prefix = handle + ".test(("
    edits = []
    if setup is not None:
        _, insert = span(site["declaration"])
        if not 0 < insert <= len(source) or start <= insert <= end:
            raise ValueError("条件位于声明内部或源码位置已变化，无法安全对照。")
        edits.append((insert, insert, setup))
    if op is not None:
        # Original operands run exactly once, left to right, including when
        # the rule module executes before the page has installed the probe.
        mid, stop = span(dict(site["operator"], width=len(op)))
        if (op not in {"<", "<=", ">", ">=", "===", "!==", "==", "!="} or not start < mid < stop < end
                or source[mid:stop] != op.encode("utf-16-le")):
            raise ValueError("源码比较位置已变化，无法核对阈值。")
        edits.append((mid, stop, "),("))
        if setup is None:
            prefix = f"((a,b)=>{handle}?.active?{handle}.test(a,b,true):a{op}b)(("
    edits.extend([(start, start, prefix), (end, end, "))")])
    for offset, stop, code in sorted(edits, reverse=True):
        source = source[:offset] + code.encode("utf-16-le") + source[stop:]
    path.write_bytes(source.decode("utf-16-le").encode("utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"))


def _instrument(root, plan):
    """Edit only the staged copy. Do not treat an entry guard as a rule invocation."""
    probe = plan._probe
    names = probe["names"]
    depth = 3 if probe.get("module") else 2
    if not 1 <= len(names) <= depth or not all(re.fullmatch(r"[a-zA-Z_$][a-zA-Z0-9_$]*", n)
            and n not in {"__proto__", "prototype", "constructor", "globalThis"} for n in names):
        raise ValueError("条件变量无法安全定位。")
    token = "__rjBoundary" + uuid4().hex
    handle = "globalThis." + token
    # Resolve the current object on every arm. A returned state may have been
    # replaced by step() on the prefix. Never call a getter to find the leaf.
    ref = names[0]
    for name in names[1:-1]:
        ref = f"globalThis.Object.getOwnPropertyDescriptor({ref},'{name}')?.value"
    if len(names) == 1:
        access = f"read:()=>{ref},set:({token})=>{{{ref}={token}}},"
    else:
        prop = names[-1]
        access = (f"read:()=>globalThis.Object.getOwnPropertyDescriptor({ref},'{prop}')?.value,"
                  f"set:({token})=>{{const {token}Obj={ref};"
                  f"if(!globalThis.Object.getOwnPropertyDescriptor({token}Obj,'{prop}')?.writable)"
                  f"throw Error('Expected a writable data property');{token}Obj.{prop}={token}}},")
    test = "test(v){if(this.active){if(v)this.yes++;else this.no++}return v}"
    op = probe["op"] if plan.limit_field else None
    if op:
        test = (f"test(a,b,rule=false){{const v=a{op}b;if(this.active){{"
                f"if(a!==this.expected||b!=={json.dumps(plan.limit_value)})this.drift=true;"
                "const dest=rule?this.rule:this;if(v)dest.yes++;else dest.no++}return v}")
    setup = (f";if({handle})throw Error('Ambiguous state binding');"
             f"{handle}={{active:false,yes:0,no:0,rule:{{yes:0,no:0}},drift:false,{access}{test}}};")
    _patch_comparison(root, probe, handle, setup=setup, op=op)
    if plan.rule:
        if not op or plan.rule.path == plan.path:
            raise ValueError("无法单独核对入口和规则比较位置。")
        _patch_comparison(root, probe["rule"], handle, op=op)
    return handle


def _check_intervention(original, before, ready, field, value):
    """Require equality of the entire public state including arrays and extra fields."""
    if (not all(_observable(obs) for obs in (original, before, ready))
            or _digest(before["state"]) != _digest(original["state"])):
        raise ValueError("重放在操作前已偏离原记录，无法隔离变量。")
    expected = deepcopy(before["state"])
    parent = expected
    *path, key = field.split(".")
    for part in path:
        if not isinstance(parent, dict) or part not in parent:
            raise ValueError("观测中缺少条件字段。")
        parent = parent[part]
    if not isinstance(parent, dict) or type(parent.get(key)) not in (int, float):
        raise ValueError("条件字段不是可核对的数值。")
    parent[key] = value
    if _digest(expected) != _digest(ready["state"]):
        raise ValueError("干预未生效或还有其他观测值改变，无法进行单变量对照。")


class _InputProbe:
    def __init__(self, handle, plan, value):
        self.handle, self.plan, self.value = handle, plan, value
        self.counts = None
        self.rule = None
        self.issue = None

    async def arm(self, cdp):
        plan = self.plan
        original = plan._report["initial"] if plan.step == 1 else plan._report["steps"][plan.step - 2]["observation"]
        # Take both observations in one JS turn so a timer cannot run between them.
        pair = await cdp.evaluate(f"""(() => {{
          const probe = {self.handle};
          if (!probe || probe.read() !== {json.dumps(plan.control_value)}) return null;
          const before = {OBSERVE};
          probe.set({json.dumps(self.value)});
          const ready = {OBSERVE};
          probe.expected = {json.dumps(self.value)};
          probe.active = true;
          return [before, ready];
        }})()""")
        try:
            if not pair:
                raise ValueError("页面中未找到同一数值变量，或操作前的值与记录不同。")
            _check_intervention(original, *pair, plan.field, self.value)
        except ValueError as error:
            # The ordinary browser runner captures step exceptions in its page
            # log. Surface the failed invariant without exposing that raw log.
            self.issue = str(error)
            raise

    async def finish(self, cdp):
        self.counts = await cdp.evaluate(f"""(() => {{
          const probe = {self.handle};
          probe.active = false;
          return probe.drift ? null : [probe.yes, probe.no, probe.rule.yes, probe.rule.no];
        }})()""")
        if self.counts is None:
            self.issue = "实际判定时的比较值与操作前不符，无法隔离阈值。"
        elif self.plan.rule:
            self.rule = WorldConditionCounts(true_count=self.counts[2], false_count=self.counts[3])


def _trial(plan, page, trace, probe, *, route, control):
    report = plan._report
    if probe.issue:
        raise ValueError(probe.issue)
    module = plan._probe.get("module")
    if (not page.get("ok") or not page.get("evaluated") or page.get("blocked_inputs")
            or page.get("blocked_requests") or page.get("control_settle_timeouts")
            or len(page["steps"]) != plan.step or any(row.get("reloaded") for row in page["steps"])
            or not probe.counts or not trace.report("index.html")["complete"] or not trace.verified_load(plan.path)
            or module and not trace.verified_load(module)
            or plan.rule and not probe.rule):
        raise ValueError("诊断页面未完整执行，请检查脚本加载和输入。")
    # A plain wait must not contribute an input. A wait with held keys does.
    actions = ["key" if step.action == "wait" else step.action for step in route.steps
               if step.action in {"click", "touch", "key"} or step.hold]
    if (page.get("device") != route.device or not _matches_environment(route, page.get("capture_environment") or {})
            or page.get("input_actions") != actions
            or [row.get("action") for row in page["steps"]] != [s.model_dump() for s in route.steps]):
        raise ValueError("实际回放的环境、操作或等待与对照方案不一致。")
    observed = [page["initial"], *(r["observation"] for r in page["steps"])]
    original = [report["initial"], *(r["observation"] for r in report["steps"][:plan.step])]
    if (not all(_observable(obs) for obs in observed)
            or any(_digest(a["state"]) != _digest(b["state"]) for a, b in zip(observed[:-1], original[:-1]))):
        raise ValueError("重放时初始局面或前序步骤未复现，已停止对照。")
    after = observed[-1]
    if control and _digest(after["state"]) != _digest(original[-1]["state"]):
        raise ValueError("对照组未复现原报告的完整结果，无法比较。")
    fields = {plan.target}
    if plan.limit_field:
        fields.add(plan.limit_field)
    current = read_state(after, fields)
    final = current.fields
    if plan.target not in final or not same_entity(plan.target, read_state(original[-2], fields), current):
        raise ValueError("目标字段丢失或所属实体已变化，无法比较。")
    if plan.limit_field and not _same(plan.limit_value, final.get(plan.limit_field)):
        raise ValueError("操作窗口结束时阈值已经改变，无法隔离条件。")
    return WorldTrial(after=final[plan.target], true_count=probe.counts[0], false_count=probe.counts[1],
                      rule=probe.rule,
                      state_sha=_digest(after["state"]))


def _status(control, variant):
    if not _repeated(control, variant):
        return "unstable"
    a, b = control[0], variant[0]
    if any(not (row.true_count or row.false_count) for row in (a, b)):
        return "not_reached"
    if (any(row.true_count and row.false_count for row in (a, b))
            or bool(a.true_count) == bool(b.true_count)):
        return "not_crossed"
    return "same" if _same(a.after, b.after) else "changed"


def _repeated(*pairs):
    return all(a == b and _same(a.after, b.after) for a, b in pairs)


def _idle_status(action_status, before, control, variant):
    """A local claim about this input and target, never the sufficiency of a rule in general."""
    if action_status == "unstable" or not _repeated(control, variant):
        return "unstable"
    if any(not _same(before, pair[0].after) for pair in (control, variant)):
        return "also_idle"
    if (action_status not in {"changed", "same"}
            or any(row.true_count or row.false_count or row.rule and (row.rule.true_count or row.rule.false_count)
                   for row in (control[0], variant[0]))):
        return "inconclusive"
    return "supported" if action_status == "changed" else "counterexample"


def _path(store, pid):
    return safe_join(store.project_dir(pid), "runtime/world-experiments.json")


def _history(store, pid, warnings):
    """Receipts are diagnostics only. Never admit them as ordinary playtest evidence."""
    try:
        path = _path(store, pid)
        if path.stat().st_size > 2_000_000:
            raise ValueError("oversized receipt")
        raw = json.loads(path.read_bytes())
        if (not isinstance(raw["items"], list) or len(raw["items"]) > MAX_HISTORY
                or raw["checksum"] != _digest(raw["items"])):
            raise ValueError("invalid receipt")
        results = [WorldExperimentResult.model_validate(item) for item in raw["items"]]
        for r in results:
            idle = r.idle
            if (r.status != _status(r.control, r.variant)
                    or idle and idle.status != _idle_status(r.status, idle.before, idle.control, idle.variant)):
                raise ValueError("invalid status")
        return results
    except FileNotFoundError:
        return []
    except INVALID_RECORD:
        warnings.append("边界对照记录已损坏，本次未采用。")
        return []


def prepare_experiments(store, pid, bindings, probes, reports):
    plans = proposals(bindings, probes, reports)
    if plans:
        saved = {item.plan_id: item for item in _history(store, pid, bindings.warnings)}
        for plan in plans:
            result = saved.get(plan.id)
            if result:
                original = plan._report["steps"][plan.step - 1]["observation"]["state"]
                trials = result.control + result.variant
                if result.idle:
                    trials += result.idle.control + result.idle.variant
                if (any(not _same(plan.original, r.after) or _digest(original) != r.state_sha for r in result.control)
                        or any(bool(r.rule) != bool(plan.rule) for r in trials)
                        or result.idle and not _same(plan.before, result.idle.before)):
                    bindings.warnings.append("对照记录与当前原始观测不一致，已跳过。")
                    continue
            plan.result = result
    elif reports:
        if all(r["scenario"].get("seed") is None for _, r in reports):
            bindings.warnings.append("边界对照需要固定种子，请先用时光机录制并保存一条路线。")
        else:
            bindings.warnings.append("未找到可回放的数值条件。请核对观测字段，并使用固定种子、20 秒预算内的非定时操作。")
    return plans


async def run_experiment(services, pid, request):
    from .world_bindings import inspect_bindings

    async def current_plan():
        data = await inspect_bindings(services, pid, request)
        for plan in data.experiments:
            if plan.id == request.plan_id:
                return plan
        raise FileConflictError("当前源码或试玩记录已不支持这组对照，请刷新世界模型。")

    store = services.storage
    project = store.get_project(pid)
    with closing(RunLease(store.project_dir(pid) / "runtime" / "project")):
        ensure_idle(store, pid)
        plan = await current_plan()
        scenario, wait = _routes(plan._report, plan.step)
        browser = services.engine_for(project).browser()
        if not browser:
            raise ValueError("请先在设置中配置 Edge 或 Chrome，才能运行边界对照。")
        files = public_web_files(store.list_game_files(pid))
        groups = {"control": [], "variant": []}
        idle = {"control": [], "variant": []}
        arms = [(groups, scenario, "control"), (groups, scenario, "variant")]
        if request.compare_idle:
            arms.extend([(idle, wait, "variant"), (idle, wait, "control")])
        with staged_web_files(store.game_dir(pid), files) as root, TemporaryDirectory() as output:
            handle = _instrument(root, plan)
            manifest = await asyncio.to_thread(source_manifest, root)
            # Reverse the order on the second pair. Every arm has a fresh profile,
            # the same instrumented script and the same verified input prefix.
            for index, (group, route, name) in enumerate([*arms, *reversed(arms)]):
                control = name == "control"
                trace = DependencyTrace(manifest)
                probe = _InputProbe(handle, plan, plan.control_value if control else plan.test_value)
                async with services.lanes.use("engine"):
                    ensure_idle(store, pid)
                    assert_revision(store, pid, request.expected_revision)
                    page = await run_scenario(browser, root, Path(output) / str(index), route,
                                              allowed_files=manifest, dependency_trace=trace, boundary_probe=probe,
                                              source_locations=False, capture_frames=False, require_performance=False)
                group[name].append(_trial(plan, page, trace, probe, route=route, control=control and group is groups))
        result = WorldExperimentResult(plan_id=plan.id, created_at=datetime.now(timezone.utc).isoformat(),
                                       status=_status(**groups), **groups)
        if request.compare_idle:
            result.idle = WorldIdleComparison(before=plan.before, **idle,
                status=_idle_status(result.status, plan.before, **idle))
        # Re-verify the report, canvas and source binding before attaching anything.
        await current_plan()
        with store._lock:
            ensure_idle(store, pid)
            assert_revision(store, pid, request.expected_revision)
            history = [r for r in _history(store, pid, []) if r.plan_id != plan.id]
            items = [r.model_dump() for r in [result, *history][:MAX_HISTORY]]
            _write_json(_path(store, pid), dict(items=items, checksum=_digest(items)))
        return result
