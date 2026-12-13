"""Summarize verified regression evidence without granting acceptance."""
from .acceptance import WebCoverage
from .acceptance_checks import check_playtest
from .playtesting import gameplay_checks, is_controlled_visual, scenario_key
from .visual import active_visual_issues


BRIEF_CHARS = 1100


def device_coverage(entries, device):
    chosen = [entry for entry in entries if entry["device"] == device]
    interactive = [entry for entry in chosen if not is_controlled_visual(entry)]
    areas = {check["area"] for entry in interactive for check in gameplay_checks(entry)
             if check["passed"] and check.get("operator") != "unchanged"}
    inputs = {action for entry in interactive for action in entry["input_actions"]}
    has_input = "touch" in inputs if device == "mobile" else bool(inputs.intersection({"key", "click"}))
    return areas, has_input, any(entry.get("visual_review") for entry in chosen)


def visual_criterion_passed(entries, device, identity):
    assessments = [item for entry in entries if entry["device"] == device
                   for item in (entry.get("visual_review") or {}).get("assessments", [])
                   if item["criterion_id"] == identity]
    return bool(assessments) and all(item["status"] == "passed" for item in assessments)


def _covered(entries, device, criterion):
    identity = criterion["id"]
    if criterion["method"] == "visual_review":
        return visual_criterion_passed(entries, device, identity) and not any(
            issue.get("severity") in {"blocker", "major"} for entry in entries if entry["device"] == device
            for issue in active_visual_issues(entry.get("visual_review")))
    if criterion.get("expect"):
        return check_playtest(criterion, [device], entries)[0] == "passed"
    checks = [check for entry in entries if entry["device"] == device and not is_controlled_visual(entry)
              for check in gameplay_checks(entry) if check.get("criterion_id") == identity]
    return bool(checks) and all(check["passed"] for check in checks)


def linked_criteria(state):
    catalog = state.get("canvas_catalog")
    impact = (catalog[1].get("impact") or {}) if catalog else {}
    return {check["criterion_id"] for check in impact.get("checks", []) if check.get("criterion_id")}


def canvas_qa_prompt(contract, criteria, entries):
    coverage = contract.get("web_coverage") or WebCoverage().model_dump()
    lines = ["# 画布关联项的试玩证据（不替代独立 QA）"]
    for criterion in criteria:
        missing = [device for device in coverage["devices"] if not _covered(entries, device, criterion)]
        detail = "待核实 " + "、".join(missing) if missing else "已覆盖清单要求的设备"
        lines.append(f"{criterion['id']}：{detail}")
    return "\n".join(lines)


def _items(values, limit):
    result = []
    for value in values:
        if len("、".join([*result, value])) > limit:
            return "、".join(result) + f"等（另{len(values) - len(result)}项，见清单）"
        result.append(value)
    return "、".join(result) or "无"


def _device_line(entries, device, areas, criteria, linked, visual_recheck):
    positive, has_input, reviewed = device_coverage(entries, device)
    facts = [(area, area in positive) for area in areas]
    facts.extend([("触屏" if device == "mobile" else "键鼠", has_input), ("截图评审", reviewed)])
    for criterion in criteria:
        label = "视觉:" if criterion["method"] == "visual_review" else "断言:"
        if criterion["id"] in linked:
            label = "画布关联" + label
        facts.append((label + criterion["id"], _covered(entries, device, criterion)))
    missing = [label for label, covered in facts if not covered]
    if visual_recheck:
        missing.insert(0, "原场景视觉复验")
    present = [label for label, covered in facts if covered]
    return f"{device}：待补 {_items(missing, 150)}；已覆盖 {_items(present, 120)}"


def regression_prompt(state, decisions):
    contract = state.get("acceptance") or {}
    coverage = contract.get("web_coverage") or WebCoverage().model_dump()
    linked = linked_criteria(state)
    criteria = [item for item in contract.get("criteria", []) if item["required"]
                and item["method"] in {"playtest", "visual_review"}]
    criteria.sort(key=lambda item: item["id"] not in linked)
    visual_ids = {item["id"] for item in criteria if item["method"] == "visual_review"}
    origins = [issue.get("origin", {}) for issue in active_visual_issues({"issues": state.get("visual_obligations", [])})]
    pending = {scenario_key(origin.get("scenario")) for origin in origins}
    visual_rechecks = {origin.get("device") for origin in origins}
    entries, rechecks, reusable = [], [], []
    for scenario, entry, source, reason in decisions:
        name = " ".join(scenario["name"].split())[:42]
        label = f"{scenario['device']} · {name}"
        if entry is None:
            rechecks.append(f"{label}：需重跑（{reason}）")
        elif not entry["ok"]:
            rechecks.append(f"{label}：本任务已失败，不会自动重试，须报告问题")
        else:
            review = entry.get("visual_review") or {}
            if (scenario_key(scenario) in pending or any(active_visual_issues(review))
                    or any(item["criterion_id"] in visual_ids and item["status"] != "passed"
                           for item in review.get("assessments", []))):
                visual_rechecks.add(scenario["device"])
                entries.append({**entry, "visual_review": None})
                rechecks.append(f"{label}：须按原场景复验视觉问题，不能沿用视觉结论")
            else:
                entries.append(entry)
                origin = "本任务" if source == "current_task" else "先前任务"
                reusable.append(f"{label}：可复用{origin}的试玩" + ("和截图评审" if review else "（未评图）"))
    lines = ["# 自动回归预检（不是验收结论）",
             "report_experience(passed=true) 会重新校验证据，失效场景自动重跑。evidence_ids 只填本任务记录，可空。"
             "已覆盖的操作和评审无需重复；缺项按清单补测，历史截图需补评时在本任务重拍再 review_playtest。"
             "未结视觉问题仍须逐项复验。仅新开页面计入 12 次预算。"]
    lines.extend(_device_line(entries, device, coverage["areas"], criteria, linked, device in visual_rechecks)
                 for device in coverage["devices"])
    remaining = len(state["regression_scenarios"])
    for row in [*rechecks, *reusable]:
        if len("\n".join([*lines, row])) > BRIEF_CHARS - 50:
            break
        lines.append(row)
        remaining -= 1
    if remaining:
        lines.append(f"另有 {remaining} 个场景未展开，不能推定通过，提交时仍全部核验。")
    return "\n".join(lines)
