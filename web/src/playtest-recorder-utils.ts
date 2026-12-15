import type { RecordedBaselineExpect, RecordedPlayEvent } from './types'

export const MAX_RECORDED_EVENTS = 64
// Only the from-start local precision track can exceed the baseline API limit.
export const MAX_TIMELINE_EVENTS = 512
export const MAX_TIMELINE_MS = 180000

// Mirror project_baselines.recorded_steps so the creator can choose a
// replayable prefix before starting either isolated browser. This never
// trims an input sequence sent to the server.
export function baselineCapacity(events: RecordedPlayEvent[]) {
  let steps = 0, budget = 0, previousEnd: number | undefined
  const cap = { key: 2500, click: 500, touch: 800, wait: 1500 }
  for (const [i, event] of events.entries()) {
    const gap = previousEnd === undefined ? 0 : Math.round(event.t - previousEnd)
    if (event.kind !== 'wait' && gap > 280) {
      steps++
      budget += Math.min(1500, gap) + 150
    }
    const duration = Math.max(60, Math.min(2500, Math.trunc(event.duration_ms || 150)))
    previousEnd = event.t + duration
    steps++
    budget += Math.min(duration, cap[event.kind]) + 150
    if (steps > 40 || budget > 60000) return i
  }
  return events.length
}

// Baseline and replacement requests have different timing limits. Keep their
// payload unchanged and only use the measured press in a local timeline.
export type TimelineInput = RecordedPlayEvent & { order?: [number, number] }
export function timelineEvent(event: RecordedPlayEvent, measured: unknown, order?: unknown): TimelineInput {
  const hold = typeof measured === 'number' && Number.isSafeInteger(measured) && measured >= 0
    ? Math.min(measured, MAX_TIMELINE_MS) : event.kind === 'click' ? 0 : event.duration_ms
  const result: TimelineInput = event.kind === 'click'
    ? { ...event, t: Math.max(0, event.t - hold), duration_ms: Math.min(event.t, hold) }
    : { ...event, duration_ms: hold }
  if (Array.isArray(order) && order.length === 2 && order.every(Number.isSafeInteger) && order[0] >= 0 && order[0] < order[1])
    result.order = [order[0], order[1]]
  return result
}

// Reserve room for the creator's question, then share the remaining composer
// space across the separate routes, observations and checks. Keep short items
// (including report IDs) intact even when one input sequence is very long.
export function playtestDraft(lines: (string | string[])[], question = '') {
  // The live question input already limits the creator to 500 characters.
  const prefix = question ? question + '\n' : ''
  const parts = lines.flatMap(line => typeof line === 'string' ? [line, '\n'] : [...line, '\n'])
  parts.pop()
  const full = prefix + parts.join('')
  if (full.length <= 8000) return full
  const note = '以下试玩记录过长，已标出省略处。请核对完整记录后再复现，不要猜测缺失内容。\n'
  const marker = '…〔省略〕…'
  let remaining = 8000 - prefix.length - note.length
  const order = parts.map((_, i) => i).sort((a, b) => parts[a].length - parts[b].length)
  order.forEach((i, index) => {
    const limit = Math.floor(remaining / (order.length - index))
    const part = parts[i]
    if (part.length > limit) {
      if (limit < marker.length + 2) {
        parts[i] = limit ? '…' : ''
        remaining -= parts[i].length
        return
      }
      const size = Math.floor((limit - marker.length) / 2)
      const first = part.slice(0, size).replace(/[\uD800-\uDBFF]$/, '')
      const last = part.slice(-size).replace(/^[\uDC00-\uDFFF]/, '')
      parts[i] = first + marker + last
    }
    remaining -= parts[i].length
  })
  return prefix + note + parts.join('')
}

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
