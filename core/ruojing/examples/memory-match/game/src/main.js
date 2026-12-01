import { TRIAL } from './config.js'
import { beep, toggleSound, unlockAudio } from './audio.js'
import { actionLimits, createState, LEVELS, PETS, PREVIEW_MS, SHUFFLE_PREVIEW_MS, SLOT_LIMIT, step } from './rules.js'

const levelCount = TRIAL ? 1 : LEVELS.length
const ROUND_SECONDS = 90
const COIN_KEY = 'ruojing.pet-truck.coins'
const BEST_KEY = 'ruojing.pet-truck.best'
const ALBUM_KEY = 'ruojing.pet-truck.album'
const LABELS = ['启程站', '林野站', '星光站']

const ui = {
  shell: document.querySelector('.game-shell'),
  board: document.getElementById('board'),
  boardTitle: document.getElementById('boardTitle'),
  level: document.getElementById('level'),
  levelTotal: document.getElementById('levelTotal'),
  score: document.getElementById('score'),
  bestScore: document.getElementById('bestScore'),
  coins: document.getElementById('coins'),
  combo: document.getElementById('combo'),
  progress: document.getElementById('progress'),
  progressLabel: document.getElementById('progressLabel'),
  progressTruck: document.getElementById('progressTruck'),
  timer: document.getElementById('timer'),
  timerPill: document.getElementById('timerPill'),
  tray: document.getElementById('tray'),
  status: document.getElementById('status'),
  undo: document.getElementById('undo'),
  undoCount: document.getElementById('undoCount'),
  shuffle: document.getElementById('shuffle'),
  shuffleCount: document.getElementById('shuffleCount'),
  hint: document.getElementById('hint'),
  hintCount: document.getElementById('hintCount'),
  pause: document.getElementById('pause'),
  sound: document.getElementById('sound'),
  restart: document.getElementById('restart'),
  overlay: document.getElementById('overlay'),
  overlayKicker: document.getElementById('overlayKicker'),
  title: document.getElementById('title'),
  message: document.getElementById('message'),
  result: document.getElementById('result'),
  resultScore: document.getElementById('resultScore'),
  resultCombo: document.getElementById('resultCombo'),
  resultCoins: document.getElementById('resultCoins'),
  start: document.getElementById('start'),
  share: document.getElementById('share'),
  restartFromResult: document.getElementById('restartFromResult'),
  openAlbum: document.getElementById('openAlbum'),
  album: document.getElementById('album'),
  albumCount: document.getElementById('albumCount'),
  albumPets: document.getElementById('albumPets'),
}

function readNumber(key) {
  try {
    const value = Number(window.localStorage.getItem(key))
    return Number.isFinite(value) && value >= 0 ? Math.floor(value) : 0
  } catch {
    return 0
  }
}

function writeNumber(key, value) {
  try {
    window.localStorage.setItem(key, String(Math.max(0, Math.floor(value))))
  } catch { /* Keep progress in memory when storage is unavailable. */ }
}

function readAlbum() {
  try {
    const saved = JSON.parse(window.localStorage.getItem(ALBUM_KEY))
    return new Set(PETS.filter((pet) => Array.isArray(saved) && saved.includes(pet.kind)).map((pet) => pet.kind))
  } catch {
    return new Set()
  }
}

let bankCoins = readNumber(COIN_KEY)
let bestScore = readNumber(BEST_KEY)
const album = readAlbum()
const albumPets = PETS.slice(0, LEVELS[levelCount - 1].groups)
let seed = window.__ruojingSeed ?? Math.floor(Math.random() * 4294967296)
let game = createState(seed)
let boardTiles = null
let traySlots = []
let previewRemaining = 0
let timeLeft = ROUND_SECONDS
let hintTimer = null
let runCommittedCoins = 0

function say(text) {
  ui.status.textContent = text
}

function currentLevel() {
  return LEVELS[game.level - 1]
}

