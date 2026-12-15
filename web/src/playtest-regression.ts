import type { PlaytestRegression, RecordedScenario } from './types'

const operators: Record<string, string> = {
  equals: '=', not_equals: '≠', greater_than: '>', less_than: '<', contains: '包含',
}

export function regressionConditions(scenario: RecordedScenario) {
  return scenario.steps.flatMap(({ expect }, index) => {
    if (!expect) return []
    const { source, path, operator, value } = expect
    const field = source === 'text' ? '页面文字' : source === 'event' ? `事件 ${path} 的次数` : path
    const comparison = operator === 'changed' ? '发生变化' : operator === 'unchanged' ? '保持不变'
      : `${operators[operator] ?? operator} ${JSON.stringify(value)}`
    return [`第 ${index + 1} 步 · ${field} ${comparison}`]
  })
}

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
  const instructions = failed.flatMap(result => {
    const details = [result.name + '（' + (result.device === 'mobile' ? '手机' : '桌面') + '） ' + result.detail]
    for (const check of result.evidence?.checks.filter(item => !item.passed) ?? []) {
      for (const binding of check.input_bindings ?? []) {
        const position = (location: typeof binding.registration) =>
          `${location.path}:${location.definition_line ?? location.line}`
        const callers = binding.callers.slice(0, 2).map(position)
        details.push(`失败按键 ${binding.event} · ${binding.key} 注册于 ${position(binding.registration)}`
          + (callers.length ? `，调用方 ${callers.join(' → ')}` : ''))
      }
    }
    return details
  })
  return ['请修复以下玩法回归失败，保留其他玩法，并重跑这些场景。',
    '工程版本 ' + info.current_revision, ...instructions].join('\n')
}
