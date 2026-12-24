"""Bounded, reproducible Web play sessions on an isolated, read-only game origin.

Uses the installed Chromium browser and CDP; no arbitrary model-authored JavaScript,
shell commands, public navigation or access to the creator API is exposed.
"""
import asyncio
import base64
import contextlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Annotated, ClassVar, Literal
from urllib.parse import quote, unquote, urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from .preview import EDIT_ASSETS, game_content_type
from .round_outcome import PHASE_FIELDS, WINS, ending as round_ending, phase as round_phase, resolve_round
from .production_audio import confirmed_change, trial_issue
from .playtest_source import key_sources
from .process_env import child_environment
from .sandbox import kill_tree, start_process, stop_job
from .slide_evidence import capture_board, settle_slide, slide_frames
from .storage import content_revision, safe_join
from .playtest_diagnostics import FRAMING_PROBE, PerformanceProbe, tracked_profile
from .mind_motion import capture_tail, idle_window
from .game_capture import blank_canvas, burst_pixel_changes, compose_burst, confirm_layered_assets
from .visual_temporal import TemporalRecorder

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

    @model_validator(mode="after")
    def long_wait_is_idle(self):
        if self.duration_ms > MAX_INPUT_STEP_MS and (self.action != "wait" or self.hold):
            raise ValueError("只有无输入的等待步骤可以超过 5 秒")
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
    ok = expectation_holds(expect.operator, expect.value, actual, previous, **metadata)
    if getattr(expect, "win_guard", None) is not None:
        fields = after.get("state")
        fields = fields if isinstance(fields, dict) else {}
        metadata["observed_phase"] = round_phase(fields)
        metadata["observed_guard"] = {key: fields.get(key) for key in expect.win_guard}
        ok = (ok and metadata["observed_phase"] in WINS and metadata["observed_guard"] == expect.win_guard
              and not after.get("stateError") and not after.get("nonfinite"))
    return {**expect.model_dump(), "actual": actual, "previous": previous, "passed": ok, **metadata}


def expectation_holds(operator: str, expected, actual, previous, *, previous_null=False) -> bool:
    """Shared by real playtests and offline route rehearsal so both judge a value the same way."""
    if actual is None:
        return False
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


@contextlib.contextmanager
def game_server(root: Path, *, only_file: str | None = None, allowed_files=None, dependency_trace=None, file_hashes=None):
    """Only serves ordinary game files; no directory listings, mutation or backend routes."""
    root = root.resolve()
    only_path = safe_join(root, only_file) if only_file is not None else None
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            try:
                relative = unquote(urlsplit(self.path).path).lstrip("/") or "index.html"
                if allowed_files is not None and relative not in allowed_files:
                    raise ValueError("not part of the published build")
                if any(part.startswith(".") for part in Path(relative).parts):
                    raise ValueError("hidden path")
                path = safe_join(root, relative)
                if only_path is not None and path != only_path:
                    raise ValueError("not part of the standalone artifact")
                lexical = root / relative.replace("\\", "/")
                for part in (lexical, *lexical.parents):
                    if part == root:
                        break
                    if part.is_symlink():
                        raise ValueError("linked path")
                if not path.is_file():
                    raise ValueError("not a file")
                data = path.read_bytes()
                if file_hashes is not None and content_revision(data) != file_hashes.get(relative, {}).get("hash"):
                    raise ValueError("文件与本次试玩快照不符")
                if dependency_trace is not None:
                    dependency_trace.served(path.relative_to(root).as_posix(), data)
            except (ValueError, OSError):
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", game_content_type(path))
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            # GLTFLoader fetches embedded GLB textures through blob: URLs; blob:/data: stay in-page.
            self.send_header("Content-Security-Policy", "sandbox allow-scripts allow-same-origin; default-src 'self' data: blob:; script-src 'self' 'unsafe-inline'; "
                             "style-src 'self' 'unsafe-inline'; connect-src 'self' blob: data:; object-src 'none'; "
                             "frame-src 'none'; worker-src 'none'; base-uri 'none'; form-action 'none'")
            self.end_headers()
            with contextlib.suppress(OSError):
                self.wfile.write(data)

        def do_PUT(self):
            raw_length = self.headers.get("Content-Length", "0")
            if raw_length.isdecimal() and int(raw_length) <= 1_048_576:
                self.rfile.read(int(raw_length))
            self.send_error(501)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


class BrowserProtocolError(ValueError):
    """The browser transport could not carry out an oracle command."""


class CDP:
    def __init__(self, socket, dependency_trace=None):
        self.socket = socket
        self.dependency_trace = dependency_trace
        self.sequence = 0
        self.pending = {}
        self.errors = []
        self.console_logs = deque(maxlen=50)
        self.started = time.monotonic()
        self.blocked = []
        self.origin = ""
        self.session = None
        self.main_loader = None
        self.screencast_frame = None
        self.reader = asyncio.create_task(self._read())

    async def send(self, method, params=None, *, session=True):
        self.sequence += 1
        number = self.sequence
        future = asyncio.get_running_loop().create_future()
        self.pending[number] = future
        message = {"id": number, "method": method, "params": params or {}}
        if session and self.session:
            message["sessionId"] = self.session
        try:
            await self.socket.send(json.dumps(message))
            return await asyncio.wait_for(future, 10)
        except (ValueError, TimeoutError, WebSocketException, OSError) as error:
            raise BrowserProtocolError(f"{method}：{error or '浏览器操作超时'}") from error
        finally:
            self.pending.pop(number, None)

    async def _read(self):
        failure = "试玩浏览器连接中断"
        try:
            async for raw in self.socket:
                message = json.loads(raw)
                if self.dependency_trace is not None and message.get("method") in {
                        "Network.requestWillBeSent", "Network.responseReceived"}:
                    try:
                        self.dependency_trace.network(self.origin, message["method"], message["params"])
                    except (AttributeError, KeyError, TypeError, ValueError):
                        self.dependency_trace.issues.add("浏览器网络记录不完整")
                if "id" in message:
                    future = self.pending.get(message["id"])
                    if future and not future.done():
                        if "error" in message:
                            future.set_exception(ValueError(message["error"].get("message", "浏览器操作失败")))
                        else:
                            future.set_result(message.get("result", {}))
                elif message.get("method") == "Page.frameNavigated" and message.get("sessionId") == self.session:
                    frame = message["params"]["frame"]
                    if not frame.get("parentId"):
                        self.main_loader = frame.get("loaderId")
                elif message.get("method") == "Page.screencastFrame" and message.get("sessionId") == self.session:
                    params = message["params"]
                    self.sequence += 1
                    await self.socket.send(json.dumps({"id": self.sequence, "sessionId": self.session,
                        "method": "Page.screencastFrameAck", "params": {"sessionId": params["sessionId"]}}))
                    if self.screencast_frame is not None:
                        self.screencast_frame(params["data"])
                elif message.get("method") == "Fetch.requestPaused":
                    params = message["params"]
                    url = params["request"]["url"]
                    parts = urlsplit(url)
                    allowed = f"{parts.scheme}://{parts.netloc}" == self.origin
                    if not allowed and len(self.blocked) < 20:
                        self.blocked.append(url[:300])
                    # Do not await a response inside the reader loop.
                    self.sequence += 1
                    await self.socket.send(json.dumps({"id": self.sequence, "sessionId": self.session,
                        "method": "Fetch.continueRequest" if allowed else "Fetch.failRequest",
                        "params": {"requestId": params["requestId"], **({} if allowed else {"errorReason": "BlockedByClient"})}}))
                elif message.get("method") == "Runtime.exceptionThrown" and len(self.errors) < 30:
                    details = message["params"]["exceptionDetails"]
                    self.errors.append(str(details.get("exception", {}).get("description") or details.get("text"))[:1500])
                elif message.get("method") == "Runtime.consoleAPICalled":
                    params = message["params"]
                    text = " ".join(str(x.get("value", x.get("unserializableValue", x.get("description", ""))))
                                    for x in params.get("args", []))[:1500]
                    self.console_logs.append({"level": params["type"], "text": text[:500],
                                              "elapsed_ms": round((time.monotonic() - self.started) * 1000)})
                    # Keep the most recent diagnostics within both count and text budgets.
                    while sum(len(entry["text"]) for entry in self.console_logs) > 8000:
                        self.console_logs.popleft()
                    if params["type"] == "error" and len(self.errors) < 30:
                        self.errors.append(text)
                elif message.get("method") == "Network.loadingFailed" and not message["params"].get("canceled") and len(self.errors) < 30:
                    self.errors.append("资源请求失败：" + message["params"].get("errorText", "未知"))
                elif message.get("method") == "Network.responseReceived" and message["params"]["response"]["status"] >= 400 and len(self.errors) < 30:
                    response = message["params"]["response"]
                    if not response["url"].endswith("/favicon.ico"):
                        self.errors.append(f"资源 HTTP {response['status']}：{response['url'][:300]}")
        except Exception as error:
            failure += f"（{type(error).__name__}: {str(error)[:300]}）"
        finally:
            for future in self.pending.values():
                if not future.done():
                    future.set_exception(ValueError(failure))

    async def evaluate(self, expression, *, await_promise=False):
        params = {"expression": expression, "returnByValue": True}
        if await_promise:
            params["awaitPromise"] = True
        result = await self.send("Runtime.evaluate", params)
        if details := result.get("exceptionDetails"):
            message = details.get("exception", {}).get("description") or details.get("text") or "脚本异常"
            raise ValueError("页面观测失败：" + message[:1500])
        return result.get("result", {}).get("value")

    async def close(self):
        self.reader.cancel()
        await asyncio.gather(self.reader, return_exceptions=True)


CONTROL_STATUS = """(el) => {
  const r = el.getBoundingClientRect(), style = getComputedStyle(el);
  let effectiveOpacity = 1, rendered = true;
  for (let node = el; node; node = node.parentElement) {
    const css = getComputedStyle(node);
    effectiveOpacity *= Number(css.opacity);
    if (css.display === 'none' || css.contentVisibility === 'hidden') rendered = false;
  }
  const x = r.x + r.width / 2, y = r.y + r.height / 2;
  const inViewport = x >= 0 && x < innerWidth && y >= 0 && y < innerHeight;
  const hit = inViewport ? document.elementFromPoint(x, y) : null;
  const visible = rendered && r.width > 0 && r.height > 0 && effectiveOpacity > 0 &&
    style.visibility === 'visible' && r.right > 0 && r.bottom > 0 && r.left < innerWidth && r.top < innerHeight;
  const enabled = !el.matches(':disabled') && el.getAttribute('aria-disabled') !== 'true' && !el.closest('[inert]');
  const receivesPointer = !!hit && (hit === el || el.contains(hit)) && style.pointerEvents !== 'none';
  return {id:el.id, tag:el.tagName.toLowerCase(), min_width:style.minWidth,
    text:(el.innerText || el.getAttribute('aria-label') || '').slice(0,80),
    x:r.x, y:r.y, width:r.width, height:r.height,
    clipped:el.scrollWidth > el.clientWidth + 1 || el.scrollHeight > el.clientHeight + 1,
    display:style.display, visibility:style.visibility, opacity:Number(style.opacity),
    effective_opacity:effectiveOpacity, pointer_events:style.pointerEvents,
    visible, enabled, in_viewport:inViewport, receives_pointer:receivesPointer,
    interactable:visible && enabled && inViewport && receivesPointer,
    hit_test:hit ? {tag:hit.tagName.toLowerCase(),id:hit.id,matches_target:receivesPointer} : null};
}"""


