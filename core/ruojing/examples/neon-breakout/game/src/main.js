import { TRIAL } from './config.js'
import { COLORS } from './levels.js'
import { createState, LEVELS, step, UPGRADES, WAVES_PER_LEVEL } from './rules.js'
import { beep, toggleSound, unlockAudio } from './audio.js'

const MAX_PARTICLES = 200
const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
const levelCount = TRIAL ? 1 : LEVELS.length
const GOLD = '#ffd166'
const CYAN = '#3ee6c4'
const CORAL = '#ff7a6b'

const canvas = document.getElementById('game')
const ctx = canvas.getContext('2d')
const ui = {
  hud: document.querySelector('.hud'),
  level: document.getElementById('level'),
  wave: document.getElementById('wave'),
  score: document.getElementById('score'),
  combo: document.getElementById('combo'),
  lives: document.getElementById('lives'),
  overlay: document.getElementById('overlay'),
  title: document.getElementById('title'),
  message: document.getElementById('message'),
  start: document.getElementById('start'),
  sound: document.getElementById('sound'),
  pause: document.getElementById('pause'),
  restart: document.getElementById('restart'),
  bossHud: document.getElementById('bossHud'),
  bossHealth: document.getElementById('bossHealth'),
  bossHealthText: document.getElementById('bossHealthText'),
  upgradeChoices: document.getElementById('upgradeChoices'),
  status: document.getElementById('status'),
}
const pips = document.getElementById('pips')
for (let i = 0; i < 3; i++) pips.appendChild(document.createElement('i'))

const view = { width: 0, height: 0, top: 64 }
const input = { left: false, right: false, pointerX: null }
let game = createState(window.__ruojingSeed ?? Math.floor(Math.random() * 4294967296))
let particles = []
let flashes = []
let trail = []
let shake = 0
let missFlash = 0
let paddlePulse = 0
let lastScore = -1
let lastLives = -1
let lastHud = ''

function resize() {
  const ratio = Math.min(window.devicePixelRatio || 1, 2)
  view.width = window.innerWidth
  view.height = window.innerHeight
  canvas.width = Math.round(view.width * ratio)
  canvas.height = Math.round(view.height * ratio)
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0)
  const hudBottom = ui.hud.getBoundingClientRect().bottom
  view.top = Math.max(64, hudBottom + 12)
  ui.bossHud.style.top = `${view.top - 4}px`
  game = step(game, { type: 'resize', width: view.width, height: view.height, top: view.top })
}

function launch() {
  game = step(game, 'launch')
  if (game.events.length) {
    beep(520, 0.06, 'triangle')
    trail = []
  }
}

function startLevel(action) {
  game = step(game, action)
  ui.start.hidden = false
  ui.upgradeChoices.hidden = true
  setOverlay(false)
  trail = []
  lastTime = performance.now()
}

function startGame() {
  unlockAudio()
  shake = 0
  missFlash = 0
  particles = []
  flashes = []
  trail = []
  input.left = input.right = false
  input.pointerX = null
  startLevel('start')
}

function setOverlay(open) {
  ui.hud.inert = open
  ui.overlay.hidden = !open
}

function showOverlay(title, message, button) {
  ui.title.textContent = title
  ui.message.textContent = message
  ui.start.textContent = button
  ui.start.hidden = false
  ui.upgradeChoices.hidden = true
  setOverlay(true)
  ui.start.focus({ preventScroll: true })
}

function showUpgradeChoices() {
  ui.title.textContent = `第 ${game.wave} 波清除`
  ui.message.textContent = game.wave === WAVES_PER_LEVEL - 1 ? '下一波 · 风暴核心' : '下一波 · 装甲编队'
  ui.start.hidden = true
  ui.upgradeChoices.replaceChildren(...UPGRADES.map((upgrade) => {
    const button = document.createElement('button')
    button.type = 'button'
    button.className = 'upgrade-option'
    button.dataset.upgrade = upgrade.id
    button.innerHTML = `<strong>${upgrade.label}</strong><span>${upgrade.detail}</span>`
    return button
  }))
  ui.upgradeChoices.hidden = false
  setOverlay(true)
  ui.upgradeChoices.querySelector('button')?.focus({ preventScroll: true })
}

