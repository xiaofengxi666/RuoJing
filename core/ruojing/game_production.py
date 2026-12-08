"""Checks for final-revision production evidence on complete Web games."""
import re
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .engines.web_markers import unfinished_parts
from .game_tuning import FILE as TUNING_FILE, parse_tuning
from .playtesting import is_controlled_visual
from .preview import ordinary_file

DESIGN = "game-design.json"
ASSETS = "game-assets.json"
SUPPORT = "vendor/ruojing-production.js"
Id = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
Text = Annotated[str, Field(min_length=3, max_length=400)]
TYPES = ("image", "music", "sfx")
RUBRIC = {
    "readability": "开场及密集玩法中，主体、目标、危险与关键提示有清楚的信息层级",
    "coherence": "同镜头角色与场景的线条、材质、视角和光线形成统一的风格",
    "feedback": "画面能辨认核心输入的开始、结果及成功和失败差别",
    "layout": "最拥挤场景的 HUD 文字完整，手机关键控件清楚",
    "assets": "关键角色及主要场景可在玩法中完整辨认，没有临时纯色方块、临时文字或缺图标等占位",
}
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


def production_prompt(policy):
    capabilities = policy["capabilities"]
    audio = ("用户要求静音，以无声界面和可见反馈完成。" if policy["silent"] else
             "在实际游戏接入音乐、事件音和一个共同静音开关。可以直接导入 vendor/ruojing-production.js 的 createGameAudio()，"
             "开始调用 startMusic(url?)，事件调用 effect(频率, url?)，使用 mute(bool) 控制两路。")
    return (
        "# 本轮完整 Web 成品的机器验收\n"
        f"必过项：{'、'.join(GATE_LABELS[gate] for gate in policy['gates'])}。"
        "play_game 使用默认桌面 1440×900 和手机 390×844。用 data-rj-hud 标记局内 HUD，"
        "画布内独立触控命中区请用对应的可见 DOM 控件，标记 data-rj-touch。"
        "局内动作步骤填 purpose=core 且带实际输入和状态断言；开 burst=true 抓四帧。"
        "峰值 HUD 用 purpose=peak，高潮用 purpose=climax 并截图和断言；这些步骤须走正常玩家路线。"
        "有声路线加 mute → muted_core（重复同一动作）→ unmute，并再执行 core；先验证音频再在结算前关闭。"
        f"{audio}\n"
        "tuning.json 为 {version:1,parameters:[{id,name,unit,value,min,max,step}]}，至少四项。"
        "参数 id、check_id 与槽位 id 一律用小写蛇形命名（如 run_speed，匹配 ^[a-z][a-z0-9_]{0,39}$），不要用 runSpeed。"
        "用 loadTuning() 在开始时加载，游戏循环直接读取返回的实时参数。"
        "设计正文写入 PLAN.md（单智能体）或 GDD.md（团队）。game-design.json 须含 version:1、genre_signal、"
        "core_fun、outcome、signature、climax、climax_label（实机步骤 label）、"
        "failure_conditions（3–5 个 {description,check_id}）、tuning_ids（4–6 个参数 ID）。"
        "逐项用 expect.check_id 或同名只读自测绑定失败条件。\n"
        "素材创作先用 list_assets 和 search_game_assets 查找匹配项。需要使用其他本地项目素材时，用 search_game_assets 的 scope=projects 查找，"
        "通过 reuse_project_asset 按哈希复制入库。调用 import_asset 或 import_game_asset 把素材接入工程。"
        "先写 STYLE.md 一段英文风格描述。可并行生成独立的主角、场景、UI 资产，按槽位一次接入。"
        "已配置能力：" + "、".join(name for name in TYPES if capabilities.get(name)) + "。"
        "缺失能力优先用已授权素材与 WebAudio，记录实际降级。game-assets.json 须含 version:1、"
        "slots（{id,priority,kind,path,source,license,check_id}，source 取 library、generated、provided、original、procedural；kind 只能是 image 或 model，音乐和音效不登记为槽位）、"
        "fallbacks（按 image/music/sfx 键记未配置或失败时的原因）。P0 槽位的 check_id 关联实际局内 core、peak 或 climax 步骤的 expect.check_id，该步断言通过并能拍到素材。"
        "图片可用正常的 img 或 Canvas drawImage，Three.js 可用 trackMeshAsset(mesh,url) 记录实际渲染。"
        "双端试玩后调用 review_playtest 查看实机量表。收尾前调用 check_production_quality 查看各道门槛，"
        "修复本轮范围内的失败项，再以同一组步骤重测最终版本。"
        "\n量表关注：" + "；".join(RUBRIC.values())
    )


