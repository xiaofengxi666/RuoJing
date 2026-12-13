"""Turn a bounded snapshot of a game's saved work into editable ecosystem resources."""
import copy
import json

from fastapi import HTTPException
from pydantic import ValidationError

from .capabilities import (BROWSER_ENGINES, CAPABILITY_IDS, CAPABILITY_SPEC_MAP, ENGINE_IDS, ENGINEER_ROLES,
                           engineer_for, is_mcp_capability)
from .events import now
from .skill_distill import _excerpt, run_record

LABELS = {"skill": "项目方法", "expert": "专家预设", "plugin": "制作插件"}
DEFAULT_DUTIES = {
    "producer": "确认本次范围、输入与验收目标，协调专家交接并记录待确认事项。",
    "qa": "按照明确的验收标准检查交付内容，分别记录已验证、失败与未验证项。",
    "playtester": "实际试玩核心操作、暂停与重开，检查桌面和手机交互，记录观察结果。",
}


def _text(value, limit):
    return _excerpt(str(value or "").strip(), limit)


def project_snapshot(services, project_id):
    storage = services.storage
    project = storage.get_project(project_id)
    engine = project["engine"]
    if engine not in ENGINE_IDS:
        raise ValueError("此项目的引擎暂不支持转为开发资源。")
    engineer = engineer_for(engine)
    required = ["producer", engineer, "qa", *(["playtester"] if engine in BROWSER_ENGINES else [])]
    allowed = {role.id for role in services.roles.values() if not role.engines or engine in role.engines}
    allowed -= ENGINEER_ROLES - {engineer}
    if engine not in BROWSER_ENGINES:
        allowed.discard("playtester")
    duties, runs, criteria, capabilities = {}, [], [], []
    task_count = 0

    def note_cap(cid):
        if (cid in CAPABILITY_SPEC_MAP or is_mcp_capability(cid)) and cid not in capabilities:
            capabilities.append(cid)

    for row in storage.runs_page(project_id, limit=5)["items"]:
        try:
            run = storage.find_run(row["id"], include_events=False)
        except KeyError:
            continue
        if run.get("project_id") != project_id:
            continue
        runs.append(run)
        team_ctx = (run.get("context") or {}).get("team") or {}
        for cid in team_ctx.get("capabilities") or []:
            note_cap(cid)
        for member in team_ctx.get("members", []):
            if member.get("role") in allowed and member.get("instructions"):
                duties.setdefault(member["role"], _text(member["instructions"], 2200))
        for task in run.get("tasks", []):
            if task.get("superseded"):
                continue
            task_count += 1
            for cid in task.get("requires_capabilities") or []:
                note_cap(cid)
            if task.get("role") in allowed:
                duties.setdefault(task["role"], _text(task.get("instructions") or task.get("title"), 2200))
        for criterion in (run.get("acceptance") or {}).get("criteria", [])[:5]:
            description = _text(criterion.get("description"), 180)
            if description and description not in criteria:
                criteria.append(description)
    for asset in storage.list_assets(project_id):
        source = asset.get("source") or ""
        kind = asset.get("kind") or ""
        if kind == "image" and source in {"dashscope", "openai", "kling", "comfyui", "qwen_maas"}:
            note_cap("image")
        elif kind == "model" and source in {"tripo", "meshy", "hunyuan3d_local"}:
            note_cap("model3d")
        elif kind == "model" and source in {"parametric", "blender", "blender_rt"}:
            note_cap("blender")
        elif kind == "audio" and source == "game_audio":
            audio_kind = (asset.get("meta") or {}).get("kind")
            if audio_kind in {"sfx", "music"}:
                note_cap(audio_kind)
        elif kind == "audio" and source in {"fishaudio", "minimax", "volcengine", "qwentts"}:
            note_cap("tts")
        elif kind == "video" and source.startswith("video."):
            note_cap("video")
    members = [{"role": role, "instructions": duties.get(role) or DEFAULT_DUTIES.get(role) or
                f"围绕 {project['name']} 的同类制作需求完成实现，向下一位专家交接产物、限制和验证结果。"}
               for role in dict.fromkeys([*required, *duties]) if role in allowed]

    from .canvas_api import _data, _read
    warnings, canvas = [], []
    try:
        doc, _ = _read(storage, project_id)
    except HTTPException:
        doc = None
        warnings.append("项目画布暂时无法读取，本次仅提取项目目标与任务记录。")
    budget = 14_000
    for node in (doc or {}).get("nodes", []):
        kind = node.get("type")
        if kind not in {"rule", "params", "entity", "level"}:
            continue
        data = copy.deepcopy(node.get("data") or {})
        if kind == "rule":
            # Rules become independent textual templates, without references to source node IDs.
            data = {key: data[key] for key in ("when", "then", "enabled") if key in data}
        else:
            for item in data.get("items", []):
                item["binding"] = None
        try:
            data = _data(kind, data)
        except ValidationError:
            continue
        size = len(json.dumps(data, ensure_ascii=False))
        if size > 4000 or size > budget or len(canvas) >= 8:
            continue
        budget -= size
        role = (node.get("exec") or {}).get("role")
        canvas.append(dict(name=_text(node.get("name") or "项目画布模板", 60), description=_text(data.get("description") or node.get("name"), 300),
                           kind=kind, role=role if role in allowed else None, skill_names=[], skill_ids=[], tools=[], model=None,
                           group=None, data=data))
    parts = [f"来源项目：{_text(project['name'], 80)}", f"制作引擎：{engine} / {project['dimension']}",
             "项目目标：" + (_text(project.get("description"), 1200) or "尚未填写，请在复用前补充适用目标。")]
    brief = project.get("validation_brief")
    if brief:
        parts.append("验证目标：" + _text(json.dumps(brief, ensure_ascii=False), 600))
    for index, run in enumerate(runs):
        limit = 1500 if index == 0 else 1000
        record = run_record(run, limit=limit, storage=storage if index == 0 else None)
        parts.append(f"参考任务 {run['id']}（记录状态：{run.get('status', 'unknown')}）：\n" + _text(record, limit))
    if not runs:
        parts.append("尚无任务记录。本稿根据项目目标整理，制作步骤需要在复用时补充与验证。")
    return dict(project_id=project_id, name=project["name"], engine=engine, dimension=project["dimension"],
                project_updated_at=project["updated_at"], captured_at=now(), run_ids=[run["id"] for run in runs],
                run_count=len(runs), completed_run_count=sum(run.get("status") == "completed" for run in runs),
                task_count=task_count, canvas_count=len(canvas), members=members, canvas=canvas,
                capabilities=sorted(capabilities, key=lambda cid: (0, CAPABILITY_IDS.index(cid)) if cid in CAPABILITY_SPEC_MAP else (1, cid)),
                criteria=criteria[:8], context=_text("\n\n".join(parts), 6500), warnings=warnings)


