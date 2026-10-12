import { TRIAL } from './config.js'
import { COLORS, LEVELS } from './levels.js'
import { beep, toggleSound, unlockAudio } from './audio.js'

const START_LIVES = 3
const MAX_PARTICLES = 200
const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
const levelCount = TRIAL ? 1 : LEVELS.length

const canvas = document.getElementById('game')
const ctx = canvas.getContext('2d')
const ui = {
  level: document.getElementById('level'),
  score: document.getElementById('score'),
  lives: document.getElementById('lives'),
  overlay: document.getElementById('overlay'),
  title: document.getElementById('title'),
  message: document.getElementById('message'),
  start: document.getElementById('start'),
  sound: document.getElementById('sound'),
  pause: document.getElementById('pause'),
}

const view = { width: 0, height: 0, top: 64 }
const input = { left: false, right: false, pointerX: null }
const game = {
  phase: 'menu', // menu / playing / paused / won / lost
  level: 1,
  score: 0,
  lives: START_LIVES,
  shake: 0,
  paddle: { x: 0, y: 0, w: 110, h: 14, speed: 620 },
  ball: { x: 0, y: 0, r: 8, vx: 0, vy: 0, stuck: true },
  bricks: [],
  particles: [],
}

function clamp(value, low, high) {
  return Math.max(low, Math.min(high, value))
}

function layoutBricks(keepState) {
  const rows = LEVELS[game.level - 1]
  const cols = rows[0].length
  const margin = 16
  const gap = 6
  const width = Math.min(view.width - margin * 2, 720)
  const left = (view.width - width) / 2
  const brickW = (width - gap * (cols - 1)) / cols
  const brickH = clamp(view.height * 0.035, 16, 26)
  const previous = keepState ? game.bricks : null
  game.bricks = []
  rows.forEach((row, r) => [...row].forEach((cell, c) => {
    if (cell === '.') return
    const old = previous?.find((brick) => brick.row === r && brick.col === c)
    if (previous && !old) return
    game.bricks.push({
      row: r, col: c,
      x: left + c * (brickW + gap), y: view.top + 24 + r * (brickH + gap), w: brickW, h: brickH,
      hp: old ? old.hp : Number(cell),
    })
  }))
}

function resize() {
  const ratio = Math.min(window.devicePixelRatio || 1, 2)
  view.width = window.innerWidth
  view.height = window.innerHeight
  canvas.width = Math.round(view.width * ratio)
  canvas.height = Math.round(view.height * ratio)
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0)
  const paddle = game.paddle
  paddle.w = clamp(view.width * 0.2, 80, 140)
  paddle.y = view.height - Math.max(48, view.height * 0.08)
  // 首次布局时视口可能尚为 0 宽，菜单阶段始终居中，进行中只夹紧到新边界。
  if (game.phase === 'menu') paddle.x = view.width / 2
  paddle.x = clamp(paddle.x, paddle.w / 2, Math.max(paddle.w / 2, view.width - paddle.w / 2))
  layoutBricks(game.phase !== 'menu')
  if (game.ball.stuck) stickBall()
}

function stickBall() {
  const { ball, paddle } = game
  ball.stuck = true
  ball.vx = ball.vy = 0
  ball.x = paddle.x
  ball.y = paddle.y - ball.r - 2
}

function launch() {
  const { ball } = game
  if (!ball.stuck || game.phase !== 'playing') return
  const speed = 360 + game.level * 50
  const angle = -Math.PI / 2 + (Math.random() - 0.5) * 0.6
  ball.stuck = false
  ball.vx = Math.cos(angle) * speed
  ball.vy = Math.sin(angle) * speed
  beep(520, 0.06, 'triangle')
}

function startLevel(level) {
  game.level = level
  game.phase = 'playing'
  layoutBricks(false)
  stickBall()
  ui.overlay.hidden = true
  lastTime = performance.now()
}

function startGame() {
  unlockAudio()
  Object.assign(game, { score: 0, lives: START_LIVES, shake: 0, particles: [] })
  input.left = input.right = false
  input.pointerX = null
  game.paddle.x = view.width / 2
  startLevel(1)
}

function showOverlay(title, message, button) {
  ui.title.textContent = title
  ui.message.textContent = message
  ui.start.textContent = button
  ui.overlay.hidden = false
  ui.start.focus({ preventScroll: true })
}

function pause() {
  if (game.phase !== 'playing') return
  game.phase = 'paused'
  input.left = input.right = false
  input.pointerX = null
  showOverlay('已暂停', '休息一下，准备好了就继续。', '继续游戏')
}

function resume() {
  game.phase = 'playing'
  ui.overlay.hidden = true
  lastTime = performance.now()
}

function onPrimary() {
  if (game.phase === 'paused') resume()
  else if (game.phase === 'won' && game.level < levelCount) startLevel(game.level + 1)
  else startGame()
}

