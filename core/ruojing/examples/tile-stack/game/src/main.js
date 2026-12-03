import { TRIAL } from './config.js'
import { beep, toggleSound, unlockAudio } from './audio.js'
import rulesConfig from './rules.json' with { type: 'json' }
import { BUFFER_LIMIT, createState, isFree, LEVELS, step, SWEETS, toolLimits } from './rules.js'

const levelCount = TRIAL ? 2 : LEVELS.length
const BEST_KEY = 'ruojing.tile-stack.best'
const BOARD_W = 14
const BOARD_H = 15
const SWEET = new Map(SWEETS.map((sweet) => [sweet.kind, sweet]))
const $ = (id) => document.getElementById(id)

const ui = {
  shell: document.querySelector('.shell'), board: $('board'), tray: $('tray'), buffer: $('buffer'),
  level: $('level'), levelTag: $('levelTag'), score: $('score'), remaining: $('remaining'),
  banner: $('banner'), combo: $('combo'), status: $('status'),
  undo: $('undo'), pop: $('pop'), shuffle: $('shuffle'),
  undoCount: $('undoCount'), popCount: $('popCount'), shuffleCount: $('shuffleCount'),
  sound: $('sound'), restart: $('restart'), overlay: $('overlay'), kicker: $('kicker'), title: $('title'),
  message: $('message'), result: $('result'), resultScore: $('resultScore'), resultCombo: $('resultCombo'),
  resultBest: $('resultBest'), start: $('start'), retry: $('retry'), share: $('share'),
}

function readBest() {
  try {
    const value = Number(window.localStorage.getItem(BEST_KEY))
    return Number.isInteger(value) && value > 0 ? value : 0
  } catch {
    return 0
  }
}

let bestLevel = readBest()
let seed = window.__ruojingSeed ?? Math.floor(Math.random() * 4294967296)
let game = createState(seed, rulesConfig)
let tileButtons = new Map()
let dealKey = ''

function say(text) {
  ui.status.textContent = text
}

function tileButton(tile) {
  const button = document.createElement('button')
  button.type = 'button'
  button.className = 'tile'
  button.dataset.id = tile.id
  const face = document.createElement('span')
  face.className = 'face'
  face.setAttribute('aria-hidden', 'true')
  button.append(face)
  return button
}

let bounds = { x: 0, y: 0, w: BOARD_W, h: BOARD_H }

// 每关只取实际用到的格子范围，第一关的小牌堆也能铺满舞台。
function fitBoard() {
  const xs = game.tiles.map((tile) => tile.x)
  const ys = game.tiles.map((tile) => tile.y)
  const x = Math.min(...xs)
  const y = Math.min(...ys)
  bounds = { x, y, w: Math.max(...xs) + 2 - x, h: Math.max(...ys) + 2 - y }
  ui.board.style.setProperty('--bw', String(bounds.w))
  ui.board.style.setProperty('--bh', String(bounds.h))
}

function placeOnBoard(button, tile) {
  const shift = tile.pile ? Math.min(tile.depth, 10) : 0
  button.style.left = `${((tile.x - bounds.x) / bounds.w) * 100}%`
  button.style.top = `${((tile.y - bounds.y) / bounds.h) * 100}%`
  button.style.width = `${(2 / bounds.w) * 100}%`
  button.style.height = `${(2 / bounds.h) * 100}%`
  button.style.zIndex = String(tile.layer * 4 + 1)
  button.style.setProperty('--shift', String(shift))
}

