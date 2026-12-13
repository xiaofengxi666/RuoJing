"""A bounded contact sheet for the maker, separate from the archived visual verdict."""
import io
from itertools import groupby

from PIL import Image, ImageDraw, ImageFont

from ..storage import safe_join
from ..visual import ImageRegion, read_image
from .native_images import NATIVE_EDGE, save_native_image


def playtest_panels(summary):
    steps = summary["scenario"]["steps"]
    failed = {check.get("step") for check in summary["checks"] if not check["passed"]}
    shots = summary["screenshots"]
    burst_hashes = {frame["sha256"] for shot in shots for frame in shot.get("sequence", [])}
    stills = [shot for shot in shots if not shot.get("sequence")]
    closing = next((number for number, shot in enumerate(stills) if isinstance(shot.get("state"), dict)
                    and shot["state"].get("phase") in ("won", "lost")), len(stills) - 1)
    outcome = {shot.get("step_index") for shot in stills[max(0, closing - 1):closing + 1]}
    panels = []
    for shot in shots:
        index = shot.get("step_index", -1)
        step = steps[index] if index >= 0 else {}
        if sequence := shot.get("sequence"):
            if before := shot.get("before"):
                panels.append((index, -1, "before", before))
            for _, group in groupby(enumerate(sequence, 1), key=lambda item: item[1]["sha256"]):
                batch = list(group)
                number, frame = batch[0]
                if len(batch) > 1:
                    frame = dict(frame, last_number=batch[-1][0], last_ms=batch[-1][1]["elapsed_ms"])
                panels.append((index, number, "burst", frame))
            continue
        if index in failed or shot.get("label", "").startswith("操作失败："):
            tag = "fail"
        elif index < 0:
            tag = "open"
        elif step.get("label") == "choice-result":
            tag = "choice"
        else:
            tag = step.get("purpose") or (step.get("expect") or {}).get("area") or "frame"
        if tag == "core" and step.get("burst") and shot.get("sha256") in burst_hashes:
            continue
        panels.append((index, 0, tag, shot))
    priority = ("fail", "burst", "choice", "open", "ending", "peak", "climax", "before", "core")
    panels.sort(key=lambda panel: priority.index(panel[2]) if panel[2] in priority
                else len(priority) + int(panel[0] not in outcome))
    count = min(8, max(4, sum(tag in priority for _, _, tag, _ in panels)))
    return sorted(panels[:count], key=lambda panel: panel[:2])


