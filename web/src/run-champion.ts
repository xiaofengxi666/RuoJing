import type { ChampionCheckpoint } from './types'

export function checkpointStatus(cp: Pick<ChampionCheckpoint, 'promoted' | 'regressed' | 'critical_regression'>): string {
  if (cp.promoted) return '刷新最佳'
  if (cp.critical_regression) return '触发回退退化'
  if (cp.regressed) return '质量退化'
  return '未超越最佳'
}
