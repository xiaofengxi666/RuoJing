"""Checks for final-revision production evidence on complete Web games."""
import re
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .engines.web_markers import unfinished_parts
from .game_tuning import FILE as TUNING_FILE, parse_tuning
from .playtesting import DEVICE_INPUTS, is_controlled_visual, long_task_issue, scenario_key
from .production_audio import AUDIO_STEPS, _audio_route_issue, _nonzero, confirmed_change
from .preview import ordinary_file

DESIGN = "game-design.json"
ASSETS = "game-assets.json"
SUPPORT = "vendor/ruojing-production.js"
Id = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
Text = Annotated[str, Field(min_length=3, max_length=400)]
TYPES = ("image", "music", "sfx")
GAMEPLAY_PURPOSES = {"core", "peak", "climax"}
RUBRIC = {
    "readability": "开场能看出目标、第一步怎么做和关键规则；密集玩法中主体、目标、危险与提示仍能分清",
    "coherence": "同镜头角色、场景、UI 和可见特效的线条、材质、视角和光色协调，允许有意的可读性对比",
    "feedback": "画面能辨认核心输入的开始、结果及成功和失败差别",
    "layout": "最拥挤场景的 HUD 文字完整，手机关键控件清楚",
    "assets": "关键角色及主要场景可在玩法中完整辨认，没有临时纯色方块、临时文字或缺图标等占位",
}


def review_rubric(device):
    """Each review only receives screenshots from one viewport."""
    layout = ("手机最拥挤场景的 HUD 文字完整，关键触控目标可辨、无遮挡，长对白断行自然" if device == "mobile"
              else "桌面最拥挤场景的 HUD 文字完整，关键提示、控件与结算主次分明，"
                   "在宽屏和复杂背景上仍然可辨、无遮挡。不要根据缩略图猜字号")
    return {**RUBRIC, "layout": layout}


GATE_LABELS = {
    "scaffold": "无脚手架或未完成标记", "input": "首个有效输入一秒内响应",
    "mobile_hud": "手机峰值画面 HUD 完整", "touch_targets": "核心触控热区至少 44×44",
    "audio": "背景音乐与事件音及统一静音", "feedback": "核心动作有三路实测反馈",
    "visual": "实机视觉量表至少 8/10 且无零分", "design": "设计契约、失败断言及高潮",
    "tuning": "有效的玩法参数契约", "assets": "必需素材在玩法画面出现",
    "performance": "有效的双端性能采样",
}


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Failure(ContractModel):
    description: Text
    check_id: Id


class GameDesign(ContractModel):
    version: Literal[1]
    genre_signal: Text
    core_fun: Text
    outcome: Text
    signature: Text
    climax: Text
    climax_label: str = Field(min_length=2, max_length=120)
    failure_conditions: list[Failure] = Field(min_length=3, max_length=5)
    tuning_ids: list[Id] = Field(min_length=4, max_length=6)

    @model_validator(mode="after")
    def unique_refs(self):
        if len(self.tuning_ids) != len(set(self.tuning_ids)) or len(self.failure_conditions) != len(
                {item.check_id for item in self.failure_conditions}):
            raise ValueError("每项失败条件和调参杠杆都需使用唯一 ID")
        return self


class AssetSlot(ContractModel):
    id: Id
    priority: Literal["P0", "P1", "P2"]
    kind: Literal["image", "model"]
    path: str = Field(min_length=1, max_length=240)
    source: Literal["library", "generated", "provided", "original", "procedural"]
    license: Text
    check_id: Id | None = None
    gameplay_label: str | None = Field(default=None, min_length=2, max_length=120)

    @model_validator(mode="after")
    def require_evidence_reference(self):
        if self.priority == "P0" and self.check_id is None and self.gameplay_label is None:
            raise ValueError("P0 素材需要关联局内断言 ID")
        return self


class AssetManifest(ContractModel):
    version: Literal[1]
    slots: list[AssetSlot] = Field(min_length=1, max_length=24)
    fallbacks: dict[Literal["image", "music", "sfx"], Text] = Field(default_factory=dict)

    @model_validator(mode="after")
    def unique_slots(self):
        if len(self.slots) != len({slot.id for slot in self.slots}) or not any(s.priority == "P0" for s in self.slots):
            raise ValueError("素材槽必须有唯一 ID 及至少一项 P0")
        return self


def data_file(root, name, limit):
    path = ordinary_file(root.resolve(), name)
    if path.stat().st_size > limit:
        raise ValueError(f"{name} 超出长度限制")
    return path.read_bytes()


