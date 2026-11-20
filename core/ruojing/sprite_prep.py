"""把纯色背景的生成图整理成透明精灵：只去除与画布边框连通的背景色，主体内部同色区域保留。

图片生成服务对 sprite/icon/ui 只能在提示词里要求“纯色背景”，并不保证透明；
awesome-gamedev 的 create-game-assets 也要求先核实 Alpha 再导入。这里用确定性的像素处理完成去底，
并给出外框、脚底锚点与贴边检查，结果不调用模型。只依赖 Pillow。
检查项借鉴上游 asset_report.py 的思路（尺寸、Alpha、内容外框），未复制代码。
"""
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, UnidentifiedImageError

MAX_SOURCE_BYTES = 16 * 1024 * 1024
MAX_SOURCE_EDGE = 4096
SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
# 边框上至少这么多像素接近同一颜色，才认为是可去除的纯色背景。
SOLID_BORDER_SHARE = 0.6


class SpritePrepError(ValueError):
    pass


@dataclass(frozen=True)
class SpriteOptions:
    background: str = "auto"  # auto 或 #rrggbb
    tolerance: int = 24
    trim: bool = True
    padding: int = 4
    max_edge: int | None = None
    pixel_art: bool = False


def _hex(color: tuple[int, int, int]) -> str:
    return "#" + "".join(f"{channel:02x}" for channel in color)


def _parse_hex(value: str) -> tuple[int, int, int]:
    return tuple(int(value[i:i + 2], 16) for i in (1, 3, 5))


def _distance(rgb: Image.Image, color: tuple[int, int, int]) -> Image.Image:
    """每个像素与背景色的最大通道差（0–255）。"""
    r, g, b = ImageChops.difference(rgb, Image.new("RGB", rgb.size, color)).split()
    return ImageChops.lighter(ImageChops.lighter(r, g), b)


def _border(image: Image.Image) -> list:
    width, height = image.size
    pixels = image.load()
    edge = [(x, y) for x in range(width) for y in {0, height - 1}] + [(x, y) for y in range(1, height - 1) for x in {0, width - 1}]
    return [pixels[point] for point in edge]


def _border_background(rgb: Image.Image, tolerance: int) -> tuple[tuple[int, int, int], float]:
    pixels = _border(rgb)
    middle = len(pixels) // 2
    color = tuple(sorted(pixel[channel] for pixel in pixels)[middle] for channel in range(3))
    near = sum(max(abs(pixel[i] - color[i]) for i in range(3)) <= tolerance for pixel in pixels)
    return color, near / len(pixels)


def _connected_background(distance: Image.Image, tolerance: int) -> Image.Image:
    """与边框连通且接近背景色的区域，返回 255 表示去除。"""
    candidate = distance.point(lambda value: 255 if value <= tolerance else 0)
    width, height = candidate.size
    pixels = candidate.load()
    seeds = [(x, y) for x in range(width) for y in (0, height - 1)] + [(x, y) for y in range(height) for x in (0, width - 1)]
    for seed in seeds:
        if pixels[seed] == 255:
            ImageDraw.floodfill(candidate, seed, 128, thresh=0)
    return candidate.point(lambda value: 255 if value == 128 else 0)


def _soften_edges(rgba: Image.Image, removed: Image.Image, distance: Image.Image,
                  color: tuple[int, int, int], tolerance: int) -> int:
    """抗锯齿边缘混有背景色：按与背景的距离给出半透明，并从颜色中扣除背景成分，避免浅色光晕。"""
    near = distance.point(lambda value: 255 if value <= tolerance * 2 else 0)
    band = ImageChops.subtract(ImageChops.multiply(removed.filter(ImageFilter.MaxFilter(3)), near), removed)
    width = rgba.width
    indices = [index for index, value in enumerate(band.tobytes()) if value]
    pixels, gaps = rgba.load(), distance.load()
    for index in indices:
        x, y = index % width, index // width
        r, g, b, a = pixels[x, y]
        share = min(1.0, max(0.0, (gaps[x, y] - tolerance) / max(tolerance, 1)))
        if share <= 0:
            pixels[x, y] = (r, g, b, 0)
            continue
        clean = tuple(min(255, max(0, round((value - background * (1 - share)) / share)))
                      for value, background in zip((r, g, b), color))
        pixels[x, y] = (*clean, min(a, round(share * 255)))
    return len(indices)


def _touching_sides(alpha: Image.Image) -> list[str]:
    width, height = alpha.size
    sides = {"top": (0, 0, width, 1), "bottom": (0, height - 1, width, height),
             "left": (0, 0, 1, height), "right": (width - 1, 0, width, height)}
    return [side for side, box in sides.items() if alpha.crop(box).getextrema()[1] >= 128]


