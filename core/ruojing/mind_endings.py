"""Additional checks on the actual GameMind route. Never infer victory from a timer."""
import asyncio
import json

VICTORY = frozenset({"win", "won", "victory", "success", "通关", "胜利", "获胜", "成功"})


def victory(value):
    return isinstance(value, str) and value.strip().casefold() in VICTORY


def passive_problem(state):
    if isinstance(state, dict) and (state.get("won") is True or any(
            victory(state.get(k)) for k in ("phase", "result", "outcome"))):
        return "静置路线未操作却判胜。核对实际目标、有效输入与结算逻辑。"


# innerText alone also includes offscreen and fully transparent text. Restrict
# the extra check to a declared HTML result and a selector-based restart.
VISIBLE = """({selector, text}) => {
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
    let node, remaining = 2000, visible = "";
    while (remaining-- && (node = walker.nextNode())) {
      const el = node.parentElement;
      if (!el || !node.data.trim() || el.closest('script,style,template,noscript,[hidden]')) continue;
      if (!eligible(el)) continue;
      range.selectNodeContents(node);
      const shown = [...range.getClientRects()].some(r => {
        if (r.width < 1 || r.height < 1) return false;
        const hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
        return hit && (el.contains(hit) || hit.contains(el));
      });
      if (shown) {
        visible += node.data;
        if (visible.includes(text)) { found = true; break; }
        visible = visible.slice(-text.length);
      }
    }
  }
  return {result: text ? found : null, restart: selector ? active.length === 1 : null};
}"""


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
    script = "(" + VISIBLE.replace("CONTROL_STATUS", "(" + CONTROL_STATUS + ")") + ")(" + spec + ")"
    loop = asyncio.get_running_loop()
    # Do not delay an upcoming timed input or let a new observation replace a failed assertion.
    deadline = loop.time() + (0 if any(s.at_ms is not None for s in following) else 2.5)
    while True:
        data = await cdp.evaluate(script)
        if data.get("result") is not False and data.get("restart") is not False:
            return data
        if loop.time() >= deadline:
            if data.get("result") is False:
                raise ValueError("结算时未找到可见的 result_text。核对实际文字、遮挡和动画时机。")
            raise ValueError("进入结算后没有唯一可见、可点击的重开入口。核对结算界面和重开控件。")
        await asyncio.sleep(.08)
