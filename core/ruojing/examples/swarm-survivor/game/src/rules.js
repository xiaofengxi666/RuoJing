// 萌爪割草王的纯规则：固定 30 帧/秒推进，浏览器和离线模拟器共用。不读时钟、不用 Math.random。
export const TICK_RATE = 30
export const FULL_BOSS_AT = 120 * TICK_RATE
export const TRIAL_GOAL = 60 * TICK_RATE
export const CHOICE_TICKS = 5 * TICK_RATE
export const SPAWN_RADIUS = 480
const MAX_ENEMIES = 130
const MAX_BULLETS = 60
const MAX_GEMS = 80
const HORDES = [30, 60, 90].map((seconds) => seconds * TICK_RATE)

export const UPGRADES = Object.freeze([
  { id: 'multishot', name: '散射爪', icon: '✳️', text: '每次多射出一枚爪弹', max: 4 },
  { id: 'rapid', name: '急速连发', icon: '⚡', text: '射击间隔缩短 18%', max: 5 },
  { id: 'power', name: '尖牙强化', icon: '🦷', text: '爪弹伤害 +35%', max: 5 },
  { id: 'orbit', name: '环绕鱼骨', icon: '🐟', text: '多一根绕身旋转的鱼骨', max: 4 },
  { id: 'pierce', name: '穿透爪', icon: '🗡️', text: '爪弹多穿透一个敌人', max: 3 },
  { id: 'swift', name: '猫步', icon: '👟', text: '移动速度 +12%', max: 3 },
  { id: 'magnet', name: '吸铁项圈', icon: '🧲', text: '经验吸取范围 +45%', max: 3 },
  { id: 'heal', name: '小鱼干', icon: '🍖', text: '回复 40% 生命，生命上限 +10', max: 99 },
])

export const ENEMIES = Object.freeze({
  slime: { hp: 10, speed: 1.25, r: 15, dmg: 8, xp: 1 },
  bat: { hp: 6, speed: 2.45, r: 11, dmg: 6, xp: 1 },
  brute: { hp: 46, speed: 0.95, r: 24, dmg: 16, xp: 4 },
  elite: { hp: 160, speed: 1.15, r: 30, dmg: 20, xp: 12 },
  boss: { hp: 2400, speed: 2.1, r: 58, dmg: 30, xp: 0 },
})

const DEFAULT_SEED = 0x51f15e
const round = (value) => Math.round(value * 100) / 100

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
  return state.rng / 4294967296
}

// 生存目标（秒）：试玩版默认 60 秒；完整版忽略它，打败魔王才算赢。
function goalTicks(goal) {
  const seconds = Number.isFinite(goal) ? Math.max(10, Math.min(600, Math.floor(goal))) : TRIAL_GOAL / TICK_RATE
  return seconds * TICK_RATE
}

function makeState(seed, trial = false, goal) {
  const value = normalizeSeed(seed)
  return {
    phase: 'menu', seed: value, rng: value, trial: Boolean(trial), goal: goalTicks(goal), tick: 0, nextId: 1,
    player: { x: 0, y: 0, hp: 100, maxHp: 100, invuln: 0, facing: 0 },
    ranks: Object.fromEntries(UPGRADES.map((item) => [item.id, 0])),
    level: 1, xp: 0, xpNeed: 5, kills: 0, score: 0, fireCd: 0, orbitAngle: 0, spawnCd: 30,
    enemies: [], bullets: [], gems: [], choices: [], choiceTimer: 0, resume: 'playing',
    hordes: 0, bossSpawned: false, bossHp: 0, bossMax: 0, events: [],
  }
}

function stats(state) {
  const r = state.ranks
  return {
    damage: 10 * (1 + 0.35 * r.power),
    fireEvery: Math.max(5, Math.round(20 * 0.82 ** r.rapid)),
    shots: 1 + r.multishot,
    pierce: r.pierce,
    speed: 4.2 * (1 + 0.12 * r.swift),
    magnet: 115 * (1 + 0.45 * r.magnet),
    orbit: r.orbit,
  }
}

