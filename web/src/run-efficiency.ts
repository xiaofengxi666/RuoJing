import type { Run, RunContext } from './types.ts'

export function canvasDeliveries(graph: RunContext['canvas_graph'], calls: Run['session_model_calls']) {
  if (!graph) return []
  const nodes = new Map(graph.nodes.map(node => [node.id, node]))
  const label = (ref: string) => {
    const [id, field] = ref.split('/')
    const node = nodes.get(id)
    if (!node) return ref
    if (!field) return node.name
    const items = node.data?.items ?? node.data?.actions ?? []
    return `${node.name} / ${items.find(item => item.id === field)?.label ?? field}`
  }
  return Object.entries(calls ?? {}).flatMap(([session, records]) => {
    const delivered = records.find(call => call.status === 'completed' && call.canvas_input?.revision === graph.revision)
    const input = delivered?.canvas_input
    if (!delivered || !input) return []
    const impact = input.impact
    return [{ session, role: delivered.role, taskId: input.task_id, mode: input.mode, chars: input.chars,
      primary: input.node_ids.map(label), related: input.related_ids.map(label),
      ...(impact && { impact: {
        links: impact.links.map(link => ({ source: label(link.source), target: label(link.target), reason: link.reason })),
        checks: impact.checks.map(row => ({ ...row, target: label(row.target) })),
        truncated: impact.truncated,
      } }) }]
  })
}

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
