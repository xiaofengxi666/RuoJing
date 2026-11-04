"""Character inspection, fixed proportion edits, and portable game deliveries."""
import asyncio
import copy
import json
import shutil
import zipfile
from pathlib import Path

from fastapi import HTTPException

from .modeling.validation import audit_glb
from .storage import _write_json, now, new_id, safe_join


def operations(manager):
    return manager.svc.__dict__.setdefault("_character_operations", {})


def files(manager, pid, result):
    from .character_workflow import digest
    model = result["outputs"][0]
    model_path = manager.asset(pid, model["asset_id"], "model")[1]
    working = result.get("working_file")
    if not working:
        raise HTTPException(400, "请先登记 GLB 和 Blender 工程")
    working_path = safe_join(manager.storage.game_dir(pid), working["path"])
    if digest(model_path) != model["sha256"] or not working_path.is_file() or digest(working_path) != working["sha256"]:
        raise HTTPException(409, "待检查文件已改变，请重新登记实际产物")
    return model_path, working_path, dict(model=model["sha256"], working=working["sha256"])


def bind_report(manager, pid, attempt, report, model, hashes):
    report = copy.deepcopy(report)
    audit = audit_glb(model)
    for key, value in audit["checks"].items():
        report.setdefault("checks", []).append(dict(id=key,
            title="GLB 文件结构" if key == "glb_container" else "GLB 外部依赖",
            status=value["status"], detail=value.get("reason", "检测到外部依赖" if value["status"] == "failed" else "已检查标准资源引用")))
    report.setdefault("warnings", []).extend(item["detail"] for item in audit.get("warnings", []))
    if any(check["status"] == "failed" for check in report["checks"]):
        report["status"] = "failed"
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
        if not manager.svc.blender.executable():
            raise HTTPException(400, "实际交付检查需要本机 Blender，请先在设置中配置路径")
        height, stage = version["height_m"], phase["id"]
    async with manager.svc.lanes.use("blender"):
        try:
            report = await manager.svc.blender.call("character_validate", working_file=str(working), model=str(model),
                                                   height_m=height, stage=stage)
        except Exception as error:
            report = dict(status="failed", checks=[dict(id="blender_load", title="Blender 实际检查", status="failed",
                          detail=str(error)[:1500])], warnings=[], scope="Blender 检查未完成")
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
    from .character_workflow import StageResult, next_stage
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
        if not manager.svc.blender.executable():
            raise HTTPException(400, "请先配置 Blender 路径")
        if len(phase["attempts"]) >= 12:
            raise HTTPException(409, "本阶段已有 12 次尝试，请建立新版本继续")
        aid = new_id("ca")
        relative = f"character-studio/{version['id']}/proportions/{aid}"
        folder = safe_join(manager.storage.game_dir(pid), relative)
        folder.mkdir(parents=True, exist_ok=True)
        source_copy = folder / "input.blend"
        shutil.copyfile(source["working_file"], source_copy)
        attempt = dict(id=aid, request_id=body.request_id, run_id=None, source="proportions", status="running",
                       run_status=None, created_at=now(), feedback="可视化比例调整", error="",
                       adjustment=body.model_dump(include={"part_names", "scale", "offset", "height_m"}))
        phase["attempts"].append(attempt)
        active[aid] = asyncio.current_task()
        manager.receipt(state, body)
        manager.save(state)
    try:
        async with manager.svc.lanes.use("blender"):
            result = await manager.svc.blender.call("character_adjust", path=str(source_copy),
                out_blend=str(folder / "working.blend"), out_glb=str(folder / "model.glb"), **attempt["adjustment"])
        with manager.storage._lock:
            state = manager.read(pid, nid)
            version = next(v for v in state["versions"] if v["id"] == body.version_id)
            phase = next(s for s in version["stages"] if s["id"] == "proportions")
            current = phase["attempts"][-1]
            if current["id"] != aid or state["active_version_id"] != version["id"]:
                raise ValueError("制作版本已改变")
            model = manager.storage.add_asset(pid, "model", folder / "model.glb", name="比例调整 · " + version["name"],
                source="character_proportions", meta={"adjustment": attempt["adjustment"], "source_asset_id": body.source_asset_id})
            current["result"] = manager.validate_result(pid, version, "proportions", StageResult(
                outputs=[dict(slot="model", asset_id=model["id"])], working_file=relative + "/working.blend",
                summary=f"已在 Blender 中保存部件比例与位置调整，总高度 {body.height_m:.2f} m。",
                limitations=["请对照参考图目视检查头颈接缝、造型和比例。"], evidence_urls=[]))
            version["height_m"] = body.height_m
            current.update(status="review", error="")
            _, _, hashes = files(manager, pid, current["result"])
            bind_report(manager, pid, current, result["validation"], folder / "model.glb", hashes)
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


def export(manager, pid, nid, body):
    from .character_workflow import digest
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
        blend = manager.asset(pid, approval["working_asset_id"], "file")[1]
        hashes = dict(model=digest(model), working=digest(blend))
        if hashes != validation["fingerprints"]:
            raise HTTPException(409, "已确认的交付文件已改变，请重新检查")
        manifest = dict(schema=1, name=version["name"], brief=version["brief"], model="character.glb", source="character.blend",
            units="meter", up_axis="+Y", height_m=version["height_m"], sha256=hashes,
            animations={name: name for name in ("idle", "walk")}, validation="validation.json",
            provenance=dict(reference_asset_id=version["reference_asset_id"], provider=version["provider"], version_id=version["id"]))
        target = manager.storage.new_asset_path(pid, "file", ".zip", "character_delivery")
        with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.write(model, "character.glb")
            archive.write(blend, "character.blend")
            archive.writestr("character.json", json.dumps(manifest, ensure_ascii=False, indent=2))
            archive.writestr("validation.json", json.dumps(validation, ensure_ascii=False, indent=2))
            archive.writestr("web-character.js", WEB_LOADER)
            archive.writestr("README.txt", DELIVERY_README)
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
character.blend：已确认的可编辑源工程。
character.json：尺寸、动作映射、文件摘要与生成来源。
validation.json：实际 Blender 检查项目、结果和限制。
web-character.js：three.js 加载示例；由宿主提供 three 依赖和灯光。

Web：将 loader 返回的 root 加入场景，play('idle')，每帧 update(deltaSeconds)。
Godot：将 GLB 拖入项目并实例化；在 AnimationPlayer 中确认 idle / walk。
Unity / Unreal：使用项目选定的 glTF 导入器，核对米制比例、材质和动作名称。
碰撞体、控制器、LOD 与目标平台性能预算由实际游戏工程配置。
自动检查不代表角色外观、穿插、版权或所有引擎兼容性已获确认。
'''
