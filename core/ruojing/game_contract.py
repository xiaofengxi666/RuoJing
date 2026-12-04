"""Compile the saved canvas design and evaluate its gates against current runtime evidence."""
import re
from collections import defaultdict
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from . import canvas_drift, canvas_experience
from .acceptance import contract_hash
from .canvas_experience import Revision
from .capabilities import SPECIALIST_SPECS, engineer_for
from .library import ENGINEER_ROLES
from .storage import _write_json

_FILENAME = "contract.json"
_DRIFT = "canvas-drift.json"
_EXPERIENCE = "canvas-experience.json"
_DESIGNERS = {"designer", *SPECIALIST_SPECS}
_SPECIALISTS = {"artist", "modeler", "vfx_engineer", "motion_designer", "sound_designer"}
_HARD_FAIL = re.compile(r"^(?:硬性失败|硬失败|hard[ _-]+fail(?:ure)?\b)", re.IGNORECASE)
_RULE_SPECIALTIES = (
    (re.compile(r"手感|时序|\b(?:timing|game feel)\b", re.IGNORECASE), "motion_designer"),
    (re.compile(r"音频|音效|配乐|静音|\b(?:audio|sound)\b", re.IGNORECASE), "sound_designer"),
    (re.compile(r"特效|\bvfx\b", re.IGNORECASE), "vfx_engineer"),
)
_VISUAL_NODES = {
    "image": ("artist", ("prompt", "size")),
    "model3d": ("artist", ("prompt", "mode", "reference_asset_id")),
    "video": ("artist", ("prompt", "size", "seconds", "reference_asset_id")),
    "effect": ("vfx_engineer", ("effect_id", "options", "composition")),
    "blockout": ("level_designer", ("prompt", "scene")),
    "page": ("ux_designer", ("title", "screen", "background", "slots")),
}
_MANUAL_EVIDENCE = {
    "state_assertion": "尚无能验证这项规则的状态断言",
    "visual_rubric": "尚无该项视觉量表与运行期画面证据",
    "human_review": "尚无该项人工复验记录",
}

ItemId = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
Category = Literal["ending", "mechanic", "hard_fail", "tuning", "experience", "visual"]
Verification = Literal["state_assertion", "bot_stats", "visual_rubric", "human_review"]
Status = Literal["passed", "failed", "unverified", "stale"]
EvidenceSource = Literal["canvas-drift.json", "canvas-experience.json"]


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class ContractItem(ContractModel):
    id: ItemId
    category: Category
    title: str
    description: str
    verification: Verification
    owner_role: str
    required: bool = True
    source_node_ids: list[str]
    target: str | None = None
    expected: dict | None = None


class GameContract(ContractModel):
    version: Literal[1] = 1
    contract_hash: Revision
    source_revision: Revision
    engine: str
    items: list[ContractItem]

    @model_validator(mode="after")
    def unique_items(self):
        if len({item.id for item in self.items}) != len(self.items):
            raise ValueError("契约项 ID 必须唯一")
        return self


class ContractItemStatus(ContractModel):
    item_id: ItemId
    status: Status
    evidence_source: EvidenceSource | None
    detail: str


class RedQueueItem(ContractModel):
    item_id: ItemId
    status: Literal["failed", "unverified", "stale"]
    summary: str


class RedQueueGroup(ContractModel):
    assigned_role: str
    original_roles: list[str]
    items: list[RedQueueItem]
    instructions: str


class ContractEvaluation(ContractModel):
    source_revision: Revision
    contract_hash: Revision
    deliverable: bool
    statuses: list[ContractItemStatus]
    red_queue: list[RedQueueGroup]


class ContractState(ContractModel):
    source_revision: Revision
    contract: GameContract | None
    evaluation: ContractEvaluation | None


class CompiledContract(ContractModel):
    contract: GameContract
    evaluation: ContractEvaluation


def _item_id(category, *identity):
    return f"{category}_{contract_hash({'identity': identity})[:24]}"


def _owner(node, engineer, default):
    declared = (node.get("exec") or {}).get("role")
    if declared in ENGINEER_ROLES:
        return engineer
    if declared in _DESIGNERS or declared in _SPECIALISTS:
        return declared
    return default


