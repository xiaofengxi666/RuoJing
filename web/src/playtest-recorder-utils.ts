import type { RecordedBaselineExpect, RecordedPlayEvent } from './types'

export const MAX_RECORDED_EVENTS = 64

export function formatRecordedEvent(ev: RecordedPlayEvent): string {
  if (ev.kind === 'key') return `按键 ${ev.code}${ev.duration_ms ? ` (${ev.duration_ms}ms)` : ''}`
  if (ev.kind === 'click') return `点击 ${ev.selector || `(${Math.round(ev.x)}, ${Math.round(ev.y)})`}`
  if (ev.kind === 'touch') return `触控 ${ev.selector || `(${Math.round(ev.x)}, ${Math.round(ev.y)})`}`
  return `等待 ${ev.duration_ms}ms`
}

function flatten(obj: Record<string, unknown> | null | undefined, prefix = '', depth = 0, out: Record<string, unknown> = {}): Record<string, unknown> {
  if (!obj || typeof obj !== 'object' || depth > 3) return out
  for (const [k, v] of Object.entries(obj)) {
    const path = prefix ? `${prefix}.${k}` : k
    if (v && typeof v === 'object' && !Array.isArray(v)) {
      flatten(v as Record<string, unknown>, path, depth + 1, out)
    } else if (typeof v === 'string' || typeof v === 'number' || typeof v === 'boolean') {
      out[path] = v
    }
  }
  return out
}

export function summarizeStateDiff(initial: Record<string, unknown> | null, finalState: Record<string, unknown> | null): string {
  const before = flatten(initial)
  const after = flatten(finalState)
  const priority = ['phase', 'status', 'mode', 'screen', 'state', 'score', 'level', 'stage', 'hp', 'lives']
  for (const key of priority) {
    if (key in after && before[key] !== after[key]) {
      return `${key}: ${JSON.stringify(before[key] ?? null)} → ${JSON.stringify(after[key])}`
    }
  }
  for (const [path, val] of Object.entries(after)) {
    if (path in before && before[path] !== val) {
      return `${path}: ${JSON.stringify(before[path])} → ${JSON.stringify(val)}`
    }
  }
  for (const key of ['phase', 'status', 'mode', 'screen', 'state']) {
    if (key in after) return `${key} = ${JSON.stringify(after[key])}`
  }
  return ''
}

export function buildTextExpectation(expectedText: string): RecordedBaselineExpect | undefined {
  const trimmed = expectedText.trim()
  if (!trimmed) return undefined
  return { area: 'progress', source: 'text', path: 'phase', operator: 'contains', value: trimmed }
}
