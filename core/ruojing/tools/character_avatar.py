"""Parameterised avatar exports from saved project copies. Never edits a live Blender scene."""
import hashlib
import json

from pydantic import Field

from ..character_workflow import CharacterWorkflows, digest
from ..modeling.vrm import Strict, AvatarConfig, AvatarMeta, inspect_avatar, export_avatar
from ..runtime.tools import ToolContext, ToolFailure, registry
from ..storage import _atomic_write, safe_join
from ..avatar_animations import ExportMotions, export_motions
from ..avatar_motion_bakes import BakeMotion, start_bake, read_job, tasks


class InspectAvatar(Strict):
    working_file: str = Field(min_length=1, max_length=500)


class ExportAvatar(Strict):
    source_asset_id: str = Field(min_length=1, max_length=120)
    config: AvatarConfig


@registry.register("export_character_motion", "从项目 VRM 的人形与表情映射导出指定动作，保存为独立 VRMA。提供 working_file 或 working_asset_id 时由后台 Blender 从已保存工程实际导出；否则提取 VRM 自带动作。支持人形旋转、hips 位移、可明确映射的表情及带标记的视线控制曲线；可用 look_at_node 指定视线控制对象。歧义表情会在报告列出，不修改源文件或角色验收。", ExportMotions, replay_safe=True)
async def export_character_motion(ctx: ToolContext, args: ExportMotions):
    from fastapi import HTTPException
    ctx.progress("正在导出独立 VRMA 人形动作")
    try:
        return await export_motions(ctx.services, ctx.project_id, args)
    except HTTPException as error:
        raise ToolFailure(str(error.detail)) from None


@registry.register("bake_character_motion", "将 VRMA 动作和所选校正保存到独立 Blender 工程及 GLB，按需导出固定配饰物理的 FBX。必须使用稳定 request_id；workflow 来源由服务校验并创建新的待验收版本。保留原工程，不自动确认或应用到画布。播放速度和临时手动表情不写入动作。", BakeMotion, replay_safe=True)
async def bake_character_motion(ctx: ToolContext, args: BakeMotion):
    from fastapi import HTTPException
    ctx.progress("正在保存独立角色动作，并重新打开工程验证")
    try:
        job = await start_bake(ctx.services, ctx.project_id, args)
        pending = tasks(ctx.services).get((ctx.project_id, job['id']))
        if pending:
            import asyncio
            await asyncio.shield(pending)
        return read_job(ctx.services, ctx.project_id, job['id'])
    except HTTPException as error:
        raise ToolFailure(str(error.detail)) from None


def context(ctx):
    meta = ctx.state.get("character_stage", {})
    state = CharacterWorkflows(ctx.services).read(ctx.project_id, meta.get("node_id", "")) if meta else None
    if not state or meta.get("stage") != "avatar" or state["active_version_id"] != meta.get("version_id"):
        raise ToolFailure("仅活动角色版本的 VRM 制作阶段可以调用此工具")
    version = next(v for v in state["versions"] if v["id"] == meta["version_id"])
    phase = next(s for s in version["stages"] if s["id"] == "avatar")
    if phase.get("approval") or not phase["attempts"] or phase["attempts"][-1]["id"] != meta.get("attempt_id") or phase["attempts"][-1]["run_id"] != ctx.run_id:
        raise ToolFailure("本次 VRM 尝试已被替代或确认")
    if not version.get("avatar_meta"):
        raise ToolFailure("请先让用户在工作台保存角色名称、作者及使用条件")
    return meta, version


