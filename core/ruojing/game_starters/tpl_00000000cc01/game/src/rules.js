// 岭上守站的全部玩法规则。画面只读取状态；页面与离线规则路线共用这份代码。
// 坐标：站房在原点，x 向右，z 朝向镜头（屏幕下方）。距离单位为米，每秒推进 30 步。
export const TICK = 1 / 30

export const rules = {
  arena: 15.5,                 // 山台半径
  station: { radius: 1.7, hp: 300, repair: 30 },
  // regen：脱战 regenDelay 秒后每秒回复的生命
  guard: { speed: 5.2, hp: 120, range: 3.6, damage: 5, rate: 2.2, targets: 2, magnet: 1.8, revive: 5, regen: 10, regenDelay: 1.5, start: [0, 3] },
  hpScale: 0.14,               // 每过一波，妖物生命提高的比例
  maxTargets: 5,               // 分剑叠加上限
  aggro: 2.2,                  // 近战妖物与守站人相距小于此值时改为围攻守站人
  warnSeconds: 2,              // 传送阵提前亮起的秒数
  breakSeconds: 5,             // 两波之间缆车送补给的秒数
  portals: [[0, -13], [-11, -6.5], [11, -6.5], [-9.5, 8], [9.5, 8]],
  // bite：对站房每秒伤害；hit：对守站人每秒伤害；xp：掉落灵石数
  enemies: {
    imp: { hp: 4, speed: 2.6, bite: 2, hit: 3, xp: 1, size: 0.5 },
    brute: { hp: 24, speed: 1.4, bite: 5, hit: 7, xp: 3, size: 0.85 },
    spitter: { hp: 8, speed: 1.9, bite: 0, hit: 0, xp: 2, size: 0.55, stand: 7.5, spit: 2.4, bolt: 4 },
    chief: { hp: 150, speed: 1.1, bite: 10, hit: 12, xp: 18, size: 1.4 },
    boss: { hp: 780, speed: 0.75, bite: 7, hit: 0, xp: 0, size: 2.3, slam: 3.4, slamDamage: 30, slamRange: 3.6, summon: 7, summonCount: 4 },
  },
  // 每组：at 秒（相对本波开始，另加传送阵预警），portal 序号，type，count，gap 秒
  waves: [
    [{ at: 0, portal: 0, type: 'imp', count: 8, gap: 0.8 }, { at: 6, portal: 4, type: 'imp', count: 6, gap: 0.8 }],
    [{ at: 0, portal: 1, type: 'imp', count: 8, gap: 0.6 }, { at: 0, portal: 4, type: 'imp', count: 8, gap: 0.6 },
      { at: 3, portal: 0, type: 'spitter', count: 2, gap: 1.5 }, { at: 8, portal: 3, type: 'imp', count: 8, gap: 0.5 }],
    [{ at: 0, portal: 2, type: 'brute', count: 3, gap: 2 }, { at: 0, portal: 3, type: 'brute', count: 2, gap: 2 },
      { at: 2, portal: 0, type: 'spitter', count: 3, gap: 1.2 },
      { at: 6, portal: 4, type: 'imp', count: 10, gap: 0.45 }, { at: 6, portal: 1, type: 'imp', count: 10, gap: 0.45 }],
    [{ at: 0, portal: 0, type: 'chief', count: 1, gap: 0 }, { at: 1, portal: 1, type: 'imp', count: 8, gap: 0.6 },
      { at: 1, portal: 2, type: 'imp', count: 8, gap: 0.6 }, { at: 8, portal: 0, type: 'spitter', count: 3, gap: 1 }],
    [{ at: 0, portal: 3, type: 'brute', count: 4, gap: 1.5 }, { at: 0, portal: 4, type: 'brute', count: 4, gap: 1.5 },
      { at: 4, portal: 0, type: 'spitter', count: 4, gap: 1 }, { at: 8, portal: 2, type: 'imp', count: 14, gap: 0.4 }],
    [{ at: 0, portal: 1, type: 'spitter', count: 3, gap: 1 }, { at: 0, portal: 2, type: 'spitter', count: 3, gap: 1 },
      { at: 3, portal: 0, type: 'imp', count: 16, gap: 0.35 }, { at: 7, portal: 3, type: 'brute', count: 5, gap: 1.2 },
      { at: 10, portal: 4, type: 'imp', count: 12, gap: 0.4 }],
    [{ at: 0, portal: 0, type: 'brute', count: 6, gap: 1 }, { at: 2, portal: 1, type: 'imp', count: 14, gap: 0.35 },
      { at: 2, portal: 2, type: 'imp', count: 14, gap: 0.35 }, { at: 6, portal: 0, type: 'spitter', count: 5, gap: 0.8 },
      { at: 11, portal: 3, type: 'chief', count: 1, gap: 0 }],
    [{ at: 0, portal: 0, type: 'boss', count: 1, gap: 0 }, { at: 4, portal: 3, type: 'imp', count: 10, gap: 0.5 },
      { at: 4, portal: 4, type: 'imp', count: 10, gap: 0.5 }, { at: 12, portal: 1, type: 'spitter', count: 3, gap: 1 },
      { at: 12, portal: 2, type: 'spitter', count: 3, gap: 1 }],
  ],
  levels: [5, 8, 12, 16, 21, 26, 32, 38, 45, 52, 60, 68],   // 每级所需灵石，超出部分沿用最后一档
  stars: [0.4, 0.7],          // 站房剩余耐久比例达到即得 2 星、3 星
  upgrades: ['edge', 'haste', 'split', 'reach', 'magnet', 'stride', 'wall', 'vigor'],
}