function chooseUpgrade(id) {
  game = step(game, { type: 'select-upgrade', id })
  if (game.phase !== 'playing') return
  setOverlay(false)
  ui.upgradeChoices.hidden = true
  trail = []
  lastTime = performance.now()
  ui.status.textContent = `已强化，第 ${game.wave} 波待发球。`
}

function pause() {
  if (game.phase !== 'playing') return
  game = step(game, 'pause')
  input.left = input.right = false
  input.pointerX = null
  showOverlay('已暂停', '休息一下，准备好了就继续。', '继续游戏')
}

function resume() {
  game = step(game, 'resume')
  setOverlay(false)
  lastTime = performance.now()
}

function onPrimary() {
  if (game.phase === 'paused') resume()
  else if (game.phase === 'upgrade') return
  else if (game.phase === 'won' && game.level < levelCount) startLevel('next')
  else startGame()
}

function burst(x, y, color, count) {
  if (reduceMotion) count = Math.min(count, 4)
  for (let i = 0; i < count && particles.length < MAX_PARTICLES; i++) {
    const angle = Math.random() * Math.PI * 2
    const speed = 50 + Math.random() * 160
    particles.push({ x, y, vx: Math.cos(angle) * speed, vy: Math.sin(angle) * speed, life: 0.5, color })
  }
}

function celebrate() {
  if (reduceMotion) return
  const palette = [CYAN, GOLD, CORAL, COLORS[2]]
  for (let i = 0; i < 5 && particles.length < MAX_PARTICLES; i++) {
    burst(view.width * (0.2 + Math.random() * 0.6), view.top + 40 + Math.random() * view.height * 0.3,
      palette[i % palette.length], 8)
  }
}

function levelCleared() {
  beep(880, 0.3, 'triangle')
  celebrate()
  if (game.level < levelCount) {
    showOverlay(`第 ${game.level} 关完成`, `当前得分 ${game.score}，准备进入下一处弹幕战场。`, '下一关')
  } else if (TRIAL) {
    showOverlay('试玩结束', `你通过了第 1 关，得分 ${game.score}。解锁完整版，挑战全部 ${LEVELS.length} 关！`, '再玩一次')
  } else {
    showOverlay('全部通关！', `最终得分 ${game.score}，剩余生命 ${game.lives}。`, '再来一局')
  }
}

function update(dt) {
  const previousPhase = game.phase
  game = step(game, { type: 'tick', dt, direction: Number(input.right) - Number(input.left), pointerX: input.pointerX })
  for (const event of game.events) {
    if (event.type === 'wall') beep(300, 0.03)
    if (event.type === 'wave-clear') beep(980, 0.22, 'triangle')
    if (event.type === 'paddle') {
      beep(440, 0.04, 'triangle')
      paddlePulse = 0.2
    }
    if (event.type === 'brick') {
      const color = event.boss ? CORAL : COLORS[event.hp + 1]
      burst(event.x, event.y, color, event.hp ? 6 : 16)
      flashes.push({ x: event.x, y: event.y, t: event.boss ? 0.52 : 0.22, color, damage: event.boss ? event.damage : 0 })
      if (event.boss && event.hp > 0) {
        beep(840, 0.045, 'sawtooth', 0.045)
        if (event.overclock) {
          beep(220, 0.18, 'triangle')
          ui.status.textContent = '核心过载，球速提升。'
        }
        if (event.hp % 5 === 0) shake = reduceMotion ? 0 : 4
      } else {
        beep(600 + event.hp * 120, 0.05)
      }
    }
    if (event.type === 'miss') {
      shake = reduceMotion ? 0 : 10
      missFlash = 0.35
      trail = []
      beep(160, 0.3, 'sawtooth', 0.08)
    }
  }
  if (game.phase === 'playing' && !game.ball.stuck && !reduceMotion) {
    trail.push({ x: game.ball.x, y: game.ball.y })
    if (trail.length > 10) trail.shift()
  }
  if (game.phase === 'won') levelCleared()
  if (game.phase === 'lost') showOverlay('游戏结束', `止步第 ${game.level} 关，得分 ${game.score}。`, '再来一局')
  if (previousPhase !== 'upgrade' && game.phase === 'upgrade') showUpgradeChoices()
}