def _rule_owner(node, engineer, hard_fail):
    for cue, role in _RULE_SPECIALTIES:
        if cue.search(node["name"]):
            return _owner(node, engineer, role)
    data = node["data"]
    if hard_fail:
        default = engineer
    elif data.get("quest"):
        default = "narrative_designer"
    elif data.get("recipe"):
        default = "systems_designer"
    else:
        default = "designer"
    return _owner(node, engineer, default)


def _rule_expected(data):
    spec = {name: data[name] for name in ("when", "then", "structure", "recipe") if data.get(name)}
    if quest := data.get("quest"):
        spec["quest"] = {"lane": quest["lane"], "next": quest["next"]}
    return spec


def _rule_description(data):
    parts = [f"触发条件为 {data['when']}"] if data.get("when") else []
    if data.get("then"):
        parts.append(f"预期结果为 {data['then']}")
    return "。".join(parts)


def _ending_contract(node, key, engineer):
    node_id = node["id"]
    rule = node.get("type") == "rule"
    data = node["data"] if rule else {}
    return ContractItem(
        id=_item_id("ending", node_id, key), category="ending",
        title=f"{node['name']} · {key}" if rule else f"结局 {key}",
        description=_rule_description(data) or f"在批量试玩中到达结局 {key}",
        verification="bot_stats", owner_role=engineer, source_node_ids=[node_id] if node_id else [],
        target=f"ending.{key}", expected={"key": key, "min_count": 1, **_rule_expected(data)},
    )


def _tuning_contract(node, row, engine, engineer):
    target = canvas_drift.numeric_target(node, row)
    measured = bool(target and engine == "dsl")
    lower, upper = canvas_drift.numeric_bounds(target or "", row)
    expected = {"value": row["value"], "min": lower, "max": upper}
    if binding := row.get("binding"):
        expected["binding"] = {key: value for key, value in binding.items() if key != "expected"}
    return ContractItem(
        id=_item_id("tuning", node["id"], row["id"]), category="tuning",
        title=f"{node['name']} · {row['label']}",
        description=f"设计值为 {row['value']:g}{row['unit']}" + (f"。{row['hint']}" if row["hint"] else ""),
        verification="bot_stats" if measured else "state_assertion",
        owner_role=engineer if measured else _owner(node, engineer, "systems_designer"),
        source_node_ids=[node["id"]], target=target, expected=expected,
    )


def _items(nodes, goal, engine):
    engineer = engineer_for(engine)
    endings = canvas_drift.ending_definitions(nodes)
    ending_nodes = {node["id"] for node, _ in endings}
    for node, key in endings:
        yield _ending_contract(node, key, engineer)

    for node in nodes:
        kind, data = node["type"], node["data"]
        if kind == "rule" and data["enabled"]:
            hard_fail = bool(_HARD_FAIL.match(node["name"]))
            if hard_fail or node["id"] not in ending_nodes:
                category = "hard_fail" if hard_fail else "mechanic"
                yield ContractItem(
                    id=_item_id(category, node["id"]), category=category, title=node["name"],
                    description=_rule_description(data) or node["name"], verification="state_assertion",
                    owner_role=_rule_owner(node, engineer, hard_fail), source_node_ids=[node["id"]],
                    expected=_rule_expected(data) or None,
                )
        elif kind in _VISUAL_NODES:
            owner, fields = _VISUAL_NODES[kind]
            yield ContractItem(
                id=_item_id("visual", node["id"]), category="visual", title=node["name"],
                description=data.get("description") or data.get("prompt") or node["name"], verification="visual_rubric",
                owner_role=_owner(node, engineer, owner), source_node_ids=[node["id"]],
                expected={field: data[field] for field in fields if data.get(field) is not None},
            )
        for row in data.get("items", []):
            if row["kind"] == "number":
                yield _tuning_contract(node, row, engine, engineer)

    if goal is not None:
        yield ContractItem(
            id=_item_id("experience", goal.strategy, goal.reward_state, goal.loss_event),
            category="experience", title=f"{goal.strategy} 体验曲线",
            description=f"按 {goal.strategy} 策略测量 {goal.reward_state} 的奖励与 {goal.loss_event} 的损失目标",
            verification="bot_stats", owner_role="systems_designer", source_node_ids=[],
            target=f"experience.{goal.strategy}", expected=goal.model_dump(mode="json"),
        )


