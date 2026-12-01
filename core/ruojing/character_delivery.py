"""Character inspection, fixed proportion edits, and portable game deliveries."""
import asyncio
import copy
import json
import shutil
import tempfile
import zipfile
from pathlib import Path

from fastapi import HTTPException

from .modeling.validation import audit_glb
from .modeling.glb_measurement import validate_glb
from .modeling.glb_proportions import adjust_static_glb
from .modeling.glb_assembly import assemble_glb
from .modeling import glb_repair
from .modeling.gltf import GLBError
from .character_methods import METHODS, project_file, approved_project, requires_blender, fingerprints
from .storage import _write_json, now, new_id, safe_join


def operations(manager):
    return manager.svc.__dict__.setdefault("_character_operations", {})


def files(manager, pid, result):
    from .character_workflow import digest
    model = result["outputs"][0]
    model_path = manager.asset(pid, model["asset_id"], "model")[1]
    working = project_file(result)
    working_path = safe_join(manager.storage.game_dir(pid), working["path"]) if working else None
    if digest(model_path) != model["sha256"] or working and (not working_path.is_file() or digest(working_path) != working["sha256"]):
        raise HTTPException(409, "待检查文件已改变，请重新登记实际产物")
    return model_path, working_path, fingerprints(result)


def bind_report(manager, pid, attempt, report, model, hashes):
    report = copy.deepcopy(report)
    audit = audit_glb(model)
    existing = {check["id"] for check in report.get("checks", [])}
    for key, value in audit["checks"].items():
        if key in existing:
            continue
        report.setdefault("checks", []).append(dict(id=key,
            title="GLB 文件结构" if key == "glb_container" else "GLB 外部依赖",
            status=value["status"], detail=value.get("reason", "检测到外部依赖" if value["status"] == "failed" else "已检查标准资源引用")))
    report.setdefault("warnings", []).extend(item["detail"] for item in audit.get("warnings", []))
    if any(check["status"] == "failed" for check in report["checks"]):
        report["status"] = "failed"
    if "layers" not in report:
        # Existing Blender checks supply the measurement and project consistency evidence.
        status = report["status"]
        report["layers"] = dict(
            structure=dict(status="failed" if any(c["status"] == "failed" for c in audit["checks"].values()) else "passed", scope="GLB 容器与标准资源引用"),
            measurement=dict(status=status, scope="Blender 实际加载交付模型并检查尺度、纹理、权重与动作采样"),
            visual=dict(status="manual", scope="外观、循环、穿插和物理仍需实际播放与人工确认"),
            tool=dict(status=status, scope=report.get("scope", "Blender 工程深检查")))
    report.update(checked_at=now(), fingerprints=hashes, attempt_id=attempt["id"])
    folder = manager.storage.project_dir(pid) / "runtime" / "character-checks"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / (new_id("check") + ".json")
    report["url"] = manager.storage.url(pid, target)
    _write_json(target, report)
    attempt["validation"] = report
    return report


