"""游戏规则画布：把一个游戏表示成由数值表、规则、角色、关卡等节点组成的工作流。

画布文档存在项目目录的 canvas.json（不进入游戏工程，也不随游戏导出）。
- 数值项可以带 binding（文件 + 源码锚点），修改后由 /apply 直接改写源码里的字面量，无需等待 AI；
- 规则、描述等文字类改动交给专家（前端发起运行）；
- /extract 读取游戏数据表，并用模型补充源码里的玩法；
- /assist 回答画布设计问题，或针对选中节点返回供用户采纳的修改建议。
"""
import asyncio
import json
import re
import struct
import tempfile
import zipfile
import threading
from contextlib import closing
from typing import Any, Literal
from weakref import WeakValueDictionary

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask
from pydantic import Field, ValidationError, model_validator

from . import canvas_balance, canvas_drift, canvas_experience, canvas_variants, dsl_properties, game_contract
from .canvas_balance import BalanceIn, CanvasBalanceReport
from .canvas_drift import DriftReport, DriftRunIn, DriftState
from .canvas_experience import ExperienceGoal, ExperienceReport, ExperienceRunIn, ExperienceState
from .canvas_trace import CanvasEntityMap, build_entity_map
from .canvas_variants import (
    VariantApplyIn, VariantApplyResult, VariantCompareIn, VariantComparisonReport, VariantState,
)
from .canvas_dsl import DslBinding, DslBindingQuery, DslChangeIn, property_item, property_nodes
from .canvas_tuning import TuningBinding, TuningBindingQuery, TuningChange, apply_parameter_changes, parameter_items
from .game_tuning import FILE as TUNING_FILE, head_version, parse_tuning
from .template_tuning import project_guide, require_playable
from .history import evidence_revision
from .capabilities import engineer_for
from .game_contract import CompiledContract, ContractState
from .library import LibraryConflict, context_prompt
from .llm import LLMError
from .creator_model import ask_creator_model as _ask
from .effects_api import compose_effect_draft
from .player_api import TelemetryWindow, read_telemetry_summary
from .player_telemetry import TelemetrySummary
from .quality import Quality
from .runtime.scheduler import PlanError, check_graph
from .runtime.rollout import RecoveryRequired, RunLease
from .storage import FileConflictError, PathError, _write_json, content_revision
from .canvas_rules import reference_errors, references, resolve_reference
from .canvas_source import anchor_pattern, game_tables, parameter_label, script_tables
from . import canvas_runtime
from .canvas_media import GENERATION_TYPES
from .effect_composition import EffectComposition
from .canvas_document import Binding, BlockoutScene, CanvasDoc, DATA_MODELS, ID, Item, Node, Strict, _data, dump
from .canvas_brief import (
    NODE_LABELS, TASK_INSTRUCTIONS_LIMIT, _append_reference_notes, _components, _design_documents,
    _fmt_value, _node_brief, _related_rule_notes, _rules_by_target,
)

router = APIRouter(prefix="/api/projects/{pid}/canvas", tags=["canvas"])
_lock = threading.RLock()

DOC_LIMIT = 1_000_000
SOURCE_BUDGET = 60_000
SOURCE_FILE_LIMIT = 256_000
EXTRACTION_VERSION = 4
DEPENDENCY_DIRS = {"vendor", "node_modules", "third_party", "third-party", "bower_components", "external"}
SOURCE_EXCLUDED_DIRS = DEPENDENCY_DIRS | {"trial", "playtests", "dist", "build", "library", "ruojing-runtime"}
CODE_SUFFIXES = {".js", ".mjs", ".ts", ".jsx", ".tsx", ".html", ".json", ".gd", ".godot", ".tscn", ".tres", ".rj", ".cs", ".unity",
                 ".scene", ".prefab", ".cpp", ".h", ".py", ".lua", ".cfg", ".ini", ".yaml", ".yml", ".csv"}
NUMBER = re.compile(r"-?\d+(?:\.\d+)?")
BOOLEAN = re.compile(r"\b(?:true|false|True|False)\b")


# ---- 存储 -----------------------------------------------------------------------------------------
def _storage(request: Request, pid: str):
    storage = request.app.state.services.storage
    try:
        storage.get_project(pid)
    except KeyError:
        raise HTTPException(404, "项目不存在") from None
    return storage


def _canvas_path(storage, pid: str):
    return storage.project_dir(pid) / "canvas.json"


def _balance_storage(request, pid):
    storage = _storage(request, pid)
    if storage.get_project(pid)["engine"] != "dsl":
        raise HTTPException(422, "平衡性试玩仅适用于 DSL 工程")
    return storage


@router.get("/balance")
def latest_balance(request: Request, pid: str) -> CanvasBalanceReport | None:
    return canvas_balance.latest(_balance_storage(request, pid), pid)


@router.post("/balance")
async def run_balance(request: Request, pid: str, body: BalanceIn) -> CanvasBalanceReport:
    storage = _balance_storage(request, pid)
    try:
        return await canvas_balance.measure(storage, request.app.state.services.engines["dsl"], pid, body.seeds)
    except (FileConflictError, RecoveryRequired) as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(422, str(error)) from None


def _experience_storage(request, pid):
    storage = _storage(request, pid)
    if storage.get_project(pid)["engine"] not in {"dsl", "web"}:
        raise HTTPException(422, "体验曲线适用于 DSL 工程和带 src/rules.js 的 Web 规则游戏")
    return storage


@router.get("/experience")
async def experience_state(request: Request, pid: str) -> ExperienceState:
    storage = _experience_storage(request, pid)
    if canvas_experience.is_rules(storage, pid):
        try:
            return await canvas_experience.rule_state(storage, pid)
        except FileConflictError as error:
            raise HTTPException(409, str(error)) from None
    revision = storage.source_revision(pid)
    properties = await _dsl_values(request.app.state.services, pid)
    with storage._lock:
        if revision != storage.source_revision(pid):
            raise HTTPException(409, "读取体验目标期间源码已改变，请刷新")
        state = canvas_experience.saved(storage, pid)
        return ExperienceState(source_revision=revision, goal=state.goal, report=state.report,
                               properties=[{key: p[key] for key in ("path", "target", "value")} for p in properties])


@router.put("/experience")
async def save_experience_goal(request: Request, pid: str, body: ExperienceGoal) -> ExperienceGoal:
    storage = _experience_storage(request, pid)
    try:
        return await asyncio.to_thread(canvas_experience.save_goal, storage, pid, body)
    except RecoveryRequired as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(422, str(error)) from None


@router.post("/experience")
async def measure_experience(request: Request, pid: str, body: ExperienceRunIn) -> ExperienceReport:
    storage = _experience_storage(request, pid)
    try:
        return await canvas_experience.run(storage, request.app.state.services.engines["dsl"], pid, body)
    except (FileConflictError, RecoveryRequired) as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(422, str(error)) from None


@router.get("/drift")
def drift_state(request: Request, pid: str) -> DriftState:
    try:
        return canvas_drift.latest(_storage(request, pid), pid)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None


@router.post("/drift")
async def run_drift(request: Request, pid: str, body: DriftRunIn) -> DriftReport:
    storage = _storage(request, pid)
    try:
        return await canvas_drift.run(storage, request.app.state.services.engines["dsl"], pid, body,
                                      read_canvas=_read, canvas_lock=_lock)
    except (FileConflictError, RecoveryRequired) as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(422, str(error)) from None


@router.get("/contract")
def contract_state(request: Request, pid: str) -> ContractState:
    storage = _storage(request, pid)
    try:
        return game_contract.latest(storage, pid, available_roles=request.app.state.services.roles)
    except ValidationError:
        raise HTTPException(422, "已保存的契约格式无效，请重新编译") from None


@router.post("/contract/compile")
def compile_game_contract(request: Request, pid: str) -> CompiledContract:
    storage = _storage(request, pid)
    try:
        contract = game_contract.compile_contract(storage, pid)
        evaluation = game_contract.evaluate_contract(storage, pid, contract, available_roles=request.app.state.services.roles)
        return CompiledContract(contract=contract, evaluation=evaluation)
    except ValidationError as error:
        raise HTTPException(422, f"无法编译画布契约。{error}") from None


@router.get("/variants")
def variant_state(request: Request, pid: str) -> VariantState:
    try:
        return canvas_variants.latest(_storage(request, pid), pid)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None


@router.post("/variants")
def run_variants(request: Request, pid: str, body: VariantCompareIn) -> VariantComparisonReport:
    storage = _storage(request, pid)
    try:
        return canvas_variants.compare_variants(storage, request.app.state.services.engines["dsl"], pid, body)
    except (FileConflictError, RecoveryRequired) as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(422, str(error)) from None


@router.post("/variants/{report_id}/apply/{variant_id}")
async def apply_canvas_variant(request: Request, pid: str, report_id: str, variant_id: str,
                               body: VariantApplyIn) -> VariantApplyResult:
    storage = _storage(request, pid)
    try:
        result = await asyncio.to_thread(canvas_variants.apply_variant, storage, pid, report_id, variant_id,
                                         body.expected_source_revision)
    except (FileConflictError, RecoveryRequired) as error:
        raise HTTPException(409, str(error)) from None
    except KeyError as error:
        raise HTTPException(404, str(error.args[0])) from None
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    for name in result.applied_files:
        request.app.state.services.bus.publish("file.updated", pid, {"path": name})
    return result


def _read(storage, pid: str) -> tuple[dict | None, str | None]:
    path = _canvas_path(storage, pid)
    # On Windows a reader can hit a sharing violation during a concurrent atomic replace.
    with _lock:
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            return None, None
    try:
        return dump(CanvasDoc.model_validate(json.loads(data))), content_revision(data)
    except (ValueError, ValidationError):
        # 文件损坏时不覆盖，让用户从游戏重新读取或手动处理。
        raise HTTPException(500, "画布文件已损坏，请删除项目目录下的 canvas.json 后重新从游戏读取") from None


class CanvasSnapshot(Strict):
    doc: CanvasDoc | None
    revision: str | None


@router.get("", response_model_exclude_unset=True)
def get_canvas(request: Request, pid: str) -> CanvasSnapshot:
    doc, revision = _read(_storage(request, pid), pid)
    return CanvasSnapshot.model_validate({"doc": doc, "revision": revision})


