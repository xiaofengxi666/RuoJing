// Single source of truth for browsers and the offline QuickJS runner.
// Coordinates are tile centres. Timing in the content tables is in seconds.
export const HZ = 10
export const CURRENT = { distance: 2, ticks: 5 }
export const PULSE = { warning: 18, radius: 2.3, interval: 7 * HZ }
export const DIR = [[1, 0], [0, 1], [-1, 0], [0, -1]]
export const FACING = ['右', '下', '左', '上']

// Change individual ranges here. A pair is [steps forward, tiles to the right].
function fan(depth, width, back = 0) {
  const offsets = []
  for (let d = -back; d <= depth; d++)
    for (let w = -width; w <= width; w++) offsets.push([d, w])
  return offsets
}

export const CREW = [
  { name: '绯羽', call: 'KESTREL', role: '领航员', color: '#ff8353', cost: 9,
    hp: 1580, armor: 48, power: 192, interval: 1, block: 2, range: fan(1, 0),
    sp: 16, initial: 8, skill: '流火回旋', time: 0, skillPower: 560, detail: '对周围九格地面敌人造成 {damage} 点伤害，回复 8 费用。',
    trait: '阻挡 2 名敌人，施放技能补充费用。' },
  { name: '白汀', call: 'TERN', role: '瞭望手', color: '#73d3ff', cost: 11,
    hp: 920, armor: 25, power: 158, interval: .7, block: 0, range: fan(3, 1),
    sp: 18, initial: 7, skill: '穿云', time: 8, detail: '8 秒内同时锁定两名敌人，每 0.4 秒射击一次。',
    trait: '优先对空，擅长拦截轻型目标。' },
  { name: '砾岸', call: 'BASALT', role: '守堤人', color: '#e8bc6e', cost: 15,
    hp: 2950, armor: 120, power: 145, interval: 1.3, block: 3, range: fan(1, 0),
    sp: 20, initial: 9, skill: '不沉壁垒', time: 9, detail: '自身恢复 1200 生命，9 秒内所受伤害降低 70%。',
    trait: '阻挡 3 名敌人，适合守住交汇处。' },
  { name: '汐音', call: 'MARINE', role: '船医', color: '#4feac1', cost: 14,
    hp: 980, armor: 30, power: 216, interval: 1.6, block: 0, range: fan(3, 1, 1),
    sp: 23, initial: 11, skill: '鲸落之歌', time: 7, detail: '全队立即恢复 700 生命，7 秒内同时治疗两人。',
    trait: '优先治疗范围内生命比例最低的队员。' },
  { name: '夜珀', call: 'UMBRA', role: '观星师', color: '#bd96ff', cost: 19,
    hp: 990, armor: 27, power: 302, interval: 1.8, block: 0, range: fan(2, 1).concat([[3, 0]]),
    sp: 24, initial: 10, skill: '凝星', time: 0, skillPower: 900, detail: '对范围内敌人造成 {damage} 点法术伤害，冻结 3 秒。',
    trait: '可对空，法术在小范围内溅射，无视护甲。' },
  { name: '灯柚', call: 'CITRUS', role: '巡桥员', color: '#ffcf46', cost: 13,
    hp: 1860, armor: 62, power: 238, interval: 1.1, block: 2, range: [[0, 0], [1, 0], [2, 0]],
    sp: 19, initial: 9, skill: '雷光阵列', time: 7, skillPower: 180, detail: '7 秒内每次打击附加 {damage} 点伤害，并短暂停滞目标。',
    trait: '同时攻击两个地面目标，再部署只需 6 秒。' },
]

