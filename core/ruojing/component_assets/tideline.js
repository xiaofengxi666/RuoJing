// The host owns the slot. All controls and state belong to one mounted instance.
function node(tag, className, value) {
  const el = document.createElement(tag)
  if (className) el.className = className
  if (value != null) el.textContent = String(value)
  return el
}

function write(el, value) {
  if (el.textContent !== String(value)) el.textContent = value
}

function mark(name) {
  const el = node('span', 'rjt-mark')
  el.innerHTML = icon(name)
  return el
}

function button(key, label, click, style = '') {
  const el = node('button', style, label)
  el.type = 'button'
  el.dataset.key = key
  el.addEventListener('click', click)
  return el
}

function integer(value, min, max) {
  return clamp(Number.isFinite(value) ? Math.round(value) : min, min, max)
}

function stagePicker(select) {
  const box = node('select', 'rjt-picker')
  box.setAttribute('aria-label', '关卡')
  STAGES.forEach((s, i) => box.add(new Option(s.code + '  ' + s.name, String(i + 1))))
  box.onchange = () => select(Number(box.value))
  return box
}

function crewCard(id, click) {
  const op = CREW[id]
  const el = button('unit-' + id, '', () => click(id), 'rjt-card')
  el.style.setProperty('--tint', op.color)
  el.setAttribute('aria-label', op.name + '，' + op.role + '，费用 ' + op.cost)
  el.append(portrait(id, 176), mark('class' + id), node('b', '', op.name), node('small', '', op.cost))
  return el
}

function createPanel(root, kit, options) {
  const panel = node('section', 'rjt-panel')
  panel.dataset.kit = kit
  const body = node('div', 'rjt-shell')
  panel.append(body)
  root.replaceChildren(panel)
  const opts = { ...defaults, ...options }
  let closed = false
  function controller(render, extra, cleanup) {
    function update(patch = {}) {
      if (closed) return
      Object.assign(opts, patch)
      render(patch)
    }
    function destroy() {
      if (closed) return
      closed = true
      cleanup?.()
      panel.remove()
    }
    render({})
    return { ...extra, update, updateBindings: update, destroy }
  }
  return { panel, body, opts, controller, alive: () => !closed }
}