async def validate(manager, pid, nid, body):
    with manager.storage._lock:
        state, version, phase = manager.change(pid, nid, body)
        if version is None:
            return
        attempt = next((a for a in phase["attempts"] if a["id"] == body.attempt_id), None)
        if not attempt or attempt is not phase["attempts"][-1] or attempt["status"] != "review" or not attempt.get("result"):
            raise HTTPException(409, "请等待本阶段产物登记完成后再检查")
        if phase["id"] in {"references", "candidates"}:
            raise HTTPException(400, "工程交付检查从部件与纹理阶段开始")
        model, working, hashes = files(manager, pid, attempt["result"])
        original = copy.deepcopy(attempt["result"])
        blender_required = requires_blender(version, original)
        if blender_required and (not working or not manager.svc.blender.executable()):
            raise HTTPException(400, "实际交付检查需要本机 Blender，请先在设置中配置路径")
        height, stage = version["height_m"], phase["id"]
    if blender_required:
        async with manager.svc.lanes.use("blender"):
            try:
                report = await manager.svc.blender.call("character_validate", working_file=str(working), model=str(model),
                                                       height_m=height, stage=stage)
            except Exception as error:
                report = dict(status="failed", checks=[dict(id="blender_load", title="Blender 实际检查", status="failed",
                              detail=str(error)[:1500])], warnings=[], scope="Blender 检查未完成")
    else:
        report = await asyncio.to_thread(validate_glb, model, height, stage)
        attach_repair(report, height, stage)
    with manager.storage._lock:
        state = manager.read(pid, nid)
        version = next(v for v in state["versions"] if v["id"] == body.version_id)
        phase = next(s for s in version["stages"] if s["id"] == stage)
        current = phase["attempts"][-1]
        if current["id"] != body.attempt_id or current.get("result") != original or phase.get("approval"):
            raise HTTPException(409, "检查期间阶段产物已更新，请检查最新结果")
        files(manager, pid, current["result"])
        if current.get("motion_validation"):
            from .avatar_motion_bakes import merge_validation
            report = merge_validation(current["motion_validation"], report)
        bind_report(manager, pid, current, report, model, hashes)
        manager.receipt(state, body)
        manager.save(state)


async def adjust(manager, pid, nid, body):
    from .character_workflow import StageResult, digest, next_stage
    active = operations(manager)
    with manager.storage._lock:
        state, version, phase = manager.change(pid, nid, body)
        if version is None:
            return
        if version["id"] != state["active_version_id"] or next_stage(version) is not phase or phase["id"] != "proportions":
            raise HTTPException(409, "请在当前比例阶段调整；已确认阶段需要先建立新版本")
        manager.ensure_no_pending(phase)
        manager.verify_inputs(pid, version)
        source = manager.source_result(pid, version, phase)
        if not source or body.source_asset_id not in {o["asset_id"] for o in source["outputs"]}:
            raise HTTPException(409, "预览模型不是当前工程的产物，请重新打开比例编辑")
        tool = body.tool or ("blender" if source.get("working_file") or version.get("route", "refined") == "refined" else "web")
        if tool == "web" and version.get("route", "refined") == "refined":
            raise HTTPException(400, "精修路线需要使用 Blender 保存工程与 GLB")
        if tool == "blender" and not source.get("working_file"):
            raise HTTPException(400, "Blender 比例编辑需要对应的 .blend 工程，可用编辑副本导回")
        if tool == "blender" and not manager.svc.blender.executable():
            raise HTTPException(400, "请先配置 Blender 路径")
        if len(phase["attempts"]) >= 12:
            raise HTTPException(409, "本阶段已有 12 次尝试，请建立新版本继续")
        aid = new_id("ca")
        relative = f"character-studio/{version['id']}/proportions/{aid}"
        folder = safe_join(manager.storage.game_dir(pid), relative)
        folder.mkdir(parents=True, exist_ok=True)
        if tool == "blender":
            source_copy = folder / "input.blend"
            shutil.copyfile(source["working_file"], source_copy)
            if digest(source_copy) != source["sha256"]:
                raise HTTPException(409, "编辑来源在复制期间已改变，请重新登记")
        else:
            source_path = manager.asset(pid, body.source_asset_id, "model")[1]
            expected_hash = next(o["sha256"] for o in source["outputs"] if o["asset_id"] == body.source_asset_id)
        attempt = dict(id=aid, request_id=body.request_id, run_id=None, source="proportions", tool=tool, method=tool, status="running",
                       run_status=None, created_at=now(), feedback="可视化比例调整", error="",
                       adjustment=body.model_dump(include={"part_names", "scale", "offset", "height_m"}))
        phase["attempts"].append(attempt)
        active[aid] = asyncio.current_task()
        manager.receipt(state, body)
        manager.save(state)
    try:
        if tool == "blender":
            async with manager.svc.lanes.use("blender"):
                result = await manager.svc.blender.call("character_adjust", path=str(source_copy),
                    out_blend=str(folder / "working.blend"), out_glb=str(folder / "model.glb"), **attempt["adjustment"])
        else:
            async with manager.svc.lanes.use("engine"):
                result = await asyncio.to_thread(adjust_static_glb, source_path, folder / "model.glb",
                                                 expected_sha256=expected_hash, **attempt["adjustment"])
        with manager.storage._lock:
            state = manager.read(pid, nid)
            version = next(v for v in state["versions"] if v["id"] == body.version_id)
            phase = next(s for s in version["stages"] if s["id"] == "proportions")
            current = phase["attempts"][-1]
            if current["id"] != aid or current["status"] != "running" or state["active_version_id"] != version["id"]:
                raise ValueError("制作版本已改变")
            asset_path = manager.storage.new_asset_path(pid, "model", ".glb", "character_proportions")
            shutil.copyfile(folder / "model.glb", asset_path)
            model = manager.storage.add_asset(pid, "model", asset_path, name="比例调整 · " + version["name"],
                source="character_proportions", meta={"adjustment": attempt["adjustment"], "source_asset_id": body.source_asset_id})
            current["result"] = manager.validate_result(pid, version, "proportions", StageResult(
                outputs=[dict(slot="model", asset_id=model["id"])], tool=tool,
                working_file=relative + "/working.blend" if tool == "blender" else "",
                summary=f"已保存部件比例与位置调整，目标总高度 {body.height_m:.2f} m。",
                limitations=["请对照参考图目视检查头颈接缝、造型和比例。"], evidence_urls=[]))
            version["height_m"] = body.height_m
            current.update(status="review", error="")
            _, _, hashes = files(manager, pid, current["result"])
            bind_report(manager, pid, current, result["validation"], asset_path, hashes)
            manager.save(state)
    except (Exception, asyncio.CancelledError) as error:
        with manager.storage._lock:
            state = manager.read(pid, nid)
            version = next(v for v in state["versions"] if v["id"] == body.version_id)
            phase = next(s for s in version["stages"] if s["id"] == "proportions")
            current = next(a for a in phase["attempts"] if a["id"] == aid)
            current.update(status="blocked", error="比例调整未完成：" + (str(error)[:1500] or "运行被中断，请重新应用"))
            manager.save(state)
        if isinstance(error, asyncio.CancelledError):
            raise
    finally:
        active.pop(aid, None)


