// Reuse the same simulation in custom game modes and in the playable panel.
export { createState, step }

export function mountTidelineBattle(root, options = {}) {
  const { panel, body, opts, controller, alive } = createPanel(root, 'tideline-battle', options)
  const header = node('div', 'rjt-bar')
  const picker = stagePicker(stage => {
    opts.stage = stage
    restart()
    opts.onStage?.(stage)
  })
  function stat(symbol, label) {
    const box = node('span', 'rjt-stat')
    box.title = label
    const value = node('b')
    box.append(mark(symbol), value)
    header.append(box)
    return value
  }
  header.append(picker)
  const wave = stat('waves', '波次'), life = stat('life', '信标耐久')
  const kills = stat('enemy', '击退'), dp = stat('dp', '费用')
  const speed = button('speed', '', () => {
    opts.speed = opts.speed % 3 + 1
    refresh()
    opts.onSpeed?.(opts.speed)
  })
  speed.title = '战斗倍速'
  const retry = button('restart', '', () => restart())
  retry.append(mark('rotate'))
  retry.setAttribute('aria-label', '重新部署')
  header.append(speed, retry)
  const field = node('div', 'rjt-map')
  const cells = node('div', 'rjt-cells')
  const outcome = node('div', 'rjt-result')
  outcome.setAttribute('role', 'status')
  field.append(cells, outcome)
  const command = node('div', 'rjt-command')
  const note = node('span', 'rjt-note')
  const dock = node('div', 'rjt-dock')
  const cards = CREW.map((_, id) => crewCard(id, toggleUnit))
  dock.append(...cards)
  body.append(header, field, command, dock)

  let state, sel, script, training, paused, fraction, message, hitAreas = []
  const ended = () => state.phase === 'won' || state.phase === 'lost'
  const unit = id => state.crew.find(u => u.id === id)
  const ready = u => u && state.phase === 'run' && u.sp >= CREW[u.id].sp * HZ
  const hint = () => opts.hints && suggestion(state)
  const map = mapSurface(panel, field, {
    stage: () => state.stage,
    layout(g) {
      hitAreas = g.cells.filter(c => '#+T'.includes(c.ch)).map(({ x, y, ch, center: p }) => {
        const el = button('cell-' + x + '-' + y, '', () => tile(x, y), 'rjt-cell')
        el.setAttribute('aria-label', (ch === 'T' ? '回潮闸' : ch === '#' ? '地面' : '高台') + ' ' + x + ', ' + y)
        Object.assign(el.style, { left: p.x + 'px', top: p.y + 'px', width: p.scale + 'px', height: p.scale * g.pitch + 'px' })
        return { el, x, y, gate: ch === 'T' }
      })
      cells.replaceChildren(...hitAreas.map(a => a.el))
      commands()
    },
    paint(view, dt, less) {
      if (!view.geometry) return
      if (!paused && !sel && state.phase === 'run' && !document.hidden) {
        fraction += dt * opts.speed * HZ
        let changed = false
        while (fraction >= 1 && state.phase === 'run' && !paused && !sel && alive()) {
          fraction -= 1
          apply('tick')
          demonstrate()
          changed = true
        }
        if (changed && alive()) refresh()
      }
      if (alive()) view.draw(state, dt, sel, fraction, false, less, null)
    },
  })

  function apply(action) {
    const before = state
    const next = step(before, action)
    if (next === before) return false
    state = next
    if (map.view?.geometry) map.view.events(next, before)
    if (next.dp !== before.dp) opts.onBudget?.(next.dp)
    for (const e of next.events) {
      if (e.type === 'gate') opts.onGate?.(e.x, e.y)
      if (e.type === 'tide') opts.onTide?.(e.x, e.y, next.swept)
      if (e.type === 'deploy') opts.onDeploy?.(e.id, e.x, e.y, unit(e.id).dir)
      if (e.type === 'recall') opts.onRecall?.(e.id)
      if (e.type === 'skill') opts.onCast?.(e.id)
      if (e.type === 'fallen') message = CREW[e.id].name + ' 正在恢复'
      if (e.type === 'leak') message = '有海兽突破，耐久 −' + e.loss
    }
    if (!script && next.wave !== before.wave) message = ''
    if (action === 'start' || next.wave !== before.wave) opts.onWave?.(next.stage + 1, next.wave + 1)
    if (ended()) {
      sel = script = null
      commands()
      opts.onFinish?.(next.stage + 1, next.stars, next.kills, training)
    }
    return true
  }

  function demonstrate() {
    while (script?.length && script[0].tick === state.tick && !ended()) {
      const { command, note } = script.shift()
      if (!apply(command)) {
        script = null
        message = '参数已变，演习中断。请手动指挥'
        commands()
        break
      }
      if (note) message = note
    }
  }

  function configuration() {
    const stage = integer(opts.stage, 1, STAGES.length) - 1
    return { stage, supply: integer(opts.supply, -10, 25), durability: integer(opts.durability, 1, 8),
      power: integer(opts.power, 70, 150), pressure: integer(opts.pressure, 70, 150) }
  }

  function restart() {
    if (!alive()) return
    const previous = state
    state = createState(1, configuration())
    picker.value = String(state.stage + 1)
    paused = training = false
    sel = script = null
    message = ''
    fraction = 0
    map.view?.clear()
    if (previous?.stage !== state.stage) map.layout()
    commands()
    if (previous && previous.dp !== state.dp) opts.onBudget?.(state.dp)
  }

  function start() {
    if (!alive() || state.phase !== 'prep') return false
    sel = null
    apply('start')
    commands()
    return true
  }

  function rehearse() {
    if (!alive()) return
    restart()
    training = true
    script = exercise(state.stage)
    demonstrate()
    start()
  }

  function select(id, dir = 2) {
    if (!alive() || !Number.isInteger(id) || !CREW[id] || ended() || script || cards[id].disabled) return false
    sel = { id, dir: unit(id)?.dir ?? integer(dir, 0, 3), cell: null }
    message = ''
    commands()
    return true
  }

  function cancel() {
    sel = null
    commands()
  }

  function toggleUnit(id) {
    if (sel?.id === id) cancel()
    else select(id)
  }

  function openGate(x, y) {
    if (!alive() || script || sel || !apply({ type: 'gate', x, y })) return false
    message = ''
    refresh()
    return true
  }

  function tile(x, y) {
    if (STAGES[state.stage].grid[y][x] === 'T') return openGate(x, y)
    const u = state.crew.find(a => a.x === x && a.y === y)
    if (u) return toggleUnit(u.id)
    if (!sel || !canDeploy(state, sel.id, x, y)) return
    sel.cell = { x, y }
    commands()
  }

  function order(action) {
    if (!apply(action)) return
    sel = null
    commands()
  }

  function commands() {
    const prep = state.phase === 'prep'
    command.replaceChildren(note)
    if (ended()) {
      command.append(button('again', '重新部署', restart, 'rjt-primary'))
    } else if (sel) {
      const id = sel.id, u = unit(id)
      if (sel.cell || (prep && u)) {
        const g = map.view?.geometry
        for (const visual of [2, 3, 1, 0]) {
          const dir = g ? g.dirLogic(visual) : visual
          const face = button('dir-' + dir, '', () => order(u ? { type: 'face', id, dir }
            : { type: 'deploy', id, ...sel.cell, dir }), 'rjt-dir')
          face.append(mark('arrow'))
          face.firstChild.style.transform = 'rotate(' + visual * 90 + 'deg)'
          face.setAttribute('aria-label', '向' + FACING[visual] + (u ? '转向' : '部署'))
          face.setAttribute('aria-pressed', String(dir === sel.dir))
          face.onpointerenter = face.onfocus = () => {
            if (!sel) return
            sel.dir = dir
            sel.turn = !!u
            for (const b of command.querySelectorAll('.rjt-dir')) b.setAttribute('aria-pressed', String(face === b))
          }
          command.append(face)
        }
      }
      if (u && !prep) {
        const cast = button('cast', CREW[id].skill, () => order({ type: 'skill', id }), 'rjt-primary')
        cast.disabled = !ready(u)
        command.append(cast)
      }
      if (u) command.append(button('recall', '撤回', () => order({ type: 'recall', id })))
      command.append(button('cancel', '取消', cancel))
    } else {
      if (prep) command.append(button('drill', '战术演习', rehearse))
      if (script) command.append(button('takeover', '接管', () => {
        script = null
        message = '已接管演习'
        commands()
      }))
      command.append(prep ? button('start', '开始守港', start, 'rjt-primary') :
        button('pause', paused ? '继续' : '暂停', () => { paused = !paused; commands() }, 'rjt-primary'))
    }
    refresh()
  }

  function refresh() {
    const stage = STAGES[state.stage], tip = hint(), done = ended()
    const current = sel && unit(sel.id)
    const op = sel && CREW[sel.id]
    write(wave, (state.wave + 1) + '/' + stage.waves.length)
    write(life, state.life)
    write(kills, state.kills + '/' + state.total)
    write(dp, state.dp)
    write(speed, opts.speed + '×')
    picker.disabled = state.phase === 'run'
    outcome.hidden = !done
    if (done) write(outcome, state.stars ? '防守成功  ' + '★'.repeat(state.stars) : '信标失守')
    let text = message || (state.gateLocked ? '本波锁闸 · 累计回推 ' + state.swept + ' 只'
      : state.gate ? '已开闸 · 回推前可换闸' : '点铜轮开闸，海兽退两格')
    if (tip && !state.gate) text = '建议部署' + CREW[tip.id].name + ' · 点铜轮开闸'
    if (paused) text = '行动暂停'
    if (sel) text = sel.cell ? '选择朝向' : current
      ? state.phase === 'prep' ? '转向' : op.name + '  ' + (ready(current) ? '技能就绪' : '充能 ' + Math.floor(current.sp / (op.sp * HZ) * 100) + '%')
      : op.name + ' · 选择' + (op.block ? '地面' : '高台') + '亮格'
    if (done) text = (training ? '演习' : '行动') + '结束 · 击退 ' + state.kills + ' 只'
    write(note, text)
    cards.forEach((el, id) => {
      const a = unit(id), wait = Math.ceil(state.cool[id] / HZ)
      el.disabled = !!script || done || (!a && (wait > 0 || state.dp < CREW[id].cost || state.crew.length >= stage.cap))
      el.setAttribute('aria-pressed', String(sel?.id === id))
      el.classList.toggle('rjt-hint', (!sel && tip?.id === id) || !!ready(a))
      write(el.lastChild, a ? ready(a) ? '就绪' : '在场' : wait ? wait + 's' : CREW[id].cost)
    })
    for (const { el, x, y, gate } of hitAreas) {
      if (gate) {
        const active = state.gate?.x === x && state.gate.y === y
        el.setAttribute('aria-pressed', String(active))
        el.title = state.gateLocked ? '本波已锁定' : '普通地面海兽退回两格，每只限一次'
        el.disabled = !!(done || script || sel || state.gateLocked || active)
        continue
      }
      const occupant = state.crew.find(u => u.x === x && u.y === y)
      el.disabled = done || !!script || !(occupant || (sel && canDeploy(state, sel.id, x, y)))
      el.classList.toggle('rjt-target', !el.disabled && !occupant && tip?.id === sel?.id && tip?.x === x && tip.y === y)
    }
  }

  return controller(() => {
    opts.speed = integer(opts.speed, 1, 3)
    const config = configuration()
    if (!state || state.stage !== config.stage || Object.keys(DEFAULTS).some(key => state.config[key] !== config[key])) restart()
    else refresh()
  }, { select, openGate, restart, start, rehearse, state: () => structuredClone(state) }, () => map.destroy())
}