const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v))

// 只用四则运算和 Math.sqrt（IEEE 精确舍入），保证浏览器与 QuickJS 逐位一致。
// 引擎自带的三角函数和 hypot 末位可能不同，长局会逐步分叉。
const HALF_PI = Math.PI / 2
const TAU = Math.PI * 2
export const hyp = (x, z) => Math.sqrt(x * x + z * z)
export function sin(x) {
  x -= TAU * Math.floor(x / TAU + 0.5)
  if (x > HALF_PI) x = Math.PI - x
  else if (x < -HALF_PI) x = -Math.PI - x
  const q = x * x
  return x * (1 - q / 6 * (1 - q / 20 * (1 - q / 42 * (1 - q / 72 * (1 - q / 110 * (1 - q / 156))))))
}
export const cos = x => sin(x + HALF_PI)
function atanUnit(a) {
  // 两次半角缩小到 |a| < 0.2，再用级数。
  a = a / (1 + Math.sqrt(1 + a * a))
  a = a / (1 + Math.sqrt(1 + a * a))
  const q = a * a
  return 4 * a * (1 - q * (1 / 3 - q * (1 / 5 - q * (1 / 7 - q * (1 / 9 - q / 11)))))
}
export function atan2(y, x) {
  if (x === 0 && y === 0) return 0
  const ax = Math.abs(x), ay = Math.abs(y)
  let r = ay <= ax ? atanUnit(ay / ax) : HALF_PI - atanUnit(ax / ay)
  if (x < 0) r = Math.PI - r
  return y < 0 ? -r : r
}
const ticks = s => Math.round(s / TICK)
const dist = (ax, az, bx, bz) => hyp(ax - bx, az - bz)
const melee = e => rules.enemies[e.type].hit > 0

// mulberry32：状态里只存一个整数，便于复现。
function rand(n) {
  let a = (n.rng = (n.rng + 0x6D2B79F5) >>> 0)
  let t = Math.imul(a ^ (a >>> 15), 1 | a)
  t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
  return ((t ^ (t >>> 14)) >>> 0) / 4294967296
}

export function levelNeed(level) {
  return rules.levels[Math.min(level - 1, rules.levels.length - 1)]
}

export function createState(seed = 0) {
  const g = rules.guard
  return {
    seed: seed >>> 0, rng: seed >>> 0, phase: 'title', t: 0,
    wave: 0, waveT: 0, breakT: 0, queue: [], waveKills: 0, waveTotal: 0,
    station: { hp: rules.station.hp, max: rules.station.hp },
    guard: {
      x: g.start[0], z: g.start[1], mx: 0, mz: 0, face: Math.PI, hp: g.hp, max: g.hp, down: 0, calm: 0,
      speed: g.speed, range: g.range, damage: g.damage, rate: g.rate, targets: g.targets, magnet: g.magnet, cd: 0,
    },
    enemies: [], bolts: [], stones: [], nextId: 1,
    level: 1, xp: 0, pending: 0, options: [], taken: [],
    kills: 0, stars: 0, events: [],
  }
}