function updateEffects(dt) {
  for (const particle of particles) {
    particle.x += particle.vx * dt
    particle.y += particle.vy * dt
    particle.vy += 140 * dt
    particle.life -= dt
  }
  particles = particles.filter((particle) => particle.life > 0)
  for (const flash of flashes) flash.t -= dt
  flashes = flashes.filter((flash) => flash.t > 0)
  shake = Math.max(0, shake - dt * 40)
  missFlash = Math.max(0, missFlash - dt)
  paddlePulse = Math.max(0, paddlePulse - dt)
}

function roundRect(x, y, w, h, r) {
  ctx.beginPath()
  ctx.roundRect ? ctx.roundRect(x, y, w, h, r) : ctx.rect(x, y, w, h)
  ctx.fill()
}

function strokeRoundRect(x, y, w, h, r) {
  ctx.beginPath()
  ctx.roundRect ? ctx.roundRect(x, y, w, h, r) : ctx.rect(x, y, w, h)
  ctx.stroke()
}

function drawBackground() {
  const bg = ctx.createLinearGradient(0, 0, 0, view.height)
  bg.addColorStop(0, '#102a36')
  bg.addColorStop(0.6, '#0a1226')
  bg.addColorStop(1, '#211635')
  ctx.fillStyle = bg
  ctx.fillRect(-20, -20, view.width + 40, view.height + 40)

  ctx.lineWidth = 1
  ctx.strokeStyle = 'rgba(62,230,196,.06)'
  const { left, right } = game.view
  ctx.fillStyle = 'rgba(62,230,196,.025)'
  ctx.fillRect(left, view.top, right - left, view.height - view.top)
  for (let x = left + 0.5; x < right; x += 44) {
    ctx.beginPath(); ctx.moveTo(x, view.top); ctx.lineTo(x, view.height); ctx.stroke()
  }
  ctx.strokeStyle = 'rgba(177,140,255,.05)'
  for (let y = view.top + 0.5; y < view.height; y += 44) {
    ctx.beginPath(); ctx.moveTo(left, y); ctx.lineTo(right, y); ctx.stroke()
  }

  // 顶部轨道边界
  ctx.strokeStyle = 'rgba(62,230,196,.35)'
  ctx.beginPath()
  ctx.moveTo(left + 0.5, view.height)
  ctx.lineTo(left + 0.5, view.top + 0.5)
  ctx.lineTo(right - 0.5, view.top + 0.5)
  ctx.lineTo(right - 0.5, view.height)
  ctx.stroke()
  ctx.fillStyle = 'rgba(255,209,102,.5)'
  for (let x = left + 22; x < right; x += 88) ctx.fillRect(x - 1, view.top - 2, 2, 5)

  // 底部危险区微光
  const danger = ctx.createLinearGradient(0, view.height - 26, 0, view.height)
  danger.addColorStop(0, 'rgba(255,122,107,0)')
  danger.addColorStop(1, 'rgba(255,122,107,.12)')
  ctx.fillStyle = danger
  ctx.fillRect(left, view.height - 26, right - left, 26)
}

