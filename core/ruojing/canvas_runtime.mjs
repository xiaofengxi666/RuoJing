// Included after the exported design constant in each generated web module.
const refKey = ref => ref.node_id + '/' + ref.item_id
const validValue = (kind, value) => kind === 'number' ? Number.isFinite(value)
  : typeof value === (kind === 'text' ? 'string' : 'boolean')
const literal = (kind, text) => kind === 'number' ? Number(text) : kind === 'boolean' ? text.trim() === 'true' : text
const compare = { '==': (a, b) => a === b, '!=': (a, b) => a !== b, '>': (a, b) => a > b,
  '>=': (a, b) => a >= b, '<': (a, b) => a < b, '<=': (a, b) => a <= b }

export function createCanvasRuntime(options = {}) {
  let storage
  try { storage = options.storage === undefined ? globalThis.localStorage : options.storage } catch { /* Storage may be disabled. */ }
  const saveKey = 'ruojing.canvas.v1/' + design.scope
  const fields = new Map(design.fields.map(f => [f.node_id + '/' + f.id, f]))
  const values = new Map([...fields].map(([k, f]) => [k, f.value]))
  const rules = new Map(Object.entries(design.rules))
  const controls = new Map(design.controls.map(c => [c.node_id + '/' + c.id, c]))
  const counts = new Map([...controls.keys()].map(k => [k, 0]))
  const held = new Map()
  const states = new Map(design.animations.map(m => [m.id, m.states[0]]))
  const listeners = new Set(), timers = new Map(), mounts = new Set()
  // Old rules predate the runtime flag. Preserve their explicit set/add assignments.
  const writable = new Set(design.fields.filter(f => f.runtime).map(f => f.node_id + '/' + f.id))
  for (const rule of rules.values()) for (const a of [...rule.actions, ...(rule.else_actions || [])]) {
    if (!a.target_ref || !['add', 'set'].includes(a.kind)) continue
    const k = refKey(a.target_ref)
    if (fields.get(k)?.runtime === undefined) writable.add(k)
  }
  let disposed = false
  try {
    const saved = JSON.parse(storage?.getItem(saveKey) || 'null')
    if (saved?.version === 1) for (const [k, f] of fields) {
      if (f.persist && validValue(f.kind, saved.values?.[k])) values.set(k, saved.values[k])
    }
  } catch { /* Unreadable saves fall back to the designed initial values. */ }

  function save() {
    if (disposed || !storage) return false
    const persistent = [...fields].filter(([, f]) => f.persist).map(([k]) => [k, values.get(k)])
    try { storage.setItem(saveKey, JSON.stringify({ version: 1, values: Object.fromEntries(persistent) })); return true }
    catch { return false }
  }
  function set(ref, value) {
    const k = refKey(ref), f = fields.get(k)
    if (disposed || !writable.has(k) || !validValue(f?.kind, value)) return false
    if (Object.is(values.get(k), value)) return true
    values.set(k, value)
    if (design.save_on === 'change' && f.persist) save()
    advance(t => t.condition && refKey(t.condition.field_ref) === k && matches(t.condition, []))
    for (const listener of listeners) listener(ref, value)
    return true
  }
  function matches(condition, args) {
    if (!condition.field_ref) return options.testCondition?.(condition, ...args) ?? false
    const k = refKey(condition.field_ref)
    return fields.has(k) && compare[condition.operator](values.get(k), literal(fields.get(k).kind, condition.value))
  }
  async function runRule(id, ...args) {
    const rule = rules.get(id)
    if (!rule || disposed) return
    const test = condition => matches(condition, args)
    const matched = !rule.conditions.length || (rule.match === 'any' ? rule.conditions.some(test) : rule.conditions.every(test))
    for (const action of (matched ? rule.actions : rule.else_actions || [])) {
      if (action.delay_ms) await new Promise(resolve => {
        const timer = setTimeout(() => { timers.delete(timer); resolve() }, action.delay_ms)
        timers.set(timer, resolve)
      })
      if (disposed) return
      if (action.kind === 'chain') await runRule(action.rule_id, ...args)
      else if (action.target_ref && ['set', 'add'].includes(action.kind)) {
        const k = refKey(action.target_ref), value = literal(fields.get(k).kind, action.value)
        set(action.target_ref, action.kind === 'add' ? values.get(k) + value : value)
      } else await options.onAction?.(action, id, ...args)
    }
  }
  function emit(kind, subject = '', detail = '') {
    const triggered = [...rules].filter(([, { event }]) => {
      const target = event.subject_ref?.node_id || event.subject
      return event.kind === kind && !event.input_ref && (!target || target === subject) && (!event.detail || event.detail === detail)
    })
    return Promise.all(triggered.map(([id]) => runRule(id)))
  }
  function advance(test) {
    for (const machine of design.animations) {
      const transition = machine.transitions.find(t => t.from_state === states.get(machine.id).id && test(t))
      if (!transition) continue
      const state = machine.states.find(s => s.id === transition.to_state)
      states.set(machine.id, state)
      options.onAnimation?.(machine.id, state, machine)
    }
  }
  function input(ref, down = true, source = 'manual') {
    const k = refKey(ref)
    if (!controls.has(k) || disposed) return
    const sources = held.get(k) || new Set(), wasDown = sources.size > 0
    if (down) sources.add(source)
    else sources.delete(source)
    held.set(k, sources)
    if (wasDown === (sources.size > 0)) return
    options.onInput?.(ref, down)
    if (!down) return
    counts.set(k, counts.get(k) + 1)
    advance(t => t.input_ref && refKey(t.input_ref) === k)
    for (const [id, { event }] of rules) if (event.kind === 'input' && event.input_ref && refKey(event.input_ref) === k) void runRule(id)
  }
  function inspect() {
    const canvasInputs = Object.create(null), canvasState = Object.create(null)
    for (const [k, c] of controls) (canvasInputs[c.node_id] ??= Object.create(null))[c.id] = counts.get(k)
    for (const [k, f] of fields) (canvasState[f.node_id] ??= Object.create(null))[f.id] = values.get(k)
    return { canvasInputs, canvasState, canvasAnimations: Object.fromEntries([...states].map(([id, s]) => [id, s.id])) }
  }
  function mountInputs(surface, touchRoot) {
    if (disposed) throw Error('运行时已关闭')
    const cleanup = attachInputs(design.controls, surface, touchRoot, input)
    mounts.add(cleanup)
    return () => { if (mounts.delete(cleanup)) cleanup() }
  }
  return {
    get: ref => values.get(refKey(ref)), set, save, checkpoint: () => design.save_on === 'checkpoint' && save(),
    subscribe(fn) { listeners.add(fn); return () => listeners.delete(fn) },
    emit, runRule, input, isHeld: ref => !!held.get(refKey(ref))?.size, inspect, mountInputs,
    animation: id => states.get(id),
    destroy() {
      disposed = true
      for (const cleanup of mounts) cleanup()
      for (const [timer, resolve] of timers) { clearTimeout(timer); resolve() }
      mounts.clear(); timers.clear(); held.clear(); listeners.clear()
    },
  }
}