function spawn(state, kind, angle, distance = SPAWN_RADIUS) {
  if (state.enemies.length >= MAX_ENEMIES && kind !== 'boss' && kind !== 'elite') return
  const base = ENEMIES[kind]
  const minutes = state.tick / (60 * TICK_RATE)
  const hp = kind === 'boss' ? base.hp : Math.round(base.hp * (1 + minutes * 1.1))
  state.enemies.push({
    id: state.nextId, kind, hp, max: hp, r: base.r, dmg: base.dmg, xp: base.xp,
    speed: base.speed * (kind === 'boss' ? 1 : 1 + minutes * 0.12),
    x: round(state.player.x + Math.cos(angle) * distance), y: round(state.player.y + Math.sin(angle) * distance),
    hitCd: 0, flash: 0,
  })
  state.nextId += 1
}

function spawnWave(state) {
  const t = state.tick
  if (t === 1) {
    // 开局一圈小怪，第一秒就有东西可打。
    for (let index = 0; index < 8; index += 1) spawn(state, 'slime', (index / 8) * Math.PI * 2 + 0.3, 300)
  }
  state.spawnCd -= 1
  if (state.spawnCd <= 0) {
    const seconds = t / TICK_RATE
    state.spawnCd = Math.max(5, Math.round(22 - seconds * 0.14))
    const count = 2 + Math.floor(seconds / 18)
    for (let index = 0; index < count; index += 1) {
      const roll = random(state)
      const kind = seconds > 40 && roll < 0.12 ? 'brute' : seconds > 15 && roll < 0.42 ? 'bat' : 'slime'
      spawn(state, kind, random(state) * Math.PI * 2)
    }
  }
  if (state.hordes < HORDES.length && t >= HORDES[state.hordes]) {
    // 尸潮：一圈怪从四面八方同时围上来，外加一只精英。
    const ring = 22 + state.hordes * 6
    for (let index = 0; index < ring; index += 1) spawn(state, state.hordes ? 'bat' : 'slime', (index / ring) * Math.PI * 2, 470)
    spawn(state, 'elite', random(state) * Math.PI * 2)
    state.hordes += 1
    state.events.push({ type: 'horde', wave: state.hordes })
  }
  if (!state.trial && !state.bossSpawned && t >= FULL_BOSS_AT) {
    spawn(state, 'boss', random(state) * Math.PI * 2, 480)
    state.bossSpawned = true
    state.events.push({ type: 'boss' })
  }
}

function nearest(state, range) {
  let best = null
  let bestDistance = range * range
  for (const enemy of state.enemies) {
    const dx = enemy.x - state.player.x
    const dy = enemy.y - state.player.y
    const distance = dx * dx + dy * dy
    if (distance < bestDistance) { best = enemy; bestDistance = distance }
  }
  return best
}

function fire(state, s) {
  state.fireCd -= 1
  if (state.fireCd > 0) return
  const target = nearest(state, 430)
  if (!target) { state.fireCd = 1; return }
  state.fireCd = s.fireEvery
  const aim = Math.atan2(target.y - state.player.y, target.x - state.player.x)
  state.player.facing = round(aim)
  for (let shot = 0; shot < s.shots; shot += 1) {
    if (state.bullets.length >= MAX_BULLETS) break
    const angle = aim + (shot - (s.shots - 1) / 2) * 0.17
    state.bullets.push({ x: state.player.x, y: state.player.y, vx: round(Math.cos(angle) * 15), vy: round(Math.sin(angle) * 15),
      life: 34, pierce: s.pierce, last: 0 })
  }
}