function drawBricks() {
  ctx.shadowBlur = reduceMotion ? 0 : 10
  for (const brick of game.bricks) {
    const overclocked = brick.boss && brick.hp <= brick.maxHp / 2
    const color = brick.boss ? (overclocked ? GOLD : CORAL) : COLORS[brick.hp]
    ctx.shadowColor = color
    ctx.fillStyle = color
    ctx.globalAlpha = 0.92
    roundRect(brick.x, brick.y, brick.w, brick.h, 5)
    ctx.globalAlpha = 1
    ctx.shadowBlur = 0
    ctx.fillStyle = 'rgba(255,255,255,.46)'
    ctx.fillRect(brick.x + 4, brick.y + 2, Math.max(0, brick.w - 8), 2)
    const cx = brick.x + brick.w / 2
    const cy = brick.y + brick.h / 2
    if (brick.boss) {
      const faceWidth = Math.min(brick.w * 0.76, 130)
      ctx.fillStyle = '#280d27'
      roundRect(cx - faceWidth / 2, cy - 8, faceWidth, 16, 5)
      ctx.fillStyle = '#fff4bc'
      for (const side of [-1, 1]) {
        roundRect(cx + side * faceWidth * .29 - 6, cy - 3, 12, 6, 2)
      }
      ctx.fillStyle = color
      ctx.beginPath()
      ctx.moveTo(cx, cy - 6)
      ctx.lineTo(cx + 6, cy)
      ctx.lineTo(cx, cy + 6)
      ctx.lineTo(cx - 6, cy)
      ctx.fill()
    } else {
      const faceWidth = Math.min(26, brick.w * .78)
      ctx.fillStyle = '#072030'
      roundRect(cx - faceWidth / 2, cy - 6, faceWidth, 8, 3)
      ctx.fillStyle = '#f7ffe3'
      ctx.fillRect(cx - faceWidth / 4 - 1, cy - 4, 2, 4)
      ctx.fillRect(cx + faceWidth / 4 - 1, cy - 4, 2, 4)
      ctx.fillStyle = '#072030'
      for (let i = 0; i < brick.hp; i++) {
        const px = cx + (i - (brick.hp - 1) / 2) * 5
        ctx.fillRect(px - 1.5, cy + 4, 3, 2)
      }
    }
    ctx.strokeStyle = 'rgba(255,255,255,.16)'
    ctx.lineWidth = 1
    strokeRoundRect(brick.x + 0.5, brick.y + 0.5, brick.w - 1, brick.h - 1, 5)
    ctx.shadowBlur = reduceMotion ? 0 : 10
  }
  ctx.shadowBlur = 0
}

function drawPaddleAndBall() {
  const paddle = game.paddle
  ctx.shadowColor = GOLD
  ctx.shadowBlur = reduceMotion ? 0 : 12 + paddlePulse * 50
  ctx.fillStyle = GOLD
  roundRect(paddle.x - paddle.w / 2, paddle.y, paddle.w, paddle.h, 7)
  ctx.shadowBlur = 0
  ctx.fillStyle = 'rgba(255,255,255,.4)'
  ctx.fillRect(paddle.x - paddle.w / 2 + 6, paddle.y + 2, paddle.w - 12, 2)
  ctx.fillStyle = 'rgba(62,230,196,.85)'
  ctx.fillRect(paddle.x - 3, paddle.y + 4, 6, paddle.h - 8)

  const ball = game.ball
  if (!reduceMotion && trail.length > 1) {
    for (let i = 0; i < trail.length; i++) {
      const k = (i + 1) / trail.length
      ctx.globalAlpha = k * 0.28
      ctx.fillStyle = CYAN
      ctx.beginPath()
      ctx.arc(trail[i].x, trail[i].y, ball.r * (0.35 + 0.6 * k), 0, Math.PI * 2)
      ctx.fill()
    }
    ctx.globalAlpha = 1
  }
  ctx.shadowColor = '#ffffff'
  ctx.shadowBlur = reduceMotion ? 0 : 14
  ctx.fillStyle = '#ffffff'
  ctx.beginPath(); ctx.arc(ball.x, ball.y, ball.r, 0, Math.PI * 2); ctx.fill()
  ctx.shadowBlur = 0
  ctx.strokeStyle = 'rgba(62,230,196,.8)'
  ctx.lineWidth = 1.5
  ctx.beginPath(); ctx.arc(ball.x, ball.y, ball.r + 1.5, 0, Math.PI * 2); ctx.stroke()
}

