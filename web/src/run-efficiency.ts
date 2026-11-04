import type { Run } from './types.ts'

export type PhaseUsage = { phase: string; requests: number; tokens: number; unknown: number; elapsedMs: number }

export function phaseUsage(run: Pick<Run, 'session_model_calls'>): PhaseUsage[] {
  const phases = new Map(['规划', '制作', '试玩与验收', '交付总结'].map(phase => [phase, { phase, requests: 0, tokens: 0, unknown: 0, elapsedMs: 0 }]))
  for (const [session, calls] of Object.entries(run.session_model_calls ?? {})) {
    for (const call of calls) {
      const name = session.startsWith('summary') || call.purpose === 'summary' ? '交付总结'
        : call.role === 'producer' ? '规划'
        : ['qa', 'playtester'].includes(call.role) ? '试玩与验收' : '制作'
      const row = phases.get(name)!
      row.requests++
      row.elapsedMs += Math.max(0, call.elapsed_ms || 0)
      row.tokens += (call.prompt_tokens ?? 0) + (call.completion_tokens ?? 0)
      if (call.prompt_tokens == null || call.completion_tokens == null) row.unknown++
    }
  }
  return [...phases.values()].filter(phase => phase.requests > 0)
}
