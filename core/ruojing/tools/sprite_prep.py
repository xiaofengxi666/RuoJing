"""prepare_sprite：把资产库中纯色背景的生成图去底为透明 PNG，结果作为新资产登记，原图保留。"""
import asyncio
import hashlib
import io
import json

from pydantic import BaseModel, Field

from ..runtime.tools import ToolContext, ToolFailure, ToolOutput, registry
from ..sprite_prep import SpriteOptions, SpritePrepError, load_source, prepare
from ..storage import _atomic_write, content_revision


class PrepareSpriteArgs(BaseModel):
    asset_id: str = Field(min_length=1, max_length=100, description="资产库中的图片 id（generate_image 结果或上传的图片）")
    background: str = Field("auto", pattern=r"^(auto|#[0-9a-fA-F]{6})$",
                            description="背景色：auto 从画布四边取样，或写 #rrggbb")
    tolerance: int = Field(24, ge=0, le=96, description="与背景色的最大通道差（0–255）。只去除与画布边框连通的背景，主体内部同色区域保留")
    trim: bool = Field(True, description="裁到可见主体外框")
    padding: int = Field(4, ge=0, le=64, description="裁边后四周保留的透明像素")
    max_edge: int | None = Field(None, ge=16, le=2048, description="长边上限（像素），超过时等比缩小，不放大")
    pixel_art: bool = Field(False, description="像素画：缩放用最近邻，边缘不做半透明过渡")
    name: str = Field("", max_length=60, description="新资产名称，默认沿用原名加 _clean")


def _derivation(source_sha: str, args: PrepareSpriteArgs) -> dict:
    params = args.model_dump(exclude={"asset_id", "name"})
    key = hashlib.sha256(json.dumps({"source": source_sha, **params}, sort_keys=True).encode()).hexdigest()
    return {"source_sha256": source_sha, "params": params, "key": key}


@registry.register(
    "prepare_sprite",
    "把资产库中纯色背景的精灵、图标或界面图去底为透明 PNG：只去除与画布边框连通的背景色，主体内同色区域保留；"
    "可裁边、留白和限制长边。结果登记为新图片资产（原图不变），返回透明度、外框、脚底锚点和贴边检查；不调用模型。",
    PrepareSpriteArgs, timeout=120, parallel_safe=True)
async def prepare_sprite(ctx: ToolContext, args: PrepareSpriteArgs):
    storage = ctx.services.storage
    try:
        asset = storage.get_asset(ctx.project_id, args.asset_id)
    except KeyError:
        raise ToolFailure("找不到该图片资产，请用 list_assets 核对 id") from None
    if asset.get("kind") != "image":
        raise ToolFailure("该资产不是图片")
    path = storage.asset_path(ctx.project_id, asset)
    if not path.is_file():
        raise ToolFailure("该图片资产的文件已不存在")
    derivation = _derivation(content_revision(path.read_bytes()), args)

    def existing_result() -> ToolOutput | None:
        for item in storage.list_assets(ctx.project_id):
            meta = item.get("meta", {})
            if (meta.get("derived_from") == asset["id"] and meta.get("derivation", {}).get("key") == derivation["key"]
                    and storage.asset_path(ctx.project_id, item).is_file()):
                return ToolOutput("已有相同参数的去底结果，直接复用：" + json.dumps(
                    {"asset_id": item["id"], **meta.get("sprite", {})}, ensure_ascii=False), [item["id"]])
        return None

    if previous := existing_result():
        return previous
    ctx.progress(f"正在去除背景：{asset['name']}")
    options = SpriteOptions(background=args.background.lower(), tolerance=args.tolerance, trim=args.trim,
                            padding=args.padding, max_edge=args.max_edge, pixel_art=args.pixel_art)

    def work():
        image, report = prepare(load_source(path), options)
        buffer = io.BytesIO()
        image.save(buffer, "PNG", optimize=True)
        return buffer.getvalue(), report

    try:
        data, report = await asyncio.to_thread(work)
    except SpritePrepError as error:
        raise ToolFailure(str(error)) from None
    meta = asset.get("meta", {})
    stem = args.name or f"{asset['name'][:50]}_clean"
    sprite = {key: report[key] for key in ("mode", "background", "size", "content_bounds", "foot_anchor", "edge_contact")}
    with storage._lock:
        # 像素处理期间，另一个调用可能已经登记了同一结果。
        if previous := existing_result():
            return previous
        target = storage.new_asset_path(ctx.project_id, "image", ".png", stem)
        _atomic_write(target, data)
        created = storage.add_asset(ctx.project_id, "image", target, name=stem, source="sprite_cleanup",
                                    prompt=asset.get("prompt", ""), preview=target,
                                    meta={"purpose": meta.get("purpose", "sprite"), "size": "x".join(map(str, report["size"])),
                                          "derived_from": asset["id"], "derivation": derivation, "sprite": sprite})
    ctx.services.publish_asset(ctx.project_id, created, ctx.run_id, ctx.task_id, ctx.role)
    notes = []
    if report["edge_contact"]:
        notes.append("原图主体贴到画布边缘（" + "、".join(report["edge_contact"]) + "），可能被裁切；需要完整轮廓时重新生成")
    if report["mode"] == "keyed" and report["partial_alpha_ratio"] > 0.05:
        notes.append("半透明像素较多，可能有背景残留或光晕；在深浅两种背景上用 view_image 复核边缘")
    result = {"asset_id": created["id"], "derived_from": asset["id"], "bytes": len(data), **report,
              "notes": notes or ["导入前仍需在实际游戏背景和显示尺寸下检查轮廓与风格"]}
    return ToolOutput(json.dumps(result, ensure_ascii=False), [created["id"]])