@router.get("/entity-map")
async def get_entity_map(request: Request, pid: str) -> CanvasEntityMap:
    try:
        return await build_entity_map(_storage(request, pid), pid, dsl_engine=request.app.state.services.engines["dsl"])
    except FileConflictError as error:
        raise HTTPException(409, str(error)) from None
    except (ValueError, OSError, TimeoutError) as error:
        raise HTTPException(422, str(error)) from None


@router.get("/telemetry/{post_id}")
def get_canvas_telemetry(request: Request, pid: str, post_id: str, retention_days: TelemetryWindow = None) -> TelemetrySummary:
    _storage(request, pid)
    return read_telemetry_summary(request, post_id, retention_days, project_id=pid)


def require_canvas_revision(request: Request, pid: str, expected: str | None):
    _, revision = _read(_storage(request, pid), pid)
    if revision != expected:
        raise HTTPException(409, "画布已在其他窗口修改，请比较并合并后重新执行")


@router.post("/office-preview")
async def office_preview(request: Request, pid: str, filename: str):
    from .canvas_office import LIMIT, preview

    _storage(request, pid)
    if not filename.lower().endswith((".docx", ".xlsx")):
        raise HTTPException(422, "请选择 .docx 或 .xlsx 文件。")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > LIMIT:
            raise HTTPException(413, "单个文档最大为 12 MB。")
        data.extend(chunk)
    try:
        return {"rows": await asyncio.to_thread(preview, filename, bytes(data))}
    except ValueError as error:
        raise HTTPException(422, str(error)) from None


class DesignPackageIn(Strict):
    game_id: str = Field(pattern=ID)
    expected_revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    node_ids: list[str] = Field(min_length=1, max_length=400)
    prompt: str = Field(min_length=1, max_length=8000)


class RuntimeExportIn(Strict):
    game_id: str = Field(pattern=ID)
    expected_revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    existing_only: bool = False


def _runtime_artifact(storage, pid, nodes, edges, game_id):
    from .modeling.vrma import inspect_vrma
    from .page_layout import resolve_params
    try:
        design = canvas_runtime.compile_design(nodes, edges, game_id, pid)
        components = {c["id"]: c for c in storage.get_project(pid).get("game_components", [])}
        for entry in [*design["components"].values(), *(s for page in design["pages"].values() for s in page["slots"])]:
            component = components.get(entry["component_id"])
            if component and any(canvas_runtime.is_binding(v, "$ref") for v in entry["params"].values()):
                resolve_params(component, entry["params"], nodes)
        motion_clips = {}
        for machine in design['animations']:
            model = storage.get_asset(pid, machine['asset_id'])
            expected_kind = 'model' if machine['source_type'] == 'model3d' else 'image'
            if model['kind'] != expected_kind or not storage.asset_path(pid, model).is_file():
                raise ValueError('动画的模型或精灵图已失效')
            for state in machine['states']:
                if aid := state.get('motion_asset_id'):
                    asset = storage.get_asset(pid, aid)
                    motion = storage.asset_path(pid, asset)
                    if motion.suffix.lower() != '.vrma' or not motion.is_file() or not model['path'].lower().endswith('.vrm'):
                        raise ValueError('独立 VRMA 动作需要 VRM 模型和有效的动作文件')
                    if aid not in motion_clips:
                        report = asset.get('meta', {}).get('vrma') or inspect_vrma(motion.read_bytes())
                        motion_clips[aid] = {clip['index'] for clip in report['clips']}
                    if state.get('motion_clip_index', 0) not in motion_clips[aid]:
                        raise ValueError(f"「{state['name']}」选择的 VRMA 片段不存在，请重新导入动作或选择片段")
        return canvas_runtime.runtime_file(design)
    except (ValueError, KeyError, IndexError, TypeError, struct.error) as error:
        raise HTTPException(422, f"无法生成画布运行时：{error}") from None


@router.post("/runtime/export")
def export_runtime(request: Request, pid: str, body: RuntimeExportIn):
    from .iteration import ensure_idle
    storage = _storage(request, pid)
    if storage.get_project(pid)["engine"] != "web":
        raise HTTPException(422, "Web 运行时只能写入 Web 游戏")
    try:
        with closing(RunLease(storage.project_dir(pid) / "runtime" / "project")), _lock:
            ensure_idle(storage, pid)
            doc, revision = _read(storage, pid)
            _check_revision(revision, body)
            if not doc or not any(n["id"] == body.game_id and n["type"] == "game" for n in doc["nodes"]):
                raise HTTPException(422, "请选择已保存的游戏节点")
            if body.existing_only and not (storage.game_dir(pid) / canvas_runtime.runtime_path(f"{pid}/{body.game_id}")).is_file():
                return {"path": None}
            nodes = canvas_runtime.game_nodes(doc, body.game_id)
            path, content = _runtime_artifact(storage, pid, nodes, doc["edges"], body.game_id)
            try:
                previous, digest = storage.read_game_bytes_snapshot(pid, path)
                header, _, payload = previous.partition(b"\n")
                if previous == content:
                    return {"path": path}
                if header != canvas_runtime.signature(payload):
                    raise FileConflictError("生成的运行时已被手动修改，请移走该文件后重新生成")
            except FileNotFoundError:
                digest = None
            storage.apply_game_changes(pid, [(path, content, digest)], [])
    except (RecoveryRequired, FileConflictError, LibraryConflict) as error:
        raise HTTPException(409, str(error)) from None
    request.app.state.services.bus.publish("file.updated", pid, {"path": path})
    return {"path": path}


@router.post("/design-package")
def design_package(request: Request, pid: str, body: DesignPackageIn):
    storage = _storage(request, pid)
    doc, revision = _read(storage, pid)
    _check_revision(revision, body)
    requested = set(body.node_ids)
    nodes = [n for n in (doc or {}).get("nodes", []) if n["id"] in requested]
    if len(nodes) != len(requested) or not any(n['type'] == 'game' and n['id'] == body.game_id for n in nodes):
        raise HTTPException(422, "请选择已保存的游戏节点")
    edges = [e for e in doc['edges'] if e['from'] in requested and e['to'] in requested and e['kind'] != 'dependency']
    manifest = dict(version=1, game_id=body.game_id, revision=revision, nodes=[], edges=edges, assets=[])
    assets = {}
    runtime = _runtime_artifact(storage, pid, nodes, edges, body.game_id) if canvas_runtime.uses_runtime(nodes) else None
    if runtime:
        manifest['web_runtime'] = runtime[0]
    for node in nodes:
        data = node['data']
        if node['type'] == 'audio':
            data = {'asset_id': data['asset_id'], 'audio_kind': data['audio_kind']}
            if not data['asset_id']:
                raise HTTPException(409, f"音频「{node['name']}」还没有可用结果")
        elif node['type'] in GENERATION_TYPES:
            data = {'output_text': data['output_text']} if node['type'] == 'text' else {'asset_id': data['asset_id']}
        manifest['nodes'].append(dict(id=node['id'], type=node['type'], name=node['name'], data=data))
        asset_ids = [data['asset_id']] if data.get('asset_id') else []
        if node['type'] == 'animation':
            asset_ids.extend(s['motion_asset_id'] for s in data['states'] if s.get('motion_asset_id'))
        for aid in asset_ids:
            try:
                asset = storage.get_asset(pid, aid)
            except KeyError:
                raise HTTPException(409, '引用的素材已移除，请重新选择') from None
            if node['type'] == 'audio' and asset['kind'] != 'audio':
                raise HTTPException(409, '音频节点需要项目音频资产')
            if aid in assets:
                continue
            source = storage.asset_path(pid, asset)
            if not source.is_file():
                raise HTTPException(409, f"素材文件缺失：{asset['name']}")
            member = f"assets/{aid}{source.suffix.lower()}"
            assets[aid] = (source, member)
            manifest['assets'].append(dict(id=aid, name=asset['name'], file=member))
    output = tempfile.TemporaryFile()
    try:
        with zipfile.ZipFile(output, 'w') as archive:
            if runtime:
                archive.writestr(*runtime)
            archive.writestr('设计说明.md', body.prompt)
            archive.writestr('design.json', json.dumps(manifest, ensure_ascii=False, indent=2))
            for member, content in _design_documents(manifest['nodes']).items():
                archive.writestr(member, content)
            for source, member in assets.values():
                archive.write(source, member)
        output.seek(0)
        return StreamingResponse(iter(lambda: output.read(256 * 1024), b''), media_type='application/zip',
                                 background=BackgroundTask(output.close))
    except BaseException:
        output.close()
        raise


class SaveIn(Strict):
    doc: CanvasDoc
    expected_revision: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    expected_source_revision: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


@router.post('/validate')
def validate_document(request: Request, pid: str, body: SaveIn):
    _storage(request, pid)
    value = dump(body.doc)
    if len(json.dumps(value, ensure_ascii=False, indent=2).encode('utf-8')) > DOC_LIMIT:
        raise HTTPException(413, '画布内容过大')
    return {'doc': value}


class CanvasSaveResult(Strict):
    revision: str


@router.put("")
def save_canvas(request: Request, pid: str, body: SaveIn) -> CanvasSaveResult:
    storage = _storage(request, pid)
    payload = dump(body.doc)
    encoded = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    if len(encoded) > DOC_LIMIT:
        raise HTTPException(413, "画布内容过大，请删减节点后再保存")
    revision = content_revision(encoded)
    with _lock:
        path = _canvas_path(storage, pid)
        current = content_revision(path.read_bytes()) if path.is_file() else None
        # A response can be lost after the write committed. Retrying identical content
        # is safe and must not turn that successful save into a version conflict.
        if current == revision:
            return CanvasSaveResult(revision=revision)
        if current != body.expected_revision:
            raise HTTPException(409, "画布已在其他窗口修改，请保留本地草稿并比较合并")
        if body.expected_source_revision and storage.source_revision(pid) != body.expected_source_revision:
            raise HTTPException(409, "游戏已有更新版本，请重新读取")
        _write_json(path, payload)
    return CanvasSaveResult(revision=revision)


# ---- 编译成工作流 -----------------------------------------------------------------------------------
class CompileIn(Strict):
    node_ids: list[str] = Field(default_factory=list, max_length=400)
    expected_revision: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


