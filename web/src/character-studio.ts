import type { CallResolution, Run } from './types.ts'

export function pendingQuestion(argumentsText: string) {
  try {
    const value = JSON.parse(argumentsText)
    return typeof value?.question === 'string' ? { question: value.question as string, options: Array.isArray(value.options) ? value.options.filter((s: unknown) => typeof s === 'string') as string[] : [] } : null
  } catch { return null }
}

export function recoveryInputs(run: Run, selected: CallResolution[], total: string, stages: Record<string, string>) {
  const blocked = Object.entries(run.token_budget?.stages ?? {}).filter(([, s]) => s.blocked)
  const paused = run.pause_reason === 'run_token_budget' || run.token_budget?.blocked
  const global = !!paused && (run.token_budget?.global_blocked ?? !blocked.length)
  const minimum = (s: { limit: number; used: number; required: number }) => Math.max(s.limit + 1, s.used + Math.max(1, s.required))
  const valid = (value: string, min: number) => Number.isSafeInteger(Number(value)) && Number(value) >= min && Number(value) <= 100_000_000
  const globalMinimum = run.token_budget ? minimum(run.token_budget) : 1
  const stageMinimums = Object.fromEntries(blocked.map(([id, s]) => [id, minimum(s)]))
  const resolutions = (run.pending_calls ?? []).flatMap(p => {
    const explicit = selected.find(r => r.session_id === p.session_id && r.key === p.key)
    return explicit ? [explicit] : p.resumable ? [{ session_id: p.session_id, key: p.key, decision: 'reconnect' as const }] : []
  })
  const ready = run.status === 'interrupted' && !run.recovery_error && (!global || valid(total, globalMinimum))
    && blocked.every(([id]) => valid(stages[id] ?? '', stageMinimums[id]))
    && (run.pending_calls ?? []).every(p => {
      const r = resolutions.find(r => r.session_id === p.session_id && r.key === p.key)
      return r && (r.decision !== 'answer' || !!r.value?.trim())
    })
  return { ready, resolutions, global, globalMinimum, stageMinimums,
    maxRunTokens: global ? Number(total) : undefined, stageTokens: Object.fromEntries(blocked.map(([id]) => [id, Number(stages[id])])) }
}
