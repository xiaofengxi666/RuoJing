import { TRIAL } from './config.js'
import { beep, toggleSound, unlockAudio } from './audio.js'

const TRIAL_SECONDS = 30
const BEST_KEY = 'meteor-dodge.best'
const MAX_METEORS = 60
const MAX_PARTICLES = 160
const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches

const canvas = document.getElementById('game')
const ctx = canvas.getContext('2d')
const ui = {
  score: document.getElementById('score'),
  best: document.getElementById('best'),
  overlay: document.getElementById('overlay'),
  title: document.getElementById('title'),
  message: document.getElementById('message'),
  start: document.getElementById('start'),
  sound: document.getElementById('sound'),
  pause: document.getElementById('pause'),
}

const view = { width: 0, height: 0 }
const input = { left: false, right: false, pointerX: null }
const game = {
  phase: 'menu', // menu / playing / paused / won / lost
  score: 0,
  time: 0,
  best: readBest(),
  level: 1,
  spawnTimer: 0,
  shake: 0,
  player: { x: 0, y: 0, size: 34, speed: 420 },
  meteors: [],
  particles: [],
  stars: [],
}

function readBest() {
  try {
    const value = Number(localStorage.getItem(BEST_KEY))
    return Number.isFinite(value) && value > 0 ? Math.floor(value) : 0
  } catch {
    return 0
  }
}

function saveBest() {
  if (game.score <= game.best) return
  game.best = game.score
  try { localStorage.setItem(BEST_KEY, String(game.best)) } catch { /* 存储受限时仍可游玩 */ }
}

function resize() {
  const ratio = Math.min(window.devicePixelRatio || 1, 2)
  view.width = window.innerWidth
  view.height = window.innerHeight
  canvas.width = Math.round(view.width * ratio)
  canvas.height = Math.round(view.height * ratio)
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0)
  game.player.y = view.height - Math.max(70, view.height * 0.12)
  // 首次布局时视口可能尚为 0 宽，菜单阶段始终居中，进行中只夹紧到新边界。
  if (game.phase === 'menu') game.player.x = view.width / 2
  game.player.x = clamp(game.player.x, game.player.size, Math.max(game.player.size, view.width - game.player.size))
  game.stars = Array.from({ length: 80 }, () => ({ x: Math.random() * view.width, y: Math.random() * view.height, r: Math.random() * 1.6 + 0.3, speed: Math.random() * 30 + 10 }))
}

function clamp(value, low, high) {
  return Math.max(low, Math.min(high, value))
}

