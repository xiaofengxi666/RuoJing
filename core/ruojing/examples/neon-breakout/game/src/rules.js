// 每关依次是先锋、装甲和核心护卫。数字是耐久，点是空位。
export const LEVELS = [
  [
    ['.111111.', '..1111..'],
    ['.12..21.', '..1111..'],
    ['.1....1.'],
  ],
  [
    ['.12..21.', '.111111.'],
    ['.23..32.', '..1221..', '...11...'],
    ['.2....2.', '..1..1..'],
  ],
  [
    ['..2222..', '.121121.', '...11...'],
    ['.33..33.', '.221122.', '..1111..'],
    ['.22..22.', '..1..1..'],
  ],
]

export const WAVES_PER_LEVEL = 3
export const UPGRADES = Object.freeze([
  Object.freeze({ id: 'wide', label: '加宽挡板', detail: '接球范围提升，容错更高' }),
  Object.freeze({ id: 'power', label: '等离子球', detail: '每次碰撞额外造成 1 点伤害' }),
  Object.freeze({ id: 'streak', label: '连击增幅', detail: '连续命中得分额外提高' }),
])

const START_LIVES = 3
const ARENA_WIDTH = 760
const BRICK_GAP = 6

export function createState(seed = 123) {
  const game = {
    phase: 'menu', rng: seed, level: 1, wave: 1, score: 0, lives: START_LIVES,
    combo: 0, bestCombo: 0, upgrades: { wide: 0, power: 0, streak: 0 },
    paddle: { x: 0, y: 0, w: 110, h: 14, speed: 620 },
    ball: { x: 0, y: 0, r: 8, vx: 0, vy: 0, stuck: true },
    view: { width: 390, height: 844, top: 64 }, bricks: [], events: [],
  }
  resize(game)
  return game
}

function clamp(value, low, high) {
  return Math.max(low, Math.min(high, value))
}

function layoutBricks(game, keepState) {
  const { view } = game
  const bossWave = game.wave === WAVES_PER_LEVEL
  const rows = LEVELS[game.level - 1][game.wave - 1]
  const cols = rows[0].length
  const width = view.right - view.left - 24
  const left = (view.width - width) / 2
  const brickW = (width - BRICK_GAP * (cols - 1)) / cols
  const brickH = clamp(view.height * 0.035, 15, 28)
  const rowTop = view.top + (bossWave ? 115 : 28)
  const previous = keepState ? game.bricks : null
  game.bricks = []
  rows.forEach((row, r) => [...row].forEach((cell, c) => {
    if (cell === '.') return
    const old = previous?.find((brick) => brick.row === r && brick.col === c)
    if (previous && !old) return
    game.bricks.push({
      row: r, col: c,
      x: left + c * (brickW + BRICK_GAP),
      y: rowTop + r * (brickH + BRICK_GAP),
      w: brickW, h: brickH,
      hp: old ? old.hp : Number(cell),
    })
  }))

  if (bossWave) {
    const oldBoss = previous?.find((brick) => brick.boss)
    const bossWidth = width * (0.58 - game.level * 0.06)
    const maxHp = 5 + game.level * 5
    if (!previous || oldBoss) {
      game.bricks.push({
        row: -1,
        col: 0,
        x: (view.width - bossWidth) / 2,
        y: view.top + 48,
        w: bossWidth,
        h: clamp(view.height * 0.055, 30, 42),
        hp: oldBoss ? oldBoss.hp : maxHp,
        maxHp: oldBoss ? oldBoss.maxHp : maxHp,
        boss: true,
      })
    }
  }
}

function resize(game) {
  const { view } = game
  const paddle = game.paddle
  view.left = Math.max(0, (view.width - ARENA_WIDTH) / 2)
  view.right = view.width - view.left
  fitPaddle(game)
  paddle.y = view.height - Math.max(48, view.height * 0.08)
  if (game.phase === 'menu') paddle.x = view.width / 2
  layoutBricks(game, game.phase !== 'menu')
  if (game.ball.stuck) stickBall(game)
  else game.ball.x = clamp(game.ball.x, view.left + game.ball.r, view.right - game.ball.r)
}

