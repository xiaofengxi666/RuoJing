"""One run-level decision for the native Web maker, its context and its acceptance checks."""
import re

from ..acceptance import normalize_contract
from .web_creation import SPECIALIZED

# Presentation only. The registry, route, user grants and verification ceiling still apply.
CORE_TOOLS = frozenset({
    "read_project", "read_file", "search_files", "edit_file", "write_file",
    "play_game", "ask_user", "update_execution_plan", "read_canvas", "use_skill",
    "mcp_list_tools", "mcp_call_tool",
})
CHECK_TOOLS = frozenset({"engine_validate", "engine_run", "review_playtest", "read_tool_output"})
LOCAL = re.compile(
    r"^(?:(?:请|帮我|麻烦|please)\s*)*(?:在(?:现有|当前|已有).{0,36}?)?(?:只需|仅需|只|仅)?"
    r"(?:(?P<verify>确认|验证)|把|将|改|修改|修复|修正|调整|优化|替换|新增|增加|添加|让|使|"
    r"fix\b|change\b|update\b|adjust\b|add\b|replace\b|rename\b)", re.I)
_QUOTED = r"[“「『\"‘']([^”」』\"’'\n]{1,80})[”」』\"’']"
_LABEL = re.compile(
    r"(按钮|文案|文字|标题).{0,40}?"
    rf"(?:{_QUOTED}\s*(?:改为|改成|换成|为)|改为|改成|换成)\s*{_QUOTED}")
DISPLAY = re.compile(r"文案|文字|措辞|标题|字号|字体|改名|按钮名|颜色|配色|对齐|间距|排版|布局|遮挡|溢出|"
                     r"按钮.{0,30}(?:改为|改成|换成|最小宽度|min-width)|\b(?:rename|label|text|title|colou?r|layout|spacing|font)\b", re.I)
BEHAVIOR = re.compile(r"玩法|计分|得分|重开|逻辑|(?<!屏)(?<!布局)(?<!样式)规则|交互|无法|失效|不能|点击|触控|操作|存档|暂停|关卡|移动(?!端)|跳跃|"
                      r"难度|数值|速度|倒计时|冷却|血量|碰撞|卡死|报错|崩溃|闪退|按键|手感|奖励|起跳|帧率|性能|双人|重新开始|"
                      r"\b(?:gameplay|logic|restart|score|click|touch|input|pause|jump)\b", re.I)
LAYOUT = re.compile(r"布局|遮挡|溢出|排版|裁切|适配|layout|overlap|overflow", re.I)
NO_PLAY = re.compile(r"(?:禁止|不要|无需|不许|不必|do not |don't ).{0,8}(?:运行|试玩|playtest|play_game|run\b)", re.I)
NON_GAME = re.compile(r"^(?:(?:请|先|只|仅|帮我)\s*)*(?:分析|评估|评审|解释|看一下|检查一下|讨论|建议|"
                      r"(?:改|修改|更新|编写|写|生成|补充|调整|新增)(?:一下)?\s*(?:项目|游戏)?\s*(?:文档|说明书|素材|贴图|图标|README))"
                      r"|^(?:不要改|不改代码|不修改)|仅讨论|仅分析|只读检查|(?:只|仅)(?:输出|生成)图片", re.I)


_PRESERVE = re.compile(
    r"(?:保留|(?:关键操作|操作|玩法|规则|逻辑)保持|保持(?=原|现有|既有|.{1,16}不变)|不改变|不要(?:更改|修改|改动?|删掉)|"
    r"不改|不修改|不影响|\b(?:preserve|keep)\b)[^。，,\n；;]*", re.I)
_BEHAVIORS = {
    "restart": r"重开|重新开始|再来一局|\brestart\b",
    "landing_jump": r"落地.{0,28}(?:起跳|跳跃|再跳)|(?:jump|跳).{0,24}(?:landing|落地)",
    "coop": r"(?:双人|两人|二人).{0,10}(?:合作|协作)|\b(?:two.player|2p)\s+co-?op\b",
    "performance": r"帧率|性能|帧时间|fps\b|frame ?rate",
    "victory_animation": r"(?:胜利|获胜|通关).{0,6}(?:动画|动效)|victory animation",
}


