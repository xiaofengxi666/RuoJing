// 雾潮突围的全部玩法规则。页面与离线规则重放共用此文件，因此保持自包含：
// 不导入其他模块，不读时钟，不用 Math.random；随机只来自 createState 传入的种子。
export const TICK = 1 / 30

export const rules = {
  startSquad: 6,
  maxSquad: 999,
  speed: 9,          // 小队前进速度，米/秒
  steerSpeed: 3.2,   // 横移速度，车道单位/秒（-1 左缘，1 右缘）
  range: 30,         // 射程，米
  damage: 1,         // 单发伤害
  rate: 1,           // 每名队员每秒射击次数
  contactGap: 1.2,   // 尸群与小队相距小于此值即接敌
  aggro: 60,         // 尸群在此距离内开始冲锋
  hordeSpeed: 2.6,
  pickSeconds: 10,   // 三选一超时后自动取第一项
  pulseSeconds: 2,   // 持续期间火力翻倍，可挡一次首领重击
  pulseCooldown: 12, // 从释放开始计时，强化选择时冻结
  bossStop: 18,      // 小队停在首领前方的距离
  // 左右两扇门。add 门可以被射击改写数值，mul 门固定。
  gates: [
    { z: 32, left: { op: 'add', value: 5, hardness: 3, cap: 25 }, right: { op: 'mul', value: 2 } },
    { z: 90, left: { op: 'mul', value: 2 }, right: { op: 'add', value: -8, hardness: 3, cap: 30 } },
    { z: 190, left: { op: 'add', value: 15, hardness: 6, cap: 50 }, right: { op: 'mul', value: 2 } },
    { z: 260, left: { op: 'add', value: -25, hardness: 5, cap: 40 }, right: { op: 'mul', value: 2 } },
    { z: 380, left: { op: 'mul', value: 3 }, right: { op: 'add', value: 30, hardness: 10, cap: 100 } },
    { z: 440, left: { op: 'add', value: -50, hardness: 8, cap: 80 }, right: { op: 'mul', value: 2 } },
  ],
  // side 为 all 的尸群铺满路面；left/right 只占半边，可以绕开。
  hordes: [
    { z: 62, side: 'all', count: 30, hp: 1 },
    { z: 130, side: 'right', count: 60, hp: 1 },
    { z: 228, side: 'all', count: 90, hp: 1.5 },
    { z: 300, side: 'left', count: 200, hp: 1.5 },
    { z: 335, side: 'all', count: 150, hp: 2 },
    { z: 420, side: 'all', count: 300, hp: 2 },
    { z: 505, side: 'right', count: 500, hp: 2 },
    { z: 540, side: 'all', count: 400, hp: 2.5 },
  ],
  picks: [150, 350],
  stars: [150, 400], // 剩余兵力达到即得 2 星、3 星
  boss: { z: 600, hp: 9000, slamSeconds: 2.4, slamKill: 10, slamShare: 0.06, enrage: 0.4 },
  upgrades: ['power', 'rate', 'reinforce', 'shield', 'breach', 'range'],
}

const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v))
const sideOf = x => x < 0 ? 'left' : 'right'

