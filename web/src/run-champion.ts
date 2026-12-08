import type { ChampionCheckpoint, ChampionMetrics } from './types'

export function checkpointStatus(cp: Pick<ChampionCheckpoint, 'promoted' | 'regressed' | 'critical_regression'> & {
  metrics?: Pick<ChampionMetrics, 'evaluated'>
}): string {
  if (cp.promoted) return '刷新最佳'
  if (cp.critical_regression) return '触发回退退化'
  if (cp.regressed) return '质量退化'
  if (cp.metrics?.evaluated === false) return '待补验收证据'
  return '未超越最佳'
}

export function checkpointChecks(metrics: Pick<ChampionMetrics, 'coverage' | 'engine_ok' | 'baselines_ok'>): string {
  if (!metrics.coverage) {
    return (metrics.engine_ok ? '通过' : '失败') + (metrics.baselines_ok ? '' : ' · 基线失败')
  }
  const { engine, baselines } = metrics.coverage
  const summaries = []
  for (const [label, checks] of [['引擎', engine], ['基线', baselines]] as const) {
    const statuses = Object.values(checks)
    if (statuses.includes('failed')) summaries.push(`${label}失败`)
    else if (statuses.includes('unverified')) summaries.push(`${label}待验证`)
    else if (statuses.length) summaries.push(`${label}通过`)
  }
  return summaries.join(' · ') || '按验收项检查'
}
