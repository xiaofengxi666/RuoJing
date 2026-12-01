import { TRIAL } from './config.js'
import { beep, toggleSound, unlockAudio } from './audio.js'
import { ANIMALS, createState, DANGER_TICKS, DROP_Y, HEIGHT, LEVELS, LINE_Y, step, TICK_RATE, toolLimits,
  WIDTH } from './rules.js'

const BEST_KEY = 'ruojing.merge-drop.best'
const STEP_MS = 1000 / TICK_RATE
// 试玩版只开放前两关。
const LEVEL_COUNT = TRIAL ? 2 : LEVELS.length
const COLORS = ['#ffd6e0', '#ffe5a8', '#fff1c1', '#ffd8a8', '#e8d5b0', '#ffb98a', '#ffc4d6', '#e6e6e6', '#ffd27a', '#ffe08a', '#cfd8e8']
const $ = (id) => document.getElementById(id)
const ui = {
  canvas: $('box'), score: $('score'), next: $('next'), swap: $('swap'), swapCount: $('swapCount'), pause: $('pause'),
  sound: $('sound'), ladder: $('ladder'), combo: $('combo'), status: $('status'), overlay: $('overlay'), kicker: $('kicker'),
  title: $('title'), message: $('message'), result: $('result'), resultScore: $('resultScore'), resultTier: $('resultTier'),
  resultBest: $('resultBest'), start: $('start'), share: $('share'), restart: $('restart'),
  levelName: $('levelName'), dropsLeft: $('dropsLeft'),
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
let pops = []
let pointerActive = false
let shownTier = -1
let shownLevel = 0

const sprites = new Map()
function sprite(tier) {
  if (!sprites.has(tier)) {
    const r = ANIMALS[tier].r
    const ratio = 2
    const canvas = document.createElement('canvas')
    canvas.width = canvas.height = Math.ceil(r * 2 * ratio)
    const g = canvas.getContext('2d')
    g.scale(ratio, ratio)
    const gradient = g.createRadialGradient(r * 0.7, r * 0.6, r * 0.2, r, r, r)
    gradient.addColorStop(0, '#ffffff')
    gradient.addColorStop(1, COLORS[tier])
    g.fillStyle = gradient
    g.beginPath()
    g.arc(r, r, r - 1, 0, Math.PI * 2)
    g.fill()
    g.lineWidth = 2
    g.strokeStyle = 'rgba(120, 70, 30, .35)'
    g.stroke()
    g.textAlign = 'center'
    g.textBaseline = 'middle'
    g.font = `${Math.round(r * 1.3)}px "Apple Color Emoji", "Segoe UI Emoji", "Noto Color Emoji", sans-serif`
    g.fillText(ANIMALS[tier].icon, r, r + r * 0.08)
    sprites.set(tier, canvas)
  }
  return sprites.get(tier)
}

function say(text) {
  ui.status.textContent = text
}

function buildLadder() {
  const config = LEVELS[game.level - 1]
  ui.levelName.textContent = `第 ${config.level} 关 · ${config.title}`
  ui.ladder.replaceChildren(...ANIMALS.slice(0, game.target + 1).map((animal, tier) => {
    const item = document.createElement('li')
    item.textContent = animal.icon
    item.title = animal.name
    item.dataset.tier = String(tier)
    if (tier === game.target) item.classList.add('goal-tier')
    return item
  }))
  shownLevel = game.level
  shownTier = -1
}

function renderHud() {
  if (shownLevel !== game.level) buildLadder()
  ui.score.textContent = String(game.score)
  ui.dropsLeft.textContent = game.dropsLeft < 0 ? '投放不限' : `剩 ${game.dropsLeft} 次`
  ui.dropsLeft.classList.toggle('low', game.dropsLeft >= 0 && game.dropsLeft <= 5)
  ui.next.textContent = ANIMALS[game.queued].icon
  const left = toolLimits().swap - game.used.swap
  ui.swapCount.textContent = String(left)
  ui.swap.disabled = game.phase !== 'playing' || left <= 0
  ui.pause.disabled = !['playing', 'paused'].includes(game.phase)
  ui.pause.textContent = game.phase === 'paused' ? '▶' : 'Ⅱ'
  if (shownTier !== game.maxTier) {
    shownTier = game.maxTier
    for (const item of ui.ladder.children) item.classList.toggle('reached', Number(item.dataset.tier) <= game.maxTier)
  }
}

function toBox(clientX) {
  const rect = ui.canvas.getBoundingClientRect()
  return ((clientX - rect.left) / rect.width) * WIDTH
}

function render() {
  ctx.clearRect(0, 0, WIDTH, HEIGHT)
  const danger = game.danger > 0
  ctx.fillStyle = danger ? 'rgba(255, 60, 60, .12)' : 'rgba(255, 255, 255, .0)'
  ctx.fillRect(0, 0, WIDTH, LINE_Y)
  ctx.setLineDash([10, 8])
  ctx.lineWidth = 3
  ctx.strokeStyle = danger && Math.floor(game.tick / 6) % 2 ? '#ff3b3b' : 'rgba(255, 90, 90, .55)'
  ctx.beginPath()
  ctx.moveTo(0, LINE_Y)
  ctx.lineTo(WIDTH, LINE_Y)
  ctx.stroke()
  ctx.setLineDash([])

  if (game.phase === 'playing' || game.phase === 'paused') {
    const r = ANIMALS[game.current].r
    ctx.strokeStyle = 'rgba(255, 255, 255, .6)'
    ctx.lineWidth = 2
    ctx.setLineDash([4, 6])
    ctx.beginPath()
    ctx.moveTo(game.aim, DROP_Y + r)
    ctx.lineTo(game.aim, HEIGHT)
    ctx.stroke()
    ctx.setLineDash([])
    ctx.globalAlpha = game.cooldown > 0 ? 0.45 : 1
    ctx.drawImage(sprite(game.current), game.aim - r, DROP_Y - r, r * 2, r * 2)
    ctx.globalAlpha = 1
  }

  for (const ball of game.balls) {
    const r = ANIMALS[ball.t].r
    const grow = ball.age < 6 ? 0.75 + ball.age * 0.05 : 1
    ctx.drawImage(sprite(ball.t), ball.x - r * grow, ball.y - r * grow, r * 2 * grow, r * 2 * grow)
  }

  pops = pops.filter((pop) => {
    pop.life -= 1
    const progress = 1 - pop.life / 18
    ctx.globalAlpha = Math.max(0, 1 - progress)
    ctx.strokeStyle = '#ffffff'
    ctx.lineWidth = 4
    ctx.beginPath()
    ctx.arc(pop.x, pop.y, pop.r * (0.8 + progress * 0.8), 0, Math.PI * 2)
    ctx.stroke()
    ctx.globalAlpha = 1
    return pop.life > 0
  })

  if (danger) {
    const left = Math.ceil((DANGER_TICKS - game.danger) / TICK_RATE)
    ctx.fillStyle = '#ff3b3b'
    ctx.font = '800 22px system-ui, sans-serif'
    ctx.textAlign = 'center'
    ctx.fillText(`快溢出了！${left}`, WIDTH / 2, LINE_Y - 12)
  }
}

function flashCombo(text) {
  ui.combo.textContent = text
  ui.combo.className = 'combo'
  void ui.combo.offsetWidth
  ui.combo.classList.add('show')
}

function handleEvents(before) {
  for (const event of game.events) {
    if (event.type === 'merge') {
      pops.push({ x: event.x, y: event.y, r: ANIMALS[event.tier].r, life: 18 })
      beep(330 + event.tier * 70, 0.12, 'triangle', 0.07)
      if (event.combo >= 3) flashCombo(`${event.combo} 连合成！`)
      if (event.tier > before.maxTier) say(`合成了${ANIMALS[event.tier].name}！`)
      if (event.tier > before.maxTier && event.tier >= 5) flashCombo(`新萌兽：${ANIMALS[event.tier].name} ${ANIMALS[event.tier].icon}`)
    } else if (event.type === 'drop') {
      beep(520, 0.04, 'square', 0.025)
    }
  }
  if (game.phase !== before.phase) onPhase()
}

function advance() {
  const before = game
  game = step(game, 'tick')
  if (game !== before) handleEvents(before)
}

function act(action) {
  if (game.phase !== 'playing') return
  const before = game
  game = step(game, action)
  if (game !== before) handleEvents(before)
}

function onPhase() {
  if (game.phase !== 'won' && game.phase !== 'lost') return
  if (game.score > best) {
    best = game.score
    try { window.localStorage.setItem(BEST_KEY, String(best)) } catch { /* 存储不可用时只保留本局成绩 */ }
  }
  ui.resultScore.textContent = String(game.score)
  ui.resultTier.textContent = ANIMALS[game.maxTier].icon
  ui.resultBest.textContent = String(best)
  const target = ANIMALS[game.target].name
  if (game.phase === 'won' && game.level < LEVEL_COUNT) {
    beep(880, 0.35, 'triangle', 0.08)
    overlayAction = 'next'
    const next = LEVELS[game.level]
    showOverlay(`第 ${game.level} 关通关`, `合出${target}啦！`,
      `下一关「${next.title}」：目标${ANIMALS[next.target].name}${next.drops ? `，限 ${next.drops} 次投放` : '，投放不限，只要别溢出'}。`, '下一关', true)
  } else if (game.phase === 'won') {
    beep(1046, 0.45, 'triangle', 0.08)
    overlayAction = 'restart'
    showOverlay(TRIAL ? '试玩通关' : '全部通关！', `你合成了${target}`, TRIAL
      ? '完整版第三关「地狱」要合到狮子，投放不限但箱子更挤。'
      : `三关全过，总分 ${game.score}。还能刷新纪录吗？`, '再来一局', true)
  } else {
    beep(150, 0.5, 'sawtooth', 0.07)
    overlayAction = 'retry'
    const reason = game.reason === 'drops' ? '投放次数用完了' : '萌兽溢出来了'
    showOverlay(reason, `差一点合出${target}`, game.reason === 'drops'
      ? '同类萌兽尽量丢在一起，连锁合体最省次数。'
      : '小动物尽量往边上丢，给大的留出合体空间。', '重玩本关', true)
  }
  // 过关或失败后都能直接从第一关重来；第一关失败时“重玩本关”已经是重来。
  ui.restart.hidden = game.phase === 'lost' && game.level <= 1
}

let overlayAction = 'start'
function showOverlay(kicker, title, message, button, result) {
  ui.kicker.textContent = kicker
  ui.title.textContent = title
  ui.message.textContent = message
  ui.start.textContent = button
  ui.result.hidden = !result
  ui.share.hidden = !result
  ui.restart.hidden = true
  ui.overlay.hidden = false
  ui.start.focus({ preventScroll: true })
}

function begin(next, text) {
  game = next
  pops = []
  accumulator = 0
  lastFrame = performance.now()
  ui.overlay.hidden = true
  say(text)
}

function levelText() {
  return `第 ${game.level} 关，合出${ANIMALS[game.target].name}就过关。`
}

function startGame() {
  unlockAudio()
  if (window.__ruojingSeed === undefined) seed = Math.floor(Math.random() * 4294967296)
  begin(step(createState(seed), { type: 'start', seed }), '')
  say(levelText())
}

function onOverlayButton() {
  if (game.phase === 'paused') return togglePause()
  unlockAudio()
  if (overlayAction === 'next') begin(step(game, 'next'), '')
  else if (overlayAction === 'retry') begin(step(game, 'retry'), '')
  else return startGame()
  say(levelText())
}

function togglePause() {
  if (game.phase === 'paused') {
    game = step(game, 'resume')
    ui.overlay.hidden = true
    lastFrame = performance.now()
  } else if (game.phase === 'playing') {
    game = step(game, 'pause')
    showOverlay('已暂停', '休息一下', '箱子里的萌兽都停住了。', '继续合成', false)
  }
}

function frame(now) {
  const elapsed = Math.min(250, now - lastFrame)
  lastFrame = now
  if (game.phase === 'playing') {
    accumulator += elapsed
    let steps = 0
    while (accumulator >= STEP_MS && steps < 6 && game.phase === 'playing') {
      advance()
      accumulator -= STEP_MS
      steps += 1
    }
    if (steps === 6) accumulator = 0
  } else {
    accumulator = 0
  }
  render()
  renderHud()
  window.requestAnimationFrame(frame)
}

async function share() {
  const text = `我在《萌兽合成乐》合出了${ANIMALS[game.maxTier].name}${ANIMALS[game.maxTier].icon}，得分 ${game.score}，你能合到大象吗？`
  try {
    if (navigator.share) {
      await navigator.share({ title: '萌兽合成乐', text, url: window.location.href })
      return
    }
    await navigator.clipboard.writeText(`${text} ${window.location.href}`)
    say('战绩已复制。')
  } catch (error) {
    if (error?.name !== 'AbortError') say('当前环境无法分享。')
  }
}

// 按下或拖动只瞄准，松手才放下，和手机上的手感一致。
ui.canvas.addEventListener('pointerdown', (event) => {
  if (game.phase !== 'playing') return
  unlockAudio()
  pointerActive = true
  ui.canvas.setPointerCapture?.(event.pointerId)
  act({ type: 'aim', x: toBox(event.clientX) })
})
ui.canvas.addEventListener('pointermove', (event) => {
  if (game.phase === 'playing' && (pointerActive || event.pointerType === 'mouse')) act({ type: 'aim', x: toBox(event.clientX) })
})
ui.canvas.addEventListener('pointerup', (event) => {
  if (!pointerActive) return
  pointerActive = false
  act({ type: 'drop', x: toBox(event.clientX) })
})
ui.canvas.addEventListener('pointercancel', () => { pointerActive = false })
ui.swap.addEventListener('click', () => {
  act('swap')
  say(`换成了${ANIMALS[game.current].name}。`)
})
ui.start.addEventListener('click', onOverlayButton)
ui.restart.addEventListener('click', startGame)
ui.share.addEventListener('click', share)
ui.pause.addEventListener('click', togglePause)
ui.sound.addEventListener('click', () => {
  unlockAudio()
  const on = toggleSound()
  ui.sound.textContent = on ? '🔊' : '🔇'
  ui.sound.setAttribute('aria-pressed', String(on))
  ui.sound.setAttribute('aria-label', on ? '关闭音效' : '开启音效')
})
const held = new Set()
window.addEventListener('keydown', (event) => {
  if (event.code === 'Escape' || event.code === 'KeyP') {
    event.preventDefault()
    togglePause()
  } else if (game.phase !== 'playing') {
    return
  } else if (event.code === 'Space' || event.code === 'ArrowDown') {
    event.preventDefault()
    if (!event.repeat) act({ type: 'drop' })
  } else if (event.code === 'KeyQ' && !event.repeat) {
    ui.swap.click()
  } else if (['ArrowLeft', 'ArrowRight', 'KeyA', 'KeyD'].includes(event.code)) {
    event.preventDefault()
    held.add(event.code)
  }
})
window.addEventListener('keyup', (event) => held.delete(event.code))
window.addEventListener('blur', () => held.clear())
document.addEventListener('visibilitychange', () => { if (document.hidden && game.phase === 'playing') togglePause() })
// 键盘瞄准每帧移动一小段，按住左右平滑移动。
window.setInterval(() => {
  if (game.phase !== 'playing' || !held.size) return
  const direction = (held.has('ArrowRight') || held.has('KeyD') ? 1 : 0) - (held.has('ArrowLeft') || held.has('KeyA') ? 1 : 0)
  if (direction) act({ type: 'aim', x: game.aim + direction * 9 })
}, 16)

window.__ruojingInspect = () => ({
  phase: game.phase, trial: TRIAL, level: game.level, levels: LEVEL_COUNT, target: game.target, dropsLeft: game.dropsLeft,
  reason: game.reason, score: game.score, drops: game.drops, merges: game.merges,
  balls: game.balls.length, current: game.current, queued: game.queued, aim: game.aim, cooldown: game.cooldown,
  maxTier: game.maxTier, maxAnimal: ANIMALS[game.maxTier].name, combo: game.combo, bestCombo: game.bestCombo,
  danger: game.danger, swaps: toolLimits().swap - game.used.swap, tick: game.tick, best,
})

window.__ruojingSelfTests = () => [
  { name: '萌兽都在箱子里', passed: game.balls.every((ball) => ball.x >= ANIMALS[ball.t].r - 0.5 && ball.x <= WIDTH - ANIMALS[ball.t].r + 0.5 && ball.y <= HEIGHT - ANIMALS[ball.t].r + 0.5) },
  { name: '萌兽等级有效', passed: game.balls.every((ball) => Number.isInteger(ball.t) && ball.t >= 0 && ball.t < ANIMALS.length) },
  { name: '最大等级不超过目标', passed: game.maxTier <= ANIMALS.length - 1 },
  { name: '交换次数不为负', passed: game.used.swap <= toolLimits().swap },
  { name: '溢出计时在范围内', passed: game.danger >= 0 && game.danger <= DANGER_TICKS },
]

buildLadder()
if (TRIAL) ui.message.textContent = '试玩版开放前两关：合出猫咪、再合出熊猫就通关。两只相同的萌兽碰到会合体，堆过红线太久就输了。'
window.requestAnimationFrame(frame)