function renderBoard() {
  const key = `${game.level}:${game.solution.join(',')}`
  if (key !== dealKey) {
    dealKey = key
    fitBoard()
    tileButtons = new Map(game.tiles.map((tile) => [tile.id, tileButton(tile)]))
    ui.board.replaceChildren(...tileButtons.values())
  }
  for (const tile of game.tiles) {
    const button = tileButtons.get(tile.id)
    const sweet = SWEET.get(tile.kind)
    const free = isFree(game, tile)
    const onBoard = tile.place === 'board'
    button.hidden = !onBoard
    if (!onBoard) continue
    placeOnBoard(button, tile)
    button.firstChild.textContent = sweet.icon
    button.dataset.kind = tile.kind
    button.classList.toggle('covered', !free)
    button.disabled = game.phase !== 'playing' || !free
    button.setAttribute('aria-label', free ? sweet.name : `${sweet.name}，被压住`)
  }
}

function renderTray() {
  const { slotLimit } = game
  const slots = []
  for (let index = 0; index < slotLimit; index += 1) {
    const slot = document.createElement('div')
    slot.className = 'slot'
    slot.setAttribute('role', 'listitem')
    const tile = game.tiles.find((candidate) => candidate.id === game.tray[index])
    if (tile) {
      slot.textContent = SWEET.get(tile.kind).icon
      slot.classList.add('filled')
      slot.setAttribute('aria-label', SWEET.get(tile.kind).name)
    } else {
      slot.setAttribute('aria-label', '空格')
    }
    if (index >= slotLimit - 2) slot.classList.add('danger-slot')
    slots.push(slot)
  }
  ui.tray.style.setProperty('--slot-limit', slotLimit)
  ui.tray.setAttribute('aria-label', `卡槽，满 ${slotLimit} 张失败`)
  ui.tray.replaceChildren(...slots)
  ui.tray.classList.toggle('warning', game.tray.length >= slotLimit - 2)

  const parked = game.buffer.map((id) => {
    const tile = game.tiles.find((candidate) => candidate.id === id)
    const button = document.createElement('button')
    button.type = 'button'
    button.className = 'parked'
    button.dataset.id = id
    button.textContent = SWEET.get(tile.kind).icon
    button.disabled = game.phase !== 'playing'
    button.setAttribute('aria-label', `移出区的${SWEET.get(tile.kind).name}`)
    return button
  })
  ui.buffer.replaceChildren(...parked)
  ui.buffer.hidden = !game.buffer.length
}

function renderHud() {
  const config = LEVELS[game.level - 1]
  const limits = toolLimits()
  ui.level.textContent = String(game.level)
  ui.levelTag.textContent = config.tag
  ui.levelTag.dataset.tag = config.tag
  ui.score.textContent = String(game.score)
  ui.remaining.textContent = String(game.tiles.filter((tile) => tile.place !== 'gone').length)
  for (const [button, counter, name] of [[ui.undo, ui.undoCount, 'undo'], [ui.pop, ui.popCount, 'pop'],
    [ui.shuffle, ui.shuffleCount, 'shuffle']]) {
    const left = limits[name] - game.used[name]
    counter.textContent = String(left)
    button.disabled = game.phase !== 'playing' || left <= 0 ||
      (name === 'undo' && !game.lastTake) ||
      (name === 'pop' && (!game.tray.length || game.buffer.length + Math.min(3, game.tray.length) > BUFFER_LIMIT))
  }
}

function render() {
  renderBoard()
  renderTray()
  renderHud()
}

function flash(element, text, className) {
  element.textContent = text
  element.className = className
  void element.offsetWidth
  element.classList.add('show')
}

function showLevelBanner() {
  const config = LEVELS[game.level - 1]
  flash(ui.banner, `第 ${game.level} 关 · ${config.title}`, `banner tag-${game.level}`)
}

function showOverlay({ kicker, title, message, button, result = false, retry = false, share = false }) {
  ui.kicker.textContent = kicker
  ui.title.textContent = title
  ui.message.textContent = message
  ui.start.textContent = button
  ui.result.hidden = !result
  ui.retry.hidden = !retry
  ui.share.hidden = !share
  ui.resultScore.textContent = String(game.score)
  ui.resultCombo.textContent = String(game.bestCombo)
  ui.resultBest.textContent = `第 ${bestLevel} 关`
  ui.overlay.hidden = false
  ui.shell.inert = true
  ui.start.focus({ preventScroll: true })
}