export const FOES = {
  crab: { name: '礁钳', hp: 590, power: 145, armor: 18, speed: .61, interval: 1.6, note: '结队沿栈桥前进。' },
  dart: { name: '闪鳍', hp: 420, power: 128, armor: 6, speed: 1.15, interval: 1, note: '移速快，容易穿过阻挡上限。' },
  ray: { name: '浮翼', hp: 795, power: 0, armor: 14, speed: .75, air: true, note: '飞越栈桥和回潮闸，靠白汀或夜珀击落。' },
  shell: { name: '岩甲', hp: 2010, power: 292, armor: 126, speed: .42, interval: 2.2, note: '厚壳抵挡物理伤害，怕法术。' },
  bell: { name: '鸣钟水母', hp: 1260, power: 190, armor: 30, speed: .51, interval: 2.9, note: '远程电击两格内最近的队员，需要医疗支援。' },
  crown: { name: '渊冠', hp: 6450, power: 427, armor: 86, speed: .37, interval: 2.3, leak: 3,
    note: '无视回潮闸，突破扣 3 耐久。半血加速，每 7 秒冲击周围两格。' },
}

// . sea   # concrete road   + elevated deck   X service machinery
// > whirlpool   B lighthouse   T tidal gate. Only listed waypoints turn a path.
// Each wave has [seconds from start, [kind, path, count, spacing, offset, head start][]].
export const STAGES = [
  {
    code: '01', name: '晴湾栈桥', subtitle: 'SUNLIT PIER', difficulty: '初航',
    briefing: '两条折桥绕过浅滩。让砾岸守住长桥，点桥上的铜轮开启回潮闸，拖慢成群的闪鳍。',
    grid: [
      '.>..X..+..',
      '.###+.++..',
      '.++T####X.',
      '>#..+++#..',
      '.#XT#####B',
      '.###..X++.',
    ],
    paths: [
      [[1, 0], [1, 1], [3, 1], [3, 2], [7, 2], [7, 4], [9, 4]],
      [[0, 3], [1, 3], [1, 5], [3, 5], [3, 4], [9, 4]],
    ],
    patrol: [[0, 6, 2, 2], [1, 4, 3, 2]], budget: 54, cap: 5, strength: 1,
    waves: [
      [0, [['crab', 0, 1, 0, 0, 1.78], ['crab', 0, 3, 2.6, 0, .45], ['crab', 1, 1, 0, 0, 1.25], ['dart', 1, 3, 2, 5]]],
      [17, [['shell', 0, 1], ['crab', 1, 4, 1.9], ['ray', 0, 2, 2.5, 3], ['dart', 0, 3, 1.5, 6]]],
      [36, [['shell', 1, 2, 4], ['crab', 0, 3, 1.8], ['ray', 1, 2, 3, 5], ['dart', 1, 3, 1.2, 8], ['shell', 0, 1, 0, 7]]],
    ],
  },
  {
    code: '02', name: '落日船坞', subtitle: 'COPPER DOCK', difficulty: '进阶',
    briefing: '两群海兽从相反方向涌来，中桥的海兽会抄近路转向另一座灯塔。两塔共用耐久，注意浮翼不受闸门影响。',
    grid: [
      '.X++...##B',
      '>#T#+.+#+.',
      '..+#####X.',
      '.+.+#++.+.',
      '.+X.###T#>',
      '.B###..++.',
    ],
    paths: [
      [[0, 1], [3, 1], [3, 2], [7, 2], [7, 0], [9, 0]],
      [[9, 4], [4, 4], [4, 5], [1, 5]],
      [[0, 1], [3, 1], [3, 2], [4, 2], [4, 5], [1, 5]],
    ],
    patrol: [[2, 6, 2, 2]], budget: 54, cap: 6, strength: 1.06,
    waves: [
      [0, [['crab', 1, 1, 0, 0, 1.95], ['dart', 0, 4, 1.6, 0, .7], ['crab', 1, 3, 2.5, 2], ['bell', 2, 1, 0, 7]]],
      [16, [['shell', 1, 2, 4.5], ['crab', 2, 5, 1.6], ['ray', 0, 3, 2.4, 4]]],
      [34, [['ray', 1, 3, 2.4], ['bell', 0, 2, 4.2], ['shell', 0, 1, 0, 3], ['dart', 2, 5, 1.2, 6]]],
      [51, [['shell', 2, 2, 4.3], ['crab', 0, 3, 1.8], ['bell', 1, 2, 3, 3], ['ray', 0, 2, 2.8, 6], ['dart', 1, 4, 1.1, 7]]],
    ],
  },
  {
    code: '03', name: '深蓝信标', subtitle: 'THE ABYSS', difficulty: '决战',
    briefing: '四路绕着内港汇入一座弯桥。一处闸门能拦两路，另一处能压住侧翼。渊冠不受回潮影响，半血时会发出冲击。',
    grid: [
      '..>####+..',
      '.+X######.',
      '..+T++#+#X',
      '>######+T.',
      '.+..+##B#.',
      '.>####.X#>',
    ],
    paths: [
      [[0, 3], [3, 3], [3, 1], [6, 1], [6, 4], [7, 4]],
      [[1, 5], [5, 5], [5, 3], [3, 3], [3, 1], [6, 1], [6, 4], [7, 4]],
      [[2, 0], [6, 0], [6, 4], [7, 4]],
      [[9, 5], [8, 5], [8, 1], [6, 1], [6, 4], [7, 4]],
    ],
    patrol: [], budget: 48, cap: 6, strength: 1.15,
    waves: [
      [0, [['crab', 0, 3, 1.9, 0, 1.05], ['dart', 1, 4, 1.3, 2], ['crab', 2, 3, 2.1, 6]]],
      [17, [['shell', 0, 2, 3.5], ['ray', 1, 3, 2], ['dart', 3, 3, 1.6, 4], ['bell', 2, 2, 3.4, 4]]],
      [35, [['shell', 3, 2, 4], ['bell', 1, 2, 4], ['ray', 2, 3, 2, 3], ['crab', 0, 4, 1.7, 3], ['dart', 2, 2, 1.2, 7]]],
      [53, [['crown', 0, 1], ['crab', 2, 4, 1.9, 2], ['shell', 1, 2, 4, 3], ['ray', 0, 3, 2.4, 6], ['dart', 3, 4, 1.2, 11]]],
    ],
  },
]

