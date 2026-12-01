import { TRIAL } from './config.js'
import { beep, toggleSound, unlockAudio } from './audio.js'
import { createState, ENEMIES, FULL_BOSS_AT, stageSeconds, step, TICK_RATE, UPGRADES } from './rules.js'

const BEST_KEY = 'ruojing.swarm-survivor.best'
const STEP_MS = 1000 / TICK_RATE
const UPGRADE = new Map(UPGRADES.map((item) => [item.id, item]))
const $ = (id) => document.getElementById(id)
const ui = {
  canvas: $('arena'), hpFill: $('hpFill'), hpText: $('hpText'), xpFill: $('xpFill'), level: $('level'),
  timer: $('timer'), timerLabel: $('timerLabel'), kills: $('kills'), pause: $('pause'), sound: $('sound'),
  bossBar: $('bossBar'), bossFill: $('bossFill'), banner: $('banner'), hint: $('hint'), status: $('status'),
  levelup: $('levelup'), choices: $('choices'), choiceTimer: $('choiceTimer'),
  overlay: $('overlay'), kicker: $('kicker'), title: $('title'), message: $('message'), result: $('result'),
  resultTime: $('resultTime'), resultKills: $('resultKills'), resultBest: $('resultBest'), start: $('start'), share: $('share'),
}
const ctx = ui.canvas.getContext('2d')

function readBest() {
  try {
    const value = Number(window.localStorage.getItem(BEST_KEY))
    return Number.isInteger(value) && value > 0 ? value : 0
  } catch {
    return 0
  }
}

let best = readBest()
let seed = window.__ruojingSeed ?? Math.floor(Math.random() * 4294967296)
let game = createState(seed)
let accumulator = 0
let lastFrame = performance.now()
let shake = 0
let particles = []
let floaters = []
let previousEnemies = new Map()
let choiceKey = ''
const keys = new Set()
const drag = { active: false, id: null, ox: 0, oy: 0, x: 0, y: 0 }

// 表情符号先画进离屏画布，一百多只怪同屏时也只做贴图。
const sprites = new Map()
function sprite(glyph, size) {
  const key = `${glyph}:${size}`
  if (!sprites.has(key)) {
    const canvas = document.createElement('canvas')
    canvas.width = canvas.height = Math.ceil(size * 1.3)
    const g = canvas.getContext('2d')
    g.textAlign = 'center'
    g.textBaseline = 'middle'
    g.font = `${size}px "Apple Color Emoji", "Segoe UI Emoji", "Noto Color Emoji", sans-serif`
    g.fillText(glyph, canvas.width / 2, canvas.height / 2 + size * 0.06)
    sprites.set(key, canvas)
  }
  return sprites.get(key)
}
const LOOK = { slime: '👻', bat: '🦇', brute: '👹', elite: '👺', boss: '🎃' }

function resize() {
  const ratio = Math.min(window.devicePixelRatio || 1, 2)
  ui.canvas.width = Math.round(window.innerWidth * ratio)
  ui.canvas.height = Math.round(window.innerHeight * ratio)
  ui.canvas.style.width = `${window.innerWidth}px`
  ui.canvas.style.height = `${window.innerHeight}px`
}

function zoom() {
  const ratio = Math.min(window.devicePixelRatio || 1, 2)
  // 竖屏手机也至少看清左右各 280 个单位，怪物出现前就能看到它们逼近。
  const shortSide = Math.min(window.innerWidth, window.innerHeight)
  return Math.max(0.55, Math.min(1.4, shortSide / 560)) * ratio
}

function say(text) {
  ui.status.textContent = text
}

function clock(seconds) {
  const value = Math.max(0, seconds)
  return `${Math.floor(value / 60)}:${String(value % 60).padStart(2, '0')}`
}

function flashBanner(text, tone) {
  ui.banner.textContent = text
  ui.banner.className = `banner ${tone}`
  void ui.banner.offsetWidth
  ui.banner.classList.add('show')
}