function fitPaddle(game) {
  const { paddle, upgrades, view } = game
  const width = view.right - view.left
  paddle.w = Math.min(width, Math.max(80, width * 0.22) + upgrades.wide * 18)
  paddle.x = clamp(paddle.x, view.left + paddle.w / 2, view.right - paddle.w / 2)
}

function stickBall(game) {
  const { ball, paddle } = game
  ball.stuck = true
  ball.vx = ball.vy = 0
  ball.x = paddle.x
  ball.y = paddle.y - ball.r - 2
}

function launch(game) {
  const { ball } = game
  if (!ball.stuck || game.phase !== 'playing') return
  const speed = 360 + game.level * 50
  game.rng = (Math.imul(game.rng, 1664525) + 1013904223) >>> 0
  const angle = -Math.PI / 2 + (game.rng / 4294967296 - 0.5) * 0.6
  ball.stuck = false
  ball.vx = Math.cos(angle) * speed
  ball.vy = Math.sin(angle) * speed
  game.events.push({ type: 'launch' })
}

function update(game, input, dt) {
  const { view } = game
  const { paddle, ball } = game
  if (Number.isFinite(input.pointerX)) paddle.x = input.pointerX
  else paddle.x += clamp(input.direction || 0, -1, 1) * paddle.speed * dt
  paddle.x = clamp(paddle.x, view.left + paddle.w / 2, view.right - paddle.w / 2)

  if (ball.stuck) {
    stickBall(game)
    return
  }
  // 分步移动，避免高速时穿过薄砖块。
  const steps = Math.ceil((Math.hypot(ball.vx, ball.vy) * dt) / (ball.r * 0.8))
  for (let i = 0; i < steps; i++) {
    if (!moveBall(game, dt / steps)) return
  }
}

function moveBall(game, dt) {
  const { view } = game
  const { paddle, ball } = game
  ball.x += ball.vx * dt
  ball.y += ball.vy * dt
  if (ball.x < view.left + ball.r) { ball.x = view.left + ball.r; ball.vx = Math.abs(ball.vx); game.events.push({ type: 'wall' }) }
  if (ball.x > view.right - ball.r) { ball.x = view.right - ball.r; ball.vx = -Math.abs(ball.vx); game.events.push({ type: 'wall' }) }
  if (ball.y < view.top + ball.r) { ball.y = view.top + ball.r; ball.vy = Math.abs(ball.vy); game.events.push({ type: 'wall' }) }
  if (ball.y > view.height + ball.r) {
    game.lives--
    game.combo = 0
    game.events.push({ type: 'miss' })
    if (game.lives === 0) game.phase = 'lost'
    else stickBall(game)
    return false
  }

  // 挡板：按击中位置改变反弹角度，让玩家能控制方向。
  if (ball.vy > 0 && ball.y + ball.r >= paddle.y && ball.y - ball.r <= paddle.y + paddle.h
      && Math.abs(ball.x - paddle.x) <= paddle.w / 2 + ball.r) {
    const offset = clamp((ball.x - paddle.x) / (paddle.w / 2), -1, 1)
    const speed = Math.min(870, Math.hypot(ball.vx, ball.vy) * 1.014)
    const angle = -Math.PI / 2 + offset * 1.05
    ball.vx = Math.cos(angle) * speed
    ball.vy = Math.sin(angle) * speed
    ball.y = paddle.y - ball.r
    game.events.push({ type: 'paddle' })
  }

  for (const brick of game.bricks) {
    const nearX = clamp(ball.x, brick.x, brick.x + brick.w)
    const nearY = clamp(ball.y, brick.y, brick.y + brick.h)
    if (Math.hypot(ball.x - nearX, ball.y - nearY) > ball.r) continue
    const overlapX = Math.min(ball.x + ball.r - brick.x, brick.x + brick.w - (ball.x - ball.r))
    const overlapY = Math.min(ball.y + ball.r - brick.y, brick.y + brick.h - (ball.y - ball.r))
    if (overlapX < overlapY) {
      const side = ball.x < brick.x + brick.w / 2 ? -1 : 1
      ball.x = (side < 0 ? brick.x : brick.x + brick.w) + side * (ball.r + 0.01)
      ball.vx = side * Math.abs(ball.vx)
    } else {
      const side = ball.y < brick.y + brick.h / 2 ? -1 : 1
      ball.y = (side < 0 ? brick.y : brick.y + brick.h) + side * (ball.r + 0.01)
      ball.vy = side * Math.abs(ball.vy)
    }
    const damage = 1 + game.upgrades.power
    const hp = Math.max(0, brick.hp - damage)
    const overclock = Boolean(brick.boss && hp > 0 && brick.hp > brick.maxHp / 2 && hp <= brick.maxHp / 2)
    if (overclock) {
      ball.vx *= 1.16
      ball.vy *= 1.16
    }
    game.bricks = hp ? game.bricks.map(b => b === brick ? { ...b, hp } : b) : game.bricks.filter(b => b !== brick)
    game.combo += 1
    game.bestCombo = Math.max(game.bestCombo, game.combo)
    const multiplier = 1 + Math.min(game.combo - 1, 8) * 0.12 + game.upgrades.streak * 0.2
    game.score += Math.round(10 * game.level * multiplier)
    game.events.push({ type: 'brick', x: nearX, y: nearY, hp, damage: Math.min(brick.hp, damage),
      boss: Boolean(brick.boss), overclock, combo: game.combo })
    break
  }
  if (!game.bricks.length) {
    if (game.wave < WAVES_PER_LEVEL) {
      game.phase = 'upgrade'
      game.events.push({ type: 'wave-clear', wave: game.wave })
    } else {
      game.phase = 'won'
    }
    return false
  }
  return true
}