export const DEFAULTS = { supply: 0, durability: 3, power: 100, pressure: 100 }
export const clamp = (n, lo, hi) => Math.max(lo, Math.min(hi, n))
const square = (a, b) => Math.max(Math.abs(a.x - b.x), Math.abs(a.y - b.y))
export const routeLength = path => path.reduce((s, p, i) => s + (i ? squareAt(path[i - 1], p) : 0), 0)
const squareAt = (a, b) => Math.abs(a[0] - b[0]) + Math.abs(a[1] - b[1])

export function onPath(path, progress) {
  for (let i = 1; i < path.length; i++) {
    const a = path[i - 1], b = path[i], dist = squareAt(a, b)
    if (progress < dist || i === path.length - 1) {
      const dx = Math.sign(b[0] - a[0]), dy = Math.sign(b[1] - a[1])
      return { x: a[0] + dx * progress, y: a[1] + dy * progress, dx, dy }
    }
    progress -= dist
  }
}

export function footprint(unit) {
  const [dx, dy] = DIR[unit.dir]
  return CREW[unit.id].range.map(([f, r]) => ({ x: unit.x + dx * f - dy * r, y: unit.y + dy * f + dx * r }))
}

export function inRange(unit, target) {
  const [dx, dy] = DIR[unit.dir]
  const x = Math.round(target.x) - unit.x, y = Math.round(target.y) - unit.y
  const forward = dx * x + dy * y, across = dx * y - dy * x
  return CREW[unit.id].range.some(([f, r]) => f === forward && r === across)
}

export function canDeploy(s, id, x, y) {
  const op = CREW[id]
  return Boolean(op && s.cool[id] === 0 && s.dp >= op.cost && s.crew.length < STAGES[s.stage].cap
    && STAGES[s.stage].grid[y]?.[x] === (op.block ? '#' : '+')
    && !s.crew.some(u => u.id === id || (u.x === x && u.y === y)))
}

function plan(stage) {
  const list = []
  stage.waves.forEach(([time, groups], wave) => {
    for (const [kind, lane, count, gap = 0, delay = 0, head = 0] of groups)
      for (let i = 0; i < count; i++) list.push({
        kind, lane, wave, tick: Math.round((time + delay + i * gap) * HZ), head: i ? 0 : head,
      })
  })
  return list.sort((a, b) => a.tick - b.tick)
}
export const SCHEDULES = STAGES.map(plan)