function inputVector() {
  let dx = 0
  let dy = 0
  if (keys.has('ArrowLeft') || keys.has('KeyA')) dx -= 1
  if (keys.has('ArrowRight') || keys.has('KeyD')) dx += 1
  if (keys.has('ArrowUp') || keys.has('KeyW')) dy -= 1
  if (keys.has('ArrowDown') || keys.has('KeyS')) dy += 1
  if (drag.active) {
    const vx = drag.x - drag.ox
    const vy = drag.y - drag.oy
    const length = Math.hypot(vx, vy)
    if (length > 6) {
      const power = Math.min(1, length / 36)
      dx = (vx / length) * power
      dy = (vy / length) * power
    }
  }
  return { dx: Math.round(dx * 100) / 100, dy: Math.round(dy * 100) / 100 }
}

function advance() {
  const before = game
  game = step(game, { type: 'tick', ...inputVector() })
  if (game === before) return
  const current = new Map(game.enemies.map((enemy) => [enemy.id, enemy]))
  for (const [id, enemy] of previousEnemies) {
    if (!current.has(id) && game.phase !== 'menu') burst(enemy)
  }
  previousEnemies = current
  for (const event of game.events) {
    if (event.type === 'hurt') {
      shake = 9
      beep(150, 0.08, 'sawtooth', 0.05)
    } else if (event.type === 'horde') {
      flashBanner(`第 ${event.wave} 波尸潮来袭！`, 'horde')
      beep(220, 0.35, 'sawtooth', 0.06)
      say('尸潮来袭，快拉开距离。')
    } else if (event.type === 'boss') {
      flashBanner('大魔王 · 南瓜骑士 出现了！', 'boss')
      beep(110, 0.6, 'square', 0.07)
      say('大魔王出现。')
    }
  }
  if (before.phase !== game.phase) onPhase(before.phase)
}

function burst(enemy) {
  const big = enemy.kind === 'boss' || enemy.kind === 'elite'
  const count = big ? 26 : 6
  for (let index = 0; index < count; index += 1) {
    const angle = (index / count) * Math.PI * 2
    const speed = (big ? 6 : 3) * (0.6 + ((index * 37) % 10) / 15)
    particles.push({ x: enemy.x, y: enemy.y, vx: Math.cos(angle) * speed, vy: Math.sin(angle) * speed, life: big ? 34 : 16,
      color: big ? '#ffd23f' : enemy.kind === 'bat' ? '#b48cff' : enemy.kind === 'brute' ? '#ff6b6b' : '#7ee081' })
  }
  if (particles.length > 400) particles = particles.slice(-400)
  if (big) floaters.push({ x: enemy.x, y: enemy.y - 30, text: enemy.kind === 'boss' ? '+5000' : '+300', life: 50 })
  if (enemy.kind !== 'slime' || (game.kills % 4) === 0) beep(enemy.kind === 'boss' ? 880 : 520, 0.05, 'triangle', 0.025)
}

function onPhase(previous) {
  if (game.phase === 'levelup') {
    beep(784, 0.14, 'triangle', 0.07)
    keys.clear()
    drag.active = false
  } else if (game.phase === 'won' || game.phase === 'lost') {
    const seconds = stageSeconds(game)
    if (game.kills > best) {
      best = game.kills
      try { window.localStorage.setItem(BEST_KEY, String(best)) } catch { /* 存储不可用时只保留本局成绩 */ }
    }
    ui.resultTime.textContent = clock(seconds)
    ui.resultKills.textContent = String(game.kills)
    ui.resultBest.textContent = String(best)
    if (game.phase === 'won') {
      beep(1046, 0.4, 'triangle', 0.08)
      showOverlay(TRIAL ? '试玩通关' : '魔王已击败', TRIAL ? '你撑过了 60 秒！' : '割草之王就是你',
        TRIAL ? `击杀 ${game.kills} 只怪物。完整版有三波尸潮和南瓜骑士魔王战。` : `用时 ${clock(seconds)}，得分 ${game.score}。`,
        '再来一局', true)
    } else {
      beep(130, 0.5, 'sawtooth', 0.07)
      showOverlay(`存活 ${clock(seconds)}`, '小猫倒下了', game.bossSpawned ? '魔王战就差一口气，换一套强化再试试。'
        : '别站桩！绕圈走位把怪拉成一串，再回头收割。', '再来一局', true)
    }
  } else if (previous === 'levelup') {
    say(`已强化：${UPGRADE.get(game.events.find((event) => event.type === 'upgrade')?.id)?.name ?? ''}`)
  }
}