def _saved(storage, pid) -> GameContract | None:
    try:
        data = (storage.project_dir(pid) / _FILENAME).read_bytes()
    except FileNotFoundError:
        return None
    return GameContract.model_validate_json(data)


def compile_contract(storage, pid) -> GameContract:
    # The canvas API owns document normalization and takes its lock before the storage lock.
    from .canvas_api import _lock as canvas_lock, _read as read_canvas

    with canvas_lock, storage._lock:
        engine = storage.get_project(pid)["engine"]
        doc, _ = read_canvas(storage, pid)
        goal = canvas_experience.saved(storage, pid).goal
        items = sorted(_items(doc["nodes"] if doc else [], goal, engine), key=lambda item: item.id)
        digest = contract_hash({"items": [item.model_dump(mode="json") for item in items]})
        contract = GameContract(contract_hash=digest, source_revision=storage.source_revision(pid),
                                engine=engine, items=items)
        try:
            previous = _saved(storage, pid)
        except ValidationError:
            previous = None
        if previous != contract:
            _write_json(storage.project_dir(pid) / _FILENAME, contract.model_dump(mode="json"))
        return contract


def _drift_verdict(item, report, indexed, revision) -> tuple[Status, str]:
    if report is None:
        return "unverified", "缺少设计漂移对账报告"
    if report.source_revision != revision:
        return "stale", "设计漂移对账报告对应旧版源码"
    ending = item.category == "ending"
    kind = "ending_reachability" if ending else "numeric_drift"
    target = item.target or ""
    field = target.removeprefix("ending.") if ending else target
    rows = [row for node_id in item.source_node_ids or [None] for row in indexed.get((kind, node_id, field), ())]
    if not rows:
        return "unverified", "当前对账报告未观测到该节点的目标"
    expected = item.expected or {}
    if ending:
        rows = [row for row in rows if row.designed == field and isinstance(row.observed, int) and row.observed >= 0]
        if not rows:
            return "unverified", "当前对账报告缺少有效的结局到达次数"
    else:
        rows = [row for row in rows if row.designed == expected.get("value") and isinstance(row.observed, canvas_drift.DriftRange)]
        if not rows:
            return "unverified", "对账报告中的设计值与契约不同，需按当前数值重新对账"

    failure = next((row for row in rows if row.status in {"drifted", "unreachable"}), None)
    if failure is not None:
        return "failed", failure.summary
    evidence = rows[0]
    if ending:
        return ("passed" if evidence.observed >= expected.get("min_count", 1) else "failed"), evidence.summary
    status, detail = canvas_drift.reconcile_number(expected["value"], expected.get("min"), expected.get("max"), evidence.observed)
    return ("failed", detail) if status == "drifted" else ("passed", detail)


def _experience_verdict(item, experience, revision) -> tuple[Status, str]:
    report = experience.report
    if report is None:
        return "unverified", "缺少体验曲线测量报告"
    if report.source_revision != revision:
        return "stale", "体验曲线报告对应旧版源码"
    if experience.goal != report.goal or report.goal.model_dump(mode="json") != item.expected:
        return "unverified", "保存的体验目标、契约或测量目标不同，需重新编译并按当前目标测量"

    samples = [("基线", report.baseline)]
    if report.candidate_revision == revision:
        samples.append(("最佳", report.best))
    rank = {"passed": 2, "missed": 1, "unverified": 0}
    label, sample = max(samples, key=lambda part: rank[part[1].status])
    mapped = {"passed": ("passed", "达标"), "missed": ("failed", "未达标"), "unverified": ("unverified", "缺少有效测量")}
    status, result = mapped[sample.status]
    detail = f"{label}体验曲线{result}"
    if sample.distance is not None:
        detail += f"，目标偏差 {sample.distance:g}"
    if sample.detail:
        detail += f"。{sample.detail}"
    if status != "passed" and report.candidate_revision != revision and report.best.status == "passed":
        detail += "。达标候选对应另一源码版本，需在应用后的源码上重新测量"
    return status, detail


def _assignee(owner, engineer, available):
    if available is None or owner in available:
        return owner
    if owner in SPECIALIST_SPECS and "designer" in available:
        return "designer"
    if engineer in available or "designer" not in available:
        return engineer
    return "designer"


