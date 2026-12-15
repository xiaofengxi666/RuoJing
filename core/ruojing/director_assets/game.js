window.__ruojingReady = false
const element = id => document.getElementById(id)

function launch({ mechanic, stations, focus, goal, limit }) {
  const names = { rewind: '雾港回声', switch: '潮汐换轨', cargo: '满载归航' }
  const plan = {
    rewind: `记住第 ${focus} 站的方向，起航后它会被雾遮住。每站都要选对，失误可回溯一次。`,
    switch: `跟随航标收灯，换边耗 1 格电。电量不够追每一盏，想想该略过哪一站。`,
    cargo: `每站装载或放弃当站货物并入库。超过 ${limit} 箱会丢掉整舱货物，终点自动入库。`,
  }
  const cargo = mechanic === 'cargo'
  const switching = mechanic === 'switch'
  const count = stations.length
  const unit = cargo ? '箱' : '盏'
  document.title = names[mechanic]
  document.querySelector('h1').textContent = names[mechanic]
  let state, marks, message

  function reset() {
    state = { phase: 'menu', mechanic, turn: 0, score: 0, goal, lane: -1, charge: limit, load: 0 }
    marks = []
    message = plan[mechanic]
    render()
  }

  function canChoose(side) {
    return !switching || state.lane === -1 || state.lane === side || state.charge > 0
  }

  function choose(side) {
    if (state.phase !== 'playing' || !canChoose(side)) return
    const target = stations[state.turn]
    if (cargo) {
      if (side === 1) {
        state.score += state.load
        message = `入库 ${state.load} 箱，放弃本次的 ${target} 箱。`
        marks.push('存')
        state.load = 0
      } else if (state.load + target > limit) {
        message = `超载！船舱清空，已入库的 ${state.score} 箱安全。`
        marks.push('×')
        state.load = 0
      } else {
        state.load += target
        message = `装载 ${target} 箱。注意下一站的货量。`
        marks.push(`+${target}`)
      }
    } else if (mechanic === 'rewind' && target !== side) {
      state.phase = state.charge ? 'stranded' : 'lost'
      message = state.charge ? '偏航了！回溯后会显露航标，保留之前收集的灯。' : '再次偏航，航程结束。'
      render()
      return
    } else {
      if (switching && state.lane !== -1 && state.lane !== side) state.charge--
      state.lane = side
      if (target === side) state.score++
      marks.push(target === side ? '✓' : '×')
      message = target === side ? '收到了航灯。' : '略过一盏灯。'
      if (switching) message += state.charge ? '换边消耗一格电。' : '电量已用尽，只能沿当前航道前进。'
    }
    state.turn++
    if (state.turn === count) {
      state.score += state.load
      state.load = 0
      state.phase = state.score >= goal ? 'won' : 'lost'
      message = state.phase === 'won' ? `顺利靠港！共收集 ${state.score} ${unit}。`
        : `抵达港口，还差 ${goal - state.score} ${unit}。${cargo ? '试试提前入库。' : '试试少换一次航道。'}`
    }
    render()
  }

  function render() {
    const { phase, turn, score, charge, lane, load } = state
    const playing = phase === 'playing'
    const stranded = phase === 'stranded'
    const ended = phase === 'won' || phase === 'lost'
    element('position').textContent = phase === 'menu' ? `航线预览 · ${count} 站` : ended ? (phase === 'won' ? '航程达成' : '未达目标') : `第 ${turn + 1} / ${count} 站`
    element('boat').style.transform = `translate(${18 + 464 * turn / count}px, 69px)`
    element('track').replaceChildren(...stations.map((value, index) => {
      const node = document.createElement('span')
      const fog = mechanic === 'rewind' && index === focus - 1
      const hidden = fog && playing && charge > 0
      node.dataset.label = String(index + 1) + (fog && phase === 'menu' ? ' 雾' : '')
      node.className = index < turn ? (marks[index] === '×' ? 'past miss' : 'past') : index === turn && phase !== 'menu' ? 'active' : ''
      node.textContent = marks[index] ?? (hidden ? '?' : cargo ? `+${value}` : value ? '右' : '左')
      return node
    }))
    element('score').textContent = `${cargo ? '入库' : '航灯'} ${score} / ${goal}`
    const channel = lane < 0 ? '任选' : lane ? '右航道' : '左航道'
    element('resource').textContent = cargo ? `船舱 ${load} / ${limit} 箱` : switching ? `${channel} · 电量 ${charge}` : `回溯 ${charge} 次`
    element('status').textContent = message
    element('start').hidden = playing || stranded
    element('start').textContent = ended ? '再看航线' : '开始航行'
    element('rewind').hidden = element('stop').hidden = !stranded
    element('restart').hidden = !playing && !stranded
    element('left').hidden = element('right').hidden = !playing
    element('left').disabled = !canChoose(0)
    element('right').disabled = !canChoose(1)
    element('left').textContent = cargo ? `装载 +${stations[turn] ?? 0}` : '← 左航道'
    element('right').textContent = cargo ? `入库 ${load} 箱` : '右航道 →'
    element('keys').textContent = playing ? '点按按钮或使用 ← →' : stranded ? '按 R 回溯' : '按回车继续'
  }

  element('start').onclick = () => {
    if (state.phase !== 'menu') return reset()
    state.phase = 'playing'
    message = mechanic === 'rewind' ? '逐站选择相应方向。遇到雾区，凭记忆选边。' : plan[mechanic]
    render()
  }
  element('left').onclick = () => choose(0)
  element('right').onclick = () => choose(1)
  element('restart').onclick = reset
  element('rewind').onclick = () => {
    if (state.phase !== 'stranded') return
    state.charge--
    state.phase = 'playing'
    message = '已回到这一站。雾散了，重新选边。'
    render()
  }
  element('stop').onclick = () => {
    state.phase = 'lost'
    message = '航程中止。下次可以试着回溯纠错。'
    render()
  }
  document.addEventListener('keydown', event => {
    if (event.altKey || event.ctrlKey || event.metaKey) return
    const button = { ArrowLeft: 'left', ArrowRight: 'right', KeyR: 'rewind', Enter: 'start' }[event.code]
    if (!button || element(button).hidden) return
    event.preventDefault()
    if (!event.repeat) element(button).click()
  })
  window.__ruojingInspect = () => ({ ...state })
  reset()
  window.__ruojingReady = true
}

fetch('course.json').then(response => response.json()).then(launch).catch(error => {
  element('status').textContent = '航线加载失败，请检查 course.json 后重试。'
  console.error(error)
})