async def assemble(manager, pid, nid, body):
    from .character_workflow import StageResult, digest, next_stage
    with manager.storage._lock:
        state, version, phase = manager.change(pid, nid, body)
        if version is None:
            return
        if version.get("source_model_id") or version.get("route", "refined") == "refined" or version["id"] != state["active_version_id"] or next_stage(version) is not phase or phase["id"] != "materials":
            raise HTTPException(409, "请在快速或自由路线的当前部件阶段拼装")
        manager.ensure_no_pending(phase)
        manager.verify_inputs(pid, version)
        if len(phase["attempts"]) >= 12:
            raise HTTPException(409, "本阶段已有 12 次尝试，请建立新版本继续")
        candidates = next(stage["approval"] for stage in version["stages"] if stage["id"] == "candidates")
        sources = {item["slot"]: item for item in candidates["outputs"]}
        paths = {slot: manager.asset(pid, sources[slot]["asset_id"], "model")[1] for slot in ("head", "body")}
        settings = dict(height_m=version["height_m"], head_fraction=body.head_fraction, offset=body.offset)

    with tempfile.TemporaryDirectory(prefix="rj-assembly-") as tmp:
        target = Path(tmp) / "model.glb"
        def build():
            copies = {}
            for slot, path in paths.items():
                copies[slot] = target.with_name(slot + ".glb")
                shutil.copyfile(path, copies[slot])
                if digest(copies[slot]) != sources[slot]["sha256"]:
                    raise HTTPException(409, "拼装期间候选文件已改变")
            return assemble_glb(copies, target, **settings)
        try:
            async with manager.svc.lanes.use("engine"):
                report = await asyncio.to_thread(build)
        except (ValueError, KeyError, TypeError, IndexError, OSError, AttributeError, RecursionError) as error:
            raise HTTPException(400, "头身拼装失败：" + str(error)[:500]) from error
        with manager.storage._lock:
            state, version, phase = manager.change(pid, nid, body)
            if version is None:
                return
            manager.verify_inputs(pid, version)
            model = manager.storage.new_asset_path(pid, "model", ".glb", "character_assembled")
            shutil.copyfile(target, model)
            asset = manager.storage.add_asset(pid, "model", model, name="头身拼装 · " + version["name"],
                source="character_assembly", meta={"parts": sources, "adjustment": settings})
            result = manager.validate_result(pid, version, "materials", StageResult(tool="web",
                outputs=[dict(slot="model", asset_id=asset["id"])], summary="已按选定的头部和身体生成分组 GLB。",
                limitations=["头颈保留独立接缝，请在比例阶段对齐，并在动作阶段检查接缝。"] ))
            attempt = dict(id=new_id("ca"), request_id=body.request_id, run_id=None, source="assembly", tool="web",
                method="web", status="review", run_status=None, created_at=now(), feedback="", error="", result=result)
            bind_report(manager, pid, attempt, report, model, fingerprints(result))
            phase["attempts"].append(attempt)
            manager.receipt(state, body)
            manager.save(state)


