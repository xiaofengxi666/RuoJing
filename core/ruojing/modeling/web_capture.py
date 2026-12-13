"""Offline three.js capture and Pillow composition in the existing spritesheet format."""
import asyncio
import base64
import io
import json
import math
import shutil
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

from ..engines.web import vendor_three
from ..playtesting import game_server, probe_page
from .validation import audit_glb

VIEWS = ("front", "side", "top", "perspective")
MAX_PIXELS = 16_777_216
PAGE = '''<!doctype html><meta charset="utf-8"><link rel="icon" href="data:,">
<script type="importmap">{"imports":{"three":"./vendor/three/three.module.js"}}</script>
<script type="module" src="./capture.mjs"></script>'''


def _prepare(folder, model, job):
    path = folder / "model.glb"
    shutil.copyfile(model, path)
    audit = audit_glb(path)
    if audit["errors"]:
        raise ValueError("无法渲染此 GLB：" + "；".join(item["detail"] for item in audit["errors"]))
    codecs = {"KHR_draco_mesh_compression", "EXT_meshopt_compression", "KHR_texture_basisu"}
    if unsupported := codecs.intersection(audit.get("unverified_extensions", [])):
        raise ValueError("离线渲染器没有对应解码器，请先解压或使用 Blender：" + ", ".join(sorted(unsupported)))
    if not vendor_three(folder):
        raise ValueError("未找到工作台自带的 three.js 运行库")
    vendor = Path(__file__).with_name("vendor")
    shutil.copyfile(vendor / "model-capture.mjs", folder / "capture.mjs")
    shutil.copyfile(vendor / "motion-metrics.mjs", folder / "motion-metrics.mjs")
    (folder / "index.html").write_text(PAGE, "utf-8")
    (folder / "job.json").write_text(json.dumps(job), "utf-8")


def motion_review_hints(sheet):
    manifest = sheet.get("render_manifest") or {}
    checks = manifest.get("motion_checks") if isinstance(manifest, dict) else None
    if not isinstance(checks, list):
        return ""
    labels = {"stretch": "拉伸", "compression": "压缩", "torso": "手臂进入躯干估算区", "floor": "低于静止底面"}
    rows = {item["row"]: item["frames"] for item in sheet["animations"]}
    hints = []
    for check in checks[:9]:
        if not isinstance(check, dict) or check.get("available") is not True:
            continue
        row, peaks = check.get("row"), check.get("peaks")
        if type(row) is not int or row not in rows or not isinstance(peaks, list):
            continue
        for peak in peaks[:3]:
            if not isinstance(peak, dict) or not isinstance(peak.get("signals"), list):
                continue
            column = peak.get("column")
            kinds = [signal.get("kind") for signal in peak["signals"][:4] if isinstance(signal, dict)]
            names = [label for key, label in labels.items() if key in kinds]
            if type(column) is int and 0 <= column < rows[row] and names:
                hints.append(f"第 {row + 1} 行第 {column + 1} 格（{'、'.join(names)}）")
    if not hints:
        return ""
    return "动作体检优先复看：" + "；".join(hints) + "。这些是相对静止网格的采样提示，不代表穿模或错绑。请结合画面核实，勿仅凭指标判退。"


async def _frame(cdp, index, size):
    payload = await cdp.evaluate(f"captureFrame({index})")
    prefix = "data:image/png;base64,"
    if not payload or not payload["png"].startswith(prefix):
        raise ValueError("浏览器未返回 PNG 帧")
    raw = base64.b64decode(payload["png"][len(prefix):], validate=True)
    with Image.open(io.BytesIO(raw)) as image:
        if image.format != "PNG" or image.size != size:
            raise ValueError("渲染画面尺寸与报告不一致")
        return image.convert("RGBA"), payload["camera_location"]


def _cell(sheet, frame, sample, style, issues):
    alpha = frame.getchannel("A")
    if style == "pixel":
        alpha = alpha.point(lambda value: 255 if value >= 128 else 0)
        frame.putalpha(alpha)
    bounds = alpha.point(lambda value: 255 if value > 5 else 0).getbbox()
    width, height = frame.size
    if not bounds or bounds[0] == 0 or bounds[1] == 0 or bounds[2] == width or bounds[3] == height:
        name, index = sample["clip"], sample["column"]
        issues.append(dict(kind="clipped" if bounds else "empty", hard=not bounds, clip=name, frame=index,
                           detail=f"{name} 第 {index} 帧" + ("角色碰到画面边缘" if bounds else "是空白")))
    sheet.paste(frame, (sample["column"] * width, sample["row"] * height))