def validate_style(data):
    style = data.decode("utf-8").strip()
    if len(data) > 1024 or re.search(r"[\u3400-\u9fff]", style) or len(re.findall(r"[A-Za-z]+", style)) < 5:
        raise ValueError("STYLE.md 需要 1024 字节以内的一段英文风格描述（至少五个英文词）")


def player_lessons_prompt(lessons):
    """Include only the short aggregates selected for this game at run creation."""
    return "匿名试玩经验仅供同类机制参考。以用户要求为准，本作仍须实测，以下统计不计入验收。\n" + "\n".join(lessons[:2])


def production_prompt(policy):
    gates = policy["gates"]
    probe = policy.get("decision_probe")
    lines = ["# 本轮完整 Web 成品的机器验收", "必过项：" + "、".join(GATE_LABELS[g] for g in gates) + "。",
             "用 save_production_contract 分批或一次保存所需契约。参数和断言 ID 用 run_speed 这样的蛇形名（^[a-z][a-z0-9_]{0,39}$）。",
             "用 vendor/ruojing-bootstrap.js 加载实时调参。按需使用 ruojing-juice.js、ruojing-synth.js 及 ruojing-ui.js。",
             "新手引导：第一次需要玩家做决定前，用画面或短句说清目标、第一步怎么做、会发生什么。"
             "难懂的规则给一次可跳过的安全试手，出错提示如何恢复，局内可复看规则且不丢进度。"
             "双端从冷启动按可见提示试一次，核对首个动作前后画面与状态；已知解法通关不等于新手看得懂。"]
    if lessons := policy.get("player_lessons"):
        lines.append(player_lessons_prompt(lessons))
    if routes := policy.get("choice_routes"):
        lines.append("首个可玩选择实现时立即写 quality-routes.json。顶层为 desktop、mobile，每端 A、B 各填 play_game.steps 数组或含 steps、可选 audio_check 的对象。"
                     f"可先完成任一端。运行时用 seed={routes['seed']} 按额度成对试玩，收尾只补测当前版本缺失或损坏的路线。"
                     f"用真实输入分叉，在 choice-result 截图并断言 {routes.get('metric') or '同一玩法状态字段'}。"
                     "最终四条路线各自覆盖 start、controls、progress、ending、restart。手动重放相同步骤时沿用保存路线的"
                     "名称和默认种子，复用当前版本的报告进行视觉评审。")
        if routes.get("wait_turn"):
            lines.append("同一设备从开局到 choice-result，除 A 多一个 wait-turn 外，两路的按键或触控目标、hold、duration_ms 都要一致。"
                         "动画长短不等于按住时长，不要按滑行距离分别设时长。")
            lines.append("设计取舍：动手前让玩家看出等待会改变什么。安排一个等待能省步或多取物的局面，再让立即行动在另一处有利。"
                         "保留首次对照，另按相同回合数试连续行动；若能追平等待的收益，不要把首次落点不同当成等待的优势。")
    elif probe and probe.get("level_transfer"):
        lines.append("玩法研究建议（不计验收）：" + probe["focus"] + "。让同一规则在新地形或时机下有不同用途，不靠加按钮或堆数值。"
                     "若有独立换关操作和共同目标，play_game 用 seed=123，start 断言 phase=playing；每次达标用 progress 等值断言"
                     "（如 remaining=0），紧接着在进入下一关的按键或点击上用 progress 断言 level/stage/panel/round/wave 递增一，"
                     "此时目标重置。末关 ending 断言 phase=won，保留可读的目标值。开局、换关、结局截图。"
                     "运行时保留换关前缀，除末关照搬与无输入对照，还会逐关连续照搬首关操作，最多另用三页。合理复用不是缺陷。"
                     "若照搬能连过且你改了后续关，沿用设备、种子、首关和换关输入，先实测新版解法通关，额度允许时自动复验旧走法一次。"
                     "自动切关或无共同目标时不必改玩法适配；明确标 choice、choice-result 仍优先研究单次选择。")
    elif probe:
        lines.append("玩法研究建议（不计验收）：" + probe["focus"] + "。先在设计中写玩家能看见的信号、两种行动、可观察后果和要保留的玩法。"
                     "首轮 play_game 用 seed=123。整局若从 start 断言 phase=playing 到 ending 断言 phase=won，且有两种不同输入，"
                     "不标分岔可自动对照作者通关、随机乱序和挂机。只研究一次选择则标 label=choice（主动等待一回合用 wait-turn）。"
                     "在后果出现步骤标 choice-result，capture=true 并用 expect.source=state 断言一个有意义的字段。"
                     "若选择和结果在同一步，用 purpose=core、label=choice-result。可选在 quality-routes.json 写同端 A/B 步骤数组，"
                     "两路在 choice-result 截图并断言同一字段，一路与首轮输入相同。运行时会另试最多两条路线，不替代正式双端试玩。"
                     "若同值反例违背设计，先只改一处玩法规则，保留原操作和断言，按原路和反例的实测结果收尾。"
                     "需要调平衡时可对同一 evidence_id 调用 probe_game_decision，传 tuning={id,value} 只比较副本，不自动采纳。")
    if policy.get("strategy_search"):
        lines.append("只对回合制取舍：在带种子的通关路线（双路线用 A）标 label=choice（主动等待标 wait-turn），"
                     "在 label=choice-result 和 expect.area=ending 处断言并截图。若决定当步生效，直接用 purpose=core、"
                     "label=choice-result。公开真实的 phase、turn 和已有的 score、collected 或累计漏过数 breaches 等。"
                     "系统会用后续真实操作替换决定并走到结局；若同回合能追平本应独有的收益，优先调整一处关卡机制，"
                     "保留两路输入和断言，不要为探查硬加计分或封死合理多解。")
    if policy.get("difficulty_probe"):
        lines.append("仅对需要难度调校的确定性规则游戏：让页面共用 src/rules.js 和 src/rules.json，"
                     "在 playtests/bots.js 实现 novice、casual、skilled 三种决策和统一胜负判定。"
                     "最后写 playtests/balance.json 的目标与 difficulty，运行时按两组种子检验一次单参数调整。"
                     "若要进化短关卡，可改用 difficulty.evolution，为同一配置项声明可交换布局和已有机制，见 Web 指南。"
                     "不暗改局中难度，不替代双端试玩；普通项目不用另造模拟器。")
    if policy.get("playtest_polish"):
        lines.append("检查 polish.rhythm 指出的无变化、往返或重复片段，保留有意练习。Canvas 可用 juice.impact(x,y,{tier:'tap'|'hit'|'finish',color})"
                     "即时标出作用点并自动削弱连击。仅需顿帧时传 pausePose:true，用 consumeDt 只推进表现，别冻结输入或规则时钟。")
        lines.append("制作打磨（非验收）：让玩家先安全读懂信号，再作取舍，换个局面验证是否学会，不必硬拆三关。"
                     "让题材参与规则：用独特的轮廓、姿态或材质变化表达可利用的时机，不只换色或靠 HUD 解释。"
                     "同镜头用一个角色或场景锚定透视、轮廓和光线。play_game 固定种子，核心输入断言玩法字段，动作前后截图。"
                     "只改表现时复用原步骤和断言。polish 对照本任务首个可比版本；matched 仅指 phase 与所测字段相符，"
                     "成对数值按旧→新排列，非趣味或审美评分。预算充足时只改最影响理解的一处，再按原路线复验；临近收尾优先交付。")
    if "design" in gates:
        body = "PLAN.md" if policy.get("mode", "agent") == "agent" else "GDD.md"
        source = "保存的 A 路线" if routes else "试玩"
        lines.append(f"设计正文写入 {body}。失败条件绑定 expect.check_id 或只读自测。{source}的 climax 步骤须截图并断言，label 与设计契约的 climax_label 完全相同。")
    if "assets" in gates:
        available = "、".join(k for k in TYPES if policy["capabilities"].get(k)) or "无"
        lines.append(f"已配置生成能力：{available}。先找授权素材，导入后保存英文画风及素材清单。"
                     "槽位 kind 只能是 image 或 model。P0 的 check_id 必须与素材可见的同一步断言匹配，"
                     "该步标 purpose=core/peak/climax 并截图；仅有 choice-result 标签不算。")
    lines.append("play_game 用 1440×900 桌面和 390×844 手机真实操作，核心输入标 core 并附状态断言。")
    if "mobile_hud" in gates:
        lines.append("用 data-rj-hud、data-rj-touch 标记可见 HUD 和触控目标，在 peak 步骤验证。手机关键数值、状态和操作文字建议 ≥16px，辅助标签（small 或 data-rj-aux）≥14px；长数字预留空间、分行，不缩字或隐藏信息。")
    if "feedback" in gates:
        lines.append("在核心动作开 burst=true 连拍，在 climax 截图并断言。")
    if policy["silent"]:
        lines.append("用户要求静音，用画面反馈。")
    elif "audio" in gates:
        lines.append("音乐与事件音共用 [data-rj-mute] 或 #mute 按钮，试玩会自动复测有效的 core 输入。限次动作在 audio_check.rearm_steps 填回位操作。")
    if "visual" in gates:
        lines.append("双端 review_playtest 评审可读性、风格、反馈、布局和素材。")
        if routes:
            lines.append("首轮双端 A 在分叉后若可安全试错，用一次真实受阻操作（如撞岸）接成功恢复，二者截图并断言。"
                         "受阻用 expect.area=feedback、source=state、operator=unchanged 检查未变的玩法字段，"
                         "恢复用正向断言；保留 core/peak/climax 局内帧。不要用禁用控件或假失败。"
                         "最终四路由系统补验并复用本版局内帧送审，低分须先改游戏再复验。")
        if policy.get("playtest_polish"):
            lines.append("结合 art_rubric 的构图、材质、光影、空间层次、视觉完成度及 art_gap 对照建议，优先改局内画面。"
                         "打磨后复评同一组局内帧。art_direction 只建议同路线的表现取舍，若状态改变、分项倒退或不可比，先查原因。")
    lines.append("收尾用 check_production_quality 定位失败项，在最终版本复测。")
    return "\n".join(lines)


