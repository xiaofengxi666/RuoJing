import type { ReceiptVerdict, Subagent } from './types.ts'

const receiptId = (value: unknown): value is string => typeof value === 'string' && /^r[0-9]{1,10}$/.test(value)

export function readReceiptVerdict(raw: unknown): ReceiptVerdict | undefined {
  if (!raw || typeof raw !== 'object') return
  const { source, requirement, citation_resolved, receipt_count, cited, resolved, failed, unknown } = raw as ReceiptVerdict
  if (source !== 'receipt_citations' || requirement !== 'cited_ids_in_execution_record'
    || typeof citation_resolved !== 'boolean' || !Number.isSafeInteger(receipt_count) || receipt_count < 0
    || ![cited, resolved, unknown].every(items => Array.isArray(items) && items.every(receiptId))
    || !Array.isArray(failed) || !failed.every(item => item && receiptId(item.id) && typeof item.reason === 'string')) return
  const known = [...resolved, ...failed.map(item => item.id)]
  if (new Set(known).size > receipt_count || [...known, ...unknown].sort().join() !== [...cited].sort().join()
    || citation_resolved !== (cited.length > 0 && !failed.length && !unknown.length)) return
  return { source, requirement, citation_resolved, receipt_count, cited, resolved, failed, unknown }
}

export function subagentContextText(child: Subagent): string {
  if (child.context_mode !== 'snapshot') return '独立上下文'
  const info = child.snapshot_info
  if (!info || !Number.isSafeInteger(info.message_count) || info.message_count < 0) return '只读快照'
  return `只读快照 · ${info.message_count} 条历史${info.truncated ? '（已截短）' : ''}`
}

export function subagentReceiptText(raw: unknown): string {
  const verdict = readReceiptVerdict(raw)
  if (!verdict) return ''
  if (!verdict.cited.length) return '未引用工具回执，执行证据未核实。'
  const parts = [`回执匹配 ${verdict.resolved.length}/${verdict.cited.length}`]
  if (verdict.failed.length) parts.push(`失败或工具不符 ${verdict.failed.map(item => item.id).join('、')}`)
  if (verdict.unknown.length) parts.push(`账本中未找到 ${verdict.unknown.join('、')}`)
  return parts.join(' · ') + '。回执仅说明工具执行情况，不证明结论正确。'
}