def _requirements(text):
    """Quoted copy and appended background do not define gameplay requirements."""
    text = re.split(r"\n\s*(?:固定验收规格|验收标准|项目背景|原有规则|原始需求)\s*[:：]", text, maxsplit=1)[0]
    text = re.sub(_QUOTED, "", text)
    return _PRESERVE.sub("", text), [m[0] for m in _PRESERVE.finditer(text)]


def _behaviors(text):
    return [key for key, pattern in _BEHAVIORS.items() if re.search(pattern, text, re.I)]


def local_request(prompt):
    return bool(LOCAL.search(prompt) and (DISPLAY.search(prompt) or _LABEL.search(prompt)
                                          or BEHAVIOR.search(prompt) or _behaviors(prompt)))


def select_plan(project, run, *, require_visual=False):
    """Keep custom harnesses, explicit specialist routes and read-only runs intact."""
    if (project["engine"] != "web" or run["mode"] != "agent" or run["runtime"] != "native"
            or run["harness_id"] != "default" or run.get("production_route") not in {"engine", "auto"}
            or run.get("computer_use") or run.get("character_stage") or run.get("purpose") == "verification"
            or run.get("workflow") == "custom" or run.get("tool_profile") or run.get("slot_repair")):
        return
    if run.get("agent_game_gate"):
        return dict(scope="game", devices=run["acceptance"]["web_coverage"]["devices"])
    prompt = run["prompt"].strip()
    stage = run.get("creation_stage")
    if project["dimension"] != "2d" or SPECIALIZED.search(prompt) or NO_PLAY.search(prompt) or NON_GAME.search(prompt):
        return
    targets = (run.get("iteration_feedback") or {}).get("next_change") or prompt
    objective, _ = _requirements(targets)
    if stage == "prototype":
        scope = "prototype"
    elif (stage == "refine" or run.get("iteration_feedback") or run.get("validation_brief")
          or local_request(prompt)):
        display = DISPLAY.search(objective) or _LABEL.search(targets)
        scope = "edit" if display and not (BEHAVIOR.search(objective) or _behaviors(objective)) else "iteration"
    else:
        return
    plan = _plan(scope, targets, require_visual)
    if "restart" in plan["goals"] and not re.search(r"手机|移动端|桌面|键盘|触控|触屏|双端|小屏|desktop|mobile", targets, re.I):
        devices = {b["scenario"]["device"] for b in run.get("project_baselines", ())
                   if any((s.get("expect") or {}).get("area") == "restart" for s in b["scenario"]["steps"])}
        if devices:
            plan["devices"] = sorted(devices)
    return plan