def _within(target, width, height):
    return (target["x"] >= -1 and target["y"] >= -1 and target["x"] + target["width"] <= width + 1
            and target["y"] + target["height"] <= height + 1)


def _audio_issues(devices):
    issues = {}
    for device, reports in devices.items():
        if not reports:
            issues[device] = dict(stage="route", reason="missing_report", next_action="replay",
                                  detail="缺少当前版本的有效试玩报告，重放包含静音和恢复操作的路线。")
            continue
        candidates = []
        for report in reports:
            trial = report.get("audio_trial")
            if trial is None:
                issue = report.get("audio_check_skipped") or _audio_route_issue(report["steps"])
            else:
                issue = trial.get("issue") or _audio_route_issue(trial["steps"])
            if issue is None:
                break
            candidates.append(dict(issue, report=report.get("report_url")))
        else:
            # Choose a single report. Evidence from separate sessions cannot form one mute cycle.
            issues[device] = max(candidates, key=lambda item: (list(AUDIO_STEPS).index(item["stage"]),
                item["next_action"] == "inspect_audio", "step_index" in item))
    return issues


def _checked_actions(record):
    for step in record.get("steps", []):
        check = step.get("check", {})
        if (confirmed_change(check)
                and step["action"]["action"] in {"click", "touch", "key"} and not step.get("blocked_input")):
            yield step


