// 甜品叠叠消的纯规则：浏览器和离线模拟器共用同一份 createState/step，不读时钟也不用 Math.random。
export const SLOT_LIMIT = 7
export const BUFFER_LIMIT = 6
export const POP_COUNT = 3

export const SWEETS = Object.freeze([
  { kind: 'donut', name: '甜甜圈', icon: '🍩' },
  { kind: 'cookie', name: '曲奇', icon: '🍪' },
  { kind: 'cupcake', name: '纸杯蛋糕', icon: '🧁' },
  { kind: 'lolly', name: '棒棒糖', icon: '🍭' },
  { kind: 'candy', name: '水果糖', icon: '🍬' },
  { kind: 'choco', name: '巧克力', icon: '🍫' },
  { kind: 'berry', name: '草莓', icon: '🍓' },
  { kind: 'peach', name: '蜜桃', icon: '🍑' },
  { kind: 'melon', name: '西瓜', icon: '🍉' },
  { kind: 'lemon', name: '柠檬', icon: '🍋' },
  { kind: 'grape', name: '葡萄', icon: '🍇' },
  { kind: 'cherry', name: '樱桃', icon: '🍒' },
])

// 坐标以半格为单位：一张牌占 2×2。棋盘宽 14、高 16 个半格。
function grid(cols, rows, x0, y0, layer) {
  const cells = []
  for (let row = 0; row < rows; row += 1) {
    for (let col = 0; col < cols; col += 1) cells.push({ x: x0 + col * 2, y: y0 + row * 2, layer })
  }
  return cells
}

function pile(count, x, y, layer0) {
  return Array.from({ length: count }, (_, index) => ({ x, y, layer: layer0 + index, pile: true, depth: index }))
}

export const LEVELS = Object.freeze([
  Object.freeze({ level: 1, title: '新手甜品台', tag: '热身', block: 3,
    cells: [...grid(3, 3, 4, 3, 0), ...grid(3, 3, 5, 4, 1)] }),
  Object.freeze({ level: 2, title: '千层蛋糕塔', tag: '困难', block: 6,
    cells: [...grid(5, 4, 2, 1, 0), ...grid(4, 3, 3, 2, 1), ...grid(3, 2, 4, 3, 2),
      ...pile(8, 1, 11, 0), ...pile(8, 11, 11, 0)] }),
  Object.freeze({ level: 3, title: '地狱糖果山', tag: '地狱', block: 9,
    cells: [...grid(6, 5, 1, 0, 0), ...grid(5, 4, 2, 1, 1), ...grid(4, 3, 3, 2, 2), ...grid(3, 2, 4, 3, 3),
      ...grid(6, 1, 1, 0, 4), ...pile(11, 1, 12, 0), ...pile(11, 11, 12, 0)] }),
])

const DEFAULT_SEED = 0x2f6b13a9
const TOOL_LIMITS = Object.freeze({ undo: 2, pop: 1, shuffle: 1 })

function normalizeSeed(seed) {
  const value = Number.isFinite(seed) ? Math.floor(seed) >>> 0 : DEFAULT_SEED
  return value || DEFAULT_SEED
}

function nextRandom(state) {
  let value = state.rng >>> 0
  value ^= value << 13
  value ^= value >>> 17
  value ^= value << 5
  state.rng = value >>> 0
  return state.rng
}

function shuffled(items, state) {
  const result = items.slice()
  for (let index = result.length - 1; index > 0; index -= 1) {
    const swap = nextRandom(state) % (index + 1)
    ;[result[index], result[swap]] = [result[swap], result[index]]
  }
  return result
}

function overlaps(a, b) {
  return Math.abs(a.x - b.x) < 2 && Math.abs(a.y - b.y) < 2
}

// 只要上层还有一张重叠的牌留在棋盘上，下层的牌就被压住。
export function isCovered(tiles, tile) {
  return tiles.some((other) => other.place === 'board' && other.layer > tile.layer && overlaps(tile, other))
}

export function isFree(state, tile) {
  if (!tile) return false
  if (tile.place === 'buffer') return true
  return tile.place === 'board' && !isCovered(state.tiles, tile)
}

