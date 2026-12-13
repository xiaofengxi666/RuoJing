(() => {
  function forecast(waves, turn, west, east) {
    if (turn === waves.length) return {loss: 0}
    const [left, right] = waves[turn]
    function cost(main, side) {
      const leak = Math.max(0, left - main) + Math.max(0, right - side)
      return leak + forecast(waves, turn + 1, main, side).loss
    }
    const buildWest = cost(west + 2, east)
    const buildEast = cost(west, east + 2)
    return {loss: Math.min(buildWest, buildEast), action: buildWest > buildEast ? 'east' : 'west'}
  }

  function chooseAction(state, profile, random) {
    const {waves, turn, west, east} = state
    const [left, right] = waves[turn]
    if (profile === 'novice') return random() < 0.5 ? 'west' : 'east'
    if (profile === 'casual') return (left >= right) !== (random() < 0.2) ? 'west' : 'east'
    if (profile === 'skilled') return forecast(waves, turn, west, east).action
    throw Error('Unknown profile')
  }

  function outcome(state) {
    return state.phase === 'playing' ? null : state.phase === 'won' ? 'win' : 'lose'
  }

  return {chooseAction, outcome, profiles: ['novice', 'casual', 'skilled'], secondsPerAction: 3}
})()