function clone(s) {
  return {
    ...s, events: [], queue: s.queue, taken: [...s.taken], options: [...s.options],
    station: { ...s.station }, guard: { ...s.guard },
    enemies: s.enemies.map(e => ({ ...e })), bolts: s.bolts.map(b => ({ ...b })), stones: s.stones,
  }
}

function startWave(n) {
  n.wave++
  n.waveT = 0
  n.waveKills = 0
  const queue = []
  for (const g of rules.waves[n.wave - 1]) {
    for (let i = 0; i < g.count; i++) queue.push({ t: ticks(rules.warnSeconds + g.at + g.gap * i), portal: g.portal, type: g.type })
  }
  queue.sort((a, b) => a.t - b.t || a.portal - b.portal)
  n.queue = queue
  n.waveTotal = queue.length
  n.phase = 'fight'
  n.events.push({ type: 'wave', wave: n.wave, boss: n.wave === rules.waves.length })
}

// 每个妖物沿自己的方位角接近站房，落点按编号错开，避免全部挤在一点。
function spawn(n, type, x, z) {
  const def = rules.enemies[type]
  const hp = def.hp * (type === 'boss' ? 1 : 1 + rules.hpScale * (n.wave - 1))
  const id = n.nextId++
  const reach = def.stand || rules.station.radius + def.size * 0.5 + 0.35
  const len = hyp(x, z) || 1
  const off = (((id * 0.618034) % 1) - 0.5) * 0.9, c = cos(off), s = sin(off)
  const ux = x / len, uz = z / len
  n.enemies.push({
    id, type, x, z, hp, max: hp, sx: (ux * c - uz * s) * reach, sz: (ux * s + uz * c) * reach,
    mode: 'walk', cd: def.spit ? ticks(def.spit * 0.5) : 0, slam: def.slam ? ticks(def.slam) : 0, summon: def.summon ? ticks(def.summon) : 0,
  })
  n.events.push({ type: 'spawn', id, kind: type, x, z })
}

function openPick(n) {
  // 分剑最多叠到同时砍 5 个目标，满了就不再出现。
  const pool = rules.upgrades.filter(id => id !== 'split' || n.guard.targets < rules.maxTargets)
  const options = []
  while (options.length < 3) options.push(pool.splice(Math.floor(rand(n) * pool.length), 1)[0])
  n.options = options
  n.events.push({ type: 'pickOpen', options })
}

function apply(n, id) {
  const g = n.guard
  if (id === 'edge') g.damage *= 1.35
  if (id === 'haste') g.rate *= 1.3
  if (id === 'split') g.targets += 1
  if (id === 'reach') g.range += 1
  if (id === 'magnet') g.magnet += 1.6
  if (id === 'stride') g.speed *= 1.15
  if (id === 'wall') { n.station.max += 40; n.station.hp = Math.min(n.station.max, n.station.hp + 40) }
  if (id === 'vigor') { g.max += 30; if (!g.down) g.hp = g.max }
}

function choose(n, index) {
  const id = n.options[index]
  if (!id) return n
  apply(n, id)
  n.taken.push(id)
  n.options = []
  n.pending--
  n.events.push({ type: 'pick', id })
  if (n.pending > 0) openPick(n)
  return n
}

function gainXp(n, v) {
  n.xp += v
  while (n.xp >= levelNeed(n.level)) {
    n.xp -= levelNeed(n.level)
    n.level++
    n.pending++
    n.events.push({ type: 'level', level: n.level })
    if (!n.options.length) openPick(n)
  }
}

function kill(n, e) {
  const def = rules.enemies[e.type]
  e.hp = 0
  n.kills++
  n.waveKills++
  n.events.push({ type: 'kill', id: e.id, kind: e.type, x: e.x, z: e.z })
  if (e.type === 'boss') return
  // 灵石散落在倒下处附近；大型妖物掉落面值更高的灵石。
  const value = def.xp >= 9 ? 3 : 1
  const count = Math.ceil(def.xp / value)
  const added = []
  for (let i = 0; i < count; i++) {
    const a = rand(n) * Math.PI * 2, r = 0.25 + rand(n) * 0.6
    added.push({ id: n.nextId++, x: e.x + cos(a) * r, z: e.z + sin(a) * r, v: value })
  }
  n.stones = [...n.stones, ...added].slice(-300)
}

