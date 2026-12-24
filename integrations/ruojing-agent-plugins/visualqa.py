"""Compare controlled local captures and check the supplied UI bounds."""
import asyncio
import base64
import hashlib
import io
from itertools import combinations
from pathlib import Path

from openjiuwen.core.sys_operation.cwd import get_workspace

try:
    from PIL import Image  # luma_ssim, reused from Core, resolves Image at module level
except ImportError:  # invoke() reports the missing dependency to the user
    Image = None


def layout(boxes, size):
    width, height = size
    regions, issues = {}, []
    for item in boxes:
        name, x, y, w, h = (item[k] for k in ("name", "x", "y", "width", "height"))
        if name in regions:
            raise ValueError("控件名称必须唯一。")
        regions[name] = (max(x, 0), max(y, 0), min(x + w, width), min(y + h, height))
        if x < 0 or y < 0 or x + w > width or y + h > height:
            issues.append(dict(kind="clipped", name=name))
    for a, b in combinations(regions, 2):
        x1, y1, x2, y2 = regions[a]
        x3, y3, x4, y4 = regions[b]
        area = max(0, min(x2, x4) - max(x1, x3)) * max(0, min(y2, y4) - max(y1, y3))
        if area:
            issues.append(dict(kind="overlap", names=[a, b], pixels=area))
    return issues


def capture(filename):
    from PIL import Image, ImageOps
    root = get_workspace()
    if not root:
        raise ValueError("宿主未提供工作区，请先配置 Workspace。")
    folder = Path(root).resolve(strict=True)
    child = Path(filename)
    if child.anchor or ".." in child.parts or ":" in filename or "\\" in filename:
        raise ValueError("请使用工作区相对路径和正斜杠。")
    path = (folder / child).resolve(strict=True)
    if not path.is_relative_to(folder) or not path.is_file() or path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
        raise ValueError("仅接受工作区内的 PNG、JPEG 或 WebP 截图。")
    with path.open("rb") as stream:
        raw = stream.read(12 * 1024**2 + 1)
    if len(raw) > 12 * 1024**2:
        raise ValueError("单张截图上限为 12 MiB。")
    with Image.open(io.BytesIO(raw), formats=("PNG", "JPEG", "WEBP")) as image:
        if image.width * image.height > 4_000_000 or getattr(image, "is_animated", False):
            raise ValueError("仅接受不超过 400 万像素的静态截图。")
        rgba = ImageOps.exif_transpose(image).convert("RGBA")
        rgb = Image.alpha_composite(Image.new("RGBA", rgba.size, "white"), rgba).convert("RGB")
    return rgb, hashlib.sha256(raw).hexdigest()


def review(args):
    from PIL import Image, ImageChops, ImageStat
    report = {"ok": True, "mode": args["action"]}
    boxes = args.get("boxes", [])
    old = None
    if args["action"] == "demo":
        old = Image.new("RGB", (160, 90), "#1e3853")
        new = old.copy()
        new.paste("#ffe080", (40, 25, 80, 45))
        boxes = [dict(name="开始", x=40, y=25, width=40, height=20),
                 dict(name="提示", x=70, y=35, width=30, height=20)]
    else:
        if not args.get("current"):
            raise ValueError("需要当前截图 current。")
        new, report["current_sha256"] = capture(args["current"])
        if args.get("before"):
            old, report["before_sha256"] = capture(args["before"])
    report.update(size=list(new.size), boxes_checked=len(boxes), layout_issues=layout(boxes, new.size),
                  limitation="仅对提供的矩形检查越界和相交。相交不代表实质遮挡，像素差也不代表质量变化。")
    if old is None:
        report["comparison"] = "未提供基准图，仅检查当前截图和控件范围。"
        return report
    if new.size != old.size:
        raise ValueError("截图尺寸不同，请保持视口和缩放一致后复拍。")
    delta = ImageChops.difference(old, new)
    r, g, b = delta.split()
    threshold = args.get("threshold", 16)
    mask = ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda x: 255 if x > threshold else 0)
    changed = mask.histogram()[255]
    bounds = mask.getbbox()
    report.update(changed_pixels=changed, changed_ratio=changed / (new.width * new.height),
                  threshold=threshold, bounds_xyxy=list(bounds) if bounds else None,
                  mean_absolute_error=round(sum(ImageStat.Stat(delta).mean) / 3, 6),
                  ssim_luma=luma_ssim(old, new))
    if args.get("heatmap"):
        heat = Image.blend(new, Image.new("RGB", new.size, "#202020"), .6)
        heat.paste("#ff4938", mask=mask)
        heat.thumbnail((960, 600))
        output = io.BytesIO()
        heat.save(output, format="PNG")
        encoded = base64.b64encode(output.getvalue()).decode("ascii")
        report["multimodal"] = [{"type": "image", "data_url": "data:image/png;base64," + encoded}]
    return report


class VisualQATool(Tool):
    def __init__(self):
        super().__init__(ToolCard(
            id="ruojing_visual_qa", name="ruojing_visual_qa",
            description="对比工作区内同尺寸截图的变化范围、像素、亮度结构相似度。按可选的控件矩形报告越界和潜在重叠。坐标为左上角起算的像素。",
            input_params={"type": "object", "additionalProperties": False, "required": ["action"],
                          "properties": {
                              "action": {"type": "string", "enum": ["demo", "review"]},
                              "current": {"type": "string", "maxLength": 512, "description": "工作区相对路径"},
                              "before": {"type": "string", "maxLength": 512, "description": "同视口的基准图"},
                              "threshold": {"type": "integer", "minimum": 0, "maximum": 255},
                              "heatmap": {"type": "boolean", "description": "用户允许向宿主返回热图时开启"},
                              "boxes": {"type": "array", "maxItems": 32, "items": {
                                  "type": "object", "required": ["name", "x", "y", "width", "height"],
                                  "additionalProperties": False, "properties": {
                                      "name": {"type": "string", "minLength": 1, "maxLength": 64},
                                      "x": {"type": "integer", "minimum": -100000, "maximum": 100000},
                                      "y": {"type": "integer", "minimum": -100000, "maximum": 100000},
                                      "width": {"type": "integer", "minimum": 1, "maximum": 100000},
                                      "height": {"type": "integer", "minimum": 1, "maximum": 100000},
                                  }}},
                          }}))

    async def invoke(self, inputs, **kwargs):
        try:
            validate(self.card, inputs)
            from PIL import Image
        except ImportError:
            return failure("请在宿主 Python 环境安装 Pillow。")
        except ValueError as exc:
            return failure(exc)
        try:
            return await asyncio.to_thread(review, inputs)
        except ValueError as exc:
            return failure(exc)
        except (OSError, Image.DecompressionBombError, SyntaxError, RuntimeError):
            return failure("截图不可读、过大或已损坏，请检查工作区和文件。")

    async def stream(self, inputs, **kwargs):
        yield await self.invoke(inputs, **kwargs)