function damage(state, enemy, amount) {
  enemy.hp -= amount
  enemy.flash = 3
  if (enemy.hp > 0) return
  state.kills += 1
  state.score += enemy.kind === 'boss' ? 5000 : enemy.kind === 'elite' ? 300 : enemy.kind === 'brute' ? 40 : 10
  if (enemy.xp && state.gems.length < MAX_GEMS) state.gems.push({ x: enemy.x, y: enemy.y, v: enemy.xp })
  else if (enemy.xp && state.gems.length) state.gems[0].v += enemy.xp
  if (enemy.kind === 'elite') {
    // 精英掉落一大颗经验和一次回血。
    state.player.hp = Math.min(state.player.maxHp, state.player.hp + 25)
  }
}

function moveBullets(state) {
  const kept = []
  for (const bullet of state.bullets) {
    bullet.x = round(bullet.x + bullet.vx)
    bullet.y = round(bullet.y + bullet.vy)
    bullet.life -= 1
    let alive = bullet.life > 0
    for (const enemy of state.enemies) {
      if (!alive || enemy.hp <= 0 || enemy.id === bullet.last) continue
      const dx = enemy.x - bullet.x
      const dy = enemy.y - bullet.y
      if (dx * dx + dy * dy <= (enemy.r + 6) ** 2) {
        damage(state, enemy, stats(state).damage)
        bullet.last = enemy.id
        if (bullet.pierce > 0) bullet.pierce -= 1
        else alive = false
      }
    }
    if (alive) kept.push(bullet)
  }
  state.bullets = kept
}

function orbit(state, s) {
  if (!s.orbit) return
  state.orbitAngle = round((state.orbitAngle + 0.13) % (Math.PI * 2))
  for (let index = 0; index < s.orbit; index += 1) {
    const angle = state.orbitAngle + (index / s.orbit) * Math.PI * 2
    const bx = state.player.x + Math.cos(angle) * 78
    const by = state.player.y + Math.sin(angle) * 78
    for (const enemy of state.enemies) {
      if (enemy.hp <= 0 || enemy.hitCd > 0) continue
      const dx = enemy.x - bx
      const dy = enemy.y - by
      if (dx * dx + dy * dy <= (enemy.r + 16) ** 2) {
        damage(state, enemy, s.damage * 0.9)
        enemy.hitCd = 12
      }
    }
  }
}

function moveEnemies(state) {
  const player = state.player
  for (const enemy of state.enemies) {
    if (enemy.hitCd > 0) enemy.hitCd -= 1
    if (enemy.flash > 0) enemy.flash -= 1
    const dx = player.x - enemy.x
    const dy = player.y - enemy.y
    const distance = Math.hypot(dx, dy) || 1
    enemy.x = round(enemy.x + (dx / distance) * enemy.speed)
    enemy.y = round(enemy.y + (dy / distance) * enemy.speed)
    const leash = enemy.kind === 'boss' ? 520 : SPAWN_RADIUS * 1.6
    if (distance > leash) {
      // 甩得太远的怪绕到玩家前方重新出现，避免场上空掉；Boss 拉得更紧，逃跑躲不掉。
      const back = enemy.kind === 'boss' ? 380 : SPAWN_RADIUS * 0.9
      enemy.x = round(player.x - (dx / distance) * back)
      enemy.y = round(player.y - (dy / distance) * back)
    }
    if (distance < enemy.r + 16 && player.invuln === 0) {
      player.hp = Math.max(0, player.hp - enemy.dmg)
      player.invuln = 14
      enemy.x = round(enemy.x - (dx / distance) * 28)
      enemy.y = round(enemy.y - (dy / distance) * 28)
      state.events.push({ type: 'hurt' })
    }
  }
  if (player.invuln > 0) player.invuln -= 1
}

function collectGems(state, s) {
  const player = state.player
  const kept = []
  for (const gem of state.gems) {
    const dx = player.x - gem.x
    const dy = player.y - gem.y
    const distance = Math.hypot(dx, dy)
    if (distance < 20) {
      state.xp += gem.v
      continue
    }
    if (distance < s.magnet) {
      const pull = Math.min(distance, 9)
      gem.x = round(gem.x + (dx / distance) * pull)
      gem.y = round(gem.y + (dy / distance) * pull)
    }
    kept.push(gem)
  }
  state.gems = kept
}