function showOverlay(kicker, title, message, button, result) {
  ui.kicker.textContent = kicker
  ui.title.textContent = title
  ui.message.textContent = message
  ui.start.textContent = button
  ui.result.hidden = !result
  ui.share.hidden = !result
  ui.overlay.hidden = false
  ui.start.focus({ preventScroll: true })
}

function startGame() {
  unlockAudio()
  if (window.__ruojingSeed === undefined) seed = Math.floor(Math.random() * 4294967296)
  game = step(createState(seed), { type: 'start', seed, trial: TRIAL })
  previousEnemies = new Map()
  particles = []
  floaters = []
  accumulator = 0
  lastFrame = performance.now()
  ui.overlay.hidden = true
  ui.hint.classList.remove('gone')
  window.setTimeout(() => ui.hint.classList.add('gone'), 3500)
  say('开始。拖动或用方向键走位，攻击会自动进行。')
}

function togglePause() {
  if (game.phase === 'paused') {
    game = step(game, 'resume')
    ui.overlay.hidden = true
    lastFrame = performance.now()
  } else if (['playing', 'levelup'].includes(game.phase)) {
    game = step(game, 'pause')
    showOverlay('已暂停', '休息一下', '战场已经冻结，随时回来。', '继续战斗', false)
  }
}

function choose(index) {
  if (game.phase !== 'levelup') return
  const before = game.phase
  game = step(game, { type: 'choose', index })
  beep(988, 0.1, 'triangle', 0.06)
  onPhase(before)
}

function renderChoices() {
  const open = game.phase === 'levelup'
  ui.levelup.hidden = !open
  if (!open) {
    choiceKey = ''
    return
  }
  ui.choiceTimer.textContent = String(Math.ceil(game.choiceTimer / TICK_RATE))
  const key = `${game.level}:${game.choices.join(',')}`
  if (key === choiceKey) return
  choiceKey = key
  ui.choices.replaceChildren(...game.choices.map((id, index) => {
    const item = UPGRADE.get(id)
    const rank = game.ranks[id]
    const button = document.createElement('button')
    button.type = 'button'
    button.className = 'choice'
    button.dataset.index = String(index)
    button.innerHTML = '<span class="choice-icon" aria-hidden="true"></span><span class="choice-body"><strong></strong><small></small></span><em></em>'
    button.querySelector('.choice-icon').textContent = item.icon
    button.querySelector('strong').textContent = item.name
    button.querySelector('small').textContent = item.text
    button.querySelector('em').textContent = id === 'heal' ? '' : rank ? `Lv.${rank} → ${rank + 1}` : '新'
    button.setAttribute('aria-label', `${index + 1}. ${item.name}：${item.text}`)
    return button
  }))
  ui.choices.querySelector('button')?.focus({ preventScroll: true })
}

