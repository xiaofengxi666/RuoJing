import { TRIAL } from './config.js'
import { beep, toggleSound, unlockAudio } from './audio.js'

const PETS = ['🐶', '🐱', '🐰', '🦊', '🐼', '🐨', '🐯', '🦁', '🐸', '🐧']
const LEVELS = [{ pairs: 6, cols: 4 }, { pairs: 8, cols: 4 }, { pairs: 10, cols: 5 }]
const levelCount = TRIAL ? 1 : LEVELS.length
const FLIP_BACK_MS = 750

const ui = {
  board: document.getElementById('board'),
  level: document.getElementById('level'),
  moves: document.getElementById('moves'),
  time: document.getElementById('time'),
  overlay: document.getElementById('overlay'),
  title: document.getElementById('title'),
  message: document.getElementById('message'),
  start: document.getElementById('start'),
  sound: document.getElementById('sound'),
}

const game = {
  phase: 'menu', // menu / playing / paused / won / lost（本作无失败）
  level: 1,
  moves: 0,
  totalMoves: 0,
  elapsed: 0,
  cards: [], // { pet, open, matched }
  picked: [],
  locked: false,
}
let timer = null
let flipBack = null

function shuffle(items) {
  for (let i = items.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1))
    ;[items[i], items[j]] = [items[j], items[i]]
  }
  return items
}

// 每关只创建一次卡片元素，之后只切换类名，翻转动画才能播放、焦点也不会丢失。
function buildBoard() {
  ui.board.style.setProperty('--cols', String(LEVELS[game.level - 1].cols))
  ui.board.replaceChildren(...game.cards.map((card, index) => {
    const button = document.createElement('button')
    button.type = 'button'
    button.className = 'card'
    button.dataset.index = String(index)
    button.innerHTML = `<span class="face back"></span><span class="face front">${card.pet}</span>`
    return button
  }))
  render()
}

function render() {
  game.cards.forEach((card, index) => {
    const button = ui.board.children[index]
    button.classList.toggle('open', card.open || card.matched)
    button.classList.toggle('matched', card.matched)
    button.classList.remove('wrong')
    button.setAttribute('aria-label', card.open || card.matched ? `卡片 ${index + 1}：${card.pet}` : `卡片 ${index + 1}：未翻开`)
    button.setAttribute('aria-disabled', String(card.matched))
  })
  updateHud()
}

function updateHud() {
  ui.level.textContent = String(game.level)
  ui.moves.textContent = String(game.moves)
  ui.time.textContent = String(Math.floor(game.elapsed))
}

function startTimer() {
  stopTimer()
  let last = performance.now()
  timer = setInterval(() => {
    const now = performance.now()
    if (game.phase === 'playing') game.elapsed += (now - last) / 1000
    last = now
    updateHud()
  }, 250)
}

function stopTimer() {
  if (timer) clearInterval(timer)
  timer = null
}

function startLevel(level) {
  clearTimeout(flipBack)
  const { pairs } = LEVELS[level - 1]
  Object.assign(game, { phase: 'playing', level, moves: 0, elapsed: 0, picked: [], locked: false })
  game.cards = shuffle([...PETS.slice(0, pairs), ...PETS.slice(0, pairs)]).map((pet) => ({ pet, open: false, matched: false }))
  ui.overlay.hidden = true
  buildBoard()
  startTimer()
  ui.board.querySelector('.card')?.focus({ preventScroll: true })
}

function startGame() {
  unlockAudio()
  game.totalMoves = 0
  startLevel(1)
}

function showOverlay(title, message, button) {
  ui.title.textContent = title
  ui.message.textContent = message
  ui.start.textContent = button
  ui.overlay.hidden = false
  ui.start.focus({ preventScroll: true })
}

function flip(index) {
  const card = game.cards[index]
  if (game.phase !== 'playing' || game.locked || !card || card.open || card.matched) return
  card.open = true
  game.picked.push(index)
  beep(500, 0.05, 'triangle')
  if (game.picked.length === 2) {
    game.moves += 1
    game.totalMoves += 1
    const [a, b] = game.picked.map((i) => game.cards[i])
    if (a.pet === b.pet) {
      a.matched = b.matched = true
      game.picked = []
      beep(780, 0.12, 'triangle')
    } else {
      game.locked = true
      flipBack = setTimeout(() => {
        a.open = b.open = false
        game.picked = []
        game.locked = false
        render()
      }, FLIP_BACK_MS)
      beep(220, 0.12, 'sawtooth', 0.04)
    }
  }
  render()
  if (game.locked) game.picked.forEach((i) => ui.board.children[i].classList.add('wrong'))
  if (game.cards.every((item) => item.matched)) levelCleared()
}

function levelCleared() {
  game.phase = 'won'
  stopTimer()
  beep(990, 0.3, 'triangle')
  const summary = `用了 ${game.moves} 步、${Math.floor(game.elapsed)} 秒。`
  if (game.level < levelCount) showOverlay(`第 ${game.level} 关完成`, summary + '下一关卡片更多，加油！', '下一关')
  else if (TRIAL) showOverlay('试玩结束', summary + `解锁完整版，挑战全部 ${LEVELS.length} 关！`, '再玩一次')
  else showOverlay('全部通关！', `三关共用 ${game.totalMoves} 步。`, '再来一局')
}

function pause() {
  if (game.phase !== 'playing') return
  game.phase = 'paused'
  showOverlay('已暂停', '计时已停止，准备好了就继续。', '继续游戏')
}

function onPrimary() {
  if (game.phase === 'paused') {
    game.phase = 'playing'
    ui.overlay.hidden = true
  } else if (game.phase === 'won' && game.level < levelCount) {
    startLevel(game.level + 1)
  } else {
    startGame()
  }
}

ui.board.addEventListener('click', (event) => {
  const button = event.target.closest('.card')
  if (button) flip(Number(button.dataset.index))
})
ui.start.addEventListener('click', onPrimary)
ui.sound.addEventListener('click', () => {
  unlockAudio()
  ui.sound.textContent = toggleSound() ? '🔊' : '🔇'
})
window.addEventListener('keydown', (event) => {
  if ((event.code === 'Escape' || event.code === 'KeyP') && game.phase === 'playing') {
    event.preventDefault()
    pause()
  }
})
window.addEventListener('blur', pause)
document.addEventListener('visibilitychange', () => { if (document.hidden) pause() })

// 只读观测接口：供若境体验官读取真实状态，不修改任何数据。
window.__ruojingInspect = () => ({
  phase: game.phase,
  level: game.level,
  levels: levelCount,
  moves: game.moves,
  elapsed: Math.floor(game.elapsed),
  trial: TRIAL,
  matched: game.cards.filter((card) => card.matched).length / 2,
  pairs: game.cards.length / 2,
  open: game.picked.length,
})

if (TRIAL) ui.message.textContent += '（试玩版开放第 1 关）'
