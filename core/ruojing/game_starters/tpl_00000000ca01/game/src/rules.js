// Pure rules shared by the page and the offline rule simulator. No clock, no randomness.
export const rules = {
  colors: { R: '红', B: '蓝', Y: '黄', G: '绿' },
  slotOptions: [4, 3],
  // Front of the line first. Each letter is one hiker's jacket colour.
  queue: 'RRRBBYYYYRRGGGBBBYYGRRRBBGGGYY',
  // Three depot lanes; only the first cabin of each lane can be sent to the platform.
  depot: [
    ['R3', 'G3', 'B2'],
    ['G4', 'B2', 'B3'],
    ['R2', 'R3', 'Y4', 'Y4'],
  ],
}

const cabin = (code, id) => ({ id, color: code[0], cap: Number(code.slice(1)), load: 0 })

export function createState(seed, config) {
  const slots = rules.slotOptions.includes(config?.slots) ? config.slots : rules.slotOptions[0]
  let id = 0
  return {
    slots, phase: 'play', served: 0, total: rules.queue.length, picks: 0, departed: 0,
    front: rules.queue[0],
    depot: rules.depot.map(lane => lane.map(code => cabin(code, ++id))),
    platform: Array(slots).fill(null),
    last: null,
  }
}

function board(state) {
  const platform = state.platform.map(item => item && { ...item })
  let served = state.served, departed = state.departed, boarded = 0
  const left = []
  for (;;) {
    const color = rules.queue[served]
    const index = platform.findIndex(item => item && item.color === color)
    if (!color || index < 0) break
    const item = platform[index]
    item.load++; served++; boarded++
    if (item.load === item.cap) {
      left.push(item.color)
      platform[index] = null
      departed++
    }
  }
  return { platform, served, departed, boarded, left }
}

function outcome(state) {
  if (state.served === state.total) return 'won'
  const free = state.platform.includes(null)
  const waiting = state.depot.some(lane => lane.length)
  return free && waiting ? 'play' : 'stuck'
}

export function step(state, action) {
  if (action === 'restart' || action?.type === 'restart')
    return createState(0, { slots: action?.slots ?? state.slots })
  if (action?.type !== 'pick' || state.phase !== 'play') return state
  const lane = state.depot[action.column]
  const slot = state.platform.indexOf(null)
  if (!lane?.length || slot < 0) return state
  const depot = state.depot.map((cabins, i) => i === action.column ? cabins.slice(1) : cabins)
  const placed = state.platform.map((item, i) => i === slot ? lane[0] : item)
  const result = board({ ...state, platform: placed })
  const next = {
    ...state, depot, platform: result.platform, served: result.served, departed: result.departed,
    picks: state.picks + 1, front: rules.queue[result.served] ?? null,
    last: { color: lane[0].color, slot, boarded: result.boarded, left: result.left },
  }
  return { ...next, phase: outcome(next) }
}