def attach_repair(report, height, stage):
    """检查未通过时附上可自动修复的问题；只给非 Blender 来源，Blender 产物要与工程保持一致。"""
    if report["status"] != "passed" and "model" in report:
        found = glb_repair.plan(report["model"], height, stage)
        if found["fixes"]:
            report["repair"] = found


def import_source(manager, pid, version, phase, asset_id, tool=None):
    from .character_workflow import digest
    if not phase or phase["id"] not in glb_repair.STAGES:
        raise HTTPException(400, "导入检查用于比例、骨架和动作阶段的 GLB")
    if version.get("route", "refined") == "refined":
        raise HTTPException(400, "精修路线请在 Blender 中修正并重新导出，保持工程与 GLB 一致")
    path = manager.asset(pid, asset_id, "model")[1]
    if path.suffix.lower() != ".glb" or path.stat().st_size > 200 * 1024 * 1024:
        raise HTTPException(400, "请选择 200 MB 内的 GLB")
    matches = [(attempt, output) for attempt in reversed(phase["attempts"])
               for output in (attempt.get("result") or {}).get("outputs", []) if output["asset_id"] == asset_id]
    if tool == "blender" or any(attempt.get("tool") == "blender" or requires_blender(version, attempt["result"]) for attempt, _ in matches):
        raise HTTPException(400, "Blender 来源请在 Blender 中修正后重新导出")
    registered_hash, had_project = None, False
    if matches:
        attempt, output = matches[0]
        result = attempt["result"]
        registered_tool = result.get("tool") or attempt.get("tool")
        if registered_tool and tool and registered_tool != tool:
            raise HTTPException(409, "所选工具与该产物已登记的来源不一致")
        if digest(path) != output["sha256"]:
            raise HTTPException(409, "已登记的模型文件已改变，请重新导入")
        tool, registered_hash, had_project = registered_tool or tool, output["sha256"], bool(project_file(result))
    method = next((item for item in METHODS if item["tool"] == (tool or "other") and phase["id"] in item["stages"]), None)
    if not method:
        raise HTTPException(400, "此工具不适合本阶段的产物契约")
    return path, method, registered_hash, had_project


async def import_check(manager, pid, nid, version_id, stage, asset_id, tool=None):
    with manager.storage._lock:
        state = manager.read(pid, nid)
        version = next((v for v in (state or {}).get("versions", []) if v["id"] == version_id), None)
        if not version:
            raise HTTPException(404, "工作流或版本不存在")
        phase = next((item for item in version["stages"] if item["id"] == stage), None)
        path, _, _, _ = import_source(manager, pid, version, phase, asset_id, tool)
        height = version["height_m"]
    async with manager.svc.lanes.use("engine"):
        report = await asyncio.to_thread(validate_glb, path, height, stage)
    attach_repair(report, height, stage)
    return report


