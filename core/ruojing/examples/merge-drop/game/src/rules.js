// 萌兽合成乐的纯规则：固定 30 帧/秒的圆形物理，浏览器和离线模拟器共用。不读时钟、不用 Math.random。
export const TICK_RATE = 30
export const WIDTH = 360
export const HEIGHT = 600
export const DROP_Y = 56
export const LINE_Y = 120
export const DROP_COOLDOWN = 14
export const DANGER_TICKS = 75
const SUBSTEPS = 2
const ITERATIONS = 3
const GRAVITY = 0.42
const SETTLE_AGE = 40
const COMBO_WINDOW = 24

export const ANIMALS = Object.freeze([
  { name: '小老鼠', icon: '🐭', r: 18 },
  { name: '仓鼠', icon: '🐹', r: 24 },
  { name: '兔兔', icon: '🐰', r: 31 },
  { name: '猫咪', icon: '🐱', r: 38 },
  { name: '小狗', icon: '🐶', r: 46 },
  { name: '狐狸', icon: '🦊', r: 55 },
  { name: '小猪', icon: '🐷', r: 64 },
  { name: '熊猫', icon: '🐼', r: 74 },
  { name: '老虎', icon: '🐯', r: 85 },
  { name: '狮子', icon: '🦁', r: 97 },
  { name: '大象', icon: '🐘', r: 110 },
])
export const MAX_TIER = ANIMALS.length - 1
// 每关一个合成目标；前两关限制投放次数，用完还没合出就失败。第三关不限次数，只看箱子会不会溢出。
export const LEVELS = Object.freeze([
  Object.freeze({ level: 1, title: '热身', target: 4, drops: 25 }),
  Object.freeze({ level: 2, title: '挑战', target: 7, drops: 70 }),
  Object.freeze({ level: 3, title: '地狱', target: 9, drops: 0 }),
])
const OUT_OF_DROPS_TICKS = 60
const DROP_WEIGHTS = [30, 27, 22, 14, 7]
const TOOL_LIMITS = Object.freeze({ swap: 3 })
const DEFAULT_SEED = 0x6e3a9c1

const round = (value) => Math.round(value * 1000) / 1000

function normalizeSeed(seed) {
  const value = Number.isFinite(seed) ? Math.floor(seed) >>> 0 : DEFAULT_SEED
  return value || DEFAULT_SEED
}

function random(state) {
  let value = state.rng >>> 0
  value ^= value << 13
  value ^= value >>> 17
  value ^= value << 5
  state.rng = value >>> 0
  return state.rng
}

// 前几次只出小动物，之后按权重随机，最高到小狗。
function rollTier(state) {
  const cap = state.drops < 4 ? 2 : DROP_WEIGHTS.length
  const weights = DROP_WEIGHTS.slice(0, cap)
  let roll = random(state) % weights.reduce((sum, weight) => sum + weight, 0)
  for (let tier = 0; tier < weights.length; tier += 1) {
    roll -= weights[tier]
    if (roll < 0) return tier
  }
  return 0
}

function clampAim(x, tier) {
  const r = ANIMALS[tier].r
  return round(Math.max(r, Math.min(WIDTH - r, Number.isFinite(x) ? x : WIDTH / 2)))
}

function levelIndex(level) {
  return Number.isInteger(level) ? Math.max(1, Math.min(LEVELS.length, level)) : 1
}

// 每一关都是空箱子重新开始；分数跨关累计，baseScore 记下进关时的分数，重玩本关时退回去。
function makeState(seed, level = 1, baseScore = 0) {
  const value = normalizeSeed(seed)
  const config = LEVELS[levelIndex(level) - 1]
  const state = {
    phase: 'menu', seed: value, rng: value, tick: 0, nextId: 1, drops: 0,
    level: config.level, target: config.target, dropLimit: config.drops, dropsLeft: config.drops || -1,
    balls: [], current: 0, queued: 0, aim: WIDTH / 2, cooldown: 0,
    score: baseScore, baseScore, merges: 0, combo: 0, bestCombo: 0, lastMergeTick: -999, maxTier: 0,
    danger: 0, outOfDrops: 0, reason: '', used: { swap: 0 }, events: [],
  }
  state.current = rollTier(state)
  state.queued = rollTier(state)
  return state
}