def captured_input(report):
    """A real device input, changed observation and screenshot must refer to the same step."""
    frames = {frame["step_index"] for frame in report["screenshots"] if not frame.get("sequence")}
    inputs = DEVICE_INPUTS[report["device"]]
    return next((step for step in _checked_actions(report)
                 if step["action"]["action"] in inputs and step["index"] in frames
                 and step["check"]["area"] in {"controls", "progress"}), None)


def action_feedback(report):
    burst = report.get("burst") or {}
    changes = burst.get("changed_pixel_fractions")
    index = burst.get("step_index")
    if not changes or type(index) is not int or not 0 <= index < len(report.get("steps", [])):
        return None
    step = report["steps"][index]
    if step["action"].get("purpose") != "core" or step.get("blocked_input"):
        return None
    checked = any(action["index"] == index for action in _checked_actions(report))
    runtime = step.get("runtime") or {}
    response = runtime.get("response_ms")
    previous = report["steps"][index - 1].get("observation", {}) if index else report.get("initial", {})
    text = step.get("text_changed", step.get("observation", {}).get("text") != previous.get("text"))
    sound = _nonzero(runtime.get("audio_peak", {}), "sfx")
    if not checked:
        advice = "先确认操作生效并断言玩法状态变化，不要用动效掩盖无效输入。"
    elif max(changes) < .001:
        advice = "连拍与操作前几乎相同。核对主体落点、受力或奖励是否可见；短特效可用录制复核。"
    elif not (text or sound):
        advice = "未测到事件音或文字变化。为该动作补可读结果提示，静音时也应能辨认。"
    elif min(changes) >= .8:
        advice = "每帧都大范围变化，检查全屏闪光或镜头运动是否遮住目标，场景切换除外。"
    else:
        advice = "对照动作前和连拍，检查玩家能否看清原因与结果。"
    return dict(step=index, response_ms=response, changed_pixel_fractions=changes, advice=advice)


def _asset_frame_matches(slot, report, frame):
    if frame.get("blank_canvas", True) or slot.path not in frame.get("runtime", {}).get("assets", []):
        return False
    if slot.check_id is None:
        return frame["label"] == slot.gameplay_label
    check = report["steps"][frame["step_index"]].get("check") or {}
    return check.get("passed") and check.get("check_id") == slot.check_id


def _step_frames(report):
    steps = report.get("steps", [])
    for frame in report.get("screenshots", []):
        index = frame.get("step_index")
        if not frame.get("sequence") and type(index) is int and 0 <= index < len(steps):
            yield steps[index], frame