function renderBoard() {
  const config = currentLevel()
  const rows = Math.ceil(config.tiles / config.cols)
  ui.board.style.setProperty('--cols', String(config.cols))
  ui.board.style.setProperty('--rows', String(rows))

  const focusedIndex = document.activeElement?.dataset.index
  if (boardTiles !== game.tiles) {
    boardTiles = game.tiles
    ui.board.replaceChildren(...game.tiles.map((tile, index) => {
      const button = document.createElement('button')
      button.type = 'button'
      button.className = 'card'
      button.dataset.index = String(index)
      button.setAttribute('role', 'gridcell')
      const front = document.createElement('span')
      front.className = 'front'
      front.setAttribute('aria-hidden', 'true')
      front.textContent = '✦'
      const back = document.createElement('span')
      back.className = 'back'
      back.setAttribute('aria-hidden', 'true')
      back.textContent = tile.icon
      button.append(front, back)
      return button
    }))
  }

  const trayIds = new Set(game.tray)
  const trainingGroup = game.phase === 'playing' && game.level === 1 && game.matched === 0
    ? game.tiles[0]?.kind
    : null
  game.tiles.forEach((tile, index) => {
    const button = ui.board.children[index]
    const inPreview = game.phase === 'preview'
    const highlighted = game.hint === tile.id || tile.kind === trainingGroup
    const visible = inPreview || trayIds.has(tile.id) || tile.removed || highlighted
    button.classList.toggle('is-flipped', visible)
    button.classList.toggle('is-preview', inPreview)
    button.classList.toggle('is-matched', tile.removed)
    button.classList.toggle('is-taken', trayIds.has(tile.id) && !tile.removed)
    button.classList.toggle('is-hint', highlighted)
    button.disabled = game.phase !== 'playing' || tile.removed || trayIds.has(tile.id)
    button.setAttribute('aria-disabled', String(button.disabled))
    button.setAttribute('aria-label', tile.removed
      ? `卡片 ${index + 1}：已送达`
      : visible
        ? `卡片 ${index + 1}：${tile.name}`
        : `卡片 ${index + 1}：未翻开`)
  })
  if (game.phase === 'playing' && focusedIndex !== undefined) {
    const buttons = [...ui.board.children]
    const index = Number(focusedIndex)
    const next = buttons.slice(index).find((button) => !button.disabled) ??
      buttons.find((button) => !button.disabled)
    next?.focus({ preventScroll: true })
  }
}

function buildTray() {
  traySlots = Array.from({ length: SLOT_LIMIT }, () => {
    const slot = document.createElement('div')
    slot.className = 'tray-slot'
    slot.setAttribute('role', 'listitem')
    slot.setAttribute('aria-label', '空卡槽')
    ui.tray.append(slot)
    return slot
  })
}

function renderTray() {
  const tilesById = new Map(game.tiles.map((tile) => [tile.id, tile]))
  traySlots.forEach((slot, index) => {
    const tile = tilesById.get(game.tray[index])
    const id = tile?.id ?? ''
    if (slot.dataset.id !== id) {
      slot.dataset.id = id
      if (tile) {
        slot.classList.remove('filled')
        void slot.offsetWidth
        slot.classList.add('filled')
      } else {
        slot.classList.remove('filled')
      }
    }
    slot.textContent = tile?.icon ?? ''
    slot.setAttribute('aria-label', tile ? `${tile.name}，第 ${index + 1} 格` : '空卡槽')
  })
}

function updateHud() {
  const config = currentLevel()
  const inPreview = game.phase === 'preview' || (game.phase === 'paused' && game.resumePhase === 'preview')
  const seconds = inPreview
    ? Math.max(1, Math.ceil(previewRemaining / 1000))
    : Math.max(0, Math.ceil(timeLeft))
  ui.level.textContent = String(game.level).padStart(2, '0')
  ui.levelTotal.textContent = String(levelCount)
  ui.score.textContent = String(game.score).padStart(4, '0')
  ui.bestScore.textContent = String(bestScore)
  ui.coins.textContent = String(bankCoins + Math.max(0, game.coins - runCommittedCoins))
  ui.combo.textContent = `连击 x${game.combo}`
  ui.progressLabel.textContent = `${game.matched} / ${config.groups}`
  ui.progress.style.width = `${Math.min(100, game.matched / config.groups * 100)}%`
  ui.progress.setAttribute('aria-valuemax', String(config.groups))
  ui.progress.setAttribute('aria-valuenow', String(game.matched))
  ui.progressTruck.style.left = `${Math.min(100, game.matched / config.groups * 100)}%`
  ui.timer.textContent = String(seconds)
  ui.timerPill.classList.toggle('danger', game.phase === 'playing' && seconds <= 15)
  ui.boardTitle.textContent = game.phase === 'preview'
    ? '记住萌宠的位置'
    : game.phase === 'paused'
      ? '稍作休息'
      : game.level === 1 && game.matched === 0
        ? '装入三张亮牌'
        : `${LABELS[game.level - 1]} · 找出三只同伴`

  const limits = actionLimits()
  for (const [button, counter, name] of [
    [ui.undo, ui.undoCount, 'undo'],
    [ui.shuffle, ui.shuffleCount, 'shuffle'],
    [ui.hint, ui.hintCount, 'hint'],
  ]) {
    const remaining = Math.max(0, limits[name] - game.actions[name])
    counter.textContent = String(remaining)
    button.disabled = game.phase !== 'playing' || remaining === 0 ||
      (name === 'undo' && !game.lastTake) || (name === 'hint' && Boolean(game.hint))
  }
  ui.pause.disabled = !['preview', 'playing', 'paused'].includes(game.phase)
  ui.pause.textContent = game.phase === 'paused' ? '▶' : 'Ⅱ'
  ui.pause.setAttribute('aria-label', game.phase === 'paused' ? '继续' : '暂停')
}

