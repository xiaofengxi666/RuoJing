import { TICK, gateValue, rules, step } from './rules.js'

export const $ = id => document.getElementById(id)
const nodes = Object.fromEntries([...document.querySelectorAll('[id]')].map(el => [el.id, el]))

function text(id, value) {
  const next = String(value)
  if (nodes[id].textContent !== next) nodes[id].textContent = next
}

function fill(id, ratio) {
  const width = Math.round(Math.max(0, Math.min(1, ratio)) * 1000) / 10 + '%'
  if (nodes[id].style.width !== width) nodes[id].style.width = width
}

const UPGRADE = {
  power: { name: '火力强化', icon: '✦', stat: 'damage', detail: '每发伤害' },
  rate: { name: '速射', icon: '»', stat: 'rate', detail: '每人每秒射击次数' },
  reinforce: { name: '增援', icon: '+', stat: 'squad', detail: '立即补充小队人数' },
  shield: { name: '防爆盾', icon: '◇', stat: 'shield', detail: '接敌与重击的伤亡比例' },
  breach: { name: '破甲弹', icon: '✛', stat: 'breach', detail: '对巨像的伤害倍率' },
  range: { name: '远射', icon: '↗', stat: 'range', detail: '有效射程（米）' },
}
export const upgradeName = id => UPGRADE[id].name

export function setupRoute(trial) {
  const points = [[0, '出发'], ...rules.picks.map((z, i) => [z, i === 0 ? '首次强化' : '再次强化']), [rules.boss.z, '雾潮巨像']]
  if (trial) {
    points.splice(1, points.length - 1, [rules.picks[0], '试玩终点'])
    text('mission', '带领六人小队穿过雾中高架，抵达第一处补给站。')
  }
  const end = points.at(-1)[0]
  for (const [z, label] of points) {
    const li = document.createElement('li')
    const meter = document.createElement('small')
    meter.textContent = z + ' m'
    li.append(label, meter)
    nodes.route.append(li)
  }
  for (const z of [...rules.gates.map(g => g.z), ...rules.picks]) {
    if (z >= end) continue
    const mark = document.createElement('i')
    if (rules.picks.includes(z)) mark.className = 'pick-mark'
    mark.style.left = (z / end * 100) + '%'
    nodes.marks.append(mark)
  }
  text('pulse-help', '按空格或点脉冲按钮，获得 ' + rules.pulseSeconds + ' 秒双倍火力，可挡一次首领重击。每 ' + rules.pulseCooldown + ' 秒可用一次。')
}

function lane(side, label, tone, selected) {
  const button = nodes['lane-' + side]
  if (button.dataset.tone !== tone) button.dataset.tone = tone
  if (button.getAttribute('aria-pressed') !== String(selected)) button.setAttribute('aria-pressed', String(selected))
  text(side + '-value', label)
}

function scan(s) {
  const gate = s.gates.find(g => !g.passed)
  const horde = s.hordes.find(h => !h.gone && h.count > 0 && h.z >= s.z - rules.contactGap)
  const pick = rules.picks[s.nextPick] ?? Infinity
  const next = Math.min(gate?.z ?? Infinity, horde?.z ?? Infinity, pick, rules.boss.z)
  let label = '接近巨像'
  if (next === gate?.z) label = '前方数值门'
  else if (next === horde?.z) label = horde.side === 'all' ? '全幅雾潮' : '半幅雾潮'
  else if (next === pick) label = '前方补给站'
  text('intel-label', label)
  text('intel-distance', Math.max(0, Math.ceil(next - s.z)) + ' m')
  for (const side of ['left', 'right']) {
    let value = '通行', tone = 'clear'
    if (next === gate?.z) {
      const door = gate[side], amount = gateValue(door)
      value = door.op === 'mul' ? '×' + amount : (amount < 0 ? '−' : '+') + Math.abs(amount)
      tone = door.op === 'mul' ? 'gold' : amount < 0 ? 'danger' : 'clear'
    } else if (next === horde?.z && (horde.side === 'all' || horde.side === side)) {
      value = '迎敌'
      tone = 'danger'
    }
    lane(side, value, tone, side === (s.x < 0 ? 'left' : 'right'))
  }
}

export function updateHud(s, trial) {
  const boss = s.phase === 'boss'
  const end = trial ? rules.picks[0] : rules.boss.z
  text('squad-count', s.squad)
  nodes['squad-badge'].classList.toggle('low', s.squad < 15)
  text('kills', s.kills)
  text('sector', boss ? '首领交战' : trial ? '试玩推进' : '高架推进')
  text('distance', boss ? '距巨像 ' + Math.round(rules.boss.z - s.z) + ' m' : Math.min(end, Math.floor(s.z)) + ' / ' + end + ' m')
  fill('progress-fill', boss ? 1 : s.z / end)
  nodes['boss-bar'].hidden = !boss
  nodes.impact.hidden = !boss
  nodes.lanes.hidden = boss
  if (boss) {
    const hp = s.boss.hp / s.boss.max
    text('boss-name', hp < rules.boss.enrage ? '雾潮巨像 · 狂暴' : '雾潮巨像')
    text('boss-hp', Math.ceil(hp * 100) + '%')
    fill('boss-fill', hp)
    const urgent = s.boss.slam <= 1
    nodes.impact.classList.toggle('urgent', urgent)
    text('intel-label', '下次重击')
    text('intel-distance', Math.max(0, s.boss.slam).toFixed(1) + ' s')
    text('impact-label', s.pulseGuard ? '格挡已就位' : urgent ? '重击将至' : '巨像蓄力中')
    fill('impact-fill', 1 - s.boss.slam / rules.boss.slamSeconds)
  } else scan(s)

  const mode = s.pulseTicks ? 'active' : s.cooldownTicks ? 'charging' : 'ready'
  if (nodes.pulse.dataset.mode !== mode) {
    nodes.pulse.dataset.mode = mode
    nodes.pulse.setAttribute('aria-disabled', String(mode !== 'ready'))
  }
  const remaining = mode === 'active' ? s.pulseTicks : s.cooldownTicks
  text('pulse-state', mode === 'ready' ? '就绪' : (mode === 'active' ? '超载 ' : '冷却 ') + Math.ceil(remaining * TICK) + ' s')
  fill('charge-fill', mode === 'active' ? s.pulseTicks * TICK / rules.pulseSeconds : 1 - s.cooldownTicks * TICK / rules.pulseCooldown)
}

