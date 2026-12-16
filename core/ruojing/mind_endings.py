"""Additional checks on the actual GameMind route. Never infer victory from a timer."""
import asyncio
import json
import re

VICTORY = frozenset({"win", "won", "victory", "success", "通关", "胜利", "获胜", "成功"})


def victory(value):
    return isinstance(value, str) and value.strip().casefold() in VICTORY


_ORDINAL = re.compile(r"(?:^|\n)\s*第\s*([1-9][0-9]{0,2}|[一二三四五六七八九十])\s*(回合|轮|更)(?=\s|[：:·，。]|$)")
_UNBOUND = re.compile(r"(?:第|共|剩余|[:：=])\s*(undefined|NaN|null|\[object Object\])(?![a-zA-Z0-9_])")


def _turn_label(text):
    matches = _ORDINAL.findall(text) if isinstance(text, str) else []
    if len(matches) == 1:
        number, unit = matches[0]
        return (int(number) if number.isdigit() else "一二三四五六七八九十".index(number) + 1), unit


def _unbound_label(text, index):
    if isinstance(text, str) and (match := _UNBOUND.search(text)):
        return (f"下标 {index} 的结算文字含 {match[1]}。核对截图和结算数据绑定，"
                "若该处本应显示回合或数值，修复后重走这条结局。")


def turn_label_warning(before, after, index):
    """Called only for photographed results, including a verified alternate ending."""
    if (before.get("stateError") or after.get("stateError")
            or not isinstance(before.get("state"), dict) or not isinstance(after.get("state"), dict)):
        return
    previous, current = before["state"], after["state"]
    count = current.get("turn")
    history = current.get("history")
    if (not previous.get("phase") or not current.get("phase") or previous["phase"] == current["phase"]
            or type(count) is not int or type(previous.get("turn")) is not int or count != previous["turn"] + 1
            or not isinstance(history, list) or len(history) != count or previous.get("history") != history[:-1]):
        return
    label = _turn_label(after.get("text"))
    if label and label[0] == count + 1 and _turn_label(before.get("text")) == (count, label[1]):
        return (f"下标 {index} 的结算显示第 {label[0]} {label[1]}，操作前显示第 {count} {label[1]}，"
                f"完成后 turn 和历史条数均为 {count}。核对截图与结算索引是否多加了一次。")
    return _unbound_label(after.get("text"), index)


def _round_warning(report):
    """Look for a one-turn discrepancy between the last playable frame and a photographed result."""
    shots = {s.get("step_index") for s in report.get("screenshots", ()) if not s.get("sequence")}
    rows = report.get("steps", ())
    for i, step in enumerate(rows):
        check = step.get("check") or {}
        if (not i or i not in shots or step.get("blocked_input") or step.get("error") or step.get("reloaded")
                or (step.get("action") or {}).get("action") not in {"key", "click", "touch"}
                or check.get("area") != "ending" or not check.get("passed")):
            continue
        before, after = (row.get("observation") or {} for row in (rows[i - 1], step))
        if warning := turn_label_warning(before, after, i):
            return warning


def result_label_warning(report):
    """Flag a possible rendering defect, without quoting game-provided text or grading it."""
    discrepancy = _round_warning(report)
    for check in report.get("checks", ()):
        if (check.get("area") != "ending" or check.get("source") != "text"
                or type(check.get("step")) is not int or not isinstance(check.get("actual"), str)):
            continue
        if warning := _unbound_label(check["actual"], check["step"]):
            return warning if not discrepancy or warning == discrepancy else warning + discrepancy
    return discrepancy


def passive_problem(state):
    if isinstance(state, dict) and (state.get("won") is True or any(
            victory(state.get(k)) for k in ("phase", "result", "outcome"))):
        return "静置路线未操作却判胜。核对实际目标、有效输入与结算逻辑。"