function burst(x, y, color, count) {
  for (let i = 0; i < count && game.particles.length < MAX_PARTICLES; i++) {
    const angle = Math.random() * Math.PI * 2
    const speed = 50 + Math.random() * 160
    game.particles.push({ x, y, vx: Math.cos(angle) * speed, vy: Math.sin(angle) * speed, life: 0.5, color })
  }
}

function levelCleared() {
  game.phase = 'won'
  beep(880, 0.3, 'triangle')
  if (game.level < levelCount) {
    showOverlay(`第 ${game.level} 关完成`, `当前得分 ${game.score}，准备迎接更坚固的砖墙。`, '下一关')
  } else if (TRIAL) {
    showOverlay('试玩结束', `你通过了第 1 关，得分 ${game.score}。解锁完整版，挑战全部 ${LEVELS.length} 关！`, '再玩一次')
  } else {
    showOverlay('全部通关！', `最终得分 ${game.score}，剩余生命 ${game.lives}。`, '再来一局')
  }
}

function loseLife() {
  game.lives -= 1
  game.shake = reduceMotion ? 0 : 10
  beep(160, 0.3, 'sawtooth', 0.08)
  if (game.lives <= 0) {
    game.phase = 'lost'
    showOverlay('游戏结束', `止步第 ${game.level} 关，得分 ${game.score}。`, '再来一局')
  } else {
    stickBall()
  }
}

function update(dt) {
  const { paddle, ball } = game
  if (input.pointerX !== null) paddle.x = input.pointerX
  else paddle.x += ((input.right ? 1 : 0) - (input.left ? 1 : 0)) * paddle.speed * dt
  paddle.x = clamp(paddle.x, paddle.w / 2, view.width - paddle.w / 2)

  if (ball.stuck) {
    stickBall()
    return
  }
  // 分步移动，避免高速时穿过薄砖块。
  const steps = Math.ceil((Math.hypot(ball.vx, ball.vy) * dt) / (ball.r * 0.8))
  for (let i = 0; i < steps; i++) {
    if (!moveBall(dt / steps)) return
  }
}

function moveBall(dt) {
  const { paddle, ball } = game
  ball.x += ball.vx * dt
  ball.y += ball.vy * dt
  if (ball.x < ball.r) { ball.x = ball.r; ball.vx = Math.abs(ball.vx); beep(300, 0.03) }
  if (ball.x > view.width - ball.r) { ball.x = view.width - ball.r; ball.vx = -Math.abs(ball.vx); beep(300, 0.03) }
  if (ball.y < view.top + ball.r) { ball.y = view.top + ball.r; ball.vy = Math.abs(ball.vy); beep(300, 0.03) }
  if (ball.y > view.height + ball.r) { loseLife(); return false }

  // 挡板：按击中位置改变反弹角度，让玩家能控制方向。
  if (ball.vy > 0 && ball.y + ball.r >= paddle.y && ball.y - ball.r <= paddle.y + paddle.h
      && Math.abs(ball.x - paddle.x) <= paddle.w / 2 + ball.r) {
    const offset = clamp((ball.x - paddle.x) / (paddle.w / 2), -1, 1)
    const speed = Math.hypot(ball.vx, ball.vy) * 1.01
    const angle = -Math.PI / 2 + offset * 1.05
    ball.vx = Math.cos(angle) * speed
    ball.vy = Math.sin(angle) * speed
    ball.y = paddle.y - ball.r
    beep(440, 0.04, 'triangle')
  }

  for (const brick of game.bricks) {
    const nearX = clamp(ball.x, brick.x, brick.x + brick.w)
    const nearY = clamp(ball.y, brick.y, brick.y + brick.h)
    if (Math.hypot(ball.x - nearX, ball.y - nearY) > ball.r) continue
    const overlapX = Math.min(ball.x + ball.r - brick.x, brick.x + brick.w - (ball.x - ball.r))
    const overlapY = Math.min(ball.y + ball.r - brick.y, brick.y + brick.h - (ball.y - ball.r))
    if (overlapX < overlapY) ball.vx *= -1
    else ball.vy *= -1
    brick.hp -= 1
    game.score += 10 * game.level
    burst(nearX, nearY, COLORS[Math.max(1, brick.hp + 1)], brick.hp > 0 ? 6 : 16)
    beep(600 + brick.hp * 120, 0.05)
    break
  }
  game.bricks = game.bricks.filter((brick) => brick.hp > 0)
  if (!game.bricks.length) { levelCleared(); return false }
  return true
}

function updateEffects(dt) {
  for (const particle of game.particles) {
    particle.x += particle.vx * dt
    particle.y += particle.vy * dt
    particle.life -= dt
  }
  game.particles = game.particles.filter((particle) => particle.life > 0)
  game.shake = Math.max(0, game.shake - dt * 40)
}

function roundRect(x, y, w, h, r) {
  ctx.beginPath()
  ctx.roundRect ? ctx.roundRect(x, y, w, h, r) : ctx.rect(x, y, w, h)
  ctx.fill()
}