function startGame() {
  unlockAudio()
  Object.assign(game, { phase: 'playing', score: 0, time: 0, level: 1, spawnTimer: 0.6, shake: 0, meteors: [], particles: [] })
  game.player.x = view.width / 2
  input.left = input.right = false
  input.pointerX = null
  ui.overlay.hidden = true
  lastTime = performance.now()
  beep(660, 0.1, 'triangle')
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

function finish(won) {
  game.phase = won ? 'won' : 'lost'
  saveBest()
  if (won) {
    beep(880, 0.25, 'triangle')
    showOverlay('试玩结束', `你坚持了 ${TRIAL_SECONDS} 秒，得分 ${game.score}。解锁完整版，挑战无限难度！`, '再试一次')
  } else {
    beep(140, 0.35, 'sawtooth', 0.08)
    game.shake = reduceMotion ? 0 : 14
    showOverlay('飞船被击中', `本局得分 ${game.score}，最高 ${game.best}。`, '再来一局')
  }
}

function spawnMeteor() {
  if (game.meteors.length >= MAX_METEORS) return
  const radius = 12 + Math.random() * (14 + game.level * 2)
  game.meteors.push({
    x: radius + Math.random() * (view.width - radius * 2),
    y: -radius,
    r: radius,
    vy: 160 + Math.random() * 80 + game.level * 38,
    vx: (Math.random() - 0.5) * 40 * game.level,
    spin: Math.random() * Math.PI,
  })
}

function burst(x, y, color, count) {
  for (let i = 0; i < count && game.particles.length < MAX_PARTICLES; i++) {
    const angle = Math.random() * Math.PI * 2
    const speed = 60 + Math.random() * 180
    game.particles.push({ x, y, vx: Math.cos(angle) * speed, vy: Math.sin(angle) * speed, life: 0.6, color })
  }
}

function update(dt) {
  const player = game.player
  game.time += dt
  game.score = Math.floor(game.time * 10)
  game.level = 1 + Math.floor(game.time / 12)

  // 键盘与拖动二选一：拖动时直接追随手指，否则按速度移动。
  if (input.pointerX !== null) {
    player.x += clamp(input.pointerX - player.x, -player.speed * 1.6 * dt, player.speed * 1.6 * dt)
  } else {
    player.x += ((input.right ? 1 : 0) - (input.left ? 1 : 0)) * player.speed * dt
  }
  player.x = clamp(player.x, player.size, view.width - player.size)

  game.spawnTimer -= dt
  if (game.spawnTimer <= 0) {
    spawnMeteor()
    // 按屏宽换算生成间隔，保证手机窄屏与桌面的流星密度相当。
    const density = clamp(view.width / 900, 0.35, 1.5)
    game.spawnTimer = Math.max(0.16, 0.7 - game.level * 0.07) * (0.6 + Math.random() * 0.8) / density
  }

  for (const meteor of game.meteors) {
    meteor.y += meteor.vy * dt
    meteor.x += meteor.vx * dt
    meteor.spin += dt * 2
    if (meteor.x < meteor.r || meteor.x > view.width - meteor.r) meteor.vx *= -1
    // 圆与飞船（近似圆）碰撞，略微收缩判定让擦边更宽容。
    if (Math.hypot(meteor.x - player.x, meteor.y - player.y) < meteor.r + player.size * 0.55) {
      burst(player.x, player.y, '#ff6b6b', 40)
      finish(false)
      return
    }
  }
  const before = game.meteors.length
  game.meteors = game.meteors.filter((meteor) => meteor.y < view.height + meteor.r)
  if (game.meteors.length < before) beep(420 + game.level * 30, 0.03, 'square', 0.02)

  if (TRIAL && game.time >= TRIAL_SECONDS) finish(true)
}

function updateEffects(dt) {
  for (const star of game.stars) {
    star.y += star.speed * dt * (game.phase === 'playing' ? 1 + game.level * 0.3 : 0.3)
    if (star.y > view.height) { star.y = 0; star.x = Math.random() * view.width }
  }
  for (const particle of game.particles) {
    particle.x += particle.vx * dt
    particle.y += particle.vy * dt
    particle.life -= dt
  }
  game.particles = game.particles.filter((particle) => particle.life > 0)
  game.shake = Math.max(0, game.shake - dt * 40)
}

function drawShip(x, y, size) {
  ctx.save()
  ctx.translate(x, y)
  ctx.fillStyle = '#7bdff2'
  ctx.beginPath()
  ctx.moveTo(0, -size)
  ctx.lineTo(size * 0.8, size * 0.7)
  ctx.lineTo(0, size * 0.35)
  ctx.lineTo(-size * 0.8, size * 0.7)
  ctx.closePath()
  ctx.fill()
  ctx.fillStyle = '#ffd166'
  ctx.beginPath()
  ctx.ellipse(0, size * 0.75, size * 0.22, size * (0.35 + Math.random() * 0.2), 0, 0, Math.PI * 2)
  ctx.fill()
  ctx.restore()
}

function draw() {
  ctx.save()
  if (game.shake) ctx.translate((Math.random() - 0.5) * game.shake, (Math.random() - 0.5) * game.shake)
  const sky = ctx.createLinearGradient(0, 0, 0, view.height)
  sky.addColorStop(0, '#0b1026')
  sky.addColorStop(1, '#2b1650')
  ctx.fillStyle = sky
  ctx.fillRect(-20, -20, view.width + 40, view.height + 40)

  ctx.fillStyle = '#ffffff'
  for (const star of game.stars) {
    ctx.globalAlpha = 0.3 + star.r / 2.5
    ctx.fillRect(star.x, star.y, star.r, star.r)
  }
  ctx.globalAlpha = 1

  for (const meteor of game.meteors) {
    ctx.save()
    ctx.translate(meteor.x, meteor.y)
    ctx.rotate(meteor.spin)
    ctx.fillStyle = 'rgba(255,107,107,.25)'
    ctx.beginPath()
    ctx.ellipse(0, -meteor.r * 1.2, meteor.r * 0.6, meteor.r * 1.6, 0, 0, Math.PI * 2)
    ctx.fill()
    ctx.fillStyle = '#c77dff'
    ctx.beginPath()
    for (let i = 0; i < 7; i++) {
      const angle = (i / 7) * Math.PI * 2
      const r = meteor.r * (0.82 + ((i * 37) % 10) / 50)
      ctx.lineTo(Math.cos(angle) * r, Math.sin(angle) * r)
    }
    ctx.closePath()
    ctx.fill()
    ctx.restore()
  }

  if (game.phase !== 'lost') drawShip(game.player.x, game.player.y, game.player.size)

  for (const particle of game.particles) {
    ctx.globalAlpha = Math.max(0, particle.life / 0.6)
    ctx.fillStyle = particle.color
    ctx.fillRect(particle.x - 2, particle.y - 2, 4, 4)
  }
  ctx.globalAlpha = 1

  if (TRIAL && game.phase === 'playing') {
    ctx.fillStyle = 'rgba(255,255,255,.75)'
    ctx.font = '14px system-ui, sans-serif'
    ctx.textAlign = 'center'
    ctx.fillText(`试玩剩余 ${Math.max(0, Math.ceil(TRIAL_SECONDS - game.time))} 秒`, view.width / 2, view.height - 18)
  }
  ctx.restore()

  ui.score.textContent = String(game.score)
  ui.best.textContent = String(Math.max(game.best, game.score))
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
  if (event.code === 'Space' && game.phase !== 'playing' && !event.repeat) game.phase === 'paused' ? resume() : startGame()
})
window.addEventListener('keyup', (event) => {
  if (event.code === 'ArrowLeft' || event.code === 'KeyA') input.left = false
  if (event.code === 'ArrowRight' || event.code === 'KeyD') input.right = false
})

