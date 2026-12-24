"""Play and replay inputs, assertion contracts and capture plans."""
import json
import math
import re
from decimal import Decimal
from typing import Annotated, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator

from .round_outcome import PHASE_FIELDS, WINS, phase as round_phase, resolve_round

Area = Literal["start", "controls", "progress", "ending", "restart", "layout", "feedback"]
CORE_AREAS = {"start", "controls", "progress", "ending", "restart"}
DEVICE_INPUTS = {"desktop": {"click", "key"}, "mobile": {"touch"}}
KEYS = {"ArrowLeft": ("ArrowLeft", 37), "ArrowUp": ("ArrowUp", 38),
        "ArrowRight": ("ArrowRight", 39), "ArrowDown": ("ArrowDown", 40),
        "Space": (" ", 32), "Enter": ("Enter", 13), "Escape": ("Escape", 27), "ShiftLeft": ("Shift", 16),
        **{f"Key{c}": (c.lower(), ord(c)) for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"},
        **{f"Digit{c}": (c, ord(c)) for c in "0123456789"}}
# 不开放 Ctrl、Alt、Meta 与 Tab：它们会触发浏览器行为或移走焦点。Shift 只改变按键字符。
SHIFT = "ShiftLeft"
SHIFTED_DIGITS = dict(zip("0123456789", ")!@#$%^&*("))
# 同时按住的键先于本步操作按下这么久，让游戏至少处理一帧“已按住”的状态。
HOLD_LEAD_MS = 100
# 每步松开按键后等待这么久再观测。离线排练（route_rehearsal）按同一时序换算逻辑 tick。
POST_STEP_MS = 100
LAB_CLOCK = "timeline-60hz"


class PlayAssertion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    area: Area
    source: Literal["state", "text", "event"] = "state"
    path: str = Field("phase", max_length=120, description="state 的点分隔字段，或 event 的已确认事件名；text 忽略此字段")
    operator: Literal["equals", "not_equals", "greater_than", "less_than", "contains", "changed", "unchanged"] = "equals"
    value: str | float | bool | None = None

    @model_validator(mode="after")
    def event_count(self):
        if self.source == "event" and (not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", self.path)
                or self.operator not in {"equals", "not_equals", "greater_than", "less_than"}
                or type(self.value) not in (int, float) or not 0 <= self.value <= 32 or int(self.value) != self.value):
            raise ValueError("事件断言需要事件名和本步骤内的发生次数（0–32）")
        return self


class Expectation(PlayAssertion):
    tolerance: float | None = Field(None, gt=0, strict=True, allow_inf_nan=False,
                                    description="录制的数值状态允许的绝对偏差，包含两端，不适用于固定验收项")
    criterion_id: str | None = Field(None, pattern=r"^[a-z][a-z0-9_]{0,39}$", description="对应固定验收清单的 playtest 项 id")
    check_id: str | None = Field(None, pattern=r"^[a-z][a-z0-9_]{0,39}$", description="设计契约硬性失败条件引用的断言 ID")
    win_guard: dict[Literal["phase", "status"], str] | None = Field(
        None, description="自动获胜锁在同一步复核胜负和所列结算阶段，空对象仍要求明确获胜")

    @classmethod
    def victory(cls, fields):
        outcome = resolve_round(fields)
        if outcome.label not in WINS:
            raise ValueError("未能确认当前局获胜，无法锁定。")
        guard = {key: fields[key] for key in ("phase", "status")
                 if key != outcome.field and isinstance(fields.get(key), str) and fields[key].strip()}
        return cls(area="ending", path=outcome.field, value=fields[outcome.field], win_guard=guard)

    @model_validator(mode="after")
    def validate_tolerance(self):
        if self.tolerance is not None and (
                self.source != "state" or self.operator != "equals" or type(self.value) not in (int, float)
                or not math.isfinite(self.value) or self.criterion_id or self.check_id or not self.path.strip()):
            raise ValueError("容差仅适用于独立的数值状态等值检查")
        return self

    @model_validator(mode="after")
    def validate_win_guard(self):
        if self.win_guard is not None and (
                self.source != "state" or self.area != "ending" or self.operator != "equals"
                or self.path not in PHASE_FIELDS or not isinstance(self.value, str)
                or self.value.strip().casefold() not in WINS
                or self.path in self.win_guard or round_phase({**self.win_guard, self.path: self.value}) not in WINS):
            raise ValueError("获胜锁需要明确的获胜字段和一致的结算阶段")
        return self

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        data = handler(self)
        if self.tolerance is None:
            data.pop("tolerance", None)
        if self.win_guard is None:
            data.pop("win_guard", None)
        return data


MAX_INPUT_STEP_MS = 5000


class PlayStep(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["inspect", "click", "key", "touch", "wait"]
    label: str = Field(min_length=1, max_length=120)
    selector: str = Field("", max_length=200, description="click/touch 定位唯一可交互的 CSS 匹配目标；多个可交互目标须进一步限定；Canvas 使用坐标")
    selector_index: int | None = Field(None, ge=0, le=99, strict=True, description="多个可交互匹配时显式选择索引，从 0 开始；默认必须唯一。优先使用明确 id")
    x: float = Field(0, ge=0, le=1920)
    y: float = Field(0, ge=0, le=1200)
    end_x: float | None = Field(None, ge=0, le=1920)
    end_y: float | None = Field(None, ge=0, le=1200)
    key: str = Field("Enter", max_length=30, description="ArrowLeft/Right/Up/Down、Space、Enter、Escape、ShiftLeft、KeyA 至 KeyZ 或 Digit0 至 Digit9")
    hold: list[str] = Field(default_factory=list, max_length=3, description="key/click/wait 期间同时按住的键，键名同 key；先按下约 0.1 秒再执行本步，结束后松开。用于边移动边闪避、按住格挡时移动、Shift 冲刺")
    button: Literal["left", "right"] = Field("left", description="click 使用的鼠标键；right 按住 duration_ms 后松开")
    duration_ms: int = Field(150, ge=0, le=MAX_INPUT_STEP_MS)
    at_ms: int | None = Field(None, ge=0, le=210000, strict=True,
        description="仅 key/click/touch 且不带 hold 或 allow_blocked 时可定时。首个定时输入填 0，后续填相对该次按下严格递增的毫秒数。实时时钟，迟到不回拨。")
    capture: bool = False
    framing: list[Annotated[str, Field(pattern=r"^[\w.:-]{1,64}$")]] = Field(default_factory=list, max_length=4,
        description="仅 capture=true：检查此刻需要入镜的目标 ID。读取 __ruojingFraming(id) 投影点，仅供对照截图，不判遮挡或玩法成败")
    burst: bool = Field(False, description="本步操作后连续抓取四帧并生成拼图，每条路线至多一组")
    purpose: Literal["core", "peak", "climax", "mute", "muted_core", "unmute"] | None = Field(
        None, description="成品验收证据标签。core、peak、climax 是局内动作或状态，其他标签用于实测音频")
    expect: Expectation | None = None
    allow_blocked: bool = Field(False, strict=True, description="仅负向输入检查：搭配 selector 与 state/unchanged 断言；目标不可交互时记录阻止原因，不派发输入，也不算实际操作成功")

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        data = handler(self)
        if not self.framing:
            data.pop("framing", None)
        if self.at_ms is None:
            data.pop("at_ms", None)
        if data.get("wait_for_state") is False:
            data.pop("wait_for_state")
        return data

    @model_validator(mode="after")
    def valid_key(self):
        if self.at_ms is not None and (self.action not in {"key", "click", "touch"} or self.hold or self.allow_blocked):
            raise ValueError("at_ms 仅用于不带 hold 或 allow_blocked 的 key/click/touch 输入")
        if self.framing and (not self.capture or len(set(self.framing)) != len(self.framing)):
            raise ValueError("framing 需要 capture=true 和不重复的目标 ID")
        if self.action == "key" and self.key not in KEYS:
            raise ValueError("仅允许游戏操作键")
        if self.hold:
            if self.action not in {"key", "click", "wait"}:
                raise ValueError("hold 仅用于 key/click/wait")
            if (set(self.hold) - set(KEYS) or len(set(self.hold)) != len(self.hold)
                    or self.action == "key" and self.key in self.hold):
                raise ValueError("hold 只能填不重复的游戏操作键，且不能包含本步的 key")
        if self.button != "left" and self.action != "click":
            raise ValueError("button 仅用于 click")
        if self.selector_index is not None and (self.action not in {"click", "touch"} or not self.selector):
            raise ValueError("selector_index 仅用于有 selector 的 click/touch")
        if self.allow_blocked and (self.action not in {"click", "touch"} or not self.selector
                                  or not self.expect or self.expect.source != "state"
                                  or self.expect.operator != "unchanged"):
            raise ValueError("allow_blocked 仅用于有 selector 的 click/touch，且必须有 state/unchanged 断言")
        return self


class ReplayStep(PlayStep):
    duration_ms: int = Field(150, ge=0, le=180000)
    wait_for_state: bool = Field(False, strict=True,
                                 description="只用于无输入等待，状态达到期望值后继续，duration_ms 为等待上限")

    @model_validator(mode="after")
    def long_wait_is_idle(self):
        if self.duration_ms > MAX_INPUT_STEP_MS and (self.action != "wait" or self.hold):
            raise ValueError("只有无输入的等待步骤可以超过 5 秒")
        if self.wait_for_state and (self.action != "wait" or self.hold or not self.duration_ms
                                    or not self.expect or self.expect.source != "state"
                                    or self.expect.operator != "equals"):
            raise ValueError("wait_for_state 需要有时限、无输入的等待步骤和状态等值断言")
        return self


class VisualSetup(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    scene: str = Field(min_length=1, max_length=100, description="项目定义的场景标识")
    state: str = Field(min_length=1, max_length=100, description="项目定义的状态预设，如菜单或受伤反馈")
    camera: str = Field(min_length=1, max_length=100, description="项目定义的固定镜头标识")
    time_ms: int = Field(ge=0, le=3600000, description="项目模拟/动画时间点，毫秒")


class RecordOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fps: int = Field(8, ge=1, le=10, description="每秒最多保存的录制帧数；画面不变时不重复保存")
    max_seconds: int = Field(20, ge=1, le=20, description="从第一步操作开始最多录制的秒数，超出部分不录")


MANUAL_AUDIO = {"mute", "muted_core", "unmute"}


def _same_audio_input(first: PlayStep, second: PlayStep) -> bool:
    fields = ("action", "key", "button", "selector", "selector_index", "x", "y", "end_x", "end_y")
    return all(getattr(first, field) == getattr(second, field) for field in fields)


class AudioCheck(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    mute_selector: str = Field("[data-rj-mute], :root:not(:has([data-rj-mute])) #mute", min_length=1, max_length=200)
    core_step_index: int | None = Field(None, ge=0, strict=True, description="主路线中有玩法断言的核心输入，从 0 开始")
    rearm_steps: list[PlayStep] = Field(default_factory=list, max_length=40,
        description="静音动作后，用正常输入回到可再次执行同一动作的局面，如滑回西岸")


class PlayScenario(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_step_ms: ClassVar[int] = 60000
    name: str = Field(min_length=2, max_length=120)
    entry: str = Field("index.html", min_length=1, max_length=240, description="相对工程根目录的 HTML 入口；可指定打包产物 standalone.html")
    standalone: bool = Field(False, description="只提供入口 HTML 文件，用于检查单文件产物是否仍依赖工程中的其他文件")
    device: Literal["desktop", "mobile"] = "desktop"
    steps: list[PlayStep] = Field(min_length=1, max_length=40)
    audio_check: AudioCheck | None = Field(None, description="在独立页面复测音乐与事件音的统一静音和恢复")
    seed: int | None = Field(None, ge=0, le=4294967295, description="可选随机种子，仅用于受控视觉回归；不保证动画或物理时序一致")
    width: int | None = Field(None, ge=320, le=1920, description="可选视口宽度；默认桌面1440、手机390")
    height: int | None = Field(None, ge=320, le=1200, description="可选视口高度；默认桌面900、手机844")
    visual_setup: VisualSetup | None = Field(None, description="仅供支持 __ruojingVisualCheckpoint 的可控项目固定场景/状态/镜头/时点；需 seed，不可用作真实操作验收证据")
    record: RecordOptions | None = Field(None, description="可选：录制操作过程的画面变化与帧时间，供 review_playtest(mode=temporal) 检查闪烁、跳变、卡顿和过渡；不录则留空")

    @model_validator(mode="after")
    def bounded(self):
        times = [s.at_ms for s in self.steps if s.at_ms is not None]
        if times and (times[0] != 0 or any(a >= b for a, b in zip(times, times[1:]))):
            raise ValueError("首次定时输入须填 at_ms=0，随后填相对该次按下时刻严格递增的毫秒数")
        if sum(step.burst for step in self.steps) > 1:
            raise ValueError("单次试玩最多一组连拍")
        if self.visual_setup is not None and self.seed is None:
            raise ValueError("受控视觉场景必须提供 seed")
        if self.step_budget_ms() > self.max_step_ms:
            raise ValueError(f"单次试玩操作时长不能超过 {self.max_step_ms // 1000} 秒，请拆分场景")
        if len({len(self.steps) - 1, *(i for i, step in enumerate(self.steps) if step.capture)}) > 7:
            raise ValueError("显式关键帧加结束画面最多七张（另保留初始画面），请拆分场景")
        return self

    def auto_audio(self):
        """Explicit trials reserve a page before the main route starts."""
        return self.audio_check is not None and not self.has_manual_audio()

    def timed_capture(self):
        """A single zero anchor (e.g. an idle control) has no subsequent beat to protect."""
        return (self.entry == "index.html" and not self.standalone and not self.visual_setup
                and any(step.at_ms for step in self.steps))

    def has_manual_audio(self):
        return any(step.purpose in MANUAL_AUDIO for step in self.steps)

    def audio_core_indices(self):
        return [i for i, s in enumerate(self.steps) if s.purpose == "core" and s.action in {"key", "click", "touch"}
                and s.expect and s.expect.area in {"controls", "progress", "feedback", "ending"}
                and s.expect.operator != "unchanged" and not s.allow_blocked]

    def audio_route(self, options: AudioCheck | None = None):
        options = options or self.audio_check or AudioCheck()
        candidates = self.audio_core_indices()
        index = options.core_step_index if options.core_step_index is not None else next(iter(candidates), None)
        if index not in candidates:
            raise ValueError("audio_check.core_step_index 需要指向带正向玩法断言的 core 键盘、点击或触控步骤")
        if any(s.purpose or s.burst or s.capture or s.allow_blocked or s.at_ms is not None for s in options.rearm_steps):
            raise ValueError("audio_check.rearm_steps 使用普通玩家步骤与断言，无需定时、证据标签或截图")
        prefix = [s.model_copy(update=dict(purpose=None, burst=False, capture=False)) for s in self.steps[:index]]
        action = self.steps[index]
        expect = action.expect
        if expect.source != "event":
            expect = expect.model_copy(update=dict(operator="changed", value=None))
        core = action.model_copy(update=dict(expect=expect, capture=False, burst=False))
        toggle = PlayStep(action="touch" if self.device == "mobile" else "click", selector=options.mute_selector,
                          label="静音", purpose="mute", duration_ms=350)
        restored = core
        if core.at_ms is not None:
            # The next absolute target already accounts for idle time. Leave the
            # toggle room in that gap without removing inputs or assertions.
            if core.at_ms:
                while (prefix and prefix[-1].action == "wait" and not prefix[-1].expect
                       and not prefix[-1].hold):
                    prefix.pop()
            # Reuse another planned strike, never send a duplicate on a spent beat.
            times = [s.at_ms for s in self.steps[index + 1:] if s.at_ms is not None and _same_audio_input(s, core)]
            if not times:
                raise ValueError("定时 core 后需再安排一次相同目标的 at_ms 输入，用于恢复声音的复测")
            toggle = toggle.model_copy(update=dict(duration_ms=80))
            earliest = core.at_ms + core.duration_ms + toggle.duration_ms + 2 * POST_STEP_MS + 100
            restored = core.model_copy(update=dict(at_ms=next((t for t in times if t >= earliest), times[-1])))
        steps = [*prefix, toggle, core.model_copy(update={"purpose": "muted_core"}), *options.rearm_steps,
                 toggle.model_copy(update=dict(label="恢复声音", purpose="unmute")), restored]
        limit = 64 if isinstance(self, ReplayScenario) else 40
        if len(steps) > limit:
            raise ValueError(f"audio_check 展开为 {len(steps)} 步，超过 {limit} 步，请缩短所选核心步骤的前缀或回位操作")
        route = self.trial_scenario(steps)
        if len(self.steps) + len(steps) > limit or self.step_budget_ms() + route.step_budget_ms() > self.max_step_ms:
            raise ValueError(f"主路线与 audio_check 复测合计 {len(self.steps) + len(steps)} 步，"
                             f"须在 {limit} 步、{self.max_step_ms // 1000} 秒内完成，请缩短前缀或回位操作")
        return index, route

    def trial_scenario(self, steps):
        return type(self).model_validate({**self.model_dump(exclude={"steps", "record", "audio_check"}),
                                         "steps": [step.model_dump(exclude={"framing"}) for step in steps]})

    def step_budget_ms(self):
        elapsed = origin = 0
        for step in self.steps:
            if step.at_ms == 0:
                origin = elapsed
            elif step.at_ms is not None:
                elapsed = max(elapsed, origin + step.at_ms)
            elapsed += step.duration_ms + 150 + (HOLD_LEAD_MS if step.hold else 0)
        return elapsed


class ReplayScenario(PlayScenario):
    """Local standalone replays and shipped baselines can cover longer games."""

    max_step_ms: ClassVar[int] = 210000
    steps: list[ReplayStep] = Field(min_length=1, max_length=64)


def scenario_key(scenario: dict | None) -> str:
    # Python considers True == 1; test replay must preserve the assertion's type.
    # Numeric defaults may be ints before Pydantic revalidates them as floats.
    def canonical(value):
        if isinstance(value, dict):
            return {key: canonical(item) for key, item in value.items()}
        if isinstance(value, list):
            return [canonical(item) for item in value]
        return float(value) if type(value) is int else value
    normalized = dict(scenario) if scenario else scenario
    if normalized:
        if "steps" in normalized:
            normalized["steps"] = [
                {key: value for key, value in step.items()
                 if not (key == "allow_blocked" and value is False or key == "selector_index" and value is None
                         or key in {"hold", "framing"} and value == [] or key == "button" and value == "left"
                         or key == "burst" and value is False or key in {"purpose", "at_ms"} and value is None)}
                for step in normalized["steps"]]
            for step in normalized["steps"]:
                if isinstance(step.get("expect"), dict):
                    step["expect"] = {key: value for key, value in step["expect"].items()
                                      if key not in {"check_id", "win_guard"} or value is not None}
        for key, default in (("entry", "index.html"), ("standalone", False)):
            if normalized.get(key, default) == default:
                normalized.pop(key, None)
        for key in ("seed", "width", "height", "visual_setup", "audio_check"):
            if normalized.get(key) is None:
                normalized.pop(key, None)
        if isinstance(normalized.get("audio_check"), dict):
            normalized["audio_check"] = AudioCheck.model_validate(normalized["audio_check"]).model_dump(exclude_defaults=True)
        # Recording changes what is captured, not the scripted route, so it never forks scenario identity.
        normalized.pop("record", None)
    return json.dumps(canonical(normalized), ensure_ascii=False, sort_keys=True)


def timed_feedback_frame(steps):
    """Find a checked change during the quiet tail of a timed run, before the score screen."""
    # A burst already documents the hit. A separate still can show what happens
    # when the player stops. Never insert a new capture between scheduled beats.
    climax = next((i for i, step in enumerate(steps) if step.purpose == "climax"), None)
    if climax is None or not any(s.at_ms is not None for s in steps[:climax + 1]):
        return None
    candidate = None
    for i in range(climax + 1, len(steps)):
        step = steps[i]
        if step.action not in ("inspect", "wait") or step.hold:
            return None
        expect = step.expect
        if expect and expect.area == "ending":
            return candidate
        if (candidate is None and step.action == "wait" and expect and expect.source == "state"
                and expect.area in ("progress", "feedback") and expect.path != "phase"):
            candidate = i
    return None


def planned_captures(steps, *, reserved=()) -> set[int]:
    """Step indices screenshotted after observation, besides the first failed assertion."""
    def dense(i):
        step = steps[i]
        return (step.at_ms is not None and i + 1 < len(steps) and steps[i + 1].at_ms is not None
                and steps[i + 1].at_ms - step.at_ms < step.duration_ms + 1000)

    # Reserve explicit keyframes before allocating incidental
    # assertion screenshots; an early busy scene must not crowd them out.
    indices = {len(steps) - 1, *(i for i, step in enumerate(steps) if step.capture)}
    indices.update(index for index in reserved if index >= 0)
    # Keep one of each gameplay view before spending the remaining slots on
    # repeated inputs. A retry can reach a different ending in the same run.
    views = {}
    endings = {}
    for i, step in enumerate(steps):
        if step.purpose in {"core", "peak", "climax"}:
            views.setdefault(step.purpose, i)
        expect = step.expect
        if expect and expect.area == "ending":
            outcome = (expect.value if expect.source == "state" and expect.path == "phase"
                       and expect.operator == "equals" and isinstance(expect.value, str) else None)
            endings.setdefault(outcome, i)
    for index in (*views.values(), *endings.values()):
        if len(indices) < 7:
            indices.add(index)
    if len(indices) < 7 and (feedback := timed_feedback_frame(steps)) is not None:
        indices.add(feedback)
    for i, step in enumerate(steps):
        if step.purpose in {"core", "peak", "climax"} and len(indices) < 7:
            indices.add(i)
    for index, step in enumerate(steps[:-1]):
        if (step.action in {"key", "click", "touch"} and not step.allow_blocked and step.expect
                and step.expect.source == "state" and (step.expect.area == "feedback" or step.expect.operator == "unchanged")):
            for position in (index, index + 1):
                if len(indices) < 7 and not dense(position):
                    indices.add(position)
    for i, step in enumerate(steps):
        # Skip incidental screenshots on dense beats. Explicit captures,
        # core/peak/climax and endings above are still honored.
        if dense(i):
            continue
        if step.expect and len(indices) < 7:
            indices.add(i)
    return indices


def is_controlled_visual(entry: dict) -> bool:
    return bool(entry.get("capture_environment", {}).get("visual_setup") or (entry.get("scenario") or {}).get("visual_setup"))


def confirmed_event_count(before, after, event):
    initial, final = before.get("state"), after.get("state")
    if not isinstance(initial, dict) or not isinstance(final, dict):
        return None
    start, end, events = initial.get("event_seq"), final.get("event_seq"), final.get("events")
    if (type(start) is not int or type(end) is not int or not 0 <= start <= end
            or not isinstance(events, list) or len(events) > 32 or end - start > len(events)):
        return None
    for seq, item in enumerate(events, end - len(events) + 1):
        if (seq < 1 or not isinstance(item, dict) or type(item.get("seq")) is not int or item["seq"] != seq
                or not isinstance(item.get("event"), str)):
            return None
    return sum(item["seq"] > start and item["event"] == event for item in events)


def _state_value(observation, path, missing=None):
    value = observation.get("state")
    for key in path.split("."):
        if isinstance(value, dict) and key in value:
            value = value[key]
        elif isinstance(value, list) and len(key) <= 120 and key.isascii() and key.isdecimal() and int(key) < len(value):
            value = value[int(key)]
        else:
            return missing
    return value


def check_expectation(expect: Expectation, before: dict, after: dict) -> dict:
    # A choice can fill an explicitly empty slot. A missing field proves nothing.
    metadata = {}
    if expect.source == "event":
        actual, previous = confirmed_event_count(before, after, expect.path), 0
    elif expect.source == "text":
        actual, previous = after.get("text"), before.get("text")
    else:
        missing = object()
        previous = _state_value(before, expect.path, missing)
        if previous is None:
            metadata["previous_null"] = True
        elif previous is missing:
            previous = None
        actual = _state_value(after, expect.path)
    tolerance = getattr(expect, "tolerance", None)
    ok = expectation_holds(expect.operator, expect.value, actual, previous, tolerance=tolerance, **metadata)
    if tolerance is not None and (after.get("stateError") or after.get("nonfinite")):
        ok = False
    if getattr(expect, "win_guard", None) is not None:
        fields = after.get("state")
        fields = fields if isinstance(fields, dict) else {}
        metadata["observed_phase"] = round_phase(fields)
        metadata["observed_guard"] = {key: fields.get(key) for key in expect.win_guard}
        ok = (ok and metadata["observed_phase"] in WINS and metadata["observed_guard"] == expect.win_guard
              and not after.get("stateError") and not after.get("nonfinite"))
    return {**expect.model_dump(), "actual": actual, "previous": previous, "passed": ok, **metadata}


def expectation_holds(operator: str, expected, actual, previous, *, previous_null=False, tolerance=None) -> bool:
    """Shared by real playtests and offline route rehearsal so both judge a value the same way."""
    if actual is None:
        return False
    if tolerance is not None:
        if operator != "equals" or any(type(v) not in (int, float) or type(v) is float and not math.isfinite(v)
                                       for v in (expected, actual, tolerance)):
            return False
        # Use the decimal values as displayed to the creator, including at the two boundaries.
        return tolerance > 0 and abs(Decimal(str(actual)) - Decimal(str(expected))) <= Decimal(str(tolerance))
    if operator == "equals":
        if type(actual) in (int, float) and type(expected) in (int, float):
            return actual == expected
        return type(actual) is type(expected) and actual == expected
    if operator == "not_equals":
        return actual != expected
    if operator == "contains":
        return isinstance(actual, str) and isinstance(expected, str) and bool(expected) and expected in actual
    if operator == "changed":
        return (previous is not None or previous_null) and actual != previous
    if operator == "unchanged":
        return previous is not None and type(actual) is type(previous) and actual == previous
    if type(actual) in (int, float) and type(expected) in (int, float):
        return actual > expected if operator == "greater_than" else actual < expected
    return False
