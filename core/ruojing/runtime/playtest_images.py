"""Verified frames and contact sheets for the maker, separate from the visual verdict."""
import io
from itertools import groupby

from PIL import Image, ImageDraw, ImageFont

from ..storage import _atomic_write, safe_join
from ..visual import ImageRegion, read_image
from .native_images import MAX_NATIVE_BYTES, MAX_REQUEST_IMAGES, NATIVE_EDGE, save_native_image


def _input_pair(summary, stills):
    """Resolve the two GameMind references against this route's archived stills only."""
    pair = (summary.get("world_model") or {}).get("visual_check") or {}
    step = pair.get("step")
    if (summary.get("ok") is not True or type(step) is not int or not 1 <= step <= len(summary["scenario"]["steps"])
            or pair.get("step_indices") != [step - 2, step - 1]):
        return []
    selected = []
    for index, side in zip(pair["step_indices"], ("before", "after")):
        name = pair.get(side + "_file")
        matches = [s for s in stills if name and s.get("step_index") == index and s.get("file") == name]
        if len(matches) != 1:
            return []
        selected.append((index, 0, side + " input", matches[0]))
    return selected


def playtest_panels(summary, *, draft=False, autonomous=False):
    steps = summary["scenario"]["steps"]
    reaction = contrast = None
    if any(s.get("at_ms") is not None for s in steps):
        from ..playtesting import ReplayStep, timed_feedback_frame

        try:
            reaction = timed_feedback_frame([ReplayStep.model_validate(s) for s in steps])
        except ValueError:
            # Older reports can have incomplete step metadata. Keep the ordinary selection.
            pass
    elif not draft and any(s.get("purpose") == "core" and s.get("burst") for s in steps):
        # A GameMind walkthrough may reserve a still for a checked alternative
        # outcome. Do not relabel its normal lead-in or the final still.
        contrast = next((i for i, s in enumerate(steps[:-1]) if s.get("capture")
                         and (s.get("expect") or {}).get("check_id") == f"extra_{i + 1}"
                         and s["expect"].get("criterion_id") == "gameplay"
                         and steps[i + 1].get("purpose") != "core"), None)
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
        elif index == reaction:
            tag = "reaction"
        elif index == contrast:
            tag = "contrast"
        elif step.get("label") == "choice-result":
            tag = "choice"
        elif draft and step.get("capture") and not step.get("purpose"):
            tag = "capture"
        else:
            tag = step.get("purpose") or (step.get("expect") or {}).get("area") or "frame"
        if tag == "core" and step.get("burst") and shot.get("sha256") in burst_hashes:
            continue
        panels.append((index, 0, tag, shot))
    # Keep the checked reaction before the result alongside the hit. The
    # four burst panels by themselves only show the successful action.
    priority = ("fail", "reaction", "contrast", "burst", "choice", "capture", "open", "ending", "peak", "climax", "before", "core")
    panels.sort(key=lambda panel: priority.index(panel[2]) if panel[2] in priority
                else len(priority) + int(panel[0] not in outcome))
    count = min(8, max(4, sum(tag in priority for _, _, tag, _ in panels)))
    if autonomous:
        # Leave failures first, then show the input that changed the game and
        # its preceding still. Keep the original sheet size and chronological order.
        from ..playtesting import DEVICE_INPUTS
        from ..production_audio import confirmed_change

        available = {shot["step_index"] for shot in stills}
        for check in summary["checks"]:
            index = check.get("step")
            if (type(index) is int and 0 <= index < len(steps) and index in available
                    and steps[index]["action"] in DEVICE_INPUTS[summary["device"]]
                    and check.get("area") in {"controls", "progress"} and confirmed_change(check)):
                panels.sort(key=lambda p: (p[2] != "fail", p[1] != 0 or p[0] not in (index - 1, index)))
                break
    # A burst can fill half the sheet and displace the exact still preceding the input.
    # Keep the same panel budget and never displace a failure. Hash equality across two
    # steps is useful evidence, so only deduplicate within the same step.
    if not failed and not any(tag == "fail" for _, _, tag, _ in panels):
        pair = _input_pair(summary, stills)
        if draft and not pair and summary.get("scene_reading"):
            from ..mind_scene import scene_frames
            pair = scene_frames(summary, stills)
        if pair:
            chosen = {(i, shot.get("sha256") or shot["file"]) for i, _, _, shot in pair}
            rest = [p for p in panels if (p[0], p[3].get("sha256") or p[3].get("file")) not in chosen]
            # Preserve the opening and the outcome alongside the action. Fill spare slots
            # with the original priority order, including the chronological burst.
            rest.sort(key=lambda p: p[2] not in ("choice", "open", "ending", "peak", "climax", "reaction", "contrast"))
            return pair + sorted(rest[:count - 2], key=lambda panel: panel[:2])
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
        color = {"fail": "#ff947d", "before input": "#9cceff", "after input": "#97eaca"}.get(tag, "#dce9f5")
        draw.text((left + 8, top + height + 4), caption, font=font, fill=color)
    return sheet


def _draft_motion(summary):
    """One existing sheet plus a later still, never crossing another player input."""
    if (not summary.get("ok") or summary.get("errors") or summary.get("blocked_inputs")
            or summary.get("blocked_requests") or any(not c["passed"] for c in summary["checks"])):
        return []
    steps = summary["scenario"]["steps"]
    if any(s.get("at_ms") is not None for s in steps):
        return []
    shots = summary["screenshots"]
    sheets = [s for s in shots if s.get("before") and len(s.get("sequence", ())) == 4]
    if len(sheets) != 1:
        return []
    sheet = sheets[0]
    index = sheet.get("step_index")
    if type(index) is not int or not 0 <= index < len(steps):
        return []
    step = steps[index]
    if not step.get("burst") or step.get("action") not in {"key", "touch", "click"}:
        return []
    panels = [(index, 0, "motion", sheet)]
    end = next((i for i in range(index + 1, len(steps)) if steps[i].get("action") != "wait"), len(steps))
    later = [s for s in shots if not s.get("sequence") and index < s.get("step_index", -1) < end]
    if later:
        last = max(later, key=lambda s: s["step_index"])
        panels.append((last["step_index"], 0, "after wait", last))
    return panels