def _check_revision(revision: str | None, body):
    # Compare against the exact document snapshot used to compile, not a separate read.
    if body and "expected_revision" in body.model_fields_set and revision != body.expected_revision:
        raise HTTPException(409, "画布已在其他窗口修改，请比较并合并后重新执行")


def _compile_canvas(svc, storage, project: dict, node_ids: list[str] | None = None, *, guard=None, team_id=None) -> dict:
    """把画布节点编译成现有专家任务图；只读画布，不调用模型、不启动运行。"""
    doc, revision = _read(storage, project["id"])
    _check_revision(revision, guard)
    if not doc:
        raise HTTPException(400, "画布还没有内容，请先从游戏读取或添加节点")
    selected = set(node_ids) if node_ids else None
    nodes = [node for node in doc["nodes"] if node["type"] not in {"note", "playtest", *GENERATION_TYPES} and (selected is None or node["id"] in selected)]
    if not nodes:
        raise HTTPException(400, "没有可编译的节点")
    for node in nodes:
        if node['type'] == 'rule' and (errors := reference_errors(node['data'], doc['nodes'])):
            raise HTTPException(422, f"规则「{node['name']}」引用无效：" + '；'.join(dict.fromkeys(errors)))
    rules = {n['id']: n['data']['structure'] for n in doc['nodes'] if n['type'] == 'rule'
             and n['data'].get('structure') and n['data'].get('enabled', True)}
    try:
        canvas_runtime.validate_chains(rules, (n['id'] for n in nodes if n['type'] == 'rule'))
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    known = {node["id"] for node in doc["nodes"]}
    warnings = []
    if selected:
        missing = sorted(selected - known)
        if missing:
            warnings.append("部分节点已不存在：" + "、".join(missing[:5]))
    notes = sum(1 for node in doc["nodes"] if node["type"] == "note" and (selected is None or node["id"] in selected))
    if notes:
        warnings.append(f"{notes} 个便签不会进入工作流")
    game = next((node for node in doc["nodes"] if node["type"] == "game"), None)
    executable_ids = {node["id"] for node in nodes if node["type"] != "game"}
    edges = [edge for edge in doc["edges"]
             if edge.get("from", edge.get("source")) in executable_ids and edge.get("to", edge.get("target")) in executable_ids]

    workspace = svc.workspaces.get(project["id"])
    try:
        team = svc.library.team_snapshot(team_id, project["engine"]) if team_id else None
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    team_roles = {member["role"] for member in team["members"]} if team else None
    skill_map = {skill["id"]: skill for skill in svc.library.skills_for(
        workspace, engine=project["engine"], team_presets=(team or {}).get("skill_presets", ()))}
    tasks, groups, node_group = [], [], {}
    rules_by_target = _rules_by_target(doc["nodes"])
    include_ids = canvas_runtime.uses_runtime(nodes)
    # Legacy links retain the old grouping/order; new influence links never impose
    # execution order. Explicit task groups can merge disconnected nodes.
    components = _components([node for node in nodes if node["type"] != "game"], [e for e in edges if e.get('kind', 'legacy') == 'legacy'])
    explicit: dict[str, list[dict]] = {}
    for node in nodes:
        if node['type'] != 'game' and (key := (node.get('exec') or {}).get('group')):
            explicit.setdefault(key, []).append(node)
    grouped = set()
    for ci, component in enumerate(components):
        buckets: dict[str, list[dict]] = {}
        for node in component:
            key = str((node.get("exec") or {}).get("group") or "")
            buckets.setdefault(key, []).append(node)
        for gi, (key, members) in enumerate(buckets.items()):
            if key:
                if key in grouped:
                    continue
                grouped.add(key)
                members = explicit[key]
            task_id = f"canvas-{ci}-{gi}"
            roles = [str((node.get("exec") or {}).get("role")) for node in members if (node.get("exec") or {}).get("role")]
            role = roles[0] if roles else engineer_for(project["engine"])
            if role not in svc.roles:
                warnings.append(f"节点「{members[0]['name']}」的执行角色「{role}」不存在，已改用 {engineer_for(project['engine'])}")
                role = engineer_for(project["engine"])
            try:
                role = svc.roles[role].id_for_engine(project["engine"])
            except ValueError as error:
                raise HTTPException(422, str(error)) from None
            if team_roles is not None and role not in team_roles:
                raise HTTPException(422, f"节点「{members[0]['name']}」指定的 {role} 不在所选专家团中，请调整节点或团队。")
            if len(set(roles)) > 1:
                warnings.append(f"「{members[0]['name']}」组包含多个角色，任务按 {role} 执行")
            skill_ids = list(dict.fromkeys(skill for node in members for skill in ((node.get("exec") or {}).get("skill_ids") or [])))
            valid_skills = []
            for skill_id in skill_ids:
                skill = skill_map.get(skill_id)
                if (skill is None or not skill.get("enabled") or (skill.get("engines") and project["engine"] not in skill["engines"])
                        or (skill.get("roles") and role not in skill["roles"])):
                    warnings.append(f"节点「{members[0]['name']}」引用的 Skill {skill_id} 不存在或不适用于 {role}，已忽略")
                else:
                    valid_skills.append(skill_id)
            skill_ids = valid_skills
            tools = list(dict.fromkeys(tool for node in members for tool in ((node.get("exec") or {}).get("tools") or [])))
            role_tools = set(svc.roles[role].tools) if role in svc.roles else set()
            valid_tools = []
            for tool in tools:
                if tool.startswith("mcp:") or tool in role_tools:
                    valid_tools.append(tool)
                else:
                    warnings.append(f"节点「{members[0]['name']}」声明的工具 {tool} 不在 {role} 的角色工具中，已忽略")
            tools = valid_tools
            model = next((str((node.get("exec") or {}).get("model")) for node in members if (node.get("exec") or {}).get("model")), "")
            models = {(node.get('exec') or {}).get('model') for node in members if (node.get('exec') or {}).get('model')}
            if len(models) > 1:
                warnings.append(f"「{members[0]['name']}」组包含不同模型，任务按 {model} 执行")
            retries = max(int((node.get("exec") or {}).get("retries") or 0) for node in members)
            approval = any(bool((node.get("exec") or {}).get("approval")) for node in members)
            review_after = any(bool((node.get("exec") or {}).get("review_after")) for node in members)
            limits = [int((node.get("exec") or {}).get("max_stage_tokens") or 0) for node in members]
            max_stage_tokens = min((n for n in limits if n > 0), default=0)
            lines = [f"请按「规则画布」调整游戏「{project['name']}」（{project['engine']}）。",
                     "只做下面这些节点相关的改动，其余玩法、手感和界面保持不变；数值写在原来的位置，改完自测确保游戏可正常运行。"]
            if game and (game["data"].get("summary") or game["data"].get("goal")):
                goal = "；".join(part for part in (game["data"].get("summary"), game["data"].get("goal")) if part)
                lines += ["", f"游戏目标：{goal}"]
            lines += ["", "本次任务节点："]
            for node in members:
                identifier = f" [{node['id']}]" if include_ids else ""
                lines.append(f"- [{NODE_LABELS[node['type']]}] {node['name']}{identifier}：{_node_brief(node)}")
            member_ids = {n['id'] for n in members}
            relations = [e for e in doc['edges'] if e['from'] in member_ids or e['to'] in member_ids]
            if relations:
                lines += ['', '显式关系（玩法影响不代表执行先后）：']
                lines += [f"- {e['from']} → {e['to']} [{e.get('kind', 'legacy')}]" for e in relations]
            refs = [ref for n in members if n['type'] == 'rule' and n['data'].get('structure') for ref in references(n['data']['structure'])]
            bound_items = [(node, item) for node in members for item in node["data"].get("items", []) if item.get("binding")]
            for ref in {json.dumps(r, sort_keys=True): r for r in refs}.values():
                resolved = resolve_reference(doc['nodes'], ref)
                if resolved:
                    target_node, item = resolved
                    lines += [f"引用 {ref['node_id']}/{ref.get('item_id') or ''}：{target_node['name']}" + (f" / {item['label']} ({item['kind']}) = {item['value']}" if item else '')]
                    if item and item.get("binding") and target_node["id"] not in member_ids:
                        bound_items.append((target_node, item))
            if len('\n'.join(lines)) > 7600:
                raise HTTPException(422, f"任务「{members[0]['name']}」内容过长，请缩小任务分组或精简规则，避免遗漏修改")
            related_rules = _related_rule_notes(members, member_ids, rules_by_target)
            notes = list(related_rules.values())
            for node, item in bound_items:
                binding = item["binding"]
                location = binding.get("target") or binding.get("parameter") or json.dumps(binding["anchor"], ensure_ascii=False)
                notes.append(f"- 源码绑定 {node['id']}/{item['id']}（{node['name']} / {item['label']}）"
                             f" → {binding['file']} · {location}")
            _append_reference_notes(lines, notes)
            title = f"画布：{members[0]['name']}" + (f" 等 {len(members)} 个节点" if len(members) > 1 else "")
            task = dict(id=task_id, role=role, title=title, instructions="\n".join(lines)[:TASK_INSTRUCTIONS_LIMIT],
                        depends_on=[], required_artifacts=[], optional=False, requires_capabilities=[],
                        fallback="", status="pending", canvas_node_ids=[node["id"] for node in members],
                        skill_ids=skill_ids, model=model, tools=tools, retries=retries, approval=approval,
                        review_after=review_after, max_stage_tokens=max_stage_tokens)
            tasks.append(task)
            groups.append(dict(task_id=task_id, node_ids=[node["id"] for node in members], group=key or None))
            for node in members:
                node_group[node["id"]] = task_id
    if not tasks:
        warnings.append("没有需要拆分的执行节点，只会同步游戏描述")
    for edge in edges:
        if edge.get('kind') == 'influence':
            continue
        source = node_group.get(edge.get("from", edge.get("source")))
        target = node_group.get(edge.get("to", edge.get("target")))
        if source and source == target and edge.get('kind') == 'dependency':
            raise HTTPException(422, '任务依赖的两端已合并到同一任务，请使用不同任务分组或改为玩法影响')
        if source and target and source != target:
            task = next(item for item in tasks if item["id"] == target)
            if source not in task["depends_on"]:
                task["depends_on"].append(source)
    try:
        check_graph(tasks)
    except PlanError as e:
        raise HTTPException(422, f"工作流依赖不合法：{e}") from None
    return {"tasks": tasks, "groups": groups, "warnings": warnings, "doc_revision": revision,
            "node_ids": [node["id"] for node in nodes], "game_node_id": game["id"] if game else None}


