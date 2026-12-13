(() => {
  function plan(stops, turn, last) {
    if (turn === stops.length) return {score: 0}
    const stop = stops[turn]
    function collect(track) {
      const bags = Math.max(0, stop[track] - (track === last ? 0 : stop.fee))
      return bags + plan(stops, turn + 1, track).score
    }
    const north = collect('north'), south = collect('south')
    return {score: Math.max(north, south), track: north >= south ? 'north' : 'south'}
  }

  function chooseAction(state, profile, random) {
    const {stops, turn, last} = state
    const stop = stops[turn]
    if (profile === 'novice') return random() < 0.5 ? 'north' : 'south'
    if (profile === 'casual') return (stop.north > stop.south) !== (random() < 1 / 6) ? 'north' : 'south'
    if (profile === 'skilled') return plan(stops, turn, last).track
    throw Error('Unknown profile')
  }

  function outcome(state) {
    return state.phase === 'playing' ? null : state.phase === 'won' ? 'win' : 'lose'
  }

  return {chooseAction, outcome, profiles: ['novice', 'casual', 'skilled'], secondsPerAction: 4}
})()