def _within(target, width, height):
    return (target["x"] >= -1 and target["y"] >= -1 and target["x"] + target["width"] <= width + 1
            and target["y"] + target["height"] <= height + 1)


def _nonzero(audio, bus):
    return audio.get(bus, 0) >= .001


def _audible_route(steps):
    audible_core = muted_action = None
    muted = unmuted = False
    for step in steps:
        runtime = step.get("runtime") or {}
        action = step["action"]
        purpose, signal = action.get("purpose"), runtime.get("audio_peak", {})
        same_core = (action["action"], action.get("selector"), action.get("key"), action.get("x"), action.get("y"))
        if purpose == "core" and _nonzero(signal, "music") and _nonzero(signal, "sfx"):
            if unmuted and same_core == muted_action:
                return True
            if not muted:
                audible_core = same_core
        elif purpose == "mute" and runtime.get("target") and not step.get("blocked_input"):
            muted = True
        elif muted and purpose == "muted_core" and not step.get("blocked_input"):
            if audible_core is not None and same_core != audible_core:
                continue
            if set(signal) == {"music", "sfx"} and max(signal.values()) < .001:
                muted_action = same_core
        elif muted_action is not None and purpose == "unmute" and runtime.get("target") and not step.get("blocked_input"):
            unmuted = True
    return False


def _checked_actions(record):
    for step in record.get("steps", []):
        check = step.get("check", {})
        if (check.get("passed") and check.get("actual") != check.get("previous") and check.get("previous") is not None
                and step["action"]["action"] in {"click", "touch", "key"} and not step.get("blocked_input")):
            yield step


def _asset_frame_matches(slot, report, frame):
    if frame["blank_canvas"] or slot.path not in frame.get("runtime", {}).get("assets", []):
        return False
    if slot.check_id is None:
        return frame["label"] == slot.gameplay_label
    check = report["steps"][frame["step_index"]].get("check") or {}
    return check.get("passed") and check.get("check_id") == slot.check_id


