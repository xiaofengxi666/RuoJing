"""Pixel diagnostics for matched, controlled captures; never an aesthetic verdict."""
import io

from PIL import Image, ImageChops, ImageOps, ImageStat

from .storage import _atomic_write
from .visual import digest, read_image


def pixel_comparison(storage, pid, before, current, directory, name, *, threshold=16):
    old_data, old_meta = read_image(before)
    new_data, new_meta = read_image(current)
    if (old_meta["width"], old_meta["height"]) != (new_meta["width"], new_meta["height"]):
        return {"available": False, "reason": "画面尺寸不同，不能逐像素比较"}
    if new_meta["width"] * new_meta["height"] > 4_000_000:
        return {"available": False, "reason": "画面超过像素比较的 400 万像素上限"}

    def rgb(data):
        with Image.open(io.BytesIO(data)) as original:
            rgba = ImageOps.exif_transpose(original).convert("RGBA")
            background = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
            return Image.alpha_composite(background, rgba).convert("RGB")

    old, new = rgb(old_data), rgb(new_data)
    delta = ImageChops.difference(old, new)
    red, green, blue = delta.split()
    maximum = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    mask = maximum.point(lambda value: 255 if value > threshold else 0)
    changed = mask.histogram()[255]
    width, height = new.size
    bounds = mask.getbbox()
    heatmap = Image.blend(new, Image.new("RGB", new.size, "#202020"), .6)
    heatmap.paste(Image.new("RGB", new.size, "#ff4938"), mask=mask)
    output = io.BytesIO()
    heatmap.save(output, format="PNG")
    data = output.getvalue()
    path = directory / f"{name}-pixel-diff.png"
    _atomic_write(path, data)
    relative = path.relative_to(storage.project_dir(pid)).as_posix()
    return dict(available=True, method="pixel_delta", threshold=threshold,
        before_sha256=old_meta["sha256"], current_sha256=new_meta["sha256"],
        changed_pixels=changed, total_pixels=width * height, changed_ratio=changed / (width * height),
        mean_absolute_error=sum(ImageStat.Stat(delta).mean) / 3,
        region=None if bounds is None else dict(x=bounds[0] / width, y=bounds[1] / height,
            width=(bounds[2] - bounds[0]) / width, height=(bounds[3] - bounds[1]) / height),
        heatmap=dict(file=path.name, path=relative, url=f"/files/{pid}/{relative}", sha256=digest(data), width=width, height=height),
        limitation="仅定位同条件截图的像素变化，不判断改善、缺陷或美术质量；仍须结合原图复验。")