def load_source(path: Path) -> Image.Image:
    if path.suffix.lower() not in SUFFIXES:
        raise SpritePrepError("只支持 PNG、JPEG、WebP 图片")
    if path.stat().st_size > MAX_SOURCE_BYTES:
        raise SpritePrepError("图片超过 16 MB，请先压缩")
    try:
        with Image.open(path) as image:
            if max(image.size) > MAX_SOURCE_EDGE:
                raise SpritePrepError(f"图片边长超过 {MAX_SOURCE_EDGE} 像素")
            image.load()
            return image.convert("RGBA")
    except (UnidentifiedImageError, OSError) as error:
        raise SpritePrepError(f"无法读取图片：{error}") from None


def prepare(source: Image.Image, options: SpriteOptions) -> tuple[Image.Image, dict]:
    """返回透明 RGBA 图与检查报告；无法可靠去底时抛出 SpritePrepError，不输出猜测的结果。"""
    rgba = source.convert("RGBA")
    width, height = rgba.size
    total = width * height
    if min(width, height) < 3:
        raise SpritePrepError("图片太小，无法判断背景")
    border_alpha = [pixel[3] for pixel in _border(rgba)]
    report: dict = {"source_size": [width, height]}
    if sum(value == 0 for value in border_alpha) >= 0.9 * len(border_alpha):
        # 已经是透明背景：只做裁边与缩放。
        report.update(mode="existing_alpha", background=None, removed_ratio=0.0, soft_edge_pixels=0)
    else:
        rgb = rgba.convert("RGB")
        if options.background == "auto":
            color, share = _border_background(rgb, options.tolerance)
            if share < SOLID_BORDER_SHARE:
                raise SpritePrepError(f"画布边框不是纯色背景（接近同一颜色的只占 {share:.0%}），无法可靠去底；"
                                      "请用 purpose=sprite/icon 重新生成纯色背景的图，或用 background 指定背景色")
        else:
            color = _parse_hex(options.background)
        distance = _distance(rgb, color)
        removed = _connected_background(distance, options.tolerance)
        removed_count = removed.histogram()[255]
        if removed_count < 0.005 * total:
            raise SpritePrepError(f"没有找到与边框相连、接近 {_hex(color)} 的背景区域；检查 background 或调大 tolerance")
        rgba.putalpha(ImageChops.multiply(rgba.getchannel("A"), ImageChops.invert(removed)))
        soft = 0 if options.pixel_art or options.tolerance == 0 else _soften_edges(rgba, removed, distance, color, options.tolerance)
        report.update(mode="keyed", background=_hex(color), removed_ratio=round(removed_count / total, 4), soft_edge_pixels=soft)
    alpha = rgba.getchannel("A")
    bounds = alpha.getbbox()
    visible = total - alpha.histogram()[0]
    if bounds is None or visible < 0.002 * total:
        raise SpritePrepError("去底后几乎没有可见主体，可能主体颜色与背景过于接近；调小 tolerance 或换背景色重新生成")
    report["edge_contact"] = _touching_sides(alpha)
    if options.trim:
        pad = options.padding
        crop = rgba.crop(bounds)
        rgba = Image.new("RGBA", (crop.width + 2 * pad, crop.height + 2 * pad), (0, 0, 0, 0))
        rgba.paste(crop, (pad, pad))
        offset = (bounds[0] - pad, bounds[1] - pad)
    else:
        offset = (0, 0)
    scale = 1.0
    if options.max_edge and max(rgba.size) > options.max_edge:
        scale = options.max_edge / max(rgba.size)
        size = (max(1, round(rgba.width * scale)), max(1, round(rgba.height * scale)))
        rgba = rgba.resize(size, Image.Resampling.NEAREST if options.pixel_art else Image.Resampling.LANCZOS)
    alpha = rgba.getchannel("A")
    content = alpha.getbbox() or (0, 0, rgba.width, rgba.height)
    # 脚底锚点：可见内容最低一行的中点，供侧视精灵按脚底对齐地面。
    bottom = content[3] - 1
    row = alpha.crop((0, bottom, rgba.width, bottom + 1)).point(lambda value: 255 if value >= 128 else 0)
    row_bounds = row.getbbox()
    foot_x = (row_bounds[0] + row_bounds[2] - 1) / 2 if row_bounds else (content[0] + content[2] - 1) / 2
    histogram = alpha.histogram()
    report.update(size=[rgba.width, rgba.height], crop_offset=list(offset), scale=round(scale, 4),
                  content_bounds=list(content), foot_anchor=[round(foot_x), bottom],
                  transparent_ratio=round(histogram[0] / (rgba.width * rgba.height), 4),
                  partial_alpha_ratio=round(sum(histogram[1:255]) / (rgba.width * rgba.height), 4))
    return rgba, report