function drop(state, x) {
  if (state.phase !== 'playing' || state.cooldown > 0 || state.dropsLeft === 0) return state
  const next = clone(state)
  next.events = [{ type: 'drop', tier: state.current }]
  const tier = state.current
  // 落点加不到 1 像素的抖动：同一位置连投时圆不会叠成一根永不倒的柱子。
  const jitter = ((random(next) % 17) - 8) / 10
  next.balls.push({ id: next.nextId, t: tier, x: clampAim((x ?? state.aim) + jitter, tier), y: DROP_Y, vx: 0, vy: 0, age: 0 })
  next.nextId += 1
  next.drops += 1
  if (next.dropsLeft > 0) next.dropsLeft -= 1
  next.current = state.queued
  next.queued = rollTier(next)
  next.aim = clampAim(x ?? state.aim, next.current)
  next.cooldown = DROP_COOLDOWN
  return next
}

function integrate(state) {
  for (const ball of state.balls) {
    const r = ANIMALS[ball.t].r
    ball.vy += GRAVITY / SUBSTEPS
    ball.vx *= 0.995
    ball.x += ball.vx / SUBSTEPS
    ball.y += ball.vy / SUBSTEPS
    if (ball.x < r) { ball.x = r; ball.vx = Math.abs(ball.vx) * 0.25 }
    if (ball.x > WIDTH - r) { ball.x = WIDTH - r; ball.vx = -Math.abs(ball.vx) * 0.25 }
    if (ball.y > HEIGHT - r) {
      ball.y = HEIGHT - r
      ball.vy = -Math.abs(ball.vy) * 0.15
      ball.vx *= 0.9
    }
  }
}

function merge(state, a, b) {
  const tier = a.t + 1
  const removed = new Set([a.id, b.id])
  state.balls = state.balls.filter((ball) => !removed.has(ball.id))
  state.combo = state.tick - state.lastMergeTick <= COMBO_WINDOW ? state.combo + 1 : 1
  state.bestCombo = Math.max(state.bestCombo, state.combo)
  state.lastMergeTick = state.tick
  state.merges += 1
  state.score += (tier * (tier + 1)) / 2 * Math.min(state.combo, 5)
  if (tier > MAX_TIER) {
    // 两头大象相遇，一起退场，换一大笔奖励。
    state.score += 500
    state.events.push({ type: 'merge', tier: MAX_TIER, x: round((a.x + b.x) / 2), y: round((a.y + b.y) / 2), combo: state.combo })
    return
  }
  const x = round((a.x + b.x) / 2)
  const y = round((a.y + b.y) / 2)
  const r = ANIMALS[tier].r
  state.balls.push({ id: state.nextId, t: tier, x: Math.max(r, Math.min(WIDTH - r, x)), y: Math.min(HEIGHT - r, y),
    vx: round((a.vx + b.vx) / 2), vy: -1.2, age: 3 })
  state.nextId += 1
  state.maxTier = Math.max(state.maxTier, tier)
  state.events.push({ type: 'merge', tier, x, y, combo: state.combo })
}