function closeOverlay() {
  ui.overlay.hidden = true
  ui.shell.inert = false
}

function apply(action) {
  const previous = game
  game = step(game, action)
  if (game === previous) return false
  render()
  if (game.lastMatch && game.lastMatch !== previous.lastMatch) {
    const combo = game.lastMatch.combo
    beep(620 + combo * 70, 0.12, 'triangle', 0.07)
    if (combo > 1) flash(ui.combo, `${combo} 连消！`, 'combo-pop')
    ui.tray.classList.remove('pop')
    void ui.tray.offsetWidth
    ui.tray.classList.add('pop')
    say(`三张${SWEET.get(game.lastMatch.kind).name}消除${combo > 1 ? `，${combo} 连消` : ''}。`)
  }
  if (game.phase !== previous.phase) onPhase()
  return true
}

function onPhase() {
  if (game.phase === 'won') {
    beep(988, 0.25, 'triangle', 0.08)
    if (game.level > bestLevel) {
      bestLevel = game.level
      try { window.localStorage.setItem(BEST_KEY, String(bestLevel)) } catch { /* 存储不可用时只保留本次成绩 */ }
    }
    if (game.level < levelCount) {
      const nextConfig = LEVELS[game.level]
      showOverlay({ kicker: `第 ${game.level} 关通过`, title: '漂亮，清台了！',
        message: `下一关「${nextConfig.title}」是${nextConfig.tag}难度，甜品种类和层数都会翻倍。`,
        button: '挑战下一关', result: true })
    } else if (TRIAL) {
      showOverlay({ kicker: '试玩完成', title: '你过了千层蛋糕塔！',
        message: '完整版解锁第 3 关「地狱糖果山」：五层牌堆、两座高牌塔、九十六张甜品。', button: '再玩一次',
        result: true, share: true })
    } else {
      showOverlay({ kicker: '全部通关', title: '地狱糖果山被你清空了', message: `三关全部通过，最终得分 ${game.score}。`,
        button: '再来一轮', result: true, share: true })
    }
  } else if (game.phase === 'lost') {
    beep(196, 0.3, 'sawtooth', 0.06)
    const canRevive = !game.revived
    showOverlay({ kicker: `第 ${game.level} 关 · 卡槽满了`, title: '差一点点！',
      message: canRevive ? '可以把卡槽里的三张甜品移到上方暂存，免费复活一次。' : '这次复活机会已经用掉了。',
      button: canRevive ? '移出三张继续' : '重新挑战本关', result: true, retry: canRevive, share: true })
  }
}

function startGame() {
  unlockAudio()
  if (window.__ruojingSeed === undefined) seed = Math.floor(Math.random() * 4294967296)
  game = step(createState(seed, rulesConfig), { type: 'start', seed })
  closeOverlay()
  render()
  showLevelBanner()
  say('第 1 关开始。点开没有被压住的甜品。')
}

function onPrimary() {
  unlockAudio()
  if (game.phase === 'won' && game.level < levelCount) {
    apply('next')
    closeOverlay()
    showLevelBanner()
    say(`第 ${game.level} 关开始。`)
  } else if (game.phase === 'lost' && !game.revived) {
    apply('revive')
    closeOverlay()
    say('已移出三张，继续加油。')
  } else if (game.phase === 'lost') {
    retryLevel()
  } else {
    startGame()
  }
}

function retryLevel() {
  apply('retry')
  closeOverlay()
  showLevelBanner()
  say(`重新挑战第 ${game.level} 关。`)
}

function pick(id) {
  if (!id || game.phase !== 'playing') return
  if (apply({ type: 'take', id }) && !game.lastMatch) {
    beep(440 + game.tray.length * 30, 0.05, 'square', 0.03)
    say(`卡槽 ${game.tray.length} / ${game.slotLimit}。`)
  }
}

