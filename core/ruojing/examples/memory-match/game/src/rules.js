export const SLOT_LIMIT = 7
export const PREVIEW_MS = 4200
export const SHUFFLE_PREVIEW_MS = 2200
export const LEVELS = Object.freeze([
  Object.freeze({ level: 1, groups: 6, tiles: 18, cols: 4 }),
  Object.freeze({ level: 2, groups: 8, tiles: 24, cols: 4 }),
  Object.freeze({ level: 3, groups: 10, tiles: 30, cols: 5 }),
])

export const PETS = Object.freeze([
  { kind: 'cat', name: '猫咪', icon: '🐱' },
  { kind: 'dog', name: '小狗', icon: '🐶' },
  { kind: 'rabbit', name: '兔兔', icon: '🐰' },
  { kind: 'fox', name: '狐狸', icon: '🦊' },
  { kind: 'panda', name: '熊猫', icon: '🐼' },
  { kind: 'koala', name: '考拉', icon: '🐨' },
  { kind: 'tiger', name: '小虎', icon: '🐯' },
  { kind: 'lion', name: '狮子', icon: '🦁' },
  { kind: 'frog', name: '青蛙', icon: '🐸' },
  { kind: 'penguin', name: '企鹅', icon: '🐧' },
])

const DEFAULT_SEED = 0x6d2b79f5
const ACTION_LIMITS = Object.freeze({ undo: 3, shuffle: 2, hint: 3 })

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

function shuffleArray(items, state) {
  const result = items.slice()
  for (let index = result.length - 1; index > 0; index -= 1) {
    const swapIndex = nextRandom(state) % (index + 1)
    ;[result[index], result[swapIndex]] = [result[swapIndex], result[index]]
  }
  return result
}

function makeState(seed) {
  const normalizedSeed = normalizeSeed(seed)
  return {
    phase: 'menu',
    rng: normalizedSeed,
    seed: normalizedSeed,
    level: 1,
    tiles: [],
    tray: [],
    score: 0,
    coins: 0,
    combo: 0,
    bestCombo: 0,
    moves: 0,
    matched: 0,
    tilesRemaining: 0,
    actions: { undo: 0, shuffle: 0, hint: 0 },
    hint: null,
    lastTake: null,
  }
}

function startLevel(state, level, seed) {
  const next = { ...state }
  next.level = Math.max(1, Math.min(LEVELS.length, Math.floor(Number(level) || 1)))
  next.rng = normalizeSeed(seed === undefined ? state.rng : seed)
  const config = LEVELS[next.level - 1]
  const deck = []

  for (let group = 0; group < config.groups; group += 1) {
    const pet = PETS[group]
    for (let copy = 0; copy < 3; copy += 1) {
      const order = deck.length
      deck.push({
        id: `l${next.level}-t${order}`,
        kind: pet.kind,
        name: pet.name,
        icon: pet.icon,
        order,
        removed: false,
      })
    }
  }

  next.tiles = shuffleArray(deck, next)
  next.tray = []
  next.matched = 0
  next.tilesRemaining = deck.length
  next.moves = 0
  next.combo = 0
  next.actions = { undo: 0, shuffle: 0, hint: 0 }
  next.hint = null
  next.lastTake = null
  next.phase = 'preview'
  return next
}

function normalizeAction(action) {
  if (typeof action === 'string') return { type: action }
  return action && typeof action === 'object' ? action : { type: '' }
}

function tilesForIds(state, ids) {
  const wanted = new Set(ids)
  return state.tiles.filter((tile) => wanted.has(tile.id))
}

function takeTile(state, action) {
  if (state.phase !== 'playing' || !Number.isInteger(action.index)) return state
  const tile = state.tiles[action.index]
  if (!tile || tile.removed || state.tray.includes(tile.id)) return state

  const next = { ...state, tray: state.tray.concat(tile.id), moves: state.moves + 1, hint: null }
  const sameKind = tilesForIds(next, next.tray).filter((candidate) => candidate.kind === tile.kind)

  if (sameKind.length === 3) {
    const removedIds = new Set(sameKind.map((candidate) => candidate.id))
    next.tiles = next.tiles.map((candidate) => removedIds.has(candidate.id)
      ? { ...candidate, removed: true }
      : candidate)
    next.tray = next.tray.filter((id) => !removedIds.has(id))
    next.tilesRemaining -= 3
    next.matched += 1
    next.combo += 1
    next.bestCombo = Math.max(next.bestCombo, next.combo)
    next.score += 100 * next.combo
    next.coins += 8 * next.combo
    next.lastTake = null
    if (next.tilesRemaining === 0) next.phase = 'won'
  } else {
    if (tilesForIds(next, next.tray).some((candidate) => candidate.kind !== tile.kind)) next.combo = 0
    next.lastTake = { id: tile.id, previousCombo: state.combo }
    if (next.tray.length >= SLOT_LIMIT) next.phase = 'lost'
  }
  return next
}

function undoTake(state) {
  const canRecoverFullTray = state.phase === 'lost' && state.tray.length >= SLOT_LIMIT
  if ((state.phase !== 'playing' && !canRecoverFullTray) || !state.lastTake ||
      state.actions.undo >= ACTION_LIMITS.undo) return state
  const next = {
    ...state,
    tray: state.tray.filter((id) => id !== state.lastTake.id),
    moves: Math.max(0, state.moves - 1),
    combo: state.lastTake.previousCombo,
    actions: { ...state.actions, undo: state.actions.undo + 1 },
    hint: null,
    lastTake: null,
    phase: 'playing',
  }
  return next
}