def _plan(scope, targets, require_visual):
    objective, constraints = _requirements(targets)
    preserved = "，".join(constraints)
    goals, preserve = _behaviors(objective), _behaviors(preserved)
    if re.search(r"玩法|核心操作|gameplay", preserved, re.I):
        preserve.append("gameplay")
    requested = objective + "，" + preserved
    # Keep the change on its requested device. A general "preserve desktop
    # layout" clause must not send a mobile-only edit for desktop review.
    # A named behavior such as "保留手机端重开" still needs its own device.
    device_text = "，".join([objective, *(s for s in constraints if _behaviors(s) or re.search(
        r"玩法|核心操作|gameplay", s, re.I))])
    mobile = re.search(r"手机|触屏|触控|移动端|小屏|mobile|touch", device_text, re.I)
    desktop = re.search(r"桌面|键盘|键鼠|方向键|desktop|keyboard", device_text, re.I)
    labels = list(_LABEL.finditer(targets))
    label = labels[-1] if labels and scope != "prototype" else None
    # A request to change one quoted label and leave everything else alone is
    # specific enough to check against the pre-run source snapshot.
    previous = label[2] if label else None
    exclusive = label and len(labels) == 1 and previous and re.search(r"(?:其他|其它|其余)(?:都)?(?:不变|别动|不动|保持不变|不要改)", targets)
    button = bool(label and label[1] == "按钮")
    both = mobile and desktop or "双端" in device_text or (button and not mobile and not desktop)
    devices = ["desktop", "mobile"] if both else ["mobile"] if mobile else ["desktop"]
    if button:
        goals.append("button")
    width = re.search(r"按钮.{0,8}(?:最小宽度|min-width)(?:从\s*\d+px)?[^\d，。]{0,8}(\d+)px", objective, re.I)
    if width:
        goals.append("button_width")
    if "victory_animation" in goals:
        require_visual = True
    plan = dict(scope=scope, devices=devices, require_visual=require_visual,
                goals=goals, preserve=preserve, constraints=[s[:160] for s in constraints],
                replace_only=previous if exclusive else "",
                area="restart" if scope == "iteration" and "restart" in goals else "",
                label=label[3] if label else "", button=button,
                review=bool(require_visual or scope != "edit" or LAYOUT.search(objective)))
    if button and previous:
        plan["old_label"] = previous
    if width:
        plan["min_width_px"] = int(width[1])
    if "restart" in goals + preserve:
        plan["from_ending"] = bool(re.search(r"结算|胜利|失败后|通关|终局|game over|victory", requested, re.I))
        plan["reset_moves"] = bool(re.search(r"步数|计步|moves\b", requested, re.I))
    if "小屏" in device_text:
        plan["max_width"] = 360
    if "performance" in goals + preserve:
        fps = re.search(r"(\d{1,3}(?:\.\d+)?)\s*(?:fps\b|帧(?!时间))", requested, re.I)
        plan["fps"] = float(fps[1]) if fps else None
        plan["physical_device"] = bool(re.search(r"低配|低端|真机|实机|low.end", requested, re.I))
    return plan


def revised_acceptance(run, revision):
    """Rebind a live handoff to its user turns, including changes on unchanged files."""
    turns = [item["text"] for item in run.get("steering", ())
             if item.get("status") != "withdrawn" and not item.get("synthetic") and item["seq"] <= revision]
    latest = "\n".join(turns)
    goal = f"{run['prompt'][:930]}\n补充要求（{revision}）\n{latest[-1000:]}"
    if run.get("agent_game_gate"):
        return {**run["acceptance"], "goal": goal}
    old = run["maker_plan"]
    extra, _ = _requirements(latest)
    scope = "iteration" if old["scope"] == "edit" and (BEHAVIOR.search(extra) or _behaviors(extra)) else old["scope"]
    targets = run["prompt"] + "\n" + latest
    plan = _plan(scope, targets, old["require_visual"])
    plan["devices"] = sorted(set(old["devices"]) | set(plan["devices"]))
    plan["area"] = plan["area"] or old.get("area", "")
    plan["review"] |= old["review"]
    # A request for another check does not grant permission to edit other files.
    if plan["replace_only"]:
        for clause in re.split(r"[，,。；;\n]", extra):
            directive = re.sub(r"^(?:(?:请|再|还|也|同时|另外|顺便|允许|可以)\s*)+", "", clause.strip())
            change = LOCAL.match(directive)
            if change and not change["verify"]:
                plan["replace_only"] = ""
                break
    run["maker_plan"] = plan
    return increment_contract(plan, goal)