# innerText alone also includes offscreen and fully transparent text. Restrict
# the extra check to a declared HTML result and a selector-based restart.
VISIBLE = """({selector, text}, hits = null) => {
  const status = CONTROL_STATUS;
  const eligible = el => {
    const s = status(el);
    return s.visible && s.effective_opacity > .05;
  };
  const active = selector ? [...document.querySelectorAll(selector)].filter(el =>
    eligible(el) && status(el).interactable) : [];
  let found = !text;
  if (text) {
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    const range = new Range();
    let node, remaining = 2000, visible = "", probes = [], offset = 0;
    while (remaining-- && (node = walker.nextNode())) {
      const el = node.parentElement;
      if (!el || !node.data.trim() || el.closest('script,style,template,noscript,[hidden]')) continue;
      if (!eligible(el)) continue;
      range.selectNodeContents(node);
      const passive = getComputedStyle(el).pointerEvents === 'none';
      const shown = [...range.getClientRects()].some(r => {
        if (r.width < 1 || r.height < 1) return false;
        const x = r.x + r.width / 2, y = r.y + r.height / 2;
        if (x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) return false;
        if (passive) {
          // Pointer hit tests skip noninteractive HUD text over a canvas.
          // Only request native hits for the nodes making up a matching span.
          if (hits) return hits.some(p => p.el === el && p.x === Math.floor(x) && p.y === Math.floor(y));
          probes.push({x: Math.floor(x), y: Math.floor(y), end: offset + node.length});
          return true;
        }
        const hit = document.elementFromPoint(x, y);
        return hit && (el.contains(hit) || hit.contains(el));
      });
      if (shown) {
        visible += node.data;
        offset += node.length;
        const start = visible.indexOf(text);
        if (start >= 0) {
          const points = probes.filter(p => p.end > offset - visible.length + start);
          if (points.length) return {points, result:false};
          found = true;
          break;
        }
        visible = visible.slice(-text.length);
        probes = probes.filter(p => p.end > offset - visible.length);
      }
    }
  }
  return {result: text ? found : null, restart: selector ? active.length === 1 : null};
}"""


async def _check_visible(cdp, script, spec):
    data = await cdp.evaluate(f"({script})({spec})")
    points = data.pop("points", [])
    if not points or len(points) > 8:
        return data
    # Use the browser's own stacking order without editing styles, focus or input.
    # Recheck the matched DOM nodes, the text and the original restart in one read.
    group = "mind-ending"
    nodes = []
    try:
        for point in points:
            hit = await cdp.send("DOM.getNodeForLocation", dict(
                x=point["x"], y=point["y"], ignorePointerEventsNone=True))
            resolved = await cdp.send("DOM.resolveNode", dict(
                backendNodeId=hit["backendNodeId"], objectGroup=group))
            nodes.append(dict(objectId=resolved["object"]["objectId"]))
        result = await cdp.send("Runtime.callFunctionOn", dict(
            objectId=nodes[0]["objectId"], arguments=[dict(value=points), *nodes], returnByValue=True,
            functionDeclaration=("function(points, ...nodes) {"
                                 "const hits = points.map((p,i) => ({...p, el:nodes[i]}));"
                                 f"return ({script})({spec}, hits)}}")))
        return result["result"].get("value") or data
    finally:
        await cdp.send("Runtime.releaseObjectGroup", dict(objectGroup=group))


async def check_ending(cdp, steps, index):
    """Validate what is already in the plan. Keep canvas and keyboard assertions intact."""
    from .playtesting import CONTROL_STATUS

    following = steps[index+1:]
    restart = next((s for s in following if s.expect and s.expect.area == "restart"), None)
    if not restart:
        return None
    text = next((s.expect.value for s in following if s.expect and s.expect.check_id == "result_text"
                 and s.expect.source == "text" and s.expect.operator == "contains"
                 and isinstance(s.expect.value, str)), None)
    selector = restart.selector if restart.action in ("click", "touch") else ""
    if not selector and not text:
        return None
    spec = json.dumps({"selector": selector, "text": text})
    script = VISIBLE.replace("CONTROL_STATUS", "(" + CONTROL_STATUS + ")")
    loop = asyncio.get_running_loop()
    # Do not delay an upcoming timed input or let a new observation replace a failed assertion.
    deadline = loop.time() + (0 if any(s.at_ms is not None for s in following) else 2.5)
    while True:
        data = await _check_visible(cdp, script, spec)
        if data.get("result") is not False and data.get("restart") is not False:
            return data
        if loop.time() >= deadline:
            if data.get("result") is False:
                raise ValueError("结算时未找到可见的 result_text。核对实际文字、遮挡和动画时机。")
            raise ValueError("进入结算后没有唯一可见、可点击的重开入口。核对结算界面和重开控件。")
        await asyncio.sleep(.08)