def mind_frames(storage, pid, summary, *, draft=False):
    """Return original playtest pixels, prioritizing failed inputs and verified before/after pairs."""
    project = storage.project_dir(pid)
    folder = safe_join(project, "runtime/playtests/" + summary["id"])
    panels = playtest_panels(summary, draft=draft)
    # Two-device delivery can show only two originals per device. When the
    # alternative is already in the input pair, playtest_panels has merged it.
    # Otherwise compare the two outcomes, unless the pair diagnoses a warning.
    compare = (summary.get("ok") and not (summary.get("world_model") or {}).get("review")
               and any(p[2] == "contrast" for p in panels) and any(p[2] == "after input" for p in panels))
    first = ("contrast", "after input", "before input") if compare else ("before input", "after input", "contrast")
    priority = ("fail", *first, "reaction", "core", "choice", "capture", "ending", "peak", "climax", "before", "burst", "open")
    panels.sort(key=lambda p: priority.index(p[2]) if p[2] in priority else len(priority))
    if (not draft and summary.get("first_choice")
            and not any(p[2] in {"fail", "contrast", "reaction"} for p in panels)):
        from ..mind_choices import mobile_choice_frames
        # Do not change the per-device image cap. The hash check below also
        # applies to the chosen originals, including restored checkpoints.
        panels = mobile_choice_frames(summary) + panels
    if draft and not any(p[2] == "fail" for p in panels) and (motion := _draft_motion(summary)):
        # A parallel desktop/phone draft often gets just two images per device.
        # The browser already composed these frames. Keep individual stills for detail.
        panels = motion + [p for p in panels if p[2] not in {"before", "burst"}]
    images, seen = [], set()
    for index, number, tag, frame in panels:
        if frame["sha256"] in seen:
            continue
        path = safe_join(folder, frame["file"])
        data, meta = read_image(path)
        if any(meta[key] != frame[key] for key in ("sha256", "width", "height")):
            raise ValueError("试玩截图已改变")
        seen.add(meta["sha256"])
        step = "冷启动" if index < 0 else f"步骤 #{index} {tag}" + (f" {number}" if number else "")
        if tag == "motion":
            step = f"步骤 #{index} 操作前及连续四帧拼图，时间为采样时刻。追踪同一对象和动作落点"
            if timing := summary.get("motion_sampling"):
                from ..mind_motion import review_note
                step += "。" + review_note(timing).rstrip("。")
        elif tag == "after wait":
            step = f"步骤 #{index} 等待后实拍，核对结果与前面动作是否连续"
        elif tag == "contrast":
            step = f"步骤 #{index} 对照画面，核对操作结果与正常推进时有何区别"
        elif tag in ("first choice", "replay choice"):
            turn = "首局" if tag == "first choice" else "重开"
            step = f"步骤 #{index} {turn}首步后的画面，比较两种选择的后果。抓拍时刻可能不同"
        elif compare and tag == "after input":
            step = f"步骤 #{index} 另一操作后的画面，按步骤号核对两种结果"
        label = (f"GameMind {summary['device']} {summary['id']}，版本 {summary['revision'][:12]}，"
                 f"{step}（步骤从零开始）")
        target = safe_join(project, f"runtime/visual/{summary['id']}/frame-{meta['sha256']}.png")
        # Edge normally emits PNGs within the native limits. Preserve the exact archived bytes,
        # including the original checksum. Never describe a bounded derivative as an original.
        if (data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) <= MAX_NATIVE_BYTES
                and max(meta["width"], meta["height"]) <= NATIVE_EDGE):
            _atomic_write(target, data)
            images.append(dict(path=target.relative_to(project).as_posix(), **meta, mime="image/png",
                               label=label + ("。" if tag == "motion" else "，实机原图。")))
        else:
            with Image.open(io.BytesIO(data)) as source:
                images.append(save_native_image(storage, pid, source, target, label + "，转换后的实机帧。"))
        if len(images) >= MAX_REQUEST_IMAGES:
            break
    return images


def playtest_image(storage, pid, summary, *, autonomous=False):
    project = storage.project_dir(pid)
    folder = safe_join(project, "runtime/playtests/" + summary["id"])
    panels = playtest_panels(summary, autonomous=autonomous)
    sheet = _contact_sheet(folder, panels)
    target = safe_join(project, f"runtime/visual/{summary['id']}/playtest.png")
    label = (f"Web 试玩 {summary['device']} {summary['id']}，版本 {summary['revision'][:12]}。"
             "# 为从零开始的步骤号，BURST 为动作连拍（连续相同帧合并标时），FAIL 为失败现场。拼图仅供修改参考，不替代独立评审。")
    if panels[0][2] == "before input":
        label += "前两格为 GameMind 标出的操作前后原帧，余图按时间排列。先看主体和局面能否直接说明操作结果。"
    if any(tag == "reaction" for _, _, tag, _ in panels):
        label += "REACTION 是停止输入后、结算前的实机帧。对照连拍，看玩家能否辨认两种结果。"
    if any(tag == "contrast" for _, _, tag, _ in panels):
        label += "CONTRAST 是路线中另一个有状态断言的画面，请对照正常推进时的反馈。"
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