function renderHud() {
  const player = game.player
  ui.hpFill.style.width = `${(player.hp / player.maxHp) * 100}%`
  ui.hpText.textContent = String(Math.ceil(player.hp))
  ui.xpFill.style.width = `${Math.min(100, (game.xp / game.xpNeed) * 100)}%`
  ui.level.textContent = String(game.level)
  ui.kills.textContent = String(game.kills)
  const seconds = stageSeconds(game)
  if (TRIAL) {
    ui.timerLabel.textContent = '坚持'
    ui.timer.textContent = clock(game.goal / TICK_RATE - seconds)
  } else if (!game.bossSpawned) {
    ui.timerLabel.textContent = '魔王倒计时'
    ui.timer.textContent = clock(FULL_BOSS_AT / TICK_RATE - seconds)
  } else {
    ui.timerLabel.textContent = '击败魔王'
    ui.timer.textContent = clock(seconds)
  }
  ui.bossBar.hidden = !game.bossHp
  if (game.bossHp) ui.bossFill.style.width = `${(game.bossHp / game.bossMax) * 100}%`
  ui.pause.textContent = game.phase === 'paused' ? '▶' : 'Ⅱ'
  ui.pause.disabled = !['playing', 'levelup', 'paused'].includes(game.phase)
  document.body.classList.toggle('low-hp', player.hp > 0 && player.hp / player.maxHp < 0.3)
}

function drawGround(scale, cx, cy) {
  const { width, height } = ui.canvas
  ctx.fillStyle = '#3f7d4a'
  ctx.fillRect(0, 0, width, height)
  const tile = 80
  const left = cx - width / 2 / scale
  const top = cy - height / 2 / scale
  const startX = Math.floor(left / tile) * tile
  const startY = Math.floor(top / tile) * tile
  for (let x = startX; x < left + width / scale + tile; x += tile) {
    for (let y = startY; y < top + height / scale + tile; y += tile) {
      const hash = (Math.imul(x / tile | 0, 73856093) ^ Math.imul(y / tile | 0, 19349663)) >>> 0
      ctx.fillStyle = (hash & 1) ? '#448a50' : '#3b7646'
      ctx.fillRect((x - left) * scale, (y - top) * scale, tile * scale + 1, tile * scale + 1)
      if (hash % 7 === 0) {
        ctx.drawImage(sprite(hash % 3 ? '🌼' : '🍀', 22), (x - left + (hash % 50)) * scale, (y - top + (hash % 37)) * scale,
          22 * scale, 22 * scale)
      }
    }
  }
}