canvas.addEventListener('pointerdown', (event) => {
  if (game.phase !== 'playing') return
  canvas.setPointerCapture(event.pointerId)
  input.pointerX = event.clientX - canvas.getBoundingClientRect().left
})
canvas.addEventListener('pointermove', (event) => {
  if (input.pointerX === null) return
  input.pointerX = event.clientX - canvas.getBoundingClientRect().left
})
for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) {
  canvas.addEventListener(type, () => { input.pointerX = null })
}

ui.start.addEventListener('click', () => (game.phase === 'paused' ? resume() : startGame()))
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
  score: game.score,
  best: game.best,
  level: game.level,
  time: Math.round(game.time * 10) / 10,
  trial: TRIAL,
  player: { x: Math.round(game.player.x), y: Math.round(game.player.y), size: game.player.size },
  meteors: game.meteors.length,
  // 离飞船最近的流星，便于体验官判断躲避是否成功。
  hazards: game.meteors.filter((m) => m.y > 0).sort((a, b) => b.y - a.y).slice(0, 8)
    .map((m) => ({ x: Math.round(m.x), y: Math.round(m.y), r: Math.round(m.r) })),
})

if (TRIAL) ui.message.textContent += `（试玩版限时 ${TRIAL_SECONDS} 秒）`
resize()
requestAnimationFrame(frame)