function shuffleAvailable(state) {
  if (state.phase !== 'playing' || state.actions.shuffle >= ACTION_LIMITS.shuffle) return state
  const trayIds = new Set(state.tray)
  const positions = []
  const available = []
  state.tiles.forEach((tile, index) => {
    if (!tile.removed && !trayIds.has(tile.id)) {
      positions.push(index)
      available.push(tile)
    }
  })
  if (available.length < 2) return state

  const next = { ...state, tiles: state.tiles.slice(), hint: null, phase: 'preview' }
  const shuffled = shuffleArray(available, next)
  positions.forEach((position, index) => {
    next.tiles[position] = shuffled[index]
  })
  next.actions = { ...state.actions, shuffle: state.actions.shuffle + 1 }
  return next
}

function showHint(state) {
  if (state.phase !== 'playing' || state.hint || state.actions.hint >= ACTION_LIMITS.hint) return state
  const trayTiles = tilesForIds(state, state.tray)
  const kindsInTray = new Map()
  trayTiles.forEach((tile) => kindsInTray.set(tile.kind, (kindsInTray.get(tile.kind) || 0) + 1))
  const targetKind = [...kindsInTray.entries()]
    .sort((left, right) => right[1] - left[1])
    .find(([kind]) => state.tiles.some((tile) => tile.kind === kind && !tile.removed && !state.tray.includes(tile.id)))?.[0]
  const target = state.tiles.find((tile) => !tile.removed && !state.tray.includes(tile.id) &&
    (!targetKind || tile.kind === targetKind))
  return {
    ...state,
    hint: target?.id ?? null,
    actions: { ...state.actions, hint: state.actions.hint + 1 },
  }
}

export function createState(seed = DEFAULT_SEED) {
  return makeState(seed)
}

export function step(state, action) {
  if (!state || typeof state !== 'object') return state
  const command = normalizeAction(action)

  switch (command.type) {
    case 'start':
      return startLevel(makeState(command.seed ?? state.seed ?? state.rng), 1, command.seed)
    case 'restart':
      return startLevel(makeState(command.seed ?? state.seed), 1, command.seed ?? state.seed)
    case 'next':
      if (state.phase !== 'won' || state.level >= LEVELS.length) return state
      return startLevel(state, state.level + 1)
    case 'preview-end':
      return state.phase === 'preview' ? { ...state, phase: 'playing' } : state
    case 'pause':
      return ['preview', 'playing'].includes(state.phase)
        ? { ...state, phase: 'paused', resumePhase: state.phase }
        : state
    case 'resume':
      return state.phase === 'paused'
        ? { ...state, phase: state.resumePhase || 'playing', resumePhase: null }
        : state
    case 'timeout':
      return state.phase === 'playing' ? { ...state, phase: 'lost', hint: null } : state
    case 'take':
      return takeTile(state, command)
    case 'undo':
      return undoTake(state)
    case 'shuffle':
      return shuffleAvailable(state)
    case 'hint':
      return showHint(state)
    case 'clear-hint':
      return command.id === state.hint ? { ...state, hint: null } : state
    default:
      return state
  }
}

export function actionLimits() {
  return { ...ACTION_LIMITS }
}

export function assertState(state) {
  if (!state || typeof state !== 'object') throw new TypeError('State must be an object')
  if (!['menu', 'preview', 'playing', 'paused', 'won', 'lost'].includes(state.phase)) {
    throw new Error('Invalid phase')
  }
  if (!Number.isInteger(state.rng) || state.rng < 0 || state.rng > 0xffffffff) {
    throw new Error('Invalid RNG state')
  }
  if (!Array.isArray(state.tiles) || !Array.isArray(state.tray) || state.tray.length > SLOT_LIMIT) {
    throw new Error('Invalid tiles or tray')
  }
  const ids = new Set()
  for (const tile of state.tiles) {
    if (!tile || typeof tile.id !== 'string' || typeof tile.kind !== 'string' ||
        !Number.isInteger(tile.order) || typeof tile.removed !== 'boolean' || ids.has(tile.id)) {
      throw new Error('Invalid tile')
    }
    ids.add(tile.id)
  }
  if (new Set(state.tray).size !== state.tray.length || state.tray.some((id) => {
    const tile = state.tiles.find((candidate) => candidate.id === id)
    return !tile || tile.removed
  })) throw new Error('Tray contains an unavailable tile')
  if (state.tilesRemaining !== state.tiles.filter((tile) => !tile.removed).length) {
    throw new Error('Incorrect tilesRemaining')
  }
  if (!state.actions || !Object.keys(ACTION_LIMITS).every((key) =>
    Number.isInteger(state.actions[key]) && state.actions[key] >= 0)) {
    throw new Error('Invalid action counters')
  }
  if (tilesForIds(state, state.tray).some((tile) =>
    tilesForIds(state, state.tray).filter((other) => other.kind === tile.kind).length > 2)) {
    throw new Error('A complete triple must be removed immediately')
  }
  return true
}
