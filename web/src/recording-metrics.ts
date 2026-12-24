import type { RecordedBaselineExpect } from './types'

type Metric = { path: string; kind: '手感' | '节奏'; value: number; suggested: number }
type State = Record<string, unknown> | null

const feel = /^(?:speed|moveSpeed|walkSpeed|velocity|vx|vy|acceleration|jumpHeight|jumpSpeed|distance|dashDistance)$/i
const pace = /^(?:elapsed|timeLeft|remainingTime|duration|interval|cooldown|reactionTime|responseTime|jumpDuration|beatInterval)(?:Ms|Seconds|Frames)?$/i

/** Only suggest fields actually readable at the end of this take. No assumed units. */
export function recordedMetrics(finalState: State): Metric[] {
  const result: Metric[] = []
  function visit(state: State, prefix: string, depth: number) {
    if (!state || depth > 3) return
    for (const [key, value] of Object.entries(state)) {
      if (result.length >= 24) break
      const path = prefix + key
      if (!key || key.includes('.') || path.length > 120) continue
      if (value && typeof value === 'object' && !Array.isArray(value)) {
        visit(value as State, path + '.', depth + 1)
        continue
      }
      if (typeof value !== 'number' || !Number.isFinite(value)) continue
      const field = key.replace(/_/g, '')
      const kind = feel.test(field) ? '手感' : pace.test(field) ? '节奏' : undefined
      if (kind) result.push({ path, kind, value, suggested: Number((Math.abs(value) * 0.05).toPrecision(4)) })
    }
  }
  visit(finalState, '', 0)
  return result
}

export function metricExpectation(metric: Metric | undefined, margin: string): RecordedBaselineExpect | undefined {
  const tolerance = Number(margin)
  if (!metric || !Number.isFinite(tolerance) || tolerance <= 0) return
  return { area: 'feedback', source: 'state', path: metric.path, operator: 'equals', value: metric.value, tolerance }
}
