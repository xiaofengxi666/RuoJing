"""Read-only page probes used by the Chromium playtest runner."""
import asyncio

from websockets.exceptions import WebSocketException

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

# The optional timestamp must never prevent a state read or enter its signature.
_LAB_OBSERVE = """[(() => {
  try { const t = performance.now(); if (Number.isFinite(t)) return t; } catch {}
  return null;
})(), """ + OBSERVE + "]"