function moveGuard(n) {
  const g = n.guard
  if (g.down > 0) {
    if (--g.down === 0) {
      g.x = rules.guard.start[0]; g.z = rules.guard.start[1]; g.hp = Math.round(g.max * 0.6)
      n.events.push({ type: 'revive' })
    }
    return
  }
  if (g.calm > 0) g.calm--
  else if (g.hp < g.max) g.hp = Math.min(g.max, g.hp + rules.guard.regen * TICK)
  const len = hyp(g.mx, g.mz)
  if (len > 0.01) {
    g.x += g.mx * g.speed * TICK
    g.z += g.mz * g.speed * TICK
    g.face = atan2(g.mx, g.mz)
  }
  // 留在山台内，不能穿进站房。
  const r = hyp(g.x, g.z)
  if (r > rules.arena) { g.x *= rules.arena / r; g.z *= rules.arena / r }
  // 撞上站房时沿外墙绕行：正对站房推摇杆也会顺着墙走，不会卡住。
  const wall = rules.station.radius + 0.45
  if (r < wall) {
    if (r < 1e-6) { g.x = 0; g.z = wall; return }
    // 摇杆在切线方向的分量决定绕行方向；几乎正对站房时沿用上一次的方向，避免左右抖动。
    const along = (-g.z * g.mx + g.x * g.mz) / r
    if (Math.abs(along) > 0.25) g.slide = Math.sign(along)
    const d = (g.slide || 1) * g.speed * TICK / wall, c = cos(d), s = sin(d)
    const x = g.x * c - g.z * s, z = g.x * s + g.z * c, k = wall / hyp(x, z)
    g.x = x * k
    g.z = z * k
  }
}

function attack(n) {
  const g = n.guard
  if (g.down > 0) return
  g.cd = Math.max(0, g.cd - 1)
  if (g.cd > 0) return
  const near = n.enemies
    .filter(e => e.hp > 0 && dist(e.x, e.z, g.x, g.z) <= g.range + rules.enemies[e.type].size * 0.5)
    .sort((a, b) => dist(a.x, a.z, g.x, g.z) - dist(b.x, b.z, g.x, g.z) || a.id - b.id)
    .slice(0, g.targets)
  if (!near.length) return
  g.cd = Math.max(1, Math.round(1 / g.rate / TICK))
  g.face = atan2(near[0].x - g.x, near[0].z - g.z)
  const hits = []
  for (const e of near) {
    e.hp -= g.damage
    hits.push({ id: e.id, x: e.x, z: e.z, kind: e.type })
    if (e.hp <= 1e-9) kill(n, e)
  }
  n.events.push({ type: 'slash', x: g.x, z: g.z, hits })
}

function hurtGuard(n, amount) {
  const g = n.guard
  if (g.down > 0 || amount <= 0) return
  g.calm = ticks(rules.guard.regenDelay)
  g.hp -= amount
  if (g.hp <= 0) {
    g.hp = 0
    g.down = ticks(rules.guard.revive)
    n.events.push({ type: 'down', x: g.x, z: g.z })
  }
}

function moveEnemies(n) {
  const g = n.guard
  const st = n.station
  for (const e of n.enemies) {
    if (e.hp <= 0) continue
    const def = rules.enemies[e.type]
    const step = def.speed * TICK
    const dg = dist(e.x, e.z, g.x, g.z)
    const contact = 0.45 + def.size * 0.5
    if (melee(e) && g.down === 0 && dg < rules.aggro + def.size * 0.5) {
      // 围攻守站人。
      if (dg > contact) { e.x += (g.x - e.x) / dg * Math.min(step, dg - contact); e.z += (g.z - e.z) / dg * Math.min(step, dg - contact) }
      e.mode = 'hit'
      hurtGuard(n, def.hit * TICK)
      continue
    }
    const ds = dist(e.x, e.z, e.sx, e.sz)
    if (ds > 0.05) {
      e.x += (e.sx - e.x) / ds * Math.min(step, ds)
      e.z += (e.sz - e.z) / ds * Math.min(step, ds)
      e.mode = 'walk'
    } else if (def.spit) {
      e.mode = 'spit'
      if (--e.cd <= 0) {
        e.cd = ticks(def.spit)
        const d = hyp(e.x, e.z)
        n.bolts.push({ x: e.x, z: e.z, left: Math.max(6, Math.round(d / 9 / TICK)), total: Math.max(6, Math.round(d / 9 / TICK)), damage: def.bolt })
        n.events.push({ type: 'spit', id: e.id, x: e.x, z: e.z })
      }
    } else {
      e.mode = 'bite'
      st.hp -= def.bite * TICK
    }
    if (e.type === 'boss') {
      if (e.slam > 0) e.slam--
      if (e.slam <= 0 && g.down === 0 && dg < def.slamRange) {
        e.slam = ticks(def.slam)
        n.events.push({ type: 'slam', x: e.x, z: e.z })
        hurtGuard(n, def.slamDamage)
      }
      if (--e.summon <= 0) {
        e.summon = ticks(def.summon)
        n.events.push({ type: 'summon', x: e.x, z: e.z })
        for (let i = 0; i < def.summonCount; i++) {
          const a = (i / def.summonCount) * Math.PI * 2
          spawn(n, 'imp', e.x + cos(a) * 1.6, e.z + sin(a) * 1.6)
          n.waveTotal++
        }
      }
    }
  }
  for (const b of n.bolts) {
    if (--b.left <= 0) { st.hp -= b.damage; n.events.push({ type: 'boltHit', damage: b.damage }) }
  }
  n.bolts = n.bolts.filter(b => b.left > 0)
}