async function share() {
  const text = `我在《甜品叠叠消》闯到第 ${bestLevel || game.level} 关，得分 ${game.score}，你能过第二关吗？`
  try {
    if (navigator.share) {
      await navigator.share({ title: '甜品叠叠消', text, url: window.location.href })
      return
    }
    await navigator.clipboard.writeText(`${text} ${window.location.href}`)
    say('挑战文案已复制。')
  } catch (error) {
    if (error?.name !== 'AbortError') say('当前环境无法分享。')
  }
}

ui.board.addEventListener('click', (event) => pick(event.target.closest('.tile')?.dataset.id))
ui.buffer.addEventListener('click', (event) => pick(event.target.closest('.parked')?.dataset.id))
ui.start.addEventListener('click', onPrimary)
ui.retry.addEventListener('click', retryLevel)
ui.share.addEventListener('click', share)
ui.restart.addEventListener('click', startGame)
ui.undo.addEventListener('click', () => { if (apply('undo')) say('撤回了上一张。') })
ui.pop.addEventListener('click', () => { if (apply('pop')) say('三张甜品移到了暂存区。') })
ui.shuffle.addEventListener('click', () => { if (apply('shuffle')) say('牌堆打乱了。') })
ui.sound.addEventListener('click', () => {
  unlockAudio()
  const on = toggleSound()
  ui.sound.textContent = on ? '🔊' : '🔇'
  ui.sound.setAttribute('aria-pressed', String(on))
  ui.sound.setAttribute('aria-label', on ? '关闭音效' : '开启音效')
})
window.addEventListener('keydown', (event) => {
  if (game.phase !== 'playing' || event.repeat) return
  const button = { KeyZ: ui.undo, KeyX: ui.pop, KeyC: ui.shuffle }[event.code]
  if (button && !button.disabled) {
    event.preventDefault()
    button.click()
  }
})

window.__ruojingInspect = () => {
  const limits = toolLimits()
  return {
    phase: game.phase, level: game.level, levels: levelCount, trial: TRIAL, score: game.score,
    tray: game.tray.length, slotLimit: game.slotLimit, buffer: game.buffer.length, matched: game.matched,
    groups: game.groups, remaining: game.tiles.filter((tile) => tile.place !== 'gone').length,
    free: game.tiles.filter((tile) => tile.place === 'board' && isFree(game, tile)).length,
    moves: game.moves, combo: game.combo, bestCombo: game.bestCombo, revived: game.revived, bestLevel,
    tools: Object.fromEntries(Object.keys(limits).map((name) => [name, limits[name] - game.used[name]])),
  }
}

window.__ruojingSelfTests = () => {
  const counts = new Map()
  game.tiles.forEach((tile) => counts.set(tile.kind, (counts.get(tile.kind) || 0) + 1))
  const trayKinds = new Map()
  game.tray.forEach((id) => {
    const kind = game.tiles.find((tile) => tile.id === id).kind
    trayKinds.set(kind, (trayKinds.get(kind) || 0) + 1)
  })
  return [
    { name: '卡槽不超过配置容量', passed: game.tray.length <= game.slotLimit },
    { name: '每种甜品是三的倍数', passed: [...counts.values()].every((count) => count % 3 === 0) },
    { name: '卡槽里没有未消除的三连', passed: [...trayKinds.values()].every((count) => count < 3) },
    { name: '消除组数与离场牌一致', passed: game.matched * 3 === game.tiles.filter((tile) => tile.place === 'gone').length },
    { name: '暂存区不超过上限', passed: game.buffer.length <= BUFFER_LIMIT },
  ]
}

render()
const hint = `点开最上层的甜品，三张同款消除，卡槽满 ${game.slotLimit} 张失败。`
ui.message.textContent = TRIAL ? `试玩版开放前两关。${hint}` : hint
