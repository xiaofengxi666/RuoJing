"""Pixel diagnostics for matched, controlled captures; never an aesthetic verdict."""
import io

from PIL import Image, ImageChops, ImageOps, ImageStat

from . import visual_lpips
from .storage import _atomic_write
from .visual import digest, read_image


def luma_ssim(old, new):
    """Area-weighted SSIM across 8×8 luma blocks after a bounded downsample."""
    before, current = old.convert("L"), new.convert("L")
    for image in (before, current):
        image.thumbnail((320, 320), Image.Resampling.BOX)
    width, height = current.size
    c1, c2 = (.01 * 255) ** 2, (.03 * 255) ** 2
    weighted = 0.0
    for top in range(0, height, 8):
        for left in range(0, width, 8):
            box = (left, top, min(left + 8, width), min(top + 8, height))
            first = before.crop(box).tobytes()
            second = current.crop(box).tobytes()
            count = len(first)
            mean_a, mean_b = sum(first) / count, sum(second) / count
            variance_a = sum(value * value for value in first) / count - mean_a ** 2
            variance_b = sum(value * value for value in second) / count - mean_b ** 2
            covariance = sum(a * b for a, b in zip(first, second)) / count - mean_a * mean_b
            score = ((2 * mean_a * mean_b + c1) * (2 * covariance + c2)
                     / ((mean_a ** 2 + mean_b ** 2 + c1) * (variance_a + variance_b + c2)))
            weighted += score * count
    return round(max(-1.0, min(1.0, weighted / (width * height))), 6)


def pixel_comparison(storage, pid, before, current, directory, name, *, threshold=16, lpips_model=None):
    """Blocking (PIL + optional LPIPS); async callers run it in a worker thread."""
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
        mean_absolute_error=sum(ImageStat.Stat(delta).mean) / 3, ssim_luma=luma_ssim(old, new),
        lpips=visual_lpips.compare(old_data, new_data, model=lpips_model),
        region=None if bounds is None else dict(x=bounds[0] / width, y=bounds[1] / height,
            width=(bounds[2] - bounds[0]) / width, height=(bounds[3] - bounds[1]) / height),
        heatmap=dict(file=path.name, path=relative, url=f"/files/{pid}/{relative}", sha256=digest(data), width=width, height=height),
        limitation="仅定位同条件截图的像素变化，不判断改善、缺陷或美术质量；仍须结合原图复验。")


def frame_mad(before, current, *, size=(128, 72)) -> float | None:
    """Mean absolute luminance difference on downsampled frames for noise-tolerant screening."""
    try:
        old_data, _ = read_image(before)
        new_data, _ = read_image(current)
        with Image.open(io.BytesIO(old_data)) as left, Image.open(io.BytesIO(new_data)) as right:
            a = ImageOps.exif_transpose(left).convert("L").resize(size)
            b = ImageOps.exif_transpose(right).convert("L").resize(size)
            delta = ImageChops.difference(a, b)
            return float(ImageStat.Stat(delta).mean[0])
    except (OSError, ValueError):
        return None


def screen_frame_pairs(pairs, *, threshold=3.0, max_events=6, size=(128, 72)) -> list[dict]:
    """Select the most visually changed frame pairs while always showing endpoints when flat.

    Each item in `pairs` is a dict with `before` and `after` Path values (and optional `id`/`label`).
    """
    rows = []
    for index, pair in enumerate(pairs):
        mad = frame_mad(pair["before"], pair["after"], size=size)
        rows.append({**{k: v for k, v in pair.items() if k not in {"before", "after"}},
                     "index": index, "mad": mad, "show": False})
    changed = [row for row in rows if row["mad"] is not None and row["mad"] >= threshold]
    changed.sort(key=lambda row: -row["mad"])
    for row in changed[:max_events]:
        row["show"] = True
    if rows and not any(row["show"] for row in rows):
        # Always surface the endpoints so "unchanged" stays an observed conclusion.
        rows[0]["show"] = True
        rows[-1]["show"] = True
    return rows
