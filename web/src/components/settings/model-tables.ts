import type { ModelLimit, ModelPrice } from '../../types.ts'

const object = (v: unknown): v is Record<string, unknown> => !!v && typeof v === 'object' && !Array.isArray(v)
const text = (v: unknown, max: number) => typeof v === 'string' && !!v.trim() && v.trim().length <= max
const limit = (v: unknown, min: number, max: number) => typeof v === 'number' && Number.isInteger(v) && v >= min && v <= max

export function readModelLimits(rows: unknown[]): ModelLimit[] {
  if (rows.length > 50) throw new Error('模型能力表最多 50 条。')
  const seen = new Set<string>()
  return rows.map(row => {
    if (!object(row) || Object.keys(row).some(k => !['pattern', 'context_window', 'max_output', 'tool_output_tokens', 'vision', 'tools', 'reasoning'].includes(k))
      || !text(row.pattern, 200) || !limit(row.context_window, 4096, 4000000) || !limit(row.max_output, 256, 1000000)
      || (row.tool_output_tokens != null && !limit(row.tool_output_tokens, 256, 12000))
      || ['vision', 'tools', 'reasoning'].some(k => row[k] != null && typeof row[k] !== 'boolean')) throw new Error('模型能力表格式无效。')
    const result = { ...row, pattern: (row.pattern as string).trim() } as ModelLimit
    const key = result.pattern.toLocaleLowerCase()
    if (seen.has(key)) throw new Error('模型能力表包含重复的匹配串。')
    seen.add(key)
    return result
  })
}

export function readModelPrices(rows: unknown[]): ModelPrice[] {
  if (rows.length > 50) throw new Error('价格表最多 50 条。')
  const seen = new Set<string>()
  return rows.map(row => {
    if (!object(row) || Object.keys(row).some(k => !['model', 'base_url', 'currency', 'input', 'output', 'cache_read', 'cache_write', 'source'].includes(k))
      || !text(row.model, 200) || !text(row.base_url, 2000) || typeof row.currency !== 'string' || !/^[A-Z]{3}$/.test(row.currency)
      || (row.source != null && (typeof row.source !== 'string' || row.source.length > 500))) throw new Error('价格表的模型、地址、币种或来源无效。')
    const endpoint = (row.base_url as string).trim().replace(/\/+$/, '')
    try { const url = new URL(endpoint); if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.search || url.hash) throw new Error() }
    catch { throw new Error('单价服务地址须为不含凭据、查询参数的 HTTP(S) 地址。') }
    for (const key of ['input', 'output', 'cache_read', 'cache_write']) {
      if (key.startsWith('cache_') && row[key] == null) continue
      if (typeof row[key] !== 'number' || !Number.isFinite(row[key]) || row[key] < 0 || row[key] > 1000000) throw new Error('单价须为 0–1000000 的有限数字；普通输入和输出为必填。')
    }
    const result = { ...row, model: (row.model as string).trim(), base_url: endpoint, cache_read: row.cache_read ?? null, cache_write: row.cache_write ?? null, source: row.source ?? '' } as ModelPrice
    const key = JSON.stringify([endpoint, result.model])
    if (seen.has(key)) throw new Error('同一服务和模型只能配置一条价格。')
    seen.add(key)
    return result
  })
}