// Pass a dedicated touch toolbar to reserve space, or supply your own buttons with data-rj-action.
function attachInputs(controls, surface, touchRoot, input) {
  const win = surface.ownerDocument.defaultView, abort = new AbortController(), opts = { signal: abort.signal }
  const active = new Map(), buttons = []
  const mark = (action, pressed, source) => {
    if (!action) return
    const ref = { node_id: action.node_id, item_id: action.id }
    if (pressed) active.set(source, ref)
    else active.delete(source)
    input(ref, pressed, source)
  }
  function release(source) {
    const ref = active.get(source)
    if (ref) { active.delete(source); input(ref, false, source) }
  }
  const releaseAll = () => { for (const source of active.keys()) release(source) }
  surface.dataset.rjInputSurface = ''
  win.addEventListener('keydown', e => {
    if (e.repeat || e.ctrlKey || e.altKey || e.metaKey || e.target?.closest?.('input,textarea,select,[contenteditable=true]')) return
    const action = controls.find(a => a.key === e.code)
    if (action) { e.preventDefault(); mark(action, true, e.code) }
  }, opts)
  win.addEventListener('keyup', e => release(e.code), opts)
  surface.addEventListener('mousedown', e => {
    if (e.sourceCapabilities?.firesTouchEvents || e.target.closest?.('[data-rj-action]')) return
    const button = ['left', '', 'right'][e.button]
    mark(controls.find(a => a.mouse && a.mouse === button), true, 'mouse:' + e.button)
  }, opts)
  win.addEventListener('mouseup', e => release('mouse:' + e.button), opts)
  if (controls.some(a => a.mouse === 'right')) surface.addEventListener('contextmenu', e => e.preventDefault(), opts)
  if (touchRoot) for (const c of controls.filter(a => a.touch)) {
    const key = c.node_id + '/' + c.id
    let button = touchRoot.querySelector('[data-rj-action="' + key + '"]')
    if (!button) {
      button = surface.ownerDocument.createElement('button'); button.type = 'button'
      button.dataset.rjAction = key; button.textContent = c.label
      button.style.minWidth = button.style.minHeight = '44px'; button.style.touchAction = 'none'
      touchRoot.append(button); buttons.push(button)
    }
    button.addEventListener('pointerdown', e => {
      button.setPointerCapture(e.pointerId); mark(c, true, 'pointer' + e.pointerId)
    }, opts)
    button.addEventListener('lostpointercapture', e => release('pointer' + e.pointerId), opts)
  }
  for (const event of ['pointerup', 'pointercancel']) win.addEventListener(event, e => release('pointer' + e.pointerId), opts)
  win.addEventListener('blur', releaseAll, opts)
  let frame
  const pads = controls.filter(c => c.gamepad != null)
  function poll() {
    const seen = new Set()
    let connected
    try { connected = win.navigator.getGamepads?.() } catch { return }
    for (const pad of connected || []) if (pad?.connected && surface.ownerDocument.hasFocus()) {
      for (const c of pads) if (pad.buttons[c.gamepad]?.pressed) {
        const key = 'pad:' + pad.index + ':' + c.gamepad
        seen.add(key)
        if (!active.has(key)) mark(c, true, key)
      }
    }
    for (const key of active.keys()) if (key.startsWith('pad:') && !seen.has(key)) release(key)
    frame = win.requestAnimationFrame(poll)
  }
  if (pads.length) frame = win.requestAnimationFrame(poll)
  return () => {
    releaseAll(); abort.abort(); win.cancelAnimationFrame(frame)
    for (const b of buttons) b.remove()
    delete surface.dataset.rjInputSurface
  }
}