# A short final line is a typesetting suggestion, never a failed input. Limit
# this to plain, horizontal Chinese copy and actual line boxes. In particular
# don't infer wrapping from character counts or intentional line breaks.
SHORT_LINE = r"""(() => {
  const roots = document.querySelectorAll('button,[role=button],p,[role=dialog] [aria-live]');
  const modal = document.querySelector('dialog:modal');
  const range = document.createRange();
  for (let i = 0; i < Math.min(roots.length, 32); i++) {
    const root = roots[i];
    if (root.closest('dialog:modal') !== modal || root.closest('[inert],[aria-hidden=true]')
        || root.querySelector('br') || !root.checkVisibility({checkOpacity:true,checkVisibilityCSS:true})) continue;
    const spans = root.childNodes;
    if (spans.length > 12) continue;
    for (const part of spans) {
      const node = part.nodeType === Node.TEXT_NODE ? part :
        part.nodeName === 'SPAN' && part.childNodes.length === 1 ? part.firstChild : null;
      if (!node || node.nodeType !== Node.TEXT_NODE || node.length > 180 || node.length < 6) continue;
      const el = node.parentElement, text = node.data.trim();
      if (!/\p{Script=Han}[。？！?!…」”]*$/u.test(text) || /[\r\n]/.test(text)
          || el.closest('[aria-hidden=true]') || getComputedStyle(el).writingMode !== 'horizontal-tb'
          || !el.checkVisibility({checkOpacity:true,checkVisibilityCSS:true})) continue;
      range.selectNodeContents(node);
      const lines = range.getClientRects();
      if (lines.length < 2) continue;
      const last = lines[lines.length-1], prev = lines[lines.length-2];
      const px = parseFloat(getComputedStyle(el).fontSize);
      if (!px || last.width <= 0 || last.width > 2.1*px || prev.width < 5*px ||
          last.top < prev.bottom-1 || last.bottom > innerHeight || last.left < 0 || last.right > innerWidth) continue;
      const tail = text.match(/\p{Script=Han}[。？！?!…」”]*$/u)[0];
      const offset = node.data.lastIndexOf(tail);
      if (!offset) continue;
      range.setEnd(node,offset);
      const prefix = range.getClientRects();
      if (!prefix.length || prefix[prefix.length-1].top >= last.top-1) continue;
      return {width:innerWidth, tag:root.tagName.toLowerCase(), id:root.id.slice(0,48),
              text:text.slice(-18), tail, px};
    }
  }
  return null;
})()"""


NARROW_UI = """(() => {
  const status = CONTROL_STATUS;
  const elements = document.querySelectorAll('button,[role=button],input,[data-rj-touch],[data-rj-hud]');
  const modal = document.querySelector('dialog:modal');
  const cropped = [];
  let measured = 0;
  for (let i = 0; i < Math.min(elements.length, 48); ++i) {
    const el = elements[i], box = status(el);
    if (!box.visible || !box.enabled || box.effective_opacity < .1 || el.closest('[aria-hidden=true]')) continue;
    if (el.closest('dialog:modal') !== modal) continue;
    let scrollable = false, scrollY = false;
    for (let node = el.parentElement; node && node !== document.body; node = node.parentElement) {
      const css = getComputedStyle(node);
      if (node.scrollWidth > node.clientWidth + 1 && /^(auto|scroll)$/.test(css.overflowX)) scrollable = true;
      if (node.scrollHeight > node.clientHeight + 1 && /^(auto|scroll)$/.test(css.overflowY)) scrollY = true;
    }
    if (scrollable) continue;
    measured++;
    const left = Math.max(0, -box.x), right = Math.max(0, box.x + box.width - innerWidth);
    const top = scrollY ? 0 : Math.max(0, -box.y);
    const bottom = scrollY ? 0 : Math.max(0, box.y + box.height - innerHeight);
    if (Math.max(left, right, top, bottom) < 3) continue;
    const label = (el.getAttribute("aria-label") || el.textContent || "").trim();
    cropped.push({id:box.id.slice(0,48), tag:box.tag, x:Math.round(box.x), width:Math.round(box.width),
                  ...(!box.id && label && label.length <= 80 ? {index:i, label} : {}),
                  left:Math.round(left), right:Math.round(right), y:Math.round(box.y), height:Math.round(box.height),
                  top:Math.round(top), bottom:Math.round(bottom)});
  }
  const shortLine = SHORT_LINE;
  return {width:innerWidth, height:innerHeight, measured, cropped, ...(shortLine ? {short_line:shortLine} : {})};
})()""".replace("CONTROL_STATUS", f"({CONTROL_STATUS})").replace("SHORT_LINE", SHORT_LINE)


async def _narrow_layout(cdp):
    """Resize the disposable page only after all input, capture and timing work has finished."""
    try:
        async with asyncio.timeout(2):
            await cdp.send("Emulation.setDeviceMetricsOverride", dict(
                width=320, height=568, deviceScaleFactor=1, mobile=True))
            await asyncio.sleep(.2)
            result = await cdp.evaluate(NARROW_UI)
        if cdp.errors or cdp.blocked:
            return {"unavailable": True, "errors": len(cdp.errors), "blocked": len(cdp.blocked)}
        if isinstance(result, dict) and (result.get("width"), result.get("height")) == (320, 568):
            return result
    except (ValueError, TimeoutError, WebSocketException, OSError):
        pass
    return {"unavailable": True}


FIND_MUTE_SELECTOR = """(() => {
  const statusOf = CONTROL_STATUS;
  for (const selector of ['[data-rj-mute]', '#mute']) {
    const active = [...document.querySelectorAll(selector)].filter(el => statusOf(el).interactable);
    if (active.length === 1) return selector;
    if (active.length > 1) break;
  }
  return null;
})()""".replace("CONTROL_STATUS", f"({CONTROL_STATUS})")


UI_TYPE = r"""(wide = false) => {
  const targets = '[data-rj-hud],[data-rj-touch],[data-rj-aux],button,[role=button],[role=status],small';
  const roots = document.querySelectorAll(targets + (wide ? ',[aria-live],dialog[open],article,footer,[role=note]' : ''));
  const modal = wide && document.querySelector('dialog:modal');
  const result = {sampled:0}, seen = new Set(), range = document.createRange();
  let remaining = 200;
  for (let index = 0; index < Math.min(roots.length, 48); index++) {
    const root = roots[index];
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_ALL);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      if (--remaining < 0) return {...result, truncated:true};
      if (node.nodeType !== Node.TEXT_NODE || seen.has(node)) continue;
      seen.add(node);
      const text = node.data.slice(0, 128).trim();
      if (!/[\p{L}\p{Nd}]/u.test(text)) continue;
      const parent = node.parentElement;
      if (modal && !parent.closest('dialog:modal')) continue;
      if (parent.closest('script,style,svg,canvas') || !parent.checkVisibility({checkOpacity:true,checkVisibilityCSS:true})) continue;
      if (wide && (parent.closest('kbd,small,[data-rj-aux],.rj-label') || text.length < 2)) continue;
      range.selectNodeContents(node);
      const rect = range.getBoundingClientRect();
      if (!rect.width || !rect.height || rect.right <= 0 || rect.bottom <= 0 || rect.left >= innerWidth || rect.top >= innerHeight) continue;
      const size = parseFloat(getComputedStyle(parent).fontSize);
      if (!Number.isFinite(size)) continue;
      const role = parent.closest('small,[data-rj-aux],.rj-label') ? 'auxiliary' : 'primary';
      result.sampled++;
      if (!result[role] || size < result[role].px) {
        result[role] = {px:size, id:(parent.id || root.id).slice(0,48), text:text.slice(0,32)};
      }
    }
  }
  if (roots.length > 48) result.truncated = true;
  return result;
}"""


OBSERVE = """(() => {
  const statusOf = CONTROL_STATUS;
  let state = null, stateError = '';
  const nonfinite = [];
  const walkNonFinite = (obj, path, depth, seen) => {
    if (depth > 5 || nonfinite.length >= 16 || !obj || typeof obj !== 'object' || seen.has(obj)) return;
    seen.add(obj);
    const keys = Array.isArray(obj)
      ? Array.from({length: Math.min(obj.length, 200)}, (_, i) => i)
      : Object.keys(obj).slice(0, 200);
    for (const k of keys) {
      if (nonfinite.length >= 16) break;
      const v = obj[k], p = path ? `${path}.${k}` : String(k);
      if (typeof v === 'number' && !Number.isFinite(v)) nonfinite.push(`${p}=${v}`);
      else if (v && typeof v === 'object') walkNonFinite(v, p, depth + 1, seen);
    }
  };
  try { if (typeof window.__ruojingInspect === 'function') {
    const inspected = window.__ruojingInspect();
    walkNonFinite(inspected, '', 0, new Set());
    const raw = JSON.stringify(inspected);
    if (raw.length <= 8000) state = JSON.parse(raw); else stateError = '观测状态超过 8000 字符';
  }} catch (e) { stateError = String(e).slice(0, 500); }
  const controls = [...document.querySelectorAll('button, [role=button], input')].slice(0, 30).map(statusOf);
  const hud = [...document.querySelectorAll('[data-rj-hud]')].slice(0, 24).map(statusOf);
  const uiNodes = [...new Set([...document.querySelectorAll('[data-rj-hud], button, [role=button], input')])].slice(0, 48);
  const uiBoxes = uiNodes.map(el => ({el, box: statusOf(el), modal: el.closest('dialog:modal')}))
    .filter(item => item.box.visible && item.box.width >= 2 && item.box.height >= 2);
  const labelOf = box => (box.id ? `#${box.id}` : (box.text || box.tag).trim().slice(0, 32) || box.tag);
  const uiOverlaps = [];
  for (let i = 0; i < uiBoxes.length && uiOverlaps.length < 12; i++) {
    for (let j = i + 1; j < uiBoxes.length && uiOverlaps.length < 12; j++) {
      const a = uiBoxes[i], b = uiBoxes[j];
      // A native modal deliberately covers the now-inert game. Still compare controls inside that modal.
      if (a.modal !== b.modal || a.el.contains(b.el) || b.el.contains(a.el)) continue;
      const w = Math.min(a.box.x + a.box.width, b.box.x + b.box.width) - Math.max(a.box.x, b.box.x);
      const h = Math.min(a.box.y + a.box.height, b.box.y + b.box.height) - Math.max(a.box.y, b.box.y);
      if (w <= 0 || h <= 0) continue;
      const minArea = Math.min(a.box.width * a.box.height, b.box.width * b.box.height);
      if (minArea > 0 && w * h * 4 >= minArea) {
        uiOverlaps.push({a: labelOf(a.box), b: labelOf(b.box), ratio: Number((w * h / minArea).toFixed(2))});
      }
    }
  }
  return {state, stateError, nonfinite, ui_overlaps: uiOverlaps, text:(document.body?.innerText || '').slice(0,4000), controls,
    device:{maxTouchPoints:navigator.maxTouchPoints,pointerCoarse:matchMedia('(pointer:coarse)').matches,
      hover:matchMedia('(hover:hover)').matches},
    viewport:{width:innerWidth,height:innerHeight}, overflow:document.documentElement.scrollWidth > innerWidth + 1,
    canvases:[...document.querySelectorAll('canvas')].slice(0,8).map(c => ({width:c.width,height:c.height})),
    canvas_rects:[...document.querySelectorAll('canvas')].slice(0,8).filter(c=>statusOf(c).visible)
      .map(c=>{
        // Pair backing and CSS sizes on the same node. The unfiltered list can include hidden caches.
        const box=c.getBoundingClientRect().toJSON(), css=getComputedStyle(c);
        if (css.objectFit==='fill' && css.transform==='none' && css.rotate==='none' &&
            c.clientWidth===c.offsetWidth && c.clientHeight===c.offsetHeight &&
            ['Left','Right','Top','Bottom'].every(side=>parseFloat(css['padding'+side])===0)) {
          box.bitmap=[c.width,c.height];
        }
        return box;
      }),
    ...(innerWidth <= 600 ? {mobile_type:(UI_TYPE)()} : {}), hud};
})()""".replace("CONTROL_STATUS", f"({CONTROL_STATUS})").replace("UI_TYPE", UI_TYPE)


MODEL_OBSERVE = """(() => {
  if (typeof window.__ruojingModelEvidence !== 'function') return null;
  try {
    const text = JSON.stringify(window.__ruojingModelEvidence());
    return text && text.length <= 64000 ? JSON.parse(text) : {error:'模型观测过大'};
  } catch (error) { return {error:String(error).slice(0,500)}; }
})()"""


SELF_TESTS = """(() => {
  const checks = [];
  const fail = message => checks.push({source:'self_test', label:'只读自检', passed:false, detail:message});
  function json(value) {
    const raw = JSON.stringify(value, (key, v) => {
      if (v === undefined || typeof v === 'function' || typeof v === 'symbol' ||
          (typeof v === 'number' && !Number.isFinite(v)) || (v && typeof v.then === 'function'))
        throw new Error('需要同步的 JSON 数据');
      return v;
    });
    if (new TextEncoder().encode(raw).length > 8192) throw new Error('数据超过 8 KiB');
    return raw;
  }
  function snapshot() {
    const state = window.__ruojingInspect();
    if (!state || typeof state !== 'object') throw new Error('缺少有效的只读快照');
    return json(state);
  }
  try {
    if (!('__ruojingSelfTests' in window)) return [];
    const before = snapshot();
    try {
      const items = JSON.parse(json(window.__ruojingSelfTests()));
      if (!Array.isArray(items) || items.length < 1 || items.length > 32)
        throw new Error('自检需要返回 1 到 32 条检查');
      const names = new Set();
      for (const item of items) {
        if (typeof item?.name !== 'string' || !item.name.trim() || item.name.length > 120 ||
            names.has(item.name) || typeof item.passed !== 'boolean' ||
            (item.detail !== undefined && typeof item.detail !== 'string')) {
          fail('自检项的名称、结果或说明无效');
        } else {
          names.add(item.name);
          checks.push({source:'self_test', label:item.name, passed:item.passed, detail:item.detail || ''});
        }
      }
    } catch (error) { fail(String(error).slice(0,400)); }
    if (snapshot() !== before) fail('自检改变了 __ruojingInspect() 快照');
  } catch (error) { fail(String(error).slice(0,400)); }
  return checks;
})()"""


