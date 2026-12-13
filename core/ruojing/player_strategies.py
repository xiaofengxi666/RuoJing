"""Bounded, first-screen-only player and post-hoc observation of two real routes."""
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .playtesting import Expectation, PlayStep, check_expectation


SCREEN_READER = """((grouped) => {
  const lines = [], buttons = [], seen = new Map();
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let count = 0, node; count < 4000 && lines.length < 64 && (node = walker.nextNode()); count++) {
    const el = node.parentElement, text = node.textContent.trim();
    if (!el || !text || text.length > 240 || el.closest('script,style,template,noscript,canvas') ||
        !el.checkVisibility({opacityProperty:true, visibilityProperty:true, contentVisibilityAuto:true})) continue;
    const css = getComputedStyle(el);
    if (parseFloat(css.fontSize) < 1 || /^rgba\\(.*?, 0\\)$/.test(css.webkitTextFillColor || css.color)) continue;
    const range = document.createRange(); range.selectNodeContents(node);
    const rects = [...range.getClientRects()].filter(rect => rect.width && rect.height);
    if (!rects.length || !rects.every(rect => rect.left >= 0 && rect.top >= 0 && rect.right <= innerWidth &&
        rect.bottom <= innerHeight && [0.05, 0.5, 0.95].every(frac =>
          document.elementFromPoint(rect.x + frac * rect.width, rect.y + rect.height / 2) === el))) continue;
    lines.push(text);
    const button = el.closest('button,[role=button]');
    if (!button || button.matches(':disabled,[aria-disabled=true]') || button.closest('[inert]')) continue;
    if (seen.has(button)) {
      if (grouped) seen.get(button).parts.push(text);
      continue;
    }
    const rect = button.getBoundingClientRect(), x = rect.x + rect.width / 2, y = rect.y + rect.height / 2;
    if (!button.contains(document.elementFromPoint(x,y)) || (!grouped && button.innerText.trim() !== text)) continue;
    seen.set(button, grouped ? {text, x, y, parts:[text]} : {text, x, y});
  }
  for (const [button, item] of seen) {
    if (grouped && button.innerText.replace(/\\s/g,'') !== item.parts.join('').replace(/\\s/g,'')) continue;
    buttons.push(item);
  }
  return {lines, buttons};
})"""
FIRST_SCREEN = SCREEN_READER + "(false)"


KEY_NAMES = {"空格": "Space", "回车": "Enter", "向左": "ArrowLeft", "向右": "ArrowRight", "向上": "ArrowUp", "向下": "ArrowDown",
             "左方向键": "ArrowLeft", "右方向键": "ArrowRight", "上方向键": "ArrowUp", "下方向键": "ArrowDown",
             "←": "ArrowLeft", "→": "ArrowRight", "↑": "ArrowUp", "↓": "ArrowDown",
             **{key.lower(): key for key in ("Space", "Enter", "ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown")}}
KEY_HINT = re.compile(r"(?:按(?:下|住)?\s*|\b(?:press|hold)\s+)[「“\[]?(" + "|".join(KEY_NAMES) + r"|[a-z0-9])(?![a-z0-9])", re.I)
MAX_INPUTS = 6


async def read_first_screen(cdp, *, grouped_buttons=False):
    tree = await cdp.send("Page.getFrameTree")
    world = await cdp.send("Page.createIsolatedWorld", {"frameId": tree["frameTree"]["frame"]["id"], "worldName": "ruojing-hints"})
    expression = SCREEN_READER + "(true)" if grouped_buttons else FIRST_SCREEN
    response = await cdp.send("Runtime.evaluate", {"expression": expression, "contextId": world["executionContextId"], "returnByValue": True})
    screen = response.get("result", {}).get("value")
    if not isinstance(screen, dict) or not all(isinstance(screen.get(key), list) for key in ("lines", "buttons")):
        raise ValueError("无法读取首屏可见提示")
    return screen