def evidence_brief(plan):
    """Only the constraints that apply to this change enter the maker's context."""
    needs = set(plan.get("goals", ())) | set(plan.get("preserve", ()))
    if plan.get("area") == "restart":
        needs.add("restart")
    parts = []
    if plan.get("max_width"):
        parts.append(f"手机用 width={plan['max_width']} 的小屏实测。")
    if "button" in needs:
        parts.append("对改字后的按钮实际点击或触控，用断言核对结果。")
    if "button_width" in needs:
        parts.append(f"实拍时核对按钮的计算样式 min-width={plan['min_width_px']}px。")
    if "restart" in needs:
        parts.append(("进入结算后" if plan.get("from_ending") else "取得进度后")
                     + "实际重开，用 expect.area=restart 核对新局与重置值。")
    if "landing_jump" in needs:
        parts.append("同一 seed 用 at_ms 连续起跳，核对按下时 grounded 与离地变化，用 justLanded 或 frame=lastLandingFrame 证明落地时点。")
    if "coop" in needs:
        parts.append("用不同输入分别断言两位玩家的状态变化，再核对共同进度、通关和重开。")
    if "performance" in needs:
        parts.append("局内压力步骤标 purpose=peak，等待至少 60 帧，核对帧时间。模拟视口不能证明真机性能。")
    if "gameplay" in needs:
        parts.append("复测原有操作和进展。")
    if "victory_animation" in needs:
        parts.append("触发胜利时用 ending 断言、capture 和 burst 留下动画证据。")
    return "".join(parts)


def increment_contract(plan, prompt):
    interface = plan["scope"] == "edit"
    criteria = [
        dict(id="validate", method="engine_validate", description="工程校验通过", procedure="核对本版语法、导入和结构。"),
        dict(id="run", method="engine_run", description="启动检查通过", procedure="启动本版并核对运行错误。"),
        dict(id="target", method="playtest", description="核对本轮改动",
             procedure=("用截图核对界面与目标文字。" if interface else "用真实输入和断言核对受影响的行为并保留截图。")
                       + evidence_brief(plan)),
    ]
    if plan["require_visual"]:
        criteria.append(dict(id="visual", method="visual_review", description="独立视觉评审",
                             procedure="核对指定设备实拍与本轮界面要求。"))
    goal = prompt.strip()[:2000]
    return normalize_contract(dict(goal=goal if len(goal) >= 2 else "验证本轮改动", scope="increment", criteria=criteria,
                                   web_coverage=dict(devices=plan["devices"],
                                       areas=[plan.get("area") or ("layout" if interface else "controls")])),
                              "web")


def engine_guide(guide, scope):
    keep = {"## 结构", "## 通用要求"}
    if scope == "prototype":
        keep.add("## 2D（Canvas 2D）")
    sections = re.split(r"(?m)(?=^#{2,3} )", guide)
    if not keep.issubset(section.partition("\n")[0].strip() for section in sections):
        return guide
    focused = "".join(section for section in sections if section.partition("\n")[0].strip() in keep)
    if scope != "edit":
        focused += ("### 游戏状态观测\n可用 DOM 可见文字，或用同步只读 window.__ruojingInspect() 返回真实 phase 与"
                    "相关状态（JSON ≤8KB）。不得改变状态或添加测试捷径。异步加载期间设置 __ruojingReady=false，"
                    "就绪后置 true。实时操作可用相同 seed、递增 at_ms 和关键步骤 burst，核对 input_timing 与实拍。\n")
    return focused


def brief(plan):
    scope = plan["scope"]
    target = {
        "edit": "只改指定的界面或文案，保持其他内容和操作。核对改动后的画面或可见文字。",
        "iteration": "围绕本次目标定位现有实现，复测相关行为，保留未要求改变的规则。",
        "prototype": "只做能验证本轮问题的最小可玩循环。至少一次用 expect 证明输入后状态或可见文字发生变化。",
    }[scope]
    target += evidence_brief(plan)
    devices = "、".join(plan["devices"]) or "受影响的设备"
    return (target + "先查当前工程与相关文件版本。"
            f"修改后用 play_game 从 index.html 冷启动，检查{devices}。"
            + ("保留截图，涉及操作时用真实输入和 expect 核对结果。" if scope == "edit" else
               "用真实按键、点击或触控和 expect 断言操作后的实际结果，保留截图。")
            + "根据实测自主修改，再提交简短结果。系统核对本版工程和试玩证据，"
              "发现问题会交回本会话。需要其他能力时用 discover_tools 载入。")