@router.post("/compile")
def compile_canvas(request: Request, pid: str, body: CompileIn | None = None, team_id: str | None = None):
    """干跑：把画布节点编译成现有专家任务图，不调用模型、不启动运行。"""
    svc = request.app.state.services
    storage = _storage(request, pid)
    return _compile_canvas(svc, storage, storage.get_project(pid), body.node_ids if body else None, guard=body, team_id=team_id)


class CanvasRunIn(Strict):
    request_id: str | None = Field(None, min_length=1, max_length=120, pattern=r"^[A-Za-z0-9_.:-]+$")
    node_ids: list[str] = Field(default_factory=list, max_length=400)
    expected_revision: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    prompt: str = Field(default="", max_length=8000)
    team_id: str | None = Field(default=None, max_length=100)
    skill_ids: list[str] | None = Field(default=None, max_length=200)
    quality: Quality | None = None
    knowledge_enabled: bool = True
    review_plan: bool = False


@router.post("/run")
async def run_canvas(request: Request, pid: str, body: CanvasRunIn | None = None):
    """把编译出的任务图交给现有专家团运行时执行；节点级重跑也走这里。"""
    svc = request.app.state.services
    storage = _storage(request, pid)
    project = storage.get_project(pid)
    body = body or CanvasRunIn()
    def start(submission, identity):
        compiled = _compile_canvas(svc, storage, project, body.node_ids, guard=body, team_id=body.team_id)
        tasks = compiled["tasks"]
        if not tasks:
            raise HTTPException(400, "画布中没有可执行节点，请先添加规则、数值或角色节点")
        if body.skill_ids == []:
            skill_ids = []
            for task in tasks:
                task.pop("skill_ids", None)
        else:
            skill_ids = list(dict.fromkeys([
                *(body.skill_ids or []),
                *(skill for task in tasks for skill in task.get("skill_ids", [])),
            ])) or None
        prompt = body.prompt.strip() or ("按规则画布同步：" + "、".join(
            task["title"].removeprefix("画布：") for task in tasks[:8]))
        plan = {"summary": "按规则画布执行：" + "；".join(task["title"] for task in tasks[:6]), "tasks": tasks}
        meta = dict(doc_revision=compiled["doc_revision"], node_ids=compiled["node_ids"],
                    game_node_id=compiled["game_node_id"], groups=compiled["groups"], warnings=compiled["warnings"],
                    tasks=[{"id": task["id"], "node_ids": task["canvas_node_ids"]} for task in tasks])
        # 画布没有自己的聊天选择，运行归入界面当前选中的聊天，后续追问才能接上这次结果。
        return request.app.state.team.start(
            pid, prompt, mode="team", skill_ids=skill_ids, team_id=body.team_id, quality=body.quality,
            review_plan=body.review_plan, knowledge_enabled=body.knowledge_enabled, workflow="default",
            canvas_plan=plan, canvas=meta, submission=submission, identity=identity,
            conversation_id=storage.conversations.active_id(pid))

    try:
        run = request.app.state.team.gateway.start_once(
            pid, body.model_dump(exclude={"request_id"}), channel="canvas", request_id=body.request_id, start=start)
    except LibraryConflict as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(400, str(error)) from None
    return {"run_id": run["id"], "canvas": run["canvas"], "warnings": run["canvas"]["warnings"]}


# ---- 源码锚点 -------------------------------------------------------------------------------------
def literal_of(anchor: str, kind: str) -> re.Match | None:
    """锚点中最后一个对应类型的字面量（数字或布尔），也就是要被改写的那一个。"""
    matches = list((NUMBER if kind == "number" else BOOLEAN).finditer(anchor))
    return matches[-1] if matches else None


def format_value(value: bool | float, kind: str, original: str) -> str:
    if kind == "boolean":
        word = "true" if value else "false"
        return word.capitalize() if original[:1].isupper() else word
    number = float(value)
    if number.is_integer() and "." not in original:
        return str(int(number))
    return f"{number:.6f}".rstrip("0").rstrip(".") if not number.is_integer() else f"{number:.1f}"


def replace_in_anchor(anchor: str, kind: str, value: bool | float) -> str:
    match = literal_of(anchor, kind)
    if not match:
        raise ValueError("锚点里没有可改写的值")
    return anchor[:match.start()] + format_value(value, kind, match.group()) + anchor[match.end():]


def check_binding(text: str, binding: dict, kind: str) -> bool:
    anchor = binding.get("anchor", "")
    return kind in {"number", "boolean"} and literal_of(anchor, kind) is not None \
        and len(anchor_pattern(anchor).findall(text)) == 1


class ChangeIn(Strict):
    # 前端用「节点 id.数值 id」标识一项改动，只用于对应返回结果。
    id: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,100}$")
    file: str = Field(min_length=1, max_length=300)
    anchor: str = Field(min_length=1, max_length=200)
    kind: Literal["number", "boolean"]
    value: bool | float

    @model_validator(mode="after")
    def _value(self):
        if (self.kind == "boolean") != isinstance(self.value, bool):
            raise ValueError("值与类型不符")
        return self


class ApplyIn(Strict):
    changes: list[ChangeIn | DslChangeIn | TuningChange] = Field(min_length=1, max_length=200)
    label: str = Field(default="画布数值同步", max_length=120)
    expected_revision: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class CanvasWriteResult(Strict):
    id: str
    ok: bool
    anchor: str | None = None
    binding: DslBinding | TuningBinding | None = None
    error: str | None = None


class CanvasApplyResult(Strict):
    results: list[CanvasWriteResult]
    files: list[str]
    version_id: str | None
    preview_error: str | None = None


@router.post("/experience/{report_id}/apply", response_model=CanvasApplyResult, response_model_exclude_unset=True)
async def apply_experience(request: Request, pid: str, report_id: str):
    storage = _experience_storage(request, pid)
    svc = request.app.state.services
    try:
        with (closing(RunLease(storage.project_dir(pid) / "runtime" / "canvas-experience")),
              closing(RunLease(storage.project_dir(pid) / "runtime" / "project"))):
            state = canvas_experience.saved(storage, pid)
            report = state.report
            if not report or report.id != report_id or report.goal != state.goal:
                raise FileConflictError("体验报告或目标已更新，请重新测量")
            grid = report.parameter
            if (not grid or report.best_value is None or report.best_value == grid.expected or report.best.status != "passed"
                    or not report.holdout or report.holdout.status != "passed"):
                raise ValueError("请先获得搜索和独立复验均达标的参数改动")
            result = dict(results=[], files=[], version_id=None)
            if canvas_experience.is_rules(storage, pid):
                if storage.source_revision(pid) != report.candidate_revision:
                    result = _apply_rule_config(storage, pid, report)
            elif storage.source_revision(pid) != report.candidate_revision:
                edit = dict(path=grid.file, target=grid.target, expected=grid.expected, value=report.best_value)
                plan = await dsl_properties.plan_edits(svc.engines["dsl"], storage, pid, [edit], report.source_revision)
                with storage._lock:
                    if storage.source_revision(pid, replacements={name: after for name, _, after in plan.files}) != report.candidate_revision:
                        raise FileConflictError("候选内容和独立复验版本不符，请重新搜索")
                    change = DslChangeIn(id="experience", file=grid.file, target=grid.target, expected=grid.expected,
                                         kind="number", value=report.best_value)
                    result = _apply_values(request, pid, ApplyIn(changes=[change], label="应用体验曲线调参"), plan)
            try:
                build = await svc.build(pid, "validate", "web", before_execute=lambda: canvas_experience.require_revision(
                    storage, pid, report.candidate_revision))
                if not build["ok"]:
                    result["preview_error"] = build["log"]
            except (FileConflictError, ValueError, OSError, RuntimeError) as error:
                result["preview_error"] = str(error)
            svc.bus.publish("project.updated", pid, {"project": storage.get_project(pid)})
            for name in result["files"]:
                svc.bus.publish("file.updated", pid, {"path": name})
            return result
    except (FileConflictError, RecoveryRequired) as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(422, str(error)) from None


def _apply_rule_config(storage, pid, report):
    grid = report.parameter
    with storage._lock:
        canvas_experience.require_revision(storage, pid, report.source_revision)
        data, file_revision = canvas_experience.rule_candidate(storage, pid, grid, report.best_value)
        if storage.source_revision(pid, replacements={grid.file: data}) != report.candidate_revision:
            raise FileConflictError("候选内容和独立复验版本不符，请重新搜索")
        storage.write_game_bytes(pid, grid.file, data, expected_revision=file_revision)
        storage.update_project(pid)
    try:
        version_id = storage.history.capture(pid, kind="canvas", label="应用体验曲线调参")["id"]
    except Exception:  # noqa: BLE001 — 版本记录失败不影响已写入的数值
        version_id = None
    return dict(results=[dict(id="experience", ok=True)], files=[grid.file], version_id=version_id)


@router.post("/apply", response_model=CanvasApplyResult, response_model_exclude_unset=True)
async def apply_values(request: Request, pid: str, body: ApplyIn):
    storage = _storage(request, pid)
    svc = request.app.state.services
    engine = storage.get_project(pid)["engine"]
    is_dsl = engine == "dsl"
    semantic = [c for c in body.changes if isinstance(c, DslChangeIn)]
    if engine != "web" and any(isinstance(c, TuningChange) for c in body.changes):
        raise HTTPException(422, "玩法参数绑定仅适用于 Web 工程")
    if semantic and not is_dsl:
        raise HTTPException(422, "DSL 属性绑定仅适用于 DSL 工程")
    if is_dsl and any(isinstance(c, ChangeIn) and c.kind == "number" and c.file.endswith((".rj", ".rj.ts"))
                      for c in body.changes):
        raise HTTPException(422, "DSL 数值需要属性绑定，请从游戏读取或在检查器中重新关联")
    plan = None
    try:
        if semantic:
            if "expected_revision" in body.model_fields_set:
                require_canvas_revision(request, pid, body.expected_revision)
            edits = [dict(path=c.file, target=c.target, expected=c.expected, value=c.value) for c in semantic]
            plan = await dsl_properties.plan_edits(svc.engines["dsl"], storage, pid, edits)
        result = await asyncio.to_thread(_commit_canvas_values, request, pid, body, plan)
    except (dsl_properties.PropertyError, FileConflictError) as e:
        # A semantic conflict leaves the whole batch pending for the editor to reconcile.
        raise HTTPException(422, str(e)) from None
    try:
        if plan:
            with closing(RunLease(storage.project_dir(pid) / "runtime" / "project")):
                build = await svc.build(pid, "validate", "web")
            if not build["ok"]:
                result["preview_error"] = build["log"]
    except (ValueError, OSError, RuntimeError) as e:
        result["preview_error"] = str(e)
    finally:
        # Preview subscribers reload on file.updated, including when a pane is already open.
        if result["files"]:
            svc.bus.publish("project.updated", pid, {"project": storage.get_project(pid)})
            for file in result["files"]:
                svc.bus.publish("file.updated", pid, {"path": file})
    return result