def production_results(root: Path, policy, reports, revision):
    """Reports must come from verify_playtest_files before reaching this function."""
    used = [report for report in reports if report["ok"] and not is_controlled_visual(report)
            and report.get("entry") == "index.html" and not report.get("standalone")]
    devices = {device: [r for r in used if r["device"] == device] for device in ("desktop", "mobile")}
    steps = [step for report in used for step in report.get("steps", [])]
    frames = [(report, frame) for report in used for frame in report["screenshots"]
              if not frame.get("sequence") and frame.get("step_index", -1) >= 0
              and report["steps"][frame["step_index"]]["action"].get("purpose") in {"core", "peak", "climax"}]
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
    if entry.is_file():
        if "基础交互示例 · 提交创意后由专家制作完整游戏" in entry.read_text("utf-8", errors="replace"):
            issues.append("src/main.js 仍有基础交互脚手架")
    record("scaffold", not issues, "；".join(issues), evidence=["index.html"])

    timings = {}
    for device, items in devices.items():
        for report in items:
            checked = next((step for step in _checked_actions(report)
                            if step["check"]["area"] in {"controls", "progress"}), None)
            ms = (checked.get("runtime") or {}).get("response_ms") if checked else None
            if ms is not None:
                timings[device] = max(ms, timings.get(device, ms))
    urls = [report["report_url"] for report in used if report.get("report_url")]
    record("input", len(timings) == 2 and max(timings.values()) <= 1000,
           "缺少双端有效输入响应，或实测超过 1 秒", missing=len(timings) != 2, evidence=urls, milliseconds=timings)

    peaks = [step["observation"] for r in mobile for step in r["steps"] if step["action"].get("purpose") == "peak"]
    hud = [[item for item in observation["hud"] if item["visible"]] for observation in peaks]
    hud_pass = bool(hud) and all(items and observation["viewport"] == {"width": 390, "height": 844} and not observation["overflow"] and
                                 all(_within(item, 390, 844) and not item["clipped"] for item in items)
                                 for items, observation in zip(hud, peaks))
    record("mobile_hud", hud_pass, "缺少 390×844 的峰值 HUD 证据，或出现裁切和溢出", missing=not peaks, evidence=urls)

    touches = [(step.get("runtime") or {}).get("target") for r in mobile for step in _checked_actions(r)
               if step["action"]["action"] == "touch" and step["action"].get("purpose") == "core"]
    record("touch_targets", bool(touches) and all(target and _within(target, 390, 844)
           and min(target["width"], target["height"]) >= 44 for target in touches),
           "手机核心动作触区不足 44×44，或缺少实际触控目标", missing=not touches, evidence=urls)

    record("audio", policy["silent"] or all(any(_audible_route(r["steps"]) for r in items) for items in devices.values()),
           "须双端实测音乐与事件音、静音中的重复动作，以及恢复后两路声音", evidence=urls)

    if "visual" in policy["gates"]:
        scores = {}
        for device, items in devices.items():
            for r in items:
                rubric = (r.get("visual_review") or {}).get("production_rubric", {})
                reviewed = {item["file"] for item in (r.get("visual_review") or {}).get("frames", [])}
                if set(rubric) == set(RUBRIC) and any(frame["file"] in reviewed for report, frame in frames if report is r):
                    scores[device] = rubric
        values = [item["score"] for rubric in scores.values() for item in rubric.values()]
        visual_pass = len(scores) == 2 and None not in values and min(values) > 0 and all(
            sum(item["score"] for item in rubric.values()) >= 8 for rubric in scores.values())
        record("visual", visual_pass, "缺少双端有效量表、存在 0 分项，或设备总分低于 8/10",
               missing=len(scores) != 2 or None in values, evidence=urls, scores=scores)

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
                if (sound or actual != before.get("text")) and any(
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

    checked = {check.get("check_id") or (check["label"] if check.get("source") == "self_test" else None)
               for report in used for check in report["checks"] if check["passed"]}
    if design:
        body = "PLAN.md" if policy["mode"] == "agent" else "GDD.md"
        missing_ids = {item.check_id for item in design.failure_conditions} - checked
        unknown = set(design.tuning_ids) - {item.id for item in tuning.parameters} if tuning else set(design.tuning_ids)
        climax = [frame for r, frame in frames if frame["label"] == design.climax_label
                  and r["steps"][frame["step_index"]]["action"].get("purpose") == "climax"
                  and r["steps"][frame["step_index"]].get("check", {}).get("passed")]
        detail = []
        if not (root / body).is_file() or not (root / body).stat().st_size:
            detail.append(f"缺少设计正文 {body}")
        if missing_ids or unknown:
            detail.append("未绑定断言或参数：" + "、".join(sorted(missing_ids | unknown)))
        if not climax:
            detail.append("缺少带局内断言的高潮截图：" + design.climax_label)
        if detail:
            failures["design"] = "；".join(detail)
    record("design", "design" not in failures, failures.get("design", ""), evidence=[DESIGN, *urls])

    coverage = {}
    if manifest:
        asset_errors = []
        try:
            style = data_file(root, "STYLE.md", 1024).decode("utf-8").strip()
            if re.search(r"[\u3400-\u9fff]", style) or len(re.findall(r"[A-Za-z]+", style)) < 5:
                asset_errors.append("STYLE.md 需要一段英文风格描述")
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
        if asset_errors:
            failures["assets"] = "；".join(asset_errors)
    record("assets", "assets" not in failures, failures.get("assets", ""), evidence=[ASSETS, *urls], coverage=coverage)

    if "performance" in policy["gates"]:
        metrics = {device: [r.get("performance", {}) for r in items] for device, items in devices.items()}
        good = all(any(p.get("available") and p.get("max_long_task_ms") is not None
                       and p["max_long_task_ms"] < 200 and p.get("frames", {}).get("sufficient_sample")
                       for p in items) for items in metrics.values())
        record("performance", good, "至少一端缺少 60 帧有效采样，或检测到 200ms 及以上主线程长任务",
               missing=not good and not any(p.get("max_long_task_ms", 0) and p["max_long_task_ms"] >= 200
                         for items in metrics.values() for p in items), evidence=urls)
    return rows
