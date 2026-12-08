const SLOT = 'ruojing-tower-v1'
const state = { wave: 1, coins: 65, towers: { west: 0, east: 1 } }
const restored = localStorage.getItem(SLOT)
if (restored) Object.assign(state, JSON.parse(restored))

const supplies = document.querySelector('#supplies')
const dispatch = document.querySelector('#dispatch')

function render(message) {
  supplies.textContent = `第 ${state.wave} 波 · 金币 ${state.coins}`
  for (const [side, label] of [['west', '西塔'], ['east', '东塔']]) {
    const level = state.towers[side] ?? 0
    document.querySelector(`#${side}`).textContent = level ? `${label} ${level} 级` : `${label}空位`
  }
  dispatch.textContent = message
}

function improve(side, cost, building) {
  const level = state.towers[side] ?? 0
  if (state.coins < cost || (building ? level > 0 : level === 0)) return
  state.coins -= cost
  state.towers[side] = level + 1
  render(building ? '西塔已建造' : '东塔已升级')
}

function nextWave() {
  const power = (state.towers.west ?? 0) + (state.towers.east ?? 0)
  if (power < state.wave) {
    render('火力不足，敌人尚未击退')
    return
  }
  state.wave += 1
  state.coins += 35
  render('已击退本波敌人')
}

const commands = {
  'build-west': () => improve('west', 25, true),
  'upgrade-east': () => improve('east', 35, false),
  wave: nextWave,
  save: () => { localStorage.setItem(SLOT, JSON.stringify(state)); render('进度已保存') },
}
for (const [action, execute] of Object.entries(commands)) {
  document.querySelector(`[data-action="${action}"]`).addEventListener('click', execute)
}
document.addEventListener('keydown', event => {
  if (event.code === 'KeyN' && !event.repeat) nextWave()
})
window.__ruojingInspect = () => ({ wave: state.wave, coins: state.coins, towers: { ...state.towers } })
render(restored ? '已读回保存的进度' : '建塔守住河口')