export function enemyHealth(s,kind) {
  return Math.round(FOES[kind].hp * STAGES[s.stage].strength * s.config.pressure / 100)
}

function spawn(s) {
  const queue = SCHEDULES[s.stage], stage = STAGES[s.stage]
  while (queue[s.spawned]?.tick <= s.tick) {
    const { kind, lane, head } = queue[s.spawned++]
    const route = stage.paths[lane], max = enemyHealth(s,kind)
    s.foes.push({ id: s.spawned, kind, lane, hp: max, max, progress: head, left: routeLength(route) - head,
      ...onPath(route, head), blocked: -1, cd: 5, stun: 0, rage: false })
    if (kind === 'crown') s.events.push({ type: 'boss' })
  }
}

function deploy(s, id, x, y, dir) {
  const op = CREW[id]
  s.dp -= op.cost
  s.crew.push({ id, x, y, dir, hp: op.hp, sp: op.initial * HZ, active: 0, cd: 1 })
  s.events.push({ type: 'deploy', id, x, y })
}

export function createState(seed = 1, options = {}) {
  const stage = Number.isInteger(options?.stage) && STAGES[options.stage] ? options.stage : 0
  const config = { ...DEFAULTS }
  for (const key of Object.keys(config)) if (Number.isFinite(options?.[key])) config[key] = options[key]
  const level = STAGES[stage]
  const s = {
    seed, stage, config, phase: 'prep', tick: 0, wave: 0, spawned: 0, total: SCHEDULES[stage].length,
    dp: level.budget + config.supply, life: config.durability, kills: 0, escaped: 0, stars: 0,
    casts: 0, fallen: 0, crew: [], cool: CREW.map(() => 0), foes: [], events: [],
    gate: null, gateLocked: false, swept: 0,
  }
  for (const slot of level.patrol) deploy(s, ...slot)
  spawn(s)
  s.events = []
  return s
}

function refund(s, id) {
  return s.phase === 'prep' ? CREW[id].cost : Math.floor(CREW[id].cost / 2)
}

function recall(s, u, fallen) {
  if (!fallen) s.dp = Math.min(99, s.dp + refund(s, u.id))
  if (s.phase === 'run') s.cool[u.id] = (u.id === 5 ? 6 : 16) * HZ
  s.crew.splice(s.crew.indexOf(u), 1)
  for (const e of s.foes) if (e.blocked === u.id) e.blocked = -1
  if (fallen) s.fallen++
  s.events.push({ type: fallen ? 'fallen' : 'recall', id: u.id, x: u.x, y: u.y })
}

function hurt(s, e, power, src, stun = 0) {
  const damage = Math.min(e.hp, Math.round(power * s.config.power / 100))
  e.hp -= damage
  e.stun = Math.max(e.stun, stun)
  s.events.push({ type: 'hit', src, target: e.id, x: e.x, y: e.y, amount: damage, air: !!FOES[e.kind].air })
  if (e.hp <= 0) {
    s.events.push({ type: 'kill', src, kind: e.kind, x: e.x, y: e.y, air: !!FOES[e.kind].air })
    s.kills++
    s.dp = Math.min(99, s.dp + 1)
  }
}

function heal(s, u, amt, src) {
  const gain = Math.min(amt, CREW[u.id].hp - u.hp)
  if (gain > 0) {
    u.hp += gain
    s.events.push({ type: 'heal', src, target: u.id, x: u.x, y: u.y, amount: gain })
  }
}