// 先按“从上往下逐张拿走”的随机顺序排出一条通关路线，再沿这条路线成组分配甜品。
// 每组只混入 block/3 种甜品，所以按路线拿牌时卡槽最多 6 张，任何牌局都至少有一种解法。
function deal(state, config) {
  const tiles = config.cells.map((cell, index) => ({
    id: `t${index}`, x: cell.x, y: cell.y, layer: cell.layer, pile: Boolean(cell.pile), depth: cell.depth || 0,
    kind: '', place: 'board',
  }))
  const order = []
  const revealedBy = tiles.map(() => [])
  const covers = tiles.map((tile, index) => {
    let count = 0
    for (const [upper, other] of tiles.entries()) {
      if (other.layer > tile.layer && overlaps(tile, other)) {
        revealedBy[upper].push(index)
        count += 1
      }
    }
    return count
  })
  const remaining = tiles.map((_, index) => index)
  while (remaining.length) {
    const free = remaining.filter((index) => covers[index] === 0)
    const pick = free[nextRandom(state) % free.length]
    order.push(tiles[pick].id)
    for (const index of revealedBy[pick]) covers[index] -= 1
    remaining.splice(remaining.indexOf(pick), 1)
  }
  const pool = shuffled(SWEETS.map((sweet) => sweet.kind), state)
  const byId = new Map(tiles.map((tile) => [tile.id, tile]))
  let cursor = 0
  for (let start = 0; start < order.length; start += config.block) {
    const ids = order.slice(start, start + config.block)
    const kinds = []
    for (let group = 0; group < ids.length / 3; group += 1) {
      const kind = pool[cursor % pool.length]
      cursor += 1
      kinds.push(kind, kind, kind)
    }
    shuffled(kinds, state).forEach((kind, index) => { byId.get(ids[index]).kind = kind })
  }
  return { tiles, solution: order }
}

function makeState(seed, config) {
  const value = normalizeSeed(seed)
  const slotLimit = config?.slotLimit ?? SLOT_LIMIT
  if (!Number.isInteger(slotLimit) || slotLimit < SLOT_LIMIT || slotLimit > 10) {
    throw new RangeError('slotLimit must be an integer from 7 to 10')
  }
  return {
    phase: 'menu', seed: value, rng: value, level: 1, levels: LEVELS.length, slotLimit,
    tiles: [], tray: [], buffer: [], solution: [],
    score: 0, combo: 0, bestCombo: 0, matched: 0, groups: 0, moves: 0, sinceMatch: 0,
    used: { undo: 0, pop: 0, shuffle: 0 }, revived: false, lastTake: null, lastMatch: null,
  }
}

function startLevel(state, level) {
  const config = LEVELS[level - 1]
  const next = { ...state, level, phase: 'playing', tray: [], buffer: [], matched: 0, combo: 0, moves: 0,
    sinceMatch: 0, used: { undo: 0, pop: 0, shuffle: 0 }, revived: false, lastTake: null, lastMatch: null }
  const { tiles, solution } = deal(next, config)
  next.tiles = tiles
  next.solution = solution
  next.groups = tiles.length / 3
  return next
}

function tileById(state, id) {
  return state.tiles.find((tile) => tile.id === id)
}

function withPlace(tiles, ids, place) {
  const wanted = new Set(ids)
  return tiles.map((tile) => (wanted.has(tile.id) ? { ...tile, place } : tile))
}

