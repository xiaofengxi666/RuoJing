export function mountTidelineCrew(root, options = {}) {
  const { panel, body, opts, controller } = createPanel(root, 'tideline-crew', options)
  const bar = node('div', 'rjt-bar'), title = node('strong'), budget = node('b')
  bar.append(mark('tide'), title, mark('dp'), budget)

  const bio = node('div', 'rjt-bio')
  const art = node('div', 'rjt-portrait')
  const details = node('div', 'rjt-details')
  const role = node('strong'), trait = node('p')
  const stats = node('div', 'rjt-stats')
  const skill = node('div', 'rjt-skill')
  const skillName = node('b'), description = node('p')
  skill.append(skillName, description)
  const grid = node('div', 'rjt-range')
  const rotate = button('rotate', '', () => {
    opts.dir = (opts.dir + 1) % 4
    render()
    opts.onFace?.(opts.activeId, opts.dir)
  })
  const choose = button('choose', '', () => {
    if (opts.onChoose?.(opts.activeId, opts.dir) === false) return
    chosen = opts.activeId
    render()
  }, 'rjt-primary')
  const orders = node('div', 'rjt-orders')
  orders.append(rotate, choose)
  details.append(role, trait, stats, skill, grid, orders)
  bio.append(art, details)
  const dock = node('div', 'rjt-dock')
  const cards = CREW.map((_, id) => crewCard(id, () => {
    opts.activeId = id
    render()
    opts.onInspect?.(id)
  }))
  dock.append(...cards)
  body.append(bar, bio, dock)
  let shown, chosen

  function render() {
    const id = opts.activeId = integer(opts.activeId, 0, CREW.length - 1)
    const dir = opts.dir = integer(opts.dir, 0, 3)
    const op = CREW[id], funds = integer(opts.budget, 0, 99)
    write(title, opts.title)
    write(budget, '费用 ' + funds)
    if (shown !== id) {
      shown = id
      panel.style.setProperty('--signal', op.color)
      const badge = node('div', 'rjt-badge')
      badge.append(node('small', '', op.call), node('strong', '', op.name))
      art.replaceChildren(portrait(id), badge)
      role.replaceChildren(mark('class' + id), op.role + '   /   ' + (op.block ? '地面' : '高台'))
      write(trait, op.trait)
      stats.replaceChildren()
      for (const [label, value] of [['生命', op.hp], [id === 3 ? '治疗' : '攻击', op.power], ['护甲', op.armor], ['阻挡', op.block]]) {
        const item = node('div', '', label)
        item.append(node('b', '', value))
        stats.append(item)
      }
      write(skillName, op.skill + '   ·   ' + op.sp + ' 秒充能')
      write(description, op.detail.replace('{damage}', op.skillPower))
      cards.forEach((card, i) => card.setAttribute('aria-pressed', String(id === i)))
    }

    const range = footprint({ id, dir, x: 3, y: 3 })
    grid.setAttribute('aria-label', '面向' + FACING[dir] + '，覆盖 ' + range.length + ' 格')
    grid.replaceChildren()
    for (let y = 0; y < 7; y++) for (let x = 0; x < 7; x++) {
      const cell = node('i', range.some(p => p.x === x && p.y === y) ? 'rjt-lit' : '')
      if (x === 3 && y === 3) {
        cell.append(mark('arrow'))
        cell.style.transform = 'rotate(' + dir * 90 + 'deg)'
      }
      grid.append(cell)
    }
    const available = Array.isArray(opts.available) && opts.available.includes(id)
    rotate.replaceChildren(mark('rotate'), '朝' + FACING[dir])
    choose.disabled = !available || funds < op.cost
    write(choose, !available ? '不可部署' : funds < op.cost ? '费用不足' :
      (chosen === id ? '已选用' : '选用') + ' · ' + op.cost)
  }
  return controller(render, { current: () => ({ id: opts.activeId, dir: opts.dir }) })
}