function cast(s, u) {
  const op = CREW[u.id]
  u.sp = 0
  u.active = op.time * HZ
  s.casts++
  s.events.push({ type: 'skill', id: u.id, dir: u.dir, x: u.x, y: u.y })
  if (u.id === 0) {
    for (const e of s.foes) if (square(u, e) < 1.5 && !FOES[e.kind].air) hurt(s, e, op.skillPower, u.id)
    s.dp = Math.min(99, s.dp + 8)
  }
  if (u.id === 2) heal(s, u, 1200, u.id)
  if (u.id === 3) for (const ally of s.crew) heal(s, ally, 700, u.id)
  if (u.id === 4) for (const e of s.foes) if (inRange(u, e)) hurt(s, e, op.skillPower, u.id, 3 * HZ)
  if (u.active) u.cd = 0
  s.foes = s.foes.filter(e => e.hp > 0)
}

function fire(s, u) {
  const op = CREW[u.id]
  if (u.id === 3) {
    const wounded = s.crew.filter(a => a.hp < CREW[a.id].hp && inRange(u, a))
      .sort((a, b) => a.hp / CREW[a.id].hp - b.hp / CREW[b.id].hp)
    if (!wounded.length) return
    for (const target of wounded.slice(0, u.active ? 2 : 1)) heal(s, target, op.power, u.id)
  } else {
    const candidates = s.foes.filter(e => e.hp > 0 && (!op.block || !FOES[e.kind].air)
      && (e.blocked === u.id || inRange(u, e)))
    if (!candidates.length) return
    const priority = e => (u.id === 1 && FOES[e.kind].air ? -100 : e.blocked === u.id ? -50 : 0) + e.left
    candidates.sort((a, b) => priority(a) - priority(b))
    const count = (u.id === 5 || (u.id === 1 && u.active)) ? 2 : 1
    for (const target of candidates.slice(0, count)) {
      if (u.id === 4) {
        for (const e of s.foes) if (e.hp > 0 && square(e, target) < .92) hurt(s, e, op.power, u.id)
      } else {
        const boost = u.id === 5 && u.active
        hurt(s, target, Math.max(65, op.power - FOES[target.kind].armor) + (boost ? op.skillPower : 0), u.id, boost ? 5 : 0)
      }
    }
  }
  u.cd = u.id === 1 && u.active ? 4 : Math.round(op.interval * HZ)
}

function strike(s, e, u, power) {
  const defense = CREW[u.id]
  const damage = Math.min(u.hp, Math.round(Math.max(24, power - defense.armor) * (u.id === 2 && u.active ? .3 : 1)))
  u.hp -= damage
  s.events.push({ type: 'strike', id: e.id, target: u.id, x: e.x, y: e.y, amount: damage, tx: u.x, ty: u.y })
  if (!u.hp) recall(s, u, true)
}

function moveAlong(e, lane, progress) {
  e.progress = progress
  e.left = routeLength(lane) - progress
  Object.assign(e, onPath(lane, progress))
}

// A gate catches a centre crossing, even at a turn. Retreat uses the same
// lane, so a crowd on a junction separates back into its incoming branches.
function drift(s, e, mob) {
  const lane = STAGES[s.stage].paths[e.lane]
  const next = e.progress + mob.speed * (e.rage ? 1.6 : 1) / HZ
  const crossing = Math.floor(e.progress) + 1
  if (s.gate && !e.swept && !mob.air && e.kind !== 'crown' && crossing <= next) {
    const { x, y } = onPath(lane, crossing)
    if (x === s.gate.x && y === s.gate.y) {
      moveAlong(e, lane, crossing)
      e.swept = s.gateLocked = true
      e.current = CURRENT.ticks
      s.swept++
      s.events.push({ type: 'tide', x, y, target: e.id })
      return
    }
  }
  moveAlong(e, lane, next)
}

