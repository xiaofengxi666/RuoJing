export function nextAssist(previous, event) {
  const baseline = { level: 0, losses: 0, wins: 0, cooldown: 0 }
  if (!event.enabled || event.ranked) return baseline
  const state = previous ?? baseline
  if (event.outcome !== 'win' && event.outcome !== 'loss') return { ...state }
  if (state.cooldown > 0) return { ...state, cooldown: state.cooldown - 1 }
  const losses = event.outcome === 'loss' ? state.losses + 1 : 0
  const wins = event.outcome === 'win' ? state.wins + 1 : 0
  if (!state.level && losses >= 3) return { ...baseline, level: 1, cooldown: 1 }
  if (state.level && wins >= 2) return { ...baseline, cooldown: 1 }
  return { ...state, losses: state.level ? 0 : losses, wins: state.level ? wins : 0 }
}