async def repair(manager, pid, nid, body):
    """把修复结果另存为新资产并登记成一次新尝试；来源文件和此前的尝试都不改。"""
    from .character_workflow import StageResult, digest, next_stage
    with manager.storage._lock:
        state, version, phase = manager.change(pid, nid, body)
        if version is None:
            return
        if version["id"] != state["active_version_id"] or next_stage(version) is not phase or phase["id"] not in glb_repair.STAGES:
            raise HTTPException(409, "导入修复用于活动版本当前的比例、骨架或动作阶段")
        manager.ensure_no_pending(phase)
        manager.verify_inputs(pid, version)
        if len(phase["attempts"]) >= 12:
            raise HTTPException(409, "本阶段已有 12 次尝试，请建立新版本继续")
        source, method, registered_hash, had_project = import_source(manager, pid, version, phase, body.source_asset_id, body.tool)
        tool = method["tool"]
        expected, height, stage = registered_hash or digest(source), version["height_m"], phase["id"]

    with tempfile.TemporaryDirectory(prefix="rj-repair-") as tmp:
        target = Path(tmp) / "model.glb"
        try:
            async with manager.svc.lanes.use("engine"):
                outcome = await asyncio.to_thread(glb_repair.repair_glb, source, target, height_m=height, stage=stage,
                                                  clips=body.clips, expected_sha256=expected)
        except GLBError as error:
            raise HTTPException(400, "导入修复未执行：" + str(error)[:500]) from None
        with manager.storage._lock:
            state, version, phase = manager.change(pid, nid, body)
            if version is None:
                return
            manager.verify_inputs(pid, version)
            if not source.is_file() or digest(source) != expected:
                raise HTTPException(409, "修复期间来源文件已改变，请重新导入")
            model = manager.storage.new_asset_path(pid, "model", ".glb", "character_repaired")
            shutil.copyfile(target, model)
            fixes = [item["detail"] for item in outcome["applied"]]
            asset = manager.storage.add_asset(pid, "model", model, name="导入修复 · " + version["name"], source="character_repair",
                meta={"source_asset_id": body.source_asset_id, "source_sha256": expected, "repair": outcome["applied"]})
            limitations = ["修复只在根节点加变换或改动作名，没有重写顶点与蒙皮；朝向和外观请在预览中确认。", *outcome["remaining"]]
            if had_project:
                limitations.append("来源工程没有同步这些修复；继续在原工具编辑前，请按相同设置修正工程。")
            result = manager.validate_result(pid, version, stage, StageResult(tool=tool,
                outputs=[dict(slot="model", asset_id=asset["id"])], summary=("已修复导入问题：" + "；".join(fixes))[:2000],
                limitations=[item[:500] for item in limitations]))
            attempt = dict(id=new_id("ca"), request_id=body.request_id, run_id=None, source="repair", tool=tool, method=method["id"],
                status="review", run_status=None, created_at=now(), feedback="", error="", result=result,
                repair=dict(source_asset_id=body.source_asset_id, source_sha256=expected, fixes=outcome["applied"]))
            report = outcome["validation"]
            attach_repair(report, height, stage)
            bind_report(manager, pid, attempt, report, model, fingerprints(result))
            phase["attempts"].append(attempt)
            manager.receipt(state, body)
            manager.save(state)