function drawEffects() {
  for (const flash of flashes) {
    const k = flash.t / (flash.damage ? 0.52 : 0.22)
    ctx.globalAlpha = k * 0.8
    if (flash.damage) {
      ctx.fillStyle = GOLD
      ctx.font = 'bold 17px system-ui, sans-serif'
      ctx.textAlign = 'center'
      ctx.fillText(`-${flash.damage}`, flash.x, flash.y - 10 - (reduceMotion ? 0 : (1 - k) * 24))
    } else {
      ctx.strokeStyle = flash.color
      ctx.lineWidth = 2
      ctx.beginPath()
      ctx.arc(flash.x, flash.y, 6 + (1 - k) * 20, 0, Math.PI * 2)
      ctx.stroke()
    }
  }
  ctx.globalAlpha = 1
  for (const particle of particles) {
    ctx.globalAlpha = Math.max(0, particle.life / 0.5)
    ctx.fillStyle = particle.color
    ctx.fillRect(particle.x - 2, particle.y - 2, 4, 4)
  }
  ctx.globalAlpha = 1
  if (missFlash > 0) {
    ctx.fillStyle = `rgba(255,90,90,${(missFlash / 0.35) * 0.16})`
    ctx.fillRect(-20, -20, view.width + 40, view.height + 40)
  }
}

function drawServeHint() {
  if (game.phase !== 'playing' || !game.ball.stuck) return
  const y = game.paddle.y - 40
  ctx.fillStyle = 'rgba(255,255,255,.85)'
  ctx.font = '15px system-ui, sans-serif'
  ctx.textAlign = 'center'
  ctx.fillText('按空格或点击屏幕发球', view.width / 2, y)
  ctx.strokeStyle = 'rgba(62,230,196,.7)'
  ctx.lineWidth = 2
  ctx.beginPath()
  ctx.moveTo(game.ball.x - 6, y + 14)
  ctx.lineTo(game.ball.x, y + 8)
  ctx.lineTo(game.ball.x + 6, y + 14)
  ctx.stroke()
}

function syncHud() {
  const boss = game.bricks.find((brick) => brick.boss)
  const signature = [game.level, game.wave, game.score, game.combo, game.lives, game.phase, boss?.hp].join('|')
  if (signature === lastHud) return
  lastHud = signature
  ui.level.textContent = String(game.level)
  ui.wave.textContent = `${game.wave}/${WAVES_PER_LEVEL}`
  ui.score.textContent = String(game.score)
  ui.combo.textContent = String(game.combo)
  ui.lives.textContent = String(game.lives)
  ui.bossHud.hidden = !boss || game.phase !== 'playing'
  if (boss) {
    ui.bossHealth.style.width = `${Math.max(0, boss.hp / boss.maxHp * 100)}%`
    ui.bossHealthText.textContent = `${boss.hp} / ${boss.maxHp}`
    ui.bossHud.classList.toggle('overclocked', boss.hp <= boss.maxHp / 2)
    ui.bossHud.querySelector('strong').textContent = boss.hp <= boss.maxHp / 2 ? '核心过载' : '风暴核心'
  }
  if (game.score !== lastScore) {
    if (!reduceMotion && lastScore >= 0) {
      ui.score.classList.remove('bump')
      void ui.score.offsetWidth
      ui.score.classList.add('bump')
    }
    lastScore = game.score
  }
  if (game.lives !== lastLives) {
    ;[...pips.children].forEach((el, i) => el.classList.toggle('on', i < game.lives))
    lastLives = game.lives
  }
  const paused = game.phase === 'paused'
  ui.pause.textContent = paused ? '▶' : '⏸'
  ui.pause.setAttribute('aria-label', paused ? '继续' : '暂停')
}