function render() {
  renderBoard()
  renderTray()
  updateHud()
}

function showOverlay(title, message, buttonText, withResult = false, kicker) {
  ui.title.textContent = title
  ui.message.textContent = message
  ui.start.querySelector('span').textContent = buttonText
  ui.result.hidden = !withResult
  ui.share.hidden = !withResult
  ui.restartFromResult.hidden = true
  ui.openAlbum.hidden = game.phase === 'paused'
  ui.overlayKicker.textContent = kicker ?? `萌宠运输队 · 第 ${String(game.level).padStart(2, '0')} 站`
  ui.shell.inert = true
  ui.overlay.hidden = false
  ui.start.focus({ preventScroll: true })
}

function closeOverlay() {
  ui.overlay.hidden = true
  ui.shell.inert = false
}

function focusBoard() {
  ui.board.querySelector('.card:not(:disabled)')?.focus({ preventScroll: true })
}

function beginLevel(action) {
  clearTimeout(hintTimer)
  game = step(game, action)
  previewRemaining = PREVIEW_MS
  timeLeft = ROUND_SECONDS
  closeOverlay()
  render()
  say(`第 ${game.level} 关预览，记住萌宠位置。`)
}

function commitCoins() {
  const gained = game.coins - runCommittedCoins
  if (gained <= 0) return
  bankCoins += gained
  writeNumber(COIN_KEY, bankCoins)
  runCommittedCoins = game.coins
}

function showResult(title, message, buttonText) {
  commitCoins()
  bestScore = Math.max(bestScore, game.score)
  writeNumber(BEST_KEY, bestScore)
  ui.resultScore.textContent = String(game.score)
  ui.resultCombo.textContent = String(game.bestCombo)
  ui.resultCoins.textContent = String(game.coins)
  showOverlay(title, message, buttonText, true,
    game.phase === 'won' ? '运输队 · 关卡完成' : '运输队 · 本局结算')
  render()
}

function handlePhaseChange(previousPhase) {
  if (previousPhase === game.phase) return
  if (game.phase === 'won') {
    beep(960, 0.22, 'triangle')
    if (game.level < levelCount) {
      showResult(`第 ${game.level} 站完成`, `已送达 ${game.matched} 组萌宠。`, '继续出发')
    } else if (TRIAL) {
      showResult('试玩完成', `收集了 ${game.matched} 组萌宠，试玩版开放第 1 关。`, '再跑一趟')
    } else {
      showResult('全线送达！', `三站全部完成，本局得分 ${game.score}。`, '再跑一趟')
    }
  } else if (game.phase === 'lost') {
    beep(180, 0.22, 'sawtooth', 0.05)
    const canUndoLastPick = game.tray.length >= SLOT_LIMIT && game.lastTake && game.actions.undo < actionLimits().undo
    const message = game.tray.length >= SLOT_LIMIT
      ? '七格卡槽已经装满。'
      : '时间到了，重新出发再试一次。'
    showResult('货车停在路上', message, canUndoLastPick ? '撤回最后一张' : '重新出发')
    ui.restartFromResult.hidden = !canUndoLastPick
  }
}

function startGame() {
  unlockAudio()
  runCommittedCoins = 0
  if (window.__ruojingSeed === undefined) seed = Math.floor(Math.random() * 4294967296)
  beginLevel({ type: 'start', seed })
}

function pause() {
  if (!['preview', 'playing'].includes(game.phase)) return
  game = step(game, 'pause')
  render()
  showOverlay('已暂停', '当前进度和剩余时间已经停住。', '继续游戏', false, '萌宠运输队 · 暂停')
}