def export(manager, pid, nid, body):
    from .character_workflow import digest
    from .character_renders import archive_sheets
    with manager.storage._lock:
        state, version, phase = manager.change(pid, nid, body)
        if version is None:
            return
        if version.get("delivery", "glb") != "glb":
            raise HTTPException(409, "此交付包用于已确认的 GLB 版本，请切换到原 GLB 版本下载")
        if body.stage != "animation" or not version.get("final_asset_id") or not phase.get("approval"):
            raise HTTPException(409, "请先确认最终角色交付")
        approval = phase["approval"]
        validation = approval.get("validation")
        if not validation or validation.get("status") != "passed":
            raise HTTPException(409, "这个版本尚无实际交付检查，请从动作阶段建立新版本并完成检查")
        model = manager.asset(pid, version["final_asset_id"], "model")[1]
        project = approved_project(approval)
        source = manager.asset(pid, project["asset_id"], "file")[1] if project else None
        hashes = dict(model=digest(model), working=digest(source) if source else None)
        if hashes != validation["fingerprints"]:
            raise HTTPException(409, "已确认的交付文件已改变，请重新检查")
        source_name = ("character.blend" if project["tool"] == "blender" else "project/character" + source.suffix) if source else None
        manifest = dict(schema=1, name=version["name"], brief=version["brief"], model="character.glb", source=source_name,
            tool=approval.get("tool", "blender" if project else "other"), route=version.get("route", "refined"),
            project_file=dict(tool=project["tool"], path=source_name, sha256=hashes["working"]) if project else None,
            units="meter", up_axis="+Y", height_m=version["height_m"], sha256=hashes,
            animations={name: name for name in ("idle", "walk")}, validation="validation.json",
            provenance=dict(reference_asset_id=version["reference_asset_id"], provider=version["provider"], version_id=version["id"],
                stages=[dict(stage=s["id"], tool=s["approval"].get("tool", "blender" if s["approval"].get("working_asset_id") else "other")) for s in version["stages"]]))
        target = manager.storage.new_asset_path(pid, "file", ".zip", "character_delivery")
        with tempfile.TemporaryDirectory(dir=target.parent) as folder:
            pending = Path(folder) / target.name
            with zipfile.ZipFile(pending, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                if sheets := version.get("render_sheets"):
                    manifest["spritesheets"] = archive_sheets(manager, pid, sheets, archive)
                archive.write(model, "character.glb")
                if source:
                    archive.write(source, source_name)
                archive.writestr("character.json", json.dumps(manifest, ensure_ascii=False, indent=2))
                archive.writestr("validation.json", json.dumps(validation, ensure_ascii=False, indent=2))
                archive.writestr("web-character.js", WEB_LOADER)
                archive.writestr("README.txt", DELIVERY_README)
            pending.replace(target)
        asset = manager.storage.add_asset(pid, "file", target, name=version["name"] + " · 游戏角色交付包", source="character_delivery")
        version["delivery_package"] = dict(asset_id=asset["id"], url=asset["url"], created_at=now())
        manager.receipt(state, body)
        manager.save(state)


WEB_LOADER = '''import { AnimationMixer } from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';

// Call update(deltaSeconds) from your render loop. Set up lighting in the host game.
export async function loadCharacter(url = './character.glb') {
  const gltf = await new GLTFLoader().loadAsync(url);
  const mixer = new AnimationMixer(gltf.scene);
  const actions = Object.fromEntries(gltf.animations.map(clip => [clip.name, mixer.clipAction(clip)]));
  let current;
  return {
    root: gltf.scene,
    play(name) {
      const next = actions[name];
      if (!next) throw new Error('Missing animation: ' + name);
      if (current === next) return;
      next.reset().play();
      if (current) current.crossFadeTo(next, 0.15, false);
      current = next;
    },
    update: deltaSeconds => mixer.update(deltaSeconds),
    stop: () => { mixer.stopAllAction(); current = null; },
  };
}
'''

DELIVERY_README = '''角色交付包

character.glb：米制、Y 向上的游戏模型，idle / walk 为标准动作名。
character.blend 或其他工程（可选）：已确认的源工程，实际文件见 character.json。
character.json：尺寸、动作映射、文件摘要与生成来源。
validation.json：分层结构、测量与适用的工具检查结果和范围。
web-character.js：three.js 加载示例；由宿主提供 three 依赖和灯光。

Web：将 loader 返回的 root 加入场景，play('idle')，每帧 update(deltaSeconds)。
Godot：将 GLB 拖入项目并实例化；在 AnimationPlayer 中确认 idle / walk。
Unity / Unreal：使用项目选定的 glTF 导入器，核对米制比例、材质和动作名称。
碰撞体、控制器、LOD 与目标平台性能预算由实际游戏工程配置。
自动检查不代表角色外观、穿插、版权或所有引擎兼容性已获确认。
'''
