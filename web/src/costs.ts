import type { CostEstimate } from './types.ts'

export function formatCosts(costs?: CostEstimate): string {
  if (!costs) return '无单价记录'
  const known = Object.entries(costs.currencies).sort(([a], [b]) => a.localeCompare(b))
    .map(([currency, row]) => `${currency} ${row.amount.toLocaleString('zh-CN', { maximumFractionDigits: 8 })}`)
  if (costs.unpriced_calls) known.push(`${costs.unpriced_calls} 次无法估算`)
  return known.join(' · ') || '暂无费用记录'
}