def _followup(item, status):
    if item.category == "experience":
        if status == "failed":
            return "定位收益或损失偏离的目标时间点，核对相关规则和数值后，用契约中的策略、种子及画像重新测量。"
        return "使用当前源码和契约中的体验目标、策略、种子及画像重新测量。"
    if item.verification == "bot_stats":
        if status == "failed" and item.category == "ending":
            return "复走结局的触发路径，修复结算可达性后重新运行设计漂移对账。"
        if status == "failed":
            return "核对绑定、设计范围和运行期数值的写入规则，修复后重新运行设计漂移对账。"
        return "使用当前源码重新运行设计漂移对账，确认该节点目标取得实测数据。"
    if item.verification == "state_assertion":
        return f"按契约复现条件和结果（{item.description}），采集正常输入下可复验的只读状态断言。"
    if item.verification == "visual_rubric":
        return f"在对应玩法场景采集新画面，按「{item.title}」的画布规格做视觉复验。"
    return "按契约规格安排人工复验，记录可追溯的结果。"


def _red_queue(items, statuses, engine, available):
    engineer = engineer_for(engine)
    groups = defaultdict(list)
    for item, status in zip(items, statuses):
        if status.status != "passed":
            groups[_assignee(item.owner_role, engineer, available)].append((item, status))
    for role, entries in sorted(groups.items()):
        original_roles = sorted({item.owner_role for item, _ in entries})
        rows = []
        lines = ["在当前源码版本上逐项处理以下问题，复验时保留原验收标准。"]
        if available is not None and role not in available:
            lines.append(f"当前团队缺少 {role}，补齐该角色后派发本组。")
        elif role == "designer" and any(owner not in _DESIGNERS for owner in original_roles):
            lines.append("核对相关规格，并协调工程或资产制作者落实改动。")
        for item, status in entries:
            title = f"{item.title}（{item.target}）" if item.target else item.title
            summary = f"{title}。{status.detail}"
            rows.append(RedQueueItem(item_id=item.id, status=status.status, summary=summary))
            lines.append(f"- [{item.id}] {summary}。{_followup(item, status.status)}")
        yield RedQueueGroup(assigned_role=role, original_roles=original_roles, items=rows, instructions="\n".join(lines))


def evaluate_contract(storage, pid, contract: GameContract, *, available_roles=None) -> ContractEvaluation:
    with storage._lock:
        revision = storage.source_revision(pid)
        errors = {}
        try:
            drift = canvas_drift.saved(storage, pid)
        except ValidationError:
            drift = None
            errors[_DRIFT] = "设计漂移报告格式无效，请重新对账"
        try:
            experience = canvas_experience.saved(storage, pid)
        except ValidationError:
            experience = canvas_experience.SavedExperience()
            errors[_EXPERIENCE] = "体验曲线记录格式无效，请重新测量"

    indexed = defaultdict(list)
    if drift is not None and drift.source_revision == revision:
        for row in drift.items:
            indexed[row.kind, row.node_id, row.field].append(row)

    statuses = []
    for item in contract.items:
        evidence_source = None
        if item.verification != "bot_stats":
            status, detail = "unverified", _MANUAL_EVIDENCE[item.verification]
        elif item.category == "experience":
            status, detail = _experience_verdict(item, experience, revision)
            evidence_source = _EXPERIENCE if experience.report is not None or _EXPERIENCE in errors else None
        else:
            status, detail = _drift_verdict(item, drift, indexed, revision)
            evidence_source = _DRIFT if drift is not None or _DRIFT in errors else None
        statuses.append(ContractItemStatus(item_id=item.id, status=status, evidence_source=evidence_source,
                                           detail=errors.get(evidence_source, detail)))
    return ContractEvaluation(
        source_revision=revision, contract_hash=contract.contract_hash, statuses=statuses,
        deliverable=all(status.status == "passed" for item, status in zip(contract.items, statuses) if item.required),
        red_queue=list(_red_queue(contract.items, statuses, contract.engine,
                                  None if available_roles is None else set(available_roles))),
    )


def latest(storage, pid, *, available_roles=None) -> ContractState:
    with storage._lock:
        contract = _saved(storage, pid)
        if contract is None:
            return ContractState(source_revision=storage.source_revision(pid), contract=None, evaluation=None)
        evaluation = evaluate_contract(storage, pid, contract, available_roles=available_roles)
        return ContractState(source_revision=evaluation.source_revision, contract=contract, evaluation=evaluation)