function resume() {
  game = step(game, 'resume')
  closeOverlay()
  render()
  focusBoard()
  say(game.phase === 'preview' ? '继续记住牌面。' : '继续装车。')
}

function onPrimary() {
  if (game.phase === 'paused') {
    resume()
  } else if (game.phase === 'lost' && game.tray.length >= SLOT_LIMIT && game.lastTake && game.actions.undo < actionLimits().undo) {
    game = step(game, 'undo')
    closeOverlay()
    render()
    focusBoard()
    say('已撤回最后一张，继续装车。')
  } else if (game.phase === 'won' && game.level < levelCount) {
    beginLevel('next')
  } else {
    startGame()
  }
}

function take(index) {
  if (game.phase !== 'playing') return
  const previousPhase = game.phase
  const previousMatched = game.matched
  const next = step(game, { type: 'take', index })
  if (next === game) return
  game = next
  if (game.matched > previousMatched) {
    const pet = game.tiles[index]
    beep(760 + game.combo * 45, 0.11, 'triangle')
    commitCoins()
    const firstDelivery = !album.has(pet.kind)
    if (firstDelivery) {
      album.add(pet.kind)
      try {
        window.localStorage.setItem(ALBUM_KEY, JSON.stringify([...album]))
      } catch { /* The album still works during this session. */ }
      updateAlbumCount()
    }
    say(`三只${pet.name}送达，连击 ${game.combo}。${firstDelivery ? '图鉴已解锁。' : ''}`)
  } else {
    beep(360, 0.045, 'square', 0.035)
    say(`卡槽 ${game.tray.length} / ${SLOT_LIMIT}，继续寻找同伴。`)
  }
  render()
  if (game.matched > previousMatched) {
    ui.tray.classList.remove('triple-clear')
    void ui.tray.offsetWidth
    ui.tray.classList.add('triple-clear')
  }
  handlePhaseChange(previousPhase)
}

function useAction(type) {
  if (game.phase !== 'playing') return
  const previous = game
  game = step(game, type)
  if (game === previous) return
  if (type === 'hint' && game.hint) {
    const hintedId = game.hint
    clearTimeout(hintTimer)
    hintTimer = window.setTimeout(() => {
      game = step(game, { type: 'clear-hint', id: hintedId })
      render()
    }, 1300)
    say('高亮卡片是当前更容易凑齐的一组。')
  } else if (type === 'undo') {
    say('已撤回最近翻开的卡牌。')
  } else if (type === 'shuffle') {
    previewRemaining = SHUFFLE_PREVIEW_MS
    say('新牌面开始预览。')
  }
  render()
  handlePhaseChange(previous.phase)
}

function updateAlbumCount() {
  ui.albumCount.textContent = `${albumPets.filter((pet) => album.has(pet.kind)).length} / ${albumPets.length}`
}

function openAlbum() {
  ui.albumPets.replaceChildren(...albumPets.map((pet) => {
    const item = document.createElement('li')
    const icon = document.createElement('span')
    const unlocked = album.has(pet.kind)
    item.classList.toggle('unlocked', unlocked)
    icon.setAttribute('aria-hidden', 'true')
    icon.textContent = unlocked ? pet.icon : '?'
    item.append(icon, unlocked ? pet.name : '待收集')
    return item
  }))
  ui.album.showModal()
}

async function shareResult() {
  const text = `我在《萌宠货车》收集了 ${game.matched} 组萌宠，得分 ${game.score}！`
  try {
    if (navigator.share) {
      await navigator.share({ title: '萌宠货车', text, url: window.location.href })
      return
    }
    await navigator.clipboard.writeText(`${text} ${window.location.href}`)
    say('成绩链接已复制。')
  } catch (error) {
    if (error?.name !== 'AbortError') say('当前环境无法分享成绩。')
  }
}

ui.board.addEventListener('click', (event) => {
  const button = event.target.closest('.card')
  if (button) take(Number(button.dataset.index))
})

ui.board.addEventListener('keydown', (event) => {
  const button = event.target.closest('.card')
  if (!button) return
  const index = Number(button.dataset.index)
  if (event.key === 'Enter') {
    event.preventDefault()
    if (!event.repeat) take(index)
    return
  }
  const config = currentLevel()
  const count = ui.board.children.length
  let target = null
  if (event.key === 'ArrowRight') target = Math.min(count - 1, index + 1)
  else if (event.key === 'ArrowLeft') target = Math.max(0, index - 1)
  else if (event.key === 'ArrowDown') target = Math.min(count - 1, index + config.cols)
  else if (event.key === 'ArrowUp') target = Math.max(0, index - config.cols)
  else if (event.key === 'Home') target = 0
  else if (event.key === 'End') target = count - 1
  if (target === null || !count) return
  event.preventDefault()
  const increment = ['ArrowLeft', 'ArrowUp', 'End'].includes(event.key) ? -1 : 1
  for (; target >= 0 && target < count; target += increment) {
    const candidate = ui.board.children[target]
    if (!candidate.disabled) {
      candidate.focus()
      break
    }
  }
})