def gameplay_frames(report):
    for step, frame in _step_frames(report):
        if step["action"].get("purpose") in GAMEPLAY_PURPOSES:
            yield frame


def feedback_frames(report):
    """Find a photographed input with unchanged state followed by an observed successful action."""
    inputs = DEVICE_INPUTS.get(report.get("device"), ())
    frames = {frame["step_index"]: frame["file"] for _, frame in _step_frames(report)}
    for step in _checked_actions(report):
        index = step.get("index")
        if (type(index) is not int or index < 1 or index not in frames or index - 1 not in frames
                or step["action"].get("action") not in inputs or step["action"].get("allow_blocked")
                or step["check"].get("source") != "state" or step["check"].get("actual") is None
                or step["check"].get("area") not in {"controls", "progress", "ending"}):
            continue
        attempt = report["steps"][index - 1]
        check = attempt.get("check") or {}
        if (attempt["action"].get("action") in inputs and not attempt.get("blocked_input")
                and not attempt["action"].get("allow_blocked") and check.get("passed") and check.get("source") == "state"
                and check.get("area") in {"controls", "progress", "feedback"} and check.get("previous") is not None
                and type(check["previous"]) is type(check.get("actual")) and check["previous"] == check["actual"]):
            return frames[index - 1], frames[index]


def gameplay_rubric(report):
    review = report.get("visual_review") or {}
    rubric = review.get("production_rubric") or {}
    if set(rubric) != set(RUBRIC):
        return None
    reviewed = set(review.get("rubric_frames", [item["file"] for item in review.get("frames", [])]))
    if any(not isinstance(item, dict) or item.get("frame") not in reviewed or "score" not in item
           or item["score"] is not None and (type(item["score"]) is not int or not 0 <= item["score"] <= 2)
           for item in rubric.values()):
        return None
    return rubric if any(frame["file"] in reviewed for frame in gameplay_frames(report)) else None


def device_rubrics(reports):
    """Keep one actual rubric per device, never let a later high score hide a confirmed failure."""
    scores, priorities = {}, {}
    for report in reports:
        device = report.get("device")
        if device not in ("desktop", "mobile") or not report.get("ok") or not (rubric := gameplay_rubric(report)):
            continue
        values = [rubric[key]["score"] for key in RUBRIC]
        priority = (0 not in values, None in values, sum(value or 0 for value in values))
        if device not in priorities or priority < priorities[device]:
            scores[device], priorities[device] = rubric, priority
    return scores


def saved_climax_hint(root, routes):
    labels = {step.label for name, route in routes.items() if name.endswith("-A")
              for step in route.steps if step.purpose == "climax"}
    if not labels:
        return ""
    try:
        expected = GameDesign.model_validate_json(data_file(root, DESIGN, 32_768)).climax_label
    except (OSError, ValueError):
        return ""
    if expected in labels:
        return ""
    actual = "、".join(sorted(labels)[:4])
    return (f"当前 A 路线的 climax 标签为 {actual}，{DESIGN} 的 climax_label 为 {expected}。"
            "请核对两者是否描述同一事件，对齐后复测保存的 A 路线，另录试玩不能替代。")


def saved_asset_hint(root, routes):
    try:
        manifest = AssetManifest.model_validate_json(data_file(root, ASSETS, 32_768))
    except (OSError, ValueError):
        return ""
    steps = [step for name, route in routes.items() if name.endswith("-A") for step in route.steps]
    for slot in manifest.slots:
        if slot.priority != "P0":
            continue
        if slot.check_id is not None:
            matches = [step for step in steps if step.expect and step.expect.check_id == slot.check_id]
        else:
            matches = [step for step in steps if step.label == slot.gameplay_label]
        if matches and not any(step.purpose in GAMEPLAY_PURPOSES for step in matches):
            return (f"P0 素材 {slot.id} 绑定的 A 路线步骤「{matches[0].label}」没有局内标记。"
                    "请在实际可见且断言匹配的同一步标 purpose=core/peak/climax 并截图，不要只标相邻步骤。")
    return ""


def _climax_issue(root, requirement, expected, frames):
    primary = None
    if requirement:
        from .quality_routes import route_specs

        try:
            routes = route_specs(root, requirement, requirement["seed"], allow_partial=True)
        except (OSError, ValueError) as error:
            return f"无法核对保存的 A 路线高潮截图 {expected}：{str(error)[:360]}"
        primary = {scenario_key(route.model_dump()) for name, route in routes.items() if name.endswith("-A")}
    observed = set()
    for report, frame in frames:
        step = report["steps"][frame["step_index"]]
        if step["action"].get("purpose") != "climax":
            continue
        if primary is not None and scenario_key(report.get("scenario")) not in primary:
            continue
        observed.add(frame["label"])
        if frame["label"] == expected and (step.get("check") or {}).get("passed"):
            return ""
    source = "quality-routes.json 的 A 路线" if requirement else ""
    detail = f"{source}缺少带局内断言的高潮截图：{expected}"
    if observed:
        detail += "；实测 climax 标签：" + "、".join(sorted(observed)[:4]) + "。请核对标签和该步断言后复测"
    return detail


