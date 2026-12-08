import { useEffect, useMemo, useState } from 'react'
import { api } from '../../api'
import { verificationState } from '../../canvas-workbench'
import type { CanvasNode, Run } from '../../types'

/** One revision read for the entire canvas; completion alone is never a playtest pass. */
export function useCanvasExecution(pid: string, nodes: CanvasNode[], runs: Run[], sourceState: string, pending: boolean, activeAssignments: ReadonlyMap<string, string>) {
  const evidenceKey = [...new Set(nodes.flatMap(n => n.evidence ? [n.evidence.run_id] : []))].sort().join(',')
  const key = `${pid}:${sourceState}:${evidenceKey}`
  const [source, setSource] = useState({ key: '', revision: '' })
  useEffect(() => {
    let live = true
    if (evidenceKey) void api.versions(pid).then(v => { if (live) setSource({ key, revision: v.current_revision }) }).catch(() => { if (live) setSource({ key, revision: '' }) })
    return () => { live = false }
  }, [pid, key, evidenceKey])
  return useMemo(() => new Map(nodes.map(n => {
    // During execution the journal owns the association; persisted evidence is written only on completion.
    const run = runs.find(r => r.id === (activeAssignments.get(n.id) ?? n.evidence?.run_id))
    const tasks = run?.tasks.filter(t => !t.superseded && (t.canvas_node_ids?.includes(n.id) || run.id === n.evidence?.run_id && n.evidence.task_ids?.includes(t.id))) ?? []
    const execution = tasks.map(t => {
      const end = t.finished_at ? Date.parse(t.finished_at) : run?.status === 'running' ? Date.now() : NaN
      const seconds = t.started_at ? Math.max(0, Math.round((end - Date.parse(t.started_at)) / 1000)) : NaN
      return `${t.title} · ${t.role}${Number.isFinite(seconds) ? ` · ${seconds} 秒` : ''}`
    }).join('；')
    return [n.id, { execution, verification: n.type === 'note' ? undefined : run && source.key === key && source.revision ? verificationState(run, source.revision, pending) : 'unverified' as const }] as const
  })), [nodes, runs, source, key, pending, activeAssignments])
}