function draw() {
  ctx.save()
  if (game.shake) ctx.translate((Math.random() - 0.5) * game.shake, (Math.random() - 0.5) * game.shake)
  const bg = ctx.createLinearGradient(0, 0, 0, view.height)
  bg.addColorStop(0, '#120a2e')
  bg.addColorStop(1, '#05142e')
  ctx.fillStyle = bg
  ctx.fillRect(-20, -20, view.width + 40, view.height + 40)

  ctx.strokeStyle = 'rgba(123,223,242,.08)'
  for (let x = 0; x < view.width; x += 40) { ctx.beginPath(); ctx.moveTo(x, view.top); ctx.lineTo(x, view.height); ctx.stroke() }

  ctx.shadowBlur = reduceMotion ? 0 : 12
  for (const brick of game.bricks) {
    ctx.fillStyle = ctx.shadowColor = COLORS[brick.hp]
    roundRect(brick.x, brick.y, brick.w, brick.h, 5)
  }
  ctx.fillStyle = ctx.shadowColor = '#ffd166'
  roundRect(game.paddle.x - game.paddle.w / 2, game.paddle.y, game.paddle.w, game.paddle.h, 7)
  ctx.fillStyle = ctx.shadowColor = '#ffffff'
  ctx.beginPath()
  ctx.arc(game.ball.x, game.ball.y, game.ball.r, 0, Math.PI * 2)
  ctx.fill()
  ctx.shadowBlur = 0

  for (const particle of game.particles) {
    ctx.globalAlpha = Math.max(0, particle.life / 0.5)
    ctx.fillStyle = particle.color
    ctx.fillRect(particle.x - 2, particle.y - 2, 4, 4)
  }
  ctx.globalAlpha = 1

  if (game.phase === 'playing' && game.ball.stuck) {
    ctx.fillStyle = 'rgba(255,255,255,.8)'
    ctx.font = '15px system-ui, sans-serif'
    ctx.textAlign = 'center'
    ctx.fillText('按空格或点击屏幕发球', view.width / 2, game.paddle.y - 40)
  }
  ctx.restore()

  ui.level.textContent = String(game.level)
  ui.score.textContent = String(game.score)
  ui.lives.textContent = String(game.lives)
}

let lastTime = performance.now()
function frame(now) {
  const dt = Math.min((now - lastTime) / 1000, 0.05)
  lastTime = now
  // 嵌入 iframe 时尺寸可能在加载后才确定且不触发 resize，每帧核对一次。
  if (view.width !== window.innerWidth || view.height !== window.innerHeight) resize()
  if (game.phase === 'playing') update(dt)
  updateEffects(dt)
  draw()
  requestAnimationFrame(frame)
}

const GAME_KEYS = new Set(['ArrowLeft', 'ArrowRight', 'KeyA', 'KeyD', 'Space', 'KeyP', 'Escape'])
window.addEventListener('keydown', (event) => {
  if (!GAME_KEYS.has(event.code)) return
  event.preventDefault()
  if (event.code === 'ArrowLeft' || event.code === 'KeyA') input.left = true
  if (event.code === 'ArrowRight' || event.code === 'KeyD') input.right = true
  if (event.code === 'KeyP' || event.code === 'Escape') game.phase === 'paused' ? resume() : pause()
  if (event.code === 'Space' && !event.repeat) game.phase === 'playing' ? launch() : onPrimary()
})
window.addEventListener('keyup', (event) => {
  if (event.code === 'ArrowLeft' || event.code === 'KeyA') input.left = false
  if (event.code === 'ArrowRight' || event.code === 'KeyD') input.right = false
})

canvas.addEventListener('pointerdown', (event) => {
  if (game.phase !== 'playing') return
  canvas.setPointerCapture(event.pointerId)
  input.pointerX = event.clientX - canvas.getBoundingClientRect().left
  launch()
})
canvas.addEventListener('pointermove', (event) => {
  if (input.pointerX === null) return
  input.pointerX = event.clientX - canvas.getBoundingClientRect().left
})
for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) {
  canvas.addEventListener(type, () => { input.pointerX = null })
}

ui.start.addEventListener('click', onPrimary)
ui.pause.addEventListener('click', () => (game.phase === 'paused' ? resume() : pause()))
ui.sound.addEventListener('click', () => {
  unlockAudio()
  ui.sound.textContent = toggleSound() ? '🔊' : '🔇'
})
window.addEventListener('blur', pause)
document.addEventListener('visibilitychange', () => { if (document.hidden) pause() })
window.addEventListener('resize', resize)

// 只读观测接口：供若境体验官读取真实状态，不修改任何数据。
window.__ruojingInspect = () => ({
  phase: game.phase,
  level: game.level,
  levels: levelCount,
  score: game.score,
  lives: game.lives,
  trial: TRIAL,
  bricks: game.bricks.length,
  paddle: { x: Math.round(game.paddle.x) },
  ball: { x: Math.round(game.ball.x), y: Math.round(game.ball.y), stuck: game.ball.stuck },
})

if (TRIAL) ui.message.textContent += '（试玩版开放第 1 关）'
resize()
requestAnimationFrame(frame)
