"""Pack user-returned render frames as a versioned, optional character deliverable."""
import hashlib
import io
import tempfile
from pathlib import Path

from fastapi import HTTPException
from PIL import Image

from .character_workflow import digest
from .modeling.web_capture import MAX_PIXELS
from .storage import _write_json, now


def pack_frames(rows, sources, body, target, parent):
    columns = max(len(row.frames) for row in rows)
    atlas = None
    frames, animations, issues = [], [], []
    total_bytes = 0
    for row_index, row in enumerate(rows):
        count = len(row.frames)
        animations.append(dict(name=row.name, row=row_index, frames=count, fps=body.fps, loop=row.loop,
            duration=(count if row.loop else count - 1) / body.fps, advance_px=None))
        for column, asset_id in enumerate(row.frames):
            label = f"{row.name} 第 {column + 1} 帧"
            path = sources[asset_id]
            try:
                limit = min(20 * 1024**2, 128 * 1024**2 - total_bytes)
                if path.stat().st_size > limit:
                    raise HTTPException(413, "渲染帧单张最多 20 MB，序列总计最多 128 MB")
                with path.open("rb") as source:
                    data = source.read(limit + 1)
                if len(data) > limit:
                    raise HTTPException(413, "渲染帧超出大小限制")
                total_bytes += len(data)
                with Image.open(io.BytesIO(data), formats=("PNG",)) as image:
                    if image.is_animated:
                        raise HTTPException(400, label + " 是动画 PNG，请逐帧导出")
                    if atlas is None:
                        width, height = image.size
                        size = (width * columns, height * len(rows))
                        if max(size) > 8192 or size[0] * size[1] > MAX_PIXELS:
                            raise HTTPException(413, "精灵图超过 8192 像素边长或 16777216 总像素，请缩小单帧或减少帧数")
                        atlas = Image.new("RGBA", size)
                    if image.size != (width, height):
                        raise HTTPException(400, label + f" 尺寸不一致，需要 {width} × {height} 像素")
                    frame = image.convert("RGBA")
            except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
                raise HTTPException(400, label + " 不是可读取的单帧 PNG") from error
            alpha = frame.getchannel("A")
            minimum, maximum = alpha.getextrema()
            if maximum == 0 or minimum != 0:
                raise HTTPException(400, label + (" 完全透明，没有可见内容" if maximum == 0 else " 缺少透明背景，请导出带 Alpha 的 PNG"))
            left, top, right, bottom = alpha.getbbox()
            if left == 0 or top == 0 or right == width or bottom == height:
                issues.append(dict(clip=row.name, frame=column, kind="clipped", hard=False, detail=label + " 的内容触及边缘，请检查裁切"))
            atlas.paste(frame, (column * width, row_index * height))
            frames.append(dict(clip=row.name, row=row_index, column=column, asset_id=asset_id, sha256=hashlib.sha256(data).hexdigest()))
    atlas.save(target, format="PNG")
    sheet = dict(format="ruojing-spritesheet", version=1, image=target.name, frame_width=width, frame_height=height,
        columns=columns, anchor=[width * body.anchor[0], height * body.anchor[1]], view=body.view, style="smooth", pixels_per_meter=None,
        animations=animations, render_manifest=dict(source="external_sequence", renderer=body.renderer, version_id=body.version_id,
            model_asset_id=parent["asset_id"], model_sha256=parent["sha256"], frames=frames))
    _write_json(target.with_suffix(".json"), sheet)
    return sheet, issues


def register_sequence(manager, pid, nid, body):
    storage = manager.storage
    with storage._lock:
        state, version, phase = manager.change(pid, nid, body)
        if version is None:
            return
        if version["id"] != state["active_version_id"] or not phase.get("approval"):
            raise HTTPException(409, "请先确认活动版本的动作交付，再回传渲染帧")
        if len(version.get("render_sheets", [])) >= 8:
            raise HTTPException(409, "每个版本最多保留 8 份外部精灵图")
        if len({row.name for row in body.animations}) != len(body.animations):
            raise HTTPException(400, "精灵图动作名不能重复")
        ids = [asset_id for row in body.animations for asset_id in row.frames]
        if len(ids) > 128:
            raise HTTPException(400, "每份精灵图最多 128 帧")
        parent = phase["approval"]["outputs"][0]
        model = manager.asset(pid, parent["asset_id"], "model")[1]
        if digest(model) != parent["sha256"]:
            raise HTTPException(409, "已确认的角色模型已改变")
        assets = {asset["id"]: asset for asset in storage.list_assets(pid)}
        if any(assets.get(asset_id, {}).get("kind") != "image" for asset_id in ids):
            raise HTTPException(400, "渲染帧必须是本项目的图片资产")
        sources = {asset_id: storage.asset_path(pid, assets[asset_id]) for asset_id in set(ids)}
        target = storage.new_asset_path(pid, "image", ".png", "character_sprites")
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        png = Path(folder) / target.name
        sheet, issues = pack_frames(body.animations, sources, body, png, parent)
        json_path = png.with_suffix(".json")
        hashes = dict(sha256=digest(png), json_sha256=digest(json_path))
        with storage._lock:
            state, version, _ = manager.change(pid, nid, body)
            if version is None:
                return
            if digest(model) != parent["sha256"]:
                raise HTTPException(409, "精灵图生成期间角色模型已改变")
            png.replace(target)
            sidecar = target.with_suffix(".json")
            json_path.replace(sidecar)
            asset = storage.add_asset(pid, "image", target, name=f"{version['name']} · {body.renderer} 精灵图", source="external_render",
                preview=target, meta=dict(purpose="spritesheet", parent_asset_id=parent["asset_id"], sheet=sheet, sheet_file=sidecar.name, issues=issues))
            version.setdefault("render_sheets", []).append(dict(asset_id=asset["id"], renderer=body.renderer, url=asset["url"],
                json_url=storage.url(pid, sidecar), created_at=now(), **hashes))
            version.pop("delivery_package", None)
            manager.receipt(state, body)
            manager.save(state)


def archive_sheets(manager, pid, records, archive):
    result = []
    for record in records:
        image = manager.asset(pid, record["asset_id"], "image")[1]
        sidecar = image.with_suffix(".json")
        for path, key in ((image, "sha256"), (sidecar, "json_sha256")):
            if not path.is_file():
                raise HTTPException(409, "精灵图或帧清单不存在，不能导出")
            hasher = hashlib.sha256()
            with path.open("rb") as source, archive.open("sprites/" + path.name, "w") as entry:
                while chunk := source.read(1024 * 1024):
                    hasher.update(chunk)
                    entry.write(chunk)
            if hasher.hexdigest() != record[key]:
                raise HTTPException(409, "精灵图或帧清单已改变，不能导出")
        result.append(dict(renderer=record["renderer"], image="sprites/" + image.name, sheet="sprites/" + sidecar.name,
            sha256=record["sha256"], json_sha256=record["json_sha256"]))
    return result
