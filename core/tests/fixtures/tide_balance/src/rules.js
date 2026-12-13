export function createState(seed, config) {
  let value = seed >>> 0
  function flood(limit) {
    value = (value + 0x9e3779b9) >>> 0
    let bits = Math.imul(value ^ (value >>> 16), 0x21f0aaad)
    bits = Math.imul(bits ^ (bits >>> 15), 0x735a2d97)
    return 1 + ((bits ^ (bits >>> 15)) >>> 0) % limit
  }
  const waves = [4, 6, 8].map(total => {
    let west = flood(config.storm ? total - 2 : total - 1)
    if (config.storm && west >= total / 2) west++
    return [west, total - west]
  })
  return {phase: 'playing', turn: 0, score: 0, west: config.west, east: 2, lives: config.lives, waves}
}

export function step(state, action) {
  if (state.phase !== 'playing') return state
  if (action !== 'west' && action !== 'east') throw Error('Choose a river')
  const next = {...state, [action]: state[action] + 2, turn: state.turn + 1}
  const [west, east] = state.waves[state.turn]
  const saved = Math.min(west, next.west) + Math.min(east, next.east)
  next.score += saved
  next.lives = Math.max(0, state.lives - (west + east - saved))
  if (next.lives === 0) next.phase = 'lost'
  else if (next.turn === next.waves.length) next.phase = 'won'
  return next
}
