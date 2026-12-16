"""Compile one maker-authored walkthrough, without learning assertions from a run."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .game_production import AssetManifest, AssetSlot, Failure, GameDesign, Text, validate_style
from .mind_endings import victory
from .playtesting import AudioCheck, Expectation, PlayScenario, PlayStep, timed_feedback_frame
from .production_contract import ProductionContract


FILE = "playthrough.json"
MARKS = ("start", "core", "peak", "climax", "ending", "restart")
AREAS = dict(start="start", core="controls", peak="progress", climax="progress",
             ending="ending", restart="restart", again="controls")
PURPOSES = ("core", "peak", "climax")
Touch = Annotated[str, Field(min_length=1, max_length=200)] | tuple[int, int]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    label: str = Field("", max_length=120)
    key: str | None = None
    touch: Touch | None = None
    wait: int | None = Field(None, ge=1, le=5000, strict=True)
    duration_ms: int = Field(60, ge=1, le=5000, strict=True)
    at_ms: int | None = Field(None, ge=0, le=210000, strict=True)

    def action(self, device):
        if self.key is None and self.touch is None:
            if self.at_ms is not None:
                raise ValueError("at_ms 只用于实际输入")
            return dict(action="wait", duration_ms=self.wait) if self.wait else dict(action="inspect")
        if self.wait or self.key is None or self.touch is None:
            raise ValueError("每次操作填写 key 和 touch，等待另写一步 wait（毫秒）")
        timing = dict(duration_ms=self.duration_ms, at_ms=self.at_ms)
        if device == "desktop":
            return dict(action="key", key=self.key, **timing)
        target = (dict(selector=self.touch) if isinstance(self.touch, str)
                  else dict(x=self.touch[0], y=self.touch[1]))
        return dict(action="touch", **target, **timing)


class Milestone(Input):
    mark: Literal["start", "core", "peak", "climax", "ending", "restart", "again"] | None = None
    capture: bool = Field(False, strict=True)
    path: str = Field("phase", min_length=1, max_length=120)
    op: Literal["equals", "changed", "greater_than", "less_than", "contains"] = "equals"
    value: str | float | bool | None = None

    def step(self, device, index, capture):
        data = self.action(device)
        expect = None
        if self.mark or self.value is not None or self.op != "equals" or self.path != "phase":
            if self.mark and len(self.label) < 2:
                raise ValueError(f"第 {index+1} 步 {self.mark} 需要描述实际结果的 label")
            if self.mark in ("core", "restart", "again") and not self.key:
                raise ValueError(f"{self.mark} 必须有键盘和触控输入")
            if self.op == "changed" and (self.value is not None or self.mark in ("start", "ending", "restart")):
                raise ValueError("开始、结算与重开须断言具体值，changed 不填 value")
            if self.op != "changed" and self.value is None:
                raise ValueError(f"第 {index+1} 步缺少预期值 value")
            if self.op in ("greater_than", "less_than") and type(self.value) not in (float, int):
                raise ValueError("大小比较需要数字")
            expect = Expectation(criterion_id="gameplay", area=AREAS.get(self.mark, "progress"),
                                 check_id=self.mark or f"extra_{index+1}",
                                 path=self.path, operator=self.op, value=self.value)
        return PlayStep(**data, label=self.label or f"操作 {index+1}", expect=expect, capture=capture,
                        purpose=self.mark if self.mark in PURPOSES else None, burst=self.mark == "core")


def _contrast_frame(steps, start, ending):
    """Pick an existing assertion, never infer a failure or create an input from a label."""
    requested = [i for i, step in enumerate(steps) if step.capture]
    timed = any(step.at_ms is not None for step in steps)
    if requested:
        index = requested[0]
        step = steps[index]
        if (timed or len(requested) != 1 or not start < index < ending or step.mark
                or step.value is None and step.op != "changed"):
            raise ValueError("capture=true 仅用于非定时路线中 start 和 ending 之间一个有状态断言的普通步骤")
        return index
    if timed:
        return None
    outcome = None
    for index in range(start + 1, ending):
        step = steps[index]
        if step.mark or step.op != "equals":
            continue
        field = step.path.rsplit(".", 1)[-1].casefold()
        value = step.value
        if field in {"errors", "mistakes", "misses"} and type(value) in (int, float) and value > 0:
            return index
        if isinstance(value, str) and value.strip():
            if field == "phase" and value.casefold() in {"lost", "failed", "defeat"}:
                return index
            # A generic result can also be ordinary progress. Prefer a later
            # explicit mistake, and don't spend the slot on a second victory.
            if outcome is None and field in {"result", "outcome"} and not victory(value):
                outcome = index
    return outcome


class Balance(BaseModel):
    """Optional direction for the one-step experiment. No values are written by this request."""
    model_config = ConfigDict(extra="forbid")
    parameter: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    direction: Literal["lower", "higher"] = "lower"


class Playthrough(BaseModel):
    """Optional shortcut for original art and matching desktop/touch controls."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    genre: Text
    fun: Text
    outcome: Text
    signature: Text
    style_en: str = Field(min_length=1, max_length=1024)
    original_art: str = Field(min_length=1, max_length=240)
    art_at: Literal["core", "peak", "climax"] = "core"
    seed: int = Field(123, ge=0, le=4294967295, strict=True)
    steps: list[Milestone] = Field(min_length=6, max_length=40)
    rearm: list[Input] = Field(default_factory=list, max_length=20)
    mute_selector: str | None = Field(None, min_length=1, max_length=200)
    positive: str | None = Field(None, min_length=1, max_length=120)
    balance: Balance | None = None
    result_text: str | None = Field(None, min_length=1, max_length=120)
    idle_ms: int | None = Field(None, ge=500, le=55000, strict=True)
    idle_phase: str | None = Field(None, min_length=1, max_length=120)

    @model_validator(mode="after")
    def coherent(self):
        marks = [s.mark for s in self.steps if s.mark]
        if marks not in (list(MARKS), [*MARKS, "again"]):
            raise ValueError("按顺序各标一次 start、core、peak、climax、ending、restart，可最后加 again")
        validate_style(self.style_en.encode())
        if self.idle_ms and (not self.steps[0].key or self.steps[0].mark != "start" or not self.positive):
            raise ValueError("静置对照要求第一步为开始输入，且 positive 指定玩家主动获取的分数或命中数")
        if self.idle_phase and not self.idle_ms:
            raise ValueError("idle_phase 需要指定 idle_ms")
        for device in ("desktop", "mobile"):
            self.route(device)
        self.idle()
        return self

    def route(self, device):
        start = next(i for i, s in enumerate(self.steps) if s.mark == "start")
        core = next(i for i, s in enumerate(self.steps) if s.mark == "core")
        ending = next(i for i, s in enumerate(self.steps) if s.mark == "ending")
        frames = {i for i, s in enumerate(self.steps) if s.mark in MARKS}
        frames.update((core - 1, len(self.steps) - 1))
        # The game already has a cold-start image. Keep the immediate
        # pre-action, climax, ending and replay images when a route is longer.
        if len(frames) > 7:
            frames.remove(start)
        contrast = _contrast_frame(self.steps, start, ending)
        if contrast is not None and contrast not in frames:
            # The production burst includes the pre-input view. Only an explicit
            # request may displace a distinct lead-in when all seven slots are used.
            if len(frames) == 7:
                if start in frames:
                    frames.remove(start)
                elif self.steps[contrast].capture:
                    frames.remove(core - 1)
            if len(frames) < 7:
                frames.add(contrast)
        steps = [s.step(device, i, i in frames) for i, s in enumerate(self.steps)]
        if self.idle_ms and (feedback := timed_feedback_frame(steps)) is not None:
            # A first hit also has its own pre-input burst image. When the seven
            # stills are full, only exchange a duplicate start for actual feedback.
            if len(frames) < 7 or core == 1:
                if len(frames) >= 7:
                    steps[0].capture = False
                steps[feedback].capture = True
        if self.result_text:
            steps.insert(ending + 1, PlayStep(action="inspect", label="结算区显示预期结果", expect=Expectation(
                criterion_id="gameplay", area="ending", check_id="result_text", source="text",
                operator="contains", value=self.result_text)))
        if self.positive:
            steps.insert(ending + 1, PlayStep(action="inspect", label="本局确有收益", expect=Expectation(
                criterion_id="gameplay", area="progress", check_id="positive", path=self.positive,
                operator="greater_than", value=0)))
        audio = None
        if self.rearm or self.mute_selector:
            specs = dict(mute_selector=self.mute_selector) if self.mute_selector else {}
            audio = AudioCheck(**specs, rearm_steps=[
                PlayStep(**item.action(device), label=item.label or f"回位 {i+1}") for i, item in enumerate(self.rearm)])
        scenario = PlayScenario(name=f"一局与重开-{device}", device=device, seed=self.seed,
                                steps=steps, audio_check=audio)
        if audio:
            scenario.audio_route()
        return scenario

    def idle(self):
        if not self.idle_ms:
            return None
        opening = self.steps[0].step("desktop", 0, True)
        opening.label = "开始后静置"
        steps = [opening]
        for offset in range(0, self.idle_ms, 5000):
            steps.append(PlayStep(action="wait", label="观察静置结果", duration_ms=min(self.idle_ms-offset, 5000)))
        steps[-1].expect = Expectation(criterion_id="gameplay", area="feedback", check_id="idle",
                                       path=self.positive, operator="equals", value=0)
        end = next(s for s in self.steps if s.mark == "ending")
        phase = self.idle_phase or (end.value if end.path == "phase" and end.op == "equals" else None)
        # A stalled clock also yields zero. Require an actual terminal phase
        # even when the main route asserts a score or a result instead of phase.
        if not isinstance(phase, str) or not phase.strip():
            raise ValueError("静置对照需要结算阶段。请在 ending 断言 phase 的具体值，或填写 idle_phase")
        if victory(phase):
            raise ValueError("静置零收益不能预期胜利。请填写实际非胜利结局 idle_phase，并核对零输入的判定")
        if (opening.expect.path == "phase" and opening.expect.operator == "equals"
                and opening.expect.value == phase):
            raise ValueError("静置结算阶段与开局相同，无法证明本局结束。请核对 idle_phase")
        steps.append(PlayStep(action="inspect", label="静置也到达结算", expect=Expectation(
            criterion_id="gameplay", area="feedback", check_id="idle_end", path="phase", value=phase)))
        return PlayScenario(name="不操作对照", device="desktop", seed=self.seed, steps=steps)

    def documents(self, tuning_ids):
        selected = {s.mark: s for s in self.steps if s.mark}
        failures = []
        for name in PURPOSES:
            item = selected[name]
            condition = item.op if item.op == "changed" else f"{item.op} {item.value}"
            failures.append(Failure(check_id=name, description=f"「{item.label}」未实现预期变化 {item.path} {condition}"))
        climax = selected["climax"].label
        design = GameDesign(version=1, genre_signal=self.genre, core_fun=self.fun, outcome=self.outcome,
                            signature=self.signature, climax=f"关键时刻 · {climax}", climax_label=climax,
                            tuning_ids=tuning_ids, failure_conditions=failures)
        art = AssetSlot(id="main_art", priority="P0", kind="image", path=self.original_art, source="original",
                        license="制作者在本轮路线中声明为本作原创。", check_id=self.art_at)
        contract = ProductionContract(design=design, assets=AssetManifest(version=1, slots=[art]), style_en=self.style_en)
        lines = [f"# {self.genre}", "", self.fun, "", self.outcome, "", self.signature, "",
                 "## 第一局的预期结果", "", *(f"- {item.label}" for item in selected.values()),
                 "", "## 需要复验的情况", "", *(f"- {fault.description}" for fault in failures),
                 "", "## 调参", "", "、".join(tuning_ids), ""]
        return contract, "\n".join(lines)