def gameplay_checks(entry):
    return [check for check in entry.get("checks", []) if check.get("source") != "self_test"]


def long_task_issue(report):
    metrics = report.get("performance") or {}
    longest = metrics.get("max_long_task_ms") or 0
    if longest < 200:
        return ""
    index = metrics.get("max_long_task_step")
    steps = report.get("steps", [])
    detail = f"试玩主线程最长任务 {longest:g} ms，达到 200 ms 门槛"
    if type(index) is int and 0 <= index < len(steps):
        label = steps[index].get("action", {}).get("label", "")
        detail += f"（步骤 {index}「{label}」）"
    if forced := metrics.get("max_long_task_forced_layout_ms"):
        detail += f"，其中单次脚本的强制样式与布局耗时 {forced:g} ms"
    if audio := metrics.get("max_long_task_audio_context_ms"):
        detail += f"，合成器记录 AudioContext 创建耗时 {audio:g} ms"
        if audio >= longest / 2:
            detail += "。可在资源加载时 await audio.prepare()，仍由玩家手势启动声音；同时复测加载耗时和首个操作"
    return detail


CONTROL_SETTLE_SECONDS = 1.0
CONTROL_ANIMATING = """(() => {
  // A game control can reload the document. Its modules may still be mounting the new controls.
  if (document.readyState !== 'complete') return true;
  const nodes = new Set();
  for (const control of [...document.querySelectorAll('button, [role=button], input')].slice(0,30)) {
    for (let node=control;node;node=node.parentElement) nodes.add(node);
  }
  return [...nodes].some(node => node.getAnimations().some(animation =>
    animation.playState === 'running' && Number.isFinite(animation.effect?.getComputedTiming().endTime)));
})()"""


async def settle_controls(cdp, *, sample_by=None):
    """Wait for finite UI transitions. A scheduled observation can interrupt the wait."""
    deadline = time.perf_counter() + CONTROL_SETTLE_SECONDS
    while await cdp.evaluate(CONTROL_ANIMATING):
        now = time.perf_counter()
        if now >= deadline:
            return False
        if sample_by is not None and now >= sample_by:
            return None
        await asyncio.sleep(.05 if sample_by is None else min(.05, sample_by - now))
    return True


# The optional timestamp must never prevent a state read or enter its signature.
_LAB_OBSERVE = """[(() => {
  try { const t = performance.now(); if (Number.isFinite(t)) return t; } catch {}
  return null;
})(), """ + OBSERVE + "]"


def key_event(kind: str, name: str, shift: bool) -> dict:
    """shift：派发时 Shift 是否已被按住。Shift 自身按下时带修饰位，松开后不带，与真实键盘一致。"""
    key, code = KEYS[name]
    if shift and name != SHIFT:
        key = SHIFTED_DIGITS.get(key, key.upper() if len(key) == 1 else key)
    event = {"type": kind, "key": key, "code": name, "windowsVirtualKeyCode": code, "nativeVirtualKeyCode": code}
    if name == "Enter" and kind == "keyDown":
        # Chromium needs the carriage return to activate a focused native
        # button. Dispatch it with keyDown so preventDefault still cancels it.
        event["text"] = "\r"
    if shift or name == SHIFT and kind == "keyDown":
        event["modifiers"] = 8
    if name == SHIFT:
        event["location"] = 1
    return event


class _InputTimeline:
    """One monotonic clock per browser page. Dispatch times are not game response times."""
    origin = None
    observation_lead = .075

    def sample_deadline(self, steps, index):
        # Keep the usual observation and target checks before the next timed press.
        # An in-progress button transition must not move that press to a later window.
        if self.origin is not None and steps[index].at_ms is not None and index + 1 < len(steps):
            target = steps[index + 1].at_ms
            if target is not None:
                return self.origin + target / 1000 - self.observation_lead

    async def wait(self, target_ms, lead=0):
        if target_ms:
            deadline = self.origin + target_ms / 1000 - lead
            # The event loop can wake up one clock tick early on Windows.
            while (delay := deadline - time.perf_counter()) > .0001:
                await asyncio.sleep(delay)

    async def dispatch(self, entry):
        target = entry["action"]["at_ms"]
        await self.wait(target)
        now = time.perf_counter()
        if target == 0:
            self.origin = now
        actual = round((now - self.origin) * 1000)
        entry["dispatch"] = dict(target_ms=target, actual_ms=actual, late_ms=actual - target)