function render() {
  const { width, height } = ui.canvas
  const scale = zoom()
  const player = game.player
  const offset = shake > 0 ? Math.sin(performance.now() / 18) * shake : 0
  const cx = player.x + offset
  const cy = player.y
  const toX = (x) => (x - cx) * scale + width / 2
  const toY = (y) => (y - cy) * scale + height / 2
  drawGround(scale, cx, cy)

  for (const gem of game.gems) {
    const size = (gem.v > 3 ? 9 : 6) * scale
    ctx.fillStyle = gem.v > 3 ? '#ff7bd5' : '#5ef2ff'
    ctx.beginPath()
    ctx.moveTo(toX(gem.x), toY(gem.y) - size)
    ctx.lineTo(toX(gem.x) + size * 0.7, toY(gem.y))
    ctx.lineTo(toX(gem.x), toY(gem.y) + size)
    ctx.lineTo(toX(gem.x) - size * 0.7, toY(gem.y))
    ctx.fill()
  }

  for (const enemy of game.enemies) {
    const size = enemy.r * 2.3
    const image = sprite(LOOK[enemy.kind], Math.round(size))
    const drawn = (image.width / 1.3) * scale * 1.3
    ctx.globalAlpha = enemy.flash ? 0.55 : 1
    ctx.drawImage(image, toX(enemy.x) - drawn / 2, toY(enemy.y) - drawn / 2, drawn, drawn)
    ctx.globalAlpha = 1
    if (enemy.kind === 'elite' || enemy.kind === 'brute') {
      ctx.fillStyle = 'rgba(0,0,0,.45)'
      ctx.fillRect(toX(enemy.x) - 20 * scale, toY(enemy.y) - enemy.r * scale - 10 * scale, 40 * scale, 5 * scale)
      ctx.fillStyle = '#ff5d5d'
      ctx.fillRect(toX(enemy.x) - 20 * scale, toY(enemy.y) - enemy.r * scale - 10 * scale, 40 * scale * (enemy.hp / enemy.max), 5 * scale)
    }
  }

  ctx.fillStyle = '#ffb347'
  for (const bullet of game.bullets) {
    ctx.beginPath()
    ctx.arc(toX(bullet.x), toY(bullet.y), 6 * scale, 0, Math.PI * 2)
    ctx.fill()
  }

  const orbitCount = game.ranks.orbit
  for (let index = 0; index < orbitCount; index += 1) {
    const angle = game.orbitAngle + (index / orbitCount) * Math.PI * 2
    const image = sprite('🐟', 34)
    const drawn = 34 * scale
    ctx.drawImage(image, toX(player.x + Math.cos(angle) * 78) - drawn / 2, toY(player.y + Math.sin(angle) * 78) - drawn / 2, drawn, drawn)
  }

  const blink = player.invuln > 0 && Math.floor(player.invuln / 3) % 2 === 0
  if (!blink) {
    const image = sprite('🐱', 44)
    const drawn = 52 * scale
    ctx.drawImage(image, width / 2 - offset * scale - drawn / 2, height / 2 - drawn / 2, drawn, drawn)
  }

  particles = particles.filter((particle) => {
    particle.x += particle.vx
    particle.y += particle.vy
    particle.vx *= 0.9
    particle.vy *= 0.9
    particle.life -= 1
    ctx.globalAlpha = Math.max(0, particle.life / 30)
    ctx.fillStyle = particle.color
    ctx.fillRect(toX(particle.x) - 3 * scale, toY(particle.y) - 3 * scale, 6 * scale, 6 * scale)
    return particle.life > 0
  })
  ctx.globalAlpha = 1
  ctx.font = `800 ${Math.round(26 * scale)}px system-ui, sans-serif`
  ctx.textAlign = 'center'
  floaters = floaters.filter((item) => {
    item.y -= 1.2
    item.life -= 1
    ctx.globalAlpha = Math.min(1, item.life / 20)
    ctx.fillStyle = '#ffd23f'
    ctx.fillText(item.text, toX(item.x), toY(item.y))
    return item.life > 0
  })
  ctx.globalAlpha = 1

  if (drag.active) {
    const ratio = Math.min(window.devicePixelRatio || 1, 2)
    ctx.strokeStyle = 'rgba(255,255,255,.45)'
    ctx.lineWidth = 3 * ratio
    ctx.beginPath()
    ctx.arc(drag.ox * ratio, drag.oy * ratio, 40 * ratio, 0, Math.PI * 2)
    ctx.stroke()
    const vx = drag.x - drag.ox
    const vy = drag.y - drag.oy
    const length = Math.min(40, Math.hypot(vx, vy)) / (Math.hypot(vx, vy) || 1)
    ctx.fillStyle = 'rgba(255,255,255,.6)'
    ctx.beginPath()
    ctx.arc((drag.ox + vx * length) * ratio, (drag.oy + vy * length) * ratio, 16 * ratio, 0, Math.PI * 2)
    ctx.fill()
  }
  if (shake > 0) shake -= 1
}

function frame(now) {
  const elapsed = Math.min(250, now - lastFrame)
  lastFrame = now
  if (['playing', 'levelup'].includes(game.phase)) {
    accumulator += elapsed
    let steps = 0
    while (accumulator >= STEP_MS && steps < 6) {
      advance()
      accumulator -= STEP_MS
      steps += 1
      if (!['playing', 'levelup'].includes(game.phase)) break
    }
    if (steps === 6) accumulator = 0
  } else {
    accumulator = 0
  }
  render()
  renderHud()
  renderChoices()
  window.requestAnimationFrame(frame)
}