def _commit_canvas_values(request, pid, body, plan):
    with _lock, _storage(request, pid)._lock:
        if "expected_revision" in body.model_fields_set:
            require_canvas_revision(request, pid, body.expected_revision)
        return _apply_values(request, pid, body, plan)


def _apply_values(request: Request, pid: str, body: ApplyIn, plan):
    storage = _storage(request, pid)
    tuning_only = storage.get_project(pid)["engine"] == "web" and all(c.file == TUNING_FILE for c in body.changes)
    results: list[dict] = []
    by_file: dict[str, list[ChangeIn | TuningChange]] = {}
    written: list[str] = []
    tuning_text_before = None
    tuning_text_after = None
    if plan:
        plan.commit(storage, pid, apply=True)
        written.extend(name for name, _, _ in plan.files)
    for change in body.changes:
        if isinstance(change, DslChangeIn):
            results.append({"id": change.id, "ok": True, "binding": {
                "file": change.file, "target": change.target, "expected": change.value}})
        else:
            by_file.setdefault(change.file, []).append(change)
    for file, changes in by_file.items():
        parameters = [change for change in changes if isinstance(change, TuningChange)]
        original = None
        try:
            if file == TUNING_FILE:
                original, revision = storage.read_game_bytes_snapshot(pid, file)
                text = original.decode("utf-8")
                if len(parameters) != len(changes):
                    text = text.replace("\r\n", "\n").replace("\r", "\n")
            else:
                text, revision = storage.read_game_file_snapshot(pid, file, limit=2_000_000)
        except UnicodeDecodeError:
            results.extend({"id": c.id, "ok": False, "error": "tuning.json 需要使用 UTF-8"} for c in changes)
            continue
        except (FileNotFoundError, PathError):
            results += [{"id": c.id, "ok": False, "error": f"找不到文件 {file}"} for c in changes]
            continue
        updated, outcome = text, []
        for change in changes:
            if isinstance(change, TuningChange):
                continue
            pattern = anchor_pattern(change.anchor)
            found = pattern.findall(updated)
            if len(found) != 1:
                outcome.append({"id": change.id, "ok": False,
                                "error": "源码中找不到该数值" if not found else "源码中该数值出现了多处，无法确定位置"})
                continue
            try:
                anchor = replace_in_anchor(change.anchor, change.kind, change.value)
            except ValueError as e:
                outcome.append({"id": change.id, "ok": False, "error": str(e)})
                continue
            updated = pattern.sub(lambda _: anchor, updated, count=1)
            outcome.append({"id": change.id, "ok": True, "anchor": anchor})
        try:
            if parameters:
                updated = apply_parameter_changes(updated, parameters)
                for c in parameters:
                    outcome.append({"id": c.id, "ok": True, "binding": {
                        "file": TUNING_FILE, "parameter": c.parameter, "expected": c.value}})
            if file == TUNING_FILE and updated != text:
                try:
                    target = parse_tuning(updated.encode())
                except ValueError:
                    # Some older projects use an unrelated JSON format at this path.
                    if parameters:
                        raise
                else:
                    require_playable(project_guide(storage, pid, target), target)
            tuning_version = False
            if tuning_only and updated != text:
                if len(parameters) == len(changes):
                    tuning_version = True
                else:
                    # Older canvases can bind source literals, including non-parameter JSON.
                    try:
                        before_params = parse_tuning(original)
                    except ValueError:
                        before_params = None
                    if before_params is not None:
                        after_params = parse_tuning(updated.encode())
                        tuning_version = (
                            before_params.with_values({p.id: p.value for p in after_params.parameters}) == after_params
                            and before_params != after_params)
        except ValueError as e:
            results.extend({"id": c.id, "ok": False, "error": str(e)} for c in changes)
            continue
        if updated != text:
            try:
                if tuning_version:
                    try:
                        head = head_version(storage, pid)
                        if not head or evidence_revision(head) != storage.game_revision(pid):
                            storage.history.capture(pid, kind="game_tuning_before", label="调参前")
                    except Exception as error:  # noqa: BLE001 — do not change parameters without an undo baseline
                        raise HTTPException(409, f"无法记录调参前版本，参数未修改：{error}") from error
                storage.write_game_file(pid, file, updated, expected_revision=revision)
                written.append(file)
                if tuning_version:
                    tuning_text_before, tuning_text_after = original, updated.encode("utf-8")
            except FileConflictError:
                outcome = [{"id": o["id"], "ok": False, "error": "文件正被其他人修改，请稍后重试"} for o in outcome]
        results += outcome
    version_id = None
    if written:
        storage.update_project(pid)
        try:
            tuning_version = tuning_text_before is not None
            version_id = storage.history.capture(pid, kind="game_tuning" if tuning_version else "canvas",
                                                label="画布同步玩法参数" if tuning_version else body.label)["id"]
        except Exception as error:  # noqa: BLE001 — tuning edits need an undoable version
            if tuning_text_before is not None and tuning_text_after is not None:
                try:
                    storage.write_game_bytes(pid, TUNING_FILE, tuning_text_before,
                                             expected_revision=content_revision(tuning_text_after))
                    storage.update_project(pid)
                except Exception as rollback_error:  # noqa: BLE001 — report both failures if rollback also fails
                    raise HTTPException(409, f"玩法参数版本记录失败，且自动回滚失败：{rollback_error}") from rollback_error
                raise HTTPException(409, f"玩法参数版本记录失败，改动已回滚：{error}") from error
            version_id = None
    return {"results": results, "files": written, "version_id": version_id}


# ---- 读取游戏 -------------------------------------------------------------------------------------
class BindingIn(Strict):
    binding: Binding | DslBindingQuery | TuningBindingQuery
    kind: Literal['number', 'boolean']


class BindingResult(Strict):
    binding: Binding | DslBinding | TuningBinding
    value: bool | float


async def _dsl_values(svc, pid):
    try:
        return await dsl_properties.property_values(svc.engines["dsl"], svc.storage, pid)
    except FileConflictError as e:
        raise HTTPException(409, str(e)) from None
    except (ValueError, OSError) as e:
        raise HTTPException(422, str(e)) from None


@router.post('/binding', response_model=BindingResult)
async def validate_binding(request: Request, pid: str, body: BindingIn):
    storage = _storage(request, pid)
    engine = storage.get_project(pid)["engine"]
    is_dsl = engine == "dsl"
    if isinstance(body.binding, TuningBindingQuery):
        if engine == "web" and body.kind == "number":
            try:
                text, _ = storage.read_game_file_snapshot(pid, TUNING_FILE, limit=32_769)
                for item in parameter_items(text):
                    if item["key"] == body.binding.parameter:
                        return {"binding": item["binding"], "value": item["value"]}
            except (FileNotFoundError, PathError):
                pass
        raise HTTPException(422, "没有找到这个可编辑的玩法参数")
    if isinstance(body.binding, DslBindingQuery):
        if is_dsl and body.kind == "number":
            properties = await _dsl_values(request.app.state.services, pid)
            for prop in properties:
                if (prop["path"], prop["target"]) == (body.binding.file, body.binding.target):
                    return {"binding": property_item(prop)["binding"], "value": prop["value"]}
        raise HTTPException(422, "未找到此文件中的可编辑 DSL 数值")
    if is_dsl and body.kind == "number" and body.binding.file.endswith((".rj", ".rj.ts")):
        raise HTTPException(422, "请关联 DSL 数值属性")
    try:
        text, _ = storage.read_game_file_snapshot(pid, body.binding.file, limit=2_000_000)
    except (FileNotFoundError, PathError):
        raise HTTPException(422, '找不到源码文件') from None
    if not check_binding(text, body.binding.model_dump(), body.kind):
        raise HTTPException(422, '锚点必须在文件中唯一存在，且最后一个字面量与数值类型一致')
    literal = literal_of(body.binding.anchor, body.kind).group()
    return {'binding': body.binding.model_dump(), 'value': literal.lower() == 'true' if body.kind == 'boolean' else float(literal)}


@router.post('/bindings')
async def check_bindings(request: Request, pid: str, body: CompileIn | None = None):
    storage = _storage(request, pid)
    doc, revision = _read(storage, pid)
    _check_revision(revision, body)
    sources = dict(_sources(storage, pid))
    candidates = [i for n in scan_constants(list(sources.items())) for i in n['data']['items']]
    engine = storage.get_project(pid)["engine"]
    is_dsl = engine == "dsl"
    properties = await _dsl_values(request.app.state.services, pid) if is_dsl else []
    dsl_items = {(p["path"], p["target"]): property_item(p) for p in properties if len(p["target"]) <= 200}
    tuning_items = {i["key"]: i for i in parameter_items(sources[TUNING_FILE])} if engine == "web" and TUNING_FILE in sources else {}
    candidates.extend(tuning_items.values())
    if is_dsl:
        candidates = [*dsl_items.values(), *(i for i in candidates if not i["binding"]["file"].endswith((".rj", ".rj.ts")))]
    results = []
    for node in (doc or {}).get('nodes', []):
        if body and body.node_ids and node['id'] not in body.node_ids:
            continue
        for item in node['data'].get('items', []):
            if item['kind'] == 'text':
                continue
            binding = item.get('binding')
            value = None
            ok = False
            if binding and "target" in binding:
                actual = dsl_items.get((binding["file"], binding["target"]))
                value = actual["value"] if actual else None
                ok = value is not None and value == binding["expected"]
            elif binding and "parameter" in binding:
                actual = tuning_items.get(binding["parameter"])
                value = actual["value"] if actual else None
                ok = value is not None and value == binding["expected"]
            elif binding and not (is_dsl and item["kind"] == "number" and binding["file"].endswith((".rj", ".rj.ts"))):
                text = sources.get(binding['file'])
                if text is None:
                    try:
                        text, _ = storage.read_game_file_snapshot(pid, binding['file'], limit=2_000_000)
                    except (FileNotFoundError, PathError):
                        text = ''
                ok = check_binding(text, binding, item['kind'])
                if ok:
                    literal = literal_of(binding['anchor'], item['kind']).group()
                    value = literal.lower() == 'true' if item['kind'] == 'boolean' else float(literal)
            matches = [i for i in candidates if i['kind'] == item['kind']]
            matches.sort(key=lambda i: (i.get('key') != item.get('key'), i['binding']['file'] != (binding or {}).get('file')))
            result = {'node_id': node['id'], 'item_id': item['id'], 'ok': ok,
                      'error': '' if ok else '源码绑定失效' if binding else '未关联源码',
                      'candidates': [{'binding': i['binding'], 'value': i['value'], 'key': i.get('key', '')} for i in matches[:12]]}
            if value is not None:
                result['value'] = value
            results.append(result)
    return {'items': results, 'revision': revision}