class _LabClock:
    """Advance only game time. CDP, loading, control checks and watchdogs stay on wall time."""

    def __init__(self, cdp):
        self.cdp = cdp
        self.now = 0

    async def install(self):
        source = (EDIT_ASSETS / "timeline.js").read_text("utf-8")
        await self.cdp.send("Page.addScriptToEvaluateOnNewDocument", {"source": (
            "if (self === top) {\n" + source + """
            const advance = window.__ruojingTimeline({clockOnly: true});
            delete window.__ruojingTimeline;
            Object.defineProperty(window, '__rjAdvanceLabClock', {value: advance});
        }""")})

    async def sleep(self, seconds):
        end = self.now + round(seconds * 1000)
        # Keep individual CDP calls bounded even with software WebGL rendering.
        while self.now < end:
            target = min(end, self.now + 100)
            tick = await self.cdp.evaluate(f"window.__rjAdvanceLabClock({target})", await_promise=True)
            if tick != {"at": target, "frames": target * 60 // 1000}:
                raise ValueError("虚拟时钟未能按 60 Hz 推进。")
            self.now = target


async def perform(cdp: CDP, step: PlayStep, *, on_input=None, trace=None, before_dispatch=None, observer_trace=None,
                  clock=None):
    sleep = clock.sleep if clock else asyncio.sleep
    held = []
    try:
        for index, name in enumerate(step.hold):
            held.append((name, SHIFT in step.hold[:index]))
            await cdp.send("Input.dispatchKeyEvent", key_event("keyDown", name, held[-1][1]))
        if held:
            await sleep(HOLD_LEAD_MS / 1000)
        blocked = await _act(cdp, step, SHIFT in step.hold, on_input, trace, before_dispatch, observer_trace,
                             sleep=sleep)
    finally:
        # 无论本步成功与否都松开，不能把按住的键留给后面的步骤。
        for name, shift in reversed(held):
            await cdp.send("Input.dispatchKeyEvent", key_event("keyUp", name, shift))
    await sleep(POST_STEP_MS / 1000)
    return blocked


async def _burst_input(cdp, step, capture, **options):
    """Request the first sample on dispatch, without waiting for the screenshot to release the input."""
    first = None

    def start_capture():
        nonlocal first
        first = asyncio.create_task(capture())

    try:
        blocked = await perform(cdp, step, on_input=start_capture, **options)
        return blocked, await first if first is not None else None
    except BaseException:
        if first is not None:
            first.cancel()
            await asyncio.gather(first, return_exceptions=True)
        raise


async def _act(cdp: CDP, step: PlayStep, shift: bool, on_input=None, trace=None, before_dispatch=None,
               observer_trace=None, *, key_delay=None, sleep=None):
    sleep = sleep or asyncio.sleep

    async def input_delay(delay=None):
        if on_input is not None:
            on_input()
        await (delay or sleep)(step.duration_ms / 1000)

    if step.action == "key":
        if before_dispatch:
            await before_dispatch()
        await cdp.send("Input.dispatchKeyEvent", key_event("keyDown", step.key, shift))
        try:
            await input_delay(key_delay)
        finally:
            await cdp.send("Input.dispatchKeyEvent", key_event("keyUp", step.key, shift))
    elif step.action in {"click", "touch"}:
        x, y = step.x, step.y
        if step.selector:
            expression = ("(() => {const es=[...document.querySelectorAll(" + json.dumps(step.selector) + ")];"
                "if(!es.length) return {error:'选择器未命中任何目标'};"
                "const states=es.map(" + CONTROL_STATUS + "), active=states.filter(s=>s.interactable);"
                "const index=" + json.dumps(step.selector_index) + ";"
                "if(index!==null) return active[index] || {error:'selector_index 超出可交互匹配范围',interactable:active.length};"
                "if(active.length===1) return active[0]; if(states.length===1) return states[0];"
                "return {error:'选择器需要唯一命中可交互目标',matches:states.length,interactable:active.length};})()")
            deadline = asyncio.get_running_loop().time() + CONTROL_SETTLE_SECONDS
            while True:
                position = await cdp.evaluate(expression)
                if position.get("interactable") is True:
                    break
                # Do not guess among available targets or hide an invalid index.
                if (position.get("error") and position.get("interactable", 0) > 0
                        or step.allow_blocked and not position.get("error")
                        or asyncio.get_running_loop().time() >= deadline):
                    break
                await asyncio.sleep(0.05)
            if position.get("error"):
                raise ValueError(json.dumps(position, ensure_ascii=False))
            if not position["interactable"]:
                if step.allow_blocked:
                    await sleep(step.duration_ms / 1000)
                    return position
                raise ValueError("目标不可交互（检查可见性、透明度、禁用状态与点击命中）：" +
                                 json.dumps(position, ensure_ascii=False))
            x, y = position["x"] + position["width"] / 2, position["y"] + position["height"] / 2
        viewport = await cdp.evaluate("({width:innerWidth,height:innerHeight})")
        if not (0 <= x < viewport["width"] and 0 <= y < viewport["height"]):
            raise ValueError("操作坐标超出当前视口")
        if trace is not None:
            trace["input_point"] = [x, y]
        if observer_trace is not None and step.selector and position.get("tag") == "button":
            # Evaluator only. Coordinates refer to the CSS viewport at dispatch.
            observer_trace["input_point"] = [x, y]
            observer_trace["input_button"] = [position["x"] * 1000 / viewport["width"],
                                               position["y"] * 1000 / viewport["height"],
                                               (position["x"] + position["width"]) * 1000 / viewport["width"],
                                               (position["y"] + position["height"]) * 1000 / viewport["height"]]
        if before_dispatch:
            await before_dispatch()
        if step.action == "touch":
            await cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
            try:
                if step.end_x is not None and step.end_y is not None:
                    if not (0 <= step.end_x < viewport["width"] and 0 <= step.end_y < viewport["height"]):
                        raise ValueError("触摸结束坐标超出当前视口")
                    await cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": step.end_x, "y": step.end_y}]})
                await input_delay()
            finally:
                await cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        else:
            mouse = {"x": x, "y": y, "button": step.button, "clickCount": 1, **({"modifiers": 8} if shift else {})}
            if step.button == "right":
                # 右键多用于格挡、瞄准这类按住的操作，所以按住整个时长再松开。
                await cdp.send("Input.dispatchMouseEvent", {"type": "mousePressed", "buttons": 2, **mouse})
                try:
                    await input_delay()
                finally:
                    await cdp.send("Input.dispatchMouseEvent", {"type": "mouseReleased", **mouse})
            else:
                await cdp.send("Input.dispatchMouseEvent", {"type": "mousePressed", **mouse})
                await cdp.send("Input.dispatchMouseEvent", {"type": "mouseReleased", **mouse})
                await input_delay()
    elif step.action == "wait":
        await sleep(step.duration_ms / 1000)


# Chromium 在 Windows 上可能把真正的浏览器进程移交给一个脱离父进程的新进程：
# 启动器随即以退出码 0 结束，既不继承 stderr 也不发布调试端口，端口稍后才由
# 被移交的进程写出。因此“启动器已退出”不能直接判为启动失败。
BROWSER_START_TIMEOUT = 15
BROWSER_EXIT_GRACE = 10
SCENARIO_TIMEOUT_SECONDS = 90
BROWSER_ARGS = ["--headless=new", "--remote-debugging-port=0", "--no-first-run", "--no-default-browser-check",
                "--disable-background-networking", "--disable-component-update", "--disable-extensions",
                "--no-proxy-server", "--disable-sync", "--enable-logging=stderr", "--v=0", "about:blank"]
PROBE_ARGS = ["--disable-gpu", "--use-angle=swiftshader", "--enable-unsafe-swiftshader",
              "--autoplay-policy=no-user-gesture-required"]


def _launch_args(browser: str, profile: str, extra: tuple[str, ...] = ()) -> list[str]:
    return [browser, *extra, f"--user-data-dir={profile}", *BROWSER_ARGS]


def _spawn_options() -> dict:
    if os.name == "nt":
        return {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


async def _stop_browser(process):
    if process is None:
        return
    try:
        if process.returncode is None:
            try:
                await asyncio.wait_for(process.wait(), 3)
            except TimeoutError:
                await kill_tree(process)
                await process.wait()
    finally:
        await stop_job(process)


async def _debug_port(profile: Path, process, browser: str, log: Path) -> list[str]:
    """Wait for DevToolsActivePort, tolerating a launcher that hands off and exits first."""
    loop = asyncio.get_running_loop()
    alive_deadline = loop.time() + BROWSER_START_TIMEOUT
    exited_at = None
    while True:
        try:
            lines = (profile / "DevToolsActivePort").read_text().splitlines()
        except (FileNotFoundError, PermissionError):
            # Chromium may briefly hold this file while publishing its port on Windows.
            lines = []
        if len(lines) >= 2:
            if exited_at is not None:
                # Keep this visible in core.log: it explains otherwise puzzling exit codes.
                print(f"[playtest] 浏览器启动器以退出码 {process.returncode} 结束，"
                      f"移交后的浏览器在 {loop.time() - exited_at:.1f}s 后发布调试端口", file=sys.stderr, flush=True)
            return lines
        now = loop.time()
        if process.returncode is not None:
            if process.returncode != 0:
                # 非零退出是真失败，保持原来的快速报错。
                raise ValueError(_browser_start_error(browser, log, process.returncode))
            if exited_at is None:
                exited_at = now
            elif now - exited_at >= BROWSER_EXIT_GRACE:
                raise ValueError(_browser_start_error(browser, log, process.returncode))
        elif now >= alive_deadline:
            raise ValueError(_browser_start_error(browser, log, None))
        await asyncio.sleep(0.1)


def _browser_start_error(browser: str, log: Path, code: int | None) -> str:
    try:
        with log.open("rb") as stream:
            stream.seek(0, 2)
            stream.seek(max(0, stream.tell() - 3000))
            tail = stream.read().decode("utf-8", "replace").strip()
    except OSError:
        tail = ""
    status = f"退出码 {code}" if code is not None else "等待调试端口超时"
    return (f"试玩浏览器启动失败（{status}）；浏览器：{browser}。\n"
            + (tail or "浏览器未输出诊断日志；请检查浏览器路径、系统权限及安全软件拦截。"))


def _verified_play_phase(scenario, steps, index, phase):
    """A custom in-game phase needs a confirmed start and continuous same-phase observations."""
    if phase == "playing":
        return True
    if not isinstance(phase, str) or not phase.strip() or phase.casefold().strip() in {
        "title", "menu", "paused", "pause", "won", "lost", "ending", "ended", "over", "gameover", "result"
    }:
        return False
    for position in range(index - 1, -1, -1):
        step, row = scenario.steps[position], steps[position]
        spec, check = step.expect, row.get("check") or {}
        if (row.get("reloaded") or row.get("blocked_input") or row.get("error")
                or _state_value(row.get("observation") or {}, "phase") != phase
                or (spec and (spec.area == "ending" or not check.get("passed")))):
            return False
        if spec and spec.area in {"start", "restart"}:
            return (step.action in DEVICE_INPUTS[scenario.device] and not step.allow_blocked
                    and spec.source == "state" and spec.path == "phase" and spec.operator == "equals"
                    and spec.value == phase == check.get("actual") and confirmed_change(check))
    return False


def verified_custom_play_frame(scenario, steps, index, state):
    """For a custom phase, require a real start and uninterrupted evidence through the pictured action."""
    if not isinstance(state, dict) or type(index) is not int or not 0 <= index < min(len(steps), len(scenario.steps)):
        return False
    phase = state.get("phase")
    if not isinstance(phase, str) or phase.strip().casefold() in {
        "intro", "cover", "end", "done", "complete", "completed", "results", "game_over"
    }:
        return False
    action = scenario.steps[index]
    row = steps[index]
    if (row.get("index") != index or (row.get("observation") or {}).get("state") != state
            or not action.expect or action.expect.area not in {"controls", "progress"}
            or not (row.get("check") or {}).get("passed")):
        return False
    # The verifier inspects steps strictly before its cursor. Include this step as well.
    return _verified_play_phase(scenario, steps, index + 1, phase)


def _observed_restart(scenario, steps, index, expect, previous, phase):
    """Reuse a verified ending and restart for a gain earned by successive different inputs."""
    core = scenario.steps[index]
    current = _state_value(steps[index].get("observation") or {}, expect.path)
    if (type(previous) not in (int, float) or type(current) not in (int, float) or current <= previous
            or current != steps[index]["check"]["actual"] or core.action not in DEVICE_INPUTS[scenario.device]):
        return []
    rearm, ending = [], None
    advanced = False
    for position in range(index + 1, min(len(steps), len(scenario.steps))):
        following, row = scenario.steps[position], steps[position]
        spec, check = following.expect, row.get("check") or {}
        player_input = following.action in DEVICE_INPUTS[scenario.device]
        if (row.get("error") or row.get("blocked_input") or row.get("reloaded") or row.get("index") != position
                or row.get("action") != following.model_dump()
                or following.hold or following.at_ms is not None or following.allow_blocked
                or (not player_input and following.action not in {"wait", "inspect"})
                or (spec and not check.get("passed"))):
            return []
        observed = row.get("observation") or {}
        stage = _state_value(observed, "phase")
        value = _state_value(observed, expect.path)
        if not isinstance(stage, str) or not stage or type(value) not in (int, float):
            return []
        # Keep the entire contiguous segment, including observation steps. Its
        # assertions, timings, source indices and cost must agree with the main run.
        move = following.model_copy(update=dict(purpose=None, burst=False, capture=False, framing=[],
            expect=spec.model_copy(update=dict(check_id=None, criterion_id=None)) if spec else None))
        if spec and spec.area == "restart":
            if (not advanced or not ending or not player_input or stage != phase or value != previous
                    or spec.source != "state" or spec.path != "phase" or spec.operator != "equals"
                    or spec.value != phase or check.get("previous") != ending or check.get("actual") != phase):
                return []
            verify = Expectation(area=expect.area, path=expect.path, value=previous)
            return [*rearm, move.model_copy(update=dict(expect=verify))]
        if ending and stage != ending:
            return []
        if player_input:
            if (ending or not spec or spec.source != "state" or spec.path != expect.path
                    or spec.area not in {"controls", "progress"} or not confirmed_change(check)
                    or check["previous"] != current or check["actual"] != value or value <= current):
                return []
            # If an ordinary repeat already worked, keep the short trial.
            if not advanced and _same_audio_input(core, following):
                return []
            advanced, current = True, value
        elif value != current:
            return []
        if spec and spec.area == "ending" and spec.source == "state" and spec.path == "phase":
            if (spec.operator != "equals" or spec.value != stage or check.get("actual") != stage
                    or stage.strip().casefold() in {"pause", "paused", "menu", "title"} or stage == phase):
                return []
            ending = stage
        rearm.append(move)
    return []


def _observed_rearm(scenario, steps, index):
    """Use a verified return move or a short observed ending/restart, never a state reset."""
    action = scenario.steps[index]
    expect = action.expect
    entry = steps[index]
    if (not expect or expect.source != "state" or expect.area not in {"controls", "progress"} or action.hold
            or action.at_ms is not None
            or entry.get("reloaded") or entry.get("blocked_input") or entry.get("error")
            or index + 1 >= min(len(steps), len(scenario.steps))):
        return []
    observed = entry.get("observation") or {}
    phase = _state_value(observed, "phase")
    if not _verified_play_phase(scenario, steps, index, phase):
        return []
    previous = entry["check"]["previous"]
    empty_slot = entry["check"].get("previous_null") is True or previous == ""
    rearm = []
    finished = False
    for position in range(index + 1, min(index + 5, len(steps), len(scenario.steps))):
        following, row = scenario.steps[position], steps[position]
        check = following.expect
        # A turn-based route can leave time for animation before the verified
        # return move. Replay that exact wait and check the resource again.
        if following.action == "wait" and position == index + 1 and not empty_slot:
            settled = row.get("observation") or {}
            stable = Expectation(area=expect.area, path=expect.path, operator="unchanged")
            if (check or following.hold or following.at_ms is not None or following.allow_blocked
                    or following.capture or following.burst or following.purpose or following.framing
                    or row.get("error") or row.get("blocked_input") or row.get("reloaded") or row.get("check")
                    or row.get("action") != following.model_dump() or row.get("index") != position
                    or settled.get("state") != observed.get("state")
                    or not check_expectation(stable, observed, settled)["passed"]):
                break
            rearm.append(following.model_copy(update=dict(expect=stable)))
            continue
        if (following.action not in {"key", "click", "touch"} or following.allow_blocked or following.hold
                or following.at_ms is not None
                or row.get("error") or row.get("blocked_input") or row.get("reloaded")
                or not check or check.source != "state" or check.operator == "unchanged"
                or not confirmed_change(row.get("check") or {})):
            break
        restored = row.get("observation") or {}
        playing = _state_value(restored, "phase") == phase
        move = following.model_copy(update=dict(purpose=None, burst=False, capture=False, framing=[],
            expect=check.model_copy(update=dict(check_id=None, criterion_id=None))))
        if not empty_slot:
            if not playing or check.area not in {"controls", "progress"} or type(previous) not in (int, float, str, bool):
                break
            verify = Expectation(area=expect.area, path=expect.path, value=previous)
            if confirmed_change(check_expectation(verify, observed, restored)):
                return [*rearm, move.model_copy(update=dict(expect=verify))]
            break
        # A one-use choice may only become available again after an actual replay.
        rearm.append(move)
        if finished:
            if check.area == "restart" and playing and _state_value(restored, expect.path, object()) == previous:
                return rearm
            break
        finished = check.area == "ending"
        if finished and _state_value(restored, "phase") not in ("won", "lost", "ending", "ended"):
            break
        if not finished and (not playing or check.area not in {"controls", "progress"}):
            break
    # Prefer a short return move. Only a one-way gain falls back to the observed ending and restart.
    if not empty_slot:
        return _observed_restart(scenario, steps, index, expect, previous, phase)
    return []


def _rearm_gap(scenario, main, index, trial):
    """Locate a single omitted input before restart. Never rewrite a configured audio trial."""
    rearm = scenario.audio_check.rearm_steps if scenario.audio_check else []
    inputs = DEVICE_INPUTS[scenario.device]
    if not rearm or any(s.at_ms is not None or s.hold or s.allow_blocked
                        or s.action not in inputs | {"wait", "inspect"} for s in [*scenario.steps, *rearm]):
        return
    muted = next((s for s in trial if s["action"].get("purpose") == "muted_core"), None)
    if (not muted or muted.get("error") or muted.get("blocked_input")
            or not confirmed_change(muted.get("check") or {})
            or not confirmed_change(main[index].get("check") or {})):
        return
    levels = (muted.get("runtime") or {}).get("audio_peak") or {}
    if set(levels) != {"music", "sfx"} or max(levels.values()) >= .001:
        return

    # A different route is legitimate. Only suggest an insertion if the entire
    # input sequence, including the setup for the next core, otherwise agrees.
    start = ending = restart = None
    for i, row in enumerate(main):
        action, check = scenario.steps[i], row.get("check") or {}
        if (row.get("index") != i or row.get("error") or row.get("blocked_input") or row.get("reloaded")
                or (action.expect and not check.get("passed"))):
            return
        if (not check.get("passed") or check.get("source") != "state" or check.get("path") != "phase"
                or check.get("operator") != "equals"):
            continue
        if i < index and check["area"] == "start" and action.action in inputs and confirmed_change(check):
            start = i
        if i > index and check["area"] == "ending":
            ending = i
        if i > index and check["area"] == "restart":
            if (start is None or ending is None or action.action not in inputs or not confirmed_change(check)
                    or check["previous"] != main[ending]["check"]["actual"]
                    or check["actual"] != main[start]["check"]["actual"]):
                return
            restart = i
            break
    if restart is None:
        return
    expected = [i for i in (*range(index + 1, restart + 1), *range(start + 1, index))
                if scenario.steps[i].action in inputs]
    actual = [i for i, step in enumerate(rearm) if step.action in inputs]
    if len(expected) != len(actual) + 1:
        return
    gap = next((j for j, (a, b) in enumerate(zip(expected, actual))
                if not _same_audio_input(scenario.steps[a], rearm[b])), None)
    if (gap is None or expected[gap] >= restart
            or any(not _same_audio_input(scenario.steps[a], rearm[b])
                   for a, b in zip(expected[gap + 1:], actual[gap:]))):
        return
    missing = expected[gap]
    step = scenario.steps[missing]
    if not confirmed_change(main[missing].get("check") or {}) or not (step.selector or step.action == "key"):
        return
    first_difference = muted["index"] + 1 + actual[gap]
    if len(trial) <= first_difference or any(s.get("error") or s.get("blocked_input")
            or s.get("check") and not s["check"]["passed"] for s in trial[:first_difference]):
        return
    # Missing rearm input can prevent a later rearm action or leave the restored
    # core ineffective. It does not explain failure of the sound toggle itself.
    failure = next((s for s in trial[first_difference:] if s.get("error") or s.get("blocked_input")
                    or s.get("check") and not s["check"]["passed"]
                    or s["action"].get("purpose") == "core" and not confirmed_change(s.get("check") or {})), None)
    if not failure:
        return
    if failure["index"] > muted["index"] + len(rearm):
        check = failure.get("check") or {}
        if (failure["action"].get("purpose") != "core" or failure.get("error") or failure.get("blocked_input")
                or check.get("source") != "state" or check.get("previous") is None
                or check["previous"] != check.get("actual")):
            return
    return dict(source_step=missing, before_rearm_step=actual[gap], restart_step=restart,
                input=step.model_dump(include={"action", "key"} if step.action == "key"
                                      else {"action", "selector", "selector_index"}, exclude_none=True))


def audio_recheck(scenario: PlayScenario, report: dict):
    """Build a separate trial from verified player inputs, never edit the stored walkthrough."""
    trial = report.get("audio_trial") or {}
    issue = trial.get("issue") or {}
    if (not report.get("ok") or report.get("evidence_scope") or not scenario.auto_audio()
            or scenario.visual_setup or scenario.standalone or scenario.entry != "index.html"
            or report.get("device") != scenario.device or trial.get("device") != scenario.device
            or trial.get("mode") != "configured" or trial.get("ok") is not False
            or issue.get("reason") != "input_unconfirmed" or not issue.get("rearm_gap")
            or scenario_key(report.get("scenario")) != scenario_key(scenario.model_dump())
            or len(report.get("steps", ())) != len(scenario.steps)):
        return
    index, _ = scenario.audio_route()
    if index != trial.get("source_step"):
        return
    gap = _rearm_gap(scenario, report["steps"], index, trial["steps"])
    if not gap or gap != issue["rearm_gap"]:
        return
    payload = scenario.model_dump()
    step = scenario.steps[gap["source_step"]].model_dump(
        exclude={"purpose", "expect", "capture", "burst", "framing"})
    payload["audio_check"]["rearm_steps"].insert(gap["before_rearm_step"], step)
    candidate = PlayScenario.model_validate(payload)
    candidate.audio_route()  # Reapply the combined step and duration limits.
    return candidate


def _infer_audio_route(scenario, steps, candidates, extra_pages):
    """Only replay a toggle that a player could reach before an effective core input."""
    reachable = [i for i in candidates if steps[i].get("mute_selector")]
    if not reachable:
        return None, dict(stage="mute", step_index=candidates[0], reason="mute_control_unavailable", next_action="replay",
                          detail="核心输入前未找到唯一可操作的 [data-rj-mute] 或 #mute，可在 audio_check.mute_selector 指定静音控件。")
    index = next((i for i in reachable if confirmed_change(steps[i].get("check") or {})), None)
    if index is None:
        return None, dict(stage="muted_core", step_index=reachable[0], reason="input_unconfirmed", next_action="replay",
                          detail="核心输入没有产生已确认的变化，请给有效操作添加 core 和玩法断言后重放。")
    if extra_pages < 1:
        return None, dict(stage="mute", step_index=index, reason="page_budget", next_action="replay",
                          detail="当前试玩余量只有主路线一页，音频复测还需一页。可用 audio_check 显式预留复测页。")
    options = AudioCheck(mute_selector=steps[index]["mute_selector"], core_step_index=index)
    if rearm := _observed_rearm(scenario, steps, index):
        # An optional return move must never crowd out an otherwise affordable trial.
        with contextlib.suppress(ValueError):
            return scenario.audio_route(options.model_copy(update={"rearm_steps": rearm})), None
    try:
        plan = scenario.audio_route(options)
    except ValueError as exc:
        return None, dict(stage="mute", step_index=index, reason="route_budget", next_action="replay", detail=str(exc))
    return plan, None


def _timed_outcome(page):
    # Keep asserted values and discrete outcomes. Clocks and animation progress
    # can legitimately differ between the two pages.
    checks = [{key: check.get(key) for key in ("step", "path", "source", "actual", "passed")}
              for check in page["checks"]]
    states = []
    for row in page["steps"]:
        state = row.get("observation", {}).get("state")
        states.append({k: state[k] for k in ("phase", "score", "hits", "misses", "combo", "best", "ending", "result")
                       if isinstance(state, dict) and k in state and type(state[k]) in (bool, int, float, str)})
    return dict(checks=checks, states=states, actions=page.get("input_actions", []))


def _timed_contacts(page):
    contacts = {}
    for index, row in enumerate(page["steps"]):
        if isinstance(received := row.get("input_state"), dict):
            # A retry one frame after landing may have the same final phase.
            # Compare the contact at keydown, not absolute animation clocks.
            at_input = {k: received[k] for k in ("grounded", "isGrounded", "onGround", "on_ground",
                                                "phase", "status", "screen", "justLanded") if k in received}
            landed = received.get("lastLandingFrame", received.get("landedFrame"))
            if type(landed) is int and type(received.get("frame")) is int:
                at_input["landing_frame"] = received["frame"] == landed >= 0
            contacts[str(index)] = at_input
    return contacts


def _timed_assertion_failed(page):
    """Use the reserved capture page only for an on-time, observed input failure."""
    from .playtest_evidence import LATE_MS

    if (page["ok"] or page.get("errors") or page.get("blocked_inputs") or page.get("blocked_requests")
            or page.get("nonfinite_state")):
        return False
    failed = {check.get("step") for check in page["checks"] if not check.get("passed")}
    on_time = {t["step"] for t in page.get("input_timing", ()) if 0 <= t.get("late_ms", LATE_MS) < LATE_MS
               and t.get("actual_ms") is not None}
    return bool(failed) and failed <= on_time


def _join_timed_pages(inputs, frames):
    first, second = _timed_outcome(inputs), _timed_outcome(frames)
    consistent = frames["ok"] if inputs["ok"] else _timed_assertion_failed(inputs) and _timed_assertion_failed(frames)
    same_outcome = bool(consistent and not frames.get("blocked_inputs") and not frames.get("blocked_requests")
                        and scenario_key(first) == scenario_key(second))
    aligned = same_outcome and scenario_key(_timed_contacts(inputs)) == scenario_key(_timed_contacts(frames))
    inputs["browser_runs"] = 2
    inputs["capture_trial"] = dict(aligned=aligned, input_timing=frames.get("input_timing", []),
                                   outcome=second, errors=frames["errors"],
                                   blocked=bool(frames.get("blocked_inputs") or frames.get("blocked_requests")))
    if not aligned:
        if not inputs["ok"]:
            # The first failure remains actionable without a corroborating frame.
            return
        if same_outcome:
            inputs["capture_trial"]["contact_mismatch"] = True
        mismatches = [i for i, (a, b) in enumerate(zip(first["states"], second["states"]))
                      if "observation" in frames["steps"][i] and scenario_key(a) != scenario_key(b)]
        mismatches.extend(b["step"] for a, b in zip(first["checks"], second["checks"])
                          if type(b["step"]) is int and scenario_key(a) != scenario_key(b))
        inputs["capture_trial"]["first_difference"] = min(mismatches, default=None)
        if frames["errors"]:
            # _run_page appends the step before dispatch. A connection loss
            # can leave one final step without an observation.
            observed = len(second["states"])
            if observed and "observation" not in frames["steps"][-1]:
                observed -= 1
            actual = dict(second, states=second["states"][:observed])
            prefix = {key: first[key][:len(items)] for key, items in actual.items()}
            inputs["capture_trial"]["matching_prefix"] = (
                all("observation" in step for step in frames["steps"][:observed])
                and scenario_key(actual) == scenario_key(prefix))
        inputs["ok"] = False
        inputs["errors"].append("定时玩法与截图复测结果不一致，未合并截图。请核对取证延迟和两次断言。")
        return
    inputs["screenshots"] = frames["screenshots"]
    for key in ("burst", "narrow_layout", "warnings"):
        if key in frames:
            inputs[key] = frames[key]
    for step, frame in zip(inputs["steps"], frames["steps"], strict=True):
        if frame.get("screenshot"):
            step["screenshot"] = frame["screenshot"]


async def run_scenario(browser: str, game_dir: Path, output: Path, scenario: PlayScenario, *,
                       production=False, require_performance=True, require_audio: bool | None = None,
                       extra_pages=2, split_timing=True, **options) -> dict:
    eligible = (production and scenario.entry == "index.html" and not scenario.standalone and not scenario.visual_setup
                and not options.get("first_screen_only") and options.get("recording") is None)
    split = eligible and split_timing and scenario.timed_capture() and options.get("capture_frames", True)
    if split and scenario.seed is None:
        scenario = scenario.model_copy(update={"seed": 123})
    audio_plan = scenario.audio_route() if eligible and require_audio is not False and scenario.auto_audio() else None
    if split:
        if extra_pages < 1 + int(bool(audio_plan)):
            raise ValueError("定时玩法验证和截图取证需分别预留页面")
        extra_pages -= 1
    if audio_plan and extra_pages < 1:
        raise ValueError("音频复测需要一次额外试玩额度")
    # Catalog/standalone replays without a production policy only run configured trials.
    discover = (scenario.audio_core_indices() if eligible and require_audio is True and scenario.audio_check is None
                and not scenario.has_manual_audio() else ())
    peak = next((i for i, s in enumerate(scenario.steps) if s.purpose == "peak"), None)
    performance = eligible and require_performance and peak is not None
    hashes = None
    if split or audio_plan or performance or (discover and extra_pages > 0):
        from .playtest_assets import source_manifest
        hashes = await asyncio.to_thread(source_manifest, game_dir)
    if split:
        inputs = scenario.model_copy(update={"record": None})
        result = await _run_page(browser, game_dir, output / "input-check", inputs, production=True,
                                 require_performance=require_performance, file_hashes=hashes, detect_mute_at=discover,
                                 **{**options, "capture_frames": False, "narrow_layout": False})
        capture_failure = options.get("trace_controls") and _timed_assertion_failed(result)
        if (result["ok"] or capture_failure) and not result.get("blocked_inputs") and not result.get("blocked_requests"):
            frames = await _run_page(browser, game_dir, output, scenario, production=True,
                                     require_performance=False, file_hashes=hashes, **options)
            _join_timed_pages(result, frames)
            if "recording" in frames and result["ok"]:
                result["recording"] = frames["recording"]
        else:
            result["ok"] = False
    else:
        result = await _run_page(browser, game_dir, output, scenario, production=production,
                                 require_performance=require_performance, file_hashes=hashes, detect_mute_at=discover, **options)
    if not result["ok"]:
        return result
    if discover:
        audio_plan, issue = _infer_audio_route(scenario, result["steps"], discover, extra_pages)
        if issue:
            result["audio_check_skipped"] = issue

    async def replay(name, route, **settings):
        nonlocal extra_pages
        extra_pages -= 1
        result["browser_runs"] = result.get("browser_runs", 1) + 1
        start = time.monotonic()
        page = await _run_page(browser, game_dir, output / name, route, production=True, file_hashes=hashes,
                               allowed_files=options.get("allowed_files"), initial_storage=options.get("initial_storage"),
                               reload_before=options.get("reload_before"), source_locations=False,
                               capture_frames=False, require_performance=False, **settings)
        page["elapsed_ms"] = round((time.monotonic() - start) * 1000)
        return page

    if audio_plan:
        index, route = audio_plan
        page = await replay("audio-check", route)
        steps = [{k: s[k] for k in ("index", "action", "runtime", "check", "blocked_input", "error", "dispatch") if k in s}
                 for s in page["steps"]]
        main_check = result["steps"][index].get("check") or {}
        issue = trial_issue(steps, main_check, page)
        if (issue and issue["reason"] == "input_unconfirmed" and scenario.audio_check
                and (gap := _rearm_gap(scenario, result["steps"], index, steps))):
            target = gap["input"].get("selector") or gap["input"]["key"]
            issue["rearm_gap"] = gap
            issue["detail"] = (f"与已通过的主路相比，重开前少一次输入。若要复走主路，请在 audio_check.rearm_steps"
                               f"[{gap['before_rearm_step']}] 前补主路第 {gap['source_step']} 步 {target!r}"
                               "（下标从 0 开始），核对等待时间后重测静音和恢复。" + issue["detail"])
        result["audio_trial"] = dict(source_step=index, mode="detected" if discover else "configured",
                                     device=scenario.device, elapsed_ms=page["elapsed_ms"],
                                     ok=issue is None, steps=steps, errors=page["errors"], issue=issue)
        if "input_timing" in page:
            result["audio_trial"]["input_timing"] = page["input_timing"]
        if discover and scenario.steps[index].at_ms is None:
            count = sum(step.purpose is None for step in route.steps[index:])
            if count:
                result["audio_trial"]["rearm_source_steps"] = list(range(index + 1, index + count + 1))
    metrics = result.get("performance", {})
    if (performance and extra_pages > 0 and metrics.get("available") and
            not metrics.get("frames", {}).get("sufficient_sample")):
        prefix = [s.model_copy(update=dict(capture=False, burst=False)) for s in scenario.steps[:peak + 1]]
        route = scenario.trial_scenario(prefix)
        used_steps = len(scenario.steps) + (len(audio_plan[1].steps) if audio_plan else 0)
        used_ms = scenario.step_budget_ms() + (audio_plan[1].step_budget_ms() if audio_plan else 0)
        budget = scenario.max_step_ms - used_ms - route.step_budget_ms()
        if budget > 0 and used_steps + len(route.steps) <= (64 if isinstance(scenario, ReplayScenario) else 40):
            page = await replay("peak-sample", route, peak_budget_ms=budget)
            result["performance_trial"] = dict(source_step=peak, ok=page["ok"], errors=page["errors"],
                                               elapsed_ms=page["elapsed_ms"], performance=page.get("performance", {}))
    return result


async def _run_page(browser: str, game_dir: Path, output: Path, scenario: PlayScenario, *,
                       allowed_files=None, first_screen_only=False, production=False, dependency_trace=None,
                       recording=None, initial_storage: dict[str, str] | None = None,
                       reload_before: str | None = None, source_locations: bool = True,
                       require_performance: bool = True, file_hashes=None, capture_frames=True, peak_budget_ms=0,
                       detect_mute_at=(), slide_choice=False, stop_at_ending=False, strategy_move=None,
                       teaching_window=None, probe_goals=None, narrow_layout=False, measure_text_wrap=False,
                       mind_loop=None, mind_motion=False, player_observer=False, trace_controls=False,
                       measure_peak_only=False, boundary_probe=None, lab_timing=False, lab_virtual_clock=False) -> dict:
    steps = scenario.steps
    if lab_virtual_clock and (not lab_timing or production or scenario.seed is None or scenario.record
                              or scenario.visual_setup or scenario.audio_check or scenario.standalone
                              or recording is not None or reload_before is not None or first_screen_only
                              or any(s.at_ms is not None or s.burst or s.expect or s.allow_blocked for s in steps)):
        raise ValueError("虚拟时钟仅用于固定种子、非定时的自主探索预演。")
    if boundary_probe is not None and (production or capture_frames or any(s.at_ms is not None for s in steps)):
        raise ValueError("边界对照只用于独立的非定时诊断页面。")
    peak_step = next((i for i, s in enumerate(steps) if s.purpose == "peak"), None) if measure_peak_only else None
    slide_indices = slide_frames(steps) if slide_choice else set()
    if strategy_move is not None:
        slide_indices.update((strategy_move - 1, strategy_move))
    entry = safe_join(game_dir, scenario.entry).relative_to(game_dir.resolve()).as_posix()
    output.mkdir(parents=True, exist_ok=True)
    result = {"name": scenario.name, "device": scenario.device, "entry": entry, "standalone": scenario.standalone,
              "ok": False, "evaluated": False, "steps": [], "checks": [],
              "screenshots": [], "errors": [], "blocked_requests": [], "input_actions": [], "console_logs": []}
    process = None
    with tracked_profile(result) as profile, game_server(game_dir, only_file=entry if scenario.standalone else None,
            allowed_files=allowed_files, dependency_trace=dependency_trace, file_hashes=file_hashes) as origin, (output / "browser.log").open("wb") as browser_log:
        try:
            process = await start_process(
                *_launch_args(browser, profile, tuple(PROBE_ARGS)), stdout=asyncio.subprocess.DEVNULL, stderr=browser_log,
                env=child_environment(), keep_descendants=True, **_spawn_options())
            timeout = SCENARIO_TIMEOUT_SECONDS
            if isinstance(scenario, ReplayScenario):
                # Slow 3D replays spend time loading WebGL and capturing frames in addition to the scripted waits.
                timeout = 2 * SCENARIO_TIMEOUT_SECONDS + scenario.step_budget_ms() / 1000
            # Edge may hand off to another process before it exposes a tab. Bound the
            # launcher and CDP setup separately from the game loading and input budget.
            lines = await _debug_port(Path(profile), process, browser, output / "browser.log")
            async with asyncio.timeout(BROWSER_START_TIMEOUT) as scenario_timeout:
                # PNG is already compressed. Recompressing its base64 representation
                # on loopback can delay subsequent input dispatch by a whole beat.
                async with connect(f"ws://127.0.0.1:{int(lines[0])}{lines[1]}", max_size=16_000_000,
                                   proxy=None, compression=None) as socket:
                    cdp = CDP(socket, dependency_trace)
                    cdp.origin = origin
                    performance = PerformanceProbe(cdp)
                    clock = _LabClock(cdp) if lab_virtual_clock else None
                    performance.measure_inputs = (lab_timing and not clock and not production and scenario.device == "desktop"
                                                  and not any(s.at_ms is not None or s.hold for s in steps))
                    temporal = None
                    motion_task = None
                    try:
                        target = await cdp.send("Target.createTarget", {"url": "about:blank"}, session=False)
                        session = await cdp.send("Target.attachToTarget", {"targetId": target["targetId"], "flatten": True}, session=False)
                        cdp.session = session["sessionId"]
                        await cdp.send("Browser.setDownloadBehavior", {"behavior": "deny"}, session=False)
                        for domain in ("Page", "Runtime", "Network"):
                            await cdp.send(domain + ".enable")
                        await cdp.send("Fetch.enable", {"patterns": [{"urlPattern": "*"}]})
                        mobile = scenario.device == "mobile"
                        width, height = (390, 844) if mobile else (1440, 900)
                        width, height = scenario.width or width, scenario.height or height
                        result["capture_environment"] = dict(width=width, height=height, device_scale_factor=1,
                                                             seed=scenario.seed, touch_emulation_enabled=mobile)
                        await cdp.send("Emulation.setDeviceMetricsOverride", {"width": width, "height": height,
                            "deviceScaleFactor": 1, "mobile": mobile})
                        await cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": mobile, "maxTouchPoints": 1})
                        if scenario.seed is not None:
                            await cdp.send("Page.addScriptToEvaluateOnNewDocument", {"source":
                                "(() => { let s=" + str(scenario.seed) + "; Object.defineProperty(window,'__ruojingSeed',{value:s});"
                                "Math.random=()=>{s=(Math.imul(s,1664525)+1013904223)>>>0;return s/4294967296;}; })();"})
                        if clock:
                            await clock.install()
                            result["capture_environment"]["virtual_clock"] = LAB_CLOCK
                        if production:
                            await cdp.send("Page.addScriptToEvaluateOnNewDocument", {
                                "source": Path(__file__).with_name("game_probe.js").read_text("utf-8")})
                        trace_keys = source_locations and any(s.action == "key" or s.hold for s in steps)
                        key_definitions = {}
                        if trace_keys:
                            await cdp.send("Page.addScriptToEvaluateOnNewDocument", {
                                "source": Path(__file__).with_name("key_source_probe.js").read_text("utf-8")})
                        storage_script = None
                        if initial_storage:
                            # Only fixed, trusted benchmark inputs can seed the isolated origin.
                            source = (f"if (self === top && location.origin === {json.dumps(origin)}) "
                                      f"for (const [key, value] of Object.entries({json.dumps(initial_storage)})) "
                                      "localStorage.setItem(key, value);")
                            storage_script = (await cdp.send("Page.addScriptToEvaluateOnNewDocument", {"source": source}))["identifier"]
                        if dependency_trace is not None:
                            result["capture_environment"]["dependency_trace"] = True
                            await dependency_trace.start(cdp)
                        scenario_timeout.reschedule(asyncio.get_running_loop().time() + timeout)
                        await cdp.send("Page.navigate", {"url": origin + "/" + quote(entry, safe="/")})
                        result["evaluated"] = True
                        async def wait_for_document(previous_origin=None):
                            for _ in range(100):
                                ready = await cdp.evaluate("document.readyState") == "complete"
                                if ready and await cdp.evaluate("location.origin") == origin:
                                    if previous_origin is None or await cdp.evaluate("performance.timeOrigin") != previous_origin:
                                        return
                                await asyncio.sleep(0.1)
                            raise ValueError("游戏页面未能完成加载")
                        await wait_for_document()
                        if storage_script:
                            await cdp.send("Page.removeScriptToEvaluateOnNewDocument", {"identifier": storage_script})
                        async def wait_ready():
                            for _ in range(100):
                                ready = await cdp.evaluate("document.fonts.status === 'loaded' && Array.from(document.images).every(i => i.complete && i.naturalWidth > 0) && window.__ruojingReady !== false")
                                if ready:
                                    return
                                await asyncio.sleep(0.1)
                            raise ValueError("字体、图片或项目资源尚未准备完成，不能把加载中画面当作视觉证据")
                        await wait_ready()
                        if scenario.visual_setup is not None:
                            checkpoint = {**scenario.visual_setup.model_dump(), "seed": scenario.seed}
                            result["capture_environment"]["visual_setup"] = checkpoint
                            async with asyncio.timeout(10):
                                applied = await cdp.evaluate(
                                    "(async()=>{const hook=window.__ruojingVisualCheckpoint;"
                                    "if(typeof hook!=='function') return null;"
                                    "const value=await hook.call(window," + json.dumps(checkpoint, ensure_ascii=True) + ");"
                                    "const text=JSON.stringify(value);"
                                    "return text&&text.length<=8000?JSON.parse(text):null;})()", await_promise=True)
                            if not isinstance(applied, dict) or any(type(applied.get(key)) is not type(value) or applied.get(key) != value for key, value in checkpoint.items()) or applied.get("frozen") is not True:
                                raise ValueError("项目未确认受控视觉场景、状态、镜头、时点与冻结状态，请实现 __ruojingVisualCheckpoint 后重试")
                            result["capture_environment"]["checkpoint_ack"] = {**checkpoint, "frozen": True}
                            await wait_ready()
                        started = time.monotonic()
                        await (clock.sleep if clock else asyncio.sleep)(0.1)
                        if (any(step.expect and step.expect.source in {"state", "event"} for step in scenario.steps)
                                and not await cdp.evaluate("typeof window.__ruojingInspect === 'function'")):
                            raise ValueError("场景包含 state 断言，但页面初始化后缺少可调用的 window.__ruojingInspect()。"
                                             "请在正常游戏入口提供同步、无副作用的真实状态快照；"
                                             "异步初始化时用 __ruojingReady=false/true 标记准备状态。"
                                             "只有验收目标确实对应可见 DOM 文字时，才改用 source=\"text\" 断言。")
                        if not await settle_controls(cdp):
                            result["control_settle_timeouts"] = 1
                        before = await cdp.evaluate(OBSERVE)
                        result["initial"] = before
                        observed_loader = cdp.main_loader
                        async def observe_models(step_index):
                            sample = await cdp.evaluate(MODEL_OBSERVE)
                            if sample is not None:
                                if isinstance(sample, dict):
                                    # Samples can be absent before the loader is ready. Never infer
                                    # the step from the position in the compact list.
                                    sample["step_index"] = step_index
                                result.setdefault("model_observations", []).append(sample)
                        # Optional diagnostics have their own bound and must not consume
                        # the gameplay watchdog or turn a passed scene into a timeout.
                        deadline = scenario_timeout.when()
                        sampling_started = time.monotonic()
                        scenario_timeout.reschedule(None)
                        try:
                            if not peak_budget_ms:
                                await performance.start()
                        finally:
                            scenario_timeout.reschedule(deadline + time.monotonic() - sampling_started)

                        png = {"format": "png"}
                        if any(s.at_ms for s in steps):
                            png["optimizeForSpeed"] = True
                        pending_burst = None
                        check_wrap = (narrow_layout or measure_text_wrap) and not any(s.at_ms is not None for s in steps)
                        read_scene = mind_loop and not any(s.at_ms is not None for s in steps)
                        snapshot = ("window.__rjProductionProbe.snapshot(" + ("true" if mobile else "false") + ", true)"
                                    if read_scene else "window.__rjProductionProbe.snapshot()")

                        async def capture(label, final=False, step_index=-1):
                            if not capture_frames or len(result["screenshots"]) >= (8 if final else 7):
                                return None
                            name = f"frame-{len(result['screenshots']):02}.png"
                            await wait_ready()
                            targets = steps[step_index].framing if step_index >= 0 else []
                            expression = OBSERVE
                            if targets:
                                expression = f"({{...{OBSERVE}, framing: ({FRAMING_PROBE})({json.dumps(targets)})}})"
                            # Measure actual type at the original viewport, before the review sheet downsizes it.
                            if production and scenario.device == "desktop" and width >= 1280 and height >= 720:
                                expression = f"({{...{expression}, desktop_type: ({UI_TYPE})(true)}})"
                            if check_wrap:
                                expression = f"({{...{expression}, short_line: {SHORT_LINE}}})"
                            observation = await cdp.evaluate(expression)
                            runtime = await cdp.evaluate(snapshot) if production else None
                            requested = round((time.monotonic() - started) * 1000)
                            frame = await cdp.send("Page.captureScreenshot", png)
                            if runtime and runtime.pop("tracking_paints", False):
                                runtime["paint_transforms"] = await cdp.evaluate("window.__rjProductionProbe.paintTransforms()")
                            (output / name).write_bytes(base64.b64decode(frame["data"]))
                            rects = observation.get("canvas_rects", [])
                            result["screenshots"].append({"file": name, "label": label,
                                "elapsed_ms": requested, "width": width, "height": height,
                                "state": observation.get("state"), "state_error": observation.get("stateError", ""),
                                "blank_canvas": bool(rects and blank_canvas(output / name, rects)),
                                "step_index": step_index})
                            if targets:
                                result["screenshots"][-1]["framing"] = observation["framing"]
                            if "desktop_type" in observation:
                                result["screenshots"][-1]["desktop_type"] = observation["desktop_type"]
                            if observation.get("short_line"):
                                result["screenshots"][-1]["short_line"] = observation["short_line"]
                            if step_index in slide_indices:
                                await capture_board(cdp, output, result["screenshots"])
                            if runtime is not None:
                                confirm_layered_assets(output / name, runtime)
                                result["screenshots"][-1]["runtime"] = runtime
                            return name

                        async def burst_frame(number=1):
                            elapsed = round((time.monotonic() - started) * 1000)
                            frame = await cdp.send("Page.captureScreenshot", png)
                            name = f"burst-{number}.png"
                            (output / name).write_bytes(base64.b64decode(frame["data"]))
                            return dict(file=name, elapsed_ms=elapsed)

                        async def capture_burst(first_frame, second_frame):
                            frames = [first_frame] if first_frame else []
                            if first_frame and second_frame:
                                frames.append(second_frame)
                            for number in range(len(frames) + 1, 5):
                                tick = time.monotonic()
                                frames.append(await burst_frame(number))
                                if number < 4:
                                    await asyncio.sleep(max(0, tick + .1 - time.monotonic()))
                            return frames

                        if first_screen_only:
                            from .player_strategies import hint_steps, read_first_screen
                            screen = await read_first_screen(cdp)
                            result["first_screen"] = screen
                            steps = hint_steps(screen, scenario.device)
                        await capture("初始画面")
                        await observe_models(-1)
                        if recording is not None:
                            await recording.start(cdp)
                        elif getattr(scenario, "record", None) is not None:
                            # Opt-in temporal recording shares the single screencast slot with trailers.
                            temporal = TemporalRecorder(output, fps=scenario.record.fps,
                                                        max_seconds=scenario.record.max_seconds)
                            await temporal.start(cdp, started)
                        capture_indices = planned_captures(steps, reserved=slide_indices)
                        probe_args = "true,true" if read_scene else "true" if mind_loop else ""
                        if mind_loop == "draft" and read_scene:
                            # A draft need not expose inspect(). Use spare stills for the
                            # first two actions, without taking a slot from an explicit capture.
                            actions = [i for i, s in enumerate(steps) if s.action in {"key", "touch", "click"}][:2]
                            if len(actions) == 2 and len(capture_indices.union(actions)) <= 7:
                                capture_indices.update(actions)
                        failed_assertion = False
                        timeline = _InputTimeline()
                        for index, step in enumerate(steps):
                            entry = {"index": index, "action": step.model_dump()}
                            result["steps"].append(entry)
                            try:
                                if step.label == reload_before:
                                    previous_origin = await cdp.evaluate("performance.timeOrigin")
                                    await cdp.send("Page.reload")
                                    await wait_for_document(previous_origin)
                                    await wait_ready()
                                    observed_loader = cdp.main_loader
                                    entry["reloaded"] = True
                                before_frame = None
                                # A draft can ask to see motion without declaring a
                                # production milestone. Keep it out of timed routes.
                                draft_action = (mind_loop == "draft" and read_scene
                                                and step.action in {"key", "click", "touch"})
                                if capture_frames and production and step.burst and (step.purpose == "core" or draft_action):
                                    await timeline.wait(step.at_ms, lead=.35)
                                    elapsed = round((time.monotonic() - started) * 1000)
                                    last = result["screenshots"][-1] if result["screenshots"] else None
                                    if ((step.at_ms is not None or draft_action) and last and last["step_index"] == index - 1
                                            and not entry.get("reloaded") and elapsed - last["elapsed_ms"] <= 500):
                                        before_frame = {key: last[key] for key in ("file", "elapsed_ms")}
                                    else:
                                        shot = await cdp.send("Page.captureScreenshot", png)
                                        (output / "before-burst.png").write_bytes(base64.b64decode(shot["data"]))
                                        before_frame = dict(file="before-burst.png", elapsed_ms=elapsed)
                                # Take a fresh observation after waiting so a missed beat cannot
                                # be counted as a change caused by the following input.
                                await timeline.wait(step.at_ms, lead=timeline.observation_lead)
                                if index in slide_indices and (step.label in {"wait-turn", "choice-result"} or index == strategy_move):
                                    before = await cdp.evaluate(OBSERVE)
                                    entry["before_slide_input"] = before.get("state")
                                elif step.at_ms is not None or step.expect and step.expect.source == "event":
                                    before = await cdp.evaluate(OBSERVE)
                                if index in detect_mute_at:
                                    entry["mute_selector"] = await cdp.evaluate(FIND_MUTE_SELECTOR)
                                trace = entry if trace_controls and step.action in {"click", "touch"} else None
                                if teaching_window and index == teaching_window[0]:
                                    from .choice_teaching import before_choice
                                    with contextlib.suppress(ValueError, OSError):
                                        entry["teaching"] = await before_choice(cdp, scenario.device)
                                        trace = entry
                                if production:
                                    spec = step.expect.model_dump() if step.expect else None
                                    if spec and step.at_ms is not None:
                                        spec["at_input"] = True
                                    await cdp.evaluate("window.__rjProductionProbe.arm(" + json.dumps(spec) + ")")
                                if temporal is not None:
                                    temporal.step(index, step)
                                if peak_step is None or peak_step == index:
                                    await performance.interval(True, index)
                                trace_step = trace_keys and step.expect and (step.action == "key" or step.hold)
                                if trace_step:
                                    await cdp.evaluate("window.__rjKeyRegistrations?.(true)")
                                slide_input = index in slide_indices and (step.label == "choice-result" or index == strategy_move)
                                first_frame = None
                                options = {"trace": trace} if trace is not None else {}
                                if clock:
                                    options["clock"] = clock
                                if player_observer and step.action in {"click", "touch"} and step.at_ms is None:
                                    options["observer_trace"] = entry
                                if step.at_ms is not None:
                                    options["before_dispatch"] = lambda row=entry: timeline.dispatch(row)
                                # Only an explicit diagnostic replay samples a single input.
                                # Keep ordinary playtests and timed delivery free of profiler calls.
                                sample_source = dependency_trace is not None and getattr(dependency_trace, "sample_step", None) == index
                                if sample_source:
                                    entry["before_sample"] = await cdp.evaluate(OBSERVE)
                                    await dependency_trace.sample(cdp)
                                if boundary_probe is not None and index == len(steps) - 1:
                                    await boundary_probe.arm(cdp)
                                # In a timed replay the first sample must start with the press even
                                # without the production probe. Otherwise we take a still *and*
                                # four later frames, often overrunning the next scheduled input.
                                if capture_frames and step.burst and (slide_input or step.at_ms is not None
                                                   or before_frame and step.action in {"click", "touch", "key"}):
                                    blocked, first_frame = await _burst_input(cdp, step, burst_frame, **options)
                                else:
                                    blocked = await perform(cdp, step, **options)
                                    if motion_task is not None:
                                        # This step was checked to be an ordinary wait. Finish
                                        # the last exposure before any subsequent input.
                                        timing = await motion_task
                                        result["motion_sampling"] = dict(step_index=index - 1, **timing)
                                        motion_task = None
                                if clock:
                                    entry["virtual_ms"] = clock.now
                                if "dispatch" in entry:
                                    result.setdefault("input_timing", []).append(dict(step=index, **entry["dispatch"]))
                                # On ordinary GameMind actions, sample again after release,
                                # before control animations, layout checks and the full still.
                                # Timed replays keep sharing their existing second keyframe.
                                second_frame = None
                                if read_scene and first_frame and before_frame and not slide_input:
                                    # The controls themselves may be animating for the whole
                                    # handoff. Sample while they settle, then observe as usual.
                                    if (mind_motion and not failed_assertion and not entry.get("reloaded")
                                            and cdp.main_loader == observed_loader and not slide_choice and not slide_indices
                                            and not stop_at_ending and not probe_goals and idle_window(steps, index, reload_before)):
                                        samples = [first_frame]
                                        motion_task = asyncio.create_task(
                                            capture_tail(cdp, samples, steps[index + 1].duration_ms, started, burst_frame))
                                        settled = await settle_controls(cdp)
                                    else:
                                        settled, second_frame = await asyncio.gather(settle_controls(cdp), burst_frame(2))
                                else:
                                    settled = await settle_controls(cdp, sample_by=timeline.sample_deadline(steps, index))
                                # A click may reload the game. Wait for the replacement game's
                                # async initialization and mark the break in the recorded trace.
                                if cdp.main_loader != observed_loader:
                                    entry["reloaded"] = True
                                    await wait_for_document()
                                    await wait_ready()
                                    settled = await settle_controls(cdp)
                                    observed_loader = cdp.main_loader
                                if settled is None:
                                    entry["control_animation_at_sample"] = True
                                elif not settled:
                                    result["control_settle_timeouts"] = result.get("control_settle_timeouts", 0) + 1
                                    if player_observer:
                                        entry["observer_unsettled"] = True
                                if sample_source:
                                    await dependency_trace.sample(cdp, keep_functions=True)
                                if boundary_probe is not None and index == len(steps) - 1:
                                    await boundary_probe.finish(cdp)
                                if slide_input:
                                    after = await settle_slide(cdp, OBSERVE)
                                elif performance.measure_inputs and performance.report["available"]:
                                    stamp, after = await cdp.evaluate(_LAB_OBSERVE)
                                    if type(stamp) in (float, int):
                                        performance.input_samples[index] = stamp
                                else:
                                    after = await cdp.evaluate(OBSERVE)
                                if temporal is not None:
                                    temporal.step_done(index)
                                await performance.interval(False)
                                if production:
                                    entry["runtime"] = await cdp.evaluate(f"window.__rjProductionProbe.result({probe_args})")
                                    if step.at_ms is not None:
                                        # A timer can fire between the last CDP observation and a trusted press.
                                        # Use the capture-phase baseline for both checks and feedback.
                                        at_input = (entry["runtime"] or {}).pop("at_input", None)
                                        if at_input is not None:
                                            before = {**before, **at_input}
                                            if trace_controls:
                                                entry["input_state"] = at_input.get("state")
                                        entry["text_changed"] = before.get("text") != after.get("text")
                                if teaching_window and index in teaching_window:
                                    from .choice_teaching import after_choice
                                    if teaching := result["steps"][teaching_window[0]].get("teaching"):
                                        with contextlib.suppress(ValueError, OSError):
                                            await after_choice(cdp, teaching, scenario.device)
                                entry["observation"] = after
                                if mind_loop == "delivery" and step.expect:
                                    from .mind_endings import check_ending, passive_problem
                                    if step.expect.check_id == "idle_end" and (problem := passive_problem(after.get("state"))):
                                        raise ValueError(problem)
                                    if (step.expect.area == "ending" and step.expect.check_id == "ending"
                                            and check_expectation(step.expect, before, after)["passed"]):
                                        if evidence := await check_ending(cdp, steps, index):
                                            entry["ending_ui"] = evidence
                                    if step.expect.check_id == "restart" and step.expect.area == "restart":
                                        old, new = before.get("state"), after.get("state")
                                        if (isinstance(old, dict) and isinstance(new, dict)
                                                and old.get("phase") in ("end", "ended", "won", "lost", "ending", "done")
                                                and old["phase"] == new.get("phase")):
                                            raise ValueError("重开输入后仍在相同的终局阶段。请核对真实输入与开局状态。")
                                if blocked is not None:
                                    entry["blocked_input"] = blocked
                                    result.setdefault("blocked_inputs", []).append({"step": index, "label": step.label, "target": blocked})
                                elif step.action in {"click", "key", "touch"}:
                                    result["input_actions"].append(step.action)
                                elif step.hold:
                                    # wait 期间按住的键同样是真实键盘输入。
                                    result["input_actions"].append("key")
                                first_failure = False
                                if step.expect:
                                    check = check_expectation(step.expect, before, after)
                                    runtime = entry.get("runtime") or {}
                                    if (not check["passed"] and step.action == "touch" and runtime.get("touch_click")
                                            and (runtime.get("target") or {}).get("id")):
                                        check["touch_retarget"] = dict(
                                            pressed=runtime["target"]["id"][:64], clicked=runtime["touch_click"],
                                            advice="检查换屏误触；单次操作只用 click，按下即执行的方向区可局部取消 touchstart 默认行为。")
                                    result["checks"].append({"step": index, "label": step.label, **check})
                                    entry["check"] = check
                                    if step.expect.area == "start" and check["passed"] and blocked is None:
                                        response = (entry.get("runtime") or {}).get("response_ms")
                                        if type(response) is int and step.action in {"click", "key", "touch"}:
                                            performance.report.setdefault("start_response_ms", response)
                                    if trace_step and not check["passed"]:
                                        with contextlib.suppress(ValueError, OSError):
                                            bindings = await cdp.evaluate("window.__rjKeyRegistrations?.()")
                                            sources = key_sources(game_dir, origin, bindings, key_definitions)
                                            if sources:
                                                check["input_bindings"] = sources
                                                result["checks"][-1]["input_bindings"] = sources
                                    first_failure = not check["passed"] and not failed_assertion
                                    failed_assertion = failed_assertion or first_failure
                                state = after.get("state")
                                if (stop_at_ending and index + 1 < len(steps) and isinstance(state, dict)
                                        and (ending := round_ending(state))):
                                    result["early_ending"] = dict(index=index, phase=ending, planned_steps=len(steps))
                                    steps = steps[:index + 1]
                                    capture_indices.add(index)
                                elif (probe_goals and index in probe_goals
                                      and not check_expectation(probe_goals[index], before, after)["passed"]):
                                    result["probe_stop"] = dict(index=index, planned_steps=len(steps))
                                    steps = steps[:index + 1]
                                    capture_indices.add(index)
                                if first_failure or index in capture_indices:
                                    label = "断言失败：" + step.label if first_failure else step.label
                                    entry["screenshot"] = await capture(
                                        label, final=first_failure or index == len(steps) - 1, step_index=index)
                                    if step.at_ms is not None and step.burst and entry["screenshot"]:
                                        second_frame = {k: result["screenshots"][-1][k] for k in ("file", "elapsed_ms")}
                                if capture_frames and step.burst and blocked is None:
                                    track = (mind_motion and read_scene and first_frame and second_frame
                                             and before_frame and not slide_choice and not slide_indices)
                                    if motion_task is not None:
                                        frames = samples
                                    else:
                                        frames = await capture_burst(first_frame, second_frame)
                                        if track:
                                            result["motion_sampling"] = dict(step_index=index, source="immediate",
                                                coverage="missed", targets_ms=[], samples_ms=[
                                                    f["elapsed_ms"] - frames[0]["elapsed_ms"] for f in frames])
                                    pending_burst = step.label, index, frames, before_frame
                                before = after
                                await observe_models(index)
                                if "early_ending" in result or "probe_stop" in result:
                                    break
                            except BrowserProtocolError:
                                raise
                            except (ValueError, TimeoutError) as error:
                                await performance.interval(False)
                                entry["error"] = str(error)
                                result["errors"].append(str(error))
                                await capture("操作失败：" + step.label, final=True, step_index=index)
                                break
                        # PNG decoding, contact sheet composition and pixel comparisons
                        # must not consume the time between consecutive player inputs.
                        if pending_burst and len(pending_burst[2]) == 4:
                            caption, action_index, frames, baseline = pending_burst
                            if (timing := result.get("motion_sampling")) and any(
                                    row.get("reloaded") or row.get("error")
                                    for row in result["steps"][action_index:action_index + 2]):
                                timing["coverage"] = "missed"
                            result["burst"] = {**compose_burst(output, frames, caption, before=baseline),
                                               "step_index": action_index}
                            if baseline:
                                changes = burst_pixel_changes(output, baseline, frames)
                                result["burst"].update(before=baseline, changed_pixel_fraction=max(changes),
                                                       changed_pixel_fractions=changes)
                        if peak_budget_ms and not failed_assertion and not result["errors"]:
                            phase = (before.get("state") or {}).get("phase") if isinstance(before.get("state"), dict) else None
                            if phase in {"menu", "won", "lost", "paused"}:
                                result["errors"].append("峰值采样步骤未处于可玩状态")
                            else:
                                # Count only frames at the peak of this replay, after the input prefix.
                                await performance.start()
                                await performance.sample_peak(peak_budget_ms, len(steps) - 1)
                                if phase and await cdp.evaluate("window.__ruojingInspect?.()?.phase") != phase:
                                    result["errors"].append("补采样期间已离开峰值玩法阶段")
                        if production and mind_loop:
                            result["co_play"] = await cdp.evaluate("window.__rjProductionProbe.coPlay()")
                        result["checks"].extend(await cdp.evaluate(SELF_TESTS))
                        if recording is not None and not result["errors"] and all(c["passed"] for c in result["checks"]):
                            await recording.finish(cdp)
                    finally:
                        if not scenario_timeout.expired():
                            scenario_timeout.reschedule(None)
                        if motion_task is not None:
                            motion_task.cancel()
                            await asyncio.gather(motion_task, return_exceptions=True)
                        if temporal is not None:
                            try:
                                async with asyncio.timeout(5):
                                    result["recording"] = await temporal.finish(cdp)
                            except Exception as error:  # A failed recording never changes the gameplay verdict.
                                temporal.error = temporal.error or "结束录制失败：" + str(error)[:200]
                                result["recording"] = temporal.manifest()
                            finally:
                                if temporal.ticker is not None:
                                    temporal.ticker.cancel()
                        cdp.screencast_frame = None
                        try:
                            result["performance"] = await performance.finish()
                            if dependency_trace is not None:
                                await dependency_trace.finish(cdp)
                        finally:
                            # Preserve logs and close the browser even if diagnostics are cancelled.
                            result["errors"].extend(cdp.errors[:30])
                            result["blocked_requests"] = cdp.blocked[:20]
                            result["console_logs"] = list(cdp.console_logs)
                            try:
                                # This extra layout sample is not part of the recorded route or a second play.
                                if (narrow_layout and result["evaluated"] and not result["errors"]
                                        and not cdp.blocked and not result.get("blocked_inputs")
                                        and len(result["steps"]) == len(steps)
                                        and all(c["passed"] for c in result["checks"])):
                                    result["narrow_layout"] = await _narrow_layout(cdp)
                                with contextlib.suppress(Exception):
                                    await cdp.send("Browser.close", session=False)
                            finally:
                                await cdp.close()
        except (BrowserProtocolError, WebSocketException, OSError, TimeoutError) as error:
            result["evaluated"] = False
            result["errors"].append(str(error) or "试玩超时")
        except ValueError as error:
            result["errors"].append(str(error) or "试玩超时")
        finally:
            await _stop_browser(process)
    if burst := result.get("burst"):
        result["screenshots"].append(burst)
    if any(frame.get("blank_canvas") for frame in result["screenshots"]):
        result["warnings"] = ["画布在部分关键帧接近单色，请对照操作前后确认"]
        core = [frame for frame in result["screenshots"] if not frame.get("sequence") and frame["step_index"] >= 0
                and steps[frame["step_index"]].purpose in {"core", "peak", "climax"}]
        if core and all(frame.get("blank_canvas") for frame in core):
            result["errors"].append("进入实际玩法后画布持续空白")
    nonfinite: list[str] = []
    seen_nonfinite: set[str] = set()
    overlaps: list[dict] = []
    seen_overlaps: set[tuple[str, str]] = set()
    for obs in (result.get("initial"), *(step.get("observation") for step in result.get("steps", []))):  # type: ignore[misc]
        if not isinstance(obs, dict):
            continue
        for item in obs.get("nonfinite") or ():
            if isinstance(item, str) and item not in seen_nonfinite:
                seen_nonfinite.add(item)
                nonfinite.append(item)
        for pair in obs.get("ui_overlaps") or ():
            if not isinstance(pair, dict):
                continue
            key = (str(pair.get("a") or ""), str(pair.get("b") or ""))
            if key not in seen_overlaps and len(overlaps) < 12:
                seen_overlaps.add(key)
                overlaps.append(pair)
    if nonfinite:
        result["nonfinite_state"] = nonfinite[:16]
        result["errors"].append("观测状态含非有限数值（NaN/Infinity）：" + "、".join(nonfinite[:6]))
    if overlaps:
        result["ui_overlaps"] = overlaps
    if peak_step is not None and result.get("performance"):
        result["performance"]["source_step"] = peak_step
    if production and require_performance and (detail := long_task_issue(result)):
        result["errors"].append(detail)
    result["ok"] = (not result["errors"] and len(result["steps"]) == len(steps)
                    and all(c["passed"] for c in result["checks"]))
    return result


@contextlib.asynccontextmanager
async def probe_page(browser: str, url: str, *, local_only=False, prepare=None):
    """Open a SwiftShader-capable page in a disposable browser profile."""
    with tempfile.TemporaryDirectory(prefix="ruojing-probe-", ignore_cleanup_errors=True) as folder:
        profile = Path(folder)
        log = profile / "browser.log"
        process = None
        try:
            with log.open("wb") as browser_log:
                process = await start_process(
                    *_launch_args(browser, folder, tuple(PROBE_ARGS)), stdout=asyncio.subprocess.DEVNULL,
                    stderr=browser_log, env=child_environment(), keep_descendants=True, **_spawn_options())
                lines = await _debug_port(profile, process, browser, log)
                parts = urlsplit(url)
                async with connect(f"ws://127.0.0.1:{int(lines[0])}{lines[1]}", max_size=16_000_000, proxy=None) as socket:
                    cdp = CDP(socket)
                    cdp.origin = f"{parts.scheme}://{parts.netloc}"
                    try:
                        target = await cdp.send("Target.createTarget", {"url": "about:blank"}, session=False)
                        session = await cdp.send("Target.attachToTarget", {"targetId": target["targetId"], "flatten": True}, session=False)
                        cdp.session = session["sessionId"]
                        for domain in ("Page", "Runtime", "Network"):
                            await cdp.send(domain + ".enable")
                        if local_only:
                            await cdp.send("Browser.setDownloadBehavior", {"behavior": "deny"}, session=False)
                            await cdp.send("Fetch.enable", {"patterns": [{"urlPattern": prefix + "://*"} for prefix in ("http", "https")]})
                        if prepare is not None:
                            await prepare(cdp)
                        await cdp.send("Page.navigate", {"url": url})
                        yield cdp
                    finally:
                        with contextlib.suppress(Exception):
                            await cdp.send("Browser.close", session=False)
                        await cdp.close()
        finally:
            await _stop_browser(process)


async def probe_document(browser: str, url: str, seconds: float = 6) -> tuple[str, str]:
    """Read the DOM over CDP even when the browser launcher hands off to a child."""
    async with asyncio.timeout(seconds + 60), probe_page(browser, url) as cdp:
        for _ in range(max(10, int(seconds * 10))):
            if await cdp.evaluate("document.readyState === 'complete' && location.href !== 'about:blank'"):
                break
            await asyncio.sleep(0.1)
        else:
            raise ValueError("页面未能完成加载")
        await asyncio.sleep(0.25)
        return await cdp.evaluate("document.documentElement.outerHTML") or "", "\n".join(cdp.errors[:80])