def hint_steps(screen, device):
    steps = []

    def commands(line):
        cues = []
        if device == "desktop":
            for match in KEY_HINT.finditer(line):
                key = match[1].lower()
                key = KEY_NAMES.get(key) or ("Digit" if key.isdigit() else "Key") + key.upper()
                cues.append((match.start(), dict(action="key", key=key)))
        for button in screen["buttons"]:
            label = button["text"]
            if sum(item["text"] == label for item in screen["buttons"]) != 1:
                continue
            match = re.search(r"(?:点击|点按|轻触|\b(?:tap|click)\s+)\s*[「“\[]?" + re.escape(label) + r"(?![a-z0-9])", line, re.I)
            if match:
                cues.append((match.start(), dict(action="touch" if device == "mobile" else "click", x=button["x"], y=button["y"])))
        return [action for _, action in sorted(cues, key=lambda item: item[0])]

    for line in screen["lines"]:
        choices = (commands(clause) for clause in re.split(r"(?:或(?:者)?|\bor\b)", line, flags=re.I))
        for action in next((choice for choice in choices if choice), []):
            steps.append(PlayStep(**action, label=line[:120], capture=True))
            if len(steps) == MAX_INPUTS:
                return steps
    return steps


class Milestone(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    path: str = Field(min_length=1, max_length=120, description="只读状态字段（如 phase、tutorial.done）")
    value: str | bool | float = Field(description="到达里程碑时的状态值；教学建议选用记录是否完成过的持久标记")

    def observe(self, observation):
        check = check_expectation(Expectation(area="progress", path=self.path, value=self.value), {}, observation or {})
        return check["actual"], check["passed"]


class StrategyPairArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=2, max_length=80)
    device: Literal["desktop", "mobile"] = "desktop"
    seed: int = Field(0, ge=0, le=4294967295, strict=True)
    goal: Milestone
    tutorial: Milestone
    goal_route: list[PlayStep] = Field(min_length=1, max_length=MAX_INPUTS,
                                      description="已知目标路线的真实操作；首屏路线由运行时独立生成")

    @model_validator(mode="after")
    def valid_route(self):
        inputs = {"touch"} if self.device == "mobile" else {"key", "click"}
        if (self.goal == self.tutorial or
                not any(step.action in inputs for step in self.goal_route) or
                any(step.action not in inputs | {"wait"} or step.expect or step.allow_blocked or
                    (self.device == "mobile" and step.hold) for step in self.goal_route)):
            raise ValueError("需要不同的目标/教学里程碑和本设备实际输入；策略观察不接受验收断言")
        return self


def route_observation(raw, args, policy):
    frames = {frame["step_index"]: frame["file"] for frame in raw["screenshots"]}
    samples = [(None, raw.get("initial")), *((row, row.get("observation")) for row in raw["steps"])]
    trace, reached, tutorial_seen, bypass, missing = [], None, False, False, False
    for index, (row, sample) in enumerate(samples):
        goal, at_goal = args.goal.observe(sample)
        tutorial, at_tutorial = args.tutorial.observe(sample)
        missing |= goal is None or tutorial is None or index - 1 not in frames
        tutorial_seen |= at_tutorial
        if reached is None and at_goal:
            reached, bypass = index, not tutorial_seen
        action = (row or {}).get("action", {})
        fields = ["action", "label", "hold", "duration_ms"]
        if action.get("action") == "key":
            fields.append("key")
        if action.get("action") in {"click", "touch"}:
            fields.extend(["selector", "selector_index"] if action.get("selector") else ["x", "y"])
            fields.extend(["end_x", "end_y"] if action["action"] == "touch" else ["button"])
        trace.append(dict(step=index, action={key: action[key] for key in fields if action.get(key) not in (None, "", [])},
            goal=goal, tutorial=tutorial, frame=frames.get(index - 1)))
    if not raw["ok"] or missing or reached == 0:
        status, detail = "unverified", "；".join(raw["errors"]) or "缺少里程碑观测或截图，或初始状态已达目标。"
    elif reached is not None:
        status = "bypass" if bypass else "reached"
        detail = f"第 {reached} 步到达目标；" + ("截至该步，各采样点均未达到教学标记。" if bypass else "已观察到教学标记。")
    elif policy == "first_screen":
        status, detail = "stalled", (f"第 {len(trace)-1} 步后未到目标，首屏策略没有继续行动。" if len(trace) > 1 else "第 0 步停止：首屏未识别到本设备可执行的提示。")
    else:
        status, detail = "not_reached", f"执行已知路线共 {len(trace)-1} 步，未观察到目标。"
    return dict(policy=policy, status=status, detail=detail, trace=trace)