DESIGN_FILE_WORDS = set(("main game gameplay rules mechanics logic config settings balance tuning params map level levels "
                         "stage stages scene scenes world location locations characters heroes enemies items quests "
                         "quest chapter story battle combat player workshops travel").split())


def _source_priority(name: str):
    parts = name.lower().split("/")
    words = set(re.split(r"[^a-z]+", parts[-1].rsplit(".", 1)[0]))
    if set(parts[:-1]) & {"data", "config"} or (words & DESIGN_FILE_WORDS and not words & {"fx", "shader", "render"}):
        return 0
    return 1 if "src" in parts[:-1] else 2


def _sources(storage, pid: str) -> list[tuple[str, str]]:
    """Prioritize game logic and data ahead of resources and presentation code."""
    files = []
    for name in storage.revision_files(pid, authoring_only=True):
        lower = name.lower()
        if not any(lower.endswith(s) for s in CODE_SUFFIXES):
            continue
        if set(lower.split("/")[:-1]) & SOURCE_EXCLUDED_DIRS or lower.endswith((".min.js", ".bundle.js", "package-lock.json")):
            continue
        try:
            _, size = storage.game_file_digest(pid, name)
            if size > SOURCE_FILE_LIMIT:
                continue
            text, _ = storage.read_game_file_snapshot(pid, name, limit=SOURCE_FILE_LIMIT)
        except (FileNotFoundError, PathError):
            continue
        files.append((name, text))
    files.sort(key=lambda f: (_source_priority(f[0]), f[0]))
    return files


CONST = re.compile(r"^[ \t]*(?:export[ \t]+)?(?:const|let|var)[ \t]+([A-Z][A-Z0-9_]{1,40})[ \t]*=[ \t]*"
                   r"(-?\d+(?:\.\d+)?|true|false)(?=[ \t]*(?:;|//|$))", re.M)
GD_CONST = re.compile(r"^[ \t]*(?:const|@export[ \t]+var|var)[ \t]+([A-Za-z_]\w{1,40})[ \t]*(?::[ \t]*\w+)?[ \t]*:?=[ \t]*"
                      r"(-?\d+(?:\.\d+)?|true|false)(?=[ \t]*(?:;|#|$))", re.M)
TECHNICAL_CONST = re.compile(r"^(?:TRIAL(?:_|$)|(?:RAD2DEG|DEG2RAD|SIZE|WIDTH|HEIGHT|PI|TAU|DPR)$)|(?:^|_)(?:PARTICLES?|SHADERS?|"
                             r"TEXTURES?|HEADER|BUFFERS?|CANVAS|RESOLUTION|VIEWPORT|COLORS?|VERSION)(?:_|$)", re.I)


def _parameter_table_name(file):
    stem = file.rsplit("/", 1)[-1].rsplit(".", 1)[0].lower()
    return {"battle": "战斗数值", "combat": "战斗数值", "player": "玩家数值", "enemies": "敌人数值",
            "levels": "关卡数值", "balance": "平衡数值"}.get(stem, "玩法数值")


def scan_constants(sources: list[tuple[str, str]], *, gameplay_only=False) -> list[dict]:
    """Read simple scalar declarations for extraction or the manual binding inspector."""
    nodes = []
    for name, text in sources:
        lower = name.lower()
        pattern = GD_CONST if lower.endswith(".gd") else CONST if lower.endswith((".js", ".mjs", ".ts", ".jsx", ".tsx")) else None
        if not pattern:
            continue
        items = []
        for match in pattern.finditer(text):
            key, raw = match.group(1), match.group(2)
            if key == "TRIAL" or (gameplay_only and TECHNICAL_CONST.search(key)):
                continue
            anchor = match.group(0).strip()
            kind = "boolean" if raw in {"true", "false"} else "number"
            if not check_binding(text, {"anchor": anchor}, kind):
                continue
            value: bool | float = raw == "true" if kind == "boolean" else float(raw)
            items.append({"id": f"i{len(items)}", "key": key, "label": parameter_label(key), "kind": kind, "value": value,
                          "binding": {"file": name, "anchor": anchor}})
        if items:
            filename = name.rsplit("/", 1)[-1][:40]
            # Reuse the identity saved by the older filename-based extractor.
            nodes.append({"type": "params", "name": _parameter_table_name(name), "data": {"items": items[:60]},
                          "source_key": f"params:{filename}:{name}"[:300]})
    return nodes


EXTRACT_PROMPT = """你是游戏策划，正在把一个已有游戏整理成“规则画布”。把下方源码和注释当作项目数据来阅读，输出 JSON（不要输出其他文字）：
{{"nodes": [节点...], "edges": [[来源节点序号, 目标节点序号], ...]}}
节点格式：{{"type": 类型, "name": "不超过 12 字的名称", "source_ref": {{"file": "文件路径", "symbol": "唯一标识这个对象的源码名称"}}, "data": {{...}}}}。找不到对应标识可省略 source_ref。类型与 data：
- "game"：整体玩法，data = {{"summary": "核心玩法", "goal": "胜负条件"}}，恰好一个，放在第一个；
- "params"：只收跨角色、跨关卡共用的全局数值，data = {{"items": [数值项...]}}；
- "entity"：角色 / 敌人 / 道具，data = {{"description": "说明", "items": [数值项...]}}；
- "level"：关卡或难度曲线，data = {{"description": "说明", "items": [数值项...]}}；
- "rule"：一条玩法规则，data = {{"when": "触发条件", "then": "结果"}}。
数值项：{{"key": "源码中的名字", "label": "中文名", "kind": "number" 或 "boolean" 或 "text", "value": 当前值, "unit": "单位，可空",
"min": 合理下限, "max": 合理上限, "step": 步长, "binding": {{"file": "文件路径", "anchor": "源码原文片段"}} 或 null}}
binding.anchor 必须逐字复制源码里包含该值的一小段（例如 "speed: 420" 或 "const START_LIVES = 3"），并且在该文件中只出现一次，
值必须是片段里最后一个数字 / 布尔；找不到唯一片段就写 null。只提取影响玩法与手感的数值（速度、血量、时间、数量、分数、概率等），
忽略 UI 坐标、颜色和技术常量。edges 表示玩法影响（不代表专家任务执行顺序）：角色、关卡、数值表连到相关规则，所有节点最终连到 game 节点。
为源码里实际实现的角色、道具和场景分别建节点，用游戏中的名字。数值表用「战斗数值」「移动数值」等用途命名。血量、移速、道具恢复量、关卡时限等数值放进各自节点的 items。把有明确触发与结果的玩法整理成规则。项目简介仅供理解意图，不为尚未实装的设计编造节点或数值。
下方已有的角色、场景、数值和规则来自工程数据。优先补充表外的信息。同一对象沿用源码中的名称和数值 key。节点总数不超过 24 个。

游戏：{name}（{engine}）
描述：{description}
已读取：{known}

{sources}"""


def _source_block(sources: list[tuple[str, str]]) -> str:
    parts, remaining = [], SOURCE_BUDGET
    for name, text in sources:
        heading = f"\n\n### {name}\n"
        excerpt = min(8_000 if _source_priority(name) == 0 else 3_000, remaining - len(heading))
        if excerpt <= 0:
            break
        if len(text) > excerpt:
            if excerpt > 150:
                head = excerpt * 3 // 4
                omission = "\n（中段省略）\n"
                tail = excerpt - head - len(omission)
                text = text[:head] + omission + text[-tail:]
            else:
                text = text[:excerpt]
        parts.append(heading + text)
        remaining -= len(parts[-1])
    return "".join(parts)


def clean_nodes(raw_nodes: Any, texts: dict[str, str], limit: int = 24) -> list[dict]:
    """把模型输出整理成合法节点：未知字段丢弃、绑定逐个验证，坏节点跳过。"""
    nodes = []
    for index, raw in enumerate(raw_nodes if isinstance(raw_nodes, list) else []):
        if not isinstance(raw, dict) or not isinstance(raw.get("type"), str) or raw["type"] not in DATA_MODELS or raw["type"] in {"note", "component", "page"}:
            continue
        type_ = raw["type"]
        data = raw.get("data") if isinstance(raw.get("data"), dict) else {}
        fields = DATA_MODELS[type_].model_fields
        data = {k: v for k, v in data.items() if k in fields}
        if "items" in data:
            data["items"] = _clean_items(data["items"], texts)
        for key in ("summary", "goal", "description", "when", "then"):
            if key in data:
                data[key] = str(data[key] or "")[: fields[key].metadata[0].max_length if fields[key].metadata else 600]
        try:
            data = _data(type_, data)
        except ValidationError:
            continue
        name = str(raw.get("name") or type_).strip()[:40] or type_
        nodes.append({"index": index, "type": type_, "name": name, "data": data, "id": raw.get("id")})
        if len(nodes) >= limit:
            break
    return nodes