function offerChoices(state) {
  const pool = UPGRADES.filter((item) => state.ranks[item.id] < item.max && item.id !== 'heal')
  const choices = []
  while (choices.length < 3 && pool.length) {
    const index = Math.floor(random(state) * pool.length)
    choices.push(pool.splice(index, 1)[0].id)
  }
  while (choices.length < 3) choices.push('heal')
  state.choices = choices
  state.choiceTimer = CHOICE_TICKS
  state.phase = 'levelup'
}

function choose(state, index) {
  const id = state.choices[index]
  if (!id) return state
  const next = { ...state, ranks: { ...state.ranks, [id]: state.ranks[id] + 1 }, choices: [], phase: 'playing',
    player: { ...state.player }, events: [{ type: 'upgrade', id }] }
  if (id === 'heal') {
    next.player.maxHp += 10
    next.player.hp = Math.min(next.player.maxHp, next.player.hp + next.player.maxHp * 0.4)
  }
  return next
}

function tick(state, action) {
  const next = structuredCloneState(state)
  next.events = []
  next.tick += 1
  const s = stats(next)
  const dx = Math.max(-1, Math.min(1, Number(action.dx) || 0))
  const dy = Math.max(-1, Math.min(1, Number(action.dy) || 0))
  const length = Math.hypot(dx, dy)
  if (length > 0) {
    const scale = s.speed / Math.max(1, length)
    next.player.x = round(next.player.x + dx * scale)
    next.player.y = round(next.player.y + dy * scale)
  }
  spawnWave(next)
  fire(next, s)
  moveBullets(next)
  orbit(next, s)
  moveEnemies(next)
  next.enemies = next.enemies.filter((enemy) => enemy.hp > 0)
  collectGems(next, s)
  const boss = next.enemies.find((enemy) => enemy.kind === 'boss')
  next.bossHp = boss ? Math.ceil(boss.hp) : 0
  next.bossMax = boss ? boss.max : next.bossMax
  if (next.player.hp <= 0) {
    next.phase = 'lost'
  } else if (next.trial ? next.tick >= next.goal : next.bossSpawned && !boss) {
    next.phase = 'won'
    next.score += Math.round(next.player.hp) * 10
  } else if (next.xp >= next.xpNeed) {
    next.xp -= next.xpNeed
    next.level += 1
    next.xpNeed = Math.round(3 + next.level * 1.15)
    offerChoices(next)
  }
  return next
}

// QuickJS 和旧浏览器都支持 JSON 往返；状态本身只含 JSON 值。
function structuredCloneState(state) {
  return JSON.parse(JSON.stringify(state))
}

export function stageSeconds(state) {
  return Math.floor(state.tick / TICK_RATE)
}

export function createState(seed = DEFAULT_SEED) {
  return makeState(seed)
}

export function step(state, action) {
  if (!state || typeof state !== 'object') return state
  const command = typeof action === 'string' ? { type: action } : action && typeof action === 'object' ? action : {}
  switch (command.type) {
    case 'start':
      return { ...makeState(command.seed ?? state.seed, command.trial ?? state.trial,
        command.goal ?? state.goal / TICK_RATE), phase: 'playing' }
    case 'tick':
      if (state.phase === 'playing') return tick(state, command)
      if (state.phase === 'levelup') {
        return state.choiceTimer <= 1 ? choose(state, 0) : { ...state, choiceTimer: state.choiceTimer - 1, events: [] }
      }
      return state
    case 'choose':
      return state.phase === 'levelup' && Number.isInteger(command.index) ? choose(state, command.index) : state
    case 'pause':
      return ['playing', 'levelup'].includes(state.phase) ? { ...state, resume: state.phase, phase: 'paused' } : state
    case 'resume':
      return state.phase === 'paused' ? { ...state, phase: state.resume || 'playing' } : state
    default:
      return state
  }
}