async def render(browser, operation, *, path, out_dir=None, out_png=None, names=None, px=512, clips=None,
                 view="side", frame_height=128, fps=12, style="smooth"):
    if operation == "views":
        names = list(VIEWS if names is None else names)
        if not names or not set(names) <= {*VIEWS, "back", "left"} or not 16 <= px <= 1024:
            raise ValueError("检查视角或分辨率无效")
        job = dict(operation=operation, names=names, px=px)
    elif operation == "sprites":
        if (not clips or len(clips) > 9 or len(set(clips)) != len(clips) or not 16 <= frame_height <= 512
                or not 4 <= fps <= 30 or view not in {"front", "side", "three_quarter"} or style not in {"smooth", "pixel"}):
            raise ValueError("精灵图的动作、视角、帧率或尺寸无效")
        job = dict(operation=operation, clips=clips, view=view, frame_height=frame_height, fps=fps, style=style)
    else:
        raise ValueError("未知渲染操作")
    with tempfile.TemporaryDirectory(prefix="rj-capture-") as tmp:
        folder = Path(tmp)
        await asyncio.to_thread(_prepare, folder, path, job)
        with game_server(folder) as origin:
            async with asyncio.timeout(300), probe_page(browser, origin + "/", local_only=True) as cdp:
                while not (state := await cdp.evaluate("globalThis.captureState")):
                    if cdp.errors or cdp.blocked:
                        raise ValueError("离线模型渲染失败：" + "；".join(cdp.errors + cdp.blocked)[:1200])
                    await asyncio.sleep(.1)
                if "error" in state:
                    raise ValueError("离线模型渲染失败：" + state["error"])
                result = state["result"]
                if operation == "views":
                    for index, name in enumerate(names):
                        image, _ = await _frame(cdp, index, (px, px))
                        if not image.getchannel("A").getbbox():
                            raise ValueError(f"{name} 检查视图为空白")
                        background = Image.new("RGB", image.size, (92, 95, 100))
                        background.paste(image, mask=image.getchannel("A"))
                        background.save(folder / (name + ".png"))
                else:
                    width, height = result["frame_width"], result["frame_height"]
                    sheet = Image.new("RGBA", (width * result["columns"], height * len(clips)))
                    result["issues"] = []
                    for index, sample in enumerate(result["render_manifest"]["frames"]):
                        frame, location = await _frame(cdp, index, (width, height))
                        sample["camera_location"] = location
                        _cell(sheet, frame, sample, style, result["issues"])
                if cdp.errors or cdp.blocked:
                    raise ValueError("离线模型渲染未完成：" + "；".join(cdp.errors + cdp.blocked)[:1200])
        if operation == "views":
            target = Path(out_dir)
            target.mkdir(parents=True, exist_ok=True)
            result["views"] = {name: str(target / (name + ".png")) for name in names}
            for name, filename in result["views"].items():
                shutil.copyfile(folder / (name + ".png"), filename)
        else:
            target = Path(out_png)
            target.parent.mkdir(parents=True, exist_ok=True)
            await asyncio.to_thread(sheet.save, target, "PNG")
            result["png"] = str(target)
        return result


def contact_sheet(*, png, out_png, frame_width, frame_height, rows, columns):
    if min(frame_width, frame_height, rows, columns) < 1:
        raise ValueError("精灵图帧信息无效")
    width, height = frame_width * columns, frame_height * rows
    if width * height > MAX_PIXELS or max(width, height) > 8192:
        raise ValueError("精灵图尺寸过大")
    with Image.open(png) as source:
        if source.size != (width, height):
            raise ValueError("精灵图尺寸与帧信息不符")
        image = source.convert("RGBA")
    scale = max(1, min(math.ceil(128 / frame_height), 2048 // width, math.isqrt(MAX_PIXELS // (width * height))))
    background = Image.new("RGB", image.size, (128, 128, 128))
    background.paste(image, mask=image.getchannel("A"))
    if scale != 1:
        background = background.resize((width * scale, height * scale), Image.Resampling.NEAREST)
    draw = ImageDraw.Draw(background)
    for column in range(1, columns):
        left = column * frame_width * scale
        draw.line((left, 0, left, background.height), fill=(31, 31, 31), width=scale)
    for row in range(1, rows):
        top = row * frame_height * scale
        draw.line((0, top, background.width, top), fill=(31, 31, 31), width=scale)
    background.save(out_png, "PNG")
    return dict(png=str(out_png), scale=scale)