function draw() {
  ctx.save()
  if (shake) ctx.translate((Math.random() - 0.5) * shake, (Math.random() - 0.5) * shake)
  drawBackground()
  drawBricks()
  drawPaddleAndBall()
  drawEffects()
  drawServeHint()
  ctx.restore()
  syncHud()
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
  if (event.code === 'Space' && event.target instanceof HTMLButtonElement && event.target !== ui.start) return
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
  if (game.phase !== 'playing' || !event.isPrimary) return
  canvas.setPointerCapture(event.pointerId)
  input.pointerX = event.clientX - canvas.getBoundingClientRect().left
  if (game.ball.stuck) game = step(game, { type: 'tick', pointerX: input.pointerX, dt: 0 })
  launch()
})
canvas.addEventListener('pointermove', (event) => {
  if (input.pointerX === null || !event.isPrimary) return
  input.pointerX = event.clientX - canvas.getBoundingClientRect().left
})
for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) {
  canvas.addEventListener(type, (event) => { if (event.isPrimary) input.pointerX = null })
}

ui.start.addEventListener('click', onPrimary)
ui.pause.addEventListener('click', () => (game.phase === 'paused' ? resume() : pause()))
ui.restart.addEventListener('click', startGame)
ui.sound.addEventListener('click', () => {
  unlockAudio()
  const on = toggleSound()
  ui.sound.textContent = on ? '🔊' : '🔇'
  ui.sound.setAttribute('aria-pressed', String(on))
})
window.addEventListener('blur', pause)
document.addEventListener('visibilitychange', () => { if (document.hidden) pause() })
window.addEventListener('resize', resize)

// 只读观测接口：供若境体验官读取真实状态，不修改任何数据。
window.__ruojingInspect = () => ({
  phase: game.phase,
  level: game.level,
  wave: game.wave,
  levels: levelCount,
  score: game.score,
  lives: game.lives,
  combo: game.combo,
  bestCombo: game.bestCombo,
  upgrades: { ...game.upgrades },
  trial: TRIAL,
  bricks: game.bricks.length,
  boss: (() => {
    const boss = game.bricks.find((brick) => brick.boss)
    return boss ? { hp: boss.hp, maxHp: boss.maxHp } : null
  })(),
  arena: { left: game.view.left, right: game.view.right },
  paddle: { x: Math.round(game.paddle.x), y: game.paddle.y, width: game.paddle.w },
  ball: { x: Math.round(game.ball.x), y: Math.round(game.ball.y), stuck: game.ball.stuck,
    radius: game.ball.r, vx: game.ball.vx, vy: game.ball.vy, speed: Math.round(Math.hypot(game.ball.vx, game.ball.vy)) },
  targets: game.bricks.map(({ x, y, w, h }) => ({ x, y, w, h })),
})

window.__ruojingSelfTests = () => [
  { name: '生命值在范围内', passed: game.lives >= 0 && game.lives <= 3 },
  { name: '在场普通砖块耐久有效', passed: game.bricks.filter(b => !b.boss).every(b => b.hp >= 1 && b.hp <= 3) },
  { name: 'Boss 耐久在有效范围内', passed: game.bricks.filter(b => b.boss).every(b => b.hp >= 1 && b.hp <= b.maxHp) },
  { name: '每个完成的波次只能选一项强化', passed: Object.values(game.upgrades).reduce((sum, value) => sum + value, 0) ===
    (WAVES_PER_LEVEL - 1) * (game.level - 1) + game.wave - 1 },
  { name: '通关时已清除砖块', passed: game.phase !== 'won' || game.bricks.length === 0 },
]

ui.upgradeChoices.addEventListener('click', (event) => {
  const button = event.target.closest('[data-upgrade]')
  if (button) chooseUpgrade(button.dataset.upgrade)
})

if (TRIAL) ui.message.textContent += '（试玩版开放第 1 关）'
ui.start.focus({ preventScroll: true })
resize()
requestAnimationFrame(frame)