def _contact_sheet(folder, panels):
    first = panels[0][3]
    portrait = first["height"] > first["width"]
    max_columns = 4 if portrait else 2
    rows = (len(panels) + max_columns - 1) // max_columns
    columns = (len(panels) + rows - 1) // rows
    stamp = 28
    scale = min(1, NATIVE_EDGE // columns / first["width"], (NATIVE_EDGE // rows - stamp) / first["height"])
    width, height = int(first["width"] * scale), int(first["height"] * scale)
    sheet = Image.new("RGB", (columns * width, rows * (height + stamp)), "#141a24")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=16)
    for slot, (index, number, tag, frame) in enumerate(panels):
        data, metadata = read_image(safe_join(folder, frame["file"]))
        if metadata["sha256"] != frame["sha256"]:
            raise ValueError("试玩截图已改变")
        with Image.open(io.BytesIO(data)) as source:
            source.thumbnail((width, height))
            left = slot % columns * width
            top = slot // columns * (height + stamp)
            sheet.paste(source, (left + (width - source.width) // 2, top + (height - source.height) // 2))
        caption = (f"#{index}  " if index >= 0 else "") + tag.upper()
        if number > 0:
            caption += f" {number}"
        if "last_number" in frame:
            caption += f"-{frame['last_number']}   {frame['elapsed_ms']}-{frame['last_ms']} ms"
        elif "elapsed_ms" in frame:
            caption += f"   {frame['elapsed_ms']} ms"
        draw.text((left + 8, top + height + 4), caption, font=font, fill="#ff947d" if tag == "fail" else "#dce9f5")
    return sheet


def playtest_image(storage, pid, summary):
    project = storage.project_dir(pid)
    folder = safe_join(project, "runtime/playtests/" + summary["id"])
    sheet = _contact_sheet(folder, playtest_panels(summary))
    target = safe_join(project, f"runtime/visual/{summary['id']}/playtest.png")
    label = (f"Web 试玩 {summary['device']} {summary['id']}，版本 {summary['revision'][:12]}。"
             "# 为从零开始的步骤号，BURST 为动作连拍（连续相同帧合并标时），FAIL 为失败现场。拼图仅供修改参考，不替代独立评审。")
    return save_native_image(storage, pid, sheet, target, label)


def art_image(storage, pid, report, card, panels):
    project = storage.project_dir(pid)
    region = ImageRegion.model_validate(card["region"])
    crops = []
    for identity, frame, caption in panels:
        data, meta = read_image(safe_join(project, f"runtime/playtests/{identity}/{frame['file']}"))
        if any(meta[key] != frame[key] for key in ("sha256", "width", "height")):
            raise ValueError("局内对照截图已改变")
        with Image.open(io.BytesIO(data)) as source:
            center_x = (region.x + region.width / 2) * source.width
            center_y = (region.y + region.height / 2) * source.height
            half_width = max(72, region.width * source.width * .75)
            half_height = max(48, region.height * source.height * .75)
            crop = source.crop((max(0, int(center_x - half_width)), max(0, int(center_y - half_height)),
                                min(source.width, int(center_x + half_width)), min(source.height, int(center_y + half_height))))
            crop.thumbnail((640, 380))
            crops.append((crop.convert("RGB"), caption, frame["step_index"]))
    width, height = crops[0][0].size
    if any(crop.size != (width, height) for crop, _, _ in crops):
        raise ValueError("局内对照区域尺寸不符")
    stamp = 26
    sheet = Image.new("RGB", ((width + 8) * len(crops), (height + stamp) * 2 + 8), "#131e2b")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=13)
    for column, (crop, caption, index) in enumerate(crops):
        left = 4 + column * (width + 8)
        for row, (title, image) in enumerate(((caption, crop), ("GRAYSCALE", crop.convert("L")))):
            top = 4 + row * (height + stamp)
            draw.text((left + 2, top + 3), f"#{index}  {title}", font=font, fill="#e8f2fb")
            sheet.paste(image, (left, top + stamp))
    name = report["visual_review"]["id"]
    target = safe_join(project, f"runtime/visual/{report['id']}/{name}-art.png")
    order = "原版 → 改版" if card.get("baseline_id") else "输入前 → 输入后" if len(crops) == 2 else "当前局内帧"
    label = (f"局内美术 {report['device']} {card['aspect']}，{order}。上排原色，下排去色；同一屏幕区域，不跟踪角色。"
             "检查目标和状态能否凭轮廓区分；去色不等于色觉模拟，局部图不是验收证据。")
    return save_native_image(storage, pid, sheet, target, label)


def transfer_image(storage, pid, trial, reports):
    plan = trial["transfer"]
    branch = "carry" if "carry" in reports else "idle"
    panels = []
    for name, index, tag in ((branch, plan["teach_step"], "first / entry"), (branch, plan["entry_step"], "last / entry"),
                             ("original", plan["end_step"], "last / author"),
                             (branch, len(reports[branch]["steps"]) - 1, "last / " + branch)):
        raw = reports[name]
        frame = next((shot for shot in raw["screenshots"] if shot.get("step_index") == index and not shot.get("sequence")), None)
        if not frame or frame.get("state") != raw["steps"][index]["observation"]["state"]:
            raise ValueError("缺少状态相符的关卡实机帧")
        folder = trial["evidence_id"] if name == "original" and not trial.get("tuning") else f"{trial['id']}/{name}"
        panels.append((index, 0, tag, dict(frame, file=f"{folder}/{frame['file']}")))
    project = storage.project_dir(pid)
    sheet = _contact_sheet(safe_join(project, "runtime/playtests"), panels)
    target = safe_join(project, f"runtime/visual/{trial['id']}/transfer.png")
    final = "照搬首关" if branch == "carry" else "无输入（两关作者输入相同）"
    label = (f"关卡对照 {trial['device']} {trial['revision'][:12]}：首关入口、末关入口、末关作者解、末关{final}。"
             "对比操作前的目标、障碍轮廓与提示，不把画面差异当作教学效果。")
    return save_native_image(storage, pid, sheet, target, label)