@registry.register("inspect_character_avatar", "从本阶段保存的 .blend 副本通过后台 Blender 导出 GLB，读取真实骨骼、蒙皮、材质与有效形态键，返回用于 VRM 配置的节点名和 source_asset_id。不会修改正在打开的场景。", InspectAvatar, replay_safe=True)
async def inspect_character_avatar(ctx: ToolContext, args: InspectAvatar):
    meta, _ = context(ctx)
    storage = ctx.services.storage
    source = safe_join(storage.game_dir(ctx.project_id), args.working_file)
    if source.suffix.lower() != ".blend" or not source.is_file():
        raise ToolFailure("请先保存实际 Blender 工程副本")
    source_hash = digest(source)
    target = storage.new_asset_path(ctx.project_id, "model", ".glb", "avatar_source")
    ctx.progress("正在从 Blender 工程读取实际骨架、权重和表情")
    async with ctx.services.lanes.use("blender"):
        await ctx.services.blender.call("avatar_source", path=str(source), out_glb=str(target))
    context(ctx)  # The user may have changed the active attempt while Blender was exporting.
    if digest(source) != source_hash:
        raise ToolFailure("导出期间工程已改变，请保存后重新检查")
    try:
        report = inspect_avatar(target.read_bytes())
    except (ValueError, KeyError, IndexError, TypeError) as error:
        raise ToolFailure("角色源文件还不满足 VRM 制作条件：" + str(error)) from None
    asset = storage.add_asset(ctx.project_id, "model", target, name="VRM 制作源模型", source="character_avatar",
        meta=dict(working_file=args.working_file, working_sha256=source_hash, source_sha256=digest(target), character_stage=meta))
    ctx.services.publish_asset(ctx.project_id, asset, ctx.run_id, ctx.task_id, ctx.role)
    return dict(source_asset_id=asset["id"], **report)


@registry.register("export_character_avatar", "根据 inspect_character_avatar 返回的真实骨骼和形态键，将源模型导出为 VRM 1.0（MToon、表情、摆动链、球形碰撞体）。保留原网格与贴图，作者与使用条件来自工作台。返回资产后仍需 submit_character_stage 和人工验收。", ExportAvatar, replay_safe=True)
async def export_character_avatar(ctx: ToolContext, args: ExportAvatar):
    meta, version = context(ctx)
    storage = ctx.services.storage
    asset, path = CharacterWorkflows(ctx.services).asset(ctx.project_id, args.source_asset_id, "model")
    origin = asset.get("meta", {})
    if origin.get("character_stage") != meta or not origin.get("working_file"):
        raise ToolFailure("请使用本次 inspect_character_avatar 返回的源模型")
    source = safe_join(storage.game_dir(ctx.project_id), origin["working_file"])
    if not source.is_file() or digest(source) != origin["working_sha256"] or digest(path) != origin["source_sha256"]:
        raise ToolFailure("源工程或 GLB 已更新，请重新 inspect_character_avatar 后再导出")
    try:
        data, report = export_avatar(path.read_bytes(), AvatarMeta(**version["avatar_meta"]), args.config)
    except (ValueError, KeyError, IndexError, TypeError) as error:
        raise ToolFailure("VRM 导出未通过检查：" + str(error)) from None
    fingerprint = hashlib.sha256(data).hexdigest()
    existing = next((a for a in storage.list_assets(ctx.project_id) if a.get("meta", {}).get("vrm_sha256") == fingerprint
        and a.get("meta", {}).get("character_stage") == meta), None)
    if existing and digest(storage.asset_path(ctx.project_id, existing)) == fingerprint:
        saved = existing
    else:
        target = storage.new_asset_path(ctx.project_id, "model", ".vrm", "character_avatar")
        _atomic_write(target, data)
        saved = storage.add_asset(ctx.project_id, "model", target, name=version["avatar_meta"]["name"] + ".vrm", source="character_avatar",
            meta=dict(vrm_sha256=fingerprint, character_stage=meta, source_asset_id=asset["id"], report=report))
        record = target.with_suffix(".avatar.json")
        _atomic_write(record, json.dumps(dict(config=args.config.model_dump(), avatar_meta=version["avatar_meta"],
            source_sha256=origin["source_sha256"], working_sha256=origin["working_sha256"], report=report), ensure_ascii=False, indent=2).encode())
        ctx.services.publish_asset(ctx.project_id, saved, ctx.run_id, ctx.task_id, ctx.role)
    return dict(asset_id=saved["id"], url=saved["url"], working_file=origin["working_file"], report=report,
                next="登记 VRM 资产到 model 槽位，等待工作台实际播放和人工确认")