function collide(state) {
  const balls = state.balls.slice().sort((left, right) => (left.x - ANIMALS[left.t].r) - (right.x - ANIMALS[right.t].r) || left.id - right.id)
  const merged = new Set()
  for (let i = 0; i < balls.length; i += 1) {
    const a = balls[i]
    const ra = ANIMALS[a.t].r
    for (let j = i + 1; j < balls.length; j += 1) {
      const b = balls[j]
      const rb = ANIMALS[b.t].r
      if (b.x - rb > a.x + ra) break
      if (merged.has(a.id) || merged.has(b.id)) continue
      const dx = b.x - a.x
      const dy = b.y - a.y
      const limit = ra + rb
      const distance2 = dx * dx + dy * dy
      if (distance2 >= limit * limit) continue
      if (a.t === b.t && a.age >= 2 && b.age >= 2) {
        merged.add(a.id)
        merged.add(b.id)
        merge(state, a, b)
        continue
      }
      // 正上正下完全对齐时给一点固定的侧向分量，让叠高的圆按编号奇偶向两侧滑开。
      const ex = Math.abs(dx) < 0.05 ? ((a.id + b.id) % 2 ? 0.05 : -0.05) : dx
      const distance = Math.sqrt(ex * ex + dy * dy) || 0.001
      const nx = ex / distance
      const ny = dy / distance
      const overlap = limit - distance
      const ma = ra * ra
      const mb = rb * rb
      const share = mb / (ma + mb)
      a.x -= nx * overlap * share
      a.y -= ny * overlap * share
      b.x += nx * overlap * (1 - share)
      b.y += ny * overlap * (1 - share)
      const approach = (b.vx - a.vx) * nx + (b.vy - a.vy) * ny
      if (approach < 0) {
        const impulse = (-(1 + 0.1) * approach) / (1 / ma + 1 / mb)
        a.vx -= (impulse / ma) * nx
        a.vy -= (impulse / ma) * ny
        b.vx += (impulse / mb) * nx
        b.vy += (impulse / mb) * ny
      }
    }
  }
}

function tick(state) {
  const next = clone(state)
  next.events = []
  next.tick += 1
  if (next.cooldown > 0) next.cooldown -= 1
  for (let sub = 0; sub < SUBSTEPS; sub += 1) {
    integrate(next)
    for (let pass = 0; pass < ITERATIONS; pass += 1) collide(next)
  }
  let over = false
  for (const ball of next.balls) {
    ball.age += 1
    ball.x = round(ball.x)
    ball.y = round(ball.y)
    ball.vx = round(ball.vx)
    ball.vy = round(ball.vy)
    if (ball.age >= SETTLE_AGE && ball.y - ANIMALS[ball.t].r < LINE_Y) over = true
  }
  next.danger = over ? next.danger + 1 : 0
  // 投放次数用完后再等 2 秒，让箱子里最后的连锁合成落定。
  if (next.dropsLeft === 0) next.outOfDrops += 1
  if (next.maxTier >= next.target) next.phase = 'won'
  else if (next.danger >= DANGER_TICKS) { next.phase = 'lost'; next.reason = 'overflow' }
  else if (next.outOfDrops >= OUT_OF_DROPS_TICKS) { next.phase = 'lost'; next.reason = 'drops' }
  if (next.phase !== 'playing') next.events.push({ type: next.phase, reason: next.reason })
  return next
}

function clone(state) {
  return JSON.parse(JSON.stringify(state))
}

export function toolLimits() {
  return { ...TOOL_LIMITS }
}

export function createState(seed = DEFAULT_SEED) {
  return makeState(seed)
}

export function step(state, action) {
  if (!state || typeof state !== 'object') return state
  const command = typeof action === 'string' ? { type: action } : action && typeof action === 'object' ? action : {}
  switch (command.type) {
    case 'start':
    case 'restart':
      return { ...makeState(command.seed ?? state.seed, command.level ?? 1), phase: 'playing' }
    case 'retry':
      if (state.phase === 'menu') return state
      return { ...makeState(state.seed + state.level * 7919 + state.drops, state.level, state.baseScore), phase: 'playing' }
    case 'next':
      if (state.phase !== 'won' || state.level >= LEVELS.length) return state
      return { ...makeState(state.seed + state.level * 104729, state.level + 1, state.score), phase: 'playing' }
    case 'aim':
      return state.phase === 'playing' ? { ...state, aim: clampAim(command.x, state.current) } : state
    case 'drop':
      return drop(state, command.x)
    case 'tick':
      return state.phase === 'playing' ? tick(state) : state
    case 'swap':
      if (state.phase !== 'playing' || state.used.swap >= TOOL_LIMITS.swap) return state
      return { ...state, current: state.queued, queued: state.current, aim: clampAim(state.aim, state.queued),
        used: { swap: state.used.swap + 1 } }
    case 'pause':
      return state.phase === 'playing' ? { ...state, phase: 'paused' } : state
    case 'resume':
      return state.phase === 'paused' ? { ...state, phase: 'playing' } : state
    default:
      return state
  }
}
