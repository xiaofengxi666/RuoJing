import { createState, rules, step } from './rules.js'

{
  const byId = id => document.getElementById(id)
  const name = color => rules.colors[color]
  let state = createState(0, { slots: rules.slotOptions[0] })

  function chip(color, label) {
    const item = document.createElement('span')
    item.className = 'chip c-' + color
    item.textContent = label ?? name(color)
    return item
  }

  function start(slots) {
    state = step(state, { type: 'restart', slots })
    render(`${state.slots} 个泊位已清空。先看队首外套颜色，再从车库派车。`)
  }

  function pick(column) {
    if (state.phase !== 'play') return
    const before = state
    state = step(state, { type: 'pick', column })
    if (state === before) {
      render(before.platform.includes(null) ? '这条车道已经空了。' : '泊位已满，等有车坐满离站。')
      return
    }
    const { color, boarded, left } = state.last
    const parts = [`${name(color)}色缆车进站`]
    if (boarded) parts.push(`上车 ${boarded} 人`)
    else if (state.phase === 'play') parts.push(`队首是${name(state.front)}色，没人上车`)
    if (left.length) parts.push(`${left.map(name).join('、')}色车坐满发车`)
    if (state.phase === 'won') parts.push(`全部 ${state.total} 位游客已上山`)
    if (state.phase === 'stuck') parts.push(`泊位停满，队首${name(state.front)}色游客没有车可坐`)
    render(parts.join('，') + '。')
  }

  function render(notice) {
    for (const button of byId('slot-options').children)
      button.setAttribute('aria-pressed', String(Number(button.value) === state.slots))

    const line = rules.queue.slice(state.served, state.served + 12)
    byId('queue').replaceChildren(...[...line].map((color, i) => {
      const item = chip(color, i === 0 ? name(color) + '·队首' : name(color))
      if (i === 0) item.classList.add('front')
      return item
    }))
    byId('remaining').textContent = `还剩 ${state.total - state.served} 人`
    byId('progress').style.setProperty('--done', state.served / state.total)

    byId('platform').replaceChildren(...state.platform.map((cabin, i) => {
      const berth = document.createElement('li')
      berth.setAttribute('aria-label', cabin
        ? `${i + 1} 号泊位：${name(cabin.color)}色缆车 ${cabin.load}/${cabin.cap}`
        : `${i + 1} 号泊位：空`)
      if (!cabin) {
        berth.className = 'berth empty'
        berth.textContent = '空泊位'
        return berth
      }
      berth.className = 'berth c-' + cabin.color
      const seats = document.createElement('span')
      seats.className = 'seats'
      for (let n = 0; n < cabin.cap; n++) {
        const seat = document.createElement('i')
        if (n < cabin.load) seat.className = 'taken'
        seats.append(seat)
      }
      berth.append(chip(cabin.color), seats)
      return berth
    }))

    const full = !state.platform.includes(null)
    byId('depot').replaceChildren(...state.depot.map((lane, column) => {
      const row = document.createElement('div')
      row.className = 'lane'
      const button = document.createElement('button')
      button.type = 'button'
      button.id = 'lane-' + column
      button.disabled = state.phase !== 'play' || !lane.length || full
      if (lane.length) {
        const head = lane[0]
        button.className = 'cabin c-' + head.color
        button.setAttribute('aria-label', `派出 ${column + 1} 号车道的${name(head.color)}色缆车，${head.cap} 座`)
        button.innerHTML = `<b>${head.cap}</b><span>${name(head.color)}</span>`
      } else {
        button.className = 'cabin gone'
        button.textContent = '车道空'
      }
      const behind = document.createElement('span')
      behind.className = 'behind'
      behind.append(...lane.slice(1).map(cabin => chip(cabin.color, `${name(cabin.color)}${cabin.cap}`)))
      row.append(button, behind)
      return row
    }))

    const banner = byId('result')
    banner.hidden = state.phase === 'play'
    if (state.phase === 'won') banner.textContent = `收工：${state.picks} 次派车，${state.departed} 辆缆车送完全部 ${state.total} 位游客。`
    if (state.phase === 'stuck') banner.textContent = `停运：${state.served}/${state.total} 位游客上山，队首${name(state.front)}色游客等不到车。点「重新排班」再试。`
    banner.className = 'result ' + state.phase
    byId('stats').textContent = `派车 ${state.picks} 次 · 已发车 ${state.departed} 辆`
    byId('notice').textContent = notice
  }

  for (const slots of rules.slotOptions) {
    const button = document.createElement('button')
    button.type = 'button'
    button.id = 'slots-' + slots
    button.value = slots
    button.textContent = slots + ' 泊位'
    button.addEventListener('click', () => start(slots))
    byId('slot-options').append(button)
  }
  byId('depot').addEventListener('click', event => {
    const button = event.target.closest('button[id^="lane-"]')
    if (button) pick(Number(button.id.slice(5)))
  })
  byId('restart').addEventListener('click', () => start(state.slots))
  start(state.slots)

  window.__ruojingInspect = () => ({
    phase: state.phase, slots: state.slots, served: state.served, total: state.total,
    departed: state.departed, picks: state.picks, front: state.front,
    free: state.platform.filter(cabin => !cabin).length,
    lanes: state.depot.map(lane => lane.length),
  })
  window.__ruojingSelfTests = () => [
    { name: '泊位数量不变', passed: state.platform.length === state.slots },
    { name: '车上人数不超座位', passed: state.platform.every(c => !c || (c.load >= 0 && c.load < c.cap)) },
    { name: '上车人数与座位相符', passed: state.served === departedSeats()
      + state.platform.reduce((sum, c) => sum + (c?.load ?? 0), 0) },
  ]

  // Seats of cabins that already left: every dispatched cabin minus those still at the platform.
  function departedSeats() {
    const seats = code => Number(code.slice(1))
    const dispatched = rules.depot.flatMap((lane, i) => lane.slice(0, lane.length - state.depot[i].length))
    return dispatched.reduce((sum, code) => sum + seats(code), 0)
      - state.platform.reduce((sum, c) => sum + (c?.cap ?? 0), 0)
  }
}