// 简单可复现的 32 位伪随机数，只用于三选一的候选项。
function random(seed) {
  let a = seed >>> 0
  return () => {
    a = (a + 0x6D2B79F5) >>> 0
    let t = Math.imul(a ^ (a >>> 15), 1 | a)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

export function createState(seed = 0) {
  return {
    seed: seed >>> 0, phase: 'title', t: 0,
    z: 0, x: 0, tx: 0,
    squad: rules.startSquad, peak: rules.startSquad, kills: 0,
    pulseTicks: 0, cooldownTicks: 0, pulseGuard: false,
    damage: rules.damage, rate: rules.rate, range: rules.range, shield: 1, breach: 1,
    gates: rules.gates.map(g => ({ z: g.z, passed: null, left: { ...g.left }, right: { ...g.right } })),
    hordes: rules.hordes.map(h => ({ ...h, pool: h.count * h.hp, gone: false })),
    nextPick: 0, options: [], pickTimer: 0, taken: [],
    boss: { hp: rules.boss.hp, max: rules.boss.hp, slam: rules.boss.slamSeconds },
    stars: 0, events: [],
  }
}

function clone(s) {
  return {
    ...s, events: [], taken: [...s.taken], options: [...s.options], boss: { ...s.boss },
    gates: s.gates.map(g => ({ ...g, left: { ...g.left }, right: { ...g.right } })),
    hordes: s.hordes.map(h => ({ ...h })),
  }
}

export function gateValue(door) {
  return door.op === 'add' ? Math.trunc(door.value) : door.value
}

function applyGate(n, gate) {
  const side = sideOf(n.x)
  const door = gate[side]
  const before = n.squad
  const v = gateValue(door)
  n.squad = clamp(door.op === 'mul' ? n.squad * v : n.squad + v, 0, rules.maxSquad)
  gate.passed = side
  n.events.push({ type: 'gate', index: n.gates.indexOf(gate), side, before, after: n.squad })
}

const blocks = (h, x) => h.side === 'all' || h.side === sideOf(x)
const alive = h => !h.gone && h.count > 0

function fire(n) {
  let pool = n.squad * n.damage * n.rate * TICK * (n.pulseTicks > 0 ? 2 : 1)
  if (pool <= 0) return
  const ahead = n.hordes
    .filter(h => alive(h) && blocks(h, n.x) && h.z - n.z <= n.range && h.z >= n.z)
    .sort((a, b) => a.z - b.z)
  for (const h of ahead) {
    const before = h.count
    const used = Math.min(pool, h.pool)
    h.pool -= used
    pool -= used
    h.count = h.pool <= 1e-9 ? 0 : Math.ceil(h.pool / h.hp - 1e-9)
    if (before > h.count) {
      n.kills += before - h.count
      n.events.push({ type: 'kill', index: n.hordes.indexOf(h), count: before - h.count })
    }
    if (pool <= 0) return
  }
  if (ahead.length) return
  if (n.phase === 'boss') {
    const dealt = pool * n.breach
    n.boss.hp = Math.max(0, n.boss.hp - dealt)
    n.events.push({ type: 'boss-hit', amount: dealt })
    return
  }
  const side = sideOf(n.x)
  const gate = n.gates.find(g => !g.passed && g.z >= n.z && g.z - n.z <= n.range)
  const door = gate?.[side]
  if (door?.op === 'add' && door.value < door.cap) {
    door.value = Math.min(door.cap, door.value + pool / door.hardness)
    n.events.push({ type: 'gate-hit', index: n.gates.indexOf(gate), side })
  }
}

function openPick(n) {
  const roll = random(n.seed * 31 + n.nextPick * 7919 + 1)
  const pool = rules.upgrades.filter(id => !(id === 'breach' && n.nextPick === 0))
  const options = []
  while (options.length < 3) {
    const id = pool[Math.floor(roll() * pool.length)]
    if (!options.includes(id)) options.push(id)
  }
  n.phase = 'pick'
  n.options = options
  n.pickTimer = Math.round(rules.pickSeconds / TICK)
  n.events.push({ type: 'pick-open' })
}

function choose(state, index, auto = false) {
  if (state.phase !== 'pick') return state
  const id = state.options[index]
  if (!id) return state
  const n = clone(state)
  if (id === 'power') n.damage *= 1.4
  if (id === 'rate') n.rate *= 1.3
  if (id === 'reinforce') n.squad = clamp(n.squad + 10 + Math.floor(n.squad * 0.3), 0, rules.maxSquad)
  if (id === 'shield') n.shield *= 0.6
  if (id === 'breach') n.breach *= 1.8
  if (id === 'range') n.range += 10
  n.peak = Math.max(n.peak, n.squad)
  n.taken.push(id)
  n.options = []
  n.nextPick++
  n.phase = n.z >= rules.boss.z - rules.bossStop ? 'boss' : 'run'
  n.events.push({ type: 'pick', id, auto })
  return n
}

function tick(state) {
  if (!['run', 'boss', 'pick'].includes(state.phase)) return state
  const n = clone(state)
  n.t++
  if (n.phase === 'pick') {
    if (--n.pickTimer <= 0) return choose(n, 0, true)
    return n
  }
  const steer = rules.steerSpeed * TICK
  n.x = clamp(n.x + clamp(n.tx - n.x, -steer, steer), -1, 1)

  if (n.phase === 'run') {
    n.z = Math.min(n.z + rules.speed * TICK, rules.boss.z - rules.bossStop)
    if (n.z >= rules.boss.z - rules.bossStop) {
      n.phase = 'boss'
      n.events.push({ type: 'boss-start' })
    }
  }
  for (const gate of n.gates) if (!gate.passed && gate.z <= n.z) applyGate(n, gate)

  fire(n)

  for (const h of n.hordes) {
    if (!alive(h)) continue
    if (h.z - n.z < rules.aggro) h.z -= rules.hordeSpeed * TICK
    if (h.z - n.z > rules.contactGap) continue
    if (!blocks(h, n.x)) {
      if (h.z < n.z - 3) h.gone = true
      continue
    }
    const loss = Math.ceil(h.count * n.shield)
    n.events.push({ type: 'contact', index: n.hordes.indexOf(h), loss: Math.min(loss, n.squad) })
    n.kills += h.count
    n.squad = Math.max(0, n.squad - loss)
    h.count = 0
    h.pool = 0
    h.gone = true
  }

  if (n.phase === 'boss' && n.boss.hp > 0) {
    n.boss.slam -= TICK
    if (n.boss.slam <= 0) {
      const raw = rules.boss.slamKill + n.squad * rules.boss.slamShare
      const blocked = n.pulseTicks > 0 && n.pulseGuard
      const loss = blocked ? 0 : Math.min(n.squad, Math.ceil(raw * n.shield))
      if (blocked) n.pulseGuard = false
      n.squad -= loss
      const enraged = n.boss.hp < n.boss.max * rules.boss.enrage
      n.boss.slam += rules.boss.slamSeconds * (enraged ? 0.65 : 1)
      n.events.push({ type: 'slam', loss, enraged, blocked })
    }
  }

  if (n.pulseTicks > 0 && --n.pulseTicks === 0) n.pulseGuard = false
  if (n.cooldownTicks > 0) n.cooldownTicks--
  n.peak = Math.max(n.peak, n.squad)
  if (n.squad <= 0) {
    n.phase = 'lost'
    n.events.push({ type: 'lost' })
  } else if (n.phase === 'boss' && n.boss.hp <= 0) {
    n.phase = 'won'
    n.stars = n.squad >= rules.stars[1] ? 3 : n.squad >= rules.stars[0] ? 2 : 1
    n.events.push({ type: 'won' })
  } else if (n.phase === 'run' && n.nextPick < rules.picks.length && n.z >= rules.picks[n.nextPick]) {
    openPick(n)
  }
  return n
}

export function step(state, action) {
  if (action === 'restart' || action?.type === 'restart') return { ...createState(state.seed), phase: 'run' }
  if (action?.type === 'start') return state.phase === 'title' ? { ...state, phase: 'run' } : state
  if (action?.type === 'pulse') {
    if (!['run', 'boss'].includes(state.phase) || state.cooldownTicks > 0) return state
    return { ...state, pulseTicks: Math.round(rules.pulseSeconds / TICK),
      cooldownTicks: Math.round(rules.pulseCooldown / TICK), pulseGuard: true, events: [{ type: 'pulse' }] }
  }
  if (action?.type === 'steer') {
    const x = Number(action.x)
    // 标题页也能先选车道，出发后小队直接向那一侧横移。
    if (!Number.isFinite(x) || ['won', 'lost'].includes(state.phase)) return state
    return { ...state, tx: clamp(x, -1, 1) }
  }
  if (action?.type === 'pick') return choose(state, action.index)
  if (action === 'tick') return tick(state)
  return state
}