export function updatePickTimer(s) {
  text('pick-seconds', Math.ceil(s.pickTimer * TICK) + ' 秒')
  fill('pick-timer', s.pickTimer * TICK / rules.pickSeconds)
}

export function renderPicks(s, choose) {
  text('pick-station', '高架 ' + rules.picks[s.nextPick] + ' m · 补给站')
  updatePickTimer(s)
  nodes['pick-cards'].replaceChildren(...s.options.map((id, index) => {
    const up = UPGRADE[id]
    const after = step(s, { type: 'pick', index })
    const format = n => up.stat === 'shield' ? Math.round(n * 100) + '%' : Number(n.toFixed(2))
    const card = document.createElement('button')
    card.type = 'button'
    card.id = 'pick-' + index
    card.className = 'card'
    card.innerHTML = '<b class="icon" aria-hidden="true">' + up.icon + '</b><strong>' + up.name + '</strong><span class="effect">' +
      format(s[up.stat]) + ' → ' + format(after[up.stat]) + '</span><span class="detail">' + up.detail + '</span><kbd>' + (index + 1) + '</kbd>'
    card.addEventListener('click', () => choose(index))
    return card
  }))
}

function lastLossTip(s) {
  const contact = s.events.find(e => e.type === 'contact')
  if (contact) {
    const side = s.hordes[contact.index].side
    if (side !== 'all') return (side === 'left' ? '左' : '右') + '道的雾潮冲散了小队。下次看到半幅雾潮时，可以提前换到空道。'
    return '全幅雾潮在两条车道都会接敌。可以先对准加码门扩编，再用脉冲迎敌。'
  }
  if (s.events.some(e => e.type === 'slam')) return '巨像的重击耗尽了兵力。在倒计时结束前释放脉冲，可以格挡一次重击。'
  return '穿过负数门会损失队员。提前对准加码门，能把门上的数字打高。'
}

export function renderResult(s, trialEnded) {
  const won = s.phase === 'won'
  nodes.result.classList.toggle('lost', !won && !trialEnded)
  text('result-title', trialEnded ? '试玩结束' : won ? '突围成功' : '小队覆灭')
  text('result-time', Math.round(s.t * TICK) + ' 秒')
  nodes.stars.hidden = !won
  nodes.stars.replaceChildren(...Array.from({ length: 3 }, (_, i) => {
    const star = document.createElement('i')
    star.className = i < s.stars ? 'star on' : 'star'
    return star
  }))
  nodes.stars.setAttribute('aria-label', s.stars + ' 星')
  const stats = [won || trialEnded ? ['幸存', s.squad + ' 人'] : ['推进', Math.floor(s.z) + ' m'], ['峰值兵力', s.peak], ['击倒', s.kills]]
  nodes['result-lines'].replaceChildren(...stats.map(([label, value]) => {
    const cell = document.createElement('div'), dt = document.createElement('dt'), dd = document.createElement('dd')
    dt.textContent = label
    dd.textContent = value
    cell.append(dt, dd)
    return cell
  }))
  const next = rules.stars[s.stars - 1]
  let tip = won ? (next ? '距离下一颗星还差 ' + (next - s.squad) + ' 名幸存者。' : '三颗星全部点亮，小队已突破封锁。') : lastLossTip(s)
  if (trialEnded) tip = '已抵达第一补给站。完整版可继续选强化，推进到雾潮巨像。'
  text('result-tip', tip)
}

// 根据游戏和版本记分，重新打开预览获得的新地址也能读到纪录。
export function runRecord(trial) {
  const key = 'ruojing.fog-tide.best.v1.' + (trial ? 'trial' : 'full')
  let best = null
  try {
    const saved = JSON.parse(localStorage.getItem(key))
    if (saved && ['stars', 'distance', 'survivors'].every(k => Number.isInteger(saved[k]) && saved[k] >= 0)) best = saved
  } catch { /* 存储不可用时保留本次会话的记录 */ }
  function display() {
    nodes['personal-best'].hidden = !best
    if (best) text('personal-best', '个人最佳 · ' + (best.stars ? best.stars + ' 星 / ' + best.survivors + ' 人生还' : best.distance + ' m' + (best.survivors ? ' / ' + best.survivors + ' 人生还' : '')))
  }
  display()
  return s => {
    const current = { stars: s.stars, distance: Math.floor(s.z), survivors: s.squad }
    const order = ['stars', 'distance', 'survivors']
    const difference = best && order.find(k => current[k] !== best[k])
    if (best && (!difference || current[difference] < best[difference])) return
    best = current
    try { localStorage.setItem(key, JSON.stringify(best)) } catch { /* 页面内仍可查看纪录 */ }
    display()
  }
}