function take(state, id) {
  if (state.phase !== 'playing') return state
  const tile = tileById(state, id)
  if (!isFree(state, tile)) return state
  const from = tile.place
  const tray = state.tray.slice()
  // 新牌插到同类牌后面，三张同类排在一起，便于一眼看出还差几张。
  let insertAt = tray.length
  for (let index = tray.length - 1; index >= 0; index -= 1) {
    if (tileById(state, tray[index]).kind === tile.kind) { insertAt = index + 1; break }
  }
  tray.splice(insertAt, 0, id)
  const next = {
    ...state, tray, buffer: state.buffer.filter((other) => other !== id),
    tiles: withPlace(state.tiles, [id], 'tray'), moves: state.moves + 1, sinceMatch: state.sinceMatch + 1,
    lastMatch: null,
  }
  const same = tray.filter((other) => tileById(next, other).kind === tile.kind)
  if (same.length >= 3) {
    const cleared = same.slice(0, 3)
    next.tray = tray.filter((other) => !cleared.includes(other))
    next.tiles = withPlace(next.tiles, cleared, 'gone')
    next.combo = state.sinceMatch < 3 && state.combo > 0 ? state.combo + 1 : 1
    next.bestCombo = Math.max(state.bestCombo, next.combo)
    next.score = state.score + 30 * next.combo
    next.matched = state.matched + 1
    next.sinceMatch = 0
    next.lastTake = null
    next.lastMatch = { kind: tile.kind, ids: cleared, combo: next.combo }
    if (next.tiles.every((other) => other.place === 'gone')) {
      next.phase = 'won'
      next.score += 200 * state.level + 40 * Object.keys(TOOL_LIMITS)
        .reduce((sum, key) => sum + TOOL_LIMITS[key] - state.used[key], 0)
    }
    return next
  }
  next.lastTake = { id, from }
  if (next.tray.length >= (state.slotLimit ?? SLOT_LIMIT)) next.phase = 'lost'
  return next
}

function undo(state) {
  if (state.phase !== 'playing' || !state.lastTake || state.used.undo >= TOOL_LIMITS.undo) return state
  const { id, from } = state.lastTake
  return {
    ...state, tray: state.tray.filter((other) => other !== id),
    buffer: from === 'buffer' ? state.buffer.concat(id) : state.buffer,
    tiles: withPlace(state.tiles, [id], from), moves: Math.max(0, state.moves - 1),
    sinceMatch: Math.max(0, state.sinceMatch - 1),
    used: { ...state.used, undo: state.used.undo + 1 }, lastTake: null, lastMatch: null,
  }
}

function popOut(state, free) {
  const count = Math.min(POP_COUNT, state.tray.length)
  if (!count || state.buffer.length + count > BUFFER_LIMIT) return state
  const moved = state.tray.slice(0, count)
  return {
    ...state, tray: state.tray.slice(count), buffer: state.buffer.concat(moved),
    tiles: withPlace(state.tiles, moved, 'buffer'), lastTake: null, lastMatch: null, phase: 'playing',
    used: free ? state.used : { ...state.used, pop: state.used.pop + 1 },
  }
}

function shuffleBoard(state) {
  if (state.phase !== 'playing' || state.used.shuffle >= TOOL_LIMITS.shuffle) return state
  const next = { ...state, used: { ...state.used, shuffle: state.used.shuffle + 1 }, lastTake: null, lastMatch: null }
  const onBoard = state.tiles.filter((tile) => tile.place === 'board')
  const kinds = shuffled(onBoard.map((tile) => tile.kind), next)
  const assigned = new Map(onBoard.map((tile, index) => [tile.id, kinds[index]]))
  next.tiles = state.tiles.map((tile) => (assigned.has(tile.id) ? { ...tile, kind: assigned.get(tile.id) } : tile))
  return next
}

export function toolLimits() {
  return { ...TOOL_LIMITS }
}

export function createState(seed = DEFAULT_SEED, config = null) {
  return makeState(seed, config)
}

export function step(state, action) {
  if (!state || typeof state !== 'object') return state
  const command = typeof action === 'string' ? { type: action } : action && typeof action === 'object' ? action : {}
  switch (command.type) {
    case 'start':
    case 'restart': {
      const base = makeState(command.seed ?? state.seed, { slotLimit: state.slotLimit })
      return startLevel(base, 1)
    }
    case 'retry':
      return state.phase === 'lost' ? startLevel({ ...state, rng: normalizeSeed(state.seed + state.level) }, state.level) : state
    case 'next':
      return state.phase === 'won' && state.level < LEVELS.length ? startLevel(state, state.level + 1) : state
    case 'take':
      return take(state, command.id)
    case 'undo':
      return undo(state)
    case 'pop':
      return state.phase === 'playing' && state.used.pop < TOOL_LIMITS.pop ? popOut(state, false) : state
    case 'revive':
      return state.phase === 'lost' && !state.revived ? { ...popOut(state, true), revived: true } : state
    case 'shuffle':
      return shuffleBoard(state)
    default:
      return state
  }
}
