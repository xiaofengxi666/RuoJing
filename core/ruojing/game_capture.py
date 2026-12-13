"""Image observations made from the browser's actual composited output."""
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


def compose_burst(folder, frames, label):
    stamp = 22
    sheet = Image.new("RGB", (960, 2 * (300 + stamp)), "#181d24")
    draw = ImageDraw.Draw(sheet)
    for index, frame in enumerate(frames):
        with Image.open(folder / frame["file"]) as source:
            image = source.convert("RGB")
            image.thumbnail((480, 300))
        x, y = index % 2 * 480, index // 2 * (300 + stamp)
        sheet.paste(image, (x + (480 - image.width) // 2, y))
        draw.text((x + 8, y + 303), f"{index + 1}   {frame['elapsed_ms']} ms", fill="white")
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
