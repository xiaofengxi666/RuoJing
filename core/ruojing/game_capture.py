"""Image observations made from the browser's actual composited output."""
import math

from PIL import Image, ImageChops, ImageDraw


def blank_canvas(path, canvases):
    with Image.open(path) as screenshot:
        viewport = screenshot.width * screenshot.height
        for rect in canvases:
            left, top = max(0, int(rect["left"])), max(0, int(rect["top"]))
            right, bottom = min(screenshot.width, int(rect["right"])), min(screenshot.height, int(rect["bottom"]))
            if (right - left) * (bottom - top) < viewport * .15 or right <= left or bottom <= top:
                continue
            sample = screenshot.crop((left, top, right, bottom)).convert("RGB")
            sample.thumbnail((96, 96))
            if all(high - low <= 3 for low, high in sample.getextrema()):
                return True
    return False


def _sprite_match(image, points, transforms):
    pixels = {}
    for point in points[:256]:
        if not isinstance(point, list) or len(point) != 5 or not all(type(n) is int for n in point):
            continue
        x, y, *rgb = point
        if 0 <= x < image.width and 0 <= y < image.height and all(0 <= n <= 255 for n in rgb):
            pixels.setdefault((x, y), rgb)
    if len(pixels) < 12:
        return
    # A screenshot can land one or more paints after the initial projection.
    # Only use measured transforms of this sprite, never search the image for
    # matching colors. All points must agree on one pose, including the misses.
    poses = [(1, 0, 0, 1, 0, 0)]
    if isinstance(transforms, list):
        for pose in transforms[:8]:
            if (isinstance(pose, list) and len(pose) == 6
                    and all(type(n) in (float, int) and abs(n) <= 4096 for n in pose)
                    and max(abs(pose[0] - 1), abs(pose[3] - 1), abs(pose[1]), abs(pose[2])) <= .2
                    and tuple(pose) not in poses):
                poses.append(tuple(pose))
    for pose in poses:
        a, b, c, d, e, f = pose
        colors, seen = [], set()
        for (x, y), rgb in pixels.items():
            u = math.floor(a * (x + .5) + c * (y + .5) + e)
            v = math.floor(b * (x + .5) + d * (y + .5) + f)
            if ((u, v) in seen or not (0 <= u < image.width and 0 <= v < image.height)
                    or max(abs(u - x), abs(v - y)) > 32):
                continue
            seen.add((u, v))
            pixel = image.getpixel((u, v))
            if max(abs(src - dst) for src, dst in zip(rgb, pixel)) <= 24:
                colors.append((*rgb, *pixel))
        if len(colors) < 12 or len(colors) < .7 * len(pixels):
            continue
        # Neither a flat background nor a single contrasting outlier identifies a sprite.
        spread = [ordered[-2] - ordered[1] for ordered in map(sorted, zip(*colors))]
        if any(min(a, b) >= 48 for a, b in zip(spread[:3], spread[3:])):
            match = dict(matched=len(colors), sampled=len(pixels))
            if pose != poses[0]:
                match["paint_transform"] = list(pose)
            return match


def confirm_layered_assets(path, runtime):
    """Require distributed, contrasting source colors in the actual composited screenshot."""
    pending = runtime.pop("pending", ())
    transforms = runtime.pop("paint_transforms", None)
    if not isinstance(pending, list) or not pending:
        return
    assets = runtime["assets"]
    with Image.open(path) as frame:
        image = frame.convert("RGB")
        for index, sample in enumerate(pending[:6]):
            if not isinstance(sample, dict):
                continue
            name, points = sample.get("path"), sample.get("points")
            if not isinstance(name, str) or name in assets or len(assets) >= 64 or not isinstance(points, list):
                continue
            poses = transforms[index] if isinstance(transforms, list) and index < len(transforms) else None
            if match := _sprite_match(image, points, poses):
                assets.append(name)
                runtime.setdefault("asset_pixels", {})[name] = match


def compose_burst(folder, frames, label, *, before=None):
    """Keep four samples in the sequence. Show the separate pre-input reference in the same image."""
    stamp = 22
    with Image.open(folder / frames[0]["file"]) as first:
        portrait = before and first.height > first.width
    w, h = (240, 520) if portrait else (480, 300)
    rows, cols = (1, 5) if portrait else (2, 3 if before else 2)
    sheet = Image.new("RGB", (cols * w, rows * (h + stamp)), "#181d24")
    draw = ImageDraw.Draw(sheet)

    def panel(frame, x, y, caption):
        with Image.open(folder / frame["file"]) as source:
            image = source.convert("RGB")
            image.thumbnail((w, h))
        sheet.paste(image, (x + (w - image.width) // 2, y + (h - image.height) // 2))
        draw.text((x + 8, y + h + 3), f"{caption}   {frame['elapsed_ms']} ms", fill="white")

    if before:
        panel(before, 0, (sheet.height - h - stamp) // 2, "BEFORE")
    for index, frame in enumerate(frames):
        row, col = divmod(index, cols - int(bool(before)))
        panel(frame, (col + int(bool(before))) * w, row * (h + stamp), str(index + 1))
    file = "burst.png"
    sheet.save(folder / file)
    return dict(file=file, label=label, width=sheet.width, height=sheet.height, sequence=frames)


def burst_pixel_changes(folder, before, frames):
    def sample(frame):
        with Image.open(folder / frame["file"]) as source:
            image = source.convert("RGB")
            image.thumbnail((320, 320), Image.Resampling.BOX)
            return image

    initial = sample(before)
    fractions = []
    for frame in frames:
        delta = ImageChops.difference(initial, sample(frame))
        largest = ImageChops.lighter(ImageChops.lighter(delta.getchannel(0), delta.getchannel(1)), delta.getchannel(2))
        fractions.append(round(sum(largest.histogram()[9:]) / (initial.width * initial.height), 5))
    return fractions
