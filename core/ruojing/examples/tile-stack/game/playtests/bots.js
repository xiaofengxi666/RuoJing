(() => {
  const coveringsByLevel = new Map()

  function overlaps(lower, upper) {
    return upper.layer > lower.layer && Math.abs(lower.x - upper.x) < 2 && Math.abs(lower.y - upper.y) < 2
  }

  function coverings(state) {
    if (!coveringsByLevel.has(state.level)) {
      const links = state.tiles.map(tile => {
        const above = []
        for (const [index, other] of state.tiles.entries()) {
          if (overlaps(tile, other)) above.push(index)
        }
        return above
      })
      coveringsByLevel.set(state.level, links)
    }
    return coveringsByLevel.get(state.level)
  }

  function countKinds(tiles) {
    const counts = new Map()
    for (const tile of tiles) counts.set(tile.kind, (counts.get(tile.kind) ?? 0) + 1)
    return counts
  }

  function chooseAction(state, profile, random) {
    if (profile !== 'novice' && profile !== 'skilled') throw Error(`Unknown profile: ${profile}`)
    if (state.phase === 'menu') return 'start'
    if (state.phase === 'won') return 'next'
    if (state.phase === 'lost') return 'revive'

    const skilled = profile === 'skilled'
    const above = coverings(state)
    const free = []
    const reveals = new Map()
    for (const [index, tile] of state.tiles.entries()) {
      if (tile.place === 'buffer') free.push(tile)
      if (tile.place !== 'board') continue
      let blocker = null
      let multiple = false
      for (const upperIndex of above[index]) {
        const other = state.tiles[upperIndex]
        if (other.place !== 'board') continue
        if (blocker) {
          multiple = true
          break
        }
        blocker = other
      }
      if (!blocker) free.push(tile)
      if (skilled && blocker && !multiple) {
        if (!reveals.has(blocker.id)) reveals.set(blocker.id, [])
        reveals.get(blocker.id).push(tile)
      }
    }
    if (!free.length) throw Error('No available tiles while playing')
    const pending = countKinds(state.tiles.filter(tile => tile.place === 'tray'))
    const completing = free.filter(tile => pending.get(tile.kind) === 2)
    if (completing.length) return { type: 'take', id: completing[Math.floor(random() * completing.length)].id }
    if (skilled && state.tray.length === state.slotLimit - 1 && state.used.pop === 0 && state.buffer.length <= 3) {
      return 'pop'
    }
    if (!skilled && random() < 0.25) return { type: 'take', id: free[Math.floor(random() * free.length)].id }

    const visible = countKinds(free)
    let pick = free[0]
    let best = -Infinity
    for (const tile of free) {
      const inTray = pending.get(tile.kind) ?? 0
      const uncovered = reveals.get(tile.id) ?? []
      const reachable = visible.get(tile.kind) + uncovered.filter(other => other.kind === tile.kind).length
      const score = (inTray + reachable >= 3 ? 20 : 0) + 4 * inTray + reachable + uncovered.length / 4 + random()
      if (score > best) {
        best = score
        pick = tile
      }
    }
    return { type: 'take', id: pick.id }
  }

  function outcome(state) {
    if (state.phase === 'won' && state.level === state.levels) return 'win'
    if (state.phase === 'lost' && state.revived) return 'lose'
    return null
  }

  // 体验曲线用：每次点牌按 2 秒计，首次卡槽塞满记为首次受挫。
  function death(state, before) {
    return state.phase === 'lost' && before.phase !== 'lost'
  }

  return { chooseAction, outcome, death, profiles: ['novice', 'skilled'], secondsPerAction: 2 }
})()