function advance(s, e) {
  if (e.stun > 0) { e.stun--; return }
  if (e.current) {
    moveAlong(e, STAGES[s.stage].paths[e.lane], Math.max(0, e.progress - CURRENT.distance / CURRENT.ticks))
    e.current--
    return
  }
  const mob = FOES[e.kind]
  if (e.kind === 'crown' && !e.rage && e.hp <= e.max / 2) {
    e.rage = true
    e.pulse = 12
    s.events.push({ type: 'rage', x: e.x, y: e.y })
  }
  if (e.rage && --e.pulse <= 0) {
    e.pulse = PULSE.interval
    s.events.push({ type: 'pulse', x: e.x, y: e.y })
    for (const u of [...s.crew]) if (square(e, u) <= PULSE.radius) strike(s, e, u, 385)
  }
  let target = s.crew.find(u => u.id === e.blocked)
  if (!target && !mob.air) {
    target = s.crew.find(u => square(u, e) < .59
      && s.foes.filter(f => f.hp > 0 && f.blocked === u.id).length < CREW[u.id].block)
    if (target) e.blocked = target.id
  }
  if (!target) {
    drift(s, e, mob)
    if (e.current) return
    if (e.left <= 0) {
      e.hp = 0
      const loss = mob.leak || 1
      s.life = Math.max(0, s.life - loss)
      s.escaped++
      s.events.push({ type: 'leak', kind: e.kind, x: e.x, y: e.y, loss })
      return
    }
    if (e.kind === 'bell') {
      target = s.crew.filter(u => square(u, e) <= 2).sort((a, b) => square(a, e) - square(b, e))[0]
    }
  }
  if (e.cd > 0) e.cd--
  if (target && e.cd === 0) {
    strike(s, e, target, mob.power)
    e.cd = Math.round(mob.interval * HZ)
  }
}

function checkEnd(s) {
  if (s.life === 0) s.phase = 'lost'
  else if (s.kills + s.escaped === s.total) {
    s.stars = s.escaped === 0 ? 3 : s.escaped === 1 ? 2 : 1
    s.phase = 'won'
  }
}

function tick(s) {
  s.tick++
  if (s.tick % HZ === 0) s.dp = Math.min(99, s.dp + 1)
  s.cool = s.cool.map(n => Math.max(0, n - 1))
  const next = STAGES[s.stage].waves[s.wave + 1]
  if (next && next[0] * HZ === s.tick) {
    s.wave++
    s.gate = null
    s.gateLocked = false
    s.events.push({ type: 'wave', wave: s.wave })
  }
  spawn(s)
  for (const u of s.crew) {
    const max = CREW[u.id].sp * HZ
    if (u.active) u.active--
    else if (u.sp < max && ++u.sp === max) s.events.push({ type: 'ready', id: u.id })
    if (u.cd > 0) u.cd--
    if (!u.cd) fire(s, u)
  }
  for (const e of s.foes) {
    if (!s.life) break
    if (e.hp > 0) advance(s, e)
  }
  s.foes = s.foes.filter(e => e.hp > 0)
  checkEnd(s)
}

// The input state is never modified, even on successive replay frames.
export function step(state, action) {
  const type = typeof action === 'string' ? action : action?.type
  if (type === 'restart') return createState(state.seed, { ...state.config, stage: action?.stage ?? state.stage })
  if (!['prep', 'run'].includes(state.phase)) return state
  const s = { ...state, crew: state.crew.map(u => ({ ...u })), foes: state.foes.map(e => ({ ...e })),
    cool: [...state.cool], events: [] }
  const { id, x, y, dir } = action || {}
  const u = s.crew.find(a => a.id === id)
  if (type === 'tick' && s.phase === 'run') tick(s)
  else if (type === 'start' && s.phase === 'prep') s.phase = 'run'
  else if (type === 'gate' && !s.gateLocked && [x, y].every(Number.isInteger)
    && STAGES[s.stage].grid[y]?.[x] === 'T' && (s.gate?.x !== x || s.gate?.y !== y)) {
    s.gate = { x, y }
    s.events.push({ type: 'gate', x, y })
  }
  else if (type === 'deploy' && [id, x, y, dir].every(Number.isInteger)
    && DIR[dir] && canDeploy(s, id, x, y)) deploy(s, id, x, y, dir)
  else if (type === 'recall' && u) recall(s, u, false)
  else if (type === 'face' && u && s.phase === 'prep' && Number.isInteger(dir) && DIR[dir]) u.dir = dir
  else if (type === 'skill' && u && s.phase === 'run' && u.sp >= CREW[id].sp * HZ) {
    cast(s, u)
    checkEnd(s)
  } else return state
  return s
}
