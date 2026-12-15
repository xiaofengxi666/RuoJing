"""Label original screenshots. Contain every frame at its native aspect ratio, never crop the evidence."""
import hashlib
import json
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

ROOT = Path(__file__).resolve().parents[3]
BASE = ROOT / ".validation"
DATA = BASE / "fh19"
NAMES = {"cloud1": "云邮局", "fern1": "蕨影工房", "ferry1": "渡口的照片", "keys1": "溪石琴"}
INK, MUTED, TEAL, BG = "#162F34", "#475E61", "#076958", "#F5F6F1"


def read(file):
    return json.loads(file.read_bytes())


@lru_cache(maxsize=16)
def font(px, bold):
    return ImageFont.truetype("C:/Windows/Fonts/msyh" + ("bd" if bold else "") + ".ttc", px)


def screen(file, sha=None):
    if sha:
        assert hashlib.sha256(file.read_bytes()).hexdigest() == sha
    with Image.open(file) as im:
        return im.convert("RGB")


def shot(row):
    return screen(BASE / row["file"], row["sha"])


def final(case, group, width):
    folder = DATA / ("reference" if group == "codex" else "live") / group / case / f"proof/{width}-0/0"
    item = next(s for s in read(folder / "raw.json")["screenshots"] if s["label"] == "play-0-0")
    return screen(folder / item["file"], item.get("sha256"))


class Sheet:
    def __init__(self, width, height, title, subtitle):
        self.im = Image.new("RGB", (width, height), BG)
        self.draw = ImageDraw.Draw(self.im)
        self.text(30, 20, title, 35, True)
        self.text(31, 76, subtitle, 21, False, MUTED)
        self.draw.line((30, 119, width-30, 119), "#C6D4CF", 2)

    def text(self, x, y, text, size=22, bold=True, color=INK):
        f = font(size, bold)
        assert self.draw.textlength(text, font=f) + x < self.im.width, text
        self.draw.text((x, y), text, font=f, fill=color, anchor="lt")

    def paste(self, im, x, y, width, height):
        target = ImageOps.contain(im, (width, height), Image.Resampling.LANCZOS)
        pos = (x + (width-target.width)//2, y + (height-target.height)//2)
        self.im.paste(target, pos)

    def save(self, name):
        self.im.save(DATA / f"{name}.jpg", quality=95, subsampling=0, optimize=True)
        thumb = ImageOps.contain(self.im, (1060, 1030), Image.Resampling.LANCZOS)
        thumb.save(DATA / f"{name}-small.jpg", quality=91, subsampling=0)


def cloud():
    data = read(DATA / "cloud-series/frames.json")
    sheet = Sheet(1612, 1300, "云邮局   /   同一道题的九份成品",
                  "同为 1440 × 900。第一站选择补油，观察第二站。前七份各自开工，最后两份共用另一份初稿。")
    labels = ["Codex  ·  第 1 份", "Codex  ·  第 2 份", "Codex  ·  第 3 份",
              "若境旧版  ·  第 1 份", "若境旧版  ·  第 2 份", "若境旧版  ·  第 3 份",
              "若境  ·  旧实验开启开工建议", "若境  ·  本轮首玩后自主调整", "若境  ·  本轮首玩后有建议"]
    for index, ((key, item), label) in enumerate(zip(data.items(), labels, strict=True)):
        x, y = 30 + index % 3 * 522, 142 + index // 3 * 385
        sheet.text(x, y, label, color=TEAL if index > 2 else INK)
        sheet.paste(shot(item), x, y+38, 508, 318)
    sheet.save("cloud-nine")


def stages():
    data = read(DATA / "early-match/frames.json")
    sheet = Sheet(1928, 1666, "第一次试玩时，主画面已经长什么样",
                  "按每题 Codex 第一次试玩的设备和操作重放。同一行取同一步。若境两组共享首版，Codex 从空工程独立开工。")
    cols = [("draft", "若境  ·  共同初稿"), ("self", "若境  ·  自主成品"), ("notes", "若境  ·  有建议成品"),
            ("codex_first", "Codex  ·  首玩存档"), ("codex", "Codex  ·  成品")]
    for col, (_, title) in enumerate(cols):
        sheet.text(30+376*col, 142, title, 24, True, TEAL if col < 3 else INK)
    y = 194
    for (case, title), scene in zip(NAMES.items(), ["手机 · 第一站", "桌面 · 启动页", "桌面 · 第一次选择", "桌面 · 结算后重开"], strict=True):
        sheet.text(30, y, title + "    /    " + scene, 20, False, MUTED)
        h = 548 if case == "cloud1" else 228
        for col, (key, _) in enumerate(cols):
            sheet.paste(shot(data[case]["frames"][key]), 30+376*col, y+34, 364, h)
        y += h + 56
    sheet.save("first-to-final")


def finished():
    sheet = Sheet(1612, 1665, "四题成品   /   第一次玩法操作后",
                  "同一题面、同一步操作、1440 × 900 桌面。中列为独立开工的 Codex 存档。左右只改变首玩后是否收到三段美术建议。")
    cols = [("self", "若境  ·  首玩后自主调整"), ("codex", "Codex  ·  源码版"), ("notes", "若境  ·  首玩后有建议")]
    for col, (_, title) in enumerate(cols):
        sheet.text(30+522*col, 142, title, 23, True, TEAL if col != 1 else INK)
    for row, (name, title) in enumerate(NAMES.items()):
        y = 190+367*row
        sheet.text(30, y, title, 20, False, MUTED)
        for col, (group, _) in enumerate(cols):
            sheet.paste(final(name, group, 1440), 30+522*col, y+31, 508, 318)
    sheet.save("four-games")


def opening():
    sheet = Sheet(1388, 1430, "开工提示   /   之前四对独立初稿",
                  "取若境前一轮 320 × 568 首玩实拍。两行都还没有收到首玩后的建议。每题每种设置只有一份独立初稿。")
    for col, title in enumerate(NAMES.values()):
        sheet.text(30+336*col, 141, title)
    for row, (arm, label) in enumerate([("free", "关闭开工美术建议   ·   本轮复用的初稿"),
                                         ("guided", "开启开工美术建议   ·   历史独立初稿")]):
        y = 186 + row*622
        sheet.text(30, y, label, 21, True, TEAL)
        for col, case in enumerate(NAMES):
            folder = BASE / "rj18" / arm / case
            gen = read(folder / "generation.json")
            audit = read(folder / "audit.json")
            assert audit["normalized"] == read(BASE / "rj18/free" / case / "audit.json")["normalized"]
            rev = gen["free_creation"]["preview"]["revision"]
            if arm == "free":
                for group in ("self", "notes"):
                    assert rev == read(DATA / "live" / group / case / "input.json")["common"]["revision"]
            report = next(f for f in (folder / "home/projects").glob("*/runtime/playtests/*/report.json")
                          if read(f).get("revision") == rev)
            frame = read(report)["screenshots"][-1]
            assert frame["label"] == "第一次玩法操作"
            image = screen(report.parent / frame["file"], frame["sha256"])
            assert image.size == (320, 568)
            sheet.paste(image, 30+336*col, y+35, 320, 568)
    sheet.save("opening-drafts")


if __name__ == "__main__":
    cloud()
    stages()
    finished()
    opening()