def project_artifact(snapshot, kind, name="", focus=""):
    project_name = snapshot["name"][:60]
    title = name or f"{project_name} · {LABELS[kind]}"
    purpose = _text(f"从「{snapshot['name']}」提炼的可复用制作方法。{focus}", 300)
    instructions = ("# 适用场景\n用于与参考项目相似的制作任务，先确认新项目的目标与限制。\n\n"
                    "# 工作方法\n1. 明确需求、引擎、输入材料与交付标准，调整项目相关名称和范围。\n"
                    "2. 参考下方任务分工与记录，拆解实现步骤；失败或未完成的记录用于定位问题。\n"
                    "3. 按步骤实施并交接产物，对实际执行的检查保留结果。\n"
                    "4. 对照验收目标复查；记录通过、失败和未验证项，不将历史任务状态当作新项目的验收结果。\n")
    if focus:
        instructions += "\n本次提炼重点：" + _text(focus, 1000) + "\n"
    instructions += "\n# 来源项目材料\n" + _text(snapshot["context"], 6200)
    roles = [member["role"] for member in snapshot["members"]]
    skill_capabilities = [
        {"id": cid, "required": False,
         "fallback": CAPABILITY_SPEC_MAP[cid]["fallback"] if cid in CAPABILITY_SPEC_MAP else "改用内置工具或已有素材"}
        for cid in snapshot.get("capabilities", []) if cid in CAPABILITY_SPEC_MAP or is_mcp_capability(cid)
    ]
    skill = dict(name=title, description=purpose, instructions=instructions[:8000], roles=roles,
                 engines=[snapshot["engine"]], enabled=True, activation="on_demand", capabilities=skill_capabilities)
    if kind == "skill":
        return skill
    if kind == "expert":
        return dict(name=title, description=purpose, engine=snapshot["engine"], instructions=instructions[:8000],
                    members=copy.deepcopy(snapshot["members"]), skill_ids=[],
                    capabilities=list(snapshot.get("capabilities", [])), enabled=True)
    skill["name"] = f"{project_name} · 制作方法"
    checks = "\n".join(f"- {criterion}" for criterion in snapshot["criteria"]) or "- 为新项目定义可观察的行为与交付结果。"
    validation = dict(name=f"{project_name} · 复用检查", description="在新项目中核对适用范围、交接产物和实际验收结果。",
                      instructions=f"1. 核对新项目与来源项目的目标、引擎及输入差异。\n2. 将来源验收标准改写为本项目的检查项：\n{checks}\n"
                      "3. 实际执行检查，记录步骤、产物与结果，未执行项保持未验证。\n4. 汇总差异、失败原因与下一步建议。",
                      roles=["qa", *(["playtester"] if snapshot["engine"] in BROWSER_ENGINES else [])],
                      engines=[snapshot["engine"]], enabled=True, activation="on_demand")
    canvas = copy.deepcopy(snapshot["canvas"])
    for preset in canvas:
        preset["skill_names"] = [skill["name"]]
        if preset["role"] not in roles:
            preset["role"] = None
    if not canvas:
        canvas = [dict(name="项目方法复用检查", description="使用项目提炼的检查方法验证新的交付内容。", kind="rule", role="qa",
                       skill_names=[validation["name"]], skill_ids=[], tools=[], model=None, group=None,
                       data=dict(when="同类项目完成一轮制作时", then="核对适用范围、交付产物与验收标准，记录实际检查结果。", enabled=True))]
    return dict(name=title, description=purpose, version="1.0.0", skills=[skill, validation], canvas=canvas)