function collect(n) {
  const g = n.guard
  if (g.down > 0 || !n.stones.length) return
  let gained = 0
  const keep = []
  for (const s of n.stones) {
    if (dist(s.x, s.z, g.x, g.z) <= g.magnet) { gained += s.v; n.events.push({ type: 'stone', x: s.x, z: s.z, v: s.v }) } else keep.push(s)
  }
  if (gained) { n.stones = keep; gainXp(n, gained) }
}

function tick(state) {
  if (!['fight', 'break'].includes(state.phase)) return state
  const n = clone(state)
  // 三选一期间战斗暂停，等玩家选卡。
  if (n.options.length) return n
  n.t++

  if (n.phase === 'break') {
    moveGuard(n)
    collect(n)
    if (--n.breakT <= 0) startWave(n)
    return n
  }

  n.waveT++
  while (n.queue.length && n.queue[0].t <= n.waveT) {
    const q = n.queue[0]
    n.queue = n.queue.slice(1)
    const [px, pz] = rules.portals[q.portal]
    spawn(n, q.type, px, pz)
  }
  moveGuard(n)
  moveEnemies(n)
  attack(n)
  collect(n)
  n.enemies = n.enemies.filter(e => e.hp > 0)

  if (n.station.hp <= 0) {
    n.station.hp = 0
    n.phase = 'lost'
    n.options = []
    n.events.push({ type: 'lost' })
    return n
  }
  const bossDown = n.wave === rules.waves.length && n.events.some(e => e.type === 'kill' && e.kind === 'boss')
  if (bossDown || (!n.queue.length && !n.enemies.length)) {
    if (n.wave === rules.waves.length) {
      const ratio = n.station.hp / n.station.max
      n.stars = ratio >= rules.stars[1] ? 3 : ratio >= rules.stars[0] ? 2 : 1
      n.phase = 'won'
      n.options = []
      n.enemies = []
      n.bolts = []
      n.events.push({ type: 'won', stars: n.stars })
      return n
    }
    n.phase = 'break'
    n.breakT = ticks(rules.breakSeconds)
    n.bolts = []
    const before = n.station.hp
    n.station.hp = Math.min(n.station.max, n.station.hp + rules.station.repair)
    n.events.push({ type: 'cleared', wave: n.wave, repair: Math.round(n.station.hp - before) })
  }
  return n
}

export function step(state, action) {
  if (action === 'restart' || action?.type === 'restart') {
    const n = createState(state.seed)
    startWave(n)
    return n
  }
  if (action?.type === 'start') {
    if (state.phase !== 'title') return state
    const n = clone(state)
    startWave(n)
    return n
  }
  if (action?.type === 'move') {
    if (['won', 'lost'].includes(state.phase)) return state
    let x = Number(action.x), z = Number(action.z)
    if (!Number.isFinite(x) || !Number.isFinite(z)) return state
    const len = hyp(x, z)
    if (len > 1) { x /= len; z /= len }
    return { ...state, guard: { ...state.guard, mx: Math.round(x * 1000) / 1000, mz: Math.round(z * 1000) / 1000 } }
  }
  if (action?.type === 'pick') {
    if (!state.options.length || !['fight', 'break'].includes(state.phase)) return state
    return choose(clone(state), Math.trunc(Number(action.index)) || 0)
  }
  if (action === 'tick' || action?.type === 'tick') return tick(state)
  return state
}
