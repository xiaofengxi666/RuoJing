export function mountTidelineIntel(root, options = {}) {
  const { panel, body, opts, controller } = createPanel(root, 'tideline-intel', options)
  const bar = node('div', 'rjt-bar'), title = node('strong')
  const picker = stagePicker(stage => {
    opts.stage = stage
    render({ stage })
    opts.onStage?.(stage)
  })
  bar.append(mark('route'), title, picker)
  const field = node('div', 'rjt-map')
  const caption = node('span', 'rjt-caption')
  field.append(caption)
  const tabs = node('div', 'rjt-tabs')
  const targets = node('div', 'rjt-targets')
  const report = node('div', 'rjt-report')
  const specimen = canvas(320, 280), data = node('div', 'rjt-data')
  report.append(specimen, data)
  const chart = node('div', 'rjt-chart')
  chart.append(field, report)
  body.append(bar, tabs, chart, targets)

  let state, group
  const map = mapSurface(panel, field, {
    stage: () => state.stage,
    paint(view, dt, less) {
      if (view.geometry) view.draw(state, dt, null, 0, false, less, group)
    },
  })
  function render(patch) {
    const stage = (opts.stage = integer(opts.stage, 1, STAGES.length)) - 1
    const changed = state?.stage !== stage
    if (state && changed && !('wave' in patch)) opts.wave = 1
    state = createState(1, { stage, pressure: integer(opts.pressure, 70, 150) })
    picker.value = String(stage + 1)
    write(title, opts.title)
    const waves = STAGES[stage].waves
    const wave = (opts.wave = integer(opts.wave, 1, waves.length)) - 1
    const list = groups(stage).filter(item => item.wave === wave)
    group = list.find(item => item.kind === opts.kind) || list[0]
    opts.kind = group.kind
    if (changed) {
      tabs.replaceChildren(...waves.map(([seconds], index) => {
        const tab = button('wave-' + (index + 1), '第 ' + (index + 1) + ' 波', () => {
          opts.wave = index + 1
          render({})
          opts.onWave?.(opts.stage, opts.wave)
        })
        tab.append(node('small', '', seconds + ' s'))
        return tab
      }))
    }
    Array.from(tabs.children).forEach((tab, i) => tab.setAttribute('aria-pressed', String(wave === i)))
    const focused = targets.contains(document.activeElement) ? document.activeElement.dataset.key : null
    targets.replaceChildren(...list.map(item => {
      const b = button('foe-' + item.kind, '', () => {
        opts.kind = item.kind
        render({})
        opts.onInspect?.(opts.stage, opts.wave, item.kind)
      })
      b.style.setProperty('--signal', item.color)
      b.setAttribute('aria-pressed', String(group === item))
      b.append(node('b', '', FOES[item.kind].name), node('span', '', '×' + item.entries.length))
      return b
    }))
    if (focused) targets.querySelector('[aria-pressed=true]')?.focus({ preventScroll: true })
    // The template's report renderer receives only elements inside this instance.
    const parts = { recon: body, 'recon-heading': caption, 'scan-data': data, specimen }
    describe(state, group, key => parts[key])
    data.querySelector('h2').removeAttribute('id')
    if (changed) map.layout()
  }

  return controller(render, {
    current: () => ({ stage: opts.stage, wave: opts.wave, kind: group.kind,
      count: group.entries.length, lanes: [...group.lanes] }),
  }, () => map.destroy())
}