async function share() {
  const text = `我在《萌爪割草王》一局清掉了 ${game.kills} 只怪，存活 ${clock(stageSeconds(game))}，来比比？`
  try {
    if (navigator.share) {
      await navigator.share({ title: '萌爪割草王', text, url: window.location.href })
      return
    }
    await navigator.clipboard.writeText(`${text} ${window.location.href}`)
    say('战绩已复制。')
  } catch (error) {
    if (error?.name !== 'AbortError') say('当前环境无法分享。')
  }
}

ui.canvas.addEventListener('pointerdown', (event) => {
  if (game.phase !== 'playing') return
  unlockAudio()
  drag.active = true
  drag.id = event.pointerId
  drag.ox = drag.x = event.clientX
  drag.oy = drag.y = event.clientY
  ui.canvas.setPointerCapture?.(event.pointerId)
})
ui.canvas.addEventListener('pointermove', (event) => {
  if (!drag.active || event.pointerId !== drag.id) return
  drag.x = event.clientX
  drag.y = event.clientY
})
for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) {
  ui.canvas.addEventListener(type, (event) => {
    if (event.pointerId === drag.id) drag.active = false
  })
}
ui.choices.addEventListener('click', (event) => {
  const button = event.target.closest('.choice')
  if (button) choose(Number(button.dataset.index))
})
ui.start.addEventListener('click', () => (game.phase === 'paused' ? togglePause() : startGame()))
ui.share.addEventListener('click', share)
ui.pause.addEventListener('click', togglePause)
ui.sound.addEventListener('click', () => {
  unlockAudio()
  const on = toggleSound()
  ui.sound.textContent = on ? '🔊' : '🔇'
  ui.sound.setAttribute('aria-pressed', String(on))
  ui.sound.setAttribute('aria-label', on ? '关闭音效' : '开启音效')
})
window.addEventListener('keydown', (event) => {
  if (game.phase === 'levelup' && ['Digit1', 'Digit2', 'Digit3'].includes(event.code)) {
    event.preventDefault()
    choose(Number(event.code.slice(-1)) - 1)
    return
  }
  if (event.code === 'Escape' || event.code === 'KeyP') {
    event.preventDefault()
    togglePause()
    return
  }
  if (/^(Arrow|Key[WASD]$)/.test(event.code)) {
    event.preventDefault()
    keys.add(event.code)
  }
})
window.addEventListener('keyup', (event) => keys.delete(event.code))
window.addEventListener('blur', () => keys.clear())
window.addEventListener('resize', resize)
document.addEventListener('visibilitychange', () => {
  if (document.hidden && ['playing', 'levelup'].includes(game.phase)) togglePause()
})

window.__ruojingInspect = () => ({
  phase: game.phase, trial: TRIAL, seconds: stageSeconds(game), tick: game.tick,
  hp: Math.ceil(game.player.hp), maxHp: game.player.maxHp, player: { x: game.player.x, y: game.player.y },
  level: game.level, xp: game.xp, xpNeed: game.xpNeed, kills: game.kills, score: game.score,
  enemies: game.enemies.length, choices: game.choices.slice(), ranks: { ...game.ranks },
  hordes: game.hordes, bossSpawned: game.bossSpawned, bossHp: game.bossHp, best,
})

window.__ruojingSelfTests = () => [
  { name: '生命值在有效范围', passed: game.player.hp >= 0 && game.player.hp <= game.player.maxHp },
  { name: '场上怪物数量有上限', passed: game.enemies.length <= 134 },
  { name: '升级时恰好三个选项', passed: game.phase !== 'levelup' || game.choices.length === 3 },
  { name: '强化等级不超过上限', passed: UPGRADES.every((item) => game.ranks[item.id] <= item.max) },
  { name: '怪物种类都有定义', passed: game.enemies.every((enemy) => enemy.kind in ENEMIES) },
]

resize()
if (TRIAL) ui.message.textContent = '试玩版：坚持 60 秒就算赢。拖动走位，攻击全自动，升级时三选一强化。'
window.requestAnimationFrame(frame)