function selectUpgrade(game, id) {
  if (game.phase !== 'upgrade' || !UPGRADES.some((upgrade) => upgrade.id === id)) return
  game.upgrades = { ...game.upgrades, [id]: game.upgrades[id] + 1 }
  if (id === 'wide') fitPaddle(game)
  game.wave += 1
  game.combo = 0
  game.phase = 'playing'
  layoutBricks(game, false)
  stickBall(game)
  game.events.push({ type: 'upgrade', id })
}

export function step(previous, action) {
  const command = typeof action === 'string' ? { type: action } : action ?? {}
  const game = {
    ...previous,
    ball: { ...previous.ball },
    paddle: { ...previous.paddle },
    upgrades: { ...previous.upgrades },
    events: [],
  }
  const type = command.type
  if (type === 'resize' && Number.isFinite(command.width) && Number.isFinite(command.height) &&
      command.width >= 100 && command.height >= 180) {
    game.view = {
      width: command.width,
      height: command.height,
      top: Number.isFinite(command.top) ? command.top : 64,
    }
    resize(game)
  } else if (type === 'start') {
    Object.assign(game, {
      score: 0,
      lives: START_LIVES,
      level: 1,
      wave: 1,
      combo: 0,
      bestCombo: 0,
      upgrades: { wide: 0, power: 0, streak: 0 },
    })
    game.paddle.x = game.view.width / 2
    fitPaddle(game)
    game.phase = 'playing'
    layoutBricks(game, false)
    stickBall(game)
  } else if (type === 'next' && game.phase === 'won' && game.level < LEVELS.length) {
    game.level += 1
    game.wave = 1
    game.combo = 0
    game.phase = 'playing'
    layoutBricks(game, false)
    stickBall(game)
  } else if (type === 'select-upgrade') {
    selectUpgrade(game, command.id)
  } else if (type === 'launch') {
    launch(game)
  } else if (type === 'tick' && game.phase === 'playing') {
    update(game, command, clamp(command.dt ?? 1 / 30, 0, 0.05))
  } else if (type === 'pause' && game.phase === 'playing') {
    game.phase = 'paused'
  } else if (type === 'resume' && game.phase === 'paused') {
    game.phase = 'playing'
  }
  // Keep sub-pixel libm differences from accumulating over a long rally.
  if (type === 'launch' || type === 'tick') {
    for (const key of ['x', 'y', 'vx', 'vy'])
      game.ball[key] = Math.round(game.ball[key] * 1e6) / 1e6
  }
  return game
}