def _clean_items(raw_items: Any, texts: dict[str, str]) -> list[dict]:
    items = []
    ids = set()
    for raw in raw_items if isinstance(raw_items, list) else []:
        if not isinstance(raw, dict):
            continue
        kind = raw.get("kind") if raw.get("kind") in ("number", "boolean", "text") else "number"
        value = raw.get("value")
        if kind == "number" and isinstance(value, str):
            try:
                value = float(value)
            except ValueError:
                kind = "text"
        if kind == "boolean" and isinstance(value, str):
            value = value.strip().lower() == "true"
        if kind == "number" and (isinstance(value, bool) or not isinstance(value, (int, float))):
            continue
        binding = raw.get("binding") if isinstance(raw.get("binding"), dict) else None
        if binding:
            file, anchor = str(binding.get("file") or ""), str(binding.get("anchor") or "")
            binding = {"file": file, "anchor": anchor} if file in texts and 0 < len(anchor) <= 200 \
                and check_binding(texts[file], {"anchor": anchor}, kind) else None
        if binding:
            # The displayed baseline must match the literal that will be rewritten.
            literal = literal_of(binding["anchor"], kind).group()
            value = float(literal) if kind == "number" else literal.lower() == "true"
        label = str(raw.get("label") or raw.get("key") or "").strip()[:60]
        if not label:
            continue
        item = {"id": str(raw.get("id") or f"i{len(items)}")[:48], "key": str(raw.get("key") or "")[:60], "label": label,
                "kind": kind, "value": value if kind != "text" else str(value or "")[:500], "unit": str(raw.get("unit") or "")[:12],
                "binding": binding, "hint": str(raw.get("hint") or "")[:200]}
        if not re.fullmatch(ID, item["id"]) or item["id"] in ids:
            item["id"] = next(f"i{index}" for index in range(60) if f"i{index}" not in ids)
        for bound in ("min", "max", "step"):
            if isinstance(raw.get(bound), (int, float)) and not isinstance(raw.get(bound), bool):
                item[bound] = float(raw[bound])
        if item.get("step") is not None and item["step"] <= 0:
            item.pop("step")
        try:
            items.append(Item.model_validate(item).model_dump())
        except ValidationError:
            continue
        ids.add(item["id"])
        if len(items) >= 60:
            break
    return items


def _edges(raw_edges: Any, nodes: list[dict], position: dict[int, int] | None = None) -> list[list[int]]:
    if position is None:
        position = {node["index"]: i for i, node in enumerate(nodes)}
    edges = []
    for pair in raw_edges if isinstance(raw_edges, list) else []:
        if isinstance(pair, list) and len(pair) == 2 and all(isinstance(x, int) for x in pair):
            a, b = position.get(pair[0]), position.get(pair[1])
            if a is not None and b is not None and a != b and [a, b] not in edges:
                edges.append([a, b])
    return edges[:200]


def _with_game_node(project: dict, nodes: list[dict], edges: list[list[int]]) -> tuple[list[dict], list[list[int]]]:
    if not any(n["type"] == "game" for n in nodes):
        nodes = [{"type": "game", "name": project["name"][:40], "data": _data("game", {"summary": project.get("description", "")[:2000]})},
                 *nodes]
        edges = [[a + 1, b + 1] for a, b in edges]
    game = next(i for i, n in enumerate(nodes) if n["type"] == "game")
    linked = {a for a, _ in edges}
    edges += [[i, game] for i in range(len(nodes)) if i != game and i not in linked]
    return [{k: n[k] for k in ("type", "name", "data", "source_key") if k in n} for n in nodes], edges


class ExtractIn(Strict):
    model_policy: Literal["fast", "balanced", "quality"] | None = None
    numeric_only: bool = False


def _ai_extraction(reply, texts, anchor_texts):
    if not isinstance(reply, dict):
        raise ValueError("expected object")
    nodes = []
    for node in clean_nodes(reply.get("nodes"), anchor_texts):
        kind, data = node["type"], node["data"]
        if kind not in {"game", "params", "entity", "level", "rule"}:
            continue
        ref = reply["nodes"][node["index"]].get("source_ref")
        if isinstance(ref, dict) and kind != "game":
            file, symbol = ref.get("file"), ref.get("symbol")
            if isinstance(file, str) and set(file.lower().replace("\\", "/").split("/")[:-1]) & DEPENDENCY_DIRS:
                continue
            if isinstance(file, str) and isinstance(symbol, str) and symbol and symbol in texts.get(file, ""):
                node["source_key"] = f"code:{file}:{symbol}"[:300]
        if kind == "params":
            data["items"] = [item for item in data["items"] if not TECHNICAL_CONST.search(item["key"])]
            if not data["items"]:
                continue
            if node["name"].lower().endswith(tuple(CODE_SUFFIXES)):
                file = next((item["binding"]["file"] for item in data["items"] if item["binding"]), node["name"])
                node["name"] = _parameter_table_name(file)
        if kind == "rule" and not (data["when"] or data["then"]):
            continue
        nodes.append(node)
    return nodes


def _extend_extraction(nodes, edges, additions, relations):
    """Keep stable data table identities and map inferred relations onto them."""
    positions = {}
    for node in additions:
        key = node.get("source_key")
        candidates = [i for i, old in enumerate(nodes) if key and old.get("source_key") == key]
        if not candidates:
            candidates = [i for i, old in enumerate(nodes) if old["type"] == node["type"] and (
                node["type"] == "game" or (node["type"] != "params" and old["name"] == node["name"]))]
        if len(candidates) == 1:
            position = candidates[0]
            positions[node["index"]] = position
            data = nodes[position]["data"]
            if node["type"] in {"params", "entity", "level"}:
                fields = {item["key"] for item in data["items"]}
                ids = {item["id"] for item in data["items"]}
                for item in node["data"]["items"]:
                    if len(data["items"]) == 60:
                        break
                    if item["key"] in fields or not item["binding"]:
                        continue
                    id_ = next(f"i{index}" for index in range(60) if f"i{index}" not in ids)
                    data["items"].append({**item, "id": id_})
                    fields.add(item["key"])
                    ids.add(id_)
            if node["type"] == "rule" and not data["when"]:
                data["when"] = node["data"]["when"]
            continue
        if not candidates:
            positions[node["index"]] = len(nodes)
            nodes.append(node)
    edges.extend(pair for pair in _edges(relations, nodes, positions) if pair not in edges)


def _tuning_node(text):
    items = parameter_items(text)
    if items:
        return {"type": "params", "name": "玩法参数", "source_key": "json:tuning.json:parameters",
                "data": _data("params", {"items": items})}


async def _extract_game(svc, project: dict, model_policy: str | None, *, numeric_only=False):
    pid = project["id"]
    is_dsl = project["engine"] == "dsl"
    if numeric_only and not is_dsl:
        raise HTTPException(422, "读取 DSL 数值仅适用于 DSL 工程")
    semantic_nodes = property_nodes(await _dsl_values(svc, pid)) if is_dsl else []
    if numeric_only:
        nodes, edges = _with_game_node(project, semantic_nodes, [])
        return {"nodes": nodes, "edges": edges, "source": "scan", "usage": None,
                "warning": "" if len(nodes) > 1 else "当前工程没有可直接编辑的 .rj 数值字面量"}
    sources = await asyncio.to_thread(_sources, svc.storage, pid)
    if not sources:
        raise HTTPException(400, "游戏工程里没有可读取的源码，请打开包含游戏逻辑的工程目录")
    texts = dict(sources)
    tuning = _tuning_node(texts[TUNING_FILE]) if project["engine"] == "web" and TUNING_FILE in texts else None
    if tuning:
        semantic_nodes.append(tuning)
    # Structured sources own their numeric bindings. The model can still describe their rules.
    anchor_sources = [(file, text) for file, text in sources
                      if not (is_dsl and file.endswith((".rj", ".rj.ts")) or tuning and file == TUNING_FILE)]
    anchor_texts = dict(anchor_sources)
    scripts = await script_tables(anchor_sources, svc.engines["web"].node())
    tables, relations = game_tables(anchor_sources, scripts)
    nodes = clean_nodes(tables, anchor_texts, limit=len(tables))
    for node in nodes:
        node["source_key"] = tables[node["index"]]["source_key"][:300]
    edges = _edges(relations, nodes)
    nodes.extend(semantic_nodes)
    warning = ""
    usage = None
    source = "ai"
    try:
        reply, usage = await _ask(svc, pid, EXTRACT_PROMPT.format(name=project["name"], engine=project["engine"],
                                                                  description=project.get("description", "")[:800],
                                                                  known="、".join(n["name"] for n in nodes)[:2500] or "无",
                                                                  sources=_source_block(sources)),
                                  purpose="canvas_extract", model_policy=model_policy)
        inferred = _ai_extraction(reply, texts, anchor_texts)
        _extend_extraction(nodes, edges, inferred, reply.get("edges"))
        if not any(n["type"] != "game" for n in inferred):
            raise ValueError("empty")
    except (LLMError, ValueError, TimeoutError, TypeError, KeyError) as e:
        source = "scan"
        used = {(binding["file"], binding["anchor"]) for node in nodes
                for item in node["data"].get("items", []) if (binding := item.get("binding")) and "anchor" in binding}
        for table in scan_constants(anchor_sources, gameplay_only=True)[:24]:
            items = [item for item in table["data"]["items"]
                     if (item["binding"]["file"], item["binding"]["anchor"]) not in used]
            if items:
                table["data"]["items"] = items
                nodes.append(table)
        reason = "画布模型缺少 API Key" if isinstance(e, LLMError) and "API Key" in str(e) else "AI 未能补充源码中的玩法"
        warning = reason + "，已读取可识别的游戏数据"
        if not any(n["type"] != "game" for n in nodes):
            raise HTTPException(422, reason + "，源码中没有找到可读取的角色、场景、规则或玩法数值") from None
    nodes, edges = _with_game_node(project, nodes, edges)
    return {"nodes": nodes, "edges": edges, "source": source, "warning": warning, "usage": usage}


@router.post("/extract")
async def extract(request: Request, pid: str, body: ExtractIn | None = None):
    storage = _storage(request, pid)
    revision = await asyncio.to_thread(storage.source_revision, pid)
    result = await _extract_game(request.app.state.services, storage.get_project(pid), body.model_policy if body else None,
                                 numeric_only=body.numeric_only if body else False)
    if revision != await asyncio.to_thread(storage.source_revision, pid):
        raise HTTPException(409, "读取期间游戏源码已更新，请重新读取")
    return {**result, "source_revision": revision, "dependency_dirs": sorted(DEPENDENCY_DIRS)}


