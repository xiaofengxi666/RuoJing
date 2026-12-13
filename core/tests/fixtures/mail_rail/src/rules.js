export function createState(seed, config) {
  const {layout, mechanic} = config.level
  if (!['manual', 'relay'].includes(mechanic)) throw Error('Unknown switch type')
  let bits = Math.imul(seed ^ (seed >>> 16), 0x21f0aaad)
  bits = Math.imul(bits ^ (bits >>> 15), 0x735a2d97)
  bits ^= bits >>> 15
  function mail(value) {
    const smaller = value & 2 ? 4 : 2
    return value & 1 ? {north: smaller, south: 5} : {north: 5, south: smaller}
  }
  const cargo = {depot: mail(0), grove: mail(bits), bay: mail(bits >>> 2)}
  const stops = layout.map((id, index) => ({
    id, ...cargo[id], fee: !index || (mechanic === 'relay' && layout[index - 1] === 'depot') ? 0 : config.fee
  }))
  return {phase: 'playing', turn: 0, score: 0, last: '', stops, goal: config.goal, mechanic}
}

export function step(state, action) {
  if (state.phase !== 'playing') return state
  if (action !== 'north' && action !== 'south') throw Error('Choose one platform')
  const stop = state.stops[state.turn]
  const cost = state.last === action ? 0 : stop.fee
  const score = state.score + Math.max(0, stop[action] - cost)
  const turn = state.turn + 1
  const phase = turn < state.stops.length ? 'playing' : score >= state.goal ? 'won' : 'lost'
  return {...state, turn, score, phase, last: action}
}