def production_results(root: Path, policy, reports, revision, *, design_reports=()):
    """Use trusted browser reports. Extra design reports supply assertions for alternate player choices."""
    def in_game(report):
        return not is_controlled_visual(report) and report.get("entry") == "index.html" and not report.get("standalone")

    def playable(report):
        return report["ok"] and in_game(report)

    used = [report for report in reports if playable(report)]
    devices = {device: [r for r in used if r["device"] == device] for device in ("desktop", "mobile")}
    steps = [step for report in used for step in report.get("steps", [])]
    frames = [(report, frame) for report in used for frame in gameplay_frames(report)]
    mobile = [r for r in devices["mobile"] if r.get("capture_environment", {}).get("width") == 390
              and r.get("capture_environment", {}).get("height") == 844]
    failures, rows = {}, []

    def record(gate, result, detail, *, missing=False, evidence=(), **fields):
        if gate in policy["gates"]:
            rows.append(dict(id="production_" + gate, method="source_review", required=True, revision=revision,
                description=GATE_LABELS[gate], status="passed" if result else ("unverified" if missing else "failed"),
                detail=GATE_LABELS[gate] if result else detail, evidence=list(dict.fromkeys(evidence)), **fields))

    issues = unfinished_parts(root)
    entry = root / "src/main.js"
    index = root / "index.html"
    if policy.get("autonomous") and not index.is_file():
        issues.append("缺少游戏入口 index.html")
    elif entry.is_file() and (not policy.get("autonomous") or
                              "src/main.js" in index.read_text("utf-8", errors="replace")):
        if "基础交互示例 · 提交创意后由专家制作完整游戏" in entry.read_text("utf-8", errors="replace"):
            issues.append("src/main.js 仍有基础交互脚手架")
    record("scaffold", not issues, "；".join(issues), evidence=["index.html"])

    timings = {}
    for device, items in devices.items():
        for report in items:
            checked = (captured_input(report) if policy.get("autonomous") else
                       next((step for step in _checked_actions(report)
                             if step["check"]["area"] in {"controls", "progress"}), None))
            ms = (checked.get("runtime") or {}).get("response_ms") if checked else None
            if ms is not None:
                timings[device] = max(ms, timings.get(device, ms))
    urls = [report["report_url"] for report in used if report.get("report_url")]
    if policy.get("autonomous"):
        slow = [f"{device} 实测输入响应 {ms:.0f}ms，超过 1 秒" for device, ms in timings.items() if ms > 1000]
        missing = [device for device in devices if device not in timings]
        detail = "；".join(slow) or ("、".join(missing) + " 缺少同一步有效输入、状态变化、响应时间和截图")
        record("input", not (slow or missing), detail, missing=not slow, evidence=urls, milliseconds=timings)
        return rows
    record("input", len(timings) == 2 and max(timings.values()) <= 1000,
           "缺少双端有效输入响应，或实测超过 1 秒", missing=len(timings) != 2, evidence=urls, milliseconds=timings)

    peaks = [step["observation"] for r in mobile for step in r["steps"] if step["action"].get("purpose") == "peak"]
    hud = [[item for item in observation["hud"] if item["visible"]] for observation in peaks]
    hud_pass = bool(hud) and all(items and observation["viewport"] == {"width": 390, "height": 844} and not observation["overflow"] and
                                 all(_within(item, 390, 844) and not item["clipped"] for item in items)
                                 for items, observation in zip(hud, peaks))
    record("mobile_hud", hud_pass, "缺少 390×844 的峰值 HUD 证据，或出现裁切和溢出", missing=not peaks, evidence=urls,
           mobile_type=[item["mobile_type"] for item in peaks if "mobile_type" in item][:4])

    touches = [(step.get("runtime") or {}).get("target") for r in mobile for step in _checked_actions(r)
               if step["action"]["action"] == "touch" and step["action"].get("purpose") == "core"]
    record("touch_targets", bool(touches) and all(target and _within(target, 390, 844)
           and min(target["width"], target["height"]) >= 44 for target in touches),
           "手机核心动作触区不足 44×44，或缺少实际触控目标", missing=not touches, evidence=urls)

    if "audio" in policy["gates"]:
        audio_issues = {} if policy["silent"] else _audio_issues(devices)
        device_names = {"desktop": "桌面", "mobile": "手机"}
        detail = " ".join(f"{device_names[device]}试玩中，{issue['detail']}" for device, issue in audio_issues.items())
        record("audio", not audio_issues, detail, evidence=urls, **({"device_issues": audio_issues} if audio_issues else {}))

    if "visual" in policy["gates"]:
        scores = device_rubrics(used)
        visual_issues, missing_scores = [], False
        for device in devices:
            if not (rubric := scores.get(device)):
                missing_scores = True
                visual_issues.append(f"{device} 缺少当前版本的局内视觉量表")
                continue
            if unknown := [key for key in RUBRIC if rubric[key]["score"] is None]:
                missing_scores = True
                visual_issues.append(f"{device} 视觉证据不足：{'、'.join(unknown)}")
                continue
            total = sum(item["score"] for item in rubric.values())
            weakest = min(RUBRIC, key=lambda key: rubric[key]["score"])
            item = rubric[weakest]
            if total < 8 or item["score"] == 0:
                visual_issues.append(f"{device} 视觉 {total}/10（须至少 8 分且无零分），"
                                     f"请先核对 {item['frame']} 的 {weakest}（{item['score']}/2）：{RUBRIC[weakest]}")
        if policy.get("game_mind") and any(rubric["feedback"]["score"] is None for rubric in scores.values()):
            visual_issues.append(
                "先核对缺失的反馈画面。非定时 playthrough.json 可在已有的误选或受阻步骤加 capture=true"
                "（start 和 ending 之间一个有状态断言的普通步骤）。若路线只走成功分支，按游戏规则补试另一种结果，"
                "保留原通关与重开。手动 play_game 补拍时，同一次试玩要有 purpose=core 的有效输入、"
                "玩法变化断言和截图，并拍到不同结果。已有实拍能看清时无需改玩法，勿重复送审同一批图。")
        record("visual", not visual_issues, "；".join(visual_issues), missing=missing_scores, evidence=urls, scores=scores)

    if "feedback" in policy["gates"]:
        def signals(report):
            for step in _checked_actions(report):
                action = step["action"]
                index = step["index"]
                burst = report.get("burst", {})
                if (action.get("purpose") != "core" or burst.get("step_index") != index
                        or burst.get("changed_pixel_fraction", 0) < .001):
                    continue
                actual = step.get("observation", {}).get("text")
                before = report["steps"][index - 1].get("observation", {}) if index else report.get("initial", {})
                sound = _nonzero((step.get("runtime") or {}).get("audio_peak", {}), "sfx")
                if (sound or step.get("text_changed", actual != before.get("text"))) and any(
                        r is report and frame["step_index"] == index and not frame["blank_canvas"] for r, frame in frames):
                    return True
            return False
        record("feedback", all(any(signals(r) for r in items) for items in devices.values()),
               "双端各须用同一次局内操作记录状态变化、连拍中的画面变化以及事件音或独立文字反馈", evidence=urls)

    tuning = design = manifest = None
    for gate, name, read in (
            ("tuning", TUNING_FILE, parse_tuning),
            ("design", DESIGN, GameDesign.model_validate_json),
            ("assets", ASSETS, AssetManifest.model_validate_json)):
        if gate in policy["gates"]:
            try:
                result = read(data_file(root, name, 32_768))
                if gate == "tuning":
                    tuning = result
                elif gate == "design":
                    design = result
                else:
                    manifest = result
            except (ValueError, OSError) as error:
                failures[gate] = f"{name} 无效：{str(error)[:360]}"
    record("tuning", tuning is not None, failures.get("tuning", ""), evidence=[TUNING_FILE])

    design_evidence = used + [r for r in design_reports if r.get("revision") == revision and playable(r)]
    checked = {check.get("check_id") or (check["label"] if check.get("source") == "self_test" else None)
               for report in design_evidence for check in report["checks"] if check["passed"]}
    if design:
        body = "PLAN.md" if policy["mode"] == "agent" else "GDD.md"
        missing_ids = {item.check_id for item in design.failure_conditions} - checked
        unknown = set(design.tuning_ids) - {item.id for item in tuning.parameters} if tuning else set(design.tuning_ids)
        detail = []
        if not (root / body).is_file() or not (root / body).stat().st_size:
            detail.append(f"缺少设计正文 {body}")
        if missing_ids or unknown:
            detail.append("未绑定断言或参数：" + "、".join(sorted(missing_ids | unknown)))
        if issue := _climax_issue(root, policy.get("choice_routes"), design.climax_label, frames):
            detail.append(issue)
        if detail:
            failures["design"] = "；".join(detail)
    record("design", "design" not in failures, failures.get("design", ""),
           evidence=[DESIGN, *(report["report_url"] for report in design_evidence if report.get("report_url"))])

    coverage, slot_issues = {}, {}
    if manifest:
        asset_errors = []
        try:
            validate_style(data_file(root, "STYLE.md", 1024))
        except (OSError, ValueError) as error:
            asset_errors.append(f"STYLE.md 无效：{error}")
        for kind in TYPES:
            if not policy["capabilities"].get(kind) and not (policy["silent"] and kind != "image") and kind not in manifest.fallbacks:
                asset_errors.append(f"缺少 {kind} 服务降级原因")
        for slot in manifest.slots:
            if slot.priority == "P0":
                coverage[slot.id] = []
            try:
                path = ordinary_file(root.resolve(), slot.path)
                if not path.stat().st_size:
                    raise ValueError("素材文件为空")
                if slot.priority == "P0":
                    coverage[slot.id] = [frame.get("url", frame["file"]) for report, frame in frames
                                         if _asset_frame_matches(slot, report, frame)]
            except (ValueError, OSError) as error:
                asset_errors.append(f"{slot.id} 素材无效：{error}")
        if missing := [item for item, seen in coverage.items() if not seen]:
            asset_errors.append("局内标记帧未检测到 P0 素材：" + "、".join(missing))
            for slot in manifest.slots:
                if slot.id not in missing:
                    continue
                candidates = []
                for report, frame in frames:
                    if frame.get("blank_canvas"):
                        continue
                    check = report["steps"][frame["step_index"]].get("check") or {}
                    checked_id = check.get("check_id") if check.get("passed") else None
                    seen = frame.get("runtime", {}).get("assets", [])
                    matches = checked_id == slot.check_id if slot.check_id else frame["label"] == slot.gameplay_label
                    candidates.append((int(matches) + (slot.path in seen), dict(device=report["device"],
                        label=frame["label"], check_id=checked_id, assets=sorted(seen, key=lambda p: p != slot.path)[:8],
                        frame=frame.get("url", frame["file"]))))
                candidates.sort(key=lambda pair: pair[0], reverse=True)
                slot_issues[slot.id] = dict(path=slot.path, check_id=slot.check_id, gameplay_label=slot.gameplay_label,
                                           observed_frames=[item for _, item in candidates[:4]])
                unmarked = next((frame for report in used for step, frame in _step_frames(report)
                                 if step["action"].get("purpose") not in GAMEPLAY_PURPOSES
                                 and _asset_frame_matches(slot, report, frame)), None)
                if unmarked:
                    slot_issues[slot.id]["unmarked_frame"] = unmarked.get("url", unmarked["file"])
                    asset_errors.append(f"{slot.id} 在「{unmarked['label']}」已可见且绑定匹配，"
                                        "但该步缺少 purpose=core/peak/climax，请核对并复测同一步")
                elif candidates:
                    frame = candidates[0][1]
                    seen = ", ".join(frame["assets"][:3]) or "无"
                    asset_errors.append(f"{slot.id} 期望 {slot.path}，{frame['device']}「{frame['label']}」"
                                        f"断言 {frame['check_id'] or '无'}，实见 {seen}")
        if asset_errors:
            failures["assets"] = "；".join(asset_errors)
    record("assets", "assets" not in failures, failures.get("assets", ""), evidence=[ASSETS, *urls], coverage=coverage,
           **({"slot_issues": slot_issues} if slot_issues else {}))

    if "performance" in policy["gates"]:
        metrics = {device: [r["performance_trial"]["performance"] if (r.get("performance_trial") or {}).get("ok")
                            else r.get("performance", {}) for r in items] for device, items in devices.items()}
        missing = {device for device, items in metrics.items() if not any(
            sample.get("available") and sample.get("max_long_task_ms") is not None
            and sample["max_long_task_ms"] < 200 and sample.get("frames", {}).get("sufficient_sample") for sample in items)}
        stalls, evidence = {}, list(urls)
        for report in reports:
            device = report.get("device")
            if device not in missing or report.get("revision") != revision or not in_game(report):
                continue
            if issue := long_task_issue(report):
                stalls[device] = f"{device} {issue}"
                if report.get("report_url"):
                    evidence.append(report["report_url"])
        detail = "至少一端缺少 60 帧有效采样，或检测到 200ms 及以上主线程长任务"
        if stalls:
            detail = "；".join(stalls.values()) + "。先定位该步耗时，再按原路线复验；失败路线不能提供其他门槛的通过证据。"
        record("performance", not missing, detail, missing=not stalls and not any(
            (sample.get("max_long_task_ms") or 0) >= 200 for device in missing for sample in metrics[device]), evidence=evidence)
    return rows