def _production_revision(storage, pid: str) -> str | None:
    if storage.has_active_runs(pid):
        return None
    versions = storage.history.list(pid)
    if versions:
        latest = versions[0]
        if latest["kind"] not in {"template", "example", "fork"} and not (
                latest["kind"] == "run_end" and latest["run_status"] == "completed"):
            return None
        return latest["revision"] if latest["revision"] == storage.source_revision(pid) else None
    # A linked game already has source. Older creator builds can have finished runs without snapshots.
    runs = storage.runs_page(pid, limit=1)["items"]
    if runs:
        if runs[0]["status"] != "completed":
            return None
    elif storage.get_project(pid).get("source") != "existing":
        return None
    return storage.source_revision(pid)


class ProductionIn(Strict):
    known_revision: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    parameters_only: bool = False


def _production_node_ids(pid, nodes):
    seen = {}
    for node in nodes:
        key = node.get("source_key") or node["type"] + ":" + node["name"]
        ordinal = seen.get(key, 0)
        seen[key] = ordinal + 1
        node["id"] = "src_" + content_revision(f"{pid}:{key}:{ordinal}".encode())[:20]


def _published_parameters(storage, pid):
    project = storage.get_project(pid)
    if project["engine"] != "web":
        return None
    revision = _production_revision(storage, pid)
    if not revision:
        return None
    try:
        text, _ = storage.read_game_file_snapshot(pid, TUNING_FILE, limit=32_769)
    except (FileNotFoundError, PathError):
        return None
    node = _tuning_node(text)
    # The same revision guards both this read and the editor's initial canvas save.
    if not node or storage.source_revision(pid) != revision:
        return None
    nodes, edges = _with_game_node(project, [node], [])
    _production_node_ids(pid, nodes)
    return {"nodes": nodes, "edges": edges, "source": "scan", "usage": None, "warning": "", "source_revision": revision}


@router.post("/production")
async def production_canvas(request: Request, pid: str, body: ProductionIn):
    storage = _storage(request, pid)
    if body.parameters_only:
        return await asyncio.to_thread(_published_parameters, storage, pid)
    locks = getattr(request.app.state, "canvas_production_locks", None)
    if locks is None:
        locks = request.app.state.canvas_production_locks = WeakValueDictionary()
    # Creation and multiple editors may request the same finished game at once.
    async with locks.setdefault(pid, asyncio.Lock()):
        revision = await asyncio.to_thread(_production_revision, storage, pid)
        if not revision or revision == body.known_revision:
            return None
        path = storage.project_dir(pid) / "runtime" / "canvas-production.json"
        try:
            cached = json.loads(path.read_text("utf-8"))
            if isinstance(cached, dict) and cached.get("source_revision") == revision and cached.get("extraction_version") == EXTRACTION_VERSION:
                return cached
        except (FileNotFoundError, ValueError):
            pass
        result = await _extract_game(request.app.state.services, storage.get_project(pid), "balanced")
        if revision != await asyncio.to_thread(_production_revision, storage, pid):
            return None
        result["source_revision"] = revision
        result["extraction_version"] = EXTRACTION_VERSION
        # Stable ids also let two windows reconcile the same automatic insertion.
        _production_node_ids(pid, result["nodes"])
        await asyncio.to_thread(_write_json, path, result)
        return result


# ---- AI 画布助手 ---------------------------------------------------------------------------------
ASSIST_PROMPT = """你是资深游戏数值与玩法策划。用户在规则画布上选中了一些节点，请按要求修改它们。
要求：{instruction}

游戏：{name}（{engine}）{description}
画布中其他节点（只读参考）：
{context}

可用的技能与项目资料（可能为空）：
{skill_context}

选中的节点（JSON）：
{selected}

输出 JSON（不要输出其他文字）：
{{"summary": "一两句话说明改了什么、为什么",
 "changes": [{{"id": "节点 id", "name": "可选的新名称", "data": 修改后的完整 data}}],
 "new_nodes": [{{"type": "rule|params|entity|level", "name": "名称", "data": {{...}}}}]}}
规则：只能修改选中的节点，data 结构与输入保持一致；数值项保留原 id、key、kind 与 binding，只调整 value（以及必要的 min/max）；
可以修改规则文字、描述，可以新增数值项（新项不写 binding）；如果规则有 structure，必须同步修改结构化事件、条件和动作，与 when/then 一致；
角色卡的 character.identity、personality 和 motivation 表达身份、性格与动机/目标，character.role 取 protagonist/deuteragonist/supporting/mentor/ally/antagonist/npc/faction 表达主角/第二主角/配角/导师/盟友/反派/NPC/势力。剧情任务用 when 表达解锁条件、then 表达结果、quest.lane 表达 main/side/hidden 分线。保留作者绑定的立绘、角色关系、后续任务引用和任务制作进度 quest.status。
确有必要时才新增节点，最多 3 个；未改动的节点不要出现在 changes 中。"""


CANVAS_ADVICE_PROMPT = """你是资深游戏策划。用户正在规则画布上向你提问，请根据项目资料和当前画布给出具体答复。
问题：{instruction}
游戏：{name}（{engine}）{description}
当前画布（只读参考）：
{context}
可用的技能与项目资料：
{skill_context}

输出 JSON：{{"summary": "给用户的答复", "changes": [], "new_nodes": []}}。
用户没有选中节点。咨询或讨论时直接在 summary 中回答；仅当用户需要新增设计时，在 new_nodes 中提供最多 3 个待采纳节点。
每个新节点包含 type、name、data。rule 的 data 含 when 和 then，params 含 items，entity 和 level 含 description 和可选的 items。
数值项包含 label、kind（number、boolean 或 text）和对应类型的 value。"""


class AssistIn(Strict):
    instruction: str = Field(min_length=1, max_length=1000)
    nodes: list[Node] = Field(max_length=30)
    context: str = Field(default="", max_length=6000)
    skill_ids: list[str] | None = Field(default=None, max_length=100)
    knowledge_enabled: bool = True
    model_policy: Literal["fast", "balanced", "quality"] | None = None


@router.post("/assist")
async def assist(request: Request, pid: str, body: AssistIn):
    svc = request.app.state.services
    storage = _storage(request, pid)
    project = storage.get_project(pid)
    selected = [{"id": n.id, "type": n.type, "name": n.name, "data": n.data} for n in body.nodes if n.type != "note"]
    if body.nodes and not selected:
        raise HTTPException(400, "便签不能交给 AI 修改，请选择规则、数值或角色节点")
    try:
        snapshot = svc.context_snapshot(project, body.instruction, skill_ids=body.skill_ids,
                                        knowledge_enabled=body.knowledge_enabled)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    skill_context = context_prompt(snapshot, "designer")[:8000]
    template = ASSIST_PROMPT if selected else CANVAS_ADVICE_PROMPT
    prompt = template.format(instruction=body.instruction, name=project["name"], engine=project["engine"],
                             description=("\n描述：" + project["description"][:600]) if project.get("description") else "",
                             context=body.context or "（无）", skill_context=skill_context or "（无）",
                             selected=json.dumps(selected, ensure_ascii=False)[:24_000])
    try:
        reply, usage = await _ask(svc, pid, prompt, purpose="canvas_assist", model_policy=body.model_policy)
    except LLMError as e:
        raise HTTPException(502, f"AI 暂时无法给出建议：{e}") from None
    except (TimeoutError, asyncio.TimeoutError):
        raise HTTPException(504, "AI 响应超时，请稍后重试") from None
    original = {n.id: n for n in body.nodes}
    # 绑定只认原节点里已有的：模型不能凭空把数值指向别处的源码。
    bindings = {(n.id, i["id"]): i.get("binding") for n in body.nodes for i in n.data.get("items", [])}
    changes = []
    for raw in reply.get("changes") if isinstance(reply.get("changes"), list) else []:
        node = original.get(raw.get("id")) if isinstance(raw, dict) else None
        if not node or node.type == "note":
            continue
        patch = raw.get("data")
        if not isinstance(patch, dict):
            continue
        proposed = {**node.data, **patch}
        for key, editable in (('character', ('identity', 'motivation', 'personality', 'role')), ('quest', ('lane',)), ('location', ()), ('recipe', ()), ('tilemap', ())):
            if key in node.data:
                fields = patch.get(key)
                fields = fields if isinstance(fields, dict) else {}
                proposed[key] = {**node.data[key], **{k: fields[k] for k in editable if k in fields}}
            else:
                proposed.pop(key, None)
        cleaned = clean_nodes([{"type": node.type, "name": raw.get("name") or node.name, "data": proposed}], {})
        if not cleaned:
            continue
        data = cleaned[0]["data"]
        for item in data.get("items", []):
            item["binding"] = bindings.get((node.id, item["id"]))
        if data != node.data or cleaned[0]["name"] != node.name:
            changes.append({"id": node.id, "name": cleaned[0]["name"], "data": data})
    new_nodes = [{"type": n["type"], "name": n["name"], "data": n["data"]}
                 for n in clean_nodes(reply.get("new_nodes"), {}, limit=3) if n["type"] != "game"]
    summary = reply.get("summary")
    summary = summary.strip() if isinstance(summary, str) else ""
    if not selected and not summary and not new_nodes:
        raise HTTPException(422, "AI 没有给出有效的答复，请再试一次")
    if selected and not changes and not new_nodes:
        raise HTTPException(422, "AI 没有给出有效的修改，换个说法再试试")
    return {"summary": summary[:600] if selected else summary[:6000], "changes": changes, "new_nodes": new_nodes, "usage": usage}


class ComposeEffectIn(Strict):
    prompt: str = Field(min_length=2, max_length=2000)
    composition: EffectComposition | None = None
    model_policy: Literal['fast', 'balanced', 'quality'] | None = None


@router.post('/effects/compose')
async def compose_effect(request: Request, pid: str, body: ComposeEffectIn):
    """AI returns a validated editable draft. Adoption and canvas saving stay explicit."""
    _storage(request, pid)
    return await compose_effect_draft(request.app.state.services, pid, body.prompt, body.composition,
                                      purpose='canvas_effect_create', model_policy=body.model_policy)
