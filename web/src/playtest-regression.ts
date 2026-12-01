import type { PlaytestRegression } from './types'

export function regressionIsStale(info: PlaytestRegression) {
  const report = info.report
  return !!report && (report.revision !== info.current_revision || report.results.length !== info.items.length
    || info.items.some(item => !report.results.some(row => row.baseline_id === item.id && row.baseline_revision === item.revision)))
}

export function regressionSummary(info: PlaytestRegression | null, revision: string) {
  if (!info?.report) return ''
  if (revision !== info.current_revision || regressionIsStale(info)) return '玩法回归已过期'
  const results = info.report.results
  if (results.some(result => result.status === 'failed')) return '玩法回归失败'
  if (results.some(result => result.status === 'unverified')) return '玩法回归未完成'
  return '玩法回归通过 · ' + results.reduce((total, result) => total + (result.evidence?.checks.length ?? 0), 0) + ' 项断言'
}

export function regressionRepair(info: PlaytestRegression) {
  if (regressionIsStale(info)) return ''
  const failed = info.report?.results.filter(result => result.status === 'failed')
  if (!failed?.length) return ''
  return ['请复现并修复以下玩法回归失败，保留其他玩法，修复后重跑这些场景。',
    '工程版本 ' + info.current_revision, ...failed.map(result => result.name + '（' + (result.device === 'mobile' ? '手机' : '桌面') + '） ' + result.detail)].join('\n')
}