ui.start.addEventListener('click', onPrimary)
ui.restart.addEventListener('click', startGame)
ui.restartFromResult.addEventListener('click', startGame)
ui.openAlbum.addEventListener('click', openAlbum)
ui.pause.addEventListener('click', () => (game.phase === 'paused' ? resume() : pause()))
ui.undo.addEventListener('click', () => useAction('undo'))
ui.shuffle.addEventListener('click', () => useAction('shuffle'))
ui.hint.addEventListener('click', () => useAction('hint'))
ui.share.addEventListener('click', shareResult)
ui.sound.addEventListener('click', () => {
  unlockAudio()
  const on = toggleSound()
  ui.sound.textContent = on ? '🔊' : '🔇'
  ui.sound.setAttribute('aria-pressed', String(on))
  ui.sound.setAttribute('aria-label', on ? '关闭音效' : '开启音效')
})

window.addEventListener('keydown', (event) => {
  if ((event.code === 'Escape' || event.code === 'KeyP') && ['preview', 'playing'].includes(game.phase)) {
    event.preventDefault()
    pause()
  } else if ((event.code === 'Escape' || event.code === 'KeyP') && game.phase === 'paused') {
    event.preventDefault()
    resume()
  }
})
window.addEventListener('blur', pause)
document.addEventListener('visibilitychange', () => { if (document.hidden) pause() })

let lastTimerAt = performance.now()
window.setInterval(() => {
  const now = performance.now()
  const elapsed = Math.min((now - lastTimerAt) / 1000, 0.5)
  lastTimerAt = now

  if (game.phase === 'preview') {
    previewRemaining = Math.max(0, previewRemaining - elapsed * 1000)
    if (previewRemaining === 0) {
      game = step(game, 'preview-end')
      say('开始装车，卡槽最多容纳七张。')
      render()
      focusBoard()
      return
    }
    render()
  } else if (game.phase === 'playing') {
    timeLeft = Math.max(0, timeLeft - elapsed)
    if (timeLeft === 0) {
      const previousPhase = game.phase
      game = step(game, 'timeout')
      render()
      handlePhaseChange(previousPhase)
    } else {
      updateHud()
    }
  }
}, 100)

window.__ruojingInspect = () => ({
  phase: game.phase,
  level: game.level,
  levels: levelCount,
  score: game.score,
  coins: bankCoins + Math.max(0, game.coins - runCommittedCoins),
  trial: TRIAL,
  matched: game.matched,
  groups: currentLevel().groups,
  tilesRemaining: game.tilesRemaining,
  tray: game.tray.length,
  moves: game.moves,
  combo: game.combo,
  timer: Math.ceil(timeLeft),
  previewMs: Math.ceil(previewRemaining),
  slotLimit: SLOT_LIMIT,
  actions: Object.fromEntries(Object.entries(actionLimits()).map(([name, limit]) =>
    [name, Math.max(0, limit - game.actions[name])])),
  collected: albumPets.filter((pet) => album.has(pet.kind)).length,
})

window.__ruojingSelfTests = () => {
  const kinds = new Map()
  game.tiles.forEach((tile) => kinds.set(tile.kind, (kinds.get(tile.kind) || 0) + 1))
  return [
    { name: '卡槽不超过七格', passed: game.tray.length <= SLOT_LIMIT },
    { name: '每种萌宠恰好三张', passed: [...kinds.values()].every((count) => count === 3) },
    { name: '已收集卡牌没有重复', passed: new Set(game.tray).size === game.tray.length },
    { name: '完成组数与移除卡牌一致', passed: game.matched * 3 === game.tiles.filter((tile) => tile.removed).length },
    { name: '倒计时在有效范围', passed: timeLeft >= 0 && timeLeft <= ROUND_SECONDS },
  ]
}

buildTray()
updateAlbumCount()
render()
ui.result.hidden = true
if (TRIAL) ui.message.textContent = '试玩版开放第 1 站。记住牌面，将三只相同萌宠装进货车。'
